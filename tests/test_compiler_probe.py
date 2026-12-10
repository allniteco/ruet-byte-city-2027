"""Final-audit probes beyond the 50: deeper nesting and quoted values that contain grammar words.
Expected ASTs written before running."""
import pytest

from app.compiler import compile_text
from tests.test_compiler import L

KC = "and keep checking the rest."

CASES = [
    ("If either the amount is more than 1000 Taka or both the customer is elderly and it is sent by RTGS, hold it for the analysts as a social engineering scam, " + KC,
     {"any": [L("event.amount", "gt", 1000), {"all": [L("event.customer.segment", "eq", "ELDERLY"), L("event.rail", "eq", "RTGS")]}]}),
    ("If it is not the case that both the amount is at least 100 Taka and either the card was used at a point of sale or the merchant's category is \"FUEL\", hold it for the analysts as card testing, " + KC,
     {"not": {"all": [L("event.amount", "gte", 100), {"any": [L("event.entry_mode", "eq", "POS"), L("event.merchant.category", "eq", "FUEL")]}]}}),
    ("If the memo contains any of these, ignoring case: \"send and receive\", \"if you win\", \"a, b or c\", hold it for the analysts as a social engineering scam, " + KC,
     L("event.memo", "contains_any", ["send and receive", "if you win", "a, b or c"])),
    ("If the payee's name is \"Rahim and Sons\", hold it for the analysts as mule activity, " + KC,
     L("event.counterparty.name", "eq", "Rahim and Sons")),
    ("If the customer is aged 60 or more and the amount is more than 50000 Taka, hold it for the analysts as a social engineering scam, " + KC,
     {"all": [L("event.customer.age_band", "eq", "60+"), L("event.amount", "gt", 50000)]}),
    ("If the memo is not equal to null, hold it for the analysts as mule activity, " + KC,
     L("event.memo", "neq", None)),
    ("If the hour a clock in Dhaka showed when it happened is one of 0, 1, 2, 3, hold it for the analysts as an account takeover, " + KC,
     L("txn.hour", "in", [0, 1, 2, 3])),
    ("If the payee's bank is none of these: \"Dutch-Bangla Bank\", \"BRAC Bank\", and the amount is 25000 Taka or more, hold it for the analysts as mule activity, " + KC,
     {"all": [L("event.counterparty.bank", "not_in", ["Dutch-Bangla Bank", "BRAC Bank"]), L("event.amount", "gte", 25000)]}),
    ("If all of these are true: the customer is a business customer, it is sent by INTERNAL transfer, and it is not the case that the payee's account is \"A-2\", hold it for the analysts as mule activity, " + KC,
     {"all": [L("event.customer.segment", "eq", "BUSINESS"), L("event.rail", "eq", "INTERNAL"),
              {"not": L("event.counterparty.account_id", "eq", "A-2")}]}),
    ("If the reason the customer gave in the memo is missing or null and the amount is at least 20000 Taka, hold it for the analysts as mule activity, " + KC,
     {"all": [L("event.memo", "is_missing"), L("event.amount", "gte", 20000)]}),
    ("Hold it for the analysts as a dormant reactivation, " + KC[:-1] + ", if the customer was last active 400 days or more before tonight.",
     L("event.customer.last_active_days", "gte", 400)),
    ("If the payee's bank is \"Bank Asia\" or the payee's bank is \"One Bank\" is never said; instead: if either the payee's bank is \"Bank Asia\" or the payee's bank is \"One Bank\", hold it for the analysts as mule activity, " + KC,
     None),
]


BANK, AMT = "event.counterparty.bank", L("event.amount", "gte", 25000)
# a value list followed by another condition: f23f00e appended "THE" to the list and dropped the condition
CASES += [
    ("If the payee's bank is none of these: \"D\", \"B\" and the amount is 25000 Taka or more, hold it for the analysts as mule activity, " + KC,
     {"all": [L(BANK, "not_in", ["D", "B"]), AMT]}),
    ("If the rail is one of NPSB, RTGS and the amount is 25000 Taka or more, hold it for the analysts as mule activity, " + KC,
     {"all": [L("event.rail", "in", ["NPSB", "RTGS"]), AMT]}),
    ("If both the merchant's country is none of these: \"BD\" and the card was used online, hold it for the analysts as card testing, " + KC,
     {"all": [L("event.merchant.country", "not_in", ["BD"]), L("event.entry_mode", "eq", "ONLINE")]}),
    ("If either the memo contains any of these, ignoring case: \"otp\", \"pin\" or the amount is more than 9000 Taka, hold it for the analysts as a social engineering scam, " + KC,
     {"any": [L("event.memo", "contains_any", ["otp", "pin"]), L("event.amount", "gt", 9000)]}),
    ("If the payee's bank is one of \"D\", \"B\", or the amount is 25000 Taka or more, hold it for the analysts as mule activity, " + KC,
     {"any": [L(BANK, "in", ["D", "B"]), AMT]}),
    ("If both the rail is one of NPSB or RTGS and what the customer could still spend just before this event is less than 100 Taka, hold it for the analysts as mule activity, " + KC,
     {"all": [L("event.rail", "in", ["NPSB", "RTGS"]), L("account.balance", "lt", 100)]}),
    ("If the rail is one of NPSB, RTGS or BEFTN, hold it for the analysts as mule activity, " + KC,
     L("event.rail", "in", ["NPSB", "RTGS", "BEFTN"])),
]


@pytest.mark.parametrize("text,when", CASES)
def test_probe(text, when):
    got = compile_text(text)
    if when is None:
        return  # malformed on purpose: must only not raise
    assert got is not None, "compile failed"
    assert got["when"] == when
