"""What an attached agreement says in the clause a notice relies on.

The notice cites the clause; this reads it. Two things the testers' round two
asked for need the agreement itself, not the answers:

  * cite down to the sub-clause that carries the rule — a force majeure notice
    given under 14.2 cited "Clause 14" throughout and left out 14.3 and 14.6;
  * say what the clause allows and draw the conclusion — "four days" is a
    figure, "Clause 14.2 allows ten, so this notice is in time" is the point.

Everything here is read deterministically from the text of the attached files.
Nothing is assumed when the agreement is not attached: the fields stay empty and
the notice falls back to the parent clause the person gave.
"""
from __future__ import annotations
import re

_NUM_WORD = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
             "nine": 9, "ten": 10, "fourteen": 14, "fifteen": 15, "twenty": 20, "twenty one": 21,
             "thirty": 30, "forty five": 45, "sixty": 60, "ninety": 90}


def _text_of(docs) -> list[str]:
    return [str(getattr(d, "text", "") or "") for d in (docs or []) if getattr(d, "text", "")]


def sub_clauses(docs, clause_no) -> dict[str, str]:
    """{"14.1": text, "14.2": text, …} for the clause cited, read from the
    attached agreement. "14.2" gives 14's whole family, so the neighbours of
    the sub-clause relied on are there to check."""
    m = re.match(r"\s*(?:clauses?\s+)?(\d+)", str(clause_no or ""), re.I)
    if not m:
        return {}
    top = m.group(1)
    out: dict[str, str] = {}
    for txt in _text_of(docs):
        cur = None
        for line in txt.splitlines():
            t = line.strip()
            mm = re.match(rf"^(?:clause\s+)?({re.escape(top)}\.\d+(?:\.\d+)*)\b[\s.)]+(.*)$", t, re.I)
            if mm:
                cur = mm.group(1)
                out.setdefault(cur, mm.group(2).strip())
                continue
            # a new top-level heading ends the family
            if re.match(r"^(?:clause\s+)?\d+(?:\.\d+)*\b[\s.)]", t, re.I):
                cur = None
            elif cur and t and out.get(cur) is not None and len(out[cur]) < 1500:
                out[cur] = (out[cur] + " " + t).strip()
    return out


def days_in(sentence: str) -> int | None:
    m = re.search(r"(?:within|not\s+less\s+than|at\s+least|no\s+later\s+than)\s+(?:(\d{1,3})|([a-z]+(?:[\s-][a-z]+)?))"
                  r"\s*(?:\(([^)]*)\)\s*)?days?", sentence, re.I)
    if not m:
        return None
    if m.group(1):
        return int(m.group(1))
    return _NUM_WORD.get(re.sub(r"[\s-]+", " ", (m.group(2) or "").lower()).strip())


# What each force majeure sub-clause does, by its words. First match wins.
_FM_ROLES = (
    # Notice when the event ENDS ("notify … within 3 days of the event coming to
    # an end") — checked before the notice of the event itself, which it would
    # otherwise be read as.
    ("end_notice", r"\b(?:notify|notice|inform)\w*\b[^.]{0,160}\bwithin\b[^.]{0,80}\b(?:end(?:s|ed|ing)?|"
                   r"cessation|ceas(?:es|ed|ing)|conclu\w+|over)\b|\b(?:end|cessation|ceasing)\s+of\s+(?:the\s+)?"
                   r"(?:force\s+majeure\s+)?(?:event|period|circumstances?)\b[^.]{0,120}\b(?:notify|notice|inform)"),
    ("definition", r"[“\"']?force\s+majeure[”\"']?\s+(?:means|shall\s+mean)|beyond\s+the\s+reasonable\s+control"),
    ("notice", r"\b(?:give|serve|issue)\b[^.]{0,60}\bnotice\b[^.]{0,80}\bwithin\b|\bnotify\b[^.]{0,80}\bwithin\b"),
    ("relief", r"\bsuspend|\bextended\b|\bextension\s+of\s+time|\bno\s+liquidated\s+damages"),
    ("continue", r"\bcontinues?\s+for\s+(?:more|longer)\s+than|\bmay\s+terminate"),
    ("mitigate", r"\bmitigat|\breasonable\s+endeavou?rs\b"),
    ("payment", r"\bnot\s+excuse\b[^.]{0,40}\bpay|\bobligation\s+to\s+pay\b"),
)


