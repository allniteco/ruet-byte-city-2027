"""Robustness: mangled rule texts and mangled events never raise and never produce a 500."""
import asyncio
import copy
import json
import pathlib
import random

from app.compiler import compile_ruleset
from tests.helpers import cust, ev, post, rule, ruleset, start, transfer

CORPUS = json.loads((pathlib.Path(__file__).parent / "data" / "codex_corpus.json").read_text(encoding="utf-8"))


def _mangle(text: str, rng: random.Random) -> str:
    w = text.split()
    k = rng.random()
    if k < 0.25:
        w = w[: rng.randint(0, len(w))]
    elif k < 0.5:
        rng.shuffle(w)
    elif k < 0.75:
        for _ in range(3):
            if w:
                w.pop(rng.randrange(len(w)))
    else:
        w.insert(rng.randint(0, len(w)), rng.choice(['"', "(", ")", ":", "both", "either", "not", "and", "or", "-7"]))
    return " ".join(w)


def test_compiler_never_raises_on_mangled_text():
    rng = random.Random(7)
    for i in range(3000):
        text = _mangle(rng.choice(CORPUS)["text"], rng)
        compile_ruleset(ruleset(rule("R", text)))  # returns a ruleset or None, never raises


def _mutate(e: dict, rng: random.Random) -> dict:
    e = copy.deepcopy(e)
    paths = []

    def walk(d, pre):
        for k, v in d.items():
            paths.append(pre + [k])
            if isinstance(v, dict):
                walk(v, pre + [k])
    walk(e, [])
    path = rng.choice(paths)
    parent = e
    for k in path[:-1]:
        parent = parent[k]
    parent[path[-1]] = rng.choice([None, "", -1, 0, 1.5, True, [], {}, "x" * 3, 2 ** 70, "2026-13-40T99:00:00+06:00"])
    if rng.random() < 0.2:
        parent.pop(path[-1])
    return e


def test_mangled_events_never_500(client):
    async def go():
        rng = random.Random(3)
        sid = "FZ"
        accts = {"A-1": 100000, "A-2": 100000}
        rs = ruleset(rule("R", "If the amount is 10000 Taka or more, hold it for the analysts as mule activity, "
                               "and keep checking the rest."))
        assert (await post(client, start(sid, accts, rs)))[0] == 200
        base = [
            transfer(sid, 2, 1, acct="A-1", amount=12000),
            ev(sid, 2, "MFS_CASHOUT", 1, customer=cust("C-1"), account_id="A-1", amount=500, agent_id="G", geo="Dhaka"),
            ev(sid, 2, "LOGIN", 1, customer=cust("C-1"), device_id="D", geo="Dhaka", success=False),
            ev(sid, 2, "ANALYST_VERDICT", 1, ref_seq=1, verdict="FRAUD"),
            ev(sid, 2, "RULES_UPDATE", 1, rules=rs),
            start(sid, accts, rs),
        ]
        for _ in range(1500):
            e = _mutate(rng.choice(base), rng)
            code, body = await post(client, e)
            assert code in (200, 400, 409, 422), (code, body, e)
            assert isinstance(body, dict)
            if code != 200:
                assert set(body) == {"error"}, body
        for raw in (b"", b"[]", b"null", b"{", b'{"seq":NaN}', b"\xff\xfe", b'"x"', b"1"):
            code, body = await post(client, raw)
            assert (code, body) == (400, {"error": "MALFORMED_JSON"}), raw
    asyncio.run(go())
