"""Per-session ordering, buffering, gap give-up and idempotency (Problem Statement §6).

All state changes run synchronously on the event loop thread (no await inside processing),
so each session is serialized without locks and sessions never block each other.
"""
from __future__ import annotations

import asyncio
import time
from typing import Any

from .engine import Night

Result = tuple[int, dict]


class Session:
    def __init__(self, sid: str, start_event: dict, start_fp: str):
        self.sid = sid
        self.night = Night(start_event["config"])
        self.gap_s = start_event["config"]["gap_timeout_ms"] / 1000.0
        self.next_seq = 1
        self.done: dict[int, tuple[str, Result]] = {}  # seq -> (fingerprint, result)
        self.pending: dict[int, tuple[str, dict, asyncio.Future, float]] = {}
        self._timer: asyncio.TimerHandle | None = None

    def submit(self, seq: int, fp: str, event: dict) -> Result | asyncio.Future:
        if seq in self.done:
            dfp, res = self.done[seq]
            return res if dfp == fp else (409, {"error": "PAYLOAD_MISMATCH"})
        if seq in self.pending:
            pfp, _, fut, _ = self.pending[seq]
            return fut if pfp == fp else (409, {"error": "PAYLOAD_MISMATCH"})
        if seq < self.next_seq:
            return (409, {"error": "STALE_SEQ"})
        fut = asyncio.get_running_loop().create_future()
        self.pending[seq] = (fp, event, fut, time.monotonic())
        self._drain()
        return fut

    def _drain(self) -> None:
        while self.next_seq in self.pending:
            fp, event, fut, _ = self.pending.pop(self.next_seq)
            try:
                res = self.night.process(event)
            except Exception:  # never leave a waiter hanging; the event still takes its turn
                res = (500, {"error": "INTERNAL"})
            self.done[self.next_seq] = (fp, res)
            if not fut.done():
                fut.set_result(res)
            self.next_seq += 1
        self._arm()

    def _arm(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        if not self.pending:
            return
        # The gap at next_seq became visible when the first later event arrived.
        first_seen = min(p[3] for p in self.pending.values())
        delay = max(0.0, first_seen + self.gap_s - time.monotonic())
        self._timer = asyncio.get_running_loop().call_later(delay, self._give_up)

    def _give_up(self) -> None:
        self._timer = None
        if not self.pending:
            return
        # Provisional reading: give up every missing seq below the earliest buffered one.
        self.next_seq = min(self.pending)
        self._drain()


class Registry:
    def __init__(self) -> None:
        self.sessions: dict[str, Session] = {}

    def get(self, sid: str) -> Session | None:
        return self.sessions.get(sid)

    def start(self, sid: str, fp: str, event: dict) -> Session:
        s = Session(sid, event, fp)
        self.sessions[sid] = s
        return s


async def wait(res: Any) -> Result:
    if isinstance(res, asyncio.Future):
        # shield: a client disconnect must not cancel the shared result
        return await asyncio.shield(res)
    return res
