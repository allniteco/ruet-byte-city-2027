"""Deterministic English -> rule AST compiler (Rule Language §1, §1.7, §2).

Pipeline for one rule text:
  1. protect double-quoted literals (kept byte-exact),
  2. find and cut the outcome (decision, reason, freeze, stop),
  3. protect fixed phrases that contain and/or/commas (lists, kinds, "or more", parentheses),
  4. split the condition into all/any/not groups,
  5. turn each leaf into {fact, op, value} by matching its words to the keyword table.

A phrase that names nothing in the keyword table compiles to an unknown fact, which reads
as missing (Rule Language §1.6 item 5). Only a text with no recognisable outcome fails.
"""
from __future__ import annotations

import re
from typing import Any

from .features import FEATURES, OUT_TYPES

UNKNOWN = "x.unknown"
SAME = "x.same-as-previous"  # resolved to the previous sibling's fact; never left in a compiled rule


class CompileError(Exception):
    pass


# --------------------------------------------------------------------------- ruleset level
_cache: dict[str, dict] = {}


def compile_ruleset(ruleset: dict) -> dict | None:
    """Compile every enabled rule. None if any of them cannot be compiled (-> 422)."""
    out = []
    for r in ruleset["rules"]:
        if not r["enabled"]:
            continue
        try:
            body = compile_text(r["text"])
        except Exception:  # noqa: BLE001 - any failure to read a text is a compile failure (422), never a 500
            return None
        out.append({"id": r["id"], "priority": r["priority"], **body})
    out.sort(key=lambda r: (r["priority"], r["id"]))
    return {"default": ruleset["default"], "rules": out}


def compile_text(text: str) -> dict:
    hit = _cache.get(text)
    if hit is None:
        hit = _compile(text)
        _cache[text] = hit
    return hit


# --------------------------------------------------------------------------- outcome
REASONS = [
    (r"account[\s-]+take[\s-]?overs?", "ACCOUNT_TAKEOVER"),
    (r"mule[\s-]+activit(?:y|ies)", "MULE_ACTIVITY"),
    (r"social[\s-]+engineering[\s-]+scams?", "SOCIAL_ENGINEERING_SCAM"),
    (r"card[\s-]+testing", "CARD_TESTING"),
    (r"dormant[\s-]+(?:account[\s-]+)?reactivations?", "DORMANT_REACTIVATION"),
    (r"no[\s-]+fraud[\s-]+reasons?", "NONE"),
]
STOP_TRUE = re.compile(
    r"(?:do\s+not|don't|dont|never|not)\s+(?:go\s+on\s+to\s+)?check(?:ing)?\s+any\s+(?:further|more|other|later|"
    r"remaining|subsequent)\s+rules?|no\s+further\s+rules?\s+(?:are|is|should\s+be|get|will\s+be)?\s*checked")
STOP_FALSE = re.compile(r"keep(?:s|ing)?\s+(?:on\s+)?checking\s+(?:the\s+)?(?:rest|remaining|other)(?:\s+(?:of\s+the\s+)?rules)?"
                        r"|continue\s+checking\s+(?:the\s+)?(?:rest|remaining)(?:\s+(?:of\s+the\s+)?rules)?")
FREEZE = re.compile(r"(?:and\s+)?freez(?:e|es|ing)\s+(?:the|their|this|that|his|her|its|the\s+customer's)\s+account"
                    r"|(?:and\s+)?(?:the\s+)?account\s+(?:is\s+|gets\s+|should\s+be\s+|will\s+be\s+)?frozen")
DECISION = re.compile(
    r"\b(?:then\s+)?(approve|hold|decline|approves|holds|declines|approving|holding|declining|approved|held|declined)"
    r"(?:\s+(?:it|this|that|the\s+(?:payment|transaction|transfer|event|request|one|money)))?"
    r"(?:\s+(?:for|to)\s+(?:the\s+)?(?:analysts?|analyst\s+team|review)(?:\s+to\s+review|\s+for\s+review)?)?")
REASON_RE = re.compile(r"(?:\b(?:as|with|for|under|citing|reason(?:ing)?|being)\s+(?:the\s+reason\s+)?(?:an?\s+|the\s+)?)?(?:"
                       + "|".join(f"(?P<r{i}>{p})" for i, (p, _) in enumerate(REASONS)) + r")")
DEC_MAP = {"approv": "APPROVE", "hold": "HOLD", "held": "HOLD", "declin": "DECLINE"}


def _decision_word(w: str) -> str:
    for k, v in DEC_MAP.items():
        if w.startswith(k):
            return v
    raise CompileError(w)


MATCH_GLUE = re.compile(r"\b(?:on\s+a\s+match|(?:once|when|if|whenever)\s+(?:it|this|that|the\s+rule)\s+matches)\b")
QUOTE_RE = re.compile(r'"([^"]*)"|“([^”]*)”')


def _compile(text: str) -> dict:
    lits: list[str] = []

    def q(m: re.Match) -> str:
        lits.append(m.group(1) if m.group(1) is not None else m.group(2))
        return f" ⟦q{len(lits) - 1}⟧ "

    s = QUOTE_RE.sub(q, text)
    s = s.replace("’", "'").replace("‘", "'").lower()
    s = re.sub(r"\s+", " ", s)
    s = MATCH_GLUE.sub(" ", s)

    spans: list[tuple[int, int]] = []
    stop = None
    m = STOP_TRUE.search(s)
    if m:
        stop = True
        spans.append(m.span())
    else:
        m = STOP_FALSE.search(s)
        if m:
            stop = False
            spans.append(m.span())
    freeze = False
    m = FREEZE.search(s)
    if m:
        freeze = True
        spans.append(m.span())

    reasons = []
    for m in REASON_RE.finditer(s):
        for i, (_, code) in enumerate(REASONS):
            if m.group(f"r{i}"):
                reasons.append((code, m.span()))
    if not reasons:
        raise CompileError("no reason")
    # the outcome is the decision verb and the reason phrase that sit closest together
    best = None
    for m in DECISION.finditer(s):
        if any(a <= m.start() < b for a, b in spans):
            continue
        for code, rs in reasons:
            d = min(abs(m.start() - rs[0]), abs(m.end() - rs[0]), abs(m.start() - rs[1]))
            if best is None or d < best[0]:
                best = (d, m, code, rs)
    if best is None:
        raise CompileError("no decision")
    reason, rspan = best[2], best[3]
    spans.append(rspan)
    decision = _decision_word(best[1].group(1))
    spans.append(best[1].span())
    if stop is None:
        stop = False  # always said by the desk; be lenient if a variant slipped through

    cond_text = _condition_segment(s, spans)
    when = Parser(lits).parse_text(cond_text)
    return {"when": when, "then": {"decision": decision, "reason": reason, "freeze": freeze and decision == "DECLINE"},
            "stop": stop}


GLUE_HEAD = re.compile(
    r"^(?:\s|[,.;:]|\b(?:and|then|if|when|whenever|where|in\s+case|provided(?:\s+that)?|once|so|but|also|only|"
    r"in\s+which\s+case|should|look\s+for|check\s+whether|check\s+if|this\s+applies|it\s+applies|this\s+rule\s+applies|"
    r"the\s+rule\s+applies|applies)\b)+")
GLUE_TAIL = re.compile(
    r"(?:\s|[,.;:]|\b(?:and|then|so|once\s+(?:that|this|it)\s+(?:matches|happens|is\s+true)|if\s+(?:that|this|it|so)\s+"
    r"(?:matches|happens)|if\s+so|in\s+that\s+case|when\s+(?:that|this|it)\s+(?:matches|happens)|when\s+it\s+does|"
    r"once\s+it\s+does|after\s+that|it)\b)+$")


