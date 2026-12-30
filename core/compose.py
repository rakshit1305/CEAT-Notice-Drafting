"""Turning answers into sentences that actually read — and checking the result.

The old drafting step pasted each answer into its template blank verbatim, which
is how notices came out saying "you were obliged to Timely payment…" and "the
Company shall be constrained to If you fail…". This module does three jobs:

1. **Fit** each free-text answer into its sentence. With a model key, the model
   rewrites the answer to fit the gap — and every number and date it returns is
   checked against the answer, so it cannot add a fact. Without a key (or if the
   model's version fails that check) a deterministic fitter works out what shape
   the answer is — a verb phrase, a noun phrase, a clause, or whole sentences —
   and picks the template wording that reads correctly with it.
2. **Lint** the finished notice in code: leftover blanks, doubled full stops,
   capitalised words stranded mid-sentence, repeated sentences, and paragraphs
   that deny and then admit the same point.
3. **Review** the finished notice with the model, which reads the whole thing
   the way a lawyer would and lists problems. It never rewrites anything; what
   it finds goes to the review notes.
"""
from __future__ import annotations
import hashlib
import json
import re

from .words import ONES, find_dates, fmt_amount, to_float, to_words

# --------------------------------------------------------------------------
# small text helpers
# --------------------------------------------------------------------------
KEEP_CAPS = {
    "CEAT", "Company", "Noticee", "Noticees", "Agreement", "Clause", "Clauses", "Section",
    "Mr", "Mrs", "Ms", "Shri", "Smt", "Dr", "M", "Goods", "Products", "Said", "I",
    "Indian", "Negotiable", "Bharatiya", "Consumer", "Companies", "GST", "Invoice",
    "Cheque", "Statement", "Dealership", "Supply", "Distributorship", "Technical",
}

BASE_VERBS = {
    "make", "pay", "lift", "settle", "maintain", "purchase", "ensure", "clear", "provide",
    "submit", "achieve", "comply", "keep", "return", "remit", "deposit", "furnish", "not",
    "meet", "honour", "honor", "observe", "perform", "deliver", "supply", "follow", "adhere",
    "abide", "refrain", "procure", "place", "sell", "stock", "display", "renew", "obtain",
    "report", "inform", "notify", "indemnify", "insure", "remain", "use", "cease",
    "discharge", "issue", "take", "give", "carry", "operate", "act", "buy", "order",
    "complete", "raise", "terminate", "initiate", "suspend", "stop", "invoke", "recover",
    "withdraw", "forfeit", "encash", "claim", "seek", "file", "institute", "revoke",
    "appoint", "cancel", "adjust", "debit", "charge", "levy", "block", "hold", "withhold",
    "register", "record", "upload", "lift", "stock", "service", "handle", "process", "verify",
    "inspect", "replace", "refund", "reimburse", "deposit", "top", "extend", "confirm", "treat",
    "grant", "allow", "permit", "restore", "resume", "dispatch", "deliver", "install", "display",
}
PARTICIPLE_PASSIVE = {"appointed", "engaged", "supplied", "introduced", "nominated", "granted",
                      "registered", "onboarded", "authorised", "authorized", "empanelled"}
PARTICIPLE_PROGRESSIVE = {"dealing", "trading", "purchasing", "buying", "operating",
                          "acting", "working", "selling", "distributing"}
PAST_FAILURE = {"failed", "neglected", "defaulted", "refused", "omitted", "breached",
                "stopped", "ceased", "not"}
ROLE_NOUNS = {"dealer", "distributor", "retailer", "sub-dealer", "subdealer", "stockist",
              "wholesaler", "customer", "trader", "franchisee", "agent", "reseller",
              "authorised", "authorized", "channel"}
SENTENCE_STARTERS = {"under", "as", "notwithstanding", "despite", "pursuant", "in", "by", "on",
                     "since", "although", "while", "the", "this", "it", "we", "they", "there",
                     "our", "its", "due", "following", "after", "before", "during", "with",
                     "per", "vide", "further", "moreover", "also", "however"}
CONDITIONAL = re.compile(r"^(?:if|should|in the event|failing|upon failure|on failure|in case)\b",
                         re.I)


def sha(s: str) -> str:
    return hashlib.sha1(str(s or "").encode("utf-8")).hexdigest()[:12]


def money_tidy(t: str) -> str:
    """'INR 284000.00' -> 'INR 2,84,000/-'. Figures already grouped are left alone."""
    def rep(m):
        cur, num = m.group(1), m.group(2)
        v = to_float(num)
        if v is None:
            return m.group(0)
        s = fmt_amount(v)
        tail = "/-" if "." not in s else ""
        return f"{cur} {s}{tail}"
    return re.sub(r"\b(INR|Rs\.?|₹)\s?(\d{4,}(?:\.\d{1,2})?)(?![\d,/])", rep, t)


# A figure right after one of these is money; one right before a unit is not.
_MONEY_LEAD = (r"(?:from|to|of|at|for|towards|upto|up to|deposit|deposits|balance|dues|amount|"
               r"amounts|target|credit|pay|paid|payable|price|sum|value|fee|fees|penalty|charges?|"
               r"worth|exceeding|minimum|maximum|least|refund|reimburse|compensation|security deposit)")
_UNIT_AFTER = (r"(?:units?|days?|kg|kgs|km|kms|kilomet(?:re|er)s?|tyres?|tubes?|flaps?|metres?|meters?|"
               r"mm|%|per\s|pcs|nos\.?|months?|years?|hours?|weeks?|pieces?|sets?|litres?|liters?)")
# "42,000 to 55,000 kilometres": the unit after a range belongs to both ends.
# a range's upper figure is at least the lower one (1,000 or more for money), so
# "invoice value 165000 and 9 tyres" is an amount, then a count, not a range
_RANGE_UNIT = (r"(?:\s*(?:to|and|or|\u2013|-)\s*\d[\d,]{3,}(?:\.\d+)?)?\s*" + _UNIT_AFTER)


def money_full(t: str, words: bool = True) -> str:
    """Figures written as money get Indian grouping, 'INR … /-' and, once, the
    amount in words — the house style the approved notices use. A bare
    '200000' in a revised-terms answer printed as '200000' before this."""
    def rupees(v: float) -> str:
        s_ = f"INR {fmt_amount(v)}" + ("/-" if float(v).is_integer() else "")
        return s_ + (f" ({to_words(v)})" if words else "")

    def bare(m):
        lead, sep, cur, num = m.group(1), m.group(2), m.group(3), m.group(4)
        v = to_float(num)
        if v is None or v < 1000:
            return m.group(0)
        # "for 2026" is a year, not an amount — unless it was written as money
        if not cur and float(v).is_integer() and 1900 <= v <= 2100 and "," not in num:
            return m.group(0)
        return f"{lead}{sep} {rupees(v)}"

    out = re.sub(r"\b(" + _MONEY_LEAD + r")([:\u2014-]?)\s+(INR\s*|Rs\.?\s*|\u20b9\s*)?"
                 r"(\d{4,}(?:\.\d{1,2})?|\d{1,3}(?:,\d{2,3})+(?:\.\d{1,2})?)(?:/-)?"
                 r"(?!" + _RANGE_UNIT + r")(?!\d)(?![.,/]\d)(?!/)(?!\s*\(Rupees)",
                 bare, t, flags=re.I)
    # already-prefixed amounts: grouping, "/-" and words if not already there
    def prefixed(m):
        v = to_float(m.group(2))
        return m.group(0) if v is None or v < 1000 else rupees(v)
    out = re.sub(r"(?<!\w)(INR|Rs\.?|\u20b9)\s*(\d[\d,]*(?:\.\d{1,2})?)(?:/-)?"
                 r"(?!\s*\(Rupees)(?!\d)(?![.,/]\d)(?!/)", prefixed, out, flags=re.I)
    return out


_ISO_RX = re.compile(r"(?<![\d/])(\d{4})-(\d{2})-(\d{2})(?![\d/])")


def house_dates(t: str) -> str:
    """"to be paid by 2026-12-31" -> "to be paid by 31.12.2026". A stored date
    that reaches free text must still print in the house format."""
    return _ISO_RX.sub(lambda m: f"{m.group(3)}.{m.group(2)}.{m.group(1)}", t)


# Small slips the testers found across every type, put right on the way out.
_MS = re.compile(r"(?<![\w/])m/s(?=\.?\s)")
_INR_UNIT_RANGE = re.compile(r"(?i)(?:INR|Rs\.?|\u20b9)\s*(\d[\d,]*(?:\.\d+)?)(?:/-)?"
                             r"(\s*(?:to|and|or|\u2013|-)\s*)(?:INR|Rs\.?|\u20b9)\s*(\d[\d,]*(?:\.\d+)?)(?:/-)?"
                             r"(?=\s*(?:kilomet|kms?\b|units?\b|tyres?\b))")
_INR_UNIT = re.compile(r"(?i)(?:INR|Rs\.?|\u20b9)\s*(\d[\d,]*(?:\.\d+)?)(?:/-)?(?=\s*(?:kilomet|kms?\b|units?\b|tyres?\b))")
_RAW_MONEY = re.compile(r"(?i)\b(declared value|value|amount|sum|price|cost|loss(?:es)?|dues|balance|credit|"
                        r"refund|compensation|worth|claim(?:ed)?|demand(?:ed)?|outstanding)(\s+(?:of\s+)?)"
                        r"(\d{5,}(?:\.\d{1,2})?)(?!\d|,\d|/|\.\d)(?!" + _RANGE_UNIT + r")")
# "The declared value of the said six consignments is 4120000" (round five):
# the figure follows the money word after a few words and a linking verb.
_RAW_MONEY_IS = re.compile(r"(?i)\b(declared\s+value|value|amount|sum|price|cost|loss(?:es)?|dues|balance|worth)"
                           r"(\s+(?:of\s+)?[^.;:\d]{0,60}?\s+(?:is|was|are|were|of|at|amounting\s+to|"
                           r"aggregating(?:\s+to)?|totalling|totaling)\s+)"
                           r"(\d{5,}(?:\.\d{1,2})?)(?!\d|,\d|/|\.\d)(?!" + _RANGE_UNIT + r")")
_QTY_WORDS = re.compile(r"(?i)\b(?:quantity|quantities|qty|number|count|volume|tyres?|tubes?|flaps?|units?|nos\.?|"
                        r"pieces|pcs|sets?|kilomet\w*|kms?|tonnes?|tons|kg|litres?|stock|inventory)\b")
_BARE_FIG = re.compile(r"(?<![\w/.,\-–])(\d{4,9})(?!\d|,\d|/|\.\d)")
_MONEY_CUE = re.compile(r"(?i)\b(?:total|value|amount|sum|price|cost|charges?|fees?|service|tax|taxes|gst|cgst|"
                        r"sgst|igst|tds|paid|credited|refund(?:ed)?|compensation|loss|dues|balance|outstanding|"
                        r"invoice\s+value|worth|consideration)\b")
_NOT_MONEY_AFTER = re.compile(r"(?i)^\s*(?:kilomet|kms?\b|km\b|tyres?\b|units?\b|nos\b|pcs\b|days?\b|hrs?\b|hours?\b|"
                              r"months?\b|years?\b|kg\b|litres?\b|%|per\s+cent)")
_KEEP_BEFORE = re.compile(r"(?i)(?:\bnos?\.?|\bnumbers?|\bcheques?\s+(?:nos?\.?\s+)?[\d\s,]*(?:and|,)|#|\bplot|\bpin(?:\s*code)?|\bcode|\bref\.?|\bdated|\bpolicy)\s*[:\-]?\s*$")


_STRONG_CUE = re.compile(r"(?i)\b(?:sum\s+insured|insured|insurance|liab(?:le|ility)|indemnity|caps?|capped|deposit|penalty|"
                         r"damages|compensation|price|consideration|dues|loss(?:es)?|declared\s+value|invoice\s+value|"
                         r"credit\s+note|refund(?:ed)?|paid|credited|costs?|fees?|charges|rent)\b")
_CREDITED_AFTER = re.compile(r"(?i)^\s*(?:(?:was|were|is|has|have|had|been|being|stands?|already|duly|since|thereafter|"
                             r"subsequently|accordingly)\s+){0,4}(?:credited|paid|refunded|debited|remitted|deposited|"
                             r"reimbursed|adjusted|outstanding|overdue|due)\b")


def _figures_near_money(t: str) -> str:
    """In a paragraph that already states money as "INR 5,94,000/-", a figure
    beside a money word ("Invoice total is 660000", "CGST plus SGST 56400") is
    money too and is written the same way. Years, pin codes, references and
    counts are left alone.

    A figure of five digits or more is money wherever a strong cue sits beside
    it: "a sum insured of not less than 50000000", "caps liability at 2500000",
    "165000 was already credited" (round six). None of those has a money word
    directly before the figure, and the paragraph may hold no other "INR"."""
    has_inr = "INR" in t

    def one(m):
        v, s, e = m.group(1), m.start(), m.end()
        if 1900 <= int(v) <= 2100 and len(v) == 4:
            return v
        if _NOT_MONEY_AFTER.match(t[e:e + 20]) or _KEEP_BEFORE.search(t[max(0, s - 20):s]):
            return v
        prev = re.search(r"(\S+)\s*$", t[:s])
        pw = prev.group(1) if prev else ""
        if re.match(r"^[A-Z][a-z]", pw) and not _MONEY_CUE.fullmatch(pw.strip(",")):
            return v                                  # "Pune 411030": a place and its pin
        near = re.split(r"[.;]\s", t[max(0, s - 70):s])[-1]
        strong = len(v) >= 5 and (_CREDITED_AFTER.match(t[e:e + 60])
                                  or (_STRONG_CUE.search(near) and not _QTY_WORDS.search(near[-40:])))
        if not strong and not (has_inr and _MONEY_CUE.search(t[max(0, s - 45):s])):
            return v
        f = to_float(v)
        return f"INR {fmt_amount(f)}/-" if f else v
    return _BARE_FIG.sub(one, t)


_INTERNAL_DOC = (r"internal\s+(?:e-?mails?|mails?|notes?|memos?|memorand(?:um|a)|reports?|approvals?|correspondence|"
                 r"communications?|records?|messages?|minutes)")
_INTERNAL_SOURCE = re.compile(
    r"(?i)\b(?:the\s+company['\u2019]s|ceat(?:\s+limited)?['\u2019]s|the|an|our|its|as\s+per\s+the|per\s+the)\s+"
    + _INTERNAL_DOC + r"\s+(?:(?:from|by|of)\s+[^,.;]{2,60}?\s+)?(?:(?:dated|of|on)\s+[\d./-]+,?\s+)?(also\s+)?"
    r"(?:records?|recorded|states?|stated|shows?|showed|notes?|noted|confirms?|confirmed|mentions?|mentioned|"
    r"says|said|reports?|reported|indicates?|indicated|reveals?|revealed)\s+(also\s+)?(?:that\s+)?")
# "…, as recorded in the Company's internal email dated 14.12.2026" and "As per
# CEAT's internal note dated …, you had …" (round six).
_INTERNAL_TAIL = re.compile(
    r"(?i),?\s*\(?(?:as\s+)?(?:recorded|stated|noted|mentioned|reported|confirmed|set\s+out|per|evidenced)\s+"
    r"(?:(?:in|by|from)\s+)?(?:the\s+company['\u2019]s|ceat(?:\s+limited)?['\u2019]s|the|an|our|its)\s+"
    + _INTERNAL_DOC + r"(?:\s+(?:dated|of|on)\s+[\d./-]*\d)?\)?")
_INTERNAL_LEAD = re.compile(
    r"(?i)(^|(?<=[.;]\s))(?:as\s+per|according\s+to|per|from)\s+(?:the\s+company['\u2019]s|ceat(?:\s+limited)?['\u2019]s|"
    r"the|an|our|its)\s+" + _INTERNAL_DOC + r"(?:\s+(?:dated|of|on)\s+[\d./-]*\d)?,?\s+([a-z])")
_DOUBLED = re.compile(r"\b((?:[A-Z][\w.]*\s+){0,3}(?:Advocates?|Solicitors?|Director|Proprietor|Partner|"
                      r"Manager|Counsel|Officer|Head|Signatory))(?:,\s*\1\b)+")


# "4 day(s)" — a template's hedge left in a notice. A count is known: say it.
_UNIT_S = re.compile(r"\b(\d+)\s+(day|week|month|hour|year)\(s\)", re.I)
# Indian vehicle registrations, by state code: "mh12ab1234" / "Gj-01-rk-4567".
_STATES = ("AN|AP|AR|AS|BR|CG|CH|DD|DL|DN|GA|GJ|HP|HR|JH|JK|KA|KL|LA|LD|MH|ML|MN|MP|MZ|NL|OD|OR|PB|PY|RJ|"
           "SK|TN|TR|TS|UK|UP|WB")
_REG = re.compile(rf"\b((?:{_STATES}))([ -]?)(\d{{1,2}})\2(?!(?:of|in|on|to|at|by|or|an|as|is|it|no|if|and|for|the|per)\b)"
                  rf"([A-Z]{{1,3}})\2(\d{{4}})\b", re.I)
# Self-help: CEAT does not take goods back by itself. A business intention
# ("we will take steps to take back possession") is said as the law has it.
_SELF_HELP = (
    # "…constrained to terminate the Agreement and we will take back possession of…":
    # after "and" the subject is already the Company, so the verb follows on.
    (re.compile(r"(?i)\band\s+(?:the\s+company|we)\s+(?:will|shall|may|would)\s+(?:be\s+constrained\s+to\s+)?"
                r"(?:take\s+(?:all\s+)?(?:necessary\s+|appropriate\s+)?steps\s+to\s+)?(?:take\s+back|"
                r"repossess|re-?possess|seize|lift|forcibly\s+(?:take|remove|recover))\s+(?:the\s+)?"
                r"(?:physical\s+)?possession\s+of\b"),
     "and initiate appropriate legal proceedings for recovery of possession of"),
    (re.compile(r"(?i)\b(?:the\s+company|we)\s+(?:will|shall|may|would)\s+(?:be\s+constrained\s+to\s+)?"
                r"(?:take\s+(?:all\s+)?(?:necessary\s+|appropriate\s+)?steps\s+to\s+)?(?:take\s+back|"
                r"repossess|re-?possess|seize|lift|forcibly\s+(?:take|remove|recover))\s+(?:the\s+)?"
                r"(?:physical\s+)?possession\s+of\b"),
     "the Company shall initiate appropriate legal proceedings for recovery of possession of"),
    (re.compile(r"(?i)\btake\s+(?:all\s+)?(?:necessary\s+|appropriate\s+)?steps\s+to\s+(?:take\s+back|"
                r"repossess|re-?possess|seize)\s+(?:the\s+)?(?:physical\s+)?possession\s+of\b"),
     "initiate appropriate legal proceedings for recovery of possession of"),
    (re.compile(r"(?i)\b(?:take\s+back|repossess|re-?possess|seize)\s+(?:the\s+)?(?:physical\s+)?possession\s+of\b"),
     "recover, through appropriate legal proceedings, possession of"),
    # Entering to take goods is a threat; visiting to collect them is a request.
    (re.compile(r"(?i)\b(?:forcibly\s+)?enter\s+(?:upon\s+)?your\s+(?:premises|shop|godown|showroom)\s+(?:and|to)\s+"
                r"(?:remove|take\s+away|lift|seize)\b"),
     "initiate appropriate legal proceedings to recover"),
)


# "Allow the Company to take back possession", "hand over … and permit the
# Company's representatives to visit your premises and lift the stock": the
# other side is asked to give the goods back. That is a request, not
# self-help, and is left as written. It takes a permission given to the
# Company in the same sentence, with no "the Company will" of its own after
# it: "If the demanded return … is not completed, the Company will take steps
# to take back possession" is a threat, and the word "return" earlier in the
# sentence does not make it a request (round five).
_CONSENT = re.compile(r"(?i)\b(?:permit|allow|enable|let|facilitate|co-?operate\s+with|assist)\s+(?:the\s+Company|"
                      r"CEAT(?:\s+Limited)?|us)\b")
_OWN_SUBJECT = re.compile(r"(?i)^(?:and\s+)?(?:the\s+company|we)\b")
_OWN_VERB = re.compile(r"(?i)\b(?:the\s+company|we|it)\s+(?:will|shall|may|would|can)\b")


def no_self_help(t: str) -> str:
    for rx, rep in _SELF_HELP:
        def _sub(m, rep=rep):
            if _OWN_SUBJECT.match(m.group(0)):
                return rep
            start = max(t.rfind(".", 0, m.start()), t.rfind(";", 0, m.start())) + 1
            seg = t[start:m.start()]
            last = None
            for c in _CONSENT.finditer(seg):
                last = c
            if last and not _OWN_VERB.search(seg[last.end():]):
                return m.group(0)
            return rep
        t = rx.sub(_sub, t)
    return t


def slips(t: str, table: bool = False) -> str:
    """The last pass over every paragraph and table cell of a notice.

    "2026-11-21" in a table, "m/s" in lower case, "INR 42,000/- to INR
    55,000/- kilometres", "declared value 4120000", "A. K. Pathak, Advocate,
    Advocate". Table cells keep their bare figures: the column says INR."""
    t = house_dates(str(t or ""))
    t = _MS.sub("M/s", t)
    t = _UNIT_S.sub(lambda m: f"{m.group(1)} {m.group(2).lower()}" + ("" if m.group(1) == "1" else "s"), t)
    t = _REG.sub(lambda m: (m.group(1) + m.group(2) + m.group(3) + m.group(2) + m.group(4) + m.group(2)
                            + m.group(5)).upper(), t)
    if table:
        return t
    t = no_self_help(t)
    # "rubber/raw-material": shorthand from a note. Only a hyphenated compound
    # after the slash — "amount/relief" and "was/were" are the approved
    # templates' own wording and stay.
    t = re.sub(r"\b([a-z]{4,})/([a-z]{3,}-[a-z]+)\b",
               lambda m: m.group(1) + " and " + m.group(2).replace("-", " "), t)
    t = _INR_UNIT_RANGE.sub(r"\1\2\3", t)
    t = _INR_UNIT.sub(r"\1", t)

    def raw(m):
        v = to_float(m.group(3))
        if v is None or v < 10000:
            return m.group(0)
        return f"{m.group(1)}{m.group(2)}INR {fmt_amount(v)}" + ("/-" if float(v).is_integer() else "")
    t = _RAW_MONEY.sub(raw, t)

    def raw_is(m):
        # "The balance quantity yet to be supplied is 24000", "the amount of
        # tyres lying with you is 12500": a count, not money.
        # "the value of the stock" stays money; "amount", "balance" and "sum"
        # count things as often as rupees.
        loose = re.match(r"(?i)amount|balance|sum", m.group(1))
        if (_NOT_MONEY_AFTER.match(m.string[m.end():])
                or re.search(r"(?i)\b(?:quantity|quantities|qty|number|count|volume)\b", m.group(2))
                or (loose and _QTY_WORDS.search(m.group(2)))):
            return m.group(0)
        return raw(m)
    t = _RAW_MONEY_IS.sub(raw_is, t)
    t = _figures_near_money(t)
    # "for invoice value INR 1,65,000/-" -> "for an invoice value of INR 1,65,000/-"
    t = re.sub(r"(?i)\b(for\s+)?(invoice|declared)\s+value\s+(?=INR\s)",
               lambda m: (m.group(1) + "an " if m.group(1) else "") + m.group(2) + " value of ", t)
    t = _DOUBLED.sub(r"\1", t)
    # "The internal email dated 14.12.2026 also records that …": the other side
    # is told the fact, not where in CEAT's own mail it was found.
    t = _INTERNAL_SOURCE.sub(lambda m: ("It has also come to the Company's notice that "
                                        if m.group(1) or m.group(2) else
                                        "It has come to the Company's notice that "), t)
    t = _INTERNAL_LEAD.sub(lambda m: m.group(1) + m.group(2).upper(), t)
    t = _INTERNAL_TAIL.sub("", t)
    return t


