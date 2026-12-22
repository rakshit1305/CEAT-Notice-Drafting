"""Put every value into the shape its field expects, wherever it came from.

The model returns what it reads, in the words it reads it in. On the hosted
console that meant:

- "on receipt of this notice" in a date field, which crashed the page;
- "Clause 12.1(a)" in a clause field, which the notice then printed as
  "Clause Clause 12.1(a)";
- "breach" and "individual/proprietor" for choices whose values are "Breach"
  and "Individual / sole proprietor", so the notice silently took the wrong
  branch (a breach termination was drafted as if no ground had been given);
- "DEALERSHIP AGREEMENT" printed in capitals mid-sentence.

normalise() fixes those before anything is stored, and says what it changed so
the change shows in the review notes rather than happening silently. It never
invents a value: something it cannot place is dropped and reported.
"""
from __future__ import annotations

import re

from .schema import MODES, QUESTIONS, TABLE_COLS, label
from .words import iso, iso_or_window, is_plain_amount, to_float

# Every field that holds a date. Anything here that does not parse as a date
# is not stored.
DATE_FIELDS = {
    "notice_date", "reply_date", "presented_date", "dishonour_date", "memo_date",
    "part_paid_date", "as_on_date", "prior_date", "claim_date", "rejection",
    "agreement_date", "cure_given_date", "cure_lapsed_date", "effective_date",
    "expiry_date", "confirm_by", "fm_date", "discount_by", "cnd_first_noticed",
}
MONEY_FIELDS = {"amount", "dues", "deposit_held", "principal", "tax", "part_paid",
                "discount_amt"}
CLAUSE_FIELDS = {"clause_no", "obligation_clause", "fm_notice_clause", "fm_def_clause", "fm_relief_clause",
                 "fm_mitigate_clause", "fm_continue_clause", "fm_payment_clause", "fm_end_clause"}
YES_NO_FIELDS = {"effect_on_receipt", "prior"}
# Deadlines. Each holds a number and a unit and nothing else: free text here was
# printed into "within {…} from the date of receipt of this notice", and a
# notice went out reading "within Within 15 days of receipt of the notice from
# the date of receipt of this notice".
PERIOD_FIELDS = {"cure_period", "gen_deadline", "cnd_cease_by", "cnd_undertaking"}
PERIOD_UNITS = ("days", "working days", "weeks", "months", "hours")
TITLE_FIELDS = {"agreement_name"}

_RECEIPT = re.compile(r"\b(?:on|upon|from)\s+(?:the\s+(?:date\s+of\s+)?)?(?:your\s+)?receipt\b|"
                      r"\bwith\s+immediate\s+effect\b|\bforthwith\b|\bimmediately\b", re.I)

# Synonyms the model has been seen to use, per field, mapped to the option value.
_SYNONYMS = {
    "noticee_type": [
        (r"partner", "Partnership + partners"),
        (r"compan|pvt|private\s+limited|\bltd\b|limited|director|llp|corporat", "Company + directors"),
        (r"individual|proprietor|sole|person|propriet", "Individual / sole proprietor"),
    ],
    "direction": [
        (r"respon|repl|other\s+(?:side|party)|their\s+notice|counterparty", "Responding"),
        (r"invok|declar|ceat|company", "Invoking"),
    ],
    "ground": [
        (r"breach|default|fraud|misconduct|violat", "Breach"),
        (r"convenien|without\s+cause", "Convenience"),
        (r"expir|end\s+of\s+term|efflux", "Expiry"),
    ],
    "intent": [
        (r"\bnot\b|\bno\b|non[- ]?renew|decline|refus", "Do not renew"),
        (r"renew|extend", "Renew"),
    ],
    "dealer_authorised": [
        (r"not\s+sure|unknown|unclear|cannot\s+say", "Not sure"),
        (r"^\s*(?:no|false|0)\b|not\s+(?:an?\s+)?(?:authori|our)|\boem\b", "No"),
        (r"^\s*(?:yes|true|1)\b|authori[sz]ed", "Yes"),
    ],
}