def _condition_segment(s: str, spans: list[tuple[int, int]]) -> str:
    cuts = sorted(spans)
    segs, pos = [], 0
    for a, b in cuts:
        if a > pos:
            segs.append(s[pos:a])
        pos = max(pos, b)
    segs.append(s[pos:])
    cleaned = [GLUE_TAIL.sub("", GLUE_HEAD.sub("", seg)).strip() for seg in segs]
    cleaned = [c for c in cleaned if c]
    if not cleaned:
        raise CompileError("no condition")
    return max(cleaned, key=len)


# --------------------------------------------------------------------------- vocabulary
NUM = r"-?\d+"
KIND_WORDS: list[tuple[str, tuple[str, ...]]] = [
    (r"outgoing\s+payments?|outgoing\s+transactions?|payments?\s+out|money[\s-]+out\s+(?:events?|payments?)",
     OUT_TYPES),
    (r"(?:mfs|mobile[\s-]+(?:financial|money)(?:\s+services?)?)\s+cash[\s-]?outs?|cash[\s-]?outs?|cashouts?",
     ("MFS_CASHOUT",)),
    (r"card\s+(?:payments?|transactions?|purchases?|charges?|txns?|spends?)", ("CARD_TXN",)),
    (r"bill\s+payments?|bill\s+pays?|bills?\s+paid|paid\s+bills?|bills?", ("BILL_PAY",)),
    (r"(?:bank\s+|money\s+)?transfers?", ("TRANSFER",)),
    (r"log[\s-]?in\s+attempts?|sign[\s-]?in\s+attempts?|log[\s-]?ins?|sign[\s-]?ins?", ("LOGIN",)),
    (r"sim(?:\s+card)?\s+swaps?|sim[\s-]swaps?", ("SIM_SWAP",)),
    (r"password\s+resets?", ("PASSWORD_RESET",)),
    (r"device\s+changes?", ("DEVICE_CHANGE",)),
    (r"beneficiary\s+adds?|beneficiar(?:y|ies)\s+added|additions?\s+of\s+(?:a\s+)?beneficiar(?:y|ies)|beneficiary\s+additions?",
     ("BENEFICIARY_ADD",)),
    (r"salary\s+credits?", ("SALARY_CREDIT",)),
    (r"(?:incoming\s+)?remittances?(?:\s+in)?", ("REMITTANCE_IN",)),
    (r"analyst\s+verdicts?", ("ANALYST_VERDICT",)),
]
_KIND_ALT = "|".join(f"(?:{p})" for p, _ in KIND_WORDS)
KIND_LIST = re.compile(
    rf"(?:(?:an?|the)\s+)?(?:{_KIND_ALT})(?:\s*,\s*(?:(?:an?|the)\s+)?(?:{_KIND_ALT}))*\s*,?\s+(?:or|and)\s+"
    rf"(?:(?:an?|the)\s+)?(?:{_KIND_ALT})")

_ONE_KIND = rf"(?:(?:an?|the)\s+)?(?:{_KIND_ALT})"
EVENT_TYPE_LIST = re.compile(
    rf"((?:this|the\s+current)\s+event\s+(?:is|was)\s+(?:not\s+)?(?:any\s+)?(?:one|none)\s+of(?:\s+these|\s+the\s+following)?\s*:?\s*)"
    rf"({_ONE_KIND}(?:\s*,\s*(?:or\s+|and\s+)?{_ONE_KIND}|\s+or\s+{_ONE_KIND})*)")


def _type_codes(raw: str) -> list[str]:
    out: list[str] = []
    for item in re.split(r"\s*,\s*(?:or\s+|and\s+)?|\s+or\s+", raw.strip()):
        for code in sorted(_kinds(item)):
            if code not in out:
                out.append(code)
    return out


EMPTY_PHRASES = [
    (re.compile(r"(?:all|each)\s+of\s+an\s+empty\s+list\s+of\s+conditions(?:\s+(?:are|is)\s+(?:met|true))?(?:\s*,?\s*which\s+is\s+always\s+true)?"),
     "⟦emptyall⟧"),
    (re.compile(r"(?:any|one|at\s+least\s+one)(?:\s+one)?\s+of\s+an\s+empty\s+list\s+of\s+conditions(?:\s+(?:are|is)\s+(?:met|true))?(?:\s*,?\s*which\s+is\s+never\s+true)?"),
     "⟦emptyany⟧"),
    (re.compile(r"\bcontains?\s+any\s+of(?:\s+these)?(?:\s*,?\s*ignoring\s+case)?\s*:?\s*an\s+empty\s+list(?:\s+of\s+values)?"
                r"(?:\s*,?\s*which\s+is\s+[a-z\s]*?true(?:\s+for\s+[a-z\s]+?(?=[,.;]|$))?)?"), "\u27e6emptycontains\u27e7"),
    (re.compile(r"(?:\bis\s+|\bare\s+)?\bnone\s+of\s+an\s+empty\s+list(?:\s+of\s+values)?(?:\s*,?\s*which\s+is\s+[a-z\s]*?true(?:\s+for\s+an?\s+present\s+\w+)?)?"),
     "\u27e6emptynotin\u27e7"),
    (re.compile(r"(?:\bis\s+|\bare\s+)?(?:\bany\s+)?\bone\s+of\s+an\s+empty\s+list(?:\s+of\s+values)?(?:\s*,?\s*which\s+is\s+never\s+true)?"),
     "⟦emptyin⟧"),
    (re.compile(r"(?:is\s+|are\s+)?none\s+of\s+an\s+empty\s+list(?:\s+of\s+values)?(?:\s*,?\s*which\s+is\s+always\s+true)?"),
     "⟦emptynotin⟧"),
]

# a bare enum word never starts a clause: ', and the amount is ...' after a list is a new condition
LIST_ITEM = (rf"(?:⟦q\d+⟧|{NUM}|true|false|null|the\s+number\s+{NUM}|the\s+string\s+⟦q\d+⟧|"
             r"(?<![a-z0-9_+\-])(?!(?:and|or|the|it|its|this|that|a|an|either|both|any|all|not|whether|if|when|no|what|how|in|these|following)\b)"
             r"[a-z0-9_+\-]+)")
LIST_INTRO = (r"\b(?:(?:is|are|was|were)\s+(?:not\s+)?(?:any\s+)?(?:one|none)\s+of|contains?\s+any\s+of|(?:is|are)\s+in\b|"
              r"(?:is|are)\s+not\s+in\b|matches\s+any\s+of)"
              r"(?:\s+(?:these|the\s+following|the\s+values|the\s+words|the\s+list))?(?:\s*,?\s*ignoring\s+case)?\s*:?\s*")
LIST_RE = re.compile(rf"({LIST_INTRO})({LIST_ITEM}(?:\s*(?:,\s*(?:or\s+|and\s+)?|\s+or\s+|\s+and\s+){LIST_ITEM})*)")

INCL = re.compile(r",?\s*\b(?:(?:and\s+)?(?:including|counting|with|plus|together\s+with|as\s+well\s+as|along\s+with)\s+"
                  r"(?:this|the\s+current|the\s+present)\s+(?:one|event|payment|transfer|transaction|cash[\s-]?out|"
                  r"card\s+payment|bill\s+payment)(?:\s+(?:itself|too|as\s+well))?|(?:this|the\s+current)\s+(?:one|event|"
                  r"payment|transfer|transaction)\s+(?:included|counted|also\s+counts|counts\s+too|counts\s+as\s+well|"
                  r"counts)|(?:and\s+)?this\s+one\s+too)\b\s*,?")
EXCL = re.compile(r",?\s*\b(?:(?:not\s+counting|excluding|without\s+counting|leaving\s+out|not\s+including|leave\s+out)\s+(?:this|the\s+current)"
                  r"\s+(?:one|event|payment|transfer|transaction)(?:\s+itself)?|leave\s+(?:this|the\s+current)\s+(?:one|event)\s+out)\b\s*,?")
