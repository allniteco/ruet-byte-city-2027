"""One night: ledger, holds, freezes, verdicts, rule evaluation (Problem Statement §10)."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from . import compiler
from .evaluator import aggregate, evaluate, facts_read
from .features import (BUILTINS, FEATURES, MONEY_IN_TYPES, MONEY_OUT_TYPES, BuiltinContext, History,
                       compute_builtin, compute_feature, get_path, mins_since_beneficiary_add)
from .validation import parse_ts

ACK = {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}
COMPILATION_FAILED = (422, {"error": "COMPILATION_FAILED"})


class Night:
    def __init__(self, config: dict):
        self.config = config
        self.available: dict[str, int] = {a["account_id"]: a["balance"] for a in config["accounts"]}
        self.owner: dict[str, str] = {a["account_id"]: a["customer_id"] for a in config["accounts"]}
        self.frozen: set[str] = set()
        self.holds: dict[int, dict] = {}  # seq -> open hold {account, amount, receiver}
        self.decisions: dict[int, dict] = {}  # seq -> processed event + final decision
        self.holds_used: dict[str, int] = {}  # "YYYY-MM-DDTHH" (Dhaka) -> holds taken
        self.fraud_payees: set = set()
        self.history = History()
        self.ruleset: dict | None = None  # {"default":..., "rules":[compiled]}
        self.default: dict = config["rules"]["default"]

    # ---- rules -----------------------------------------------------------
    def install_rules(self, ruleset: dict) -> bool:
        compiled = compiler.compile_ruleset(ruleset)
        if compiled is None:
            return False
        self.ruleset = compiled
        return True

    # ---- event processing (called in seq order) ---------------------------
    def process(self, e: dict) -> tuple[int, dict]:
        t = parse_ts(e["ts"])
        etype = e["type"]
        result: tuple[int, dict]
        if etype == "SESSION_START":
            result = (200, dict(ACK)) if self.install_rules(e["config"]["rules"]) else COMPILATION_FAILED
        elif etype == "RULES_UPDATE":
            result = (200, dict(ACK)) if self.install_rules(e["rules"]) else COMPILATION_FAILED
        elif etype in MONEY_IN_TYPES:
            result = (200, self._money_in(e))
        elif etype in MONEY_OUT_TYPES:
            result = (200, self._money_out(e, t))
        else:
            if etype == "ANALYST_VERDICT":
                self._verdict(e)
            result = (200, dict(ACK))
        self.history.add(e, t)
        return result

    def _money_in(self, e: dict) -> dict:
        acct = e["account_id"]
        self.available[acct] += e["amount"]
        self.decisions[e["seq"]] = {"event": e, "decision": "APPROVE"}
        return {"decision": "APPROVE", "reason_codes": ["NONE"], "matched_rules": [], "actions": [],
                "balance_after": self.available[acct], "facts": {},
                "explanation": f"APPROVE: incoming {e['type']} of {e['amount']} credited to {acct}."}

    def _system_decline(self, e: dict, code: str, why: str) -> dict:
        acct = e["account_id"]
        self.decisions[e["seq"]] = {"event": e, "decision": "DECLINE"}
        return {"decision": "DECLINE", "reason_codes": [code], "matched_rules": [], "actions": [],
                "balance_after": self.available[acct], "facts": {},
                "explanation": f"DECLINE ({code}): {why}"}

    def _money_out(self, e: dict, t: int) -> dict:
        acct = e["account_id"]
        amount = e["amount"]
        if acct in self.frozen:
            return self._system_decline(e, "ACCOUNT_FROZEN", f"account {acct} is frozen.")
        if self.available[acct] < amount:
            return self._system_decline(
                e, "INSUFFICIENT_FUNDS", f"available balance {self.available[acct]} is lower than {amount}.")

        dt = datetime.fromisoformat(e["ts"])
        ctx = BuiltinContext(self.available[acct], dt.hour, dt.date(), self.fraud_payees, None)
        if e["type"] == "TRANSFER":
            ctx.mins_since_beneficiary_add = mins_since_beneficiary_add(self.history, e, t)
        cache: dict[str, Any] = {}

        def get(name: str) -> Any:
            if name not in cache:
                cache[name] = self._fact(name, e, t, ctx)
            return cache[name]

        rules = self.ruleset["rules"] if self.ruleset else []
        default = self.ruleset["default"] if self.ruleset else self.default
        matched = []
        for r in rules:
            if evaluate(r["when"], get):
                matched.append(r)
                if r["stop"]:
                    break
        decision, reasons = aggregate(matched, default)
        matched_ids = [r["id"] for r in matched]

        # facts read by every enabled rule of the live ruleset, not only the evaluated ones
        facts: dict[str, Any] = {}
        for r in rules:
            for name in facts_read(r["when"]):
                if name in FEATURES or name in BUILTINS:
                    facts[name] = get(name)

        if decision == "HOLD":
            bucket = e["ts"][:13]
            if self.holds_used.get(bucket, 0) >= self.config["hold_capacity_per_hour"]:
                decision, reasons = "APPROVE", ["HOLD_CAPACITY_EXCEEDED"]
            else:
                self.holds_used[bucket] = self.holds_used.get(bucket, 0) + 1

        actions = []
        if decision == "DECLINE" and any(r["then"]["decision"] == "DECLINE" and r["then"]["freeze"]
                                         for r in matched):
            actions = [{"type": "FREEZE", "account_id": acct}]
            self.frozen.add(acct)

        receiver = None
        if e["type"] == "TRANSFER" and e["rail"] == "INTERNAL":
            receiver = e["counterparty"]["account_id"]
        if decision == "APPROVE":
            self.available[acct] -= amount
            if receiver is not None:
                self.available[receiver] += amount
        elif decision == "HOLD":
            self.available[acct] -= amount
            self.holds[e["seq"]] = {"account": acct, "amount": amount, "receiver": receiver}
        self.decisions[e["seq"]] = {"event": e, "decision": decision}

        return {"decision": decision, "reason_codes": reasons, "matched_rules": matched_ids,
                "actions": actions, "balance_after": self.available[acct], "facts": facts,
                "explanation": _explain(decision, reasons, matched_ids, facts, actions)}

    def _fact(self, name: str, e: dict, t: int, ctx: BuiltinContext) -> Any:
        if name.startswith("event."):
            from .features import EVENT_FIELDS
            return get_path(e, name[6:]) if name in EVENT_FIELDS else None
        if name in FEATURES:
            return compute_feature(FEATURES[name], self.history, e, t)
        if name in BUILTINS:
            return compute_builtin(name, e, t, ctx)
        return None  # not in the keyword table: missing

    def _verdict(self, e: dict) -> None:
        ref = self.decisions.get(e["ref_seq"])
        if ref is None:
            return  # never processed, given up, or still in the future
        hold = self.holds.pop(e["ref_seq"], None)
        if hold is not None:
            if e["verdict"] == "FRAUD":
                self.available[hold["account"]] += hold["amount"]
            elif hold["receiver"] is not None:
                self.available[hold["receiver"]] += hold["amount"]
        if e["verdict"] == "FRAUD" and ref["event"]["type"] == "TRANSFER":
            self.fraud_payees.add(ref["event"]["counterparty"]["account_id"])


def _fmt(v: Any) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


def _explain(decision: str, reasons: list[str], matched: list[str], facts: dict, actions: list) -> str:
    who = f"by {', '.join(matched)}" if matched else "by default (no rule matched)"
    s = f"{decision} {who} ({', '.join(reasons)})"
    if actions:
        s += "; account frozen"
    if facts:
        s += "; facts: " + ", ".join(f"{k}={_fmt(v)}" for k, v in facts.items())
    return s + "."
