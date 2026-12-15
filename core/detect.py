"""Which notice type a matter actually is, and what to attach for it.

Two small, pure helpers for the console:

* `suggest_type(texts)` reads what was typed on the Generic tab (and the text
  of anything attached) and, when it plainly describes one of the built
  notice types, says which. Testers drafted a termination through Generic and
  got back a few pasted sentences, because Generic has no termination
  structure — the termination tab does. This only suggests; the console asks
  before switching.
* `USUAL_DOCS` lists the documents a notice of each type normally relies on,
  so the person knows what to attach before they start.

No Streamlit here, so both can be unit-tested on their own.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# What each notice type normally relies on. Shown under the uploader.
USUAL_DOCS: dict[str, list[str]] = {
    "s138": ["the cheque(s)", "the bank return memo(s)", "the invoices",
             "the statement of account"],
    "recovery": ["the statement of account / AR ageing", "the invoices",
                 "the dealership agreement"],
    "consumer": ["the incoming notice", "the dealer's invoice to the consumer",
                 "CEAT's warranty-claim / inspection record"],
    "breach": ["the agreement", "the statement of account", "the reminders sent"],
    "termination": ["the agreement", "the audit or investigation report",
                    "the internal approval"],
    "renewal": ["the agreement", "the renewal proposal / approval emails"],
    "fm": ["the agreement", "the incident report", "the order / delivery status"],
    "price": ["the rate contract / agreement", "the price working sheet", "the approvals"],
    "cnd": ["the evidence — investigator report or test purchase",
            "the trademark registration details"],
    "generic": ["whatever the notice relies on"],
}

# (weight, pattern). A pattern counts once however often it matches, so a long
# ledger that says "cheque" two hundred times does not outvote a one-line
# instruction. Strong, specific phrases carry 3-4; words that also turn up in
# other kinds of notice carry 1-2.
_RULES: dict[str, list[tuple[int, str]]] = {
    "s138": [
        (4, r"\bsection\s*138\b"),
        (3, r"\bnegotiable\s+instruments?\s+act\b"),
        # "Cheque no. 004512 dated …" has a full stop in it, so these run to the
        # end of the line rather than the end of the sentence.
        (4, r"\bcheques?\b.{0,120}?\b(?:dishono(?:u)?r\w*|bounc\w*|returned\s+unpaid)"),
        (4, r"\b(?:dishono(?:u)?r\w*|bounc\w*)\b.{0,60}?\bcheques?\b"),
        (2, r"\bfunds\s+insufficient\b|\binsufficient\s+funds\b|\bexceeds\s+arrangement\b"),
        (2, r"\b(?:bank\s+)?return\s+memo\b|\bcheque\s+return\b"),
    ],
    "termination": [
        (4, r"\bnotice\s+of\s+termination\b|\btermination\s+notice\b"),
        (4, r"\bhereby\s+terminat\w*\b"),
        (3, r"\bterminat\w*\b[^.\n]{0,80}\b(?:agreement|dealership|distributorship|contract|"
            r"appointment|arrangement)\b"),
        (3, r"\b(?:agreement|dealership|distributorship|contract|appointment)\b[^.\n]{0,60}"
            r"\b(?:stands?|is|shall\s+stand|be)\s+terminated\b"),
        (2, r"\btermination\s+of\s+(?:the|your|our|this|said)\b"),
        (1, r"\bwind[- ]?down\b|\bwith\s+effect\s+from\b"),
    ],
    "breach": [
        (4, r"\b(?:call|notice)\s+to\s+cure\b|\bcure\s+notice\b"),
        (4, r"\bcure\s+(?:the|such|said|this|these|your)\s+(?:breach\w*|default\w*)\b"),
        (3, r"\b(?:breach|default)\s+notice\b|\bnotice\s+of\s+(?:breach|default)\b"),
        (2, r"\bin\s+breach\s+of\b|\bbreach(?:ed)?\s+(?:of\s+)?(?:clause|the\s+agreement|"
            r"your\s+obligations?)\b"),
        (2, r"\bfailing\s+which\b[^.\n]{0,120}\bterminat\w*"),
        (1, r"\bbreach\w*\b"),
        (1, r"\bcure\s+period\b"),
    ],
    "cnd": [
        (4, r"\bcease\s+(?:and|&)\s+desist\b"),
        (3, r"\btrade\s?marks?\b[^.\n]{0,80}\binfring\w*|\binfring\w*\b[^.\n]{0,80}\btrade\s?marks?\b"),
        (3, r"\bpassing\s+off\b|\bcounterfeit\w*\b|\bspurious\b"),
        (2, r"\binfring\w*\b"),
        (2, r"\b(?:fascia|signage)\b[^.\n]{0,80}\b(?:ceat|our)\b|\bholding\s+(?:itself|himself|"
            r"yourself|themselves)?\s*out\b"),
        (1, r"\btrade\s?marks?\b|\bregistered\s+proprietor\b"),
    ],
    "fm": [
        (5, r"\bforce\s+majeure\b"),
        (2, r"\bact\s+of\s+god\b"),
        (1, r"\b(?:flood\w*|earthquake|cyclone|pandemic|lockdown|riot|fire\s+at)\b"),
    ],
    "price": [
        (4, r"\bprice\s+(?:revision|adjustment|increase|hike|change)\b"),
        (4, r"\brevis\w*\s+(?:of\s+)?(?:the\s+|our\s+)?prices?\b|\bprices?\s+(?:are|will\s+be|"
            r"shall\s+be|stand)\s+revised\b"),
        (2, r"\bprice\s+list\b|\brate\s+contract\b"),
        (1, r"\braw[- ]material\s+costs?\b"),
    ],
    "renewal": [
        (4, r"\bnon[- ]?renewal\b|\bnot\s+(?:to\s+)?(?:be\s+)?renew\w*\b"),
        (3, r"\brenew\w*\b[^.\n]{0,60}\b(?:agreement|dealership|term|contract)\b"),
        (2, r"\b(?:agreement|term|contract)\b[^.\n]{0,40}\bexpir\w*\b"),
    ],
    "consumer": [
        (4, r"\breply\s+to\s+(?:the|your|a|their)\s+(?:legal\s+|consumer\s+)?notice\b"),
        (4, r"\bconsumer\s+(?:protection\s+act|forum|commission|complaint)\b"),
        (3, r"\bon\s+behalf\s+of\s+(?:my|our)\s+client\b|\bunder\s+instructions?\s+from\s+"
            r"(?:my|our)\s+client\b"),
        (2, r"\bwarranty\s+claim\b|\bmanufacturing\s+defect\b"),
        (1, r"\bconsumer\b"),
    ],
}

_COMPILED = {k: [(w, re.compile(p, re.I)) for w, p in v] for k, v in _RULES.items()}

# A suggestion needs at least this score and a clear lead over the runner-up,
# so a set-off notice that mentions a cheque in passing stays Generic.
MIN_SCORE = 4
MIN_LEAD = 2


@dataclass
class Suggestion:
    kind: str          # the notice type it reads like
    score: int
    why: str           # the words in the text that gave it away


def scores(text: str) -> dict[str, tuple[int, str]]:
    """notice type -> (score, first phrase that matched) for one blob of text."""
    out: dict[str, tuple[int, str]] = {}
    for kind, rules in _COMPILED.items():
        total, why, best_w = 0, "", 0
        for w, rx in rules:
            m = rx.search(text)
            if m:
                total += w
                if w > best_w:
                    best_w, why = w, " ".join(m.group(0).split())
        if total:
            out[kind] = (total, why)
    return out


def suggest_type(*texts, exclude: tuple[str, ...] = ("generic",)) -> Suggestion | None:
    """The notice type the text plainly describes, or None when it is not clear.

    `texts` may be strings or lists of strings (typed answers, document text);
    they are read together. Returns None rather than guess when two types
    score close together.
    """
    parts: list[str] = []
    for t in texts:
        if isinstance(t, (list, tuple, set)):
            parts.extend(str(x) for x in t if x)
        elif t:
            parts.append(str(t))
    blob = "\n".join(parts)
    if not blob.strip():
        return None
    got = sorted(((s, why, k) for k, (s, why) in scores(blob).items() if k not in exclude),
                 reverse=True)
    if not got:
        return None
    best, why, kind = got[0]
    runner = got[1][0] if len(got) > 1 else 0
    if best < MIN_SCORE or best - runner < MIN_LEAD:
        return None
    return Suggestion(kind=kind, score=best, why=why[:80])