INCL_IF = re.compile(r",?\s*\b(?:count(?:ing)?|including|include)\s+(?:this|the\s+current)\s+(?:one|event)\s+if\s+it\s+qualifies\b\s*,?")
ENDPOINTS = re.compile(r",?\s*\b(?:with\s+)?both\s+(?:endpoints|ends)(?:\s+of\s+the\s+window)?\s+(?:are\s+)?(?:included|inclusive|counted)\b\s*,?")

PHRASE_JOIN = [
    (re.compile(r"\bcity\s+or\s+district\b|\bdistrict\s+or\s+city\b"), "district"),
    # "and" inside a definition is not a conjunction of conditions
    (re.compile(r"\b(the\s+(?:larger|greater|bigger|higher|smaller|lower)\s+of\s+\S+)\s+and\b"), r"\1 /"),
    (re.compile(r"\band\s+(divid(?:ing|ed)\b)"), r"/ \1"),
    (re.compile(r"\band\s+(whose)\b"), r"/ \1"),  # "whose amount is ... and whose time is ...": one feature
    (re.compile(r"\b(the\s+customer)\s+and\s+(?:the\s+)?(payee)\b"), r"\1 / \2"),
    (re.compile(r"\bexpat(?:riate)?\s+famil(?:y|ies)\b"), "expat_family"),
    (re.compile(r"\b(logged|signed)\s+in\s+or\s+((?:made|sent)\s+)?(transfers?)\b"), r"\1 in / \2\3"),
    (re.compile(r",\s*(?:and\s+)?(?:if|when|where|provided\s+that)\s+"), " and "),
    (re.compile(r"\bis\s+missing\s+or\s+(?:is\s+)?null\b|\bmissing\s+or\s+null\b"), " ⟦missing⟧ "),
    (re.compile(r"\bor\s+(more|less|greater|fewer|higher|lower|above|older|younger|longer|earlier|later)\b"),
     r" or_\1 "),
    (re.compile(r"\bboth\s+ends\s+of\s+the\s+window\s+(?:are\s+)?(?:included|counted|inclusive)\b"), " "),
    (re.compile(r"\b(?:and\s+)?on\s+top\s+of\s+(?:both\s+of\s+)?(?:those|these|that|this|them|all\s+that|all\s+of\s+that|"
                r"both|the\s+(?:two|first\s+two)(?:\s+conditions)?)\b"), " and "),
    (re.compile(r"\bin\s+addition(?:\s+to\s+(?:that|those|both|this))?\b"), " and "),
    (re.compile(r"\b(?:as\s+well\s+as)\b"), " and "),
    (re.compile(r"\bat\s+the\s+same\s+time\b|\bon\s+top\s+of\s+that\b|\bbesides\b"), " "),
]

NOT_PREFIX = re.compile(r"^(?:it\s+is|it's|it\s+was)\s+not\s+(?:the\s+case|true)\s+that\s+|^not\s+(?:the\s+case\s+)?that\s+")

NUMBER_WORDS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "both": 2}


# --------------------------------------------------------------------------- parser
class Parser:
    def __init__(self, lits: list[str]):
        self.lits = lits
        self.slots: dict[str, Any] = {}

    def _slot(self, kind: str, value: Any, raw: str = "") -> str:
        key = f"{kind}{len(self.slots)}"
        self.slots[key] = (value, raw)
        return f" ⟦{key}⟧ "

    def parse_text(self, s: str) -> dict:
        s = " " + s + " "
        for rx, tok in EMPTY_PHRASES:
            s = rx.sub(lambda m, t=tok: " " + t + " ", s)
        s = ENDPOINTS.sub(" ", s)
        s = EXCL.sub(" ⟦excl⟧ ", s)  # before INCL: "not counting this one" contains "counting this one"
        s = INCL_IF.sub(" ⟦incl⟧ ", s)
        s = INCL.sub(" ⟦incl⟧ ", s)
        # parentheses, innermost first: atomic for splitting; a whole condition in parentheses is parsed again
        while True:
            s2 = re.sub(r"\(([^()]*)\)", lambda m: self._slot("p", None, m.group(1)), s)
            if s2 == s:
                break
            s = s2
        s = EVENT_TYPE_LIST.sub(lambda m: m.group(1).replace(":", " ") + self._slot("l", _type_codes(m.group(2)), m.group(2)), s)
        s = KIND_LIST.sub(lambda m: self._slot("k", None, m.group(0)), s)
        for rx, rep in PHRASE_JOIN:
            s = rx.sub(rep, s)
        s = LIST_RE.sub(lambda m: m.group(1).replace(":", " ") + self._slot("l", self._list_values(m.group(2)), m.group(2)), s)
        return self.parse(self._tokens(s), 0)

    @staticmethod
    def _tokens(s: str) -> list[str]:
        s = re.sub(r"\s+", " ", s).strip()
        return re.findall(r"⟦[^⟧]+⟧|[^\s,;:.]+|[,;:]|\.(?=\s|$)", s)

    def _list_values(self, raw: str) -> list:
        items = re.findall(LIST_ITEM, raw)
        return [i for i in items if i not in ("or", "and")]

    # ---- structure
    def parse(self, toks: list[str], depth: int) -> dict:
        toks = _strip(toks)
        if not toks:
            raise CompileError("empty condition")
        if depth > 12:
            raise CompileError("too deep")
        if len(toks) == 1 and re.fullmatch(r"⟦p\d+⟧", toks[0]):
            raw = self.slots[toks[0][1:-1]][1]  # "(a condition)": its inner slots are already in place
            inner = " " + raw + " "
            inner = KIND_LIST.sub(lambda m: self._slot("k", None, m.group(0)), inner)
            for rx, rep in PHRASE_JOIN:
                inner = rx.sub(rep, inner)
            inner = LIST_RE.sub(lambda m: m.group(1).replace(":", " ") + self._slot("l", self._list_values(m.group(2)), m.group(2)), inner)
            return self.parse(self._tokens(inner), depth + 1)
        joined = " ".join(toks)
        if joined in ("⟦emptyall⟧",):
            return {"all": []}
        if joined in ("⟦emptyany⟧",):
            return {"any": []}
        m = NOT_PREFIX.match(joined)
        if m:
            n = len(m.group(0).split())
            return {"not": self.parse(toks[n:], depth + 1)}

        # a group introduced with a colon: "all of these: a, b, and c"
        if ":" in toks:
            ci = toks.index(":")
            head = toks[:ci]
            kind = _intro_kind(head)
            if kind and _top_level(toks, ci):
                pre = head[:_intro_start(head)]
                items = _split_items(toks[ci + 1:])
                kids = [self.parse(i, depth + 1) for i in items]
                for j, k in enumerate(kids):
                    if k.get("fact") == SAME:
                        k["fact"] = kids[j - 1]["fact"] if j > 0 and "fact" in kids[j - 1] else UNKNOWN
                group = {kind: kids}
                pre = _strip(pre)
                if pre:  # "x, and all of these: ..." -> all[x, group]
                    left = self.parse(pre, depth + 1)
                    return _merge_all(left, group)
                return group

        parts, conj = _split_top(toks)
        if len(parts) > 1:
            kids = [self.parse(p, depth + 1) for p in parts]
            for i, k in enumerate(kids):
                if k.get("fact") == SAME:
                    k["fact"] = kids[i - 1]["fact"] if i > 0 and "fact" in kids[i - 1] else UNKNOWN
            return {"all" if conj == "and" else "any": kids}
        if toks[0] == "both":
            i = _find_match(toks, 1, "and")
            if i is not None:
                return {"all": [self.parse(toks[1:i], depth + 1), self.parse(toks[i + 1:], depth + 1)]}
        if toks[0] == "either":
            i = _find_match(toks, 1, "or")
            if i is not None:
                return {"any": [self.parse(toks[1:i], depth + 1), self.parse(toks[i + 1:], depth + 1)]}
        return self.leaf(toks)

    # ---- leaves
    def _expand(self, toks: list[str]) -> str:
        out = []
        for t in toks:
            if t.startswith("⟦") and t[1:-1] in self.slots:
                raw = self.slots[t[1:-1]][1]
                out.append(self._expand(self._tokens(raw)) if "⟦" in raw else raw)
            else:
                out.append(t)
        return " ".join(out)

    def leaf(self, toks: list[str]) -> dict:
        s = " ".join(toks)
        text = self._expand(toks)  # parentheses and kind lists restored
        return LeafReader(s, text, self.lits, self.slots).read()


