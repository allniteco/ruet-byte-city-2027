import asyncio

from tests.replay import replay


def test_night0_exact(night0, client):
    failures = asyncio.run(replay(client, night0))
    assert failures == []


def test_night0_duplicates_repeat_first_answer(night0, client):
    async def run():
        assert await replay(client, night0) == []
        # every delivery again: duplicates must repeat the first answer exactly
        assert await replay(client, night0) == []
    asyncio.run(run())