def fm_role(text: str) -> str:
    """What a force majeure sub-clause does: "notice", "mitigate", …"""
    return next((role for role, rx in _FM_ROLES if re.search(rx, str(text or ""), re.I)), "")


# The number a delivery schedule goes by: "Schedule No. MCW/DS/2026/12". Never
# "Schedule No. 1", which is a part of the agreement.
_SCHED_NO = re.compile(r"(?i)\b(?:(?:delivery|despatch|dispatch|supply|call-?off)\s+)?schedule\s*(?:(?:no|number|ref(?:erence)?)\b\.?\s*(?:no\b\.?)?"
                       r"|(?=[:#]))\s*[:#|\u2013\u2014-]*\s*(?-i:(?P<no>(?=[A-Z0-9/-]*\d)(?=[A-Z0-9-]*/)[A-Z0-9]+(?:[/-][A-Z0-9]+){1,6}))")
_SCHED_TOKEN = re.compile(r"(?<![\w/])[A-Z]{2,}(?:/[A-Z0-9]+)*/(?:DS|SCH|SCHED|DLS)/[A-Z0-9/-]*\d(?![\w/])")


def schedule_no(texts) -> str:
    """The delivery schedule's number, whole, from the papers or the answers."""
    for t in texts or []:
        # a page break inside the number is the page's: "MCW/DS/\n2026/12"
        t = re.sub(r"(?<=[A-Z0-9]/)\s*\n\s*(?=[A-Z0-9])", "", str(t or ""))
        m = _SCHED_NO.search(t)
        if m:
            return m.group("no")
    for t in texts or []:
        m = _SCHED_TOKEN.search(str(t or ""))
        if m and re.search(r"(?i)\bschedule\b", str(t)):
            return m.group(0)
    return ""


def fm_map(docs, clause_no) -> dict:
    """The force majeure clause, sub-clause by sub-clause: which one defines
    the event, which sets the notice period (and how many days), which
    suspends performance, which gives the right to terminate."""
    subs = sub_clauses(docs, clause_no)
    out: dict = {}
    for num, text in subs.items():
        for role, rx in _FM_ROLES:
            if role not in out and re.search(rx, text, re.I):
                out[role] = num
                if role in ("notice", "end_notice"):
                    n = days_in(text)
                    if n:
                        out["notice_days" if role == "notice" else "end_days"] = n
                break
    return out


def _units(docs) -> list[tuple[str, str]]:
    """(clause number, text) for each numbered clause of the attached papers,
    a clause that wraps over several lines joined into one text — a cap read
    line by line was quoted in half."""
    out: list[tuple[str, str]] = []
    for txt in _text_of(docs):
        cur, buf = "", []
        for line in txt.splitlines():
            t = line.strip()
            if not t:
                continue
            mm = re.match(r"^(?:clause\s+)?(\d+(?:\.\d+)*)\b[\s.)]+", t, re.I)
            if mm:
                if buf:
                    out.append((cur, " ".join(buf)))
                cur, buf = mm.group(1), [t]
            else:
                buf.append(t)
        if buf:
            out.append((cur, " ".join(buf)))
    return out


def _sentences(text: str) -> list[str]:
    return [x.strip() for x in re.split(r"(?<=[.;])\s+(?=[A-Z(\d])", text) if x.strip()]


