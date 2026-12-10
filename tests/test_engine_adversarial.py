"""Final-audit engine cases. Expected values were worked out by hand from Problem Statement §6, §8 and §10
before these tests were first run."""
import asyncio
import json
import random

from tests.helpers import cust, ev, post, rule, ruleset, start, transfer

ACK = ("ACK", ["NONE"], [], [])
H = rule("H", "If the amount is 1000 Taka or more, hold it for the analysts as mule activity, and keep checking the rest.")
CF = rule("CF", "If the bank's analysts have confirmed the payee as a fraudster, decline it as mule activity, "
                "and don't check any further rules.")
FRZ = rule("F", "If the amount is 5000 Taka or more, decline it as an account takeover and freeze the account, "
                "and don't check any further rules.")


def run(c):
    return asyncio.run(c)


def key(b):
    return (b.get("decision"), b.get("reason_codes"), b.get("matched_rules"), b.get("actions"), b.get("balance_after"))


def salary(sid, seq, minute, acct="A-1", amount=500):
    return ev(sid, seq, "SALARY_CREDIT", minute, customer=cust("C-" + acct[2:]), account_id=acct, amount=amount,
              source="Employer")


def test_gap_give_up_then_stale_and_verdict_on_given_up_seq(client):
    async def go():
        await post(client, start("G", {"A-1": 10000}, ruleset(H), gap_ms=300))
        st, b = await post(client, transfer("G", 3, 2, amount=500))       # seq 2 missing: waits ~300 ms
        assert (st, key(b)) == (200, ("APPROVE", ["NONE"], [], [], 9500))
        st, b = await post(client, transfer("G", 2, 1, amount=2000))      # late copy of the given-up seq
        assert (st, b) == (409, {"error": "STALE_SEQ"})
        st, b = await post(client, ev("G", 4, "ANALYST_VERDICT", 3, ref_seq=2, verdict="FRAUD"))
        assert key(b)[:4] == ACK
        st, b = await post(client, transfer("G", 5, 4, amount=1))
        assert key(b) == ("APPROVE", ["NONE"], [], [], 9499)              # seq 2 never touched the ledger
    run(go())


def test_pending_duplicate_and_pending_mismatch(client):
    async def go():
        await post(client, start("P", {"A-1": 10000}, ruleset(H)))
        first = asyncio.create_task(post(client, transfer("P", 3, 2, amount=2000)))
        await asyncio.sleep(0.02)
        dup = asyncio.create_task(post(client, transfer("P", 3, 2, amount=2000)))
        bad = asyncio.create_task(post(client, transfer("P", 3, 2, amount=2001)))
        await asyncio.sleep(0.02)
        assert await bad == (409, {"error": "PAYLOAD_MISMATCH"})          # answered without waiting for seq 2
        st2, b2 = await post(client, transfer("P", 2, 1, amount=500))
        assert key(b2) == ("APPROVE", ["NONE"], [], [], 9500)
        (s1, a), (s2, b) = await first, await dup
        assert s1 == s2 == 200 and a == b
        assert key(a) == ("HOLD", ["MULE_ACTIVITY"], ["H"], [], 7500)
    run(go())


def test_duplicate_after_rules_update_repeats_first_answer(client):
    async def go():
        await post(client, start("D", {"A-1": 10000}))
        _, first = await post(client, transfer("D", 2, 1, amount=3000))
        await post(client, ev("D", 3, "RULES_UPDATE", 2, rules=ruleset(FRZ, version="R-2")))
        st, again = await post(client, transfer("D", 2, 1, amount=3000))
        assert st == 200 and again == first and key(first) == ("APPROVE", ["NONE"], [], [], 7000)
        _, b = await post(client, transfer("D", 4, 3, amount=6000))
        assert key(b) == ("DECLINE", ["ACCOUNT_TAKEOVER"], ["F"], [{"type": "FREEZE", "account_id": "A-1"}], 7000)
    run(go())


def _ledger_events(sid):
    return [transfer(sid, 2, 1, amount=1000), transfer(sid, 3, 2, amount=1000), transfer(sid, 4, 3, amount=1000),
            salary(sid, 5, 4, amount=500), transfer(sid, 6, 5, amount=2000), transfer(sid, 7, 6, amount=1000),
            transfer(sid, 8, 7, amount=500)]


LEDGER_EXPECTED = {2: ("APPROVE", ["NONE"], [], [], 4000), 3: ("APPROVE", ["NONE"], [], [], 3000),
                   4: ("APPROVE", ["NONE"], [], [], 2000), 5: ("APPROVE", ["NONE"], [], [], 2500),
                   6: ("APPROVE", ["NONE"], [], [], 500), 7: ("DECLINE", ["INSUFFICIENT_FUNDS"], [], [], 500),
                   8: ("APPROVE", ["NONE"], [], [], 0)}


def test_concurrent_shuffled_wave_matches_seq_order(client):
    async def go():
        for i in range(10):
            sid = f"W{i}"
            await post(client, start(sid, {"A-1": 5000}))
            evs = _ledger_events(sid)
            evs += [json.loads(json.dumps(evs[i % len(evs)]))]            # one duplicate in every wave
            random.Random(i).shuffle(evs)
            res = await asyncio.gather(*(post(client, e) for e in evs))
            for e, (st, b) in zip(evs, res):
                assert st == 200 and key(b) == LEDGER_EXPECTED[e["seq"]], (i, e["seq"], b)
    run(go())


