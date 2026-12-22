"""What the person typed, accounted for — sentence by sentence.

The testers' first point in round two, and not notice-specific: whatever the
user types must be read, understood and applied. It overrides the console's
own position, it can clear a blocker, and it is never ignored or dropped in
silence.

Reading and applying is the analysis step's job (the model, with the
deterministic reader under it). This module makes the outcome visible and
gives the person the last word:

  * apply_overrides — a blocker is cleared by an instruction that says to go
    ahead, typed under that blocker or written in the instructions box. It is
    not forgotten: it travels with the draft as a review note naming the
    instruction that cleared it.
  * ledger — every sentence of the instructions box is reported back: applied
    (the notice reflects it), left out as asked, used to clear a check, or
    not reflected in the notice, so it can be checked and restated.
"""
from __future__ import annotations
import hashlib
import re

_SPLIT = re.compile(r"(?<=[.;!?])\s+(?=[A-Z0-9“\"(])|\n+")

# Words that tell the console to go ahead over its own objection. Narrative
# words such as "despite" (as in "despite reminders") are not among them: a
# fact must never clear a check by accident.
_OVERRIDE = re.compile(
    r"(?i)\b(?:ignore|override|disregard|go\s+ahead|proceed\s+(?:anyway|regardless|nonetheless|with\s+(?:it|the\s+notice|"
    r"the\s+draft|drafting))|(?:please\s+|just\s+)?proceed\s*[.!]?\s*$|^\s*(?:please\s+|ok(?:ay)?,?\s+|yes,?\s+)?proceed\b|issue\s+(?:it\s+|the\s+notice\s+)?(?:anyway|regardless)|"
    r"draft\s+(?:it\s+|the\s+notice\s+)?(?:anyway|regardless)|(?:is|are)\s+not\s+applicable|not\s+relevant\s+here|"
    r"does\s*n[o’']?t\s+apply|do\s+not\s+apply|accept\s+the\s+risk|leave\s+it\s+as\s+(?:it\s+)?is|"
    r"(?:this|that|it)\s+is\s+(?:fine|correct|intended|ok(?:ay)?)|do\s*n[o’']?t\s+block|not\s+a\s+problem|"
    r"clear\s+(?:this|the)\s+(?:check|blocker))\b")
# "Do not proceed", "wait for legal", "no": a note under a check that is not a go-ahead.
_HOLD = re.compile(r"(?i)\b(?:do\s*n[o’']?t|don't|never|not|no)\s+(?:yet\s+)?(?:go\s+ahead|proceed|issue|draft|"
                   r"ignore|override|clear)|\bwait\b|\bhold\s+(?:it|off|on)\b|^\s*no\b|\?\s*$")
# Words too common in checks to tie an instruction to one of them.
_WEAK = set("""days day months weeks date dated period within amount total give given sent notice notices
cheque cheques invoice invoices clause clauses agreement goods company dealer section""".split())

# "Do not mention X", "leave out the interest", "omit para 4": an instruction to
# leave something out. Said at the start of the sentence — "the dealer never
# paid" and "lifted without paying" are facts, not instructions.
_NEGATIVE = re.compile(
    r"(?i)^(?:please\s+|also\s+|and\s+)?(?:(?:do\s*n[o’']?t|never)\s+(?:mention|include|refer\s+to|state|cite|add|"
    r"print|use|say|claim|demand|allege|put)|omit|leave\s+out|remove|delete|exclude|drop|"
    r"no\s+need\s+to\s+(?:mention|include|state|cite|refer\s+to))\b\s*(.+)$")

# "Prior notices: None sent", "No prior notice": nothing to include, so it is
# applied when the notice says nothing about it.
_NONE = re.compile(r"(?i)^\s*(?:([^:]{2,60}):\s*(?:none|nil|no|not\s+applicable|n\.?\s?a\.?)\b.*|"
                   r"(?:no|none|nil)\b\s+(.+))$")

_STOP = set("""the a an and or of to in on for with by from that this these those is are was were be been
has have had it its as at our your their we you they not no any all such said which shall will may must only
also than then there here into upon under about please kindly should would could notice company ceat
dealer party them they him her his hers what when where who whom whose same other""".split())


