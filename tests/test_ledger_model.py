"""Differential test: random nights vs an independent reference model of Problem Statement §10.

The rules depend only on the amount, so the model needs no compiler. Each night is checked twice:
delivered in order, and delivered as shuffled concurrent waves with in-flight duplicates.
"""
import asyncio
import random

import pytest

from tests.helpers import cust, ev, post, rule, ruleset, start, transfer

RULES = ruleset(
    rule("R-BIG", "If the amount is 30000 Taka or more, decline it as mule activity and freeze the account, "
                  "and don't check any further rules.", 10),
    rule("R-MID", "If the amount is 10000 Taka or more, hold it for the analysts as mule activity, and keep checking "
                  "the rest.", 20),
)
ACCTS = ["A-1", "A-2", "A-3", "A-4"]


def make_night(rng: random.Random, sid: str):
    opening = {a: rng.choice([0, 5000, 40000, 120000]) for a in ACCTS}
    cap = rng.choice([0, 1, 2, 5])
    events = [start(sid, opening, RULES, cap=cap)]
    seq, minute = 2, 0.0
    for _ in range(rng.randint(15, 45)):
        minute += rng.choice([0.5, 1, 7, 25])
        a = rng.choice(ACCTS)
        c = cust("C-" + a[2:])
        k = rng.random()
        amt = rng.choice([50, 900, 9999, 10000, 15000, 29999, 30000, 60000])
        if k < 0.35:
            internal = rng.random() < 0.4
            payee = rng.choice([x for x in ACCTS if x != a]) if internal else "X-" + str(rng.randint(1, 3))
            e = transfer(sid, seq, minute, acct=a, amount=amt, payee=payee, rail="INTERNAL" if internal else "NPSB")
        elif k < 0.5:
            e = ev(sid, seq, "MFS_CASHOUT", minute, customer=c, account_id=a, amount=amt, agent_id="AG-1", geo="Dhaka")
        elif k < 0.6:
            e = ev(sid, seq, "CARD_TXN", minute, customer=c, account_id=a, amount=amt, card_id="K-" + a,
                   merchant={"id": "M", "category": "GROCERY", "country": "BD"}, entry_mode="POS")
        elif k < 0.75:
            e = ev(sid, seq, rng.choice(["SALARY_CREDIT", "REMITTANCE_IN"]), minute, customer=c, account_id=a,
                   amount=amt, **({"source": "Co"} if rng.random() < 0.5 else {"source_country": "AE"}))
            e.pop("source" if e["type"] == "REMITTANCE_IN" else "source_country", None)
            if e["type"] == "SALARY_CREDIT":
                e["source"] = "Co"
            else:
                e["source_country"] = "AE"
        else:
            outs = [x["seq"] for x in events if x["type"] in ("TRANSFER", "MFS_CASHOUT", "CARD_TXN")]
            ref = rng.choice(outs) if outs and rng.random() < 0.7 else rng.randint(1, seq + 2)  # or future/itself
            e = ev(sid, seq, "ANALYST_VERDICT", minute, ref_seq=ref, verdict=rng.choice(["FRAUD", "LEGIT"]))
        events.append(e)
        seq += 1
    events.append(ev(sid, seq, "SESSION_END", minute + 1))
    return events, opening, cap


def model(events, opening, cap):
    avail = dict(opening)
    frozen, holds, used, done = set(), {}, {}, {}
    out = {}
    for e in events:
        t, s = e["type"], e["seq"]
        if t in ("SALARY_CREDIT", "REMITTANCE_IN"):
            avail[e["account_id"]] += e["amount"]
            out[s] = ("APPROVE", ["NONE"], [], avail[e["account_id"]])
        elif t in ("TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"):
            a, amt = e["account_id"], e["amount"]
            recv = e["counterparty"]["account_id"] if t == "TRANSFER" and e["rail"] == "INTERNAL" else None
            if a in frozen:
                out[s] = ("DECLINE", ["ACCOUNT_FROZEN"], [], avail[a])
            elif avail[a] < amt:
                out[s] = ("DECLINE", ["INSUFFICIENT_FUNDS"], [], avail[a])
            else:
                if amt >= 30000:
                    d, rc, acts = "DECLINE", ["MULE_ACTIVITY"], [{"type": "FREEZE", "account_id": a}]
                    frozen.add(a)
                elif amt >= 10000:
                    d, rc, acts = "HOLD", ["MULE_ACTIVITY"], []
                    hour = e["ts"][:13]
                    if used.get(hour, 0) >= cap:
                        d, rc = "APPROVE", ["HOLD_CAPACITY_EXCEEDED"]
                    else:
                        used[hour] = used.get(hour, 0) + 1
                else:
                    d, rc, acts = "APPROVE", ["NONE"], []
                if d == "APPROVE":
                    avail[a] -= amt
                    if recv:
                        avail[recv] += amt
                elif d == "HOLD":
                    avail[a] -= amt
                    holds[s] = (a, amt, recv)
                out[s] = (d, rc, acts, avail[a])
        else:
            if t == "ANALYST_VERDICT" and e["ref_seq"] in holds and e["ref_seq"] in done:
                a, amt, recv = holds.pop(e["ref_seq"])
                if e["verdict"] == "FRAUD":
                    avail[a] += amt
                elif recv:
                    avail[recv] += amt
            out[s] = ("ACK", ["NONE"], [], None)
        done[s] = True
    return out, avail, holds


def check(resp, exp, seq):
    code, body = resp
    assert code == 200, (seq, body)
    d, rc, acts, bal = exp
    assert body["decision"] == d, (seq, body, exp)
    assert body["reason_codes"] == rc, (seq, body, exp)
    assert body["actions"] == acts, (seq, body, exp)
    if bal is not None:
        assert body["balance_after"] == bal, (seq, body, exp)


@pytest.mark.parametrize("seed", range(40))
def test_ledger_matches_model_in_order(client, seed):
    asyncio.run(_in_order(client, seed))


async def _in_order(client, seed):
    rng = random.Random(seed)
    events, opening, cap = make_night(rng, f"LM-{seed}")
    exp, final, holds = model(events, opening, cap)
    for e in events:
        check(await post(client, e), exp[e["seq"]], e["seq"])
    # conservation: every Taka is available, held, or left the bank
    assert sum(final.values()) + sum(h[1] for h in holds.values()) <= sum(opening.values()) + sum(
        e["amount"] for e in events if e["type"] in ("SALARY_CREDIT", "REMITTANCE_IN"))


@pytest.mark.parametrize("seed", range(15))
def test_ledger_same_under_concurrent_shuffled_waves(client, seed):
    asyncio.run(_waves(client, seed))


async def _waves(client, seed):
    rng = random.Random(1000 + seed)
    events, opening, cap = make_night(rng, f"LW-{seed}")
    exp, _, _ = model(events, opening, cap)
    check(await post(client, events[0]), exp[1], 1)
    rest = events[1:]
    i = 0
    while i < len(rest):
        wave = rest[i:i + rng.randint(1, 30)]
        i += len(wave)
        batch = wave + rng.sample(wave, min(3, len(wave)))
        rng.shuffle(batch)
        results = await asyncio.gather(*(post(client, e) for e in batch))
        for e, r in zip(batch, results):
            check(r, exp[e["seq"]], e["seq"])