_SMALL_WORDS = {"a", "an", "and", "as", "at", "by", "for", "from", "in", "into", "of", "on", "or", "the",
                "to", "with", "under", "upon", "between"}


def title_case(t: str) -> str:
    """'carrying and forwarding agent agreement' -> 'Carrying and Forwarding
    Agent Agreement'. str.title() gave "Carrying And Forwarding", and turned
    "C&F" into "C&F" but "LLP" into "Llp"; words already in capitals stay so."""
    words = str(t or "").split(" ")
    # A title typed in capitals throughout is shouting, not a run of acronyms.
    shouting = sum(1 for w in words if len(w) > 3 and w.isupper()) >= 2
    out = []
    for i, w in enumerate(words):
        if not w:
            out.append(w)
            continue
        if shouting and w.isupper() and "&" not in w and (len(w) > 3 or w.lower() in _SMALL_WORDS):
            w = w.lower()
        if any(c.isupper() for c in w[1:]) or (w.isupper() and len(w) > 1):
            out.append(w)                         # LLP, C&F, McX: as written
        elif i > 0 and w.lower() in _SMALL_WORDS:
            out.append(w.lower())
        else:
            out.append(w[0].upper() + w[1:].lower())
    return " ".join(out)


def contract_text(t: str) -> str:
    """House treatment for the free text in the contract notices."""
    return house_dates(money_full(house_self(house_you(t)[0])))


def clean(raw) -> str:
    t = str(raw or "").replace("\r", "")
    t = re.sub(r"[ \t]+", " ", t)
    t = "\n".join(l.strip() for l in t.split("\n"))
    t = re.sub(r"\n{2,}", "\n", t).strip()
    t = money_tidy(t)
    t = re.sub(r"\.{2,}", ".", t)
    return t


def strip_end(t: str) -> str:
    return t.rstrip(" .;,:")


def lower_first(t: str) -> str:
    m = re.match(r"([A-Za-z][\w'/\-]*)", t)
    if not m:
        return t
    w = m.group(1)
    if (w.isupper() and len(w) > 1) or w in KEEP_CAPS or w.rstrip(".") in KEEP_CAPS:
        return t
    if w[0].isupper() and (len(w) == 1 or not any(c.isupper() for c in w[1:])):
        return t[0].lower() + t[1:]
    return t


def cap_first(t: str) -> str:
    for i, c in enumerate(t):
        if c.isalpha():
            return t[:i] + c.upper() + t[i + 1:]
    return t


def end_stop(t: str) -> str:
    t = t.rstrip()
    # "…including re-treads.”" already ends its sentence inside the quotation
    # mark; a second stop printed as ".”." (hosted check, 24.12.2026)
    return t if t.endswith((".", "!", "?", ":")) or re.search(r"[.!?][\"\u201d]$", t) else t + "."


def strip_clause_suffix(t: str) -> str:
    """'…per annum, as per Clause 9.1 and Clause 9.2 of the Dealership Agreement'
    — the clause is already cited by the sentence the answer goes into."""
    return re.sub(r",?\s*(?:as per|in terms of|under|pursuant to|as required by)\s+Clauses?\s+"
                  r"[\d.()a-z]+(?:\s*(?:,|and|&)\s*(?:Clause\s+)?[\d.()a-z]+)*"
                  r"(?:\s+of\s+the\s+[A-Z][\w ]*?Agreement)?\s*\.?\s*$", "", t)


def tidy(s: str) -> str:
    """Punctuation left behind by joining approved text to an answer."""
    s = re.sub(r"[ \t]{2,}", " ", s)
    s = re.sub(r"\.\s*\.(?!\.)", ".", s)
    s = re.sub(r"(?<=[a-z]{3})\.,(?=\s)", ",", s)
    s = re.sub(r",\s*\.", ".", s)
    s = re.sub(r" +([,;:.])(?=\s|$)", r"\1", s)
    s = re.sub(r"\(\s+", "(", s)
    s = re.sub(r"\s+\)", ")", s)
    return s.strip()


def multi_sentence(t: str) -> bool:
    return "\n" in t or bool(re.search(r"[.;!?]\s+[A-Z(•\-]", t))


def first_word(t: str) -> str:
    m = re.match(r"[•\-\s]*([A-Za-z][\w\-]*)", t)
    return m.group(1).lower() if m else ""


def shape(raw: str) -> str:
    """verb | clause | conditional | noun | sentence — what kind of text this is."""
    t = clean(raw)
    fw = first_word(t)
    if CONDITIONAL.match(t):
        return "conditional"
    if multi_sentence(t):
        return "sentence"
    if t.lower().startswith("that you") or fw in ("you", "your"):
        return "clause"
    if fw in BASE_VERBS:
        return "verb"
    if fw in PAST_FAILURE:
        return "failure"
    if fw in SENTENCE_STARTERS:
        return "sentence"
    return "noun"


# --------------------------------------------------------------------------
# model-fitted text stored on the case at analysis time
# --------------------------------------------------------------------------
def fitted(case: dict, slot: str, raw) -> dict | None:
    """The model's fit for this slot — only if it was made from the answer as it
    stands now. An edit to the answer makes the stored fit stale and unused."""
    f = (case.get("_fit") or {}).get(slot)
    if f and f.get("src") == sha(clean(raw)) and f.get("text") is not None:
        return f
    return None


# --------------------------------------------------------------------------
# deterministic fitters — each returns (text, note or "")
# --------------------------------------------------------------------------
def fit_business(raw, case) -> tuple[str, str, str]:
    """(business phrase, a role sentence to move to the background, note)."""
    f = fitted(case, "business", raw)
    if f:
        return f["text"], f.get("extra", ""), ""
    t = strip_end(clean(raw))
    if not t:
        return "", "", ""
    fw = first_word(t)
    low = t.lower()
    if low.startswith(("the business", "business")) or re.match(r"^\w+ing\b", low):
        return lower_first(t), "", ""
    if fw in ROLE_NOUNS or low.startswith(("a dealer", "an authorised", "an authorized",
                                          "a distributor", "an dealer")):
        return ("the business of purchase and sale of the Goods", lower_first(t),
                "The 'nature of business' answer described the relationship (e.g. dealer since…) "
                "rather than a line of business. The standard wording was used for the business and "
                "the relationship was moved into the dealing paragraph — check both.")
    return "the business of " + lower_first(t), "", ""


def _article(t: str) -> str:
    low = t.lower()
    if low.startswith(("a ", "an ", "the ")):
        return t
    return ("an " if low[:1] in "aeiou" else "a ") + t


def fit_dealing(raw, case, subject: str, prefix: str = "That ") -> tuple[str, str]:
    """A 'how the dealing arose' answer as a proper paragraph/sentence.
    `subject` is 'Noticee No. 1' or 'you'."""
    t = strip_end(clean(raw))
    if not t:
        return "", ""
    if t.lower().startswith("that "):
        t = t[5:]
    fw = first_word(t)
    body = t
    verb_be = "were" if subject == "you" else "was"
    have = "have" if subject == "you" else "has"
    if fw in PARTICIPLE_PASSIVE:
        body = f"{subject} {verb_be} {lower_first(t)}"
    elif fw in PARTICIPLE_PROGRESSIVE:
        body = f"{subject} {have} been {lower_first(t)}"
    elif fw in ROLE_NOUNS or t.lower().startswith(("a ", "an ")) and first_word(t[2:]) in ROLE_NOUNS:
        role = lower_first(t)
        # "Dealer with credit terms of 30 days from invoice date" (hosted s138)
        # read as a note. CEAT's approved cheque notice says whose dealer, and
        # states the credit term in figures and words.
        role = re.sub(r"^((?:an?\s+)?(?:\w+\s+)?(?:dealer|distributor|stockist|retailer|sub-dealer|agent))\b"
                      r"(?!\s+(?:of|for|to)\b)", r"\1 of the Company", role, count=1)
        role = re.sub(r"\s+(?:with|on)\s+(?:a\s+)?credit\s+(?:terms?|period)\s+of\s+(\d{1,3})\s+days\s+from\s+"
                      r"(?:the\s+)?(?:date\s+of\s+)?invoice(?:\s+date)?",
                      lambda m: f", on credit terms of {m.group(1)} ({_num_word(int(m.group(1)))}) days from "
                                "the date of invoice", role)
        when = "" if re.search(r"(?i)\bsince\b|\bfrom\s+(?:the\s+)?(?:year\s+)?\d", role) else "at all material times "
        body = f"{subject} {have} {when}been {_article(role)}"
    elif re.match(r"(?i)^(?:an?\s+)?(?:(?:non-)?exclusive\s+|sole\s+)?(?:dealership|distributorship|agency|"
                  r"franchise|stockistship)\b", t) and not _FINITE.search(t):
        # "Non-exclusive dealership for sale of tyres … under Dealer Code …" is
        # a label; the notice says who holds it (final fix list, round four).
        hold = "hold" if subject == "you" else "holds"
        frag = re.sub(r"(?i)\bfor\s+sale\s+of\b", "for the sale of", lower_first(t))
        body = f"{subject} {hold} {_article(frag)}"
    elif fw in ("they", "he", "she"):
        # "they have been a CEAT dealer…" — the notice speaks of the noticee as
        # "you" or "Noticee No. 1", never "they".
        rest = t.split(None, 1)[1] if len(t.split(None, 1)) > 1 else ""
        m = re.match(r"(have|has|are|is|were|was)\b(.*)", rest, re.I | re.S)
        if m:
            one = {"have": "has", "has": "has", "are": "is", "is": "is", "were": "was", "was": "was"}
            many = {"have": "have", "has": "have", "are": "are", "is": "are", "were": "were", "was": "were"}
            v = (many if subject == "you" else one)[m.group(1).lower()]
            body = f"{subject} {v}{m.group(2)}"
        else:
            body = f"{subject} {rest}"
    elif fw in ("you", "your", "we", "our", "noticee", "the", "it"):
        body = lower_first(t) if fw not in ("noticee",) else t
    else:
        body = lower_first(t)
    out = (prefix + body) if prefix else cap_first(body)
    return end_stop(out), ""


def _mentions_only_particulars(raw, case) -> bool:
    """True when the answer just restates invoice/cheque particulars that the
    notice already sets out in its own paragraphs."""
    t = clean(raw)
    if re.search(r"dealer|appoint|agreement|since|distribut|relationship|dealership|"
                 r"purchase order|\bP\.?O\.?\b|franchis|customer", t, re.I):
        return False
    refs = [str(r.get("no") or "").strip() for r in (case.get("invoices") or []) + (case.get("cheques") or [])
            if isinstance(r, dict) and str(r.get("no") or "").strip()]
    return bool(refs) and any(r in t for r in refs)


_FINITE = re.compile(r"(?i)\b(?:is|are|was|were|has|have|had|been|deal[st]?|dealt|dealing|appointed|"
                     r"operat\w*|carr(?:y|ies|ied)|purchas\w*|bought|suppl(?:y|ies|ied)|entered|placed|"
                     r"issued|runs?|ran|acts?|acted|works?|worked|engaged|holds?|held|took|takes?|"
                     r"maintain\w*|agreed|became|continues?|continued)\b")
_CODE = re.compile(r"(?i)\bdealer\s+code\s*(?:no\.?)?\s*[:\-]?\s*([A-Z0-9][A-Z0-9/\-]{3,})")


_CREDIT_TAIL = re.compile(r"(?i)^\s*(?:on\s+|with\s+)?(?:a\s+)?credit\s+(?:terms?|period)\s+(?:are|is|of)?\s*([1-9]\d{0,2})\s*"
                          r"(?:\([a-z\s-]+\)\s*)?days?\s+(?:from|of)\s+(?:the\s+)?(?:date\s+of\s+)?invoice(?:\s+date)?\s*\.?\s*$")


_CREDIT_NOTE = re.compile(r"(?i)^(?:(?:on|with|the)\s+)?(?:a\s+)?(?:credit|payment)(?:\s+(?:terms?|period|limit))?\s*(?::|-|is|are|of|was|were|within)?\s*"
                          r"(?:within\s+)?([1-9]\d{0,2})\s*(?:\([a-z\s-]+\)\s*)?days?(?:['\u2019])?(?:\s+credit)?(?:\s+(?:from|of)\s+(?:the\s+)?"
                          r"(?:date\s+of\s+)?(?:the\s+)?invoice(?:\s+date)?)?$|"
                          r"^([1-9]\d{0,2})\s*(?:\([a-z\s-]+\)\s*)?days?['\u2019]?\s+credit(?:\s+(?:from|of)\s+(?:the\s+)?(?:date\s+of\s+)?invoice"
                          r"(?:\s+date)?)?$")
_ROLE_NOTE = re.compile(r"(?i)^(?:an?\s+|the\s+)?((?:(?:non-exclusive|exclusive|authori[sz]ed|appointed|registered|existing|regular|CEAT)\s+){0,2})"
                        r"(dealer|dealership|distributor|distributorship|stockist|stockistship)"
                        r"(?:\s+(?:of|with|for|under)\s+(?:CEAT(?:\s+Limited)?|the\s+Company|us))?$")
_CODE_NOTE = re.compile(r"(?i)^(?:(?:under|with|bearing|having)\s+)?(?:(?:dealer|distributor|account|customer)\s+)?code\s*(?:no\.?)?\s*[:\-]?\s*"
                        r"((?=[A-Z0-9/\-]*\d)[A-Z0-9][A-Z0-9/\-]{3,})$")
_SINCE_NOTE = re.compile(r"(?i)^(?:(?:appointed|dealing|dealings?|relationship|supplies)\s+)?(?:since|from|on|in)\s+((?:[A-Z][a-z]+\s+)?\d{4}|"
                         r"\d{2}\.\d{2}\.\d{4})$")


def dealing_notes(raw, multi: bool) -> str:
    """"dealership; dealer code CEAT/E/GHY/0318; credit terms are 30 days from
    invoice date" as one sentence. The notes are read one by one, in any order;
    "" unless every one of them is understood."""
    t = strip_end(house_dates(clean(raw)))
    t = re.sub(r"(?i)^that\s+", "", t)
    parts = [strip_end(x).strip(" -\u2013") for x in re.split(r"\s*[;\n]\s*|,\s+(?:and\s+)?|\.\s+(?=[A-Za-z])|\s+[\u2013\u2014]\s+", t)]
    # "Dealership under dealer code X on credit terms of 30 days": one note, three facts
    parts = [y.strip() for x in parts if x for y in re.split(
        r"(?i)\s+(?=since\s)|\s+(?=(?:under|with|bearing)\s+(?:dealer\s+)?code\b)|\s+(?:and\s+)?(?=(?:on|with)\s+(?:a\s+)?credit\b)", x) if y.strip()]
    if len(parts) < 2:
        return ""
    role = code = since = days = ""
    qual = ""
    for x in parts:
        c, r, k, w = _CREDIT_NOTE.match(x), _ROLE_NOTE.match(x), _CODE_NOTE.match(x), _SINCE_NOTE.match(x)
        if c and not days:
            days = c.group(1) or c.group(2)
        elif r and not role:
            role = {"dealership": "dealer", "distributorship": "distributor", "stockistship": "stockist"}.get(
                r.group(2).lower(), r.group(2).lower())
            qual = re.sub(r"(?i)\b(?:appointed|registered|existing|regular|CEAT)\s*", "", r.group(1)).strip().lower()
        elif k and not code:
            code = k.group(1)
        elif w and not since:
            since = w.group(1)
        else:
            return ""
    if not (role or code):
        return ""
    role = role or "dealer"
    # CEAT gives a dealer code to the dealers it has authorised
    qual = qual or ("authorised" if code else "")
    who = "Noticee No. 1 has" if multi else "you have"
    out = f"That {who} " + ("" if since else "at all material times ") + "been " + _article(" ".join(x for x in (qual, role) if x)) \
          + " of the Company"
    if since:
        out += f" since {since}"
    if code:
        out += f" under dealer code {code}"
    if days:
        from .normalise import _num_words
        n = int(days)
        out += f", on credit terms of {n} ({_num_word(n) if n < 100 else _num_words(n).lower()}) days from the date of invoice"
    return out + "."


def _background_sentence(t: str, case, multi: bool) -> tuple[str, str]:
    """"That m/s Brahmaputra Auto LLP, Guwahati, Dealer Code CEAT/E/GHY/0318." is
    a label, not a sentence. Say what it records, or leave it out."""
    body = re.sub(r"(?i)^that\s+", "", t.strip())
    # "…, Dealer Code CEAT/E/GHY/0318; credit terms are 30 days from invoice
    # date" (round five): a label and a note, joined by a semicolon. The
    # "are" in the note made it look like a sentence.
    head_, _, tail_ = body.partition(";")
    ct_ = _CREDIT_TAIL.match(tail_) if tail_ else None
    if ct_ and not _FINITE.search(head_) and _CODE.search(head_):
        m = _CODE.search(head_)
        who = "Noticee No. 1 has" if multi else "you have"
        place = re.search(r",\s*([A-Z][a-z]+(?:\s[A-Z][a-z]+)?)\s*,\s*dealer\s+code", head_, re.I)
        at = f" at {place.group(1)}" if place else ""
        n = int(ct_.group(1))
        from .normalise import _num_words
        nw = _num_word(n) if n < 100 else _num_words(n).lower()      # "120 (one hundred twenty)"
        return (f"That {who} at all material times been a dealer of the Company{at}, under Dealer Code "
                f"{m.group(1)}, on credit terms of {n} ({nw}) days from the date of invoice.", "")
    if ct_:
        # "dealer of CEAT; credit terms are 30 days from invoice date" and "has
        # been a dealer of the Company; credit terms are …" (round six): the
        # terms join the sentence instead of hanging off a semicolon.
        n = int(ct_.group(1))
        from .normalise import _num_words
        nw = _num_word(n) if n < 100 else _num_words(n).lower()
        who = "Noticee No. 1 has" if multi else "you have"
        lab_ = re.match(r"(?i)^(?:noticee\s+no\.?\s*1\s+|you\s+|the\s+noticee\s+|it\s+)?(?:(?:is|are|was|were|has|have)\s+"
                        r"(?:at\s+all\s+material\s+times\s+)?(?:been\s+)?)?(an?\s+)?((?:[\w-]+\s+){0,3}(?:dealer|"
                        r"distributor|customer|stockist|purchaser|buyer))\b(.*)$", head_.strip(), re.S)
        terms = f"on credit terms of {n} ({nw}) days from the date of invoice"
        if lab_:
            what = lower_first(lab_.group(2))
            rest = re.sub(r"(?i)\bCEAT(?:\s+Limited)?\b(?!/)", "the Company", lab_.group(3)).rstrip(" ,.")
            if not re.search(r"(?i)\bthe\s+company\b", rest):
                rest = " of the Company" + rest
            art = "" if re.match(r"(?i)an?\s", what) else (lab_.group(1) or _article(what) + " ").lower()
            return f"That {who} at all material times been {art}{what}{rest}, {terms}.", ""
        if _FINITE.search(head_):
            return "That " + lower_first(strip_end(head_.strip())) + f", {terms}.", ""
    if _FINITE.search(body):
        return t, ""
    m = _CODE.search(body)
    if m:
        who = "Noticee No. 1 is" if multi else "you are"
        place = re.search(r",\s*([A-Z][a-z]+(?:\s[A-Z][a-z]+)?)\s*,\s*dealer\s+code", body, re.I)
        at = f" at {place.group(1)}" if place else ""
        return (f"That {who} a dealer of the Company{at}, under Dealer Code {m.group(1)}.", "")
    return "", ("The dealing answer was a label rather than a sentence (“" + body[:60] + "”), so it was "
                "left out. Describe how the relationship arose to include it.")


def fit_background(raw, case, multi: bool) -> tuple[str, str]:
    """The Section 138 'transaction background' paragraph (para 3)."""
    said = dealing_notes(raw, multi)
    if said:
        return said, ""
    txt, note = _fit_background(raw, case, multi)
    bad = not_a_sentence(txt)
    if bad:
        return "", (f"The dealing answer reads as notes, not a sentence (\u201c{bad[:80]}\u201d), so the paragraph was left out. Write "
                    "it as one sentence, e.g. \u201cAuthorised dealer since 2021 under dealer code \u2026, on credit terms of 30 days "
                    "from the date of invoice\u201d.")
    return txt, note


def _fit_background(raw, case, multi: bool) -> tuple[str, str]:
    f = fitted(case, "background", raw)
    if f:
        if f.get("mode") == "omit" or not f["text"].strip():
            return "", ("The dealing answer only repeated invoice/cheque particulars already stated "
                        "in the notice, so no separate background paragraph was added.")
        return _background_sentence(end_stop(f["text"].strip()), case, multi)
    if not clean(raw):
        return "", ""
    if _mentions_only_particulars(raw, case):
        return "", ("The 'how did the relationship arise' answer only repeated the invoice and cheque "
                    "particulars that paragraphs 5–6 already state, so it was left out rather than "
                    "printed twice. Describe the relationship (e.g. appointed dealer since 2021) to "
                    "include it.")
    txt, note = fit_dealing(raw, case, "Noticee No. 1" if multi else "you")
    if txt:
        txt2, note2 = _background_sentence(txt, case, multi)
        return txt2, note2 or note
    return txt, note


# "maintaining" -> "maintain", "ceasing" -> "cease", "making good" -> "make
# good": a step after "to" takes the plain form (round five). English spelling
# does not say whether a stem takes back its "e" ("insuring" -> "insure",
# "visiting" -> "visit"), so the endings that always do are ruled, the rest
# are listed, and anything else keeps the bare stem (recheck: "insur",
# "servic", "writ" and "fil" were printed).
_BASE_E = {"mak", "tak", "ceas", "provid", "restor", "stor", "ensur", "secur", "produc", "reinstat", "issu", "remov",
           "arrang", "receiv", "resum", "giv", "hav", "us", "clos", "replac", "plac", "releas", "purchas", "creat",
           "complet", "delet", "updat", "not", "quot", "vot", "requir", "acquir", "prepar", "declar", "compar", "shar",
           "measur", "procur", "cur", "chang", "charg", "engag", "manag", "discharg", "acknowledg", "judg", "settl",
           "handl", "enabl", "tackl", "continu", "pursu", "argu", "rescu", "valu", "advis", "revis", "caus",
           "increas", "decreas", "dispos", "expos", "impos", "propos", "refus", "promis", "exercis", "licens",
           "reduc", "enforc", "forc", "announc", "involv", "resolv", "solv", "serv", "observ", "preserv", "reserv",
           "achiev", "retriev", "relocat", "alienat", "liquidat", "vacat", "indemnif",
           # endings that cannot be ruled either way
           "writ", "cit", "unit", "excit", "invit", "recit", "expedit", "ignit", "promot", "devot", "stor", "restor",
           "ignor", "explor", "implor", "scor", "ador", "deplor", "postpon", "condon", "aton", "interfer", "adher",
           "persever", "trad", "persuad", "guid", "oblig", "exchang", "challeng", "rang", "chang", "arrang",
           "estrang", "sue", "issu", "argu", "continu", "accru", "pursu", "subdu", "queu", "glu", "excus", "abus",
           "accus", "amus", "confus", "diffus", "fus", "infus", "misus", "perus", "reus", "defus", "overus",
           "hous", "rous", "arous", "espous"}
