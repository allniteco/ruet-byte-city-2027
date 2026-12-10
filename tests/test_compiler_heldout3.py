"""Third held-out batch (final audit): 50 wordings and expected ASTs written from Rule Language §1.4-§1.7 and the
§2 keyword table before the compiler was run on them."""
import pytest

from app.compiler import compile_text
from tests.test_compiler import L

OUT = "outgoing payments (transfers, MFS cash-outs, card payments or bill payments)"
KC = "and keep checking the rest."
STOP = "and don't check any further rules."

CASES = [
    # --- nested conditions
    ("If both the amount is at least 30000 Taka and either this customer has never paid the payee before or the bank's analysts have confirmed the payee as a fraudster, decline it as mule activity and freeze the account, " + STOP,
     {"all": [L("event.amount", "gte", 30000), {"any": [L("counterparty.is_new", "eq", True), L("counterparty.confirmed_fraud", "eq", True)]}]},
     "DECLINE", "MULE_ACTIVITY", True, True),
    ("If it is not the case that either it is sent by RTGS or it was made in the customer's usual city or district, hold it for the analysts as an account takeover, " + KC,
     {"not": {"any": [L("event.rail", "eq", "RTGS"), L("txn.geo_is_home", "eq", True)]}}, "HOLD", "ACCOUNT_TAKEOVER", False, False),
    ("If either both the customer is a student and the amount is more than 20000 Taka, or both the customer is elderly and the payee is one this customer has never paid before, hold it for the analysts as a social engineering scam, " + KC,
     {"any": [{"all": [L("event.customer.segment", "eq", "STUDENT"), L("event.amount", "gt", 20000)]},
              {"all": [L("event.customer.segment", "eq", "ELDERLY"), L("counterparty.is_new", "eq", True)]}]},
     "HOLD", "SOCIAL_ENGINEERING_SCAM", False, False),
    ("Decline it as card testing, " + STOP[:-1] + ", if all of these are true: it is a card payment, the card was used online, and any one of these holds: the merchant's country is not equal to \"BD\", or the number of card payments with the same card in the 5 minutes before this one is at least 3.",
     {"all": [L("event.type", "eq", "CARD_TXN"), L("event.entry_mode", "eq", "ONLINE"),
              {"any": [L("event.merchant.country", "neq", "BD"), L("f.card_cnt_5m", "gte", 3)]}]},
     "DECLINE", "CARD_TESTING", False, True),
    ("If either both the amount is more than 5000 Taka and the customer is aged 18-25, or the memo contains any of these, ignoring case: \"crypto\", \"usdt\", hold it for the analysts as a social engineering scam, " + KC,
     {"any": [{"all": [L("event.amount", "gt", 5000), L("event.customer.age_band", "eq", "18-25")]},
              L("event.memo", "contains_any", ["crypto", "usdt"])]},
     "HOLD", "SOCIAL_ENGINEERING_SCAM", False, False),
    ("If both the amount is 10000 Taka or more and it is not the case that the payee's bank is one of \"Sonali Bank\", \"Janata Bank\", hold it for the analysts as mule activity, " + KC,
     {"all": [L("event.amount", "gte", 10000), {"not": L("event.counterparty.bank", "in", ["Sonali Bank", "Janata Bank"])}]},
     "HOLD", "MULE_ACTIVITY", False, False),
    ("Hold it for the analysts as an account takeover and keep checking the rest when three things are true: the customer's latest SIM swap was less than 30 minutes ago, the amount is at least 5000 Taka, and either it is sent by NPSB or it is sent by BEFTN.",
     {"all": [L("f.mins_since_sim_swap", "lt", 30), L("event.amount", "gte", 5000),
              {"any": [L("event.rail", "eq", "NPSB"), L("event.rail", "eq", "BEFTN")]}]},
     "HOLD", "ACCOUNT_TAKEOVER", False, False),
    ("If it is not the case that all of these are true: the customer is salaried, the customer's account is at least 365 days old, and the hour a clock in Dhaka showed when it happened is at least 9, hold it for the analysts as an account takeover, " + KC,
     {"not": {"all": [L("event.customer.segment", "eq", "SALARIED"), L("event.customer.account_age_days", "gte", 365),
                      L("txn.hour", "gte", 9)]}},
     "HOLD", "ACCOUNT_TAKEOVER", False, False),
    ("If all of an empty list of conditions are met, which is always true, approve it with no fraud reason, " + KC,
     {"all": []}, "APPROVE", "NONE", False, False),
    ("If the merchant's category is one of an empty list of values, which is never true, decline it as card testing, " + STOP,
     L("event.merchant.category", "in", []), "DECLINE", "CARD_TESTING", False, True),
    ("If the merchant's country is none of these: \"BD\", hold it for the analysts as card testing, " + KC,
     L("event.merchant.country", "not_in", ["BD"]), "HOLD", "CARD_TESTING", False, False),
    # --- feature ambiguity (near-identical keyword pairs)
    ("If the number of different accounts that sent transfers to the same payee account in the 60 minutes before this one, counting this one if it qualifies, is 4 or more, hold it for the analysts as mule activity, " + KC,
     L("f.senders_to_cp_60m", "gte", 4), "HOLD", "MULE_ACTIVITY", False, False),
    ("If the number of different accounts that sent transfers to the same payee account in the 30 minutes before this one, counting this one if it qualifies, is 3 or more, hold it for the analysts as mule activity, " + KC,
     L("f.cp_senders_30m", "gte", 3), "HOLD", "MULE_ACTIVITY", False, False),
    ("If the number of card payments of 100 Taka or less with the same card in the 10 minutes before this one is at least 3, decline it as card testing, " + STOP,
     L("f.small_card_10m", "gte", 3), "DECLINE", "CARD_TESTING", False, True),
    ("If the number of card payments with the same card in the 10 minutes before this one is at least 3, decline it as card testing, " + STOP,
     L("f.card_count_10m", "gte", 3), "DECLINE", "CARD_TESTING", False, True),
    ("If the largest card payment with the same card in the 120 minutes before this one, counting this one if it qualifies, is more than 40000 Taka, hold it for the analysts as card testing, " + KC,
     L("f.card_max_120m", "gt", 40000), "HOLD", "CARD_TESTING", False, False),
    ("If the largest card payment with the same card in the 30 minutes before this one is more than 40000 Taka, hold it for the analysts as card testing, " + KC,
     L("f.card_max_30m", "gt", 40000), "HOLD", "CARD_TESTING", False, False),
    ("If the number of MFS cash-outs by this customer in the 60 minutes before this one is 4 or more, hold it for the analysts as mule activity, " + KC,
     L("f.cash_count_60m", "gte", 4), "HOLD", "MULE_ACTIVITY", False, False),
    ("If the number of MFS cash-outs from this account in the 10 minutes before this one is 2 or more, hold it for the analysts as mule activity, " + KC,
     L("f.cashouts_10m", "gte", 2), "HOLD", "MULE_ACTIVITY", False, False),
    ("If the largest MFS cash-out from this account in the 45 minutes before this one is at least 20000 Taka, hold it for the analysts as mule activity, " + KC,
     L("f.cash_max_45m", "gte", 20000), "HOLD", "MULE_ACTIVITY", False, False),
    ("If the memo of the latest earlier transfer from this account contains any of these, ignoring case: \"lottery\", hold it for the analysts as a social engineering scam, " + KC,
     L("f.last_memo", "contains_any", ["lottery"]), "HOLD", "SOCIAL_ENGINEERING_SCAM", False, False),
    ("If the number of failed logins on the same device in the 30 minutes before this one is at least 5, decline it as an account takeover, " + STOP,
     L("f.dev_fail_30m", "gte", 5), "DECLINE", "ACCOUNT_TAKEOVER", False, True),
    ("If the number of failed logins by this customer in the 30 minutes before this one is at least 5, decline it as an account takeover, " + STOP,
     L("f.failed_logins_30m", "gte", 5), "DECLINE", "ACCOUNT_TAKEOVER", False, True),
    ("If the number of failed logins by this customer in the 25 minutes before this one is 3 or more, hold it for the analysts as an account takeover, " + KC,
     L("f.failed_25m", "gte", 3), "HOLD", "ACCOUNT_TAKEOVER", False, False),
    ("If the number of failed logins by this customer in the 15 minutes before this one is 3 or more, decline it as an account takeover, " + STOP,
     L("x.unknown", "gte", 3), "DECLINE", "ACCOUNT_TAKEOVER", False, True),
    ("If the number of different devices this customer logged in from in the 60 minutes before this one is 3 or more, hold it for the analysts as an account takeover, " + KC,
     L("f.devices_60m", "gte", 3), "HOLD", "ACCOUNT_TAKEOVER", False, False),
    ("If the number of different customers who logged in or made transfers on the same device in the 60 minutes before this one is at least 2, hold it for the analysts as mule activity, " + KC,
     L("f.dev_people_60m", "gte", 2), "HOLD", "MULE_ACTIVITY", False, False),
    (f"If the total amount of the account's {OUT} in the 15 minutes before this one is more than 30000 Taka, hold it for the analysts as mule activity, " + KC,
     L("f.out_sum_15m", "gt", 30000), "HOLD", "MULE_ACTIVITY", False, False),
    (f"If the total amount of the account's {OUT} in the 30 minutes before this one is more than 30000 Taka, hold it for the analysts as mule activity, " + KC,
     L("f.out_sum_30m", "gt", 30000), "HOLD", "MULE_ACTIVITY", False, False),
    (f"If the total amount of the account's {OUT} in the 45 minutes before this one is more than 30000 Taka, hold it for the analysts as mule activity, " + KC,
     L("x.unknown", "gt", 30000), "HOLD", "MULE_ACTIVITY", False, False),
    (f"If the number of the account's {OUT} in the 25 minutes before this one is 5 or more, hold it for the analysts as mule activity, " + KC,
     L("f.out_count_25m", "gte", 5), "HOLD", "MULE_ACTIVITY", False, False),
    ("If the number of bill payments from this account in the 20 minutes before this one is at least 3, hold it for the analysts as an account takeover, " + KC,
     L("f.bills_20m", "gte", 3), "HOLD", "ACCOUNT_TAKEOVER", False, False),
    ("If the number of card payments with the same card in the 15 minutes before this one is more than 4, decline it as card testing, " + STOP,
     L("f.card_txn_15m", "gt", 4), "DECLINE", "CARD_TESTING", False, True),
    ("If the number of card payments with the same card in the 30 minutes before this one is more than 4, decline it as card testing, " + STOP,
     L("f.card_30m", "gt", 4), "DECLINE", "CARD_TESTING", False, True),
    ("If the account's latest earlier outgoing payment (a transfer, MFS cash-out, card payment or bill payment) was less than 2 minutes ago, hold it for the analysts as mule activity, " + KC,
     L("f.mins_since_out", "lt", 2), "HOLD", "MULE_ACTIVITY", False, False),
    ("If the customer's latest password reset was 15 minutes ago or less, hold it for the analysts as an account takeover, " + KC,
     L("f.mins_since_reset", "lte", 15), "HOLD", "ACCOUNT_TAKEOVER", False, False),
    ("If the customer's latest device change was less than 60 minutes ago, hold it for the analysts as an account takeover, " + KC,
     L("f.mins_since_device_change", "lt", 60), "HOLD", "ACCOUNT_TAKEOVER", False, False),
    ("If the amount as a percentage of the customer's average monthly outgoing amount is 300 or more, hold it for the analysts as a social engineering scam, " + KC,
     L("txn.amount_pct_of_monthly_avg", "gte", 300), "HOLD", "SOCIAL_ENGINEERING_SCAM", False, False),
    ("If the number of days since this customer first paid the payee is less than 3, hold it for the analysts as mule activity, " + KC,
     L("counterparty.first_seen_days", "lt", 3), "HOLD", "MULE_ACTIVITY", False, False),
    ("If what the customer could still spend from the account just before this event is 1000 Taka or less, decline it as a dormant reactivation, " + STOP,
     L("account.balance", "lte", 1000), "DECLINE", "DORMANT_REACTIVATION", False, True),
    # --- strict types
    ("If the hour a clock in Dhaka showed when it happened equals the string \"23\", hold it for the analysts as an account takeover, " + KC,
     L("txn.hour", "eq", "23"), "HOLD", "ACCOUNT_TAKEOVER", False, False),
    ("If the number of days since the customer's account was opened is one of the number 30, the string \"30\", null, approve it with no fraud reason, " + KC,
     L("event.customer.account_age_days", "in", [30, "30", None]), "APPROVE", "NONE", False, False),
    ("If whether this customer has never paid the payee before is the string \"true\", hold it for the analysts as mule activity, " + KC,
     L("counterparty.is_new", "eq", "true"), "HOLD", "MULE_ACTIVITY", False, False),
    ("If the payee's account is missing or null, hold it for the analysts as mule activity, " + KC,
     L("event.counterparty.account_id", "is_missing"), "HOLD", "MULE_ACTIVITY", False, False),
    ("If whether the bank's analysts have confirmed the payee as a fraudster is false, approve it with no fraud reason, " + KC,
     L("counterparty.confirmed_fraud", "eq", False), "APPROVE", "NONE", False, False),
    ("If the amount is something other than 500, hold it for the analysts as card testing, " + KC,
     L("event.amount", "neq", 500), "HOLD", "CARD_TESTING", False, False),
    ("If the customer's average monthly outgoing amount is less than -1, decline it as mule activity, " + STOP,
     L("event.customer.avg_monthly_out", "lt", -1), "DECLINE", "MULE_ACTIVITY", False, True),
    # --- sentence order and mixed groups
    ("Decline it as a dormant reactivation and freeze the account if both the customer was last active 365 days or more before tonight and the payee was added as a beneficiary by this customer 5 minutes ago or less. Don't check any further rules.",
     {"all": [L("event.customer.last_active_days", "gte", 365), L("counterparty.mins_since_beneficiary_add", "lte", 5)]},
     "DECLINE", "DORMANT_REACTIVATION", True, True),
    ("If any one of these holds: the method of the customer's latest password reset is \"CALL_CENTER\", the new device from the customer's latest device change is missing or null, or the customer's latest successful login was more than 120 minutes ago, hold it for the analysts as an account takeover, " + KC,
     {"any": [L("f.last_reset_method", "eq", "CALL_CENTER"), L("f.new_device", "is_missing"), L("f.mins_since_login", "gt", 120)]},
     "HOLD", "ACCOUNT_TAKEOVER", False, False),
    ("If both the total amount of this customer's transfers or logins in the 60 minutes before this one is at least 100000 Taka and the total amount of this account's transfers to payees the customer had never paid before in the 90 minutes before this one is more than 50000 Taka, decline it as an account takeover, " + STOP,
     {"all": [L("f.cust_amt_60m", "gte", 100000), L("f.out_new_sum_90m", "gt", 50000)]},
     "DECLINE", "ACCOUNT_TAKEOVER", False, True),
]


def test_case_count():
    assert len(CASES) == 50


@pytest.mark.parametrize("text,when,decision,reason,freeze,stop", CASES)
def test_heldout3(text, when, decision, reason, freeze, stop):
    got = compile_text(text)
    assert got is not None, "compile failed"
    assert got["when"] == when
    assert got["then"] == {"decision": decision, "reason": reason, "freeze": freeze}
    assert got["stop"] == stop
