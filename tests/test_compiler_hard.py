"""Harder wordings: outcome first/last, two sentences, spoken lists, nesting, negation."""
import pytest

from app.compiler import compile_text
from tests.test_compiler import L

SIM60 = L("f.mins_since_sim_swap", "lte", 60)
NEW = L("counterparty.is_new", "eq", True)
AMT50 = L("event.amount", "gte", 50000)
OUT10 = L("f.out_count_10m", "gte", 1)
ATO02 = {"all": [SIM60, NEW, {"any": [AMT50, OUT10]}]}

CASES = [
    ("Three things together mean an account takeover: the SIM was swapped 60 minutes ago or less, the payee is one "
     "the customer has never paid before, and either the amount is 50000 Taka or more or the same account sent at least "
     "1 outgoing payment (a transfer, MFS cash-out, card payment or bill payment) in the 10 minutes before this one. "
     "Decline it as an account takeover, freeze the account, and don't check any further rules.",
     ATO02, "DECLINE", "ACCOUNT_TAKEOVER", True, True),
    ("Look for all of these: the customer's SIM was swapped 60 minutes ago or less; it is a transfer to a payee they "
     "have never paid before; and any one of these: the amount is at least 50000 Taka, or the account made 1 or more "
     "outgoing payments (transfers, MFS cash-outs, card payments or bill payments) in the 10 minutes before this one. "
     "When all of that holds, decline it as an account takeover and freeze the account. Don't check any further rules.",
     ATO02, "DECLINE", "ACCOUNT_TAKEOVER", True, True),
    ("Keep checking the rest, but first hold it for the analysts as mule activity if both the number of different "
     "accounts that sent transfers to the same payee in the 15 minutes before this one, counting this one, is 3 or more "
     "and the payee is new.",
     {"all": [L("f.senders_15m", "gte", 3), NEW]}, "HOLD", "MULE_ACTIVITY", False, False),
    ("If it is not the case that both the customer's segment is salaried and the amount is less than 1000 Taka, "
     "approve it with no fraud reason and keep checking the rest.",
     {"not": {"all": [L("event.customer.segment", "eq", "SALARIED"), L("event.amount", "lt", 1000)]}},
     "APPROVE", "NONE", False, False),
    ("If either both the card was used online and the merchant's country is something other than \"BD\", or the same "
     "card made 3 or more card payments of 100 Taka or less in the 10 minutes before this one, decline it as card "
     "testing, and don't check any further rules.",
     {"any": [{"all": [L("event.entry_mode", "eq", "ONLINE"), L("event.merchant.country", "neq", "BD")]},
              L("f.small_card_10m", "gte", 3)]}, "DECLINE", "CARD_TESTING", False, True),
    ("If the customer is elderly, and the customer is aged 60 or more, and the memo contains any of these, ignoring case: \"lottery\", \"প্রাইজ\", "
     "or \"KYC\", hold it for the analysts as a social engineering scam, and keep checking the rest.",
     {"all": [L("event.customer.segment", "eq", "ELDERLY"), L("event.customer.age_band", "eq", "60+"),
              L("event.memo", "contains_any", ["lottery", "প্রাইজ", "KYC"])]},
     "HOLD", "SOCIAL_ENGINEERING_SCAM", False, False),
    ("Decline it as a dormant reactivation, and don't check any further rules, when the customer was last active 180 "
     "days or more before tonight and the amount is more than 5 times... no: the amount is more than 20000 Taka.",
     None, "DECLINE", "DORMANT_REACTIVATION", False, True),
    ("If any one of these is true: the rail is none of these: \"NPSB\", \"BEFTN\"; the customer's account was opened "
     "less than 7 days ago; or the payee's account is \"X-771\", hold it for the analysts as mule activity, and keep "
     "checking the rest.",
     {"any": [L("event.rail", "not_in", ["NPSB", "BEFTN"]), L("event.customer.account_age_days", "lt", 7),
              L("event.counterparty.account_id", "eq", "X-771")]}, "HOLD", "MULE_ACTIVITY", False, False),
    ("Approve it with no fraud reason and keep checking the rest if whether the login worked is true.",
     L("event.success", "eq", True), "APPROVE", "NONE", False, False),
    ("If any one of an empty list of conditions is met, which is never true, decline it as mule activity and don't "
     "check any further rules.", {"any": []}, "DECLINE", "MULE_ACTIVITY", False, True),
    ("If the amount is 1000 Taka or more and the hour shown on a clock in Dhaka is at least 1 and no more than 4, hold "
     "it for the analysts as an account takeover, and keep checking the rest.",
     None, "HOLD", "ACCOUNT_TAKEOVER", False, False),
    ("If the customer's latest SIM swap happened 30 minutes ago or less and the customer's latest password reset was "
     "10 minutes ago or less, decline it as an account takeover and freeze the account, and don't check any further "
     "rules.",
     {"all": [L("f.mins_since_sim_swap", "lte", 30), L("f.mins_since_reset", "lte", 10)]},
     "DECLINE", "ACCOUNT_TAKEOVER", True, True),
    ("Hold it for the analysts with no fraud reason, keep checking the rest, if the customer's home district is one of "
     "\"Dhaka\", \"Chattogram\" or \"Sylhet\".",
     L("event.customer.home_geo", "in", ["Dhaka", "Chattogram", "Sylhet"]), "HOLD", "NONE", False, False),
]


@pytest.mark.parametrize("text,when,decision,reason,freeze,stop", CASES)
def test_hard(text, when, decision, reason, freeze, stop):
    got = compile_text(text)
    if when is not None:
        assert got["when"] == when
    assert got["then"] == {"decision": decision, "reason": reason, "freeze": freeze}
    assert got["stop"] == stop


def test_and_between_bounds():
    got = compile_text(CASES[10][0])["when"]
    assert got == {"all": [L("event.amount", "gte", 1000), L("txn.hour", "gte", 1), L("txn.hour", "lte", 4)]}