def _merge_all(left: dict, group: dict) -> dict:
    if "all" in group:
        return {"all": [left] + group["all"]} if "all" not in left else {"all": left["all"] + group["all"]}
    return {"all": [left, group]}


INTRO_ALL = re.compile(r"\b(?:all|each|every|both|things|conditions|together|come\s+together|hold|apply)\b")
INTRO_ANY = re.compile(r"\b(?:any|at\s+least\s+one|one\s+or\s+more|either)\b")


def _intro_kind(head: list[str]) -> str | None:
    h = " ".join(head[-8:])
    if not re.search(r"\b(?:these|following|things|conditions|of\s+them|below)\b", h) and not re.search(
            r"\b(?:two|three|four|five|six)\b", h):
        return None
    if INTRO_ANY.search(h) and not re.search(r"\ball\b", h):
        return "any"
    if INTRO_ALL.search(h) or re.search(r"\b(?:two|three|four|five|six)\b", h):
        return "all"
    return None


def _intro_start(head: list[str]) -> int:
    # the intro starts at the last top-level conjunction or comma before the colon
    for i in range(len(head) - 1, -1, -1):
        if head[i] in (",", ";") or (head[i] in ("and", "or") and i > 0):
            return i
    return 0


def _top_level(toks: list[str], idx: int) -> bool:
    stack: list[str] = []
    for i, t in enumerate(toks[:idx]):
        if t == "both" and _opens_group(toks, i):
            stack.append("and")
        elif t == "either" and _opens_group(toks, i):
            stack.append("or")
        elif stack and t == stack[-1]:
            stack.pop()
    return not stack


def _strip(toks: list[str]) -> list[str]:
    glue = {",", ";", ":", ".", "and", "or", "then", "if", "when", "whenever", "also", "so", "that", "where"}
    a, b = 0, len(toks)
    while a < b and toks[a] in glue - {"that"}:
        a += 1
    while b > a and toks[b - 1] in glue:
        b -= 1
    return toks[a:b]


def _split_top(toks: list[str]) -> tuple[list[list[str]], str | None]:
    """Split at conjunctions that are not consumed by both/either and not after a colon group."""
    stack: list[str] = []
    cuts: list[tuple[int, str]] = []
    for i, t in enumerate(toks):
        if t == ":" and not stack:
            break
        if t == "both" and _opens_group(toks, i):
            stack.append("and")
        elif t == "either" and _opens_group(toks, i):
            stack.append("or")
        elif t in ("and", "or"):
            if stack and stack[-1] == t:
                stack.pop()
            elif not stack and i > 0:
                cuts.append((i, t))
    if not cuts:
        return [toks], None
    kinds = {c for _, c in cuts}
    conj = "and" if "and" in kinds else "or"
    idx = [i for i, c in cuts if c == conj]
    parts, prev = [], 0
    for i in idx:
        parts.append(toks[prev:i])
        prev = i + 1
    parts.append(toks[prev:])
    parts = [_strip(p) for p in parts]
    return [p for p in parts if p], conj


def _opens_group(toks: list[str], i: int) -> bool:
    nxt = toks[i + 1] if i + 1 < len(toks) else ""
    return nxt not in ("of", ",", ":", "true", "met", "hold", "apply", "matter")  # "are both true:" opens nothing


def _find_match(toks: list[str], start: int, want: str) -> int | None:
    stack: list[str] = []
    for i in range(start, len(toks)):
        t = toks[i]
        if t == "both" and _opens_group(toks, i):
            stack.append("and")
        elif t == "either" and _opens_group(toks, i):
            stack.append("or")
        elif t in ("and", "or"):
            if stack and stack[-1] == t:
                stack.pop()
            elif not stack and t == want:
                return i
    return None


def _split_items(toks: list[str]) -> list[list[str]]:
    stack: list[str] = []
    items, cur = [], []
    for i, t in enumerate(toks):
        if t == "both" and _opens_group(toks, i):
            stack.append("and")
        elif t == "either" and _opens_group(toks, i):
            stack.append("or")
        elif t in ("and", "or") and stack and stack[-1] == t:
            stack.pop()
            cur.append(t)
            continue
        if t == ":" and not stack:
            stack.append(":")  # a nested colon group runs to the end of the list
        if not stack and (t in (",", ";") or (t in ("and", "or") and cur)):
            if cur:
                items.append(cur)
            cur = []
            continue
        cur.append(t)
    if cur:
        items.append(cur)
    items = [_strip(i) for i in items]
    return [i for i in items if i]


# --------------------------------------------------------------------------- leaf reading
OPS = [  # (regex, op) ; the number is group "n"
    (rf"\b(?:no|not)\s+more\s+than\s+(?P<n>{NUM})", "lte"),
    (rf"\bat\s+most\s+(?P<n>{NUM})", "lte"),
    (rf"\b(?:no|not)\s+(?:less|fewer)\s+than\s+(?P<n>{NUM})", "gte"),
    (rf"\bat\s+least\s+(?P<n>{NUM})", "gte"),
    (rf"(?P<n>{NUM})(?:\s+[a-z%'⟦⟧\d]+){{0,3}}?\s+or_(?:more|greater|higher|above|older|longer)", "gte"),
    (rf"(?P<n>{NUM})(?:\s+[a-z%'⟦⟧\d]+){{0,3}}?\s+or_(?:less|fewer|lower|younger)", "lte"),
    (rf"\b(?:more|greater|higher|larger|bigger|longer|older)\s+than\s+(?P<n>{NUM})", "gt"),
    (rf"\b(?:less|fewer|lower|smaller|shorter|younger)\s+than\s+(?P<n>{NUM})", "lt"),
]
OPS = [(re.compile(p), o) for p, o in OPS]
FILTER_PREFIX = re.compile(r"\b(?:of|worth|each|whose\s+amount\s+is|with\s+an?\s+amount\s+of|amounting\s+to|for|"
                           r"each\s+of|each\s+for|apiece|valued\s+at|with\s+amounts?\s+of)\s*$")


STRONG_FILTER_PREFIX = re.compile(r"\b(?:of|worth|each|whose\s+amount\s+is|with\s+an?\s+amount\s+of|amounting\s+to|"
                                  r"valued\s+at|with\s+amounts?\s+of)\s*$")


