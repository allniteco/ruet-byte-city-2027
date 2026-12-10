"""Replay a night file (Night 0 format) against an ASGI app or a live base URL."""
from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx

GRADED = ("decision", "reason_codes", "matched_rules", "actions", "balance_after")


def groups(night: dict) -> list[list[dict]]:
    """Consecutive deliveries of one ooo block form a wave, sent in the wave's own order."""
    out: list[list[dict]] = []
    waves = iter(night.get("waves", []))
    cur_block = None
    for d in night["deliveries"]:
        if d.get("wave") == "ooo":
            if cur_block is not None and d.get("block") == cur_block:
                out[-1].append(d)
                continue
            cur_block = d.get("block")
            out.append([d])
        else:
            cur_block = None
            out.append([d])
    ordered = []
    for g in out:
        if g[0].get("wave") == "ooo":
            order = next(waves)["order"]
            by_seq = {d["event"]["seq"]: d for d in g}
            g = [by_seq[s] for s in order if s in by_seq] + [d for d in g if d["event"]["seq"] not in order]
        ordered.append(g)
    return ordered


def compare(expected_status: int, expected: dict, status: int, body: Any) -> list[str]:
    errs = []
    if status != expected_status:
        errs.append(f"status {status} != {expected_status}")
        return errs
    if "error" in expected:
        if body.get("error") != expected["error"]:
            errs.append(f"error {body.get('error')} != {expected['error']}")
        return errs
    for k in GRADED:
        if k in expected and body.get(k) != expected[k]:
            errs.append(f"{k}: {body.get(k)!r} != {expected[k]!r}")
    for k, v in (expected.get("facts") or {}).items():
        got = (body.get("facts") or {}).get(k, "<absent>")
        if got != v or type(got) is not type(v):
            errs.append(f"facts[{k}]: {got!r} != {v!r}")
    if expected.get("decision") in ("APPROVE", "HOLD", "DECLINE") and not isinstance(body.get("explanation"), str):
        errs.append("explanation missing")
    return errs


async def replay(client: httpx.AsyncClient, night: dict, stagger: float = 0.03) -> list[str]:
    failures: list[str] = []

    async def send(d: dict, delay: float) -> None:
        await asyncio.sleep(delay)
        r = await client.post("/decide", content=json.dumps(d["event"], ensure_ascii=False).encode("utf-8"),
                              headers={"content-type": "application/json"})
        for e in compare(d["status"], d["body"], r.status_code, r.json()):
            failures.append(f"seq {d['event']['seq']}: {e}")

    for g in groups(night):
        await asyncio.gather(*(send(d, i * stagger) for i, d in enumerate(g)))
    return failures