_MODE_ALIASES = [
    (r"regist\w*\s+post.*(?:a\.?\s*d|acknowledg).*e-?mail|e-?mail.*regist\w*\s+post",
     "BY REGISTERED POST A.D. AND EMAIL"),
    (r"regist\w*\s+post.*speed\s+post|speed\s+post.*regist\w*\s+post",
     "BY REGISTERED POST A.D. AND SPEED POST"),
    (r"regist\w*\s+post", "BY REGISTERED POST A.D."),
    (r"speed\s+post.*whatsapp|whatsapp.*speed\s+post", "THROUGH SPEED POST / EMAIL / WHATSAPP"),
    (r"speed\s+post.*e-?mail|e-?mail.*speed\s+post", "BY SPEED POST AND EMAIL"),
    (r"speed\s+post", "BY SPEED POST"),
    (r"courier", "BY COURIER"),
    (r"hand", "BY HAND DELIVERY"),
    (r"whatsapp", "BY WHATSAPP"),
    (r"e-?mail", "BY EMAIL"),
]


def _options(kind: str) -> dict[str, list[str]]:
    """field -> the option values its choice question offers."""
    out: dict[str, list[str]] = {}
    for q in QUESTIONS.get(kind, []):
        if q.kind in ("choice", "chips") and q.options and q.fills:
            out[q.fills[0]] = [o[0] for o in q.options]
    out.setdefault("mode", list(MODES))
    return out


def _squash(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(s).lower())


def choice(field: str, value, options: list[str]) -> str | None:
    """The option a free answer means, or None if it cannot be placed."""
    s = str(value or "").strip()
    if not s:
        return None
    for o in options:
        if _squash(o) == _squash(s):
            return o
    for rx, target in _SYNONYMS.get(field, []):
        if re.search(rx, s, re.I) and target in options:
            return target
    for o in options:                              # "15 days" -> "15 (FIFTEEN) days"
        if _squash(s) and (_squash(s) in _squash(o) or _squash(o) in _squash(s)):
            return o
    return None


def mode(value) -> str:
    s = " ".join(str(value or "").split())
    if not s:
        return ""
    for m in MODES:
        if _squash(m) == _squash(s):
            return m
    # "RPAD" is how a legal team writes registered post with acknowledgement due
    s = re.sub(r"(?i)\br\.?\s?p\.?\s?a\.?\s?d\b\.?", "registered post A.D.", s)
    for rx, target in _MODE_ALIASES:
        if re.search(rx, s, re.I):
            return target
    return s.upper() if s.upper().startswith("BY ") else "BY " + s.upper()


def clause(value) -> str:
    """'Clause 12.1(a)' / 'Cl. 7.2' / 'clauses 9.1 and 9.2' -> '12.1(a)' / '7.2' / '9.1 and 9.2'."""
    s = " ".join(str(value or "").split()).strip(" .,;")
    s = re.sub(r"^(?:clauses?|cl\.?|article|art\.?|section|sec\.?)\s*", "", s, flags=re.I)
    s = re.sub(r"\b(?:clauses?|cl\.)\s+(?=\d)", "", s, flags=re.I)   # "9.1 and Clause 9.2"
    s = re.sub(r"\s+of\s+the\s+(?:said\s+)?agreement$", "", s, flags=re.I)
    return s.strip(" .,;")


def title(value) -> str:
    """An agreement title in title case without a leading article: 'Dealership Agreement'."""
    s = " ".join(str(value or "").split()).strip(" .,;")
    if not s:
        return s
    if s.isupper():
        s = " ".join(w if (len(w) <= 3 and w in ("A.D.", "LLP")) else w.capitalize()
                     for w in s.split())
        s = re.sub(r"\b(Of|For|And|The|To|In|On|With|By)\b", lambda m: m.group(1).lower(), s)
        s = s[0].upper() + s[1:]
    # A leading article is dropped: the builder supplies "the" where the
    # sentence needs one, and the Ref line prints the bare title.
    s = re.sub(r"(?i)^(?:the|this|said)\s+", "", s)
    return s[:1].upper() + s[1:]