class LeafReader:
    def __init__(self, s: str, text: str, lits: list[str], slots: dict):
        self.s = s  # with slot tokens
        self.text = text  # slots expanded (parens, kind lists)
        self.lits = lits
        self.slots = slots

    # value helpers
    def _lit(self, tok: str) -> str | None:
        m = re.fullmatch(r"⟦q(\d+)⟧", tok.strip())
        return self.lits[int(m.group(1))] if m else None

    def read(self) -> dict:
        d = self._read()
        v = d.get("value")
        strish = isinstance(v, str) or (isinstance(v, list) and v and all(isinstance(x, str) for x in v))
        if d["fact"] == "txn.geo_is_home" and strish and "whether" not in self.text:
            d["fact"] = "event.customer.home_geo"  # a place name compared: the home city itself
        return d

    def _read(self) -> dict:
        s = self.s
        if "⟦emptycontains⟧" in s:
            return self._leaf(s.replace("⟦emptycontains⟧", ""), "contains_any", [])
        if "⟦emptyin⟧" in s:
            return self._leaf(s.replace("⟦emptyin⟧", ""), "in", [])
        if "⟦emptynotin⟧" in s:
            return self._leaf(s.replace("⟦emptynotin⟧", ""), "not_in", [])
        if "⟦missing⟧" in s and not any(rx.search(s.split("⟦missing⟧", 1)[1]) for rx, _ in OPS):
            return self._leaf(s.replace("⟦missing⟧", ""), "is_missing", None)

        lm = re.search(r"(?P<intro>.*?)⟦(?P<k>l\d+)⟧", s)
        if lm:
            intro = lm.group("intro")
            vals_raw = self.slots[lm.group("k")][0]
            if re.search(r"contains?\s+any\s+of|matches\s+any\s+of", intro):
                op = "contains_any"
            elif re.search(r"\bnone\s+of|\bnot\s+(?:any\s+)?one\s+of|\bnot\s+in\b", intro):
                op = "not_in"
            else:
                op = "in"
            phrase = re.sub(rf"{LIST_INTRO}$", "", intro).strip()
            fact = self._fact(phrase, op)
            vals = [self._value(v, fact) for v in vals_raw]
            if op == "contains_any":
                vals = [v for v in vals]
            return {"fact": fact, "op": op, "value": vals}

        # neq
        m = re.search(r"\b(?:is|was|are)\s+(?:not\s+equal\s+to|something\s+other\s+than|different\s+from|not\s+the\s+same\s+as)"
                      r"|\b(?:does|do)\s+not\s+equal\b|\bisn't\s+equal\s+to\b|\bnot\s+equal\s+to\b", s)
        if m:
            phrase, val = s[:m.start()], s[m.end():]
            fact = self._fact(phrase + " " + val, "neq", phrase_only=phrase)
            return {"fact": fact, "op": "neq", "value": self._value(val.strip(), fact)}

        # numeric comparisons
        found = []
        for rx, op in OPS:
            for mm in rx.finditer(s):
                found.append((mm.start(), mm.end(), op, int(mm.group("n")), mm))
        if found:
            found = _dedupe_overlaps(found)
            if len(found) > 1:
                keep = [f for f in found if not FILTER_PREFIX.search(s[:f[0]])]
                if not keep:  # "used for 2 or more ... of at least 10000 each": "of" marks the filter, "for" does not
                    keep = [f for f in found if not STRONG_FILTER_PREFIX.search(s[:f[0]])]
                found = keep or found
            a, b, op, n, _ = found[-1]
            if op in ("gte",) and re.search(r"\baged?\b", s) and not re.search(r"account\s+age|days", s):
                band = _age_band(s)
                if band:
                    return {"fact": "event.customer.age_band", "op": "eq", "value": band}
            rest = s[:a] + " ⟦cmp⟧ " + s[b:]
            if re.fullmatch(r"(?:\s|\bis\b|\bare\b|\bwas\b|\bbe\b|\bit\b|taka|minutes?|times|days|⟦cmp⟧)*", rest):
                return {"fact": SAME, "op": op, "value": n}  # "at least 1 and no more than 4": subject elided
            fact = self._fact(s, op, phrase_only=rest)
            return {"fact": fact, "op": op, "value": n}

        # equality with an explicit value
        m = re.search(r"\b(?:is\s+equal\s+to|equals|is\s+exactly|equal\s+to|is\s+set\s+to|=)\s+(?P<v>.+)$", s)
        if m:
            fact = self._fact(s[:m.start()], "eq")
            return {"fact": fact, "op": "eq", "value": self._value(m.group("v"), fact)}
        m = re.search(r"\b(?:is|was|are|were|be)\s+(?P<v>⟦q\d+⟧|the\s+string\s+⟦q\d+⟧|the\s+number\s+"
                      rf"{NUM}|true|false|null|{NUM}(?:\s+(?:taka|minutes?|days?|percent|%|times))?)\s*$", s)
        if m:
            fact = self._fact(s[:m.start()], "eq")
            return {"fact": fact, "op": "eq", "value": self._value(m.group("v"), fact)}
        m = re.search(r"(?P<v>⟦q\d+⟧)\s*$", s)
        if m:
            fact = self._fact(s[:m.start()], "eq")
            return {"fact": fact, "op": "eq", "value": self._value(m.group("v"), fact)}

        # "the rail is INTERNAL": a bare published enum value
        m = re.search(r"\b(?:is|was|equals)\s+(?P<v>[a-z0-9_+\-]+)\s*$", s)
        if m:
            fact = self._fact(s[:m.start()], "eq")
            if fact in ENUMS or fact in ("event.customer.segment", "event.customer.age_band"):
                v = _enum_value(fact, m.group("v"))
                if v is not None and v in ENUM_VALUES.get(fact, ()):
                    return {"fact": fact, "op": "eq", "value": v}

        # implicit forms: enums said in words, booleans said as statements
        return self._implicit(s)

    def _leaf(self, phrase: str, op: str, value: Any) -> dict:
        d = {"fact": self._fact(phrase, op), "op": op, "value": value}
        if op == "is_missing":
            del d["value"]
        return d

    def _value(self, raw: str, fact: str) -> Any:
        raw = raw.strip().rstrip(".,;")
        lit = self._lit(raw)
        if lit is not None:
            return lit
        m = re.fullmatch(r"the\s+string\s+(⟦q\d+⟧)", raw)
        if m:
            return self._lit(m.group(1))
        m = re.fullmatch(rf"(?:the\s+number\s+)?({NUM})(?:\s+(?:taka|minutes?|days?|percent|%|times|hours?))?", raw)
        if m:
            return int(m.group(1))
        if raw in ("true", "false"):
            return raw == "true"
        if raw == "null":
            return None
        ev = _enum_value(fact, raw)
        if ev is not None:
            return ev
        return raw.upper()

    def _implicit(self, s: str) -> dict:
        t = self.text
        # enum paraphrases
        if re.search(r"\b(?:sent|made|paid|going|goes|done|moved)?\s*(?:by|over|via|through|on|using)\s+(?:the\s+)?"
                     r"(npsb|beftn|rtgs|internal)\b", t) or re.search(r"\b(npsb|beftn|rtgs)\b", t) or re.search(
                r"\binternal\s+transfer", t):
            m = re.search(r"\b(npsb|beftn|rtgs|internal)\b", t)
            return {"fact": "event.rail", "op": "eq", "value": m.group(1).upper()}
        seg = _segment_in(t)
        if seg and not re.search(r"\bage", t):
            return {"fact": "event.customer.segment", "op": "eq", "value": seg}
        band = _age_band(t)
        if band:
            return {"fact": "event.customer.age_band", "op": "eq", "value": band}
        if re.search(r"\bonline\b", t) and re.search(r"card|entry|used|made|payment", t):
            return {"fact": "event.entry_mode", "op": "eq", "value": "ONLINE"}
        if re.search(r"point[\s-]+of[\s-]+sale|\bpos\b|in[\s-]person|in[\s-]store|card[\s-]present", t):
            return {"fact": "event.entry_mode", "op": "eq", "value": "POS"}
        # boolean statements
        fact = self._fact(s, "eq")
        neg = bool(re.search(r"\b(?:not|isn't|wasn't|hasn't|didn't|doesn't|away\s+from|outside|other\s+than)\b", t))
        if fact == "counterparty.is_new":
            if re.search(r"\bnever\b|\bnew\b|first\s+time|not\s+(?:been\s+)?paid", t):
                return {"fact": fact, "op": "eq", "value": True}
            return {"fact": fact, "op": "eq", "value": False}
        if fact == "event.success":
            ok = bool(re.search(r"succe|worked|went\s+through", t)) and not neg
            if re.search(r"fail|unsuccessful|did\s+not\s+work", t):
                ok = False
            return {"fact": fact, "op": "eq", "value": ok}
        if fact == "event.type":
            kinds = _kinds(t)
            if len(kinds) == 1:
                return {"fact": fact, "op": "eq", "value": next(iter(kinds))}
        return {"fact": fact, "op": "eq", "value": not neg}

    # ---- fact resolution
    def _fact(self, phrase: str, op: str, phrase_only: str | None = None) -> str:
        full = self._expand_str(phrase)
        p = self._expand_str(phrase_only) if phrase_only is not None else full
        return resolve_fact(full, p)

    def _expand_str(self, s: str) -> str:
        def rep(m: re.Match) -> str:
            k = m.group(1)
            if k in ("incl", "excl", "cmp", "missing"):
                return m.group(0)
            if k in self.slots:
                return " " + str(self.slots[k][1]) + " "
            if k.startswith("q"):
                return ' "' + self.lits[int(k[1:])] + '" '
            return " " + k + " "
        return re.sub(r"⟦([^⟧]+)⟧", rep, s)