def _verdict_night(sid):
    return [transfer(sid, 2, 1, amount=2000, payee="X-1"),
            transfer(sid, 3, 2, amount=3000, payee="X-2"),
            ev(sid, 4, "ANALYST_VERDICT", 3, ref_seq=3, verdict="FRAUD"),
            ev(sid, 5, "ANALYST_VERDICT", 4, ref_seq=2, verdict="FRAUD"),
            ev(sid, 6, "ANALYST_VERDICT", 5, ref_seq=2, verdict="LEGIT"),
            transfer(sid, 7, 30, amount=1500, payee="X-3"),
            transfer(sid, 8, 61, amount=1000, payee="X-3"),
            ev(sid, 9, "ANALYST_VERDICT", 62, ref_seq=8, verdict="LEGIT"),
            transfer(sid, 10, 63, amount=1, payee="X-9"),
            transfer(sid, 11, 64, amount=1, payee="X-2")]


VERDICT_EXPECTED = {
    2: ("HOLD", ["MULE_ACTIVITY"], ["H"], [], 8000),
    3: ("APPROVE", ["HOLD_CAPACITY_EXCEEDED"], ["H"], [], 5000),   # cap 1 used by seq 2 in the 22:00 hour
    4: ACK + (None,), 5: ACK + (None,), 6: ACK + (None,),           # 4: not a HOLD; 5: release 2000; 6: resolved
    7: ("APPROVE", ["HOLD_CAPACITY_EXCEEDED"], ["H"], [], 5500),   # capacity never comes back that hour
    8: ("HOLD", ["MULE_ACTIVITY"], ["H"], [], 4500),               # 23:01, new hour
    9: ACK + (None,),                                               # capture: balance unchanged
    10: ("APPROVE", ["NONE"], [], [], 4499),
    11: ("DECLINE", ["MULE_ACTIVITY"], ["CF"], [], 4499),           # X-2 confirmed by the verdict at seq 4
}


def test_verdicts_capacity_sequential_and_shuffled_agree(client):
    async def go():
        rs = ruleset(CF, H)
        await post(client, start("V", {"A-1": 10000}, rs, cap=1))
        for e in _verdict_night("V"):
            st, b = await post(client, e)
            assert st == 200 and key(b) == VERDICT_EXPECTED[e["seq"]], (e["seq"], b)
        for i in range(8):
            sid = f"VS{i}"
            await post(client, start(sid, {"A-1": 10000}, rs, cap=1))
            evs = _verdict_night(sid)
            evs.append(json.loads(json.dumps(evs[3])))                   # duplicate verdict: applied once
            random.Random(100 + i).shuffle(evs)
            res = await asyncio.gather(*(post(client, e) for e in evs))
            for e, (st, b) in zip(evs, res):
                assert st == 200 and key(b) == VERDICT_EXPECTED[e["seq"]], (i, e["seq"], b)
    run(go())


def test_fraud_verdict_on_declined_transfer_marks_payee_but_future_ref_does_not(client):
    async def go():
        await post(client, start("FV", {"A-1": 100}, ruleset(CF)))
        _, b = await post(client, transfer("FV", 2, 1, amount=500, payee="X-5"))
        assert key(b) == ("DECLINE", ["INSUFFICIENT_FUNDS"], [], [], 100)
        await post(client, ev("FV", 3, "ANALYST_VERDICT", 2, ref_seq=2, verdict="FRAUD"))
        _, b = await post(client, transfer("FV", 4, 3, amount=10, payee="X-5"))
        assert key(b) == ("DECLINE", ["MULE_ACTIVITY"], ["CF"], [], 100)
        assert b["facts"] == {"counterparty.confirmed_fraud": True}
        await post(client, ev("FV", 5, "ANALYST_VERDICT", 4, ref_seq=6, verdict="FRAUD"))   # still in the future
        _, b = await post(client, transfer("FV", 6, 5, amount=10, payee="X-7"))
        assert key(b) == ("APPROVE", ["NONE"], [], [], 90) and b["facts"] == {"counterparty.confirmed_fraud": False}
        _, b = await post(client, transfer("FV", 7, 6, amount=10, payee="X-7"))
        assert key(b) == ("APPROVE", ["NONE"], [], [], 80)
    run(go())


def test_freeze_blocks_money_out_but_not_money_in(client):
    async def go():
        await post(client, start("FZ", {"A-1": 10000, "A-2": 1000}, ruleset(FRZ)))
        _, b = await post(client, transfer("FZ", 2, 1, amount=6000))
        assert key(b) == ("DECLINE", ["ACCOUNT_TAKEOVER"], ["F"], [{"type": "FREEZE", "account_id": "A-1"}], 10000)
        _, b = await post(client, transfer("FZ", 3, 2, amount=1))
        assert key(b) == ("DECLINE", ["ACCOUNT_FROZEN"], [], [], 10000)
        _, b = await post(client, salary("FZ", 4, 3, amount=500))
        assert key(b) == ("APPROVE", ["NONE"], [], [], 10500)
        _, b = await post(client, transfer("FZ", 5, 4, acct="A-2", amount=700, payee="A-1", rail="INTERNAL",
                                            customer=cust("C-2")))
        assert key(b) == ("APPROVE", ["NONE"], [], [], 300)
        _, b = await post(client, transfer("FZ", 6, 5, amount=1))
        assert key(b) == ("DECLINE", ["ACCOUNT_FROZEN"], [], [], 11200)
    run(go())