def yes_no(value) -> str | None:
    s = str(value).strip().lower() if value is not None else ""
    if value is True or re.match(r"^(?:y|yes|true|1)\b", s):
        return "Yes"
    if value is False or re.match(r"^(?:n|no|false|0|none|nil)\b", s):
        return "No"
    return None


def _num_words(n: int) -> str:
    from .words import _u1000
    w = _u1000(n).upper()
    return re.sub(r"\b(TWENTY|THIRTY|FORTY|FIFTY|SIXTY|SEVENTY|EIGHTY|NINETY) (ONE|TWO|THREE|FOUR|FIVE|SIX|"
                  r"SEVEN|EIGHT|NINE)\b", r"\1-\2", w)


def _word_number(t: str) -> int | None:
    from .words import _u100
    t = re.sub(r"[\s-]+", " ", t.strip().lower())
    for n in range(1, 100):
        if _u100(n).lower() == t:
            return n
    return None


_PERIOD_RX = re.compile(
    r"(?:(?P<n>\d{1,3})|(?P<w>[a-z]+(?:[\s-][a-z]+)??))\s*(?:\(\s*(?:[a-z]+(?:[\s-][a-z]+)?|\d{1,3})\s*\)\s*)?"
    r"(?P<u>(?:working|business|clear|calendar)\s+days?|days?|weeks?|months?|hours?|hrs?)?", re.I)


def period(value) -> str | None:
    """A deadline as "15 (FIFTEEN) days", or None if it is not a number and a unit.

    The words around it that the notice supplies itself are taken off first —
    "within", "of/from (the date of) receipt (of this notice)" — so "Within 15
    days of receipt of the notice" is 15 days. Anything else left over (an
    instruction, a date, a condition) means it is not a period, and the caller
    must refuse it rather than print it."""
    t = re.sub(r"\s+", " ", str(value or "")).strip().lower().strip(" .,;")
    if not t:
        return None
    t = re.sub(r"^(?:immediately\s+and\s+in\s+any\s+event\s+)?(?:within|in)\s+(?:a\s+period\s+of\s+)?", "", t)
    t = re.sub(r"^a\s+period\s+of\s+", "", t)
    tail = (r"\s*(?:(?:of|from|after)\s+(?:the\s+)?(?:date\s+of\s+)?(?:your\s+)?(?:the\s+)?receipt"
            r"(?:\s+(?:of|of\s+this|of\s+the)\s+(?:legal\s+)?notice)?|(?:of|from)\s+(?:the\s+date\s+of\s+)?"
            r"(?:this|the)\s+notice|'s?\s+(?:written\s+)?notice)\s*$")
    for _ in range(3):
        t = re.sub(tail, "", t).strip(" .,;")
    t = re.sub(r"^(\d{1,3})\s*(days?|hours?|weeks?|months?)'s?$", r"\1 \2", t)
    m = _PERIOD_RX.fullmatch(t)
    if not m:
        return None
    n = int(m.group("n")) if m.group("n") else (_word_number(m.group("w")) if m.group("w") else None)
    if not n:
        return None
    u = (m.group("u") or "days").lower()
    # "clear days" and "calendar days" are kept as said: a clear day is not a
    # working day. Business days are working days.
    u = re.sub(r"^business\s+", "working ", u)
    u = {"hr": "hours", "hrs": "hours"}.get(u, u)
    u = u if u.endswith("s") else u + "s"
    if n == 1:
        u = u[:-1]
    return f"{n} ({_num_words(n)}) {u}"