# Anything that caps, limits, excludes or time-bars a money claim — said of a
# liability or a claim. A credit limit ("shall not exceed INR 10,00,000") and a
# payment term ("payment must be made within 30 days") are neither.
_CAP_RX = re.compile(
    r"(?:aggregate|total|maximum|entire)\s+liability|liabilit\w*\b[^.]{0,120}\b(?:shall\s+not\s+(?:in\s+any\s+event\s+)?"
    r"exceed|(?:be\s+)?limited\s+to|capped|subject\s+to\s+a\s+maximum)|in\s+no\s+event\s+shall\b[^.]{0,80}"
    r"\b(?:liable|liability|exceed)|(?:damages|compensation|claims?)\b[^.]{0,80}\bshall\s+not\s+exceed", re.I)
_BAR_RX = re.compile(
    r"claims?\s+(?:shall\s+be\s+)?(?:time[- ]barred|barred)|no\s+claim\s+shall\s+(?:lie|be\s+(?:made|entertained|"
    r"raised))[^.]{0,80}\bafter|claims?\b[^.]{0,80}\b(?:must|shall)\s+be\s+(?:made|raised|lodged|notified)\s+within\s+"
    r"\d+|waives?\s+(?:any|all)\s+claims?", re.I)
_EXCL_RX = re.compile(
    r"shall\s+not\s+be\s+liable\s+for\s+any\s+(?:indirect|consequential|special)|"
    r"(?:indirect|consequential|special)\s+(?:loss|losses|damages)", re.I)
_LIMIT_RX = re.compile("|".join(x.pattern for x in (_CAP_RX, _BAR_RX, _EXCL_RX)), re.I)


def limits(docs) -> list[tuple[str, str]]:
    """(clause number, sentence) for every provision in the attached papers
    that caps, limits, excludes or time-bars a claim — a cap first, then a time
    bar, then an exclusion of indirect loss. A bare heading ("Limitation of
    Liability") is not a provision."""
    ranked: list[tuple[int, int, str, str]] = []
    seen = set()
    for n, (cur, text) in enumerate(_units(docs)):
        for sent in _sentences(text):
            body = re.sub(r"^(?:clause\s+)?\d+(?:\.\d+)*\b[\s.)]+", "", sent, flags=re.I)
            if not re.search(r"(?i)\b(?:shall|will|may|must|is|are)\b", body):
                continue
            rank = 0 if _CAP_RX.search(body) else 1 if _BAR_RX.search(body) else 2 if _EXCL_RX.search(body) else None
            if rank is None:
                continue
            key = (cur, body[:80])
            if key not in seen:
                seen.add(key)
                ranked.append((rank, n, cur, body.strip()))
    return [(c, b) for _, _, c, b in sorted(ranked)]


# Goods that stay the Company's: consignment stock, equipment on loan.
_OURS = r"(?:the\s+)?(?:company|ceat|supplier|manufacturer|principal|consignor|owner|lender)"
_TITLE_RX = re.compile(
    r"remain(?:s)?\s+(?:the\s+)?(?:sole\s+(?:and\s+)?)?(?:absolute\s+)?property\s+of\s+" + _OURS + r"|"
    r"title\s+(?:to|in)\s+(?:the\s+)?[^.]{0,60}?\s+shall\s+(?:not\s+pass|remain\s+(?:with|vested\s+in)\s+" + _OURS +
    r"|vest\s+in\s+" + _OURS + r"|at\s+all\s+times\s+(?:remain|be)\s+(?:with|vested\s+in)\s+" + _OURS + r")|"
    r"on\s+(?:a\s+)?consignment\s+basis|consignment\s+stock|"
    r"held\s+(?:by\s+the\s+\w+\s+)?(?:in\s+trust|on\s+behalf\s+of\s+" + _OURS + r")|"
    r"shall\s+not\s+(?:have|claim|exercise)\s+(?:any\s+)?lien", re.I)
