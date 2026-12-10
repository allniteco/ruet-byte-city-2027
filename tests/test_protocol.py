"""Validation, ordering, duplicates, gaps, isolation."""
import asyncio
import copy
import json
import time

import pytest

from tests.helpers import cust, ev, post, start, transfer


def run(coro):
    return asyncio.run(coro)


def test_health(client):
    async def go():
        r = await client.get("/health")
        assert r.status_code == 200 and r.json() == {"status": "ok"}
    run(go())


@pytest.mark.parametrize("raw", [b"{not json", b"[1,2]", b'"x"', b"", b'{"a": NaN}', b'{"a": Infinity}',
                                 b"\xff\xfe"])
def test_malformed(client, raw):
    async def go():
        assert await post(client, raw) == (400, {"error": "MALFORMED_JSON"})
    run(go())


def test_envelope_and_field_errors(client):
    async def go():
        s = start("V", {"A-1": 1000})
        assert (await post(client, s))[0] == 200
        base = transfer("V", 2, 1)
        cases = []
        for k in ("session_id", "seq", "type", "ts", "received_at", "customer", "account_id", "amount", "rail",
                  "device_id", "geo", "counterparty"):
            b = copy.deepcopy(base); del b[k]; cases.append((b, "MISSING_FIELD"))
            b = copy.deepcopy(base); b[k] = None; cases.append((b, "MISSING_FIELD"))
        b = copy.deepcopy(base); del b["counterparty"]["first_seen"]; cases.append((b, "MISSING_FIELD"))
        b = copy.deepcopy(base); del b["customer"]["segment"]; cases.append((b, "MISSING_FIELD"))
        for k, v in [("amount", 0), ("amount", -5), ("amount", 10.5), ("amount", True), ("amount", "100"),
                     ("seq", True), ("seq", 0), ("seq", "2"), ("rail", "SWIFT"), ("ts", "2026-12-10 22:01:00"),
                     ("ts", "2026-12-10T22:01:00Z"), ("ts", "2026-13-10T22:01:00+06:00"),
                     ("received_at", 5), ("geo", 7), ("session_id", 3), ("type", 5)]:
            b = copy.deepcopy(base); b[k] = v; cases.append((b, "INVALID_FIELD"))
        b = copy.deepcopy(base); b["customer"]["segment"] = "VIP"; cases.append((b, "INVALID_FIELD"))
        b = copy.deepcopy(base); b["customer"]["avg_monthly_out"] = False; cases.append((b, "INVALID_FIELD"))
        b = copy.deepcopy(base); b["counterparty"]["first_seen"] = "yesterday"; cases.append((b, "INVALID_FIELD"))
        b = copy.deepcopy(base); b["memo"] = 12; cases.append((b, "INVALID_FIELD"))
        b = copy.deepcopy(base); b["type"] = "WIRE"; cases.append((b, "UNKNOWN_TYPE"))
        b = copy.deepcopy(base); b["session_id"] = "nope"; cases.append((b, "UNKNOWN_SESSION"))
        b = copy.deepcopy(base); b["account_id"] = "A-404"; cases.append((b, "UNKNOWN_ACCOUNT"))
        b = copy.deepcopy(base); b["rail"] = "INTERNAL"; b["counterparty"]["account_id"] = "A-404"
        cases.append((b, "UNKNOWN_ACCOUNT"))
        for body, code in cases:
            assert await post(client, body) == (400, {"error": code}), (body, code)
        # none of the invalid events took seq 2: the valid one is processed at once
        st, body = await post(client, base)
        assert st == 200 and body["decision"] == "APPROVE" and body["balance_after"] == 0
        # memo may be absent or null; unknown extra fields are ignored
        ok = transfer("V", 3, 2, amount=1); ok["memo"] = None; ok["extra"] = {"x": 1}
        assert (await post(client, ok))[0] == 200
    run(go())


