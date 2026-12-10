"""Feature registry (Rule Language §2) and built-in facts (§1.5).

Every feature is declared once, as data. `compute_fact` reads the processed history of the
night and returns the value, or MISSING.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Callable

MISSING = None  # a missing fact and a null fact behave the same everywhere (Rule Language §1.4)

OUT_TYPES = ("TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY")
MONEY_IN_TYPES = ("SALARY_CREDIT", "REMITTANCE_IN")
MONEY_OUT_TYPES = OUT_TYPES

# key name -> how to read it from a (normalized) event
KEYS: dict[str, Callable[[dict], Any]] = {
    "account": lambda e: e.get("account_id"),
    "customer": lambda e: (e.get("customer") or {}).get("id"),
    "card": lambda e: e.get("card_id"),
    "device": lambda e: e.get("device_id"),
    "payee": lambda e: (e.get("counterparty") or {}).get("account_id"),
}


def _success_is(v: bool) -> Callable[[dict], bool]:
    return lambda e: e.get("success") is v and isinstance(e.get("success"), bool)


def _amount_gte(n: int) -> Callable[[dict], bool]:
    return lambda e: _is_int(e.get("amount")) and e["amount"] >= n


def _amount_lte(n: int) -> Callable[[dict], bool]:
    return lambda e: _is_int(e.get("amount")) and e["amount"] <= n


def _first_seen_missing(e: dict) -> bool:
    return (e.get("counterparty") or {}).get("first_seen") is None


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


@dataclass(frozen=True)
class Feature:
    name: str
    agg: str  # count | distinct | sum | max | latest | mins_since
    types: tuple[str, ...]
    key: str
    window: int | None = None  # minutes; None = whole night (latest / mins_since)
    include_current: bool = False
    filt: Callable[[dict], bool] | None = None
    field: str | None = None  # field read by distinct / sum / max / latest
    filter_desc: str | None = None  # used by the compiler to disambiguate


def _f(*a, **k) -> Feature:
    return Feature(*a, **k)


_FEATURES: list[Feature] = [
    _f("f.agents_90m", "distinct", ("MFS_CASHOUT",), "account", 90, True, field="agent_id"),
    _f("f.bills_20m", "count", ("BILL_PAY",), "account", 20),
    _f("f.card_30m", "count", ("CARD_TXN",), "card", 30),
    _f("f.card_cnt_5m", "count", ("CARD_TXN",), "card", 5),
    _f("f.card_count_10m", "count", ("CARD_TXN",), "card", 10),
    _f("f.card_max_120m", "max", ("CARD_TXN",), "card", 120, True, field="amount"),
    _f("f.card_max_30m", "max", ("CARD_TXN",), "card", 30, field="amount"),
    _f("f.card_txn_15m", "count", ("CARD_TXN",), "card", 15),
    _f("f.cash_count_60m", "count", ("MFS_CASHOUT",), "customer", 60),
    _f("f.cash_max_45m", "max", ("MFS_CASHOUT",), "account", 45, field="amount"),
    _f("f.cashouts_10m", "count", ("MFS_CASHOUT",), "account", 10),
    _f("f.cp_senders_30m", "distinct", ("TRANSFER",), "payee", 30, True, field="account_id"),
    _f("f.cust_amt_60m", "sum", ("TRANSFER", "LOGIN"), "customer", 60, field="amount"),
    _f("f.dev_big_60m", "count", ("TRANSFER", "MFS_CASHOUT"), "device", 60,
       filt=_amount_gte(10000), filter_desc="amount>=10000"),
    _f("f.dev_fail_30m", "count", ("LOGIN",), "device", 30, filt=_success_is(False), filter_desc="failed"),
    _f("f.dev_people_60m", "distinct", ("LOGIN", "TRANSFER"), "device", 60, field="customer.id"),
    _f("f.devices_60m", "distinct", ("LOGIN",), "customer", 60, field="device_id"),
    _f("f.failed_25m", "count", ("LOGIN",), "customer", 25, filt=_success_is(False), filter_desc="failed"),
    *[_f(f"f.failed_logins_{n}m", "count", ("LOGIN",), "customer", n, filt=_success_is(False),
         filter_desc="failed") for n in (20, 30, 45, 60)],
    _f("f.last_memo", "latest", ("TRANSFER",), "account", field="memo"),
    _f("f.last_out_memo", "latest", ("TRANSFER", "MFS_CASHOUT"), "account", field="memo"),
    _f("f.last_reset_method", "latest", ("PASSWORD_RESET",), "customer", field="method"),
    _f("f.mins_since_device_change", "mins_since", ("DEVICE_CHANGE",), "customer"),
    _f("f.mins_since_fail", "mins_since", ("LOGIN",), "customer", filt=_success_is(False), filter_desc="failed"),
    _f("f.mins_since_login", "mins_since", ("LOGIN",), "customer", filt=_success_is(True), filter_desc="successful"),
    _f("f.mins_since_out", "mins_since", OUT_TYPES, "account"),
    _f("f.mins_since_reset", "mins_since", ("PASSWORD_RESET",), "customer"),
    _f("f.mins_since_sim_swap", "mins_since", ("SIM_SWAP",), "customer"),
    _f("f.new_device", "latest", ("DEVICE_CHANGE",), "customer", field="new_device_id"),
    _f("f.out_cnt_60m", "count", OUT_TYPES, "account", 60),
    *[_f(f"f.out_count_{n}m", "count", OUT_TYPES, "account", n) for n in (10, 15, 20, 25, 30)],
    _f("f.out_new_sum_90m", "sum", ("TRANSFER",), "account", 90, filt=_first_seen_missing,
       field="amount", filter_desc="new_payee"),
    _f("f.out_sum_30m_inc", "sum", OUT_TYPES, "account", 30, True, field="amount"),
    *[_f(f"f.out_sum_{n}m", "sum", OUT_TYPES, "account", n, field="amount") for n in (15, 30, 60, 90)],
    _f("f.payers_60m", "distinct", ("TRANSFER",), "payee", 60, field="account_id"),
    _f("f.senders_15m", "distinct", ("TRANSFER",), "payee", 15, True, field="account_id"),
    _f("f.senders_to_cp_60m", "distinct", ("TRANSFER",), "payee", 60, True, field="account_id"),
    _f("f.small_card_10m", "count", ("CARD_TXN",), "card", 10, filt=_amount_lte(100), filter_desc="amount<=100"),
    _f("f.tr_max_60m", "max", ("TRANSFER",), "account", 60, field="amount"),
]
FEATURES: dict[str, Feature] = {f.name: f for f in _FEATURES}

BUILTINS = (
    "account.balance",
    "txn.hour",
    "txn.geo_is_home",
    "txn.amount_pct_of_monthly_avg",
    "counterparty.is_new",
    "counterparty.first_seen_days",
    "counterparty.confirmed_fraud",
    "counterparty.mins_since_beneficiary_add",
)

# Event fields of the keyword table (Rule Language §2). Paths outside this list read as missing.
EVENT_FIELDS = (
    "event.type", "event.amount", "event.account_id", "event.customer.id", "event.customer.segment",
    "event.customer.age_band", "event.customer.account_age_days", "event.customer.last_active_days",
    "event.customer.avg_monthly_out", "event.customer.home_geo", "event.geo", "event.device_id",
    "event.rail", "event.memo", "event.counterparty.account_id", "event.counterparty.bank",
    "event.counterparty.name", "event.counterparty.first_seen", "event.agent_id", "event.card_id",
    "event.merchant.id", "event.merchant.category", "event.merchant.country", "event.entry_mode",
    "event.biller_category", "event.source", "event.source_country", "event.success",
    "event.old_device_id", "event.new_device_id", "event.method", "event.beneficiary.account_id",
    "event.beneficiary.bank", "event.beneficiary.name", "event.ref_seq", "event.verdict",
)
KNOWN_FACTS = frozenset(EVENT_FIELDS) | frozenset(BUILTINS) | frozenset(FEATURES)


def get_path(e: dict, path: str) -> Any:
    cur: Any = e
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return MISSING
        cur = cur[part]
    return cur


class History:
    """Processed, valid, unique events of one night, in seq order, with per-key indexes."""

    def __init__(self) -> None:
        self.events: list[dict] = []
        # (key, value) -> list of positions into self.events (ascending ts)
        self.index: dict[tuple[str, Any], list[int]] = {}
        self.ts_of: list[int] = []  # epoch seconds per position

    @staticmethod
    def _hashable(v: Any) -> Any:
        # values of different JSON types must differ; bool vs int too
        return (type(v).__name__, v) if isinstance(v, (str, int, float, bool)) else None

    def add(self, e: dict, ts: int) -> None:
        pos = len(self.events)
        self.events.append(e)
        self.ts_of.append(ts)
        for k, getter in KEYS.items():
            v = getter(e)
            hv = self._hashable(v)
            if v is not None and hv is not None:
                self.index.setdefault((k, hv), []).append(pos)

    def positions(self, key: str, value: Any) -> list[int]:
        hv = self._hashable(value)
        return self.index.get((key, hv), []) if hv is not None else []


def _typed(v: Any) -> Any:
    return (type(v).__name__, v)


def compute_feature(f: Feature, hist: History, e: dict, t: int) -> Any:
    keyval = KEYS[f.key](e)
    if keyval is None or History._hashable(keyval) is None:
        return MISSING
    positions = hist.positions(f.key, keyval)
    candidates: list[dict]
    times: list[int]
    if f.window is not None:
        lo = t - f.window * 60
        # positions are in ts order; binary search the window start
        sel = positions[_bisect_pos(positions, hist.ts_of, lo):]
        candidates = [hist.events[p] for p in sel if hist.ts_of[p] <= t]
        times = [hist.ts_of[p] for p in sel if hist.ts_of[p] <= t]
    else:
        candidates = [hist.events[p] for p in positions]
        times = [hist.ts_of[p] for p in positions]
    pairs = [(ev, ts) for ev, ts in zip(candidates, times)
             if ev.get("type") in f.types and (f.filt is None or f.filt(ev))]
    if f.include_current and e.get("type") in f.types and (f.filt is None or f.filt(e)):
        pairs.append((e, t))

    if f.agg == "count":
        return len(pairs)
    if f.agg == "distinct":
        vals = {_typed(v) for v in (get_path(ev, f.field) for ev, _ in pairs) if v is not None}
        return len(vals)
    if f.agg == "sum":
        return sum(ev["amount"] for ev, _ in pairs if _is_int(ev.get("amount")))
    if f.agg == "max":
        amts = [ev["amount"] for ev, _ in pairs if _is_int(ev.get("amount"))]
        return max(amts) if amts else MISSING
    if f.agg == "latest":
        if not pairs:
            return MISSING
        return get_path(pairs[-1][0], f.field)
    if f.agg == "mins_since":
        if not pairs:
            return MISSING
        return (t - pairs[-1][1]) // 60
    raise ValueError(f.agg)


def _bisect_pos(positions: list[int], ts_of: list[int], lo: int) -> int:
    a, b = 0, len(positions)
    while a < b:
        m = (a + b) // 2
        if ts_of[positions[m]] < lo:
            a = m + 1
        else:
            b = m
    return a


def compute_builtin(name: str, e: dict, t: int, ctx: "BuiltinContext") -> Any:
    etype = e.get("type")
    money_out = etype in MONEY_OUT_TYPES
    if name == "account.balance":
        return ctx.available if money_out else MISSING
    if name == "txn.hour":
        return ctx.dhaka_hour if money_out else MISSING
    if name == "txn.geo_is_home":
        if not money_out or "geo" not in e or e.get("geo") is None:
            return MISSING
        home = (e.get("customer") or {}).get("home_geo")
        return e["geo"] == home
    if name == "txn.amount_pct_of_monthly_avg":
        if not money_out:
            return MISSING
        avg = (e.get("customer") or {}).get("avg_monthly_out")
        if not _is_int(e.get("amount")) or not _is_int(avg):
            return MISSING
        return (e["amount"] * 100) // max(1, avg)
    if etype != "TRANSFER":
        return MISSING
    cp = e.get("counterparty") or {}
    if name == "counterparty.is_new":
        return cp.get("first_seen") is None
    if name == "counterparty.first_seen_days":
        fs = cp.get("first_seen")
        if fs is None:
            return MISSING
        return (ctx.dhaka_date - date.fromisoformat(fs)).days
    if name == "counterparty.confirmed_fraud":
        return cp.get("account_id") in ctx.fraud_payees
    if name == "counterparty.mins_since_beneficiary_add":
        return ctx.mins_since_beneficiary_add
    return MISSING


@dataclass
class BuiltinContext:
    available: int
    dhaka_hour: int
    dhaka_date: date
    fraud_payees: set
    mins_since_beneficiary_add: Any


def mins_since_beneficiary_add(hist: History, e: dict, t: int) -> Any:
    cust = (e.get("customer") or {}).get("id")
    payee = (e.get("counterparty") or {}).get("account_id")
    if cust is None or payee is None:
        return MISSING
    for p in reversed(hist.positions("customer", cust)):
        ev = hist.events[p]
        if ev.get("type") == "BENEFICIARY_ADD" and (ev.get("beneficiary") or {}).get("account_id") == payee \
                and type((ev.get("beneficiary") or {}).get("account_id")) is type(payee):
            return (t - hist.ts_of[p]) // 60
    return MISSING
