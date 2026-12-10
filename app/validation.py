"""Request parsing and validation (Problem Statement §7, §8.4).

`parse_event` returns a normalized event that holds only the documented fields, or raises
ApiError. Unknown extra fields are ignored (§7.2).
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime
from typing import Any


class ApiError(Exception):
    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status = status
        self.code = code


def bad(code: str) -> ApiError:
    return ApiError(400, code)


EVENT_TYPES = {
    "ANALYST_VERDICT", "BENEFICIARY_ADD", "BILL_PAY", "CARD_TXN", "DEVICE_CHANGE", "LOGIN",
    "MFS_CASHOUT", "PASSWORD_RESET", "REMITTANCE_IN", "RULES_UPDATE", "SALARY_CREDIT",
    "SESSION_END", "SESSION_START", "SIM_SWAP", "TRANSFER",
}
SEGMENTS = {"STUDENT", "SALARIED", "BUSINESS", "ELDERLY", "EXPAT_FAMILY", "GENERAL"}
AGE_BANDS = {"18-25", "26-35", "36-45", "46-59", "60+"}
RAILS = {"NPSB", "BEFTN", "RTGS", "INTERNAL"}
ENTRY_MODES = {"ONLINE", "POS"}
VERDICTS = {"FRAUD", "LEGIT"}
DECISIONS = {"APPROVE", "HOLD", "DECLINE"}
REASONS = {"ACCOUNT_TAKEOVER", "MULE_ACTIVITY", "SOCIAL_ENGINEERING_SCAM", "CARD_TESTING",
           "DORMANT_REACTIVATION", "NONE"}

TS_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})\+06:00$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _reject_constant(name: str) -> Any:
    raise ValueError(name)


def load_json(raw: bytes) -> dict:
    try:
        text = raw.decode("utf-8")
        obj = json.loads(text, parse_constant=_reject_constant)
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise bad("MALFORMED_JSON")
    if not isinstance(obj, dict):
        raise bad("MALFORMED_JSON")
    return obj


def is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def parse_ts(v: Any) -> int:
    """Epoch seconds of a +06:00 timestamp."""
    if not isinstance(v, str):
        raise bad("INVALID_FIELD")
    if not TS_RE.match(v):
        raise bad("INVALID_FIELD")
    try:
        return int(datetime.fromisoformat(v).timestamp())
    except ValueError:
        raise bad("INVALID_FIELD")


class _Obj:
    """Reads required/optional fields of one JSON object with exact error codes."""

    def __init__(self, d: dict):
        self.d = d

    def req(self, key: str) -> Any:
        if key not in self.d or self.d[key] is None:
            raise bad("MISSING_FIELD")
        return self.d[key]

    def string(self, key: str) -> str:
        v = self.req(key)
        if not isinstance(v, str):
            raise bad("INVALID_FIELD")
        return v

    def enum(self, key: str, allowed: set[str]) -> str:
        v = self.string(key)
        if v not in allowed:
            raise bad("INVALID_FIELD")
        return v

    def integer(self, key: str, minimum: int | None = None) -> int:
        v = self.req(key)
        if not is_int(v):
            raise bad("INVALID_FIELD")
        if minimum is not None and v < minimum:
            raise bad("INVALID_FIELD")
        return v

    def boolean(self, key: str) -> bool:
        v = self.req(key)
        if not isinstance(v, bool):
            raise bad("INVALID_FIELD")
        return v

    def obj(self, key: str) -> "_Obj":
        v = self.req(key)
        if not isinstance(v, dict):
            raise bad("INVALID_FIELD")
        return _Obj(v)

    def ts(self, key: str) -> str:
        v = self.req(key)
        parse_ts(v)
        return v


def _customer(o: _Obj) -> dict:
    c = o.obj("customer")
    return {
        "id": c.string("id"),
        "segment": c.enum("segment", SEGMENTS),
        "age_band": c.enum("age_band", AGE_BANDS),
        "account_age_days": c.integer("account_age_days", 0),
        "last_active_days": c.integer("last_active_days", 0),
        "avg_monthly_out": c.integer("avg_monthly_out", 0),
        "home_geo": c.string("home_geo"),
    }


def _memo(o: _Obj, out: dict) -> None:
    if "memo" in o.d and o.d["memo"] is not None:
        if not isinstance(o.d["memo"], str):
            raise bad("INVALID_FIELD")
        out["memo"] = o.d["memo"]
    elif "memo" in o.d:
        out["memo"] = None


def _ruleset(o: _Obj, key: str) -> dict:
    rs = o.obj(key)
    version = rs.req("version")
    if not isinstance(version, str):
        raise bad("INVALID_FIELD")
    dflt = rs.obj("default")
    default = {"decision": dflt.enum("decision", DECISIONS), "reason": dflt.enum("reason", REASONS)}
    rules_raw = rs.req("rules")
    if not isinstance(rules_raw, list):
        raise bad("INVALID_FIELD")
    rules = []
    for r in rules_raw:
        if not isinstance(r, dict):
            raise bad("INVALID_FIELD")
        ro = _Obj(r)
        rules.append({"id": ro.string("id"), "priority": ro.integer("priority"),
                      "enabled": ro.boolean("enabled"), "text": ro.string("text")})
    return {"version": version, "default": default, "rules": rules}


def _config(o: _Obj) -> dict:
    c = o.obj("config")
    accounts_raw = c.req("accounts")
    if not isinstance(accounts_raw, list):
        raise bad("INVALID_FIELD")
    accounts = []
    for a in accounts_raw:
        if not isinstance(a, dict):
            raise bad("INVALID_FIELD")
        ao = _Obj(a)
        accounts.append({"account_id": ao.string("account_id"), "customer_id": ao.string("customer_id"),
                         "balance": ao.integer("balance", 0)})
    return {
        "night_start": c.ts("night_start"),
        "night_end": c.ts("night_end"),
        "hold_capacity_per_hour": c.integer("hold_capacity_per_hour", 0),
        "gap_timeout_ms": c.integer("gap_timeout_ms", 0),
        "accounts": accounts,
        "rules": _ruleset(c, "rules"),
    }


def parse_envelope(obj: dict) -> tuple[str, int, str]:
    o = _Obj(obj)
    sid = o.string("session_id")
    seq = o.integer("seq", 1)
    etype = o.req("type")
    if not isinstance(etype, str):
        raise bad("INVALID_FIELD")
    t = parse_ts(o.ts("ts"))
    if parse_ts(o.ts("received_at")) < t:
        raise bad("INVALID_FIELD")  # §7.2: received_at is never earlier than ts
    if etype not in EVENT_TYPES:
        raise bad("UNKNOWN_TYPE")
    return sid, seq, etype


def parse_body(obj: dict, etype: str) -> dict:
    """Validate the fields of the type and return the normalized event (envelope included)."""
    o = _Obj(obj)
    e: dict[str, Any] = {"session_id": obj["session_id"], "seq": obj["seq"], "type": etype,
                         "ts": obj["ts"], "received_at": obj["received_at"]}
    if etype == "SESSION_START":
        e["config"] = _config(o)
    elif etype == "RULES_UPDATE":
        e["rules"] = _ruleset(o, "rules")
    elif etype == "SESSION_END":
        pass
    elif etype == "ANALYST_VERDICT":
        e["ref_seq"] = o.integer("ref_seq", 1)
        e["verdict"] = o.enum("verdict", VERDICTS)
    else:
        e["customer"] = _customer(o)
        if etype == "BENEFICIARY_ADD":
            b = o.obj("beneficiary")
            e["beneficiary"] = {"account_id": b.string("account_id"), "bank": b.string("bank"),
                                "name": b.string("name")}
        elif etype == "DEVICE_CHANGE":
            e["old_device_id"] = o.string("old_device_id")
            e["new_device_id"] = o.string("new_device_id")
        elif etype == "LOGIN":
            e["device_id"] = o.string("device_id")
            e["geo"] = o.string("geo")
            e["success"] = o.boolean("success")
        elif etype == "PASSWORD_RESET":
            e["device_id"] = o.string("device_id")
            e["method"] = o.string("method")
        elif etype == "SIM_SWAP":
            pass
        else:  # money events
            e["account_id"] = o.string("account_id")
            e["amount"] = o.integer("amount", 1)
            if etype == "BILL_PAY":
                e["biller_category"] = o.string("biller_category")
            elif etype == "CARD_TXN":
                e["card_id"] = o.string("card_id")
                m = o.obj("merchant")
                e["merchant"] = {"id": m.string("id"), "category": m.string("category"),
                                 "country": m.string("country")}
                e["entry_mode"] = o.enum("entry_mode", ENTRY_MODES)
            elif etype == "MFS_CASHOUT":
                e["agent_id"] = o.string("agent_id")
                e["geo"] = o.string("geo")
                _memo(o, e)
            elif etype == "REMITTANCE_IN":
                e["source_country"] = o.string("source_country")
            elif etype == "SALARY_CREDIT":
                e["source"] = o.string("source")
            elif etype == "TRANSFER":
                e["rail"] = o.enum("rail", RAILS)
                e["device_id"] = o.string("device_id")
                e["geo"] = o.string("geo")
                cp = o.obj("counterparty")
                if "first_seen" not in cp.d:
                    raise bad("MISSING_FIELD")
                fs = cp.d["first_seen"]
                if fs is not None:
                    if not isinstance(fs, str) or not DATE_RE.match(fs):
                        raise bad("INVALID_FIELD")
                    try:
                        date.fromisoformat(fs)
                    except ValueError:
                        raise bad("INVALID_FIELD")
                e["counterparty"] = {"account_id": cp.string("account_id"), "bank": cp.string("bank"),
                                     "name": cp.string("name"), "first_seen": fs}
                _memo(o, e)
    return e


def fingerprint(obj: dict) -> str:
    """Payload identity for duplicate detection. received_at is network metadata, not payload."""
    return json.dumps({k: v for k, v in obj.items() if k != "received_at"}, sort_keys=True,
                      ensure_ascii=False, separators=(",", ":"))