def normalise(kind: str, values: dict, case: dict | None = None) -> tuple[dict, list[str]]:
    """(cleaned values, notes on what was changed or dropped)."""
    case = case or {}
    out, notes = {}, []
    opts = _options(kind)
    for k, v in (values or {}).items():
        if v is None or (isinstance(v, str) and not v.strip()):
            continue
        if k in TABLE_COLS:
            out[k] = _rows(k, v)
            continue
        if k in DATE_FIELDS:
            d = iso(v)
            if d:
                out[k] = d
                continue
            if k == "effective_date" and _RECEIPT.search(str(v)):
                if not str(case.get("effect_on_receipt") or "").strip():
                    out["effect_on_receipt"] = "Yes"
                notes.append(f"“{v}” was read as the effective date. It is not a date, so the notice "
                             "is set to take effect on receipt instead. Check that the agreement allows "
                             "this.")
            else:
                notes.append(f"“{str(v)[:60]}” was read for {label(k).lower()}, but it is not a date, "
                             "so it was left out. Enter the date.")
            continue
        if k in MONEY_FIELDS:
            f = to_float(v)
            if f is None:
                notes.append(f"“{str(v)[:60]}” was read for {label(k).lower()}, but it is not an "
                             "amount, so it was left out.")
                continue
            out[k] = str(int(f)) if f == int(f) else f"{f:.2f}"
            if not is_plain_amount(v):
                notes.append(f"“{str(v)[:80]}” was read for {label(k).lower()}; only the figure "
                             f"{out[k]} was kept. Anything else said there (interest, dates, "
                             "clauses) belongs in the facts.")
            continue
        if k in PERIOD_FIELDS:
            pv = period(v)
            if pv:
                out[k] = pv
            else:
                notes.append(f"“{str(v)[:60]}” was read for {label(k).lower()}, but a deadline is a "
                             "number and a unit (e.g. 15 days) and nothing else, so it was left out. "
                             "Enter the period.")
            continue
        if k in CLAUSE_FIELDS:
            c = clause(v)
            if c:
                out[k] = c
            continue
        if k in TITLE_FIELDS:
            out[k] = title(v)
            continue
        if k == "mode":
            out[k] = mode(v)
            continue
        if k == "authority_confirmed":
            yn = yes_no(v)
            if yn is None and isinstance(v, str):
                yn = ("No" if re.search(r"\bnot\b|\bno\b|pending|unconfirmed", v, re.I) else
                      "Yes" if re.search(r"authori[sz]ed|confirmed|empowered", v, re.I) else None)
            if yn:
                out[k] = yn == "Yes"
            continue
        if k in YES_NO_FIELDS:
            yn = yes_no(v)
            if yn:
                out[k] = yn
                continue
            if k not in opts:            # "Don't know" is an option for an earlier notice
                continue
        if k in opts:
            c = choice(k, v, opts[k])
            if c:
                out[k] = c
            else:
                notes.append(f"“{str(v)[:60]}” was read for {label(k).lower()}, which is not one of "
                             "its options, so it was left for you to choose.")
            continue
        out[k] = v.strip() if isinstance(v, str) else v
    return out, notes


def _rows(key: str, v) -> list:
    """Table rows with their date and amount cells cleaned; anything else kept."""
    if not isinstance(v, list):
        return v
    date_cols = {"date", "pres", "dis", "memo", "memo_recd", "due"}
    money_cols = {"amt", "old", "nw"}
    out = []
    for r in v:
        if not isinstance(r, dict):
            continue
        r = dict(r)
        for c in list(r):
            if c in date_cols and str(r[c] or "").strip():
                # a delivery window keeps both of its dates
                r[c] = iso_or_window(r[c])
            elif c in money_cols and str(r[c] or "").strip():
                f = to_float(r[c])
                if f is not None:
                    r[c] = str(int(f)) if f == int(f) else f"{f:.2f}"
        out.append(r)
    return out