_BASE_NO_E = {"focus", "bias", "canvas", "visit", "credit", "edit", "audit", "deposit", "limit", "exhibit",
              "inhibit", "prohibit", "profit", "benefit", "monitor", "mentor", "author", "honor", "honour", "labor",
              "favor", "favour", "anchor", "sponsor", "tailor", "abandon", "summon", "reckon", "pardon", "imprison",
              "poison", "develop", "envelop", "gallop", "combat", "treat", "repeat", "eat", "heat", "beat", "threat",
              "defeat", "seat", "float", "coat", "bring", "hang", "belong", "long", "sing", "string", "spring",
              "swing", "cling", "sting", "fling", "ring", "wing", "bang", "deliver", "consider", "order", "offer",
              "suffer", "differ", "render", "tender", "surrender", "register", "enter", "alter", "answer", "gather",
              "cover", "recover", "discover", "remember", "number", "transfer", "refer", "prefer", "confer", "infer",
              "defer", "deter", "occur", "incur", "recur", "concur", "blur", "stir", "fail", "avail", "detail",
              "retail", "entail", "curtail", "mail", "sail", "trail", "nail", "rail"}
_BASE_KEEP_LL = {"install", "recall", "refill", "fulfill", "enroll", "distill", "instill", "forestall", "befall",
                 "appall", "enthrall", "spell", "sell", "tell", "dwell", "smell", "quell", "yell", "swell", "fill",
                 "pull", "roll", "call", "fall", "kill", "bill", "drill", "spill", "will", "till", "poll", "toll",
                 "stall", "dull", "mill", "shell", "compell"}
_GERUND_NOT_VERB = {"including", "regarding", "concerning", "following", "according", "excluding", "relating",
                    "bearing", "being", "having", "pending", "notwithstanding", "beginning", "starting", "ending",
                    "commencing", "during", "remaining", "outstanding", "existing", "corresponding", "carrying"}
_V = "aeiou"


def _needs_e(stem: str) -> bool:
    if stem in _BASE_NO_E:
        return False
    if stem in _BASE_E:
        return True
    if len(stem) < 3:
        return False
    a, b, c = stem[-3], stem[-2], stem[-1]
    if c in "cvz" and not stem.endswith(("ck", "zz")):
        return True                                       # service, move, realize
    if c == "s" and b in _V + "y" and not stem.endswith(("ss", "us")):
        return True                                       # disclose, advertise, release, analyse
    if c == "s" and b in "nrlp":
        return True                                       # license, endorse, collapse
    if c in "gb" and b in "rd" or stem.endswith(("dg", "rg")):
        return True                                       # charge, judge
    tail2 = stem[-2:]
    if a not in _V:
        if tail2 in ("ur", "ut", "id", "ud", "ag", "ok", "ak", "ik", "uk", "um", "om", "im", "am", "in", "ap",
                     "ib", "ar", "il", "od", "ad", "ub", "ob", "yp", "yl", "ir"):
            return True                                   # insure, execute, decide, include, manage, invoke …
        if tail2 == "at":
            return True                                   # state, locate, terminate
    if tail2 == "at" and a in "iu":
        return True                                       # negotiate, evaluate
    if tail2 == "ir" and a not in "ao":
        return True                                       # require, acquire
    if c == "l" and b in "bcdfgkptz":
        return True                                       # settle, handle, enable
    return False


def base_verb(word: str) -> str:
    w = str(word or "")
    lw = w.lower()
    if not lw.endswith("ing") or len(lw) < 5:
        return w
    stem = lw[:-3]
    if stem.endswith("y"):                                    # "copying" -> "copy"; "lying" -> "lie"
        stem = {"ly": "lie", "dy": "die", "ty": "tie", "vy": "vie", "bely": "belie", "unty": "untie"}.get(stem, stem)
    elif len(stem) >= 3 and stem[-1] == stem[-2] and stem[-1] not in _V and not (len(stem) == 3 and stem[0] in _V):
        if stem[-1] == "l":
            if stem not in _BASE_KEEP_LL and len(re.findall(r"[aeiou]+", stem[:-1])) >= 2:
                stem = stem[:-1]                              # "cancelling" -> "cancel"
        elif stem[-1] not in "sfz":
            stem = stem[:-1]                                  # "submitting" -> "submit"; "addressing" stays
    elif _needs_e(stem):
        stem += "e"
    return stem[:1].upper() + stem[1:] if w[:1].isupper() else stem


_AFTER_VERB_NOT = re.compile(r"(?i)^\s*(?:$|[,.;:)]|(?:from|of|in|at|on|by|for|under|within|across|throughout|"
                             r"and|or|but|as|which|where|that)\b(?!\s+writing))")


def step_to_base(x: str) -> str:
    """A cure step after "to": "maintaining the insurance … and furnishing the
    policy" -> "maintain the insurance … and furnish the policy". A word in
    "-ing" after "and" is a verb only when an object follows it: "in transit
    and warehousing", "signage and branding" are nouns."""
    def lead(m):
        return m.group(1) + base_verb(m.group(2))
    x = re.sub(r"^(\s*)([A-Za-z]+ing)\b", lambda m: lead(m) if m.group(2).lower() not in _GERUND_NOT_VERB
               else m.group(0), x)
    return re.sub(r"(\b(?:and|or)\s+)([a-z]+ing)\b",
                  lambda m: lead(m) if (m.group(2) not in _GERUND_NOT_VERB
                                        and not _AFTER_VERB_NOT.match(m.string[m.end():])) else m.group(0), x)


_MONEY_STEP_LEAD = re.compile(r"(?i)^\s*(?:mak(?:e|ing)\s+good|pay(?:ing)?|reimburs\w*|compensat\w*|indemnif\w*|"
                         r"address(?:ing)?\s+the\s+loss|recover\w*\s+the\s+loss|settl\w*\s+the\s+(?:loss|claim))\b")
_MONEY_WHAT = re.compile(r"(?i)\b(?:loss|losses|damages?|claim(?:ed)?|compensation|the\s+(?:said\s+)?(?:sum|amount)|"
                         r"dues|value\s+of\s+the\s+(?:goods|consignments?))\b|(?:INR|Rs\.?|\u20b9)\s*\d")


def _money_step(p: str) -> bool:
    """A step that pays the loss claimed separately: "making good the loss
    of INR 41,20,000/-". Not "paying the renewal premium" (that cures an
    insurance lapse) and not "furnishing a bank guarantee of INR 10,00,000/-"."""
    return bool(_MONEY_STEP_LEAD.match(p) and _MONEY_WHAT.search(p))


def drop_money_steps(steps: list) -> tuple[list, list]:
    """Steps that pay money, split out of the cure: a loss claimed separately
    is not part of curing the breach (round five: "making good the loss of INR
    41,20,000/-" sat in the cure while the next paragraph said payment does
    not cure it). A step written as one list of "-ing" actions is split
    first, so only the money part goes."""
    keep, gone = [], []
    for x in steps:
        parts = re.split(r",\s+(?:and\s+)?(?=[a-z]+ing\b)|\s+and\s+(?=[a-z]+ing\s+(?:the|a|an|all|any|your|its|"
                         r"their|such|this|that|these|those)\b)", x)
        if len(parts) > 1 and any(_money_step(p) for p in parts):
            mine = [p for p in parts if not _money_step(p)]
            gone += [p for p in parts if _money_step(p)]
            if mine:
                keep.append(", ".join(mine[:-1]) + (" and " if len(mine) > 1 else "") + mine[-1]
                            if len(mine) > 1 else mine[0])
        elif _money_step(x):
            gone.append(x)
        else:
            keep.append(x)
    return keep, gone


# "surveyor appointed 13.12.2026", "salvage and de-watering being carried out
# under survey": notes, not sentences (round five, force majeure).
_PP_FACT = (r"(?:appointed|engaged|deputed|lodged|filed|issued|informed|notified|intimated|submitted|sent|made|"
            r"arranged|initiated|commenced|started|completed|obtained|sought|applied|requested|placed|received|"
            r"deployed|mobili[sz]ed|alerted|instructed|approached|moved|shifted|transferred|diverted|promised|"
            r"offered|granted|allotted|allocated|scheduled|approved|sanctioned|booked|hired|procured|ordered|"
            r"dispatched|despatched|recorded|reported|conducted)")
_HAS_FINITE = re.compile(r"(?i)\b(?:is|are|was|were|has|have|had|will|shall|would|can|could|may|must|being|been|"
                         r"do|does|did)\b")


def verbless_to_sentence(x: str) -> str:
    raw = str(x or "")
    m_end = re.search(r"(\s*(?:;\s*(?:and|or)|[;.,]))?\s*$", raw)
    tail = (m_end.group(1) or "") if m_end else ""
    t = raw[:m_end.start()].strip() if m_end else raw.strip()
    if not t:
        return raw
    cap = t[:1].isupper()
    # "Estimate subject to the order being lifted": the "being" is the
    # order's, not the estimate's.
    m0 = re.match(r"(?i)^(?:the\s+)?(estimate|assessment|restoration|resumption)\s+(?:is\s+)?subject\s+to\b(.*)$", t)
    m = None if m0 else re.match(
        r"(?i)^(?:(an?|the)\s+)?((?:[a-z][\w'-]*\s+){0,4}?[a-z][\w'-]*)\s+being\s+(\w+(?:ed|en|t))\b(.*)$", t)
    if m0:
        out = f"the {m0.group(1).lower()} is subject to{m0.group(2)}"
    elif m and not _HAS_FINITE.search(m.group(2)):
        np_ = ((m.group(1) + " ") if m.group(1) else "") + m.group(2)
        many = bool(re.search(r"(?i)\band\b|(?<![suil'])s$", m.group(2)))
        out = f"{np_} {'are' if many else 'is'} being {m.group(3)}{m.group(4)}"
    else:
        m = re.match(r"(?i)^(?:(an?|the)\s+)?((?:[a-z][\w'-]*\s+){0,4}?[a-z][\w'-]*)\s+(" + _PP_FACT + r")\b"
                     r"(?:\s+(?:on\s+)?(\d{2}\.\d{2}\.\d{4}))?(.*)$", t)
        # "The Company informed all customers …", "Company diverted 600
        # tyres …": already sentences, with the Company doing it. A note
        # ("surveyor appointed by the insurer on …") has no object after the
        # verb (recheck).
        if m and (re.match(r"(?i)^(?:the\s+)?(?:company|we|ceat|it|they|our\b)", m.group(2))
                  or not re.match(r"(?i)^\s*(?:$|[,;:.(]|(?:on|by|to|for|under|with|at|in|from|and|as|vide|through|"
                                  r"via|until|till|since|before|after|during|within|against|over|upon)\b)",
                                  m.group(5))):
            return raw
        if not m or _HAS_FINITE.search(t):
            m2 = re.match(r"(?i)^(?:the\s+)?(estimate|assessment|restoration|resumption)\s+(?:is\s+)?subject\s+to\b(.*)$", t)
            if not m2:
                return raw
            out = f"the {m2.group(1).lower()} is subject to{m2.group(2)}"
        else:
            head = m.group(2)
            many = bool(re.search(r"(?i)\band\b|(?<![suil'])s$", head))
            art = m.group(1) or ("" if many else ("an" if re.match(r"(?i)[aeiou]", head) else "a"))
            if art and re.match(r"[A-Z][a-z]", head):
                head = head[:1].lower() + head[1:]          # "Surveyor appointed" -> "A surveyor was appointed"
            when = f" on {m.group(4)}" if m.group(4) else ""
            out = f"{(art + ' ') if art else ''}{head} {'were' if many else 'was'} {m.group(3)}{when}{m.group(5)}"
    out = re.sub(r"\s{2,}", " ", out).strip()
    out = (out[:1].upper() + out[1:]) if cap else (out[:1].lower() + out[1:])
    return out + tail


def _your(t: str) -> str:
    """The duty is the other side's: "at its own cost", "while in its
    possession" read "your" (round five: one branch fixed it, the other not)."""
    t = re.sub(r"(?i)\bat\s+(?:its|his|her|their)\s+own\s+(cost|costs|expense|risk)\b", r"at your own \1", t)
    return re.sub(r"\b(?:its|his|her|their)\s+(possession|custody|care|control)\b", r"your \1", t)


_CLAUSE_STOP = set("""the a an and or of to in on at by for with from any all its his her their your shall will must be
is are was were not no such said this that these those other each every under within whether which who whom as per
it during term agreement company ceat limited transporter dealer distributor agent buyer purchaser party parties you
hereby including include time times clause clauses upon into than then there where when being been have has had
also only same may can""".split())


def _stems(t: str) -> set:
    return {w[:5] for w in re.findall(r"[a-z][a-z-]{2,}", str(t or "").lower()) if w not in _CLAUSE_STOP}


def clause_for(text: str, index) -> str:
    """The clause of the attached agreement that carries a duty, by the words
    they share; "" unless one clause is a clear match."""
    want = _stems(text)
    if len(want) < 2 or not index:
        return ""
    scored = sorted(((len(want & _stems(body)), str(no)) for no, body in index if no), reverse=True)
    if not scored:
        return ""
    best, no = scored[0]
    second = scored[1][0] if len(scored) > 1 else 0
    return no if best >= max(3, round(0.35 * len(want))) and best > second else ""


_DUTY_TAG = re.compile(r"(?i)\s*\((?:under\s+|see\s+)?clause\s+(\d+(?:\.\d+)*(?:\([a-z0-9]{1,4}\))*)"
                       r"(?:\s+of\s+the\s+agreement)?\)\s*$")


def _duties(t: str) -> list:
    """[(not?, duty)] from the obligation: the agreement's "The Transporter
    shall …" sentences, or "you were required to …; to …; and not to …"."""
    t = strip_end(str(t or ""))
    # "The Transporter was required to hold …; to take out …; and not to …":
    # said of the other side by name, it did not match "you were required" and
    # all three duties went back under the cure clause (hosted check, 24.12.2026).
    if re.match(r"(?i)^(?:the|m/s)\b[^.;]{0,80}?\b(?:was|were|is|are)\s+(?:required|obliged|bound)\s+(?:not\s+)?to\b", t):
        t = house_you(t)[0]
    sents = sentences(contract_text(t))
    shall = [_SHALL_ANY.match(strip_end(x)) for x in sents]
    if shall and all(shall):
        return [(bool(m.group(1)), strip_end(_shall_rest(m.group(2)))) for m in shall]
    # "hold the goods in safe custody (Clause 3.1); insure the goods (Clause
    # 9.1); and not sub-contract … (Clause 11.1)": the form the reading step
    # asks for — no "to", but each duty carries its clause (recheck).
    bare = [x for x in re.split(r"(?i);\s*(?:and\s+)?", re.sub(r"(?i)^(?:you\s+were\s+(?:required|obliged|bound)\s+"
                                                                   r"|you\s+(?:shall|must)\s+)", "", t)) if x.strip()]
    if len(bare) >= 2 and all(_DUTY_TAG.search(strip_end(x)) for x in bare):
        out = []
        for x in bare:
            mm = re.match(r"(?i)^(not\s+)?(?:to\s+)?(.+)$", x.strip(), re.S)
            out.append((bool(mm.group(1)), strip_end(mm.group(2))))
        return out
    m = re.match(r"(?i)^(?:you\s+were\s+(?:required|obliged|bound)\s+|you\s+(?:shall|must)\s+)?(not\s+)?to\s+(.+)$",
                 t, re.S)
    if not m:
        return []
    body = (m.group(1) or "") + "to " + m.group(2)
    out = []
    for part in re.split(r"(?i);\s*(?:and\s+)?(?=(?:not\s+)?to\s+)", body):
        mm = re.match(r"(?i)^(not\s+)?to\s+(.+)$", part.strip(), re.S)
        if not mm:
            return []
        out.append((bool(mm.group(1)), strip_end(mm.group(2))))
    return out


def duty_map(case, raw=None) -> list:
    """[(not?, duty, clause)] for an obligation with two or more duties, each
    cited to its own clause — from a "(Clause N)" after the duty, or from the
    attached agreement (`_clauses`). [] unless every duty has a clause and
    they are not all one clause (round five: safe custody 3.1, insurance 9.1
    and sub-contracting 11.1 were all cited to the cure clause, 12.1)."""
    raw = (case or {}).get("obligation") if raw is None else raw
    f = fitted(case or {}, "obligation", raw)
    t = strip_end(clean(raw)) if not f else strip_end(f["text"])
    duties = _duties(t)
    if len(duties) < 2:
        return []
    idx = (case or {}).get("_clauses") or []
    out = []
    for neg, d in duties:
        tag = _DUTY_TAG.search(d)
        if tag:
            c, d = tag.group(1), strip_end(d[:tag.start()])
        else:
            c = clause_for(d, idx)
        out.append((neg, d, c))
    if not all(c for *_, c in out) or len({c for *_, c in out}) < 2:
        return []
    return out


def fit_obligation(raw, case, tpl: str | None) -> tuple[str, str]:
    """Breach para 3. `tpl` is the approved sentence with {{CLAUSE_NO}} already
    filled and {{OBLIGATION}} still open."""
    base = tpl or "In terms of Clause {{CLAUSE}} of the Agreement, you were obliged to {{OBLIGATION}}."
    lead = "you were obliged to {{OBLIGATION}}"
    f = fitted(case, "obligation", raw)
    t = strip_clause_suffix(strip_end(clean(raw))) if not f else strip_end(f["text"])
    if not t:
        return "", ""
    # Each duty under its own clause (round five).
    dm = duty_map(case, raw)
    if dm and lead in base:
        out, prev = [], None
        for i, (neg, d, c) in enumerate(dm):
            what = ("not " if neg else "") + "to " + _your(d)
            if c == prev:
                out[-1] = strip_end(out[-1]) + ", and " + what + "."
                continue
            where = f"Under Clause {c} of the Agreement" if i == 0 else f"Under Clause {c}"
            out.append(f"{where}, you were required {what}.")
            prev = c
        return " ".join(out), ""
    # "(Clause 9.1)" after every duty when the paragraph already says "In
    # terms of Clause 9.1": said twice. Tags naming different clauses stay.
    tags_ = re.findall(r"(?i)\((?:under\s+|see\s+)?clause\s+(\d+(?:\.\d+)*(?:\([a-z0-9]{1,4}\))*)"
                       r"(?:\s+of\s+the\s+agreement)?\)", t)
    if tags_ and len(set(tags_)) == 1 and re.search(
            r"(?<![\d.])" + re.escape(tags_[0]) + r"(?![\d(])", str((case or {}).get("clause_no") or "")):
        t = re.sub(r"(?i)\s*\((?:under\s+|see\s+)?clause\s+" + re.escape(tags_[0]) + r"(?:\s+of\s+the\s+agreement)?\)",
                   "", t)
    note = ""
    many = _duties(t)
    if len(many) >= 2 and not (case or {}).get("_clauses"):
        note = ("The obligation sets out several duties, all cited to the one clause. Check each duty is in that "
                "clause; with the agreement attached, each is cited to the clause that carries it.")
    mode = (f or {}).get("mode") or shape(t)
    # The clause as the agreement words it ("The Transporter shall collect …
    # The Transporter shall take out …"): the notice says what you were
    # required to do, one sentence per duty, "shall" gone. "your obligations
    # were as follows: you shall …" was a tester item (round four).
    sents = sentences(contract_text(t))
    shall = [_SHALL_ANY.match(strip_end(x)) for x in sents]
    if shall and all(shall) and lead in base:
        duties = [("not to " if m.group(1) else "to ") + _shall_rest(m.group(2)) for m in shall]
        body = base.replace(lead + ".", "you were required " + duties[0] + ".")
        for d in duties[1:]:
            body += " You were also required " + d + "."
        return _your(body), note
    # "you were required to hold …; to take out … at its own cost": already
    # the sentence — no "your obligations were as follows:" in front of it.
    # "The Transporter was required to …" is the same once it says "you"
    # (draft runs house_you on this paragraph afterwards anyway).
    you_ = house_you(t)[0]
    if re.match(r"(?i)^you\s+were\s+(?:required|obliged|bound)\s+(?:not\s+)?to\b", you_) and lead + "." in base:
        # "…; to insure …" as the last of a list reads "…; and to insure …"
        if not re.search(r"(?i);\s+(?:and|or)\s", you_):
            you_ = re.sub(r"(?i);\s+((?:not\s+)?to\s)(?!.*;\s+(?:not\s+)?to\s)", r"; and \1", you_)
        return base.replace(lead + ".", end_stop(_your(lower_first(you_)))), note
    if mode in ("verb", "inline"):
        return _your(base.replace("{{OBLIGATION}}", lower_first(t))), note
    if mode == "noun" and lead in base:
        return _your(base.replace(lead, "your obligations included " + lower_first(t))), note
    # whole sentences, a clause, or anything else: set them out after a colon
    if lead + "." in base:
        return _your(base.replace(lead + ".", "your obligations were as follows: " + end_stop(cap_first(t)))), note
    return _your(base.replace("{{OBLIGATION}}", lower_first(t))), note


_SHALL_ANY = re.compile(r"(?i)^(?:the\s+(?:dealer|distributor|noticee|transporter|carrier|agent|c\s*&\s*f\s+agent|"
                        r"carrying\s+and\s+forwarding\s+agent|buyer|purchaser|stockist|franchisee|contractor)|you)"
                        r"\s+shall\s+(not\s+)?(.+)$")


def _shall_rest(t: str) -> str:
    """"collect …, and shall hold …" -> "collect …, and to hold …"."""
    t = strip_end(t)
    t = re.sub(r"(?i),?\s+and\s+shall\s+not\s+", ", and not to ", t)
    t = re.sub(r"(?i)(,?)\s+and\s+shall\s+", r"\1 and to ", t)
    t = re.sub(r"(?i)\bat\s+(?:its|his|her|their)\s+own\s+(cost|costs|expense|risk)\b", r"at your own \1", t)
    return t


def fit_breach_facts(raw, case, tpl: str | None) -> tuple[str, str]:
    base = tpl or ("You are in breach of the said obligation, in that {{BREACH_FACTS}}. "
                   "Despite the Company's follow-ups, the breach subsists.")
    f = fitted(case, "breach_facts", raw)
    t = strip_end(clean(raw)) if not f else strip_end(f["text"])
    if not t:
        return "", ""
    if t.lower().startswith("that "):
        t = t[5:]
    # "lapsed on expiry on 31.10.2026" says the same thing twice
    t = re.sub(r"(?i)\blapsed\s+on\s+(?:its\s+)?expiry\s+on\s+(\d{2}\.\d{2}\.\d{4}|\d{4}-\d{2}-\d{2})",
               r"expired on \1 and was not renewed", t)
    t = same_date(t)
    mode = (f or {}).get("mode") or shape(t)
    # The facts already say "despite reminders…": a second "Despite the
    # Company's follow-ups" made the paragraph say it twice.
    # And with no follow-up on record, the notice must not assert one.
    followed = (re.search(r"(?i)\bremind\w*|\bfollow(?:ed)?[- ]?ups?\b|\bfollowed\s+up\b|\bcalled\s+upon\b|"
                          r"\b(?:requested|asked|written\s+to|wrote\s+to)\s+you\b|"
                          r"\b(?:our|the\s+Company's|CEAT's)\s+(?:letters?|e-?mails?|notices?)\b|"
                          r"\b(?:letters?|e-?mails?)\s+(?:dated\s+\S+\s+)?(?:sent\s+)?(?:to|addressed\s+to)\s+you\b", t)
                or str((case or {}).get("prior") or "").lower().startswith("y"))
    if re.search(r"(?i)\bdespite\b", t) or not followed:
        base = base.replace("Despite the Company's follow-ups, the breach subsists.", "The breach subsists.")
    # "a sum of INR 7,90,500 stands outstanding…" is already a sentence: "there
    # has been" in front of it printed "there has been a sum … stands outstanding".
    if mode == "noun" and re.search(r"(?i)\b(?:stands?|remains?|is|are|was|were|has|have|had|lies|lie)\b"
                                    r"\s+(?:still\s+)?(?:outstanding|unpaid|due|pending|not|been|lapsed|"
                                    r"overdue|in\s+arrears)", t):
        mode = "clause"
    if mode in ("clause", "inline"):
        return base.replace("{{BREACH_FACTS}}", lower_first(t)), ""
    if mode == "failure":
        return base.replace("{{BREACH_FACTS}}", "you have " + lower_first(t)), ""
    if mode == "noun":
        return base.replace("{{BREACH_FACTS}}", "there has been " + lower_first(t)), ""
    if ", in that {{BREACH_FACTS}}." in base:
        return base.replace(", in that {{BREACH_FACTS}}.", ". " + end_stop(cap_first(t))), ""
    return base.replace("{{BREACH_FACTS}}", lower_first(t)), ""


