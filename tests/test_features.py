"""Features against a straightforward full-history oracle, plus hand-checked boundaries."""
from datetime import datetime

from hypothesis import given, settings, strategies as st

from app.features import FEATURES, History, MISSING, compute_feature, get_path

TYPES = ["TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY", "LOGIN", "SIM_SWAP", "PASSWORD_RESET",
         "DEVICE_CHANGE", "SALARY_CREDIT"]


def oracle(name, history, cur, t):
    f = FEATURES[name]
    key = {"account": lambda e: e.get("account_id"), "customer": lambda e: (e.get("customer") or {}).get("id"),
           "card": lambda e: e.get("card_id"), "device": lambda e: e.get("device_id"),
           "payee": lambda e: (e.get("counterparty") or {}).get("account_id")}[f.key]
    kv = key(cur)
    if kv is None:
        return MISSING
    pool = [(e, et) for e, et in history if key(e) == kv and type(key(e)) is type(kv)]
    if f.window is not None:
        pool = [(e, et) for e, et in pool if t - f.window * 60 <= et <= t]
    pool = [(e, et) for e, et in pool if e["type"] in f.types and (f.filt is None or f.filt(e))]
    if f.include_current and cur["type"] in f.types and (f.filt is None or f.filt(cur)):
        pool.append((cur, t))
    vals = [get_path(e, f.field) for e, _ in pool] if f.field else []
    if f.agg == "count":
        return len(pool)
    if f.agg == "distinct":
        return len({(type(v), v) for v in vals if v is not None})
    if f.agg == "sum":
        return sum(v for v in vals if isinstance(v, int))
    if f.agg == "max":
        v = [x for x in vals if isinstance(x, int)]
        return max(v) if v else MISSING
    if f.agg == "latest":
        return get_path(pool[-1][0], f.field) if pool else MISSING
    if f.agg == "mins_since":
        return (t - pool[-1][1]) // 60 if pool else MISSING


def make(etype, i, acct, cust, card, dev, payee, amount, success, memo, fs):
    e = {"type": etype, "seq": i, "customer": {"id": cust}}
    if etype in ("TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY", "SALARY_CREDIT"):
        e["account_id"], e["amount"] = acct, amount
    if etype == "TRANSFER":
        e["device_id"] = dev
        e["counterparty"] = {"account_id": payee, "first_seen": fs}
        e["memo"] = memo
    if etype == "MFS_CASHOUT":
        e["agent_id"] = payee
        e["memo"] = memo
    if etype == "CARD_TXN":
        e["card_id"] = card
    if etype == "LOGIN":
        e["device_id"], e["success"] = dev, success
    if etype == "PASSWORD_RESET":
        e["device_id"], e["method"] = dev, memo
    if etype == "DEVICE_CHANGE":
        e["new_device_id"] = dev
    return e


ev_st = st.tuples(st.sampled_from(TYPES), st.integers(1, 400), st.sampled_from(["A-1", "A-2"]),
                  st.sampled_from(["C-1", "C-2"]), st.sampled_from(["K1", "K2"]), st.sampled_from(["D1", "D2"]),
                  st.sampled_from(["X-1", "A-2", "X-3"]), st.sampled_from([50, 100, 101, 9999, 10000, 25000]),
                  st.booleans(), st.sampled_from([None, "gift", "ভাড়া"]), st.sampled_from([None, "2026-01-02"]))


@settings(max_examples=300, deadline=None)
@given(st.lists(ev_st, min_size=1, max_size=40))
def test_features_match_oracle(raw):
    t = 1_800_000_000
    hist = History()
    pairs = []
    for i, r in enumerate(raw):
        t += r[1] * 7  # strictly increasing, irregular gaps (seconds)
        e = make(r[0], i, *r[2:])
        for name in FEATURES:
            assert compute_feature(FEATURES[name], hist, e, t) == oracle(name, pairs, e, t), name
        hist.add(e, t)
        pairs.append((e, t))


def test_inclusive_window_boundary():
    hist = History()
    base = int(datetime.fromisoformat("2026-12-10T22:00:00+06:00").timestamp())
    e1 = {"type": "TRANSFER", "account_id": "A", "amount": 5, "counterparty": {"account_id": "X", "first_seen": None},
          "customer": {"id": "C"}}
    hist.add(e1, base)
    cur = dict(e1, amount=7)
    f = FEATURES["f.out_count_10m"]
    assert compute_feature(f, hist, cur, base + 600) == 1  # exactly 10 minutes: included
    assert compute_feature(f, hist, cur, base + 601) == 0
    assert compute_feature(FEATURES["f.out_sum_30m_inc"], hist, cur, base + 60) == 12
    assert compute_feature(FEATURES["f.tr_max_60m"], hist, cur, base + 60) == 5
    assert compute_feature(FEATURES["f.out_new_sum_90m"], hist, cur, base + 60) == 5
    assert compute_feature(FEATURES["f.senders_15m"], hist, dict(cur, account_id="B"), base + 60) == 2
    assert compute_feature(FEATURES["f.payers_60m"], hist, dict(cur, account_id="B"), base + 60) == 1
    assert compute_feature(FEATURES["f.mins_since_out"], hist, cur, base + 119) == 1
    assert compute_feature(FEATURES["f.card_30m"], hist, cur, base + 60) is MISSING  # no card on a transfer


def test_latest_value_can_be_null():
    hist = History()
    a = {"type": "TRANSFER", "account_id": "A", "memo": "old", "customer": {"id": "C"},
         "counterparty": {"account_id": "X", "first_seen": None}}
    b = dict(a)
    b.pop("memo")
    hist.add(a, 100)
    hist.add(b, 200)
    assert compute_feature(FEATURES["f.last_memo"], hist, dict(a), 300) is MISSING
