"""Strict condition evaluation (Rule Language §1.3-1.4) and decision aggregation."""
from __future__ import annotations

import unicodedata
from typing import Any, Callable

STRENGTH = {"APPROVE": 0, "HOLD": 1, "DECLINE": 2}


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _same_type(a: Any, b: Any) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool)
    if _is_num(a) and _is_num(b):
        return True
    return type(a) is type(b) and isinstance(a, (str,))


def _eq(a: Any, b: Any) -> bool:
    return _same_type(a, b) and a == b


def _fold(s: str) -> str:
    return unicodedata.normalize("NFC", s).lower()


def eval_leaf(op: str, fact: Any, value: Any) -> bool:
    if op == "is_missing":
        return fact is None
    if fact is None:
        return False
    if op == "eq":
        return _eq(fact, value)
    if op == "neq":
        return _same_type(fact, value) and fact != value
    if op in ("gt", "gte", "lt", "lte"):
        if not _is_num(fact) or not _is_num(value):
            return False
        return {"gt": fact > value, "gte": fact >= value, "lt": fact < value, "lte": fact <= value}[op]
    if op in ("in", "not_in"):
        if not isinstance(value, list) or not isinstance(fact, (str, int, float, bool)):
            return False
        hit = any(_eq(fact, v) for v in value)
        return hit if op == "in" else not hit
    if op == "contains_any":
        if not isinstance(fact, str) or not isinstance(value, list):
            return False
        f = _fold(fact)
        return any(isinstance(v, str) and _fold(v) in f for v in value)
    return False


def evaluate(cond: dict, get: Callable[[str], Any]) -> bool:
    if "all" in cond:
        return all(evaluate(c, get) for c in cond["all"])
    if "any" in cond:
        return any(evaluate(c, get) for c in cond["any"])
    if "not" in cond:
        return not evaluate(cond["not"], get)
    return eval_leaf(cond["op"], get(cond["fact"]), cond.get("value"))


def facts_read(cond: dict) -> list[str]:
    if "all" in cond or "any" in cond:
        out: list[str] = []
        for c in cond.get("all", cond.get("any", [])):
            out.extend(facts_read(c))
        return out
    if "not" in cond:
        return facts_read(cond["not"])
    return [cond["fact"]]


def aggregate(matched: list[dict], default: dict) -> tuple[str, list[str]]:
    """Final decision and reason codes from the matched compiled rules (evaluation order).

    Organizer clarification: the strictest decision wins (DECLINE > HOLD > APPROVE); reason codes are
    the reasons of the matched rules that produced that decision, in evaluation order, de-duplicated,
    with NONE dropped when another reason is present.
    """
    if not matched:
        return default["decision"], [default["reason"]]
    decision = max((r["then"]["decision"] for r in matched), key=STRENGTH.__getitem__)
    reasons: list[str] = []
    for r in matched:
        rc = r["then"]["reason"]
        if r["then"]["decision"] == decision and rc not in reasons:
            reasons.append(rc)
    if len(reasons) > 1 and "NONE" in reasons:
        reasons.remove("NONE")
    return decision, reasons
