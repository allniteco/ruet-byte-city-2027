"""Second held-out batch: wordings written from Rule Language §1.7 / §2 before running the compiler."""
import pytest

from app.compiler import compile_text
from tests.test_compiler import L

OUT = "outgoing payments (transfers, MFS cash-outs, card payments or bill payments)"

CASES = [
    # spoken lists and group intros
    ("Hold it for the analysts as mule activity when two things are both true: the amount is 20000 Taka or more, and the payee is one the customer has never paid before. Keep checking the rest.",
     {"all": [L("event.amount", "gte", 20000), L("counterparty.is_new", "eq", True)]}, "HOLD", "MULE_ACTIVITY", False, False),
    ("If any one of these holds: the card was used online, or the merchant's country is something other than \"BD\", hold it for the analysts as card testing, and keep checking the rest.",
     {"any": [L("event.entry_mode", "eq", "ONLINE"), L("event.merchant.country", "neq", "BD")]}, "HOLD", "CARD_TESTING", False, False),
    ("Decline it as a dormant reactivation and freeze the account if all of these are true: the customer was last active 180 days or more before tonight, the amount is more than 10000 Taka, and it is sent by NPSB. Don't check any further rules.",
     {"all": [L("event.customer.last_active_days", "gte", 180), L("event.amount", "gt", 10000), L("event.rail", "eq", "NPSB")]},
     "DECLINE", "DORMANT_REACTIVATION", True, True),
    ("If either the amount is less than -5 or the amount is more than 9999999999, approve it with no fraud reason, and keep checking the rest.",
     {"any": [L("event.amount", "lt", -5), L("event.amount", "gt", 9999999999)]}, "APPROVE", "NONE", False, False),
    ("If it is not the case that the merchant's category is \"GROCERY\", hold it for the analysts as card testing, and keep checking the rest.",
     {"not": L("event.merchant.category", "eq", "GROCERY")}, "HOLD", "CARD_TESTING", False, False),
    ("If both the customer is elderly and the memo contains any of these, ignoring case: \"OTP\", \"পুরস্কার\", \"bKash agent\", hold it for the analysts as a social engineering scam, and keep checking the rest.",
     {"all": [L("event.customer.segment", "eq", "ELDERLY"), L("event.memo", "contains_any", ["OTP", "পুরস্কার", "bKash agent"])]},
     "HOLD", "SOCIAL_ENGINEERING_SCAM", False, False),
    # typed values
    ("If the amount equals the string \"5000\", decline it as mule activity, and don't check any further rules.",
     L("event.amount", "eq", "5000"), "DECLINE", "MULE_ACTIVITY", False, True),
    ("If the customer's average monthly outgoing amount is the number 0, hold it for the analysts as mule activity, and keep checking the rest.",
     L("event.customer.avg_monthly_out", "eq", 0), "HOLD", "MULE_ACTIVITY", False, False),
    ("If whether the place is the customer's home is the string \"false\", approve it with no fraud reason, and keep checking the rest.",
     L("txn.geo_is_home", "eq", "false"), "APPROVE", "NONE", False, False),
    ("If the payee's bank is one of \"City Bank\", the number 7, true, hold it for the analysts as mule activity, and keep checking the rest.",
     L("event.counterparty.bank", "in", ["City Bank", 7, True]), "HOLD", "MULE_ACTIVITY", False, False),
    # features, alternative wording
    ("If, in the 60 minutes before this event, the largest transfer this account sent is 50000 Taka or more, hold it for the analysts as an account takeover, and keep checking the rest.",
     L("f.tr_max_60m", "gte", 50000), "HOLD", "ACCOUNT_TAKEOVER", False, False),
    ("If the same device was used for 2 or more transfers or MFS cash-outs of at least 10000 Taka each in the 60 minutes before this one, decline it as mule activity, and don't check any further rules.",
     L("f.dev_big_60m", "gte", 2), "DECLINE", "MULE_ACTIVITY", False, True),
    ("If the number of different customers who logged in or sent transfers from the same device in the 60 minutes before this one is more than 1, hold it for the analysts as mule activity, and keep checking the rest.",
     L("f.dev_people_60m", "gt", 1), "HOLD", "MULE_ACTIVITY", False, False),
    ("If the total amount of transfers or logins of this customer in the 60 minutes before this one is at least 90000 Taka, hold it for the analysts as an account takeover, and keep checking the rest.",
     L("f.cust_amt_60m", "gte", 90000), "HOLD", "ACCOUNT_TAKEOVER", False, False),
    ("If the number of different MFS agents that paid cash-outs of this account in the 90 minutes before this one, counting this one if it qualifies, is 3 or more, hold it for the analysts as mule activity, and keep checking the rest.",
     L("f.agents_90m", "gte", 3), "HOLD", "MULE_ACTIVITY", False, False),
    ("If the number of different accounts that sent transfers to the same payee account in the 60 minutes before this one, this one not counted, is 3 or more, hold it for the analysts as mule activity, and keep checking the rest.",
     L("f.payers_60m", "gte", 3), "HOLD", "MULE_ACTIVITY", False, False),
    ("If the number of different accounts that sent transfers to the same payee account in the 15 minutes before this one, counting this one if it qualifies, is 2 or more, hold it for the analysts as mule activity, and keep checking the rest.",
     L("f.senders_15m", "gte", 2), "HOLD", "MULE_ACTIVITY", False, False),
    (f"If the number of the account's {OUT} in the 60 minutes before this one is 8 or more, hold it for the analysts as mule activity, and keep checking the rest.",
     L("f.out_cnt_60m", "gte", 8), "HOLD", "MULE_ACTIVITY", False, False),
    (f"If the total amount of the account's {OUT} in the 30 minutes before this one, counting this one if it qualifies, is more than 75000 Taka, hold it for the analysts as mule activity, and keep checking the rest.",
     L("f.out_sum_30m_inc", "gt", 75000), "HOLD", "MULE_ACTIVITY", False, False),
    (f"If the total amount of the account's {OUT} in the 90 minutes before this one is more than 150000 Taka, hold it for the analysts as mule activity, and keep checking the rest.",
     L("f.out_sum_90m", "gt", 150000), "HOLD", "MULE_ACTIVITY", False, False),
    (f"If the number of the account's {OUT} in the 45 minutes before this one is 3 or more, hold it for the analysts as mule activity, and keep checking the rest.",
     L("x.unknown", "gte", 3), "HOLD", "MULE_ACTIVITY", False, False),
    ("If the total amount of this account's transfers to payees the customer had never paid before, in the 90 minutes before this one, is more than 60000 Taka, hold it for the analysts as a social engineering scam, and keep checking the rest.",
     L("f.out_new_sum_90m", "gt", 60000), "HOLD", "SOCIAL_ENGINEERING_SCAM", False, False),
    ("If the number of card payments with the same card in the 5 minutes before this one is 2 or more, decline it as card testing, and don't check any further rules.",
     L("f.card_cnt_5m", "gte", 2), "DECLINE", "CARD_TESTING", False, True),
    ("If the number of card payments with the same card in the 30 minutes before this one is more than 10, decline it as card testing, and don't check any further rules.",
     L("f.card_30m", "gt", 10), "DECLINE", "CARD_TESTING", False, True),
    ("If the largest card payment with the same card in the 30 minutes before this one is less than 200 Taka, hold it for the analysts as card testing, and keep checking the rest.",
     L("f.card_max_30m", "lt", 200), "HOLD", "CARD_TESTING", False, False),
    ("If the number of card payments of 100 Taka or less with the same card in the 10 minutes before this one is 2 or more, decline it as card testing, and don't check any further rules.",
     L("f.small_card_10m", "gte", 2), "DECLINE", "CARD_TESTING", False, True),
    ("If the number of failed logins of the customer in the 25 minutes before this one is 5 or more, hold it for the analysts as an account takeover, and keep checking the rest.",
     L("f.failed_25m", "gte", 5), "HOLD", "ACCOUNT_TAKEOVER", False, False),
    ("If the number of failed logins of the customer in the 20 minutes before this one is 1 or more, hold it for the analysts as an account takeover, and keep checking the rest.",
     L("f.failed_logins_20m", "gte", 1), "HOLD", "ACCOUNT_TAKEOVER", False, False),
    ("If the memo of the latest earlier transfer or MFS cash-out from this account contains any of these, ignoring case: \"loan\", \"ধার\", hold it for the analysts as a social engineering scam, and keep checking the rest.",
     L("f.last_out_memo", "contains_any", ["loan", "ধার"]), "HOLD", "SOCIAL_ENGINEERING_SCAM", False, False),
    ("If the method of the customer's latest password reset is missing or null, approve it with no fraud reason, and keep checking the rest.",
     L("f.last_reset_method", "is_missing"), "APPROVE", "NONE", False, False),
    ("If the customer's latest failed login was less than 5 minutes ago, decline it as an account takeover, and don't check any further rules.",
     L("f.mins_since_fail", "lt", 5), "DECLINE", "ACCOUNT_TAKEOVER", False, True),
    ("If the customer's latest successful login was 2 minutes ago or less, hold it for the analysts as an account takeover, and keep checking the rest.",
     L("f.mins_since_login", "lte", 2), "HOLD", "ACCOUNT_TAKEOVER", False, False),
    ("If the new device from the customer's latest device change is one of \"D-7\", \"D-8\", hold it for the analysts as an account takeover, and keep checking the rest.",
     L("f.new_device", "in", ["D-7", "D-8"]), "HOLD", "ACCOUNT_TAKEOVER", False, False),
    ("If the payee was added as a beneficiary by this customer less than 10 minutes ago, hold it for the analysts as an account takeover, and keep checking the rest.",
     L("counterparty.mins_since_beneficiary_add", "lt", 10), "HOLD", "ACCOUNT_TAKEOVER", False, False),
    # event fields
    ("If the card used is \"K-99\", decline it as card testing, and don't check any further rules.",
     L("event.card_id", "eq", "K-99"), "DECLINE", "CARD_TESTING", False, True),
    ("If the merchant is \"M-404\", decline it as card testing, and don't check any further rules.",
     L("event.merchant.id", "eq", "M-404"), "DECLINE", "CARD_TESTING", False, True),
    ("If the device used is \"D-ff02\", hold it for the analysts as an account takeover, and keep checking the rest.",
     L("event.device_id", "eq", "D-ff02"), "HOLD", "ACCOUNT_TAKEOVER", False, False),
    ("If the place where it was made is something other than the customer's usual city or district, that is, the place is not equal to \"Rajshahi\", hold it for the analysts as an account takeover, and keep checking the rest.",
     None, "HOLD", "ACCOUNT_TAKEOVER", False, False),
    ("If the payee's account is \"X-771\", decline it as mule activity and freeze the account, and don't check any further rules.",
     L("event.counterparty.account_id", "eq", "X-771"), "DECLINE", "MULE_ACTIVITY", True, True),
    ("If the date this customer first paid this payee is \"2026-12-01\", hold it for the analysts as mule activity, and keep checking the rest.",
     L("event.counterparty.first_seen", "eq", "2026-12-01"), "HOLD", "MULE_ACTIVITY", False, False),
    ("If it is a card payment, approve it with no fraud reason, and keep checking the rest.",
     L("event.type", "eq", "CARD_TXN"), "APPROVE", "NONE", False, False),
    ("If this event is a bill payment and the kind of bill is \"GAS\", approve it with no fraud reason, and keep checking the rest.",
     {"all": [L("event.type", "eq", "BILL_PAY"), L("event.biller_category", "eq", "GAS")]}, "APPROVE", "NONE", False, False),
]


@pytest.mark.parametrize("text,when,decision,reason,freeze,stop", CASES)
def test_heldout2(text, when, decision, reason, freeze, stop):
    got = compile_text(text)
    if when is not None:
        assert got["when"] == when
    assert got["then"] == {"decision": decision, "reason": reason, "freeze": freeze}
    assert got["stop"] == stop