def test_every_event_type_validates(client):
    async def go():
        sid = "T"
        assert (await post(client, start(sid, {"A-1": 10**6})))[0] == 200
        c = cust("C-1")
        events = [
            ev(sid, 2, "LOGIN", 1, customer=c, device_id="D", geo="G", success=True),
            ev(sid, 3, "DEVICE_CHANGE", 2, customer=c, old_device_id="D", new_device_id="E"),
            ev(sid, 4, "SIM_SWAP", 3, customer=c),
            ev(sid, 5, "PASSWORD_RESET", 4, customer=c, device_id="E", method="SMS_OTP"),
            ev(sid, 6, "BENEFICIARY_ADD", 5, customer=c, beneficiary={"account_id": "X-1", "bank": "b", "name": "n"}),
            ev(sid, 7, "SALARY_CREDIT", 6, customer=c, account_id="A-1", amount=5, source="Acme"),
            ev(sid, 8, "REMITTANCE_IN", 7, customer=c, account_id="A-1", amount=5, source_country="MY"),
            ev(sid, 9, "BILL_PAY", 8, customer=c, account_id="A-1", amount=5, biller_category="GAS"),
            ev(sid, 10, "CARD_TXN", 9, customer=c, account_id="A-1", amount=5, card_id="K",
               merchant={"id": "M", "category": "GROCERY", "country": "BD"}, entry_mode="POS"),
            ev(sid, 11, "MFS_CASHOUT", 10, customer=c, account_id="A-1", amount=5, agent_id="AG", geo="G"),
            transfer(sid, 12, 11),
            ev(sid, 13, "ANALYST_VERDICT", 12, ref_seq=12, verdict="LEGIT"),
            ev(sid, 14, "RULES_UPDATE", 13, rules={"version": "2", "default": {"decision": "APPROVE", "reason": "NONE"},
                                                   "rules": []}),
            ev(sid, 15, "SESSION_END", 14),
        ]
        for e in events:
            st, body = await post(client, e)
            assert st == 200, (e["type"], body)
            if e["type"] in ("SALARY_CREDIT", "REMITTANCE_IN"):
                assert body["decision"] == "APPROVE" and body["reason_codes"] == ["NONE"]
            elif e["type"] in ("BILL_PAY", "CARD_TXN", "MFS_CASHOUT", "TRANSFER"):
                assert body["decision"] == "APPROVE" and "explanation" in body
            else:
                assert body == {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}
        # type-specific missing / invalid fields
        bad = ev(sid, 16, "LOGIN", 20, customer=c, device_id="D", geo="G", success="yes")
        assert await post(client, bad) == (400, {"error": "INVALID_FIELD"})
        bad = ev(sid, 16, "CARD_TXN", 20, customer=c, account_id="A-1", amount=5, card_id="K",
                 merchant={"id": "M", "category": "G", "country": "BD"}, entry_mode="CHIP")
        assert await post(client, bad) == (400, {"error": "INVALID_FIELD"})
        bad = ev(sid, 16, "ANALYST_VERDICT", 20, ref_seq=2, verdict="MAYBE")
        assert await post(client, bad) == (400, {"error": "INVALID_FIELD"})
        bad = ev(sid, 16, "MFS_CASHOUT", 20, customer=c, account_id="A-1", amount=5, geo="G")
        assert await post(client, bad) == (400, {"error": "MISSING_FIELD"})
    run(go())


def test_duplicates_and_mismatch(client):
    async def go():
        assert (await post(client, start("D", {"A-1": 5000})))[0] == 200
        t = transfer("D", 2, 1, amount=3000)
        first = await post(client, t)
        dup = copy.deepcopy(t); dup["received_at"] = "2026-12-10T23:59:59+06:00"
        assert await post(client, dup) == first
        other = copy.deepcopy(t); other["amount"] = 10
        assert await post(client, other) == (409, {"error": "PAYLOAD_MISMATCH"})
        # SESSION_START duplicate repeats ACK; changed one is a mismatch
        assert (await post(client, start("D", {"A-1": 5000})))[1]["decision"] == "ACK"
        assert await post(client, start("D", {"A-1": 1})) == (409, {"error": "PAYLOAD_MISMATCH"})
    run(go())