_RIGHT_WORDS = (
    (r"\btrade\s*marks?\b|\btrademarks?\b|\bmarks?\b", "trade marks"),
    (r"\btrade\s*name\b|\bbrand\s*name\b", "trade name"),
    (r"\bcopyright\b|\bartistic\s+work\b", "copyright"),
    (r"\bconfidential\b|\btrade\s+secret\b|\bcustomer\s+data\b", "confidential information"),
    (r"\bget-?up\b|\bpackaging\b|\btrade\s+dress\b", "get-up and packaging"),
    (r"\bdesign\b", "registered design"),
    (r"\bpatent\b", "patent"),
)


def right_short(raw) -> str:
    """A few words naming the right, for the subject line.

    The whole answer can run to a paragraph with registration numbers in it.
    "Cease and desist — unauthorised use of the Company's registered trade mark
    CEAT (No. 123456 in Class 12) and the trade name…" is not a subject line.
    """
    t = clean(raw)
    if not t:
        return ""
    found = []
    for rx, name in _RIGHT_WORDS:
        if re.search(rx, t, re.I) and name not in found:
            found.append(name)
    if not found:
        return "rights"
    if len(found) == 1:
        return found[0]
    return ", ".join(found[:-1]) + " and " + found[-1]


_CEASE_LEAD = re.compile(
    r"^(?:to\s+)?(?:immediately\s+)?(?:cease(?:\s+and\s+desist)?(?:\s+from)?|ceasing(?:\s+to|\s+all)?"
    r"|desist(?:\s+from)?|stop(?:ping)?|discontinue|refrain(?:\s+from)?|not\s+to)\s+", re.I)
# Followed by "of", these are nouns, not imperatives: "use of the marks" is
# already the act, and inflecting it gave "using of the marks".
_IMPERATIVE = re.compile(
    r"^(use|display|sell|offer|advertise|market|hold|represent|manufacture|import|export|"
    r"distribute|supply|reproduce|copy|disclose|retain|print|affix|apply)\b(?!\s+of\b)", re.I)


def as_cease(item: str) -> str:
    """One act, phrased so it reads after "cease and desist from".

    People write these three ways and all three used to break the sentence:
    "ceasing all use of the marks" gave "cease and desist from ceasing all use";
    "use of the marks" is already right; "display the signage" gave "cease and
    desist from display the signage". The lead supplies the verb, so the item
    must be the act itself, as a gerund.
    """
    t = strip_end(clean(item)).strip()
    if not t:
        return ""
    t = _CEASE_LEAD.sub("", t).strip()
    if not t:
        return ""
    m = _IMPERATIVE.match(t)
    if m:
        verb = m.group(1).lower()
        ger = {"use": "using", "hold": "holding", "sell": "selling", "offer": "offering",
               "apply": "applying", "copy": "copying", "print": "printing",
               "affix": "affixing", "retain": "retaining", "supply": "supplying",
               "import": "importing", "export": "exporting", "display": "displaying",
               "market": "marketing", "disclose": "disclosing", "distribute": "distributing",
               "advertise": "advertising", "reproduce": "reproducing",
               "represent": "representing", "manufacture": "manufacturing"}.get(verb)
        if ger:
            t = ger + t[m.end(1):]
    return lower_first(t)


# Acts the other side must PERFORM rather than stop: recalling stock,
# delivering up moulds, taking down listings. Listed under "cease and desist
# from" they read as nonsense ("cease and desist from recall all such goods").
_PERFORM_VERBS = (r"recall|deliver(?:\s+up)?|surrender|destroy|remove|take\s+down|withdraw|"
                  r"render|furnish|provide|pay|return|hand\s+over|delete|de-?list|"
                  r"publish|file|submit|confirm|give|issue")
# "disclose" is both: "disclose confidential information" must stop, "disclose
# in writing your suppliers" must be done.
_PERFORM = re.compile(rf"^(?:{_PERFORM_VERBS})\b|^disclose\s+(?:in\s+writing|on\s+affidavit|to\s+the\s+"
                      r"company|(?:the|your|all)\s+(?:names?|particulars|identit\w*|details|sources?|"
                      r"suppliers|buyers|customers))", re.I)
# Split only at a comma: "recall and withdraw from the market" is one act.
_ACT_SPLIT = re.compile(rf",\s*(?:and\s+)?(?=\b(?:{_PERFORM_VERBS}|disclose|cease|stop|desist|refrain)\b"
                        rf"(?!\s+of\b))", re.I)


def split_acts(items: list[str]) -> list[str]:
    """'cease selling X, recall all such goods, and deliver up the moulds' ->
    three acts. Only splits where a new verb starts an act, so 'manufacturing,
    selling or advertising' stays one."""
    out = []
    for it in items:
        parts = [strip_end(x.strip(" ,;")) for x in _ACT_SPLIT.split(clean(it))]
        out += [x for x in parts if x and not re.fullmatch(r"(?i)and|or", x)]
    return out


def is_perform(item: str) -> bool:
    t = _CEASE_LEAD.sub("", clean(item)).strip()
    return bool(_PERFORM.match(t)) and not _CEASE_LEAD.match(clean(item))


MARK_COLS = [("mark", "Trade mark"), ("no", "Registration No."), ("cls", "Class"), ("goods", "Goods / services"),
             ("applied", "Applied on"), ("valid", "Renewed / valid up to"), ("status", "Status")]
_MARK_NO = re.compile(r"(?i)[,(\s]*\b(?:(?:trade\s*mark\s+)?(?:reg(?:istration|n|d)?\.?|TM)\s*(?:no|number)\.?|registered\s+(?:under|vide)\s+"
                      r"(?:no|number)\.?|under\s+(?:no|number)\.?)\s*[:#-]?\s*(?P<no>\d{5,8})\b\)?")
_MARK_SPLIT = re.compile(r"\s*(?:;|\n)\s*(?:and\s+)?|,?\s+and\s+(?=(?:the\s+)?(?:CEAT|[\u201c\"]|word\b|device\b|logo\b)[^;,.]{0,50},?\s*(?:reg|TM\s+no))", re.I)


def registered_marks(raw) -> tuple[list[dict], str]:
    """([{mark, no, cls, …}], what else was said) from "CEAT word mark, Reg.
    No. 302411, Class 12, for tyres, …, applied on 14.02.1975, renewed up to
    13.02.2032, status Registered; …". ([], "") unless every registration was
    read whole: a mark that cannot be placed is not left out of a table."""
    # one mark per line, numbered or bulleted, is a list like any other
    t, was = "", False
    for ln in (x.strip() for x in str(raw or "").split("\n")):
        if not ln:
            continue
        has = bool(_MARK_NO.search(ln))
        if has:
            ln = strip_end(re.sub(r"^(?:\(?\d{1,2}[.)]\s+|\([a-z]\)\s*|[-\u2022*\u2013]\s+)", "", ln)) if "\n" in str(raw) else ln
        t += ("" if not t else " " if t.endswith((":", ".")) else "; " if has and was else ". ") + ln
        was = has
    t = house_dates(strip_end(clean(t)))
    if len(_MARK_NO.findall(t)) < 1:
        return [], ""
    sents = sentences(t)
    reg = [x for x in sents if _MARK_NO.search(x)]
    # "… are valid and subsisting" is the template's own next sentence
    after = " ".join(end_stop(cap_first(x)) for x in sents if not _MARK_NO.search(x)
                     and not re.match(r"(?i)^[^,;]{0,60}\b(?:are|is)\s+(?:all\s+)?valid(?:,|\s+and)\s+subsisting"
                                      r"(?:\s+and\s+enforceable)?\.?$", x.strip()))
    marks = []
    for x in reg:
        x = re.sub(r"(?i)^(?:the\s+company|ceat\s+limited|ceat(?=\s+(?:relies|is|owns|holds|has))|we|it)\s+(?:also\s+)?(?:relies\s+(?:up)?on|rely\s+(?:up)?on|"
                   r"owns?|holds?|has|have|is\s+(?:the\s+)?(?:registered\s+)?(?:proprietor|owner)\s+of(?:,?\s+and\s+exclusively\s+entitled\s+to,?)?)(?:\s*:)?\s+",
                   "", strip_end(x))
        x = re.sub(r"(?i)^(?:the\s+|its\s+)?(?:following\s+)?(?:registered\s+)?(?:trade\s*marks?|registrations?)\s*(?:,?\s*namely)?\s*:\s*", "", x)
        for seg in _MARK_SPLIT.split(x):
            seg = strip_end(seg.strip(" ,"))
            if not seg:
                continue
            hits = list(_MARK_NO.finditer(seg))
            if len(hits) != 1:
                return [], ""
            m = hits[0]
            mark = re.sub(r"(?i)^(?:and\s+)?the\s+|,\s*$", "", seg[:m.start()].strip(" ,(-\u2013\u2014:|")).strip()
            rest = seg[m.end():]
            if not mark or len(mark) > 80:
                return [], ""
            row = dict(mark=mark, no=m.group("no"))
            def take(rx, key):
                nonlocal rest
                mm = re.search(rx, rest)
                if mm:
                    row[key] = mm.group(1).strip(" ,")
                    rest = rest[:mm.start()] + "," + rest[mm.end():]
            D_ = r"(\d{2}\.\d{2}\.\d{4})"
            take(r"(?i)[,(]?\s*\b(?:in\s+)?class(?:es)?\s+(\d{1,2}(?:(?:\s*,\s*|\s+and\s+)\d{1,2}(?!\d|\.))*)\)?", "cls")
            take(r"(?i),?\s*\b(?:date\s+of\s+application|applied(?:\s+for)?|application\s+dated?|filed)\s*(?:on|:)?\s*" + D_, "applied")
            take(r"(?i),?\s*\b(?:renewed|valid|registered|subsisting)\s+(?:up\s*to|until|till|through)\s*:?\s*" + D_, "valid")
            take(r"(?i),?\s*\bstatus\s*:?\s*(?:is\s+)?([A-Za-z]+(?:\s+[a-z]+)?)", "status")
            left = re.sub(r"(?i)^[\s,]*(?:for|in\s+respect\s+of|covering|(?:goods|services)(?:\s*(?:/|and)\s*services)?\s*:)\s*", "", re.sub(r"(?:\s*,\s*)+", ", ", rest).strip(" ,()|-\u2013\u2014"))
            if re.search(r"\d{2}\.\d{2}\.\d{4}|\d{5,}", left) or len(left) > 160:
                return [], ""
            if left:
                row["goods"] = cap_first(left)
            marks.append(row)
    if any(re.search(r"(?i)\b(?:class|reg)\b", r_["mark"]) for r_ in marks):
        return [], ""
    return marks, contract_text(after) if after else ""


_APPOINTED = re.compile(r"(?i)^(?:(?:the\s+)?(?:dealership|dealing|relationship|distributorship|appointment|supply|parties['\u2019]?\s+dealings)\s+"
                        r"(?:(?:is|was|arose|arises|commenced|exists)\s+)?)(?:under|by|vide|pursuant\s+to|through|from)\s+(?P<agr>(?:the\s+|a\s+|an\s+)?"
                        r"[^;:.]{0,80}?\bAgreement\b[^;:]*?)\s*(?:[;:]|,\s*(?=(?:CEAT|the\s+Company)\b)|\.\s+(?=(?:CEAT|the\s+Company)\b))\s*(?:by\s+which\s+)?"
                        r"(?P<who>CEAT(?:\s+Limited)?|the\s+Company)\s+appointed\s+(?P<name>M/s\s+.+?|.+?)\s+as\s+(?P<role>an?\s+.+)$", re.S)


def appointment_sentence(raw) -> str:
    """"Dealership under the Dealership Agreement executed at Coimbatore on
    01.07.2019; CEAT Limited appointed M/s X as a non-exclusive dealer …" is a
    label and a sentence (found on the 24.12 recovery drafts): one sentence,
    which also gives the agreement the name the notice uses for it."""
    t = strip_end(clean(raw))
    m = _APPOINTED.match(house_dates(t))
    if not m:
        return raw
    agr = re.sub(r"(?i)^(?:the|an?)\s+", "", m.group("agr").strip(" ,"))
    agr = "the " + agr
    if not re.search(r"(?i)the\s+Agreement[\u201d\"]", agr):
        agr += " (\u201cthe Agreement\u201d)"
    return f"Under {agr}, the Company appointed you as {end_stop(m.group('role').strip())}"


def fit_right(raw, case, tpl: str | None) -> tuple[str, str]:
    """Cease and desist: 'The Company is the proprietor of and exclusively
    entitled to ___.'"""
    base = tpl or ("The Company is the proprietor of, and exclusively entitled to, "
                   "{{RIGHT_ASSERTED}}. The said rights are valid, subsisting and enforceable, and "
                   "the Company has not authorised you to use them in any manner.")
    f = fitted(case, "cnd_right", raw)
    t = contract_text(strip_end(clean(raw)) if not f else strip_end(f["text"]))
    if not t:
        return "", ""
    # Someone who writes the whole sentence should not get it twice.
    t = re.sub(r"(?i)^the\s+company\s+is\s+(?:the\s+)?(?:proprietor|owner)\s+of,?\s+"
               r"(?:and\s+exclusively\s+entitled\s+to,?\s+)?", "", t).strip()
    # "…the trade name CEAT, of which the Company is the registered proprietor"
    # after a lead that already says the Company is the proprietor said it twice.
    t = re.sub(r"(?i),?\s*(?:of|in)\s+which\s+the\s+company\s+is\s+(?:the\s+)?"
               r"(?:registered\s+)?(?:proprietor|owner|holder)\b[^,.]*", "", t).strip(" ,")
    # "The Company relies on the following registered trade marks: …" spliced
    # into the lead gave "exclusively entitled to the Company relies on the
    # following …" (final fix list, round four).
    # Whatever follows "relies on" is the right itself (round six: "exclusively
    # entitled to, the Company relies on the CEAT word mark …").
    t = re.sub(r"(?i)^(?:the\s+company|ceat(?:\s+limited)?|we)\s+(?:relies\s+(?:up)?on|rely\s+(?:up)?on|asserts?|claims?)\s+",
               "", t).strip()
    t = re.sub(r"(?i)^(?:the\s+company|ceat(?:\s+limited)?|we)\s+(?:owns|own|holds|hold|"
               r"has|have)\s+(?=the\s+following\b|(?:its\s+|the\s+)?registered\b)", "", t).strip()
    if re.match(r"(?i)the\s+following\b", t):
        return base.replace("{{RIGHT_ASSERTED}}", lower_first(strip_end(t))), ""
    mode = (f or {}).get("mode") or shape(t)
    if mode == "sentences":
        # Whole sentences stand on their own; the assurance that follows is the
        # part the template contributes.
        after = base.split("{{RIGHT_ASSERTED}}.", 1)
        trailer = after[1].strip() if len(after) > 1 else ""
        return end_stop(cap_first(t)) + (" " + trailer if trailer else ""), ""
    return base.replace("{{RIGHT_ASSERTED}}", lower_first(t)), ""


def fit_acts(raw, case, tpl: str | None) -> tuple[str, str]:
    """Cease and desist: 'The Company has learnt that ___.'"""
    base = tpl or "The Company has learnt that {{OFFENDING_ACTS}}."
    f = fitted(case, "cnd_acts", raw)
    t = contract_text(strip_end(clean(raw)) if not f else strip_end(f["text"]))
    if not t:
        return "", ""
    t = re.sub(r"(?i)^(?:the\s+company\s+has\s+(?:learnt|learned|come\s+to\s+know)\s+that\s+|"
               r"it\s+has\s+come\s+to\s+(?:the\s+Company's|our)\s+notice\s+that\s+)", "", t).strip()
    mode = (f or {}).get("mode") or shape(t)
    # A gerund is what people actually write here — "continuing to display CEAT
    # signage", "selling spurious tyres". shape() reads it as a noun phrase, and
    # "The Company has learnt that there is continuing to display…" is the result.
    if re.match(r"(?i)^(?:also\s+)?\w+ing\b", t):
        mode = "verb"
    if mode == "verb":
        return base.replace("{{OFFENDING_ACTS}}", "you are " + lower_first(t)), ""
    if mode == "noun":
        return base.replace("{{OFFENDING_ACTS}}", "there is " + lower_first(t)), ""
    if mode in ("clause", "inline", "failure"):
        return base.replace("{{OFFENDING_ACTS}}", lower_first(t)), ""
    lead = re.sub(r"\s+that$", "", base.split("{{OFFENDING_ACTS}}", 1)[0].strip())
    # "has learnt the following: At …" ran a colon into whole sentences
    return (lead + " as follows. " if lead else "") + end_stop(cap_first(field_visit(t))), ""


# "At M/s X, Ludhiana, observed during the field visit on 28.11.2026: the
# fascia board …" — a participle with no subject (round five).
_VISIT = re.compile(r"(?:(?<=^)|(?<=[.;]\s))At\s+(.{3,220}?),?\s+(?:as\s+)?observed\s+(?:during|at|on)\s+(?:the\s+|a\s+)?"
                    r"((?:field\s+|market\s+|site\s+|physical\s+)?(?:visit|inspection|verification|survey))"
                    r"\s+(?:on|dated)\s+(\d{2}\.\d{2}\.\d{4})\s*[:,\-\u2013\u2014]\s*")


def field_visit(t: str) -> str:
    def one(m):
        what = m.group(2).lower()
        what = what if re.match(r"(?:field|market|site|physical)\s", what) else what
        art = "an" if re.match(r"[aeiou]", what) else "a"
        place = m.group(1).strip().rstrip(",")
        return f"During {art} {what} to {place}{',' if ',' in place else ''} on {m.group(3)}, the following was observed: "
    return _VISIT.sub(one, str(t or ""))


def same_date(t: str) -> str:
    """A date said in one sentence and again at the start of the next: "At the
    same premises on 28.11.2026 … On 28.11.2026, …" reads "On the same date,"."""
    parts = sentences(t)
    if len(parts) < 2:
        return t
    out = [parts[0]]
    for prev, cur in zip(parts, parts[1:]):
        for d in set(re.findall(r"\b\d{2}\.\d{2}\.\d{4}\b", prev)):
            head, tail = cur[:90], cur[90:]
            head = re.sub(r"\b([Oo]n)\s+" + re.escape(d) + r"\b", r"\1 the same date", head, count=1)
            head = re.sub(r"\b(test\s+purchase|visit|inspection)\s+of\s+" + re.escape(d) + r"\b", r"\1", head,
                          count=1)
            tail = re.sub(r"\b(lying|stored|kept|held|found|present)(\s+at\s+[^.;]{0,60}?)\s+on\s+" + re.escape(d)
                          + r"\b", r"\1\2 on that date", tail, count=1)
            cur = head + tail
        # "a fire occurred at your Khurda transit godown … were lying at your
        # Khurda transit godown": the second is "the said godown"
        own = r"(?:your|the|its|the\s+[A-Z]\w+['\u2019]s)"
        for m in re.finditer(r"\b" + own + r"\s+((?:[A-Z][a-z]+\s+)?(?:transit\s+)?(godown|warehouse|depot|"
                             r"premises|shop|store|yard))\b", prev):
            cur = re.sub(r"\b" + own + r"\s+" + re.escape(m.group(1)) + r"\b", "the said " + m.group(2), cur,
                         count=1)
        out.append(cur)
    return " ".join(out)


def introduce_investigator(t: str) -> str:
    """"the investigator" with no investigator introduced: the first becomes
    "an investigator engaged by the Company"."""
    if re.search(r"(?i)\ban?\s+(?:\w+\s+)?investigator\b", t):
        return t
    return re.sub(r"\b([Tt])he\s+investigator\b",
                  lambda m: ("An" if m.group(1) == "T" else "an") + " investigator engaged by the Company",
                  t, count=1)


_LIMB_VERB = (r"(?:initiate|institute|commence|claim|recover|seek|file|take|proceed|pursue|invoke|lodge|forfeit|"
              r"withhold|adjust|encash|terminate|hold)")


def _one_proceedings(t: str) -> str:
    """"initiate appropriate legal proceedings for recovery of possession …,
    claim for the period …, and initiate appropriate proceedings before the
    competent courts at Coimbatore": one proceedings limb, with the forum in
    it, and "claim compensation for the period" (final fix list, round four)."""
    t = re.sub(r"(?i)\bclaim\s+for\s+the\s+period\b", "claim compensation for the period", t)
    parts = re.split(r",\s+(?:and\s+)?(?=" + _LIMB_VERB + r"\b)", t)
    proc = [i for i, p in enumerate(parts)
            if re.search(r"(?i)\b(?:initiate|institute|commence|file)\b[^,]*?\bproceedings\b", p)]
    if len(parts) < 3 or len(proc) < 2 or proc[-1] != len(parts) - 1:
        return t
    m = re.search(r"(?i)\bproceedings\s+(before\s+the\s+(?:competent\s+)?courts?\s+(?:at|of|in)\s+[A-Z][\w .-]*)$",
                  parts[-1].strip())
    if not m:
        return t
    first = parts[proc[0]]
    if not re.search(r"(?i)\bbefore\s+the\b", first):
        first = re.sub(r"(?i)\bproceedings\b", "proceedings " + m.group(1), first, count=1)
    parts[proc[0]] = first
    del parts[-1]
    if len(parts) == 1:
        return parts[0]
    return ", ".join(parts[:-1]) + ", and " + parts[-1]


def fit_consequences(raw, case, tpl: str | None) -> tuple[str, str]:
    base = tpl or ("Should you fail to cure the breach within the said period, the Company shall be "
                   "constrained to {{CONSEQUENCES}}, at your entire risk as to costs and consequences.")
    f = fitted(case, "consequences", raw)
    t = strip_end(clean(raw)) if not f else strip_end(f["text"])
    if not t:
        return "", ""
    # The next paragraph reserves the Company's rights; a second reservation
    # inside this one was a tester item.
    # "without prejudice to the Company's rights under the Equipment Loan
    # Agreement" said it a third time in the generic draft (round five).
    t = strip_end(re.sub(r"(?i),?\s*(?:and\s+)?without\s+prejudice\s+to\s+(?:and\s+reserving\s+)?(?:all\s+)?"
                         r"(?:(?:of\s+)?(?:its|the\s+Company['\u2019]s|CEAT['\u2019]s|our)\s+)?(?:other\s+)?"
                         r"rights(?:\s+and\s+remedies)?(?:\s+(?:under|in\s+terms\s+of)\s+(?:the\s+)?"
                         r"(?:said\s+)?[A-Z][\w\s]{0,60}?(?:Agreement|Act|law)|\s+(?:in|at)\s+law)?", "", t))
    # Every form below adds the risk clause itself. One typed at the end was
    # printed twice, and it hid the forum from _one_proceedings, so the two
    # "initiate … proceedings" limbs stayed (hosted e2e, 22.12.2026).
    t = strip_end(re.sub(r"(?i),?\s*(?:and\s+)?(?:entirely\s+)?at\s+(?:your|the\s+noticee[’']s|their)\s+"
                         r"(?:own\s+|entire\s+|sole\s+)?risk(?:\s+as\s+to\s+(?:the\s+)?costs?(?:\s+and\s+"
                         r"consequences?)?(?:\s+(?:arising\s+)?therefrom)?)?\s*\.?\s*$", "", t))
    # "take steps to take back possession of" becomes "initiate appropriate
    # legal proceedings for recovery of possession of" in the final pass; done
    # here first, so the merge below sees that limb too (hosted check after
    # deploy, 22.12.2026: the testers' typed answer kept two limbs)
    t = _one_proceedings(no_self_help(t))
    # "the period during which the Dealer has retained …": the notice says "you"
    t = house_you(t)[0]
    mode = (f or {}).get("mode") or shape(t)
    i = base.find(", at your entire risk")
    risk = base[i:] if i >= 0 else ", at your entire risk as to costs and consequences."
    if mode in ("verb", "inline"):
        return base.replace("{{CONSEQUENCES}}", lower_first(t)), ""
    if mode == "noun":
        return base.replace("{{CONSEQUENCES}}", "proceed with " + lower_first(t)), ""
    if mode == "conditional" and not multi_sentence(t):
        # the answer already states the condition — use it as the sentence
        return cap_first(t) + risk, ""
    s_ = sentences(t)
    if (len(s_) > 1 and re.match(r"(?i)(?:if|should|in\s+case|in\s+the\s+event)\b[^,]{8,160},\s*(?:then\s+)?(?:the\s+company|we|ceat"
                                 r"(?:\s+limited)?)\s+(?:will|shall|may)\b", s_[0])):
        # "If the demands are not complied with …, the Company will …": it was
        # printed after "Should you fail to comply …:", the condition twice
        # (generic, 29.12.2026)
        return cap_first(strip_end(s_[0])) + risk + " " + " ".join(end_stop(cap_first(x)) for x in s_[1:]), ""
    lead = base.split("{{CONSEQUENCES}}")[0] if "{{CONSEQUENCES}}" in base else \
        "Should you fail to cure the breach within the said period, the Company shall be constrained to "
    return (lead + "take the following action" + risk.rstrip(".") + ": " + end_stop(cap_first(t))), ""