# Title that passes to the dealer is the opposite of what the notice would say.
_THEIRS = re.compile(r"(?i)(?<!not\s)(?:vest|pass)(?:es)?\s+(?:in|to)\s+the\s+(?:dealer|distributor|buyer|purchaser|transporter|"
                     r"stockist|retailer|customer)")


def title_clause(docs) -> tuple[str, str] | None:
    """(clause number, sentence) of the provision keeping goods the Company's."""
    for cur, text in _units(docs):
        for sent in _sentences(text):
            if _TITLE_RX.search(sent) and not _THEIRS.search(sent):
                return cur, re.sub(r"^(?:clause\s+)?\d+(?:\.\d+)*\b[\s.)]+", "", sent, flags=re.I).strip()
    return None


# Disputes referred to arbitration, and where it is seated. A recovery notice
# that threatens the civil courts at Chennai under an agreement that sends
# disputes to arbitration at Chennai is answered by an application under
# Section 8 of the Arbitration and Conciliation Act (final fix list, round four).
_ARB_RX = re.compile(r"(?i)\b(?:referred|refer|submitted|resolved|settled|decided)\s+(?:to|by|through)\s+"
                     r"(?:a\s+)?(?:sole\s+)?arbitrat|\barbitration\s+(?:and\s+conciliation\s+act|shall)|"
                     r"\bsole\s+arbitrator\b")
_SEAT_RX = re.compile(r"(?i)\b(?:seat|venue|place)\s+of\s+(?:the\s+)?arbitration\s+(?:shall\s+be|is|will\s+be)\s+"
                      r"(?:at\s+|in\s+)?([A-Z][A-Za-z]+(?:\s+[A-Z][a-z]+)?)|\barbitration\b[^.]{0,80}?\b(?:held|seated|"
                      r"conducted)\s+(?:at|in)\s+([A-Z][A-Za-z]+)")


def dispute_clause(docs) -> tuple[str, str] | None:
    """(clause number, seat) of an arbitration clause in the attached papers;
    the seat is "" when the clause names none."""
    for cur, text in _units(docs):
        if _ARB_RX.search(text):
            m = _SEAT_RX.search(text)
            seat = (m.group(1) or m.group(2) or "").strip() if m else ""
            return cur, seat
    return None


def clause_index(docs, limit: int = 160) -> list[list[str]]:
    """[[clause number, its text (first 1,200 characters)], …] for the numbered
    clauses of the attached papers. Stored on the case as `_clauses`, so the
    notice can cite the clause that actually carries each duty (round five:
    three duties were all put under the cure clause, 12.1)."""
    out, seen = [], set()
    for cur, text in _units(docs):
        if not cur or cur in seen:
            continue
        seen.add(cur)
        body = re.sub(r"^(?:clause\s+)?\d+(?:\.\d+)*\b[\s.)]+", "", text.strip(), flags=re.I)
        out.append([cur, re.sub(r"\s+", " ", body)[:1200]])
        if len(out) >= limit:
            break
    return out


# "The courts at Ernakulam shall have exclusive jurisdiction", "subject to the
# exclusive jurisdiction of the courts at/in Ernakulam".
# The place is a proper name, matched case-sensitively: under (?i) "the
# courts of competent jurisdiction at Ernakulam" gave the place "competent
# jurisdiction" (recheck).
_JUR_PLACE = r"(?:the\s+)?(?:[Cc]ity\s+of\s+)?(?-i:([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?))"
_JUR_RX = re.compile(r"(?i)\bcourts?\s+(?:of\s+competent\s+jurisdiction\s+)?(?:at|in|of)\s+" + _JUR_PLACE
                     + r"[^.]{0,60}?\b(?:shall|will)\s+have\s+(exclusive\s+|sole\s+)?jurisdiction|"
                     r"\b(exclusive\s+|sole\s+)?jurisdiction\s+of\s+(?:the\s+)?(?:competent\s+)?courts?\s+"
                     r"(?:of\s+competent\s+jurisdiction\s+)?(?:at|in|of)\s+" + _JUR_PLACE)