def test_out_of_order_and_pending_duplicate(client):
    async def go():
        assert (await post(client, start("O", {"A-1": 5000})))[0] == 200
        t3 = transfer("O", 3, 2, amount=4000)
        t2 = transfer("O", 2, 1, amount=3000)
        r3 = asyncio.create_task(post(client, t3))
        r3b = asyncio.create_task(post(client, t3))  # duplicate while pending
        await asyncio.sleep(0.05)
        r3c = await post(client, dict(t3, amount=1))  # conflicting while pending
        assert r3c == (409, {"error": "PAYLOAD_MISMATCH"})
        r2 = await post(client, t2)
        a, b = await r3, await r3b
        assert r2[1]["decision"] == "APPROVE" and r2[1]["balance_after"] == 2000
        assert a == b and a[1]["reason_codes"] == ["INSUFFICIENT_FUNDS"] and a[1]["balance_after"] == 2000
    run(go())


def test_gap_timeout_then_stale(client):
    async def go():
        assert (await post(client, start("G", {"A-1": 5000}, gap_ms=300)))[0] == 200
        t0 = time.monotonic()
        st, body = await post(client, transfer("G", 3, 2, amount=100))
        waited = time.monotonic() - t0
        assert st == 200 and body["balance_after"] == 4900
        assert 0.25 <= waited < 1.5
        assert await post(client, transfer("G", 2, 1, amount=100)) == (409, {"error": "STALE_SEQ"})
        # duplicate of a processed seq still returns its answer
        assert (await post(client, transfer("G", 3, 2, amount=100)))[1]["balance_after"] == 4900
    run(go())


def test_two_gaps_expire_together(client):
    async def go():
        assert (await post(client, start("G2", {"A-1": 5000}, gap_ms=400)))[0] == 200
        t0 = time.monotonic()
        res = await asyncio.gather(post(client, transfer("G2", 3, 2, amount=1)),
                                   post(client, transfer("G2", 5, 4, amount=1)))
        assert all(r[0] == 200 for r in res)
        assert time.monotonic() - t0 < 1.2  # both gaps were seen at once, not one after another
    run(go())


def test_sessions_are_isolated(client):
    async def go():
        for sid in ("I1", "I2"):
            assert (await post(client, start(sid, {"A-1": 1000})))[0] == 200
        res = await asyncio.gather(*[post(client, transfer(sid, 2, 1, amount=700)) for sid in ("I1", "I2")])
        assert [r[1]["balance_after"] for r in res] == [300, 300]
    run(go())


def test_unicode_and_big_ints_roundtrip(client):
    async def go():
        big = 2 ** 70
        assert (await post(client, start("U", {"A-1": big})))[0] == 200
        st, body = await post(client, transfer("U", 2, 1, amount=2 ** 65, memo="টাকা পাঠাও"))
        assert st == 200 and body["balance_after"] == big - 2 ** 65
    run(go())


def test_rush_of_30_concurrent_out_of_order(client):
    async def go():
        assert (await post(client, start("R", {"A-1": 10000})))[0] == 200
        evs = [transfer("R", s, s, amount=1000) for s in range(2, 32)]
        order = list(reversed(evs))
        t0 = time.monotonic()
        res = await asyncio.gather(*(post(client, e) for e in order))
        assert time.monotonic() - t0 < 2
        by_seq = {e["seq"]: r for e, r in zip(order, res)}
        approved = [s for s in range(2, 32) if by_seq[s][1]["decision"] == "APPROVE"]
        assert approved == list(range(2, 12))  # exactly 10 x 1000 fit, in seq order
        assert all(by_seq[s][1]["reason_codes"] == ["INSUFFICIENT_FUNDS"] for s in range(12, 32))
    run(go())


def test_unknown_route_is_json(client):
    async def go():
        r = await client.get("/nope")
        assert r.status_code == 404 and r.json()
        r = await client.get("/decide")
        assert r.status_code == 405 and r.json()
    run(go())