def fit_inline(raw) -> str:
    """Generic: an answer that goes mid-sentence."""
    return lower_first(strip_end(clean(raw)))


# --------------------------------------------------------------------------
# model fitting (analysis time)
# --------------------------------------------------------------------------
FIT_SLOTS = {
    "s138": {
        "business": dict(
            gap="That you Noticee No. 1, <company>, are a company registered in India engaged in ___; "
                "and Noticee Nos. 2 and 3 … are its directors …",
            guide="Return mode 'inline': a noun phrase naming the line of business, e.g. 'the business "
                  "of purchase and sale of tyres, tubes and flaps'. If the answer also gives history "
                  "(appointed as dealer in a year, credit terms), put that history — as a phrase such "
                  "as 'an authorised dealer of the Company since 2021' — in 'extra', not in 'text'."),
        "background": dict(
            gap="A numbered paragraph that says how the dealing between CEAT and the noticee arose. "
                "Later paragraphs already set out the invoices and the cheque.",
            guide="Return mode 'paragraph': ONE paragraph beginning with 'That', about the relationship "
                  "only. Do not restate invoice numbers, cheque numbers or amounts — those have their "
                  "own paragraphs. If the answer contains nothing except those particulars, return "
                  "mode 'omit' with empty text."),
    },
    "recovery": {
        "relationship": dict(
            gap="Sentence(s) added after: 'That you Noticee No. 1 … are a company … and Noticee Nos. 2 "
                "and 3 … are its directors …' — describing how the dealing arose.",
            guide="Return mode 'sentences': one or two complete sentences, e.g. 'In the year 2021, "
                  "Noticee No. 1 was appointed as an authorised dealer of the Company …'."),
    },
    "breach": {
        "obligation": dict(
            gap="In terms of Clause <n> of the Agreement, you were obliged to ___.",
            guide="Return mode 'inline': a verb phrase beginning with a base-form verb (e.g. 'make "
                  "payment for all Products …'). Do not repeat the clause reference."),
        "breach_facts": dict(
            gap="You are in breach of the said obligation, in that ___. Despite the Company's "
                "follow-ups, the breach subsists.",
            guide="If the facts fit one clause, return mode 'inline' beginning with 'you'. If they need "
                  "several sentences or a list, return mode 'sentences' with complete sentences."),
        "consequences": dict(
            gap="Should you fail to cure the breach within the said period, the Company shall be "
                "constrained to ___, at your entire risk as to costs and consequences.",
            guide="Return mode 'inline': a verb phrase beginning with a base-form verb (e.g. "
                  "'terminate the Agreement for cause under Clause 19.1 and initiate …'). Do not repeat "
                  "the 'if you fail to cure' condition — the sentence already has it."),
    },
}

_FIT_PROMPT = """You are fitting one answer into one gap of a CEAT Limited legal notice.
The notice's surrounding wording is fixed and approved; only the gap changes.

THE GAP:
{gap}

HOW TO FILL IT:
{guide}

THE USER'S ANSWER (the only source of facts):
<<<
{raw}
>>>

ABSOLUTE RULES
- Use only facts in the answer. Keep every name, number, amount, date and clause exactly.
- Add nothing: no new facts, no statutory sections, no Acts, no dates, no amounts.
- Formal Indian legal English. Amounts as 'INR 2,84,000/-'. Dates as DD.MM.YYYY.
- No placeholders, no brackets asking for information.

Return ONLY JSON: {{"mode": "inline" | "sentences" | "paragraph" | "omit", "text": "...", "extra": "..."}}"""


def _nums_dates(t: str) -> tuple[set, set]:
    dates = set(find_dates(t))
    t2 = re.sub(r"\b\d{1,2}[.\-/]\d{1,2}[.\-/]\d{2,4}\b", " ", t)
    t2 = re.sub(r"\b\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]{3,9}\.?,?\s+\d{4}\b", " ", t2)
    nums = set()
    for x in re.findall(r"\d[\d,]*(?:\.\d+)?", t2):
        v = to_float(x)
        if v is not None:
            nums.add(round(v, 2))
    for d in dates:                        # a year or day restated on its own is fine
        y, m, dd = d.split("-")
        nums |= {float(int(y)), float(int(m)), float(int(dd))}
    return nums, dates


def faithful(source: str, out: str) -> tuple[bool, str]:
    """Does `out` contain only numbers/dates that `source` contains, and no
    statutory reference the source did not have?"""
    if "[●" in out or "{{" in out:
        return False, "it left a placeholder"
    sn, sd = _nums_dates(source)
    on, od = _nums_dates(out)
    extra_d = od - sd
    extra_n = {n for n in on - sn if n not in (1.0, 2.0, 3.0)}   # 'Noticee No. 1/2/3'
    if extra_d:
        return False, f"it introduced date(s) not in the answer: {', '.join(sorted(extra_d))}"
    if extra_n:
        return False, f"it introduced figure(s) not in the answer: {', '.join(fmt_amount(n) for n in sorted(extra_n))}"
    for word in ("Section", "Act", "Article", "Rule"):
        if re.search(rf"\b{word}\b", out) and not re.search(rf"\b{word}\b", source):
            return False, f"it cited a '{word}' the answer did not mention"
    if len(out) > 3 * len(source) + 300:
        return False, "it expanded the answer far beyond what was given"
    return True, ""


def llm_fit_case(kind: str, case: dict, chat=None) -> list[str]:
    """Ask the model to fit each free-text answer for this notice type. Results
    are stored on the case under '_fit'; returns notes for the review panel.
    `chat(messages) -> str` is injectable for tests."""
    slots = FIT_SLOTS.get(kind, {})
    if not slots:
        return []
    if chat is None:
        chat = _default_chat
    store = dict(case.get("_fit") or {})
    notes = []
    for slot, spec in slots.items():
        raw = clean(case.get(slot))
        if not raw:
            store.pop(slot, None)
            continue
        key = sha(raw)
        if store.get(slot, {}).get("src") == key:
            continue                                   # already fitted from this exact answer
        try:
            txt = chat([
                {"role": "system", "content": "You fit user answers into approved legal wording. "
                                              "You never add facts. You reply with JSON only."},
                {"role": "user", "content": _FIT_PROMPT.format(gap=spec["gap"], guide=spec["guide"],
                                                               raw=raw)},
            ])
            m = re.search(r"\{.*\}", txt or "", re.S)
            data = json.loads(m.group(0) if m else "{}")
        except Exception as e:                       # the deterministic fitter still runs
            notes.append(f"Wording fit for “{slot}”: model call failed ({type(e).__name__}); "
                         "the built-in fitter was used.")
            continue
        text = str(data.get("text") or "").strip()
        mode = str(data.get("mode") or "inline").strip().lower()
        extra = str(data.get("extra") or "").strip()
        ok, why = faithful(raw, text + " " + extra)
        if not ok:
            notes.append(f"Wording fit for “{slot}” was rejected because {why}; the built-in "
                         "fitter was used instead.")
            store.pop(slot, None)
            continue
        store[slot] = dict(src=key, mode=mode, text=text, extra=extra)
    case["_fit"] = store
    return notes


def _default_chat(messages) -> str:
    from .analyse import _chat, _client
    client, _ = _client()
    rsp = _chat(client, "text", temperature=0, response_format={"type": "json_object"},
                messages=messages, purpose="compose")
    return rsp.choices[0].message.content or "{}"


# --------------------------------------------------------------------------
# the read-through
# --------------------------------------------------------------------------
ADMIT_RX = re.compile(r"\b(?:not disputed|not in dispute|matter of record|we admit|is admitted|"
                      r"are admitted|do not dispute|does not dispute|is correct|are correct)\b", re.I)
_CAP_OK = (r"(?:CEAT|Company|Noticee|Noticees|Clause|Clauses|Agreement|Section|INR|Rs|M/s|Mr|Mrs|"
           r"Ms|Shri|Smt|Dr|Goods|Products|Said|Bharatiya|Negotiable|Consumer|Companies|Indian|"
           r"Tax|Invoice|Cheque|Technical|Original|Statement|Dealership|Supply|Cure|Your|You)")
_STRANDED = re.compile(r"\b(obliged to|constrained to|in that|engaged in|called upon to|"
                       r"required to|liable to)\s+(?!" + _CAP_OK + r"\b)([A-Z][a-z]+)")


def blanks(text: str) -> list[str]:
    return [b.strip() for b in re.findall(r"\[●\s*([^\]]*)\]", text or "")]


def lint(text: str) -> list[str]:
    """Drafting errors a reader would see. Warnings only — the lawyer decides."""
    out = []
    for m in _STRANDED.finditer(text):
        a, b = max(0, m.start() - 30), min(len(text), m.end() + 30)
        out.append(f"A sentence breaks mid-way — “…{text[a:b].strip()}…”. An answer seems to have "
                   f"been dropped into the sentence without fitting it.")
    for para_ in text.split("\n"):
        pt = para_.strip()
        if re.search(r"(?i)\s(?:of|the|a|an|to|in|for|with|by|that|which|whose|from)$", pt) and len(pt) > 30:
            out.append(f"A paragraph stops mid-sentence — “…{pt[-60:]}”. Words seem to have been lost.")
        if re.search(r"(?i)\b(?:found|was|were|is|are)\s+(?:inspection|report)\s+(?:report\s+)?no\b", pt):
            out.append(f"A finding is followed by a report reference instead of what was found — “{pt[:90]}…”.")
        if re.search(r"(?i)\b(?:the|these|those|such)\s+(?:\w+\s+)?(?:our|your|their)\s+records?\b", pt):
            out.append(f"Two determiners run together (“the … our records”) — “{pt[:90]}…”.")
    if re.search(r"INR\s*\d{1,3}(?:,\d{2,3})+", text):
        for m in re.finditer(r"(?<![\w/.-])(\d{5,})(?![\w/.-])", text):
            line_ = text[text.rfind("\n", 0, m.start()) + 1:(text.find("\n", m.end()) + 1 or len(text) + 1) - 1]
            if " | " in line_:
                continue          # a table cell: its column says what it is ("Cheque No." under "Amount (INR)")
            ctx = text[max(0, m.start() - 25):m.start()]
            if re.search(r"(?i)(?:no\.?|number|pin|code|ref|policy|account|a/c|cin|gstin|mobile|phone|tel)\W*$", ctx):
                continue
            # only a figure said as money: a cheque, order or reference number
            # in a list ("cheque nos. 772110 and 772120") is not a sum
            if not re.search(r"(?i)\b(?:amount|sum|value|valued|worth|outstanding|paid|payment|due|price|cost|"
                             r"total|loss|claim(?:ed)?|balance|rs|inr|rupees|for|of)\b[^.\d]{0,25}$", ctx):
                continue
            if re.search(r"(?i)\bnos?\.?\s+[\d\s,]*(?:and\s+)?$", ctx):
                continue
            if 1900 <= int(m.group(1)) <= 2100:
                continue
            if re.search(r"(?i)\b(?:tel|phone|mobile|fax|ph)\b|\+\d{1,3}\s", ctx):
                continue                                  # a telephone number
            if re.fullmatch(r"[1-9]\d{5}", m.group(1)) and re.search(r"(?:[–-]|[A-Z][a-z]+,?)\s*$", ctx):
                continue                                  # a PIN code: "Mumbai – 400030"
            out.append(f"A figure is written without grouping (“{m.group(1)}”) among figures written as INR "
                       "x,xx,xxx/-. Use one number format throughout.")
            break
    if re.search(r"[a-z)]\.\.(?!\.)", text):
        out.append("A doubled full stop (“..”) appears in the notice.")
    sents = [re.sub(r"\s+", " ", s).strip().lower()
             for s in re.split(r"(?<=[.!?])\s+(?=[A-Z])", text) if len(s.strip()) > 60]
    seen, dup = set(), set()
    for s in sents:
        if s in seen:
            dup.add(s)
        seen.add(s)
    for d in list(dup)[:3]:
        out.append(f"The same sentence appears twice: “{d[:90]}…”.")
    for p in text.split("\n"):
        if "deny the contents thereof" in p and ADMIT_RX.search(p):
            out.append("A paragraph says “we deny the contents thereof” and then admits part of the "
                       f"same point — “{p[:110]}…”.")
    return out


_REVIEW_PROMPT = """You are a senior Indian litigation lawyer proof-reading a DRAFT legal notice
issued by CEAT Limited before it is sent. Report problems; do NOT rewrite the notice.

Look only for:
1. contradictions inside the notice (one paragraph says X, another says not-X);
2. statements that conflict with the FACTS below (wrong party in a role, wrong amount, wrong date);
3. broken or ungrammatical sentences, pasted drafting notes, repeated content;
4. amounts or dates that do not agree between paragraphs, or a demand that does not match the facts;
5. anything in square brackets or otherwise left unfinished.

Do NOT comment on CEAT's standard approved wording (the WITHOUT PREJUDICE heading, the
Companies Act 1956 reference, the standard defence blocks) or on legal strategy.

FACTS HELD FOR THIS NOTICE:
{facts}

THE DRAFT:
<<<
{text}
>>>

Return ONLY JSON: {{"issues": [{{"severity": "high" | "medium" | "low", "where": "...", "problem": "..."}}]}}
Return {{"issues": []}} if you find nothing."""


def ai_review(kind: str, text: str, case: dict, chat=None) -> list[tuple[str, str]]:
    """The model reads the finished notice and lists problems (never rewrites)."""
    if chat is None:
        chat = _default_chat
    facts = {k: v for k, v in case.items()
             if not str(k).startswith("_") and v not in (None, "", [], {}, False)}
    try:
        txt = chat([
            {"role": "system", "content": "You review legal drafts for errors. JSON only."},
            {"role": "user", "content": _REVIEW_PROMPT.format(
                facts=json.dumps(facts, indent=1, default=str, ensure_ascii=False)[:12000],
                text=text[:24000])},
        ])
        m = re.search(r"\{.*\}", txt or "", re.S)
        data = json.loads(m.group(0) if m else "{}")
    except Exception as e:
        return [("warn", f"AI read-through could not run ({type(e).__name__}) — read the draft "
                         "yourself before sending.")]
    out = []
    for it in (data.get("issues") or [])[:10]:
        sev = {"high": "crit", "medium": "warn"}.get(str(it.get("severity") or "").lower(), "info")
        where = str(it.get("where") or "").strip()
        prob = str(it.get("problem") or "").strip()
        if prob:
            out.append((sev, "AI read-through" + (f" ({where})" if where else "") + f": {prob}"))
    return out

# --------------------------------------------------------------------------
# the contract notices (termination, renewal, force majeure, price)
#
# These four types were left on the old "paste the answer into the middle of
# the sentence" path, which produced "you were required to to register…",
# "The expected impact/duration is due to the flooding…" and "and to suspension
# of CEAT's delivery obligations…". Each slot now has a fitter that works out
# the shape of the answer and picks wording that reads correctly with it, and a
# multi-item answer becomes a lettered list instead of a wall of prose.
# --------------------------------------------------------------------------
BULLET = re.compile(r"^\s*(?:[-•*·–]|\(?[a-z]\)|\(?\d{1,2}[.)])\s+", re.I)


SELF_VERB = (r"(?=\s+(?:will|shall|is|was|are|were|has|have|had|proposes|intends|may|can|does|"
             r"did|would|could|remains|continues|expects))")


def house_self(t: str) -> str:
    """The notice calls itself "the Company". An answer that says "CEAT will…"
    or "CEAT's obligation" made the notice speak of itself in the third person
    in the middle of its own sentences."""
    t = re.sub(r"(?<![“\"'])\bCEAT Limited\b(?![”\"'])", "the Company", t)
    t = re.sub(r"(?<![“\"'])\bCEAT['’]s\b", "the Company's", t)
    t = re.sub(r"(?<![“\"'])\bCEAT\b" + SELF_VERB, "the Company", t)
    # a sentence that now opens "the Company" keeps its capital, or the next
    # split does not see where it starts (round six: two steps ran together)
    return re.sub(r"(?<=[a-z0-9)][.!?]\s)the Company\b", "The Company", t)


_ID_OPEN = re.compile(r"(?i)\b(?:nos?|ref|clauses?|cl|sr|art|dt|inv|po)\.?\s*$")


def rejoin_ids(items: list[str]) -> list[str]:
    """"… under December 2026 Schedule No" / "MCW/DS/2026/12" came back as two
    items (round six): a break after "No." is inside a reference, never the end
    of an item. Joined whatever did the splitting."""
    out: list[str] = []
    for it in items:
        if out and _ID_OPEN.search(out[-1]):
            nxt = re.sub(r"(?i)^and\s+", "", it.strip())
            if re.match(r"[A-Z0-9][\w/.\-]*\d", nxt):
                head = out[-1].rstrip()
                out[-1] = head + ("" if head.endswith(".") or re.search(r"(?i)clauses?$", head) else ".") + " " + nxt
                continue
        out.append(it)
    return out


def as_items(raw) -> list[str]:
    """A multi-item answer -> its items. Lines and bullets first, then
    semicolons, then sentences."""
    t = clean(raw)
    if not t:
        return []
    lines = [l for l in t.split("\n") if l.strip()]
    if len(lines) > 1:
        items = [BULLET.sub("", l) for l in lines]
    elif t.count(";") >= 1:
        items = t.split(";")
    else:
        items = sentences(t)
    items = rejoin_ids(items)
    out = [strip_end(i.strip()) for i in items]
    out = [i for i in out if i]
    if len(out) == 1:
        # one long line: "payment of …, removal of …, and return of …"
        commas = comma_items(out[0])
        if commas:
            return [strip_end(c) for c in commas]
    return out


def punctuate(items: list[str], last: str = ".") -> list[str]:
    """Legal list punctuation: semicolons, 'and' before the last, then `last` —
    a full stop when the list ends the sentence, a comma when a closing clause
    follows ("…; and (d) …, are each denied")."""
    if not items:
        return []
    out = []
    for i, it in enumerate(items):
        is_last = i == len(items) - 1
        end = last if is_last else ("; and" if i == len(items) - 2 else ";")
        out.append(strip_end(it) + end)
    return out


def _sub_or_inline(lead: str, items: list[str], joiner: str = " ") -> tuple[str, list[str]]:
    """One item reads inline; several become a lettered list under the lead."""
    if len(items) == 1:
        return strip_end(lead) + joiner + end_stop(items[0]), []
    return strip_end(lead) + ":", punctuate(items)


_SHALL = re.compile(r"(?i)^(?:the\s+(?:dealer|distributor|noticee)|you)\s+shall\s+(.+)$")


def fit_required_to(raw, case, clause_txt: str) -> tuple[str, list[str]]:
    """Termination: 'In terms of Clause X, you were required to ___.'"""
    f = fitted(case, "obligation", raw)
    t = strip_end(clean(raw)) if not f else strip_end(f["text"])
    if not t:
        return "", []
    was_to = bool(re.match(r"^to\s+", t, re.I))       # "to register …" is a verb phrase
    items = [re.sub(r"^to\s+", "", i, flags=re.I) for i in as_items(contract_text(t))]
    mode = "verb" if was_to else ((f or {}).get("mode") or shape(items[0] if len(items) == 1 else t))
    lead = f"In terms of Clause {clause_txt}, you were required to"
    # "The Dealer shall register …. The Dealer shall retain …" — the clause as
    # the agreement words it. The notice says what *you* were required to do.
    shall = [_SHALL.match(strip_end(x)) for x in sentences(t)]
    if shall and all(shall):
        return _sub_or_inline(lead, [lower_first(contract_text(m.group(1))) for m in shall])
    if mode in ("verb", "inline") or len(items) > 1:
        return _sub_or_inline(lead, [lower_first(i) for i in items])
    if mode == "noun":
        return _sub_or_inline(f"In terms of Clause {clause_txt}, your obligations included",
                              [lower_first(i) for i in items])
    return (f"In terms of Clause {clause_txt}, your obligations were as follows: "
            + end_stop(cap_first(contract_text(t)))), []


def fit_failed_as(raw, case) -> str:
    """Termination: 'You have failed to do so, as ___.'"""
    f = fitted(case, "facts", raw)
    t = contract_text(strip_end(clean(raw)) if not f else strip_end(f["text"]))
    if not t:
        return ""
    # Someone who types "You have failed to do so, in that …" should not get it
    # twice. The lead belongs to the template, not to the answer.
    return _failed_as(t, (f or {}).get("mode"))


# One category of a count, as people type it in the facts: "Duplicate claim —
# same serial already claimed: 4 claims, INR 73,100", or "in 4 claims, the
# serial number had been buffed".
_CAT_UNIT = r"(?:claims?|cases?|invoices?|instances?|items?|orders?|transactions?|tyres?)"
_CAT_AFTER = re.compile(r"^(?P<f>[^:\n]{3,200}?)\s*:\s*(?P<n>\d{1,4})\s+(?P<u>" + _CAT_UNIT
                        + r")\b\s*(?P<x>.*)$", re.I)
_CAT_BEFORE = re.compile(r"^(?:in\s+(?P<n1>\d{1,4})\s+(?P<u1>" + _CAT_UNIT + r")\s*[,:–—-]"
                         r"|(?P<n2>\d{1,4})\s+(?P<u2>" + _CAT_UNIT + r")\s*[:–—])\s*(?P<f>.+)$", re.I)
_CAT_AMT = re.compile(r"(?i)(?:INR|Rs\.?|₹)\s*\d[\d,]*(?:\.\d+)?(?:\s*/-)?")
# "…: 4 claims, INR 44,100 Duplicate claim — …: 4 claims, …" run together on one line
_CAT_RUN = re.compile(r"(?:(?<=\d)|(?<=/-))[.;]?\s+(?=[A-Z][^:\n]{3,200}?:\s*\d{1,4}\s+"
                      + _CAT_UNIT + r"\b)")
_CAT_BARE = re.compile(r"(?<![\w.,/])(?:\d{1,3}(?:,\d{2,3})+|\d{3,})(?:\.\d{1,2})?(?:\s*/-)?(?![\w.,%/])")
_CAT_SPILL = re.compile(r"(?:(?<=\d)|(?<=/-))\s+(?=[A-Z][a-z]*\b)")
_CAT_FILLER = re.compile(r"(?i)\b(?:credit(?:\s+notes?)?|passed|involving|amount(?:ing)?|"
                         r"totall?ing|value|worth|of|to|with|for)\b|[\s,;:()\-–—.]")


