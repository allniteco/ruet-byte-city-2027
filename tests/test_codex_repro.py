"""Regression tests for the nine reproductions of the independent Codex audit of f23f00e."""
import asyncio

import pytest

from app.compiler import compile_text
from tests.helpers import cust, post, ruleset, start, transfer
from tests.test_compiler import L

THEN = " then decline it as mule activity and don't check any further rules."

COMPILE = [
    ('If the memo is one of these: "rent" and the amount is at least 5000,',
     {"all": [L("event.memo", "in", ["rent"]), L("event.amount", "gte", 5000)]}),
    ("If this event is one of these: a transfer,", L("event.type", "in", ["TRANSFER"])),
    ("If the number of earlier transfers or MFS cash-outs of the same device whose amount is at least 10000 and whose "
     "time is in the 60 minutes before this event is at least 1,", L("f.dev_big_60m", "gte", 1)),
    ("If the number of earlier card payments of the same card in the 10 minutes before this event is at least 100,",
     L("f.card_count_10m", "gte", 100)),
    ("If the number of earlier successful logins of the same customer in the 45 minutes before this event is at least 1,",
     L("x.unknown", "gte", 1)),
    ("If the customer's usual city or district is missing or null,", L("event.customer.home_geo", "is_missing")),
]


@pytest.mark.parametrize("cond,when", COMPILE)
def test_codex_compile(cond, when):
    assert compile_text(cond + THEN)["when"] == when


def test_duplicate_with_unlisted_field_is_same_payload(client):
    async def go():
        await post(client, start("DU", {"A-1": 10000}))
        first = asyncio.create_task(post(client, transfer("DU", 3, 2, amount=100)))
        await asyncio.sleep(0.02)
        again = asyncio.create_task(post(client, transfer("DU", 3, 2, amount=100, ignored_extra=1)))
        await asyncio.sleep(0.02)
        await post(client, transfer("DU", 2, 1, amount=100))
        (s1, a), (s2, b) = await first, await again
        assert s1 == s2 == 200 and a == b and a["balance_after"] == 9800
        assert await post(client, transfer("DU", 3, 2, amount=100, other=2)) == (200, a)
    asyncio.run(go())


def test_account_of_another_customer_and_internal_to_itself(client):
    async def go():
        await post(client, start("OW", {"A-1": 10000, "A-2": 0}))
        assert await post(client, transfer("OW", 2, 1, amount=100, customer=cust("C-999"))) == \
               (400, {"error": "INVALID_FIELD"})
        assert await post(client, transfer("OW", 2, 1, amount=100, payee="A-1", rail="INTERNAL")) == \
               (400, {"error": "INVALID_FIELD"})
        st, b = await post(client, transfer("OW", 2, 1, amount=100))
        assert st == 200 and b["balance_after"] == 9900  # the invalid events changed nothing
    asyncio.run(go())