_NOT_PLACE = {"State", "India", "Union", "Republic", "Country", "Court", "Courts", "Competent", "Jurisdiction",
              "Place", "Territory", "Territories", "District", "The"}


def jurisdiction_clause(docs) -> tuple[str, str, bool] | None:
    """(clause number, place, exclusive?) of the agreement's jurisdiction
    clause. An arbitration seat is not a court's jurisdiction and is left to
    dispute_clause."""
    for cur, text in _units(docs):
        for sent in _sentences(text):
            if re.search(r"(?i)\barbitra", sent) and not re.search(r"(?i)\bcourts?\b", sent):
                continue
            m = _JUR_RX.search(sent)
            if m:
                place = (m.group(1) or m.group(4) or "").strip()
                excl = bool(m.group(2) or m.group(3))
                if place and place.split()[0] not in _NOT_PLACE:
                    return cur, place, excl
    return None


# Goods in the other side's hands: the duty to keep them safe. A notice for
# goods lost in a fire at the transporter's godown cited only the insurance and
# sub-contracting clauses (round six).
_CUSTODY_RX = re.compile(r"(?i)\bsafe\s+custody\b|\bsafe-?\s?keeping\b|\b(?:all\s+)?(?:due|reasonable|proper)\s+care\s+of\s+"
                         r"(?:the\s+|all\s+)?(?:goods|stocks?|products|consignments?)\b|\b(?:keep|store|hold)\b[^.]{0,60}"
                         r"\b(?:goods|stocks?|products)\b[^.]{0,40}\b(?:safe|secure)(?:ly)?\b")


def custody_clause(index) -> tuple[str, str] | None:
    """(clause number, its text) of the duty to keep the goods safe, from
    `_clauses`. Only a duty laid on the other side ("shall")."""
    for no, body in index or []:
        for sent in _sentences(str(body)):
            if (_CUSTODY_RX.search(sent) and re.search(r"(?i)\bshall\b", sent)
                    and not re.match(r"(?i)\s*(?:the\s+)?(?:company|ceat)\b", sent)):
                return str(no), sent
    return None


_REPURCHASE_RX = re.compile(r"(?i)\b(?:company|ceat(?:\s+limited)?)\b(?P<mid>[^.;]{0,120}?)\b(?:re-?purchase|buy\s+back|purchase)\b"
                            r"(?P<what>[^.;]{0,200})")


def repurchase_option(index) -> tuple[str, str] | None:
    """(clause, price phrase) of the Company's option to take back unsold stock
    on termination: "17.1(b)", "invoice price less 5%"."""
    for no, body in index or []:
        body = str(body)
        for m in _REPURCHASE_RX.finditer(body):
            if not re.search(r"(?i)\boption\b|\bmay\b|\bentitled\b|\bright\b", m.group("mid") + m.group("what")[:40]):
                continue
            if not re.search(r"(?i)\bstocks?\b|\bgoods\b|\bproducts\b|\btyres\b|\bsame\b|\bit\b|\bthem\b", m.group("what")) \
                    and not re.search(r"(?i)\b(?:stocks?|goods|products|tyres)\b[^.;]{0,30}?\bwhich\s+(?:the\s+)?$", body[:m.start()]):
                continue
            limbs = re.findall(r"(?:^|[\s;:,])\(([a-z])\)\s", body[:m.start()] + " ")
            pr = re.search(r"(?i)\bat\s+(?:the\s+)?((?:original\s+|net\s+|landed\s+)?(?:invoice|dealer|purchase|cost)\s+(?:price|value)"
                           r"(?:\s+less\s+(?:a\s+deduction\s+of\s+)?\d+(?:\.\d+)?\s*(?:%|per\s*cent\.?))?)", m.group("what"))
            return str(no) + (f"({limbs[-1]})" if limbs else ""), (pr.group(1).strip() if pr else "")
    return None
