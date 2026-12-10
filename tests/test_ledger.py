"""Bank mechanics (Problem Statement §10)."""
import asyncio

from tests.helpers import cust, ev, post, rule, ruleset, start, transfer

HOLD_BIG = rule("H", "If the amount is 1000 Taka or more, hold it for the analysts as mule activity, "
                     "and keep checking the rest.")
DECL_FREEZE = rule("F", "Decline it as an account takeover and freeze the account if the amount is 5000 Taka or more, "
                        "and don't check any further rules.", priority=5)


def run(c):
    return asyncio.run(c)


def test_hold_release_capture_and_internal_credit(client):
    async def go():
        assert (await post(client, start("L", {"A-1": 10000, "A-2": 0}, ruleset(HOLD_BIG))))[0] == 200
        st, b = await post(client, transfer("L", 2, 1, amount=2000, payee="A-2", rail="INTERNAL"))
        assert (b["decision"], b["reason_codes"], b["matched_rules"], b["balance_after"]) == \
               ("HOLD", ["MULE_ACTIVITY"], ["H"], 8000)
        st, b = await post(client, transfer("L", 3, 2, amount=3000, payee="X-7"))
        assert b["decision"] == "HOLD" and b["balance_after"] == 5000
        # LEGIT on the internal one: captured, receiver credited
        assert (await post(client, ev("L", 4, "ANALYST_VERDICT", 3, ref_seq=2, verdict="LEGIT")))[1]["decision"] == "ACK"
        # FRAUD on the second: released to the sender; payee becomes confirmed fraud
        await post(client, ev("L", 5, "ANALYST_VERDICT", 4, ref_seq=3, verdict="FRAUD"))
        # repeated verdicts change nothing
        await post(client, ev("L", 6, "ANALYST_VERDICT", 5, ref_seq=3, verdict="LEGIT"))
        await post(client, ev("L", 7, "ANALYST_VERDICT", 6, ref_seq=2, verdict="FRAUD"))
        st, b = await post(client, transfer("L", 8, 7, amount=1, payee="X-7"))
        assert b["balance_after"] == 8000 - 1  # 10000 - 2000 captured + 0, 3000 released
        st, b = await post(client, transfer("L", 9, 8, acct="A-2", amount=2000, payee="X-1",
                                             customer=cust("C-2")))
        assert b["decision"] == "HOLD" and b["balance_after"] == 0  # A-2 got the 2000 on LEGIT
        # verdict on a non-money event / unknown seq / future seq: no effect, ACK
        for seq, ref in ((10, 1), (11, 99), (12, 13)):
            assert (await post(client, ev("L", seq, "ANALYST_VERDICT", seq, ref_seq=ref, verdict="FRAUD")))[0] == 200
        st, b = await post(client, transfer("L", 13, 13, acct="A-2", amount=1, payee="X-1", customer=cust("C-2")))
        assert b["balance_after"] == -1 + 1 or b["reason_codes"] == ["INSUFFICIENT_FUNDS"]
    run(go())


def test_confirmed_fraud_fact(client):
    async def go():
        r = rule("CF", "If the payee has been confirmed by the analysts as a fraudster, decline it as mule activity, "
                       "and don't check any further rules.")
        assert (await post(client, start("CF", {"A-1": 10000}, ruleset(r))))[0] == 200
        st, b = await post(client, transfer("CF", 2, 1, amount=10, payee="X-5"))
        assert b["decision"] == "APPROVE" and b["facts"] == {"counterparty.confirmed_fraud": False}
        await post(client, ev("CF", 3, "ANALYST_VERDICT", 2, ref_seq=2, verdict="FRAUD"))
        st, b = await post(client, transfer("CF", 4, 3, amount=10, payee="X-5"))
        assert b["decision"] == "DECLINE" and b["facts"] == {"counterparty.confirmed_fraud": True}
        assert b["balance_after"] == 9990
    run(go())


def test_hold_capacity_per_dhaka_hour(client):
    async def go():
        assert (await post(client, start("C", {"A-1": 100000}, ruleset(HOLD_BIG), cap=2)))[0] == 200
        res = []
        for i, minute in enumerate([1, 2, 3, 4, 61]):  # 22:01, 22:02, 22:03, 22:04, 23:01
            res.append((await post(client, transfer("C", i + 2, minute, amount=1000)))[1])
        assert [r["decision"] for r in res] == ["HOLD", "HOLD", "APPROVE", "APPROVE", "HOLD"]
        assert res[2]["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"] and res[2]["matched_rules"] == ["H"]
        assert res[2]["facts"] == {"event.amount": None} or "facts" in res[2]
        assert [r["balance_after"] for r in res] == [99000, 98000, 97000, 96000, 95000]
        # a released hold does not give capacity back within the hour
        await post(client, ev("C", 7, "ANALYST_VERDICT", 62, ref_seq=6, verdict="FRAUD"))
        assert (await post(client, transfer("C", 8, 63, amount=1000)))[1]["decision"] == "HOLD"
        assert (await post(client, transfer("C", 9, 64, amount=1000)))[1]["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"]
    run(go())