def _dedupe_overlaps(found: list) -> list:
    found.sort(key=lambda f: (f[0], -(f[1] - f[0])))
    out = []
    for f in found:
        if out and f[0] < out[-1][1]:
            continue
        out.append(f)
    return out


SEGMENTS = [
    (r"\bexpat(?:riate)?[\s_-]+famil(?:y|ies)\b", "EXPAT_FAMILY"),
    (r"\bstudents?\b", "STUDENT"),
    (r"\bsalaried\b", "SALARIED"),
    (r"\bbusiness(?:es)?\b(?!\s+days)", "BUSINESS"),
    (r"\belderly\b", "ELDERLY"),
    (r"\bgeneral\b", "GENERAL"),
]


def _segment_in(t: str) -> str | None:
    for p, v in SEGMENTS:
        if re.search(p, t):
            return v
    return None


def _age_band(t: str) -> str | None:
    m = re.search(r"\b(18-25|26-35|36-45|46-59|60\+)", t)
    if m:
        return m.group(1)
    if re.search(r"\b60\s+(?:years?\s+(?:old\s+)?)?(?:or_more|or_older|or_above|and\s+(?:over|above|older)|plus)\b|\b60\s*\+", t):
        return "60+"
    m = re.search(r"\b(18|26|36|46)\s+(?:to|through|-|and)\s+(25|35|45|59)\b", t)
    if m:
        return f"{m.group(1)}-{m.group(2)}"
    return None


ENUMS = {
    "event.rail": {"npsb": "NPSB", "beftn": "BEFTN", "rtgs": "RTGS", "internal": "INTERNAL"},
    "event.entry_mode": {"online": "ONLINE", "pos": "POS", "point of sale": "POS", "in person": "POS"},
    "event.verdict": {"fraud": "FRAUD", "legit": "LEGIT", "legitimate": "LEGIT"},
}


ENUM_VALUES = {
    "event.rail": {"NPSB", "BEFTN", "RTGS", "INTERNAL"},
    "event.entry_mode": {"ONLINE", "POS"},
    "event.verdict": {"FRAUD", "LEGIT"},
    "event.customer.segment": {"STUDENT", "SALARIED", "BUSINESS", "ELDERLY", "EXPAT_FAMILY", "GENERAL"},
    "event.customer.age_band": {"18-25", "26-35", "36-45", "46-59", "60+"},
}


def _enum_value(fact: str, raw: str) -> Any:
    r = raw.lower().strip()
    if fact == "event.customer.segment":
        return _segment_in(r) or raw.upper()
    if fact == "event.customer.age_band":
        return _age_band(r) or raw
    if fact == "event.type":
        k = _kinds(r)
        if len(k) == 1:
            return next(iter(k))
        return raw.upper().replace(" ", "_")
    table = ENUMS.get(fact)
    if table:
        for k, v in table.items():
            if k in r:
                return v
    return None


# --------------------------------------------------------------------------- keyword matching
def _kinds(t: str) -> set[str]:
    """Event kinds mentioned in t, excluding references to the current event ("this transfer")."""
    t = re.sub(r"\b(?:this|the\s+current|the\s+present)\s+(?:one|event|payment|transfer|transaction|cash[\s-]?out|"
               r"card\s+payment|bill\s+payment|login)\b", " ", t)
    found: set[str] = set()
    work = t
    if re.search(r"fail(?:ed|s|ing)?\s+(?:to\s+)?(?:log|sign)|(?:log|sign)[\s-]?ins?\s+(?:that\s+)?fail|unsuccessful\s+(?:log|sign)"
                 r"|wrong\s+password|log[\s-]?in\s+failures?|failed\s+attempts?", work):
        found.add("LOGIN")
    if re.search(r"\blogged\s+in\b|\bsigned\s+in\b|\blog\s+in\b", work):
        found.add("LOGIN")
    if re.search(r"\bsim\b.*\b(?:swap|swapped|replaced|changed)\b", work):
        found.add("SIM_SWAP")
    if re.search(r"password.*\breset\b|\breset\b.*password", work):
        found.add("PASSWORD_RESET")
    if re.search(r"\bdevice\s+change|changed\s+(?:their|the|his|her)\s+device|moved\s+.*\bto\s+a\s+new\s+device|"
                 r"switched\s+(?:to\s+a\s+new\s+)?device", work):
        found.add("DEVICE_CHANGE")
    for p, types in KIND_WORDS:
        for m in re.finditer(rf"\b(?:{p})\b", work):
            found.update(types)
            work = work[:m.start()] + " " * (m.end() - m.start()) + work[m.end():]
    if re.search(r"\btransferred\b", work):
        found.add("TRANSFER")
    if re.search(r"\bsent\s+money\b|\bsending\s+money\b|\bmoney\s+sent\b", t) and not found:
        found.add("TRANSFER")
    return found


def _window(p: str) -> int | None:
    m = re.search(r"(\d+)\s+minutes?\s+(?:immediately\s+|right\s+|just\s+)?(?:before|prior|preceding|leading|up\s+to|ahead)"
                  r"|(?:last|past|previous|preceding|prior)\s+(\d+)\s+minutes?", p)
    if not m:
        return None
    return int(m.group(1) or m.group(2))


def _key(p: str) -> set[str]:
    keys = set()
    if re.search(r"\b(?:same|this|that|the|one)\s+(?:payee|recipient|beneficiary|receiving\s+account|destination)|payee'?s?\s+account"
                 r"|\bto\s+the\s+same\b|same\s+counterparty", p):
        keys.add("payee")
    if re.search(r"\b(?:same|this|that|the)\s+card\b", p):
        keys.add("card")
    if re.search(r"\b(?:same|this|that|the|one)\s+(?:device|phone|handset)\b|\bdevice\s+used\b|on\s+the\s+device", p):
        keys.add("device")
    if re.search(r"\b(?:same|this|that|the)\s+customer\b|\bthey\b|\btheir\b|\bcustomer's\b|\bhe\b|\bshe\b", p):
        keys.add("customer")
    if re.search(r"\b(?:same|this|that|the|their|customer's)\s+account\b|\bfrom\s+the\s+account\b", p):
        keys.add("account")
    return keys


def _agg(p: str) -> str | None:
    if re.search(r"\b(?:different|distinct|unique|separate)\b", p):
        return "distinct"
    if re.search(r"\b(?:largest|biggest|highest|maximum|max|single\s+largest|largest\s+single|most\s+expensive)\b", p):
        return "max"
    if re.search(r"\b(?:total|sum|summed|combined|add(?:s|ed)?\s+up|altogether|in\s+all|together)\b", p):
        return "sum"
    if re.search(r"\b(?:number|how\s+many|count|times|many)\b", p):
        return "count"
    return None