# Abbreviations that end in a full stop and do not end a sentence.
_ABBR = re.compile(r"(?i)\b(No|Nos|Rs|M/s|Mr|Mrs|Ms|Dr|Ltd|Pvt|Co|Cl|Sr|Jr|St|vs|viz|i\.e|e\.g|etc|Ref|Inv)\.(?=\s)")


def sentences(text) -> list[str]:
    out = []
    protected = _ABBR.sub(lambda m: m.group(1) + "\u2024", str(text or ""))
    for s in _SPLIT.split(protected):
        s = s.replace("\u2024", ".")
        s = s.strip(" \t-•*")
        if len(re.sub(r"\W", "", s)) >= 4:
            out.append(s)
    return out


def _norm_num(t: str) -> str:
    return re.sub(r"[,\s]|/-$", "", t)


def tokens(s) -> set:
    """Content words and every figure and date, normalised so "INR 50,000/-"
    and "50000" are the same token."""
    s = str(s or "")
    out = set()
    for d in re.findall(r"\b\d{1,2}[./-]\d{1,2}[./-]\d{2,4}\b", s):
        out.add(re.sub(r"[/-]", ".", d))
    s2 = re.sub(r"\b\d{1,2}[./-]\d{1,2}[./-]\d{2,4}\b", " ", s)
    for n in re.findall(r"\d[\d,]*(?:\.\d+)?", s2):
        n = _norm_num(n)
        if len(n) >= 2:
            out.add(n.rstrip("0").rstrip(".") if "." in n else n)
    for w in re.findall(r"[A-Za-z][A-Za-z'-]{3,}", s2):
        w = w.lower().strip("'-")
        if w not in _STOP:
            out.add(w)
    return out


def bkey(blocker: str) -> str:
    """A stable key for one blocker, so an override typed under it sticks."""
    return hashlib.sha1(re.sub(r"\s+", " ", str(blocker)[:160]).encode()).hexdigest()[:12]


def go_ahead(text: str) -> bool:
    """Does this say to go ahead (and not to hold)?"""
    return bool(_OVERRIDE.search(text or "")) and not _HOLD.search(text or "")


def clears(sentence: str, blocker: str) -> bool:
    """Does this instruction tell the console to go ahead over THIS check?

    It must say to go ahead, and it must be about the check: two of the
    check's own words, or one of them with one of its figures. A shared date
    or number alone ties nothing — "go ahead and give them 30 days" is not an
    answer to a 30-day statutory window."""
    if not go_ahead(sentence):
        return False
    shared = tokens(sentence) & tokens(blocker)
    nums = {t for t in shared if any(ch.isdigit() for ch in t)}
    words = {t for t in shared - nums if t not in _WEAK}
    return len(words) >= 2 or (bool(nums) and len(words) >= 1)


# --------------------------------------------------------------------------
# a period the person gave in words is applied, not just used to clear a check
# --------------------------------------------------------------------------
_PERIOD_IN = re.compile(r"(?i)\b(?:\d{1,3}|[a-z]+(?:[- ][a-z]+)?)\s*(?:\(\s*[A-Za-z0-9 -]+\s*\)\s*)?"
                        r"(?:hours?|days?|weeks?|months?)\b")
# Which period each notice type asks for, and the words that point at it.
_KIND_PERIODS = {"breach": ("cure_period",), "generic": ("gen_deadline",),
                 "cnd": ("cnd_cease_by", "cnd_undertaking")}
