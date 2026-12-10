"""Rule engine semantics (Rule Language §1.2, §1.8; Problem Statement §8.2)."""
import asyncio

from tests.helpers import ev, post, rule, ruleset, start, transfer

BIG = "If the amount is 1000 Taka or more, {o}, and {s}."


def run(coro):
    return asyncio.run(coro)


def test_priority_then_id_codepoint_order_and_stop(client):
    async def go():
        rs = ruleset(
            rule("b", BIG.format(o="hold it for the analysts as mule activity", s="keep checking the rest"), 5),
            rule("B", BIG.format(o="approve it with no fraud reason", s="keep checking the rest"), 5),
            rule("a", BIG.format(o="decline it as card testing", s="don't check any further rules"), 7),
            rule("z", BIG.format(o="decline it as an account takeover", s="keep checking the rest"), 9),
        )
        await post(client, start("E1", {"A-1": 99999}, rs))
        code, b = await post(client, transfer("E1", 2, 1, amount=5000))
        assert b["matched_rules"] == ["B", "b", "a"]  # "B" < "b" by code point; stop after "a"
        assert b["decision"] == "DECLINE"
        assert b["reason_codes"] == ["CARD_TESTING"]  # only the DECLINE rule's reason (organizer clarification)
    run(go())


def test_facts_cover_all_enabled_rules_not_disabled_or_unknown(client):
    async def go():
        rs = ruleset(
            rule("R1", "If the amount is 1 Taka or more, approve it with no fraud reason, and don't check any further rules.", 1),
            rule("R2", "If the customer's SIM was swapped 60 minutes ago or less, hold it for the analysts as an account "
                       "takeover, and keep checking the rest.", 2),
            rule("R3", "If the hour a clock in Dhaka showed is 3 or less, hold it for the analysts as an account "
                       "takeover, and keep checking the rest.", 3, enabled=False),
            rule("R4", "If the customer's risk score is more than 50, decline it as mule activity, and keep checking the rest.", 4),
        )
        await post(client, start("E2", {"A-1": 99999}, rs))
        _, b = await post(client, transfer("E2", 2, 1, amount=5000))
        assert b["matched_rules"] == ["R1"]
        assert b["facts"] == {"f.mins_since_sim_swap": None}  # read by R2 even though R2 was not evaluated
    run(go())


def test_failed_session_start_uses_default_and_failed_update_keeps_previous(client):
    async def go():
        bad = ruleset(rule("X", "Look at the moon."), decision="HOLD", reason="MULE_ACTIVITY")
        assert await post(client, start("E3", {"A-1": 99999}, bad)) == (422, {"error": "COMPILATION_FAILED"})
        assert await post(client, start("E3", {"A-1": 99999}, bad)) == (422, {"error": "COMPILATION_FAILED"})  # duplicate
        _, b = await post(client, transfer("E3", 2, 1, amount=10))
        assert (b["decision"], b["reason_codes"], b["matched_rules"]) == ("HOLD", ["MULE_ACTIVITY"], [])
        good = ruleset(rule("G", BIG.format(o="decline it as card testing", s="keep checking the rest")))
        assert (await post(client, ev("E3", 3, "RULES_UPDATE", 2, rules=good)))[0] == 200
        assert (await post(client, ev("E3", 4, "RULES_UPDATE", 3, rules=bad)))[0] == 422
        _, b = await post(client, transfer("E3", 5, 4, amount=5000))
        assert (b["decision"], b["matched_rules"]) == ("DECLINE", ["G"])
    run(go())


def test_feature_sees_history_from_before_the_update(client):
    async def go():
        await post(client, start("E4", {"A-1": 99999}))
        await post(client, transfer("E4", 2, 1, amount=100))
        await post(client, transfer("E4", 3, 2, amount=100))
        rs = ruleset(rule("N", "If the account made 2 or more outgoing payments (transfers, MFS cash-outs, card payments "
                               "or bill payments) in the 10 minutes before this one, hold it for the analysts as mule "
                               "activity, and keep checking the rest."))
        await post(client, ev("E4", 4, "RULES_UPDATE", 3, rules=rs))
        _, b = await post(client, transfer("E4", 5, 4, amount=100))
        assert b["decision"] == "HOLD" and b["facts"] == {"f.out_count_10m": 2}
    run(go())