def _category(unit: str) -> dict | None:
    s = strip_end(unit.strip())
    m = _CAT_AFTER.match(s)
    if m:
        n, u, f, x = m.group("n"), m.group("u"), m.group("f"), m.group("x")
    else:
        m = _CAT_BEFORE.match(s)
        if not m:
            return None
        n = m.group("n1") or m.group("n2")
        u = m.group("u1") or m.group("u2")
        f, x = m.group("f"), ""
    f = strip_end(f).strip(" –—-")
    if not f or len(f.split()) > 40:
        return None
    amt = ""
    a = _CAT_AMT.search(x)
    if not a:
        # "4 claims, credit passed 44100" — a figure with no INR in front is
        # still the money when nothing but "credit passed" stands beside it
        b = _CAT_BARE.search(x)
        if b and not _CAT_FILLER.sub("", x[:b.start()] + x[b.end():]):
            a = b
    if a:
        v = to_float(a.group(0))
        amt = (f"INR {fmt_amount(v)}" + ("/-" if float(v).is_integer() else "")) if v else ""
        x = x[:a.start()] + x[a.end():]
    x = strip_end(x.strip(" ,;:–—-()"))
    if not _CAT_FILLER.sub("", x):
        x = ""
    u = u.lower()
    u = u if u.endswith("s") else u + "s"
    return dict(n=int(n), unit=u, finding=f, amt=amt, extra=x)


def split_findings(t: str) -> tuple[list[str], list[dict], list[str]]:
    """Facts that break a count down by category, one category a line, come
    apart into the facts before the breakdown, the categories, and the facts
    after it. Fewer than two categories means there is no breakdown."""
    units = []
    for line in str(t or "").split("\n"):
        for part in _CAT_RUN.sub("\n", line).split("\n"):
            for s in sentences(part):
                # "…: 3 claims, INR 27,200 All 19 claims were submitted …" — the
                # sentence after the last category, with no full stop between
                for m in _CAT_SPILL.finditer(s):
                    head = s[:m.start()]
                    if _CAT_AMT.search(head) and _category(head):
                        units.extend([head, s[m.end():]])
                        break
                else:
                    units.append(s)
    cats = [_category(u) for u in units]
    idx = [i for i, c in enumerate(cats) if c]
    if len(idx) < 2:
        return units, [], []
    intro = units[:idx[0]]
    rest = [u for i, u in enumerate(units) if i > idx[0] and not cats[i]]
    # "Category-wise findings:" — the list gets its own "In summary:"
    if intro and intro[-1].rstrip().endswith(":") and len(intro[-1].split()) <= 8:
        intro = intro[:-1]
    return intro, [cats[i] for i in idx], rest


def category_item(c: dict) -> str:
    """'in 4 claims (INR 44,100/-), the serial number had been buffed'."""
    n, u = c["n"], c["unit"]
    u = u[:-1] if n == 1 and u.endswith("s") else u
    head = f"in {n} {u}" + (f" ({c['amt']})" if c.get("amt") else "")
    body = lower_first(house_dates(house_self(house_you(c["finding"])[0])))
    if c.get("extra"):
        body += ", " + house_dates(house_self(house_you(c["extra"])[0]))
    return f"{head}, {body}"


def _failed_as(t: str, mode: str | None = None) -> str:
    t = re.sub(r"(?i)^you\s+have\s+failed\s+to\s+do\s+so\s*[,.:;]?\s*"
               r"(?:in\s+that|as|because|since)?\s*[,.:;]?\s*", "", t).strip()
    if not t:
        return ""
    mode = mode or shape(t)
    if mode in ("clause", "inline", "noun"):
        return f"You have failed to do so, as {lower_first(t)}."
    if mode == "failure":
        return f"You have failed to do so, in that you have {lower_first(t)}."
    return "You have failed to do so. " + end_stop(cap_first(t))


def fit_failed_as_parts(raw, case) -> dict:
    """Termination facts with a category breakdown in them — "Duplicate claim:
    4 claims, INR 73,100" a line — laid out as the approved notice has it: the
    facts, then "In summary:" and one point per category, then whatever the
    facts say after the breakdown as a paragraph of its own. Printed as one
    paragraph, the lines ran into each other and were cut in two mid-list.
    `items` is empty when the facts hold no breakdown."""
    f = fitted(case, "facts", raw)
    t = strip_end(clean(raw)) if not f else strip_end(f["text"])
    intro, cats, rest = split_findings(t)
    if not cats:
        return dict(lead=fit_failed_as(raw, case), items=[], rest="", unit="", n=0)
    lead = _failed_as(contract_text(strip_end(" ".join(intro)))) if intro else ""
    units = {c["unit"] for c in cats}
    return dict(lead=lead or "You have failed to do so.",
                items=[category_item(c) for c in cats],
                rest=end_stop(cap_first(contract_text(" ".join(rest)))) if rest else "",
                unit=units.pop() if len(units) == 1 else "",
                n=sum(c["n"] for c in cats))


# "inundation at the Company's Ambernath Plant following landfall of Cyclone
# Mithra occurred": the verb trailed eleven words of subject. A short head noun
# followed by where it happened takes the verb straight after it.
_EV_HEAD = re.compile(r"^((?:(?:an?|the)\s+)?(?:[a-z][\w-]*\s+){0,2}?[a-z][\w-]*)\s+"
                      r"((?:at|in|near|across|within|following|after|due\s+to|owing\s+to|caused\s+by)\s+\S.*)$")


def _occurred(ev: str, verb: str = "occurred") -> str:
    m = _EV_HEAD.match(ev)
    if (m and len(m.group(2).split()) >= 3
            and not re.search(r"\b(?:was|were|is|are|has|have|had|been|being)\b", m.group(1))):
        return f"{m.group(1)} {verb} {m.group(2)}"
    return f"{ev} {verb}"


def fit_event(raw, case, date_txt: str, clause_txt: str) -> str:
    """Force majeure: 'On/from DATE, ___ has occurred, being an event beyond …'"""
    f = fitted(case, "fm_event", raw)
    t = contract_text(strip_end(clean(raw)) if not f else strip_end(f["text"]))
    if not t:
        return ""
    # sentences() knows "Order No." is not a sentence end: a bare split on
    # every full stop printed "… Thane Order No has occurred …" and pushed the
    # order's number into the next sentence (final fix list, round four).
    # "at CEAT Limited, Ambernath Plant" -> "at the Company's Ambernath Plant"
    t = re.sub(r"\bthe Company,\s+(?=(?:[A-Z][\w-]+\s+){1,3}(?:Plant|Factory|Works|Depot|Unit|Warehouse)\b)", "the Company's ", t)
    parts = sentences(t)
    head, rest = strip_end(parts[0]), " ".join(parts[1:]).strip()
    # "… Cyclone Mithra on 12.12.2026, together with …": the date is already
    # the paragraph's opening words.
    if date_txt:
        head = re.sub(r",?\s+on\s+" + re.escape(date_txt) + r"(?=\s*(?:,|$|\s+(?:together|along)\b))", "", head)
    # One event "together with" an order is two events, the second following
    # the first: "This was followed by Order No. … of the District Collector".
    # ", and District Collector, Thane Order No. …" is the same pair (round six:
    # "inundation has occurred …, and … Order No. … , being an event").
    tw = re.split(r",?\s+(?:(?:together|along)\s+with|and|followed\s+by|as\s+well\s+as)\s+"
                  r"(?=(?:the\s+|an?\s+)?(?:[A-Z][\w.,]*\s+){0,4}"
                  r"(?:order|notification|direction|prohibitory|curfew|closure)\b)", head, maxsplit=1, flags=re.I)
    if len(tw) == 2 and shape(tw[0]) not in ("clause", "conditional"):
        first_, second_ = strip_end(tw[0]).strip(), strip_end(tw[1]).strip()
        second_ = re.sub(r"(?i)^(?:an?|the)\s+(?=order\s+no)", "", second_)
        second_ = re.sub(r"^(?:the\s+)?((?:District\s+)?(?:Collector|Magistrate|Commissioner)(?:,\s*[A-Z][a-z]+)?)\s+"
                         r"((?:Order|Notification)\s+No\.\s*\S+(?:\s+dated\s+[\d.]+)?)\s*,?\s*",
                         lambda m: m.group(2) + " of the " + m.group(1) + ", ", second_, flags=re.I)
        lead = (f"On {date_txt}, {_occurred(lower_first(first_))}. This was followed by {second_}. Each is an "
                f"event beyond the Company's reasonable control within the meaning of Clause {clause_txt}.")
        return (lead + (" " + end_stop(cap_first(rest)) if rest else "")).strip()
    evs = [strip_end(x).strip() for x in re.split(r"\s*;\s*(?:and\s+)?", head) if x.strip()]
    if len(evs) > 1 and all(shape(e) not in ("clause", "conditional") for e in evs):
        # "inundation following Cyclone Mithra; District Collector order … has
        # occurred": two events, one verb in the singular.
        # "District Collector, Thane order directing…" is an order of the Collector
        evs = [re.sub(r"(?i)^(?:the\s+)?((?:district\s+)?(?:collector|magistrate|commissioner)(?:,\s*[A-Z][a-z]+)?)"
                      r"\s+order\b", lambda m: "an order of the " + m.group(1), e) for e in evs]
        listed = ", ".join(lower_first(e) for e in evs[:-1]) + ", and " + lower_first(evs[-1])
        lead = (f"On {date_txt}, the following events occurred: {listed}. Each is an event beyond the "
                f"Company's reasonable control within the meaning of Clause {clause_txt}.")
        return (lead + (" " + end_stop(cap_first(rest)) if rest else "")).strip()
    lead = (f"On {date_txt}, {_occurred(lower_first(head), 'has occurred')}, being an event beyond the "
            f"Company's reasonable control within the meaning of Clause {clause_txt}.")
    if shape(head) in ("clause", "conditional") or first_word(head) in ("there", "it"):
        lead = (f"On {date_txt}, {lower_first(head)}. That event is beyond the Company's "
                f"reasonable control within the meaning of Clause {clause_txt}.")
    return (lead + (" " + end_stop(cap_first(rest)) if rest else "")).strip()


def fit_affected(raw, case, clause_ref: str = "") -> str:
    """Force majeure: 'the Company is prevented/delayed from performing ___.'"""
    f = fitted(case, "affected", raw)
    t = contract_text(strip_end(clean(raw)) if not f else strip_end(f["text"]))
    if not t:
        return ""
    lead = "As a direct consequence, the Company is prevented or delayed from performing"
    t = re.sub(r"^the Company's\b", "its", t)      # not "performing the Company's obligation"
    # "Its December delivery obligation of 2,400 tyres is affected" is a sentence
    # with its own verb: after "performing" it read "performing its … obligation
    # of 2,400 tyres is affected". It stands on its own, like a second sentence.
    own_verb = re.match(r"(?i)^(?:(?!\b(?:which|that|who|whose)\b)(?:[^,;]|(?<=\d),(?=\d))){0,140}?"
                        r"\b(?:is|are|was|were|"
                        r"has\s+been|have\s+been|stands?|remains?)\s+(?:\w+ly\s+)?(?:affected|prevented|"
                        r"delayed|suspended|disrupted|impacted|halted|stopped)\b", t)
    if multi_sentence(t) or own_verb:          # only genuinely separate sentences stand alone
        return (f"{lead} its obligations under the Agreement" + (f" at Clause {clause_ref}" if clause_ref else "")
                + ". " + end_stop(cap_first(t)))
    return f"{lead} {lower_first(t)}."


def fit_impact(raw, case) -> str:
    """Force majeure: 'The expected impact/duration is ___.'"""
    f = fitted(case, "impact", raw)
    t = contract_text(strip_end(clean(raw)) if not f else strip_end(f["text"]))
    if not t:
        return ""
    if multi_sentence(t):
        return end_stop(cap_first(t))
    # "production will remain suspended until…" is a clause, not a noun phrase:
    # it needs "is that", or the sentence reads "the duration is production will…"
    if re.search(r"^[\w\s,'’\-()]{0,80}?\b(?:will|shall|is|are|was|were|has|have|remains?|expects?)\b",
                 t, re.I):
        return f"The expected impact and duration is that {lower_first(t)}."
    return f"The expected impact and duration is {lower_first(t)}."


def fit_relief(raw, case, clause_txt: str) -> tuple[str, list[str]]:
    """Force majeure: '… calls upon you to treat the affected obligations as
    suspended …, and to ___.'"""
    f = fitted(case, "relief", raw)
    t = contract_text(strip_end(clean(raw)) if not f else strip_end(f["text"]))
    lead = (f"Accordingly, in terms of Clause {clause_txt}, the Company hereby invokes force majeure "
            "and calls upon you to treat the affected obligations as suspended for the duration of "
            "the event")
    if not t:
        return lead + ".", []
    items = as_items(t)
    if all(shape(i) in ("verb", "inline") for i in items) and len(items) <= 2:
        return strip_end(lead) + ", and to " + ", and to ".join(lower_first(i) for i in items) + ".", []
    # "calls upon you … to confirm the following: suspension of obligations…" asked
    # the buyer to agree to a legal consequence. The Company states it.
    if all(shape(i) not in ("verb",) for i in items):
        return (strip_end(lead) + ". In consequence, the Company records the following:",
                punctuate([lower_first(i) for i in items]))
    return (strip_end(lead) + ", and to confirm the following:",
            punctuate([lower_first(i) for i in items]))


_WD_OPEN = re.compile(r"^(?:(?:and|or)\s+)?(?:(?:upon|on|after|with\s+effect\s+from)\s+(?:the\s+)?"
                      r"(?:said\s+)?(?:termination|expiry)(?:\s+of\s+(?:the|this)\s+agreement)?\s*,?\s*)?",
                      re.I)
_WD_SUBJ = re.compile(r"^(?:(?:you|it|they|the\s+(?:dealer|distributor|agent|c\s*&\s*f\s+agent|carrying\s+and\s+"
                      r"forwarding\s+agent|noticee|stockist|transporter|consignee|franchisee)|dealer|distributor|"
                      r"agent)\s+)?(?:shall|must|will)\s+", re.I)
# "Clause 18.1(a): You shall hand over …" — the label kept the subject from
# being taken off, and the notice read "you are called upon to: you shall hand
# over". The label is set aside, the item fitted, and the label put back.
_WD_LABEL = re.compile(r"^\s*(?:clauses?|cl\.?)\s+[\d.]+(?:\s*\([a-z0-9]+\))*"
                       r"(?:\s*(?:and|,)\s*[\d.]+(?:\s*\([a-z0-9]+\))*)*\s*[:\-\u2013\u2014]\s+", re.I)
# "all goods of the Company then lying with it / with the Agent": the holder is
# the one addressed.
_WD_HOLDER = re.compile(r"(?i)\b(lying|remaining|held|kept|stored)\s+(with|by)\s+(?:it|him|them|the\s+(?:agent|dealer|"
                        r"distributor|noticee|stockist|transporter|consignee|c\s*&\s*f\s+agent|carrying\s+and\s+"
                        r"forwarding\s+agent))\b")
# Not something the other party is called upon to do: a right of the Company,
# or a thing that simply happens ("your access … shall stand revoked").
_WD_EFFECT = re.compile(r"^(?:the\s+)?company\b|\bshall\s+stand\s+(?:revoked|terminated|withdrawn|"
                        r"cancelled|suspended|forfeited)\b|^your\s+[\w\s’']{1,60}?\s+shall\b", re.I)


def _wind_item(item: str) -> tuple[str, bool]:
    """One wind-down line as it reads after "you are called upon to", and
    whether it is an effect of termination rather than an obligation. The
    agreement's own wording ("Upon termination, the Dealer shall …", "and the
    Dealer's access …", "shall not hold himself out …") did not fit the lead."""
    lab = _WD_LABEL.match(item)
    label = lab.group(0).strip() + " " if lab else ""
    t = item[lab.end():] if lab else item
    t = _WD_OPEN.sub("", t.strip())
    t = re.sub(r"(?i)^(?:the\s+)?dealer[’']s\b", "your", t)
    if _WD_EFFECT.search(t) and not _WD_SUBJ.match(t):
        return label + re.sub(r"(?i)^company\b", "the Company", t), True
    um_ = re.match(r"(?i)^((?:until|till|pending|during|up\s+to)\s+[^,;]{3,60}),\s*(?:the\s+(?:dealer|distributor|agent|noticee|"
                   r"transporter|buyer)|you)\s+shall\s+([^()]+?)(\s*\(clause\s.+)?$", t)
    if um_:
        t = f"{um_.group(2)} {lower_first(um_.group(1))}{um_.group(3) or ''}"
    t = _WD_SUBJ.sub("", t)
    t = re.sub(r"(?i)\b(?:its|his|her|their)\s+(obligations|duties|premises|possession|custody|liabilit(?:y|ies))\b", r"your \1", t)
    t = re.sub(r"(?i)^to\s+", "", t)
    t = re.sub(r"(?i)\bhimself/herself\b|\b(?:him|her)self\b|\bthemselves\b", "yourself", t)
    # "without prejudice to the Company's right to recover possession of the
    # equipment itself": that "itself" is the Company's (final fix list, round four)
    t = re.sub(r"(?i)\bitself\b", lambda m: m.group(0) if re.search(
        r"(?i)\bthe\s+company['\u2019]s\s+(?:rights?|entitlement|liberty|option)\s+to\b[^.;]*$", t[:m.start()])
        else "yourself", t)
    t = _WD_HOLDER.sub(lambda m: f"{m.group(1)} {m.group(2)} you", t)
    t = re.sub(r"(?i)\bat\s+(?:its|his|their)\s+own\s+(cost|costs|expense|risk)\b", r"at your own \1", t)
    # "Remove all signage … and shall cease to describe yourself …" after
    # "you are called upon to" (final fix list, round four)
    t = re.sub(r"(?i)\band\s+shall\s+(?!be\b)(?=[a-z])", "and ", t)
    # a period runs from receipt of the notice, not from its date
    t = re.sub(r"(?i)\b(days?|weeks?|months?)\s+(?:from\s+the\s+date\s+)?of\s+this\s+notice\b",
               r"\1 of receipt of this notice", t)
    return label + t, False


def effects_para(effects: list[str], event: str = "termination") -> str:
    """'Further, upon termination, your access … shall stand revoked.'"""
    es = [strip_end(e) for e in effects if strip_end(e)]
    if not es:
        return ""
    body = es[0] if len(es) == 1 else "; ".join(es[:-1]) + "; and " + es[-1]
    return f"Further, upon {event}, {lower_first(body)}."


# A second duty run onto the same line: "pay … (Clause 13.1(a)); refund to the
# Company the entire credit … (Clause 7.4)" — the hosted tier-1 reading. Split
# only where the semicolon opens a new duty, so "pay … within 15 days; failing
# which interest runs" stays one item.
_DUTY_SPLIT = re.compile(
    r";\s+(?=(?:and\s+)?(?:to\s+)?(?:pay|refund|remove|return|cease|deliver|hand\s+over|surrender|"
    r"submit|settle|transfer|stop|deposit|discontinue|destroy|furnish|provide|clear|remit|"
    r"withdraw|desist|take\s+down|notify|not)\b)", re.I)


def fit_called_upon(raw, case, slot: str, lead: str, lead_noun: str = "",
                    effects: list | None = None) -> tuple[str, list[str]]:
    """'Upon termination/expiry, you are called upon to ___.' — wind-down items.

    Items written as noun phrases ("removal of all signage") cannot follow
    "called upon to" — that produced "you are called upon to appropriation of
    the security deposit". A noun-phrase list gets a lead that fits it.

    Given an `effects` list, lines that are not the other party's to do (the
    Company's rights, access that stands revoked) are moved into it, for the
    caller to print as their own sentence."""
    f = fitted(case, slot, raw)
    t = contract_text(strip_end(clean(raw)) if not f else strip_end(f["text"]))
    if not t:
        return "", []
    items = []
    parts = [p for i in as_items(t) for p in _DUTY_SPLIT.split(i)]
    for i in parts:
        i = re.sub(r"^and\s+", "", strip_end(i.strip()), flags=re.I)
        txt, eff = _wind_item(re.sub(r"^to\s+", "", i, flags=re.I))
        if not txt:
            continue
        if eff and effects is not None:
            effects.append(txt)
        else:
            items.append(lower_first(txt))
    if not items:
        return "", []
    nouny = sum(1 for i in items if _LISTY.match(i) and not re.match(
        r"(?:pay|remove|return|cease|refund|deliver|hand|submit|settle|transfer|stop|deposit)\b",
        i, re.I))
    if lead_noun and items and nouny >= max(1, int(0.6 * len(items))):
        return _sub_or_inline(lead_noun, [cap_first(i) for i in items])
    return _sub_or_inline(lead, items)


def fit_terms(raw, case, lead: str) -> tuple[str, list[str]]:
    """Renewal: the revised terms, one per item."""
    f = fitted(case, "revised_terms", raw)
    t = contract_text(strip_end(clean(raw)) if not f else strip_end(f["text"]))
    if not t:
        return strip_end(lead) + ".", []
    items = as_items(t)
    if len(items) == 1:
        return strip_end(lead) + ": " + end_stop(lower_first(items[0])), []
    return strip_end(lead) + ":", punctuate([cap_first(i) for i in items])

# --------------------------------------------------------------------------
# structure: points and tables instead of a wall of prose
#
# An answer that lists things — invoices with amounts, wind-down steps,
# mitigation measures, demands — used to print as one long paragraph with line
# breaks inside it. Every notice type now lays those out as (a), (b), (c)
# points, or as a table with a total when each line carries an amount.
# --------------------------------------------------------------------------
_REF_RX = re.compile(r"(?:invoice|inv|bill|claim|credit note|cn|debit note|dn|order|po|ref|"
                     r"cheque|chq)\.?\s*(?:no\.?\s*)?[:#-]?\s*([A-Za-z0-9][A-Za-z0-9/\-_.]*\d"
                     r"[A-Za-z0-9/\-_.]*)", re.I)
_CODE_RX = re.compile(r"^[•\-*\s]*([A-Za-z0-9][A-Za-z0-9/\-_.]*\d[A-Za-z0-9/\-_.]*)\b")
_AMT_RX = re.compile(r"(?:INR|Rs\.?|\u20b9)\s*([\d,]+(?:\.\d{1,2})?)", re.I)


_SUMMARY_RX = re.compile(r"^\s*(?:the\s+)?(?:total|sub-?total|grand total|aggregate|in all|"
                         r"altogether)\b", re.I)


def _is_item(line: str) -> bool:
    if _SUMMARY_RX.match(line):
        return False                      # a total line closes a list, it is not in it
    if BULLET.match(line):
        return True
    # an unbulleted line counts only if it names something AND carries a figure
    return bool(_AMT_RX.search(line) and (_REF_RX.search(line) or _CODE_RX.match(line)))


_REF_CLAUSE = re.compile(
    r"(?:,\s*)?(?:in\s+respect\s+of|against|namely|viz\.?|comprising|being|i\.e\.?|"
    r"consisting\s+of|particulars\s+of\s+which\s+are)?\s*"
    r"(?:invoice|inv|bill|claim|credit note|cn|debit note|dn|cheque|chq)"
    r"(?:\s*nos?\.?)?[\s:#-]*"
    r"[A-Za-z0-9][A-Za-z0-9/\-_.]*\d[A-Za-z0-9/\-_.]*"
    r"(?:\s+dated\s+[\d./-]{6,12})?"
    r"(?:\s+(?:for|of|amounting\s+to)\s+(?:INR|Rs\.?|₹)\s*[\d,]+(?:\.\d{1,2})?/?-?"
    r"(?:\s*\((?:Rupees|Rs)[^)]*\))?)?", re.I)


