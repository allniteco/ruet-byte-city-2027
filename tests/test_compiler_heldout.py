"""Held-out wordings written from Rule Language §1.7 and §2 only (expected ASTs derived from the table)."""
import pytest

from app.compiler import compile_text
from tests.test_compiler import L

OUT = "outgoing payments (transfers, MFS cash-outs, card payments or bill payments)"
H = ("HOLD", "ACCOUNT_TAKEOVER", False, False)

CASES = [
    # outcome first, condition last, two sentences
    ("Hold it for the analysts as an account takeover. Do this when the customer's latest password reset was 15 minutes ago or less. Keep checking the rest.",
     L("f.mins_since_reset", "lte", 15), *H),
    ("Decline it as mule activity and freeze the account whenever the number of different accounts that sent transfers to this same payee account in the 30 minutes before this one, counting this one if it qualifies, is 5 or more. Don't check any further rules.",
     L("f.cp_senders_30m", "gte", 5), "DECLINE", "MULE_ACTIVITY", True, True),
    (f"When the total amount of the account's {OUT} in the 60 minutes before this one is more than 200000 Taka, hold it for the analysts as mule activity, and keep checking the rest.",
     L("f.out_sum_60m", "gt", 200000), "HOLD", "MULE_ACTIVITY", False, False),
    (f"If the account made 4 or more {OUT} in the 20 minutes before this one, hold it for the analysts as card testing, and keep checking the rest.",
     L("f.out_count_20m", "gte", 4), "HOLD", "CARD_TESTING", False, False),
    (f"If the account made 6 or more {OUT} in the 25 minutes before this one, hold it for the analysts as card testing, and keep checking the rest.",
     L("f.out_count_25m", "gte", 6), "HOLD", "CARD_TESTING", False, False),
    (f"If the total of the account's {OUT} in the 15 minutes before this one is 80000 Taka or more, decline it as mule activity, and don't check any further rules.",
     L("f.out_sum_15m", "gte", 80000), "DECLINE", "MULE_ACTIVITY", False, True),
    ("If the customer failed to log in 3 or more times in the 30 minutes before this event, hold it for the analysts as an account takeover, and keep checking the rest.",
     L("f.failed_logins_30m", "gte", 3), *H),
    ("If the customer failed to log in at least 4 times in the 60 minutes before this event, decline it as an account takeover and freeze the account, and don't check any further rules.",
     L("f.failed_logins_60m", "gte", 4), "DECLINE", "ACCOUNT_TAKEOVER", True, True),
    ("If the customer failed to log in 2 or more times in the 15 minutes before this event, hold it for the analysts as an account takeover, and keep checking the rest.",
     L("x.unknown", "gte", 2), *H),
    # built-ins
    ("Approve it with no fraud reason and keep checking the rest if the amount is less than 20 percent of the customer's average monthly outgoing amount, that is, the amount as a percentage of the customer's average monthly outgoing amount is less than 20.",
     L("txn.amount_pct_of_monthly_avg", "lt", 20), "APPROVE", "NONE", False, False),
    ("If it was made away from the customer's usual city or district, so whether it was made in the customer's home city is false, hold it for the analysts as an account takeover, and keep checking the rest.",
     L("txn.geo_is_home", "eq", False), *H),
    ("If the payee was first paid by the customer more than 365 days ago, approve it with no fraud reason, and keep checking the rest.",
     L("counterparty.first_seen_days", "gt", 365), "APPROVE", "NONE", False, False),
    ("If the customer could still spend less than 1000 Taka from the account just before this payment, hold it for the analysts as a social engineering scam, and keep checking the rest.",
     L("account.balance", "lt", 1000), "HOLD", "SOCIAL_ENGINEERING_SCAM", False, False),
    ("If the analysts have confirmed the payee as a fraudster is false, approve it with no fraud reason, and keep checking the rest.",
     L("counterparty.confirmed_fraud", "eq", False), "APPROVE", "NONE", False, False),
    ("If whether the payee is new equals the string \"true\", decline it as mule activity, and don't check any further rules.",
     L("counterparty.is_new", "eq", "true"), "DECLINE", "MULE_ACTIVITY", False, True),
    # enums in words
    ("If the customer is a student and it is sent by BEFTN, hold it for the analysts as mule activity, and keep checking the rest.",
     {"all": [L("event.customer.segment", "eq", "STUDENT"), L("event.rail", "eq", "BEFTN")]}, "HOLD", "MULE_ACTIVITY", False, False),
    ("If the customer is aged 18 to 25 and the card was used at a point of sale, hold it for the analysts as card testing, and keep checking the rest.",
     {"all": [L("event.customer.age_band", "eq", "18-25"), L("event.entry_mode", "eq", "POS")]}, "HOLD", "CARD_TESTING", False, False),
    ("If the customer's segment is none of these: \"GENERAL\", \"BUSINESS\", approve it with no fraud reason, and keep checking the rest.",
     L("event.customer.segment", "not_in", ["GENERAL", "BUSINESS"]), "APPROVE", "NONE", False, False),
    ("If the rail is INTERNAL, approve it with no fraud reason, and don't check any further rules.",
     L("event.rail", "eq", "INTERNAL"), "APPROVE", "NONE", False, True),
    ("If the customer belongs to an expat family, hold it for the analysts as a social engineering scam, and keep checking the rest.",
     L("event.customer.segment", "eq", "EXPAT_FAMILY"), "HOLD", "SOCIAL_ENGINEERING_SCAM", False, False),
    ("If the customer is aged 46 to 59, hold it for the analysts as a social engineering scam, and keep checking the rest.",
     L("event.customer.age_band", "eq", "46-59"), "HOLD", "SOCIAL_ENGINEERING_SCAM", False, False),
    # strings, missing, contains
    ("If the memo is missing or null and the amount is 25000 Taka or more, hold it for the analysts as mule activity, and keep checking the rest.",
     {"all": [L("event.memo", "is_missing"), L("event.amount", "gte", 25000)]}, "HOLD", "MULE_ACTIVITY", False, False),
    ("If the memo contains any of these, ignoring case: \"\", decline it as mule activity, and don't check any further rules.",
     L("event.memo", "contains_any", [""]), "DECLINE", "MULE_ACTIVITY", False, True),
    ("If the payee's name is \"  Karim  Store \", decline it as mule activity, and don't check any further rules.",
     L("event.counterparty.name", "eq", "  Karim  Store "), "DECLINE", "MULE_ACTIVITY", False, True),
    ("If the merchant's category is one of \"BETTING\", \"CRYPTO\" or \"GIFT_CARDS\", decline it as card testing, and don't check any further rules.",
     L("event.merchant.category", "in", ["BETTING", "CRYPTO", "GIFT_CARDS"]), "DECLINE", "CARD_TESTING", False, True),
    ("If the remittance came from \"MY\", approve it with no fraud reason, and keep checking the rest.",
     L("event.source_country", "eq", "MY"), "APPROVE", "NONE", False, False),
    # structure
    ("If any one of these is true: the amount is more than 100000 Taka, the customer was last active 400 days or more before tonight, or the account was opened less than 3 days ago, then hold it for the analysts as a dormant reactivation, and keep checking the rest.",
     {"any": [L("event.amount", "gt", 100000), L("event.customer.last_active_days", "gte", 400), L("event.customer.account_age_days", "lt", 3)]},
     "HOLD", "DORMANT_REACTIVATION", False, False),
    ("Decline it as an account takeover and don't check any further rules if it is not the case that either the customer's latest successful login was 30 minutes ago or less or the customer's latest device change was 30 minutes ago or less.",
     {"not": {"any": [L("f.mins_since_login", "lte", 30), L("f.mins_since_device_change", "lte", 30)]}}, "DECLINE", "ACCOUNT_TAKEOVER", False, True),
    ("If both the customer is elderly and either the payee is new or the amount is 40000 Taka or more, hold it for the analysts as a social engineering scam, and keep checking the rest.",
     {"all": [L("event.customer.segment", "eq", "ELDERLY"), {"any": [L("counterparty.is_new", "eq", True), L("event.amount", "gte", 40000)]}]},
     "HOLD", "SOCIAL_ENGINEERING_SCAM", False, False),
    ("If all of these are true: the amount is at least 5000 Taka, the amount is no more than 9999 Taka, and the hour a clock in Dhaka showed is less than 5, hold it for the analysts as mule activity, and keep checking the rest.",
     {"all": [L("event.amount", "gte", 5000), L("event.amount", "lte", 9999), L("txn.hour", "lt", 5)]}, "HOLD", "MULE_ACTIVITY", False, False),
    ("If none of an empty list of conditions... no: if any one of an empty list of conditions is met, which is never true, approve it with no fraud reason, and keep checking the rest.",
     None, "APPROVE", "NONE", False, False),
    ("If the rail is none of an empty list of values, which is always true, approve it with no fraud reason, and keep checking the rest.",
     L("event.rail", "not_in", []), "APPROVE", "NONE", False, False),
    # features with different wording
    ("If the largest MFS cash-out of this account in the 45 minutes before this one is more than 30000 Taka, hold it for the analysts as mule activity, and keep checking the rest.",
     L("f.cash_max_45m", "gt", 30000), "HOLD", "MULE_ACTIVITY", False, False),
    ("If this customer's latest SIM swap was 5 minutes ago or less, decline it as an account takeover and freeze the account, and don't check any further rules.",
     L("f.mins_since_sim_swap", "lte", 5), "DECLINE", "ACCOUNT_TAKEOVER", True, True),
    ("If the number of different devices the customer logged in from in the 60 minutes before this one is more than 2, hold it for the analysts as an account takeover, and keep checking the rest.",
     L("f.devices_60m", "gt", 2), *H),
    ("If the number of failed logins on the same device in the 30 minutes before this one is 3 or more, hold it for the analysts as an account takeover, and keep checking the rest.",
     L("f.dev_fail_30m", "gte", 3), *H),
    ("If the memo of the account's latest earlier transfer is \"test\", hold it for the analysts as mule activity, and keep checking the rest.",
     L("f.last_memo", "eq", "test"), "HOLD", "MULE_ACTIVITY", False, False),
    ("If the new device from the customer's latest device change is something other than the device used for this one... no: if the new device from the customer's latest device change is \"D-1\", hold it for the analysts as an account takeover, and keep checking the rest.",
     None, *H),
    ("If the largest card payment on the same card in the 120 minutes before this one, counting this one if it qualifies, is more than 25000 Taka, hold it for the analysts as card testing, and keep checking the rest.",
     L("f.card_max_120m", "gt", 25000), "HOLD", "CARD_TESTING", False, False),
    ("If the number of card payments made with the same card in the 15 minutes before this one is more than 4, decline it as card testing, and don't check any further rules.",
     L("f.card_txn_15m", "gt", 4), "DECLINE", "CARD_TESTING", False, True),
    ("If the latest of the account's outgoing payments (transfers, MFS cash-outs, card payments or bill payments) was less than 1 minutes ago, hold it for the analysts as card testing, and keep checking the rest.",
     L("f.mins_since_out", "lt", 1), "HOLD", "CARD_TESTING", False, False),
    ("If the number of the account's bill payments in the 20 minutes before this one is 3 or more, hold it for the analysts as card testing, and keep checking the rest.",
     L("f.bills_20m", "gte", 3), "HOLD", "CARD_TESTING", False, False),
    ("If the number of MFS cash-outs from this account in the 10 minutes before this one is 3 or more, hold it for the analysts as mule activity, and keep checking the rest.",
     L("f.cashouts_10m", "gte", 3), "HOLD", "MULE_ACTIVITY", False, False),
    ("If the customer has made 3 or more MFS cash-outs in the 60 minutes before this one, hold it for the analysts as mule activity, and keep checking the rest.",
     L("f.cash_count_60m", "gte", 3), "HOLD", "MULE_ACTIVITY", False, False),
]


@pytest.mark.parametrize("text,when,decision,reason,freeze,stop", CASES)
def test_heldout(text, when, decision, reason, freeze, stop):
    got = compile_text(text)
    if when is not None:
        assert got["when"] == when
    assert got["then"] == {"decision": decision, "reason": reason, "freeze": freeze}
    assert got["stop"] == stop
