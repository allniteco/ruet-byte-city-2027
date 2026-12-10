"""Latency benchmark: waves of 30 concurrent, shuffled requests per session (with duplicates).

python tests/bench.py [URL] [sessions] [waves]   -- no URL: in-process ASGI app, plus a memory check.
"""
import asyncio
import json
import random
import statistics
import sys
import time
import tracemalloc
import uuid

import httpx

sys.path.insert(0, ".")
from tests.helpers import start, transfer  # noqa: E402

NIGHT = json.load(open("tests/data/night0.json", encoding="utf-8"))
RULES = next(d["event"]["config"]["rules"] for d in NIGHT["deliveries"] if d["event"]["type"] == "SESSION_START")
ACCTS = {f"A-{i}": 10_000_000 for i in range(1, 21)}


async def one_session(c: httpx.AsyncClient, waves: int, lat: list[float]) -> int:
    sid = "B-" + uuid.uuid4().hex[:10]
    r = await c.post("/decide", json=start(sid, ACCTS, RULES, cap=50))
    assert r.status_code == 200, r.text
    seq, errors = 2, 0
    for w in range(waves):
        evs = [transfer(sid, seq + i, w * 2 + i / 60, acct=f"A-{random.randint(1, 20)}",
                        amount=random.randint(100, 60000), payee=f"X-{random.randint(1, 8)}",
                        first_seen=random.choice([None, "2026-01-01"])) for i in range(30)]
        seq += 30
        batch = evs + random.sample(evs, 3)  # duplicates in flight
        random.shuffle(batch)

        async def send(e):
            t = time.perf_counter()
            r = await c.post("/decide", json=e)
            lat.append(time.perf_counter() - t)
            return r.status_code

        codes = await asyncio.gather(*(send(e) for e in batch))
        errors += sum(1 for x in codes if x != 200)
    return errors


async def main():
    url = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1].startswith("http") else None
    sessions = int(sys.argv[2]) if len(sys.argv) > 2 else 4
    waves = int(sys.argv[3]) if len(sys.argv) > 3 else 10
    if url:
        client = httpx.AsyncClient(base_url=url, timeout=10)
    else:
        from app.main import app
        tracemalloc.start()
        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t", timeout=10)
    lat: list[float] = []
    t0 = time.perf_counter()
    async with client:
        errs = await asyncio.gather(*(one_session(client, waves, lat) for _ in range(sessions)))
    wall = time.perf_counter() - t0
    lat.sort()
    q = lambda p: lat[min(len(lat) - 1, int(p * len(lat)))] * 1000  # noqa: E731
    print(f"{len(lat)} requests, {sessions} sessions x {waves} waves of 30(+3 dup), non-200: {sum(errs)}")
    print(f"latency ms p50={q(.5):.1f} p95={q(.95):.1f} p99={q(.99):.1f} max={lat[-1]*1000:.1f} mean={statistics.mean(lat)*1000:.1f}; wall {wall:.2f}s")
    if not url:
        cur, peak = tracemalloc.get_traced_memory()
        print(f"python heap now={cur/1e6:.1f} MB peak={peak/1e6:.1f} MB")


asyncio.run(main())