def cross_reference(sentence: str, where: str = "the Schedule below") -> str:
    """One sentence with its enumeration replaced by a pointer to the table.

    "You have failed to do so. The audit found that Invoice A dated D for INR X
    and Invoice B dated E for INR Y were wrongly credited." becomes "... that
    the credits set out in the Schedule below were wrongly credited." The
    sentence keeps its meaning and its verb; only the list of references goes,
    because the table underneath already carries every one of them.
    """
    s = str(sentence or "")
    hits = list(_REF_CLAUSE.finditer(s))
    hits = [m for m in hits if _REF_RX.search(m.group(0))]
    if len(hits) < 2:
        return s
    first, last = hits[0], hits[-1]
    # Any "and"/"," sitting between the first and last reference goes with them.
    head = s[:first.start()].rstrip(" ,;")
    tail = s[last.end():].lstrip()
    tail = re.sub(r"^(?:\s*(?:and|,|;)\s*)+", " ", tail)
    noun = "the amounts set out in " + where
    if re.search(r"\b(?:invoices?|bills?)\b", first.group(0), re.I):
        noun = "the invoices set out in " + where
    elif re.search(r"\b(?:cheques?|chq)\b", first.group(0), re.I):
        noun = "the cheques set out in " + where
    elif re.search(r"\b(?:claims?|credit note|cn)\b", first.group(0), re.I):
        noun = "the claims set out in " + where
    if not head:
        # The pointer now opens the sentence, so it carries the capital the
        # enumeration used to. Without this the paragraph read "…credit terms.
        # the invoices set out in the table below remain unpaid."
        noun = noun[:1].upper() + noun[1:]
    out = (head + (" " if head else "") + noun + (" " + tail if tail.strip() else "")).strip()
    out = re.sub(r"\s{2,}", " ", out)
    out = re.sub(r"\s+([,.;])", r"\1", out)
    if not out.endswith((".", ":", ";")):
        out += "."
    return out


def money_sentence_items(text: str) -> list[str]:
    """Three invoices inside one sentence, separated by semicolons or full
    stops, are still a list. "Invoice No. X dated D for INR A…; Invoice No. Y…"
    printed as prose because the splitter only looked at line breaks."""
    t = str(text or "").strip()
    if "\n" in t:
        return []
    chunks = []
    for part in re.split(r";\s*", t):
        # sentences() knows "Invoice No." is not a sentence end
        chunks += [c.strip(" ;") for c in sentences(part) if c.strip(" ;")]
    hits = [c for c in chunks if _AMT_RX.search(c) and _REF_RX.search(c)]
    return hits if len(hits) >= 2 else []


def layout(text: str) -> dict:
    """Split a block of text into a lead sentence, its list items and any
    closing sentence — and, when the items carry amounts, a table."""
    lines = [l.strip() for l in str(text or "").split("\n") if l.strip()]
    flags = [_is_item(l) for l in lines]
    if sum(flags) < 2:
        # the items may be inside one sentence rather than on their own lines
        inline = money_sentence_items(" ".join(lines))
        if inline:
            whole = " ".join(lines)
            first = whole.find(inline[0])
            last = whole.find(inline[-1]) + len(inline[-1])
            return dict(lead=whole[:first].strip(" ;,"), items=inline,
                        tail=whole[last:].strip(" ;,"), table=money_table(inline))
        return dict(lead=" ".join(lines), items=[], tail="", table=None)
    first, last = flags.index(True), len(flags) - 1 - flags[::-1].index(True)
    items = [BULLET.sub("", l).strip() for l in lines[first:last + 1] if l.strip()]
    return dict(lead=" ".join(lines[:first]).strip(), items=items,
                tail=" ".join(lines[last + 1:]).strip(), table=money_table(items))


def money_table(items: list[str]) -> dict | None:
    """Reference / date / amount rows, with a total, when the items are money
    lines. 'Invoice CEAT/PN/2026/0451 dated 18.05.2026, outstanding INR 2,84,000'
    belongs in a table, not in the middle of a sentence."""
    rows, total = [], 0.0
    for it in items:
        am = _AMT_RX.search(it)
        if not am:
            return None
        val = to_float(am.group(1))
        ref_m = _REF_RX.search(it) or _CODE_RX.match(it)
        if not ref_m:
            return None
        ds = find_dates(it)
        due = ""
        dm = re.search(r"(?:due|fell due|payable)\s+(?:on\s+)?([\d./-]{6,12})", it, re.I)
        if dm and find_dates(dm.group(1)):
            due = ".".join(reversed(find_dates(dm.group(1))[0].split("-")))
        rows.append([ref_m.group(1).rstrip(".,;"),
                     ".".join(reversed(ds[0].split("-"))) if ds else "\u2014",
                     due or "\u2014",
                     fmt_amount(val) if val is not None else "\u2014"])
        total += val or 0
    if len(rows) < 2:
        return None
    rows.append(["Total", "", "", fmt_amount(total)])
    head = ["Invoice / reference", "Date", "Due date", "Amount (INR)"]
    if all(r[2] in ("—", "") for r in rows):
        # No line gave a due date: a column of dashes says nothing and reads as
        # a gap in the particulars, so it is left out.
        head = [h for i, h in enumerate(head) if i != 2]
        rows = [[c for i, c in enumerate(r) if i != 2] for r in rows]
    # "derived" marks a table built by reading amounts out of prose, as opposed
    # to one the user typed into a grid. When both carry the same invoices, the
    # typed one is the one to keep — it has the columns the user chose to fill.
    return dict(head=head, rows=rows, src="derived")

# --------------------------------------------------------------------------
# long prose -> paragraphs and points
#
# People paste a whole briefing note into one answer box. Before this, that
# printed as a single 430-word paragraph with twelve sentences in it, and a
# comma-separated list of wind-down obligations printed as one 146-word
# sentence. A notice puts one point in one paragraph.
# --------------------------------------------------------------------------
_LISTY = re.compile(r"^(?:payment|removal|return|revocation|cessation|delivery|refund|supply|"
                    r"appropriation|recovery|demand|surrender|handover|hand-over|deposit|"
                    r"submission|settlement|transfer|discontinuance|\w+(?:tion|sion|ment|ance|ence|"
                    r"ure|ing))\b", re.I)
_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z(\u201c])")
# "Report No. TS/WCA/..." and "Mr. Reddy" are not sentence ends
_ABBREV = re.compile(r"(?:\b|\W)(?:No|Nos|Mr|Mrs|Ms|Dr|Shri|Smt|Ltd|Pvt|Co|Corp|Inc|Rs|INR|Sr|Jr|"
                     r"vs|viz|etc|i\.e|e\.g|p\.a|a\.m|p\.m|w\.e\.f|u/s|Cl|Sec|Art|Ref|Dt|Regn|"
                     r"Reg|St|Rd|Addl|Distt|Dist|Opp|Nr|Extn|Estt|Bldg|Tal|Teh|Govt|Dept|Engg|Mfg|Bros|Asst|Dy|"
                     r"Prof|Capt|Hon|Approx|Ind)\.$", re.I)
# "A. K. Pathak", "G. S. Road": an initial, not the end of "Part A."
_INITIAL = re.compile(r"(?<![\w.])(?<!Part )(?<!Annexure )(?<!Schedule )(?<!Class )(?<!Category )(?<!Block )(?<!Appendix )"
                      r"(?:[A-Z]\.\s*)*[A-Z]\.$")


def sentences(t: str) -> list[str]:
    out = []
    for piece in _SENT_SPLIT.split(str(t or "").strip()):
        piece = piece.strip()
        if not piece:
            continue
        if out and (_ABBREV.search(out[-1]) or _INITIAL.search(out[-1])):
            out[-1] += " " + piece          # the split was after an abbreviation
        else:
            out.append(piece)
    return out


def comma_items(t: str) -> list[str]:
    """A run of obligations separated by commas — "payment of …, removal of …,
    cessation of …, and return of …" — as separate items. Commas inside
    amounts (2,24,400) never split."""
    raw_parts = [p.strip() for p in re.split(r";\s*|,\s*(?!\d{2,3}\b)", t) if p.strip()]
    raw_parts = [re.sub(r"^and\s+", "", p, flags=re.I) for p in raw_parts]
    if len(raw_parts) < 3:
        return []
    # Only a fragment that starts like a new obligation opens a new item;
    # anything else belongs to the one before it ("removal of all signage,
    # fascia and display material" is one obligation, not two).
    parts = []
    for p in raw_parts:
        if parts and not (_LISTY.match(p) and len(p) > 12):
            parts[-1] += ", " + p
        else:
            parts.append(p)
    if len(parts) < 3:
        return []
    listy = sum(1 for p in parts if _LISTY.match(p) and len(p) > 12)
    if listy < max(3, int(0.6 * len(parts))):
        return []
    return parts


def split_paragraph(text: str, max_words: int = 110) -> list[str]:
    """One long block -> several paragraphs, broken at sentence ends. Anything
    shorter than `max_words` is left exactly as it is."""
    t = str(text or "").strip()
    if len(t.split()) <= max_words:
        return [t]
    out, cur = [], []
    for sent in sentences(t):
        cur.append(sent)
        if len(" ".join(cur).split()) >= max_words * 0.55:
            out.append(" ".join(cur))
            cur = []
    if cur:
        if out and len(" ".join(cur).split()) < 12:      # a stray tail rejoins
            out[-1] += " " + " ".join(cur)
        else:
            out.append(" ".join(cur))
    return out or [t]


# "the dealer board", "the Dealer Agreement": there "dealer" names a thing, not
# the noticee, and "hand over you board" is what a swap would leave.
_AS_MODIFIER = (r"board|boards|code|agreement|network|signage|sign|signboard|premises|portal|account|"
                r"ledger|outlet|showroom|margin|incentive|scheme|name|display|certificate|appointment|"
                r"territory|business|deposit|meet|conference|counter|stock|price|discount|channel|points?|"
                r"dashboard|app|id|login|master|card|kit|branding|materials?|invoices?|ship|price list")
_THIRD = re.compile(r"(?i:\bthe\s+(dealer|distributor|noticee|dealership concern|transporter|"
                    r"c\s*&\s*f agent|carrying and forwarding agent|agent))\b"
                    r"(?!\s+(?:[A-Z][a-z]|(?i:" + _AS_MODIFIER + r")\b))")
_THIRD_POSS = re.compile(r"\bthe\s+(Dealer|Distributor|Noticee|Transporter|Agent)['\u2019]s\b", re.I)


# After "from / to / by / with …" the swapped "you" is an object: "the money
# outstanding from the dealer is nil" is not "from you are nil".
_YOU_OBJECT = re.compile(r"(?i)\b(?:from|to|by|with|of|for|against|upon|on|towards|than|between|about|"
                         r"under|unto|beside|before|after|due\s+from)\s+$")
_YOU_IRREG = {"was": "were", "has": "have", "is": "are", "does": "do", "wasn't": "weren't",
              "hasn't": "haven't", "isn't": "aren't", "doesn't": "don't"}
# Third-person verbs an internal note uses of the dealer ("the Dealer holds the
# equipment as a bailee"): after "you" they take the plain form.
_YOU_VERBS = ("holds keeps remains agrees undertakes owes continues retains fails refuses claims states "
              "says needs requires uses sells stocks operates carries possesses maintains acknowledges "
              "admits denies contends alleges wants seeks replies receives acts deals runs trades conducts "
              "manages owns occupies controls purchases buys supplies sends informs promises intends "
              "insists delays defaults neglects ignores avoids displays represents describes holds "
              "continues stands lies knows understands accepts disputes").split()
_PERSON_ELSE = re.compile(r"\b(?:Mr|Mrs|Ms|Miss|Shri|Smt|Sri|Dr|Kumari)\.?\s+[A-Z]|"
                          r"(?i:\bthe\s+(?:manager|owner|proprietor|partner|director|son|"
                          r"daughter|brother|wife|husband|father|employee|staff|salesman|accountant|driver|"
                          r"investigator|officer|engineer|executive|representative|agent'?s\s+\w+)\b)")


def _you_base(verb: str) -> str:
    v = verb.lower()
    if v in _YOU_IRREG:
        out = _YOU_IRREG[v]
    elif v.endswith("ies"):
        out = v[:-3] + "y"
    elif v.endswith(("sses", "shes", "ches", "xes")):
        out = v[:-2]
    else:
        out = v[:-1]
    return out[0].upper() + out[1:] if verb[0].isupper() else out


def _you_agree(t: str) -> str:
    """Verb agreement after "you" — only where "you" is the subject."""
    verbs = "|".join(sorted(set(list(_YOU_IRREG) + _YOU_VERBS), key=len, reverse=True))

    def fix(m):
        if _YOU_OBJECT.search(t[:m.start()]):
            return m.group(0)
        return m.group(1) + " " + _you_base(m.group(2))
    return re.sub(r"\b([Yy]ou)\s+(" + verbs.replace("'", "['\u2019]") + r")\b", fix, t, flags=re.I)


def _carry_pronouns(sent: str) -> str:
    """In a sentence whose subject became "you", the "he"/"his" that pointed
    back to it does too: "You replied … that he would attend" read as if
    somebody else would. Not when the sentence names another person."""
    if _PERSON_ELSE.search(sent):
        return sent
    out = re.sub(r"\b(?:he|she)\b", "you", sent)
    out = re.sub(r"\b(?:He|She)\b", "You", out)
    out = re.sub(r"(?i)\b(?:himself|herself)\b", "yourself", out)
    out = re.sub(r"\bhis\b", "your", out)
    out = re.sub(r"\bHis\b", "Your", out)
    out = re.sub(r"\bhim\b", "you", out)
    # "her" before a noun is possessive, otherwise an object
    out = re.sub(r"\bher\b(?=\s+[a-z])", "your", out)
    out = re.sub(r"\bher\b", "you", out)
    return out


def house_you(t: str) -> tuple[str, bool]:
    """The notice addresses the other side as "you". An answer copied from an
    internal note says "the Dealer was required…", which reads as if the notice
    were about somebody else.

    Round three: verbs agree only where "you" is the subject ("the money
    outstanding from you is nil", not "are nil"); "You holds" became "You hold";
    and "the dealer replied that he would attend" no longer leaves the "he"."""
    t = str(t or "")
    parts = re.split(r"((?<=[.!?])\s+(?=[A-Z(\u201c\"])|\n)", t)
    changed = False
    out_parts = []
    for p in parts:
        if not p or re.fullmatch(r"\s+|\n", p):
            out_parts.append(p)
            continue
        q = _THIRD_POSS.sub("your", p)
        q = _THIRD.sub("you", q)
        if q != p:
            changed = True
            q = _carry_pronouns(q)
            q = _you_agree(q)
            q = re.sub(r"^(\s*)you(r?)\b", lambda m: m.group(1) + "You" + m.group(2), q)
            q = re.sub(r"\b(you\b[^.;]{0,160}?)\bat (?:its|his|her) own (cost|costs|expense|risk)\b",
                       r"\1at your own \2", q, flags=re.I)
            q = re.sub(r"\b(you\b[^.;]{0,200}?)\b(in|into|from|under)\s+(?:its|his|her)\s+"
                       r"(possession|custody|care|control)\b", r"\1\2 your \3", q, flags=re.I)
        out_parts.append(q)
    if not changed:
        return t, False
    return "".join(out_parts), True


def polish(t: str, sentence: bool = True) -> str:
    """Small grammar and punctuation faults a reader would notice.

    A double space, a missing capital after a full stop, a space before a comma,
    a paragraph that stops without a full stop. None of them change meaning;
    all of them make a notice look unchecked.
    """
    t = re.sub(r"[ \t]{2,}", " ", str(t or "")).strip()
    if not t:
        return t
    t = re.sub(r"\s+([,;:.!?])", r"\1", t)                  # no space before punctuation
    t = re.sub(r"([,;:])(?=[^\s\d])", r"\1 ", t)             # a space after one
    t = re.sub(r"\(\s+", "(", t)
    t = re.sub(r"\s+\)", ")", t)
    t = re.sub(r"\.{2,}", ".", t)
    # a capital after a sentence end, except after an abbreviation
    def cap(m):
        before = (t[:m.start()] + m.group(1)).strip()[-8:]      # keep the stop itself
        return m.group(0) if _ABBREV.search(before) else m.group(1) + " " + m.group(2).upper()
    t = re.sub(r"([.!?])\s+([a-z])", cap, t)
    if not sentence:
        return t          # a list item or a continuation clause: leave both ends alone
    t = cap_first(t)
    # every paragraph ends with a stop, unless it introduces a list or a table
    if t[-1] not in ".:!?;,\u201d)":
        t += "."
    return t


# --------------------------------------------------------------------------
# The finishing pass (final fix list, round four)
#
# Run last, over every paragraph and list item of a built notice. Each rule
# answers a fault the testers found in a finished draft: the notice calling
# CEAT by three names, "3 Tyres were accepted", straight quotes beside curly
# ones, "8420 tyres", "28 nos" beside "46 nos.", "approx.".
# --------------------------------------------------------------------------
_SMALL_NUM = ["zero"] + [w.lower() for w in ONES[1:]]


