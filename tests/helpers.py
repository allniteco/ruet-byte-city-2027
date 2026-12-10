"""Small builders for synthetic nights."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

DHAKA = timezone(timedelta(hours=6))
T0 = datetime(2026, 12, 10, 22, 0, 0, tzinfo=DHAKA)


def ts(minutes: float = 0, seconds: int = 0) -> str:
    return (T0 + timedelta(minutes=minutes, seconds=seconds)).isoformat()


def cust(cid: str = "C-1", **kw) -> dict:
    c = {"id": cid, "segment": "SALARIED", "age_band": "26-35", "account_age_days": 1000, "last_active_days": 1,
         "avg_monthly_out": 30000, "home_geo": "Rajshahi"}
    c.update(kw)
    return c


def rule(rid: str, text: str, priority: int = 10, enabled: bool = True) -> dict:
    return {"id": rid, "priority": priority, "enabled": enabled, "text": text}


def ruleset(*rules: dict, decision: str = "APPROVE", reason: str = "NONE", version: str = "R-1") -> dict:
    return {"version": version, "default": {"decision": decision, "reason": reason}, "rules": list(rules)}


def start(sid: str, accounts: dict[str, int], rules: dict | None = None, cap: int = 5, gap_ms: int = 1500) -> dict:
    return {"session_id": sid, "seq": 1, "type": "SESSION_START", "ts": ts(0), "received_at": ts(0),
            "config": {"night_start": ts(0), "night_end": ts(300), "hold_capacity_per_hour": cap,
                       "gap_timeout_ms": gap_ms,
                       "accounts": [{"account_id": a, "customer_id": "C-" + a[2:], "balance": b}
                                    for a, b in accounts.items()],
                       "rules": rules or ruleset()}}


def ev(sid: str, seq: int, etype: str, minute: float, **fields) -> dict:
    e = {"session_id": sid, "seq": seq, "type": etype, "ts": ts(minute), "received_at": ts(minute, 1)}
    e.update(fields)
    return e


def transfer(sid, seq, minute, acct="A-1", amount=1000, payee="X-9", rail="NPSB", first_seen=None, device="D-1",
             geo="Dhaka", memo=None, customer=None, **kw):
    e = ev(sid, seq, "TRANSFER", minute, customer=customer or cust("C-" + acct[2:]), account_id=acct, amount=amount,
           rail=rail, device_id=device, geo=geo,
           counterparty={"account_id": payee, "bank": "B", "name": "N", "first_seen": first_seen})
    if memo is not None:
        e["memo"] = memo
    e.update(kw)
    return e


async def post(client, body) -> tuple[int, dict]:
    raw = body if isinstance(body, (bytes, str)) else json.dumps(body, ensure_ascii=False)
    if isinstance(raw, str):
        raw = raw.encode("utf-8")
    r = await client.post("/decide", content=raw, headers={"content-type": "application/json"})
    return r.status_code, r.json()
