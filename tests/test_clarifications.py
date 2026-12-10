"""Organizer clarifications (8:31 PM, 9:06 PM): reason codes follow the winning decision; duplicates may differ
only in received_at."""
import asyncio

from app.evaluator import aggregate
from tests.helpers import post, rule, ruleset, start, transfer

D = {"decision": "APPROVE", "reason": "NONE"}


def m(decision, reason):
    return {"then": {"decision": decision, "reason": reason, "freeze": False}}


def test_reasons_only_from_winning_decision():
    assert aggregate([m("HOLD", "MULE_ACTIVITY"), m("DECLINE", "CARD_TESTING"), m("DECLINE", "ACCOUNT_TAKEOVER")], D) \
        == ("DECLINE", ["CARD_TESTING", "ACCOUNT_TAKEOVER"])
    assert aggregate([m("APPROVE", "NONE"), m("HOLD", "MULE_ACTIVITY")], D) == ("HOLD", ["MULE_ACTIVITY"])
    assert aggregate([m("HOLD", "NONE"), m("HOLD", "MULE_ACTIVITY"), m("HOLD", "MULE_ACTIVITY")], D) \
        == ("HOLD", ["MULE_ACTIVITY"])
    assert aggregate([m("APPROVE", "NONE")], D) == ("APPROVE", ["NONE"])
    assert aggregate([], {"decision": "HOLD", "reason": "MULE_ACTIVITY"}) == ("HOLD", ["MULE_ACTIVITY"])


def test_end_to_end_mixed_matches_and_received_at_duplicate(client):
    hold = rule("A", "If the amount is 100 Taka or more, hold it for the analysts as mule activity, and keep checking the rest.")
    decl = rule("B", "If the amount is 500 Taka or more, decline it as an account takeover, and keep checking the rest.")

    async def go():
        await post(client, start("CL", {"A-1": 10000}, ruleset(hold, decl)))
        e = transfer("CL", 2, 1, amount=600)
        st, b = await post(client, e)
        assert (b["decision"], b["reason_codes"], b["matched_rules"]) == ("DECLINE", ["ACCOUNT_TAKEOVER"], ["A", "B"])
        e2 = dict(e, received_at="2026-12-10T22:05:00+06:00")  # only received_at differs: a duplicate
        assert await post(client, e2) == (st, b)
    asyncio.run(go())