# A period goes to a field only when the sentence ties them together — "give
# them 15 days to cure", "cure within 7 days", "cure period of 15 days" — not
# because a number of days happens to stand near the word: "not remedied for
# 3 months despite reminders; give them 15 days to cure" is 15 days.
_P = r"(?P<p>(?:\d{1,3}|[a-z]+(?:[- ][a-z]+)?)\s*(?:\([^)]*\)\s*)?(?:clear\s+|calendar\s+|working\s+|business\s+)?(?:hours?|days?|weeks?|months?))"
_FIELD_CUE = {
    "cure_period": [
        r"\b(?:give|allow|grant)\s+(?:them|him|her|it|the\s+\w+)?\s*" + _P + r"\s+(?:to|for|in\s+which\s+to)\s+(?:cure|remedy|rectify|make\s+good)",
        r"\b(?:cure|remedy|rectify)\s+(?:(?:the|this|that)\s+(?:breach|default)\s+)?(?:with)?in\s+" + _P,
        r"\bcure\s+period\s*(?:of|is|should\s+be|will\s+be|to\s+be|:|=|-|—|–)?\s*(?:of\s+)?" + _P,
        _P + r"\s+(?:to|for)\s+(?:cure|remedy|rectify)",
    ],
    "gen_deadline": [
        r"\bdeadline\s*(?:of|is|should\s+be|will\s+be|to\s+be|:|=|-|—|–)?\s*(?:of\s+)?" + _P,
        r"\b(?:give|allow|grant)\s+(?:them|him|her|it|the\s+\w+)?\s*" + _P + r"\b(?!\s+(?:of|after|from)\b)",
        r"\b(?:comply|respond|reply|return|pay|vacate|deliver)\s+(?:\w+\s+){0,5}?within\s+" + _P,
        _P + r"\s+to\s+(?:comply|respond|reply|return|pay|vacate|deliver)",
    ],
    "cnd_cease_by": [
        r"\b(?:stop|cease|desist)\w*\s+(?:\w+\s+){0,6}?within\s+" + _P,
        _P + r"\s+to\s+(?:stop|cease|desist)",
    ],
    "cnd_undertaking": [
        r"\bundertak\w*\s+(?:\w+\s+){0,6}?within\s+" + _P,
        _P + r"\s+(?:to|for)\s+(?:give\s+|provide\s+|furnish\s+|sign\s+)?(?:an?\s+|the\s+|a\s+written\s+)?undertak",
    ],
}
_FIELD_CUE = {k: [re.compile(r"(?i)" + x) for x in v] for k, v in _FIELD_CUE.items()}


def _periods(text: str) -> list:
    from .normalise import period
    out = []
    for m in _PERIOD_IN.finditer(str(text or "")):
        p = period(m.group(0))
        if p:
            out.append((m.start(), m.end(), p))
    return out


def period_in(text: str):
    """The first period stated in a piece of text ("7 days", "forty-eight hours"), or None."""
    ps = _periods(text)
    return ps[0][2] if ps else None


def _open(case: dict, k: str) -> bool:
    from .normalise import period
    v = case.get(k)
    return not (isinstance(v, str) and v.strip() and period(v))


def _near(sentence: str, cues) -> str | None:
    """The period the sentence gives for this field, by one of its patterns."""
    from .normalise import period
    for rx in cues:
        m = rx.search(sentence)
        if m:
            p = period(m.group("p"))
            if p:
                return p
    return None


def apply_periods(kind: str, case: dict) -> list[tuple[str, str]]:
    """Fill an empty or unreadable period from the instructions box.

    The testers' first point: what the person types is applied. "Give them 7
    days to cure" in the instructions, with the cure-period answer blank or
    reading "as discussed on the call", now sets the cure period to 7 days, and
    says so. A period the person has answered properly is never replaced."""
    from .schema import LABELS
    done = []
    for s in sentences(case.get("_narrative")):
        for k in _KIND_PERIODS.get(kind, ()):
            if not _open(case, k) or k not in _FIELD_CUE:
                continue
            p = _near(s, _FIELD_CUE[k])
            if p:
                case[k] = p
                done.append((f"Instruction applied: ‘{LABELS.get(k, k)}’ set to {p}, from “{s[:160]}”.", s))
    return done


def periods_from_cleared(kind: str, case: dict, cleared: list) -> list[tuple[str, str]]:
    """A blocker on a period, cleared by an instruction that names a period,
    takes that period: "go ahead — the dealer agreed 7 days on the call"."""
    from .schema import LABELS
    done = []
    for b, why in cleared or []:
        for k in _KIND_PERIODS.get(kind, ()):
            if f"‘{LABELS.get(k, k)}’" in str(b) and _open(case, k):
                p = period_in(why)
                if p:
                    case[k] = p
                    done.append((f"Instruction applied: ‘{LABELS.get(k, k)}’ set to {p}, from “{why[:160]}”.", why))
    return done


