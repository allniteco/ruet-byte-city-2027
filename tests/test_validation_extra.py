import asyncio

from tests.helpers import post, start, transfer, ts


def test_received_at_before_ts_is_invalid_and_takes_no_turn(client):
    async def go():
        assert (await post(client, start("V1", {"A-1": 50000})))[0] == 200
        e = transfer("V1", 2, 5, amount=100)
        e["received_at"] = ts(4)
        assert await post(client, e) == (400, {"error": "INVALID_FIELD"})
        e["received_at"] = ts(5)  # same second as ts is fine
        code, body = await post(client, e)
        assert code == 200 and body["decision"] == "APPROVE"
    asyncio.run(go())