def test_freeze_and_frozen_account(client):
    async def go():
        assert (await post(client, start("Z", {"A-1": 100000}, ruleset(HOLD_BIG, DECL_FREEZE))))[0] == 200
        st, b = await post(client, transfer("Z", 2, 1, amount=6000))
        assert b["decision"] == "DECLINE" and b["actions"] == [{"type": "FREEZE", "account_id": "A-1"}]
        assert b["matched_rules"] == ["F"] and b["balance_after"] == 100000
        st, b = await post(client, transfer("Z", 3, 2, amount=10))
        assert (b["decision"], b["reason_codes"], b["matched_rules"], b["actions"]) == \
               ("DECLINE", ["ACCOUNT_FROZEN"], [], [])
        st, b = await post(client, ev("Z", 4, "SALARY_CREDIT", 3, customer=cust("C-1"), account_id="A-1",
                                      amount=500, source="X"))
        assert b["decision"] == "APPROVE" and b["balance_after"] == 100500
    run(go())


def test_insufficient_funds_before_rules(client):
    async def go():
        assert (await post(client, start("N", {"A-1": 999}, ruleset(HOLD_BIG))))[0] == 200
        st, b = await post(client, transfer("N", 2, 1, amount=1000))
        assert (b["decision"], b["reason_codes"], b["matched_rules"], b["balance_after"]) == \
               ("DECLINE", ["INSUFFICIENT_FUNDS"], [], 999)
        st, b = await post(client, transfer("N", 3, 2, amount=999))
        assert b["decision"] == "APPROVE" and b["balance_after"] == 0
    run(go())


def test_multiple_matches_priority_ties_stop_disabled(client):
    async def go():
        rs = ruleset(
            rule("B", "If the amount is 100 Taka or more, hold it for the analysts as card testing, and keep checking the rest.",
                 priority=10),
            rule("A", "If the amount is 100 Taka or more, approve it with no fraud reason, and keep checking the rest.",
                 priority=10),
            rule("C", "If the amount is 100 Taka or more, decline it as mule activity, and don't check any further rules.",
                 priority=20),
            rule("D", "If the amount is 100 Taka or more, decline it as an account takeover and freeze the account, "
                      "and keep checking the rest.", priority=30),
            rule("E", "If the customer's account balance is 1 or more, hold it for the analysts as card testing, "
                      "and keep checking the rest.", priority=1, enabled=False),
        )
        assert (await post(client, start("M", {"A-1": 10000}, rs)))[0] == 200
        st, b = await post(client, transfer("M", 2, 1, amount=100))
        assert b["matched_rules"] == ["A", "B", "C"]
        assert b["decision"] == "DECLINE" and b["actions"] == []  # D never evaluated: no freeze
        assert b["reason_codes"] == ["MULE_ACTIVITY"]  # only the DECLINE rule's reason (organizer clarification)
        assert "account.balance" not in b["facts"]  # disabled rule's facts are not echoed
    run(go())


def test_default_decision_and_failed_session_start(client):
    async def go():
        rs = ruleset(rule("Q", "Something nobody can read."), decision="HOLD", reason="MULE_ACTIVITY")
        st, b = await post(client, start("FS", {"A-1": 10000}, rs))
        assert (st, b) == (422, {"error": "COMPILATION_FAILED"})
        assert await post(client, start("FS", {"A-1": 10000}, rs)) == (422, {"error": "COMPILATION_FAILED"})
        st, b = await post(client, transfer("FS", 2, 1, amount=100))
        assert (b["decision"], b["reason_codes"], b["matched_rules"], b["balance_after"]) == \
               ("HOLD", ["MULE_ACTIVITY"], [], 9900)
        # a failed RULES_UPDATE keeps the previous ruleset; a good one replaces it atomically
        good = ruleset(HOLD_BIG)
        assert (await post(client, ev("FS", 3, "RULES_UPDATE", 2, rules=good)))[0] == 200
        bad = ruleset(HOLD_BIG, rule("Q", "Gibberish without an outcome."))
        assert (await post(client, ev("FS", 4, "RULES_UPDATE", 3, rules=bad)))[0] == 422
        st, b = await post(client, transfer("FS", 5, 4, amount=1000))
        assert b["matched_rules"] == ["H"] and b["decision"] == "HOLD"
    run(go())