def _num_word(n: int) -> str:
    from .words import TENS
    if n < 20:
        return _SMALL_NUM[n]
    w = TENS[n // 10].lower()
    return w + ("-" + _SMALL_NUM[n % 10] if n % 10 else "")


# A word after "CEAT" that makes it the brand, not the party: "CEAT tyres",
# "the CEAT logo", "CEAT markings", "CEAT dealer". Those stay as written.
_SELF_PARTY_VERB = (r"(?:will|shall|is|was|are|were|has|have|had|may|can|does|did|would|could|"
                    r"proposes|intends|remains|continues|expects|lent|sold|sent|gave|made|paid|found|"
                    r"took|holds|held|reserves|requires|required|calls|called|denies|denied|disputes|"
                    r"disputed|accepts|accepted|rejects|rejected|issued|issues|supplied|supplies|"
                    r"appointed|appoints|received|receives|requested|requests|inspected|examined|"
                    r"agreed|agrees|terminated|terminates|owns|owned|records|recorded|notes|noted|"
                    r"learnt|learned|states|stated|confirms|confirmed|offers|offered|"
                    # any other past-tense verb ("CEAT allowed the claim", 29.12.2026); a word that
                    # also describes a thing ("CEAT branded tyres") only when it takes an object
                    r"(?!(?:brand|authori[sz]|approv|mark|register|relat|retread|label|emboss|mould|bas|engag|own)ed\b)[a-z]{2,}ed|"
                    r"(?:authori[sz]|approv|mark|register|engag)ed(?=\s+(?:the|this|that|these|those|you|your|it|them|an?|any|no)\b))\b")
# "CEAT records identify M/s … as …" is the Company's records with a verb after
# them; "CEAT records that …" is the Company recording something. Two rounds
# listed the verbs one at a time (support, then identify). What follows decides
# instead: a determiner, a figure or a thing recorded makes "records" the verb.
_RECORDS_IS_VERB = (r"(?=\s+(?:that|the|an?|its|their|your|this|these|those|no|only\s+(?:the|an?|that|\d|one|two|three|four|five|six|seven|eight|nine|ten)|here(?:by|in)?|as\s+follows|"
                    r"with\s+(?:regret|concern)|receipt|acceptance|"
                    r"(?!(?:mention|question|caution|condition)\b)[a-z]+(?:sion|tion|ment|ance)\b)\b|\s+[\d\u201c\"]|\s+(?-i:[A-Z]))")
_CEAT_RECORDS = re.compile(r"(?i)(?:\b(?:the|these|those|such)\s+(?:said\s+)?)?\bCEAT(?:\s+(?:Limited|Ltd\.?))?\s+(?=(?:own\s+)?"
                           r"(?:(?:internal|sales|service|claims?|inspection|dealer|warranty|account|despatch|dispatch)\s+)?records\b"
                           r"(?!" + _RECORDS_IS_VERB[3:-1] + r"))")
_CEAT_RECORDS_OF = re.compile(r"(?i)\b((?:as\s+per|per|from|in|on|with|under|by|to|against|of)\s+)(?:the\s+)?CEAT(?:\s+(?:Limited|Ltd\.?))?\s+(?=records\b)")
_SELF_OBJ_LEAD = (r"(?:to|by|of|from|with|for|against|upon|on|towards|than|between|and|or|that|whom|"
                  r"pay|inform|notify|indemnify|reimburse|compensate|intimate)")
# after the preposition, only where the name ends the noun phrase
_SELF_OBJ_TAIL = (r"(?=\s*(?:[,.;:)]|$|\s(?:the|a|an|and|or|at|in|on|within|for|as|under|by|which|who|"
                  r"that|without|until|till|from|to|with|of|its|their|his|her|your|all|any|every|lying|held|"
                  r"kept|stored|remaining|supplied|lent|forthwith|immediately|together|along)\b))")


def _quoted_spans(t: str) -> list:
    """Spans inside quotation marks — quoted words are never rewritten."""
    out = []
    for m in re.finditer(r"\u201c[^\u201d]*\u201d|\"[^\"]*\"|\u2018[^\u2019]*\u2019(?![a-z])", t):
        out.append((m.start(), m.end()))
    return out


def _outside_quotes(t: str, fn) -> str:
    spans = _quoted_spans(t)
    if not spans:
        return fn(t)
    out, last = [], 0
    for a, b in spans:
        out.append(fn(t[last:a]))
        out.append(t[a:b])
        last = b
    out.append(fn(t[last:]))
    return "".join(out)


def _cap_at_start(t: str, pos: int) -> bool:
    before = t[:pos].rstrip()
    return not before or before[-1] in ".!?:" and not _ABBREV.search(before[-8:]) or before.endswith("\n")


def self_ref(t: str, kind: str = "") -> str:
    """One name for CEAT in the body of a notice.

    Paragraph 1 defines "the Company"; after that the testers found "CEAT
    Limited's goods", "CEAT LIMITED and …", "CEAT lent the equipment", "to
    CEAT" and "CEAT's records" in the same notice. Each becomes "the Company"
    (a consumer reply speaks as "we", as CEAT's approved replies do). The
    definition itself, quoted words and brand uses ("CEAT tyres", "the CEAT
    logo", "CEAT markings") are left alone."""
    we = kind == "consumer"

    def run(s: str) -> str:
        s = _CEAT_RECORDS_OF.sub(lambda m: m.group(1) + "CEAT's ", s)
        s = _CEAT_RECORDS.sub("CEAT's ", s)
        # "CEAT records do not support …" (round six): the Company's records,
        # not "CEAT records" with a verb. It printed "We record do not support".
        s = re.sub(r"\bCEAT(?:\s+(?:Limited|LIMITED|Ltd\.?))?(?=\s+(?:own\s+)?(?:(?:internal|sales|service|claims?|"
                   r"inspection|dealer|warranty)\s+)?(?:records|notes|reports|requests|offers|supplies|issues)\s+"
                   r"(?:do|does|did|don['\u2019]t|didn['\u2019]t|show|showed|confirm|bear|indicate|reflect|contain|carry|"
                   r"record|state|support|disclose|reveal|have|are|were|will|also|clearly|further|dated|of|in|"
                   r"relating|available)\b)", "CEAT's", s)

        def repl(word_fn):
            def f(m):
                w = word_fn(m)
                if _cap_at_start(s, m.start()):
                    w = w[0].upper() + w[1:]
                return w
            return f
        # the definition: "CEAT Limited (“the Company”)", "We, CEAT Limited,"
        keep = r"(?!\s*\(|,\s*having\b)"
        not_we = r"(?<!We,\s)(?<!we,\s)"
        # possessive
        s = re.sub(not_we + r"\bCEAT(?:\s+(?:Limited|LIMITED|Ltd\.?))?['\u2019]s\b",
                   repl(lambda m: "our" if we else "the Company's"), s)
        # subject: before a verb
        def subj(m):
            if not we:
                return "the Company"
            return "we"
        s = re.sub(not_we + r"\bCEAT(?:\s+(?:Limited|LIMITED|Ltd\.?))?" + keep + r"(?=\s+(?:(?:also|duly|already|never|then|thereafter|further|"
                   r"accordingly|subsequently)\s+)?" + _SELF_PARTY_VERB + ")",
                   repl(subj), s)
        if we:
            # "we disputes" -> "we dispute"
            s = re.sub(r"\b([Ww]e)\s+(disputes|denies|reserves|requires|calls|accepts|rejects|issues|supplies|"
                       r"appoints|receives|requests|agrees|terminates|owns|records|notes|states|confirms|offers|"
                       r"holds|remains|continues|expects|proposes|intends|has|is|was|does)\b",
                       lambda m: m.group(1) + " " + _you_base(m.group(2)), s)
        # the full name anywhere else, and the bare name after a preposition
        s = re.sub(not_we + r"\bCEAT\s+(?:Limited|LIMITED|Ltd\.?)" + keep + r"(?!['\u2019])",
                   repl(lambda m: "the Company"), s)
        s = re.sub(r"(\b" + _SELF_OBJ_LEAD + r"\s+)CEAT" + _SELF_OBJ_TAIL,
                   lambda m: m.group(1) + "the Company", s)
        # a sentence that now opens "the Company" / "our"
        s = re.sub(r"(^|[.!?]\s+)(the Company|our|we)\b",
                   lambda m: m.group(1) + m.group(2)[0].upper() + m.group(2)[1:], s)
        return s
    return _outside_quotes(str(t or ""), run)


def smart_quotes(t: str) -> str:
    """Curly quotation marks and apostrophes throughout, as the approved
    notices print them. A straight pair beside a curly one was a tester item."""
    t = str(t or "")
    if "\"" in t:
        out, open_ = [], True
        for i, ch in enumerate(t):
            if ch == "\"":
                prev = t[i - 1] if i else " "
                opening = prev.isspace() or prev in "([{\u2014\u2013-/:" or i == 0
                out.append("\u201c" if opening else "\u201d")
            else:
                out.append(ch)
        t = "".join(out)
    # 'quoted' pairs, then apostrophes inside or after a word
    t = re.sub(r"(^|[\s(\[\u2014])'(?=[A-Za-z0-9])([^'\n]{0,200}?)'(?![A-Za-z])",
               lambda m: m.group(1) + "\u2018" + m.group(2) + "\u2019", t)
    t = re.sub(r"(?<=[A-Za-z0-9])'(?=[A-Za-z])", "\u2019", t)
    t = re.sub(r"(?<=s)'(?=[\s,.;:)])", "\u2019", t)
    return t


_QTY_UNIT = (r"(?:tyres?|tubes?|flaps?|units?|nos\.?|pcs\.?|pieces|kg|kgs|km|kms|kilomet(?:re|er)s?|"
             r"litres?|cartons?|vehicles?|consignments?|casings?|sets?)\b")
_NUM_LEAD_NOUNS = r"(?:tyres?|tubes?|flaps?|units?|vehicles?|consignments?|invoices?|cheques?|claims?|items?)"


def _finish_words(t: str) -> str:
    # "90 (ninety) days written notice" -> "days' written notice"
    t = re.sub(r"(\b\d{1,3}\s*(?:\([A-Za-z\s-]+\)\s*)?(?:days|weeks|months))\s+"
               r"((?:prior\s+|clear\s+)?(?:written\s+)?notice)\b", r"\1' \2", t)
    # "in place and appears working" (a site note) -> "appearing to be in working order"
    t = re.sub(r"\b([Aa])ppears\s+(?:to\s+be\s+)?working\b(?!\s+order)",
               lambda m: m.group(1) + "ppearing to be in working order", t)
    # "on" before a date answered in words: "expire on on receipt of this notice"
    t = re.sub(r"\b([Oo]n) on (?=receipt|expiry|the\b)", r"\1 ", t)
    # "Under clause 1.1" beside "Clause 1.2 of the Agreement"
    t = re.sub(r"(?<![\w-])clause(s?)(?=\s+\d)", r"Clause\1", t)
    # "As on the notice date 16.12.2026" (a field's label) -> "the date of this notice, …"
    t = re.sub(r"(?i)\b(on|to|at|from|of|until|before|after|by)\s+(?:the\s+)?notice\s+date(?:\s+of)?\s+(\d{2}\.\d{2}\.\d{4})(,?)",
               r"\1 the date of this notice (\2)\3", t)
    # "approx." in running text
    t = re.sub(r"\b[Aa]pprox\.(?=\s)", lambda m: "approximately" if m.group(0)[0] == "a" else "Approximately", t)
    # "28 nos" and "46 nos." -> one form
    t = re.sub(r"\b(\d[\d,]*)\s+[Nn]os\b\.?", r"\1 nos.", t)
    t = re.sub(r"\bnos\.\.", "nos.", t)
    # "8420 tyres" -> "8,420 tyres" (a reference number never sits before a unit)
    t = re.sub(r"(?<![\w/.,\-])(\d{4,9})(?=\s+" + _QTY_UNIT + ")", lambda m: fmt_amount(m.group(1)), t)
    # "3 Tyres were accepted" -> "Three tyres were accepted"
    def lead_num(m):
        if m.start() and _ABBREV.search(t[max(0, m.start() - 9):m.start()].rstrip()):
            return m.group(0)                 # "Noticee No. 1 has", "Clause No. 4 of"
        if _SMALL_UNIT_AFTER.match(m.group(3)) or _SMALL_IN_NAME.match(t[m.end(2):]):
            return m.group(0)                 # "1 Jan 2027 was …", "3 Star Tyres sold …" (recheck)
        n = int(m.group(2))
        noun = m.group(3)
        if re.fullmatch(_NUM_LEAD_NOUNS, noun, re.I):
            noun = noun.lower()
        w = _num_word(n)
        return m.group(1) + w[0].upper() + w[1:] + " " + noun
    # a unit abbreviation is not a word: "28 nos." stays a figure
    t = re.sub(r"(^|(?<=[.!?]\s))(\d{1,2})\s+(?!(?:nos?|pcs|kgs?|kms?|hrs?|mm|cm|ltrs?)\b)([A-Za-z][a-z]+)\b(?!\s*\))",
               lead_num, t)
    return t


# One to nine in words in running text (round five): "4 days later" ->
# "four days later", "7 CEAT products" -> "seven CEAT products". A figure that
# is a reference, a unit, money or one of a list of references stays.
_SMALL_NUM_RX = re.compile(r"(?<![\w.,/\-\u2013(\u20b9#])([1-9])(?=\s+([A-Za-z][\w\u2019'.-]*))")
_SMALL_UNIT_AFTER = re.compile(r"(?i)^(?:km|kms|kg|kgs|mm|cm|m|mtrs?|ltrs?|l|hrs?|nos?|pcs|psi|bar|pr|ply|am|pm|"
                               r"a\.m|p\.m|lakhs?|crores?|thousand|hundred|million|x|\u00d7|by|percent|per\s*cent|"
                               r"metres?|meters?|litres?|liters?|tonnes?|tons?|kilomet(?:re|er)s?|kilograms?|grams?|"
                               r"gms?|ft|feet|foot|inch(?:es)?|mt|mts|qtls?|quintals?|sq|cu|o'?clock|"
                               r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
                               r"sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)(?:\b|\.)")
# "at 5 Mall Road", "the dealer, 3 Star Tyres": a figure that is part of a name
# or an address (recheck).
_SMALL_IN_NAME = re.compile(r"^\s+[A-Z][a-z][\w\u2019'.-]*\s+(?:[A-Z][a-z]|&)|^\s+[A-Z][\w\u2019'.-]*\s+(?:Road|Rd|Street|"
                            r"St|Marg|Lane|Avenue|Nagar|Colony|Society|Complex|Building|Chowk|Bazaar|Bazar|Market|"
                            r"Park|Highway|Path|Cross|Main|Layout|Sector|Phase)\b")
_SMALL_SKIP_BEFORE = re.compile(
    r"(?i)(?:\b(?:no|nos|rs|inr|para|paras|paragraph|paragraphs|clause|clauses|section|sections|rule|rules|order|"
    r"article|schedule|part|item|items|page|pages|row|rows|size|class|grade|type|model|batch|lot|version|plot|"
    r"sector|phase|floor|level|block|wing|gate|shed|unit|zone|ward|stage|tier|round|annexure|exhibit|chapter|"
    r"form|serial|sr|sl|s|u/s|r/w|noticee|tower|bay|dock|lane|road|street|cross|main|survey|room|flat|shop|door|"
    r"platform|line|step|point|appendix|table|column|figure|mark|reg|regn|sub-clause|sub-section|proviso)\.?"
    r"|[\u20b9#/(])\s*$")
_FUNCTION_CAPS = {"on", "in", "for", "of", "all", "the", "about", "only", "over", "within", "after", "before",
                  "some", "another", "those", "these", "and", "under", "by", "at", "to", "with", "from", "nearly",
                  "approximately", "around", "just", "its", "his", "her", "their", "our", "your", "each", "every",
                  "any", "of", "out", "whereas", "while", "but", "since", "during", "a", "an", "that", "as"}


def _small_words(t: str) -> str:
    """One to nine in words. Run over the whole paragraph so a figure right
    after a closing quote is not taken for the start of a sentence; the
    quoted words themselves are the other side's and are left alone."""
    spans = _quoted_spans(t)
    out, last = [], 0
    for m in _SMALL_NUM_RX.finditer(t):
        s = m.start(1)
        if any(a <= s < b for a, b in spans):
            continue
        out.append(t[last:s])
        last = m.end(1)
        done = "".join(out)
        before = done[-40:]
        after = t[m.end(1):]
        keep = (_SMALL_UNIT_AFTER.match(after.lstrip()) or _SMALL_SKIP_BEFORE.search(before)
                or re.search(r"(?<![\d.])\d{1,3}(?:\.\d{1,3})*(?:\([a-z0-9]{1,4}\))*\s*(?:,|and|&|or|to|-|\u2013|x|\u00d7|by)"
                             r"\s*$", before)
                or _SMALL_IN_NAME.match(after))
        if not keep:
            # "between 5 and 6 pm", "5 to 6 kg": the range shares its unit
            rng = re.match(r"\s*(?:-|\u2013|to|and|or|x|\u00d7|by)\s*\d+(?:\.\d+)?\s*", after)
            keep = bool(rng and _SMALL_UNIT_AFTER.match(after[rng.end():]))
        pw = re.search(r"([A-Za-z][\w\u2019'.-]*)\s*$", before)
        if not keep and pw and pw.group(1)[0].isupper() and pw.group(1).rstrip(".").lower() not in _FUNCTION_CAPS:
            keep = True                     # "Gate 3", "Tower 2", "Noticee 2"
        if keep:
            out.append(m.group(1))
            continue
        w = _num_word(int(m.group(1)))
        b = done.rstrip()
        start = not b or b.endswith("\n") or (b[-1] in ".!?" and not _ABBREV.search(b[-8:]))
        out.append((w[0].upper() + w[1:]) if start else w)
    out.append(t[last:])
    return "".join(out)


# "the limit shall NOT apply", "ONLY the affected quantity" (round six): the
# reading copies an emphasis the notice does not use. A capital word between
# two lower-case words is emphasis; headings and "CEASE AND DESIST" are runs.
_SHOUT = re.compile(r"(?<=[a-z,] )(NOT|SHALL|MUST|ONLY|ANY|ALL|NO|NEVER|WILL|MAY|EVERY|BOTH|WITHOUT|IMMEDIATELY)"
                    r"(?=,? [a-z])")


def quiet(t: str) -> str:
    return _SHOUT.sub(lambda m: m.group(1).lower(), t)


def trade_mark(t: str) -> str:
    """"trademark(s)" -> "trade mark(s)", the Act's own spelling (round five).
    A capital in mid-sentence is a title ("the Trademarks Act" -> "the Trade
    Marks Act"); at a sentence start only the first word is capitalised."""
    t = re.sub(r"\bTRADEMARK(S?)\b", r"TRADE MARK\1", t)

    def one(m):
        if m.group(1) == "t":
            return "trade mark" + m.group(2)
        before = t[:m.start()].rstrip()
        sentence_start = not before or before[-1] in ".!?:\n" or before.endswith(("(", "\u201c", '"'))
        title = re.match(r"\s+(?:[A-Z]|&)", t[m.end():]) or not sentence_start
        return ("Trade Mark" if title else "Trade mark") + m.group(2)
    return re.sub(r"\b([Tt])rademark(s?)\b", one, t)


# "Ludhiana 141003" / "Ludhiana - 141003" -> "Ludhiana – 141003", the form the
# letterhead and every other address in the set uses (round five).
_PIN_RX = re.compile(r"\b([A-Z][a-z]+)(?:\s*[-\u2013]\s*|\s+)([1-8]\d{5})\b(?![\d/,.]\d)")
_PIN_NOT_AFTER = {"No", "Nos", "Code", "Ref", "Order", "Invoice", "Cheque", "Claim", "Policy", "Account", "Docket",
                  "Receipt", "Challan", "Bill", "Memo", "Number", "Reg", "Registration", "Note", "Slip", "Voucher",
                  "Serial", "Folio", "Ticket", "Complaint", "Case", "Application", "Pin", "Pincode", "Phone",
                  "Mobile", "Tel", "Fax", "Rupees", "Rs", "Amount", "Total", "Value", "Sum", "Card", "Job", "Lot",
                  "Batch", "Item", "Part", "Model", "Unit", "Box", "Vehicle", "Truck", "Consignment", "Shipment",
                  "Booking", "Indent", "Contract", "Tender", "Project", "Waybill", "Quantity", "Qty", "Article",
                  "Product", "Material", "Customer", "Dealer", "Vendor", "Supplier", "Employee", "Asset", "Tag", "Id",
                  "Reference", "Transaction", "Txn", "Utr", "Year", "Period", "Plant", "Reading", "Odometer", "Km",
                  "Kms", "Tyre", "Tyres", "Units", "Report", "Certificate", "Licence", "License", "Permit", "Lr",
                  "Grn", "Po", "Inspection", "Credit", "Debit", "Entry", "Ledger", "Statement", "Demand", "Draft",
                  "Instrument", "Security", "Guarantee", "Deposit", "Loan", "Sanction", "Agreement", "Notice"}


def pin_dash(t: str) -> str:
    """A six-figure number after a place name. Not after a word for a
    document or a thing counted, singular or plural ("Invoices 412345",
    "Job Card 412345", recheck), and never money ("Rs 141003", "141003/-")."""
    def one(m):
        w = m.group(1)
        if w in _PIN_NOT_AFTER or w.rstrip("s") in _PIN_NOT_AFTER or (w.endswith("es") and w[:-2] in _PIN_NOT_AFTER):
            return m.group(0)
        if re.match(r"/-|\s*(?:tyres?|units?|nos?\b|kms?\b|km\b)", t_[m.end():]):
            return m.group(0)
        return f"{w} \u2013 {m.group(2)}"
    t_ = str(t or "")
    return _PIN_RX.sub(one, t_)


# "Our records provided for this draft do not contain …" tells the other side
# that only some of the records were looked at (testers, 29.12.2026). The
# phrase goes; validate holds the notice for any other that is left.
_HANDED = (r"(?:provided|supplied|given|furnished|available|made\s+available|shared|uploaded|submitted|placed|used|consulted|"
           r"reviewed|considered|relied\s+(?:up)?on)")
_WORKING_TAIL = re.compile(
    r"(?i),?\s*\(?\b(?:(?:which|that)\s+(?:are|were|have\s+been)\s+|as\s+)?(?:" + _HANDED + r"|attached)(?:\s+(?:to|with|before)\s+"
    r"(?:us|me|the\s+(?:console|drafter|draftsman)))?\s+(?:for|in|with|to|when|while)\s+(?:the\s+)?(?:purposes?\s+of\s+)?"
    r"(?:(?:preparing|preparation\s+of|drafting)\s+)?(?:(?:this|the|the\s+present)\s+(?:draft(?:ing)?\b(?:\s+(?:reply|notice|letter|response))?"
    r"(?!\s+(?:agreement|deed|contract|settlement|order))|console|prompt)|drafting\s+(?:this|the)\s+(?:reply|notice|letter))\b\)?")
_WORKING_RECORDS = re.compile(
    r"(?i)\b(records?|documents?|papers|materials?|information|details|inputs|files?)\s+(?:(?:which|that)\s+(?:are|were)\s+)?" + _HANDED
    + r"(?:\s+to\s+us)?\s+for\s+(?:the\s+purposes?\s+of\s+)?(?:preparing\s+)?this\s+(?:reply|notice|letter|response|exercise)\b")
_CL_NO = r"\d+(?:\.\d+)*(?:\([a-z0-9]+\))*"
_CL_LIST = re.compile(r"\bClauses\s+(" + _CL_NO + r"(?:\s*,\s*" + _CL_NO + r")*)\s*,\s*(" + _CL_NO + r")(?!\s*(?:,|and\b|&|to\b|or\b)\s*\d)(?![\d.]*\d)")
_CL_SUBJ = re.compile(r"((?:^|[.;:,]\s+(?:as\s+|and\s+|but\s+)?|\b(?:as|that|because|which)\s+)Clauses\s+" + _CL_NO + r"(?:\s*(?:,|and|&)\s*"
                      + _CL_NO + r")+(?:\s+of\s+the\s+Agreement)?\s+)(requires|provides|states|entitles|allows|permits|obliges|imposes|"
                      r"carries|does|is|has|was|says|names|gives|sets|applies|contains|prohibits|obligates)\b")


def own_workings(t: str) -> str:
    """The notice without the console's words about its own inputs."""
    # ", as provided for the draft," goes with both its commas
    t = re.sub(_WORKING_TAIL.pattern + r"(,(?=\s))?", lambda m: m.group(1) if m.group(1) and m.group(0)[0] != "," else "", t)
    return _WORKING_RECORDS.sub(r"\1", t)


def clause_lists(t: str) -> str:
    """"Clauses 14.2, 14.3 requires" -> "Clauses 14.2 and 14.3 require"."""
    t = _CL_LIST.sub(r"Clauses \1 and \2", t)
    irr = {"does": "do", "is": "are", "has": "have", "was": "were", "carries": "carry", "applies": "apply"}
    return _CL_SUBJ.sub(lambda m: m.group(1) + irr.get(m.group(2), m.group(2)[:-1]), t)


def noticee_named(t: str, name: str) -> str:
    """The noticee company, named in the facts of a notice addressed to it:
    "the transit godown of M/s Konark Roadlines Private Limited" is "your
    transit godown" (29.12.2026). Only the noticee's own full name."""
    bare = strip_end(re.sub(r"(?i)^m/s\.?\s+", "", str(name or "").strip()))
    if len(bare.split()) < 2:
        return t
    words = [r"(?:Private|Pvt\.?)" if re.fullmatch(r"(?i)private|pvt\.?", w) else r"(?:Limited|Ltd\.?)"
             if re.fullmatch(r"(?i)limited|ltd\.?", w) else re.escape(w) for w in bare.split()]
    nm = r"(?:M/s\.?\s+)?" + r"\s+".join(words) + r"(?!\w)"

    def run(x):
        x = re.sub(r"(?i)\bthe\s+((?:[a-z][a-z-]*\s+){1,4}?)(?:of|belonging\s+to|owned\s+by|operated\s+by|run\s+by)\s+" + nm
                   + r"(?:['\u2019]s)?", lambda m: "your " + m.group(1).strip(), x)
        x = re.sub(r"(?i)(?<!\w)" + nm + r"['\u2019]s\b", "the Noticee's", x)
        # "the insurance policy No. X for M/s Konark … expired": it is theirs
        x = re.sub(r"(?i)\bthe\s+((?:[\w-]+\s+){0,6}?(?:polic(?:y|ies)|licen[cs]e|registration|permit|certificate|account)\b(?:[^.;,]|\.(?=\s*\w+/|\d)){0,60}?)"
                   r"\s+(?:for|of|in\s+the\s+name\s+of|held\s+by|taken\s+by)\s+" + nm + r"(?=\s|[.,;]|$)", lambda m: "your " + m.group(1), x)
        x = re.sub(r"(?i)(?<!\w)(by|to|from|with|against|upon)\s+" + nm, lambda m: m.group(1) + " you", x)
        return re.sub(r"(?i)(?<!\w)" + nm + r"(?=\s+(?:\w+ed|has|had|is|was|did|does|wrote|said|sent|gave|made|told|took|paid|sold|"
                      r"kept|began|continues|remains)\b)", "the Noticee", x)
    return _outside_quotes(str(t or ""), run)


# A numbered paragraph is a sentence: something is said of something. "That
# dealership; dealer code CEAT/E/GHY/0318; credit terms are 30 days …" was
# printed three rounds running. Broad on purpose: any verb will do.
_ANY_VERB = re.compile(
    r"(?i)\b(?:is|are|was|were|be|been|being|am|has|have|had|do|does|did|will|shall|would|should|may|might|can|cannot|could|must|"
    r"(?!(?:authori[sz]|limit|regist|said|aforesaid|unpaid|relat|dat)(?:ed|er|ered)?\b)[a-z]{2,}(?:ed|ied)|"
    r"dealt?|deals|made|makes?|gave|gives?|given|took|takes?|taken|held|holds?|sold|sells?|sent|paid|pays?|kept|keeps?|left|lost|met|"
    r"put|ran|runs?|read|reads|said|says|told|wrote|stood|stands?|came|comes?|went|goes|began|begun|became|becomes?|brought|bought|"
    r"found|lent|lies|lay|let|meant|means|sought|seeks?|shown?|shows|spoke|swore|understood|undertook|withdrew|withheld|broke|fell|"
    r"calls?|requires?|provides?|states?|reserves?|denies|deny|relies|rely|admits?|disputes?|constitutes?|amounts?|subsists?|"
    r"remains?|continues?|entitles?|confirms?|records?|includes?|claims?|terminates?|supplies|supply|imposes?|"
    r"exceeds?|applies|apply|appears?|arises?|causes?|contains?|exists?|extends?|falls?|follows?|forms?|governs?|names?|"
    r"objects?|owes?|owns?|permits?|prohibits?|refers?|represents?|serves?|treats?|uses?|describes?|identif(?:y|ies)|agrees?)\b")


def not_a_sentence(t: str) -> str:
    """The part of a paragraph with no verb in it, or "". A part after a
    semicolon has to stand on its own too, unless it opens a list."""
    t = re.sub(r"\s+", " ", str(t or "")).strip()
    if not t or "[\u25cf" in t or t.endswith(":"):
        return ""
    if not _ANY_VERB.search(t):
        return t
    first = sentences(t)[0]
    if ":" in first or re.search(r"\u201c|\"", first):
        return ""
    parts = [x.strip() for x in first.split(";")]
    if len(parts) > 1 and re.match(r"(?i)that\b", parts[0]) and not _ANY_VERB.search(parts[0]):
        return parts[0]
    if len(parts) > 1 and not _ANY_VERB.search(parts[0]) and len(parts[0].split()) <= 12:
        return parts[0]
    # "…; the invoice; and the memo" is a list, and may be short phrases
    if len(parts) > 1 and not re.match(r"(?i)(?:and|or)\b", parts[-1]):
        return next((x for x in parts[1:] if not _ANY_VERB.search(x)), "")
    return ""


def finish(t: str, kind: str = "") -> str:
    """The last pass over a paragraph or list item. See the section comment.
    Words inside quotation marks are the other side's or a witness's, and are
    never rewritten."""
    t = str(t or "")
    if not t.strip():
        return t
    t = _outside_quotes(t, own_workings)
    t = self_ref(t, kind)
    t = _outside_quotes(t, _finish_words)
    t = _outside_quotes(t, clause_lists)
    t = _small_words(t)
    t = _outside_quotes(t, trade_mark)
    t = _outside_quotes(t, quiet)
    t = _outside_quotes(t, pin_dash)
    t = smart_quotes(t)
    return re.sub(r"([.!?]\u201d)\.(?=\s|$)", r"\1", t)