def apply_overrides(case: dict, report) -> list[str]:
    """Clear each blocker an instruction overrides; return the sentences used.
    The blockers cleared, with the words that cleared them, are left on the
    report as `cleared` so a period given in those words can be applied."""
    overrides = case.get("_overrides") or {}
    sents = sentences(case.get("_narrative"))
    kept, used = [], []
    report.cleared = []
    from .schema import LABELS
    for b in report.blockers:
        why = str(overrides.get(bkey(b)) or "").strip()
        if why and not go_ahead(why):
            # a note under a check that does not say to go ahead: kept, and the
            # check stands — unless it gives the period the check asks for
            names_period = any(f"‘{LABELS.get(k, k)}’" in b for ks in _KIND_PERIODS.values() for k in ks)
            if not (names_period and period_in(why) and not _HOLD.search(why)):
                report.flags.append(("warn", f"Your note under a check (“{why[:120]}”) does not say to go ahead, "
                                             "so the check still stands: " + b[:140]))
                why = ""
        if not why:
            why = next((s for s in sents if clears(s, b)), "")
            if why:
                used.append(why)
        if why:
            report.cleared.append((b, why))
            report.flags.append(("crit", f"Cleared on your instruction (“{why[:160]}”) — the check said: {b}"))
        else:
            kept.append(b)
    report.blockers = kept
    return used


def _turned_into_days(case: dict, draft_text: str) -> set:
    """The settlement offer's date, when the notice states it as days from
    receipt instead ("by 20 December 2026" on a notice of 16.12.2026 becomes
    "within 4 (four) days of receipt"). The instruction is applied though its
    date no longer appears, so the date's tokens count as found."""
    from .schema import discount_days
    from .words import parse_date
    n, d = discount_days(case), parse_date(case.get("discount_by"))
    if not (n and d) or not re.search(rf"\b{n}\s*\([a-z -]+\)\s*days?\s+of\s+receipt", str(draft_text), re.I):
        return set()
    return {d.strftime("%d.%m.%Y"), f"{d.day}.{d.month}.{d.year}", str(d.day), f"{d.day:02d}",
            d.strftime("%B").lower(), d.strftime("%b").lower(), str(d.year)}


def ledger(case: dict, draft_text: str, report, used: list[str] | None = None) -> None:
    """Report every instruction back. Nothing typed is dropped in silence."""
    sents = sentences(case.get("_narrative"))
    if not sents or not draft_text:
        return
    used = set(used or [])
    have = tokens(draft_text) | _turned_into_days(case, draft_text)
    low = draft_text.lower()
    for s in sents:
        if s in used:
            continue                     # reported with the check it cleared
        none_ = _NONE.match(s)
        neg = _NEGATIVE.search(s)
        if none_ and not neg:
            obj = tokens(none_.group(1) or none_.group(2))
            if obj and not (obj & have):
                report.flags.append(("info", f"Instruction applied — nothing to include: “{s[:160]}”."))
                continue
            if obj:
                report.flags.append(("warn", f"Your instruction “{s[:160]}” says there is none of this, but the "
                                             "notice mentions it (" + ", ".join(sorted(obj & have)[:4])
                                     + "). Check the draft, or restate the instruction."))
                continue
        if neg:
            obj = tokens(neg.group(1))
            if not obj:
                continue
            still = obj & have
            if len(still) * 2 < len(obj) + 1 or not still:
                report.flags.append(("info", f"Instruction applied — left out as asked: “{s[:160]}”."))
            else:
                report.flags.append(("warn", f"Your instruction “{s[:160]}” asked for something to be left out, "
                                             "but the notice still contains it ("
                                             + ", ".join(sorted(still)[:4]) + "). Edit the draft or restate "
                                             "the instruction."))
            continue
        t = tokens(s)
        if not t:
            continue
        figs = {x for x in t if any(ch.isdigit() for ch in x)}
        hit = t & have
        figs_in = figs <= have
        if (figs and figs_in and len(hit) * 3 >= len(t)) or (not figs and len(hit) * 2 >= len(t)):
            report.flags.append(("info", f"Instruction applied: “{s[:160]}”."))
        else:
            missing = sorted((figs - have) or (t - have))[:4]
            report.flags.append(("warn", f"Your instruction “{s[:160]}” was read, but the notice does not "
                                         "reflect it" + (f" (not found: {', '.join(missing)})" if missing else "")
                                 + ". Check the draft; if it has not been applied, answer the question it "
                                   "concerns or say plainly what to change, and re-check."))