def _amount_filter(p: str, n: int) -> bool:
    """n filters the counted events unless it is the comparison threshold ("... is at least 100")."""
    for m in re.finditer(rf"\b{n}\b", p):
        pre = re.sub(r"(?:(?:at\s+(?:least|most)|no\s+(?:more|less)\s+than|more\s+than|less\s+than|the\s+number)\s*)+$", "",
                     p[:m.start()].rstrip()).rstrip()
        if not re.search(r"\b(?:is|was|are|equals)$", pre) or re.search(r"\bamounts?\s+(?:is|was|are|equals)$", pre):
            return True
    return False


def _filter(p: str) -> str | None:
    if re.search(r"fail|unsuccessful|wrong\s+password", p):
        return "failed"
    if re.search(r"\bsuccessful(?:ly)?\b|\bsucceeded\b|\bworked\b", p):
        return "successful"
    if _amount_filter(p, 10000):
        return "amount>=10000"
    if _amount_filter(p, 100):
        return "amount<=100"
    if re.search(r"⟦missing⟧|first\s+payment\s+date|never\s+(?:been\s+)?paid|new\s+payees?|not\s+paid\s+before|first[\s-]time\s+payees?|"
                 r"payees?\s+(?:they|the\s+customer|this\s+customer)\s+(?:had|has)\s+never", p):
        return "new_payee"
    return None


def _incl(p: str) -> bool | None:
    if "⟦incl⟧" in p or re.search(r"including\s+this|counting\s+this|this\s+one\s+(?:included|too|counts)", p):
        return True
    if "⟦excl⟧" in p or re.search(r"not\s+counting\s+this|excluding\s+this", p):
        return False
    return None


FOREIGN = re.compile(r"\b(?:risk|credit|fraud)\s+score|\bscore\b|loyalty|\btier\b|\blimit\b|manufactur|fingerprint|integrity|"
                     r"\boperator\b|ip\s+address|e-?mail|gender|nationality|\bincome\b|\bbrowser\b|\bos\s+version|vpn|"
                     r"\bemulator\b|\brooted\b|jailbr|\bkyc\s+(?:level|status|tier)")
MINS_SINCE = re.compile(r"\bminutes?\s+(?:ago|since|have\s+passed|had\s+passed|passed|elapsed|have\s+gone\s+by|went\s+by)"
                        r"|\bhow\s+(?:many|long)\b.*\bminutes?\b.*\b(?:since|ago|after)\b|\bminutes?\s+after\b"
                        r"|\bwhole\s+minutes\b|\bminutes\s+from\b|\bsince\s+(?:the|their|this)\b.*\bminutes?\b"
                        r"|\bminutes?\b.*\bsince\b|\bago\b")


def resolve_fact(full: str, p: str) -> str:
    """Map a phrase to one keyword. `full` includes the comparison words, `p` excludes them."""
    f = " " + re.sub(r"\s+", " ", full.lower()) + " "
    w = _window(re.sub(r"⟦cmp⟧", " ", p.lower()))

    if re.search(r"^\s*(?:whether\s+)?(?:this|the\s+current)\s+event(?:\s+(?:is|was)\b|\s*$)", f):
        return "event.type"
    if FOREIGN.search(f):
        return UNKNOWN  # names something no keyword describes: behaves as missing
    if "beneficiar" in f and re.search(r"minute|since|ago", f):
        return "counterparty.mins_since_beneficiary_add"
    if (re.search(r"confirmed", f) and "fraud" in f) or re.search(r"verdict\s+of\s+fraud|fraud\s+verdict", f):
        return "counterparty.confirmed_fraud"

    kinds = _kinds(f)
    feature_cue = (w is not None or MINS_SINCE.search(f) or re.search(r"\b(?:latest|last|most\s+recent|previous|earlier)\b", f))
    if feature_cue and not re.search(r"first\s+paid|days\s+ago|\bdays\b", f):
        if not kinds and re.search(r"\b(?:same|this)\s+card\b", f):
            kinds = {"CARD_TXN"}  # "payments using the same card"
        name = _match_feature(f, p.lower(), w, kinds)
        if name:
            return name
        if w is not None:
            return UNKNOWN  # a window the table does not define
    if re.search(r"first\s+paid|first\s+sent|first\s+(?:started\s+)?paying", f) and re.search(r"\bdays?\b", f):
        return "counterparty.first_seen_days"
    if re.search(r"never\s+(?:been\s+)?paid|new\s+payee|payee\s+is\s+new|not\s+paid\s+.*before|first[\s-]time\s+payee|"
                 r"(?:has|have|had)\s+(?:already\s+)?paid\s+.*before|paid\s+(?:this|the)\s+payee\s+before|"
                 r"payee\s+(?:they|the\s+customer|this\s+customer)\s+(?:has|have|had)\s+(?:never|not)|"
                 r"whether\s+the\s+payee\s+is\s+new|paying\s+(?:this|the)\s+(?:\w+\s+)?payee\s+for\s+the\s+first\s+time", f):
        return "counterparty.is_new"
    if re.search(r"percent|%|percentage|per\s+cent", f) and re.search(r"month", f):
        return "txn.amount_pct_of_monthly_avg"
    if re.search(r"average\s+monthly|monthly\s+average|monthly\s+outgoing|per\s+month|a\s+month|each\s+month", f):
        return "event.customer.avg_monthly_out"
    if re.search(r"\bbalance\b|could\s+still\s+spend|can\s+still\s+spend|available\s+(?:to\s+spend|funds|money)|"
                 r"left\s+to\s+spend|still\s+(?:has|have)\s+available", f):
        return "account.balance"
    if re.search(r"\bhour\b|o'clock|\bclock\b", f):
        return "txn.hour"
    if re.search(r"\bhome\b|\busual\s+(?:city|district|place|area|location)|usually\s+based|is\s+usually\s+(?:based|located)", f):
        if re.search(r"\bwhether\b", f):
            return "txn.geo_is_home"
        if re.match(r"\s*(?:the\s+)?(?:customer's|customers'|their)\s+(?:usual|home)\b", f):
            return "event.customer.home_geo"  # the profile field itself is the subject
        if re.search(r'"', f) or re.search(r"home\s+(?:city|district|geo)\s+(?:is|equals)|customer's\s+home\s+(?:city|district)"
                                           r"\s+(?:is|equals)", f):
            return "event.customer.home_geo"
        return "txn.geo_is_home"
    if re.search(r"account\s+(?:was\s+|has\s+been\s+)?opened|account\s+age|age\s+of\s+the\s+account|account\s+is\s+\S+\s+days\s+old"
                 r"|opened\s+the\s+account|account\s+has\s+existed|age\s+of\s+(?:the\s+)?(?:customer's\s+)?account|days\s+old|since\s+.*open", f):
        return "event.customer.account_age_days"
    if re.search(r"last\s+active|inactive|dormant|since\s+.*last\s+(?:activity|used|active)|last\s+activity|been\s+active", f):
        return "event.customer.last_active_days"
    if re.search(r"age\s+band|age\s+group|\baged?\b|years?\s+old", f):
        return "event.customer.age_band"
    if re.search(r"\bsegment\b", f):
        return "event.customer.segment"
    if re.search(r"\brail\b|payment\s+(?:network|system|channel)", f):
        return "event.rail"
    if re.search(r"\bmemo\b|\bnote\b|\bmessage\b|\breference\s+text\b|\bdescription\b", f):
        return "event.memo"
    if re.search(r"\bmerchant\b", f):
        if re.search(r"countr", f):
            return "event.merchant.country"
        if re.search(r"categor|sells|sold|kind\s+of|type\s+of|business", f):
            return "event.merchant.category"
        return "event.merchant.id"
    if re.search(r"payee|counterparty|recipient|receiving|beneficiary\s+of\s+the\s+transfer|sent\s+to", f) and not re.search(
            r"beneficiary\s+add|added|saved", f):
        if re.search(r"\bbank\b", f):
            return "event.counterparty.bank"
        if re.search(r"\bname\b|\bnamed\b|\bcalled\b", f):
            return "event.counterparty.name"
        if re.search(r"first\s+(?:paid|seen)|date", f):
            return "event.counterparty.first_seen"
        return "event.counterparty.account_id"
    if re.search(r"beneficiar|saved\s+payee|added\s+payee|payee\s+(?:that\s+was\s+)?(?:added|saved)", f):
        if re.search(r"\bbank\b", f):
            return "event.beneficiary.bank"
        if re.search(r"\bname\b|\bnamed\b|\bcalled\b", f):
            return "event.beneficiary.name"
        return "event.beneficiary.account_id"
    if re.search(r"\bagent\b", f):
        return "event.agent_id"
    if re.search(r"\bmerchant\b|\bshop\b|\bstore\b", f):
        if re.search(r"countr", f):
            return "event.merchant.country"
        if re.search(r"categor|sells|kind\s+of|type\s+of|business", f):
            return "event.merchant.category"
        return "event.merchant.id"
    if re.search(r"entry\s+mode|how\s+the\s+card\s+was\s+used|card\s+was\s+(?:used|present)", f):
        return "event.entry_mode"
    if re.search(r"\bbiller\b|category\s+of\s+(?:the\s+)?(?:current\s+)?bill|kind\s+of\s+bill|type\s+of\s+bill|bill\s+(?:category|type|is\s+for)|category\s+of\s+(?:the\s+)?bill", f):
        return "event.biller_category"
    if re.search(r"remittance|source\s+country|came\s+from|sent\s+from|from\s+abroad", f) and re.search(r"countr|from", f):
        return "event.source_country"
    if re.search(r"salary|employer|who\s+paid|\bsource\b|paid\s+by", f):
        return "event.source"
    if re.search(r"ref(?:erence)?[\s_]seq|referenced\s+event|earlier\s+event\s+the\s+verdict|sequence\s+number", f):
        return "event.ref_seq"
    if re.search(r"\bverdict\b|analysts'?\s+finding", f):
        return "event.verdict"
    if re.search(r"\bold\s+device|previous\s+device|device\s+before|device\s+replaced|replaced\s+device", f):
        return "event.old_device_id"
    if re.search(r"\bnew\s+device|device\s+after|device\s+adopted|adopted\s+device", f):
        return "event.new_device_id"
    if re.search(r"\bmethod\b|(?:how|way)\s+the\s+password\s+was\s+reset|reset\s+(?:by|via|through|using)", f):
        return "event.method"
    if re.search(r"\bcard\b", f) and re.search(r"\bid\b|\bcard\s+(?:is|was|used|number)|\"", f):
        return "event.card_id"
    if re.search(r"\bdevice\b|\bphone\b|\bhandset\b", f):
        return "event.device_id"
    if re.search(r"\bgeo\b|\bcity\b|\bdistrict\b|\bplace\b|\blocation\b|\bwhere\b|\bmade\s+(?:in|from)\b|\bfrom\s+\"", f):
        return "event.geo"
    if re.search(r"login.*(?:succe|work)|(?:succe|work).*login|\bsuccess\b|logged\s+in\s+successfully", f):
        return "event.success"
    if re.search(r"customer\s+id|customer\s+(?:is|identifier)|\bcustomer\s+\"|identifier\s+(?:of|assigned\s+to)\s+(?:the|this)\s+(?:event's\s+)?customer", f):
        return "event.customer.id"
    if re.search(r"account\s+id|own\s+(?:bank\s+)?account|account\s+(?:is|number)|\baccount\s+\"|customer's\s+bank\s+account", f):
        return "event.account_id"
    if re.search(r"\bamount\b|\btaka\b|\bvalue\b|\bsize\b|\bworth\b|\bfor\s+\d", f):
        return "event.amount"
    if re.search(r"\b(?:event|it|this)\s+(?:is|was)\s+(?:an?\s+)?|\btype\b|kind\s+of\s+event", f) and kinds:
        return "event.type"
    return UNKNOWN


def _match_feature(f: str, p: str, w: int | None, kinds: set[str]) -> str | None:
    is_since = bool(MINS_SINCE.search(f)) and w is None
    agg = "mins_since" if is_since else _agg(re.sub(r"⟦cmp⟧", " ", p))
    latest = w is None and not is_since and re.search(r"\b(?:latest|last|most\s+recent|previous)\b", f)
    if latest:
        if re.search(r"\bmemo\b|\bnote\b|\bmessage\b", f):
            agg = "latest_memo"
        elif re.search(r"method|how", f) and "PASSWORD_RESET" in kinds:
            return "f.last_reset_method"
        elif re.search(r"new\s+device|device\s+(?:it|they|the\s+account)\s+(?:was\s+)?(?:moved|changed|switched)\s+to|"
                       r"device\s+after", f):
            return "f.new_device"
        elif "DEVICE_CHANGE" in kinds and re.search(r"device", f) and not re.search(r"minute", f):
            return "f.new_device"
    if agg == "latest_memo":
        if "MFS_CASHOUT" in kinds or kinds >= set(OUT_TYPES):
            return "f.last_out_memo"
        return "f.last_memo"
    flt = _filter(f)
    incl = _incl(f)
    keys = _key(f)

    cands = []
    for feat in FEATURES.values():
        if feat.agg in ("latest",):
            continue
        if is_since != (feat.agg == "mins_since"):
            continue
        if w is not None and feat.window != w:
            continue
        if w is None and feat.window is not None:
            continue
        cands.append(feat)
    if not cands:
        return None

    def score(feat) -> tuple:
        ft = set(feat.types)
        k = kinds - ({"LOGIN"} if feat.types != ("LOGIN",) and "LOGIN" in kinds and len(kinds) > len(ft) else set())
        type_ok = (k == ft) if kinds else False
        type_overlap = len(k & ft)
        agg_ok = agg is None or agg == feat.agg or (agg == "count" and feat.agg == "count")
        flt_ok = (feat.filter_desc == flt) if flt in ("failed", "successful", "new_payee") else (
            feat.filter_desc is None or feat.filter_desc == flt)
        if flt in ("amount>=10000", "amount<=100") and feat.filter_desc is None:
            flt_ok = True  # the number may be the threshold, not a filter
            flt_bonus = 0
        else:
            flt_bonus = 1 if flt_ok else 0
        if flt is None and feat.filter_desc in ("amount>=10000", "amount<=100", "new_payee"):
            flt_bonus = -1
        if flt in ("amount>=10000", "amount<=100") and feat.filter_desc == flt:
            flt_bonus = 2
        key_ok = feat.key in keys
        incl_ok = 0 if incl is None else (1 if incl == feat.include_current else -1)
        if incl is None and feat.include_current:
            incl_ok = -0.5
        return (type_ok, flt_bonus, agg_ok, type_overlap, key_ok, incl_ok)

    cands.sort(key=score, reverse=True)
    best = cands[0]
    sc = score(best)
    # a description that fits no defined feature (wrong kinds or wrong measure) reads a missing fact (§1.6 item 5)
    if not sc[2]:
        return None
    if flt == "successful" and best.filter_desc != flt:
        return None  # e.g. successful logins in 45 minutes: no such feature
    if not sc[0] and not (sc[3] > 0 and sc[4]):
        return None
    return best.name
