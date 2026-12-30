"""Assemble the notice from CEAT's approved wording, and write the .docx.

Fixed paragraphs are read from the skill's reference files at draft time (see
template.py); free-text answers are fitted into their sentences (compose.py)
rather than pasted. Anything unsupplied renders as [● label] in the preview —
and a notice with any [● …] left cannot be downloaded as a clean notice.
"""
from __future__ import annotations
import re
import io
from dataclasses import dataclass, field

from . import compose as C
from . import offices as OFF
from . import skill_loader as SK
from . import template as T
from .config import blank
from . import schema as SCHEMA
from . import normalise as NORM
from .schema import label, part_paid, rows, without_placeholders
from .words import find_dates, fmt_amount, fmt_date, fmt_window, house_words, inr, loose_date, parse_date, to_float, to_words, window

MODES_DEFAULT = "BY SPEED POST"


def head_for(case: dict) -> dict:
    """The letterhead this notice carries.

    Taken from the office chosen for the case, falling back to the house-style
    block so a deployment that never touches the office list is unchanged.
    """
    o = OFF.for_case(case if isinstance(case, dict) else {})
    lh = SK.letterhead()
    return dict(name=o.get("name") or lh["name"],
                address=o.get("address") or lh["address"],
                meta=o.get("meta") or lh["meta"])


def reg_office(case: dict) -> str:
    """The registered office the body recites: the chosen office's, else the skill's."""
    return OFF.for_case(case if isinstance(case, dict) else {}).get("reg_office") or SK.reg_office()


# --------------------------------------------------------------------------
# a tiny document model: paragraphs, numbered lists and tables
# --------------------------------------------------------------------------
@dataclass
class Block:
    kind: str                  # p | ol | list | table | stamp | addr | sig | subject | re
    text: str = ""
    items: list = field(default_factory=list)
    head: list = field(default_factory=list)
    rows: list = field(default_factory=list)
    bold: bool = False
    underline: bool = False


def V(case, key, lbl=None):
    v = case.get(key)
    if v is None or str(v).strip() == "":
        return blank(lbl or label(key).lower())
    return str(v).strip()


def D(case, key, lbl=None):
    v = case.get(key)
    s = fmt_date(v) if v else ""
    return s or blank(lbl or label(key).lower())


def M(case, key, lbl=None):
    v = to_float(case.get(key))
    return inr(v) if v is not None else blank(lbl or label(key).lower())


def W(case, key="amount", lbl="amount in words"):
    typed = str(case.get("amount_words") or "").strip()
    if typed:
        return house_words(typed)      # 'Rupees ... Only', however it was typed
    v = to_float(case.get(key))
    return to_words(v) if v is not None else blank(lbl)


def chq_facts(case, chq):
    """Per-cheque (no, returned-on, reason, memo date), each falling back to the
    single answer given for the whole notice. Uniform means one sentence will do.
    A cheque presented on its own date makes the facts differ too."""
    rows = []
    for c in chq:
        rows.append((
            str(c.get("no") or "").strip(),
            str(c.get("dis") or "").strip() or str(case.get("dishonour_date") or "").strip(),
            str(c.get("reason") or "").strip() or str(case.get("dishonour_reason") or "").strip(),
            str(c.get("memo") or "").strip() or str(case.get("memo_date") or "").strip(),
        ))
    pres = {str(c.get("pres") or "").strip() for c in chq} - {""}
    return rows, len({r[1:] for r in rows}) <= 1 and len(pres) <= 1


def _total_row(rs: list, width: int, at: int) -> list:
    """A "Total" row under a table of two or more amounts, every amount known."""
    vals = [to_float(r.get("amt")) for r in rs]
    if len(rs) < 2 or any(v is None for v in vals):
        return []
    row = [""] * width
    row[0], row[at] = "Total", fmt_amount(sum(vals))
    return [row]


def _per_cheque(dates: list) -> tuple[str, bool]:
    """The dates in the cheques' order, with "respectively", when each cheque
    has its own; otherwise the distinct dates in order, without it (recheck:
    sorted memo dates were matched "respectively" to unsorted cheques)."""
    if len(dates) > 1 and len(set(dates)) == len(dates):
        ds, resp = list(dates), True
    else:
        ds, resp = sorted(set(dates)), False
    when = (fmt_date(ds[0]) if len(ds) == 1 else
            ", ".join(fmt_date(d_) for d_ in ds[:-1]) + " and " + fmt_date(ds[-1]))
    return when, resp


def in_time_line(case, chq) -> str:
    """"Received by the Company on …, issued within 30 days of such receipt" —
    said on the dates the bank's memos were received, which is what proviso (b)
    runs from. Until those are given the date is an open blank and validate
    holds the notice: "received on or after those dates" was a hedge the
    testers' lawyers refused (decisions of 28.12.2026)."""
    nd = parse_date(case.get("notice_date"))
    if not nd or not chq:
        return ""
    word = "cheques" if len(chq) > 1 else "cheque"
    memo_w = "memos" if len(chq) > 1 else "memo"
    got = [loose_date(c.get("memo_recd")) for c in chq]
    recd = [d for d, _a in got]
    if any(d and not 0 <= (nd - d).days <= 30 for d in recd):
        return ""
    if all(recd):
        when, resp = _per_cheque(recd)
        if any(a for _d, a in got):
            if resp:
                each = [("on or about " if a else "on ") + fmt_date(d) for d, a in got]
                when = ", ".join(each[:-1]) + " and " + each[-1]
            else:
                when = "on or about " + when
        else:
            when = "on " + when
    else:
        when, resp = "on " + blank("date the bank's return memo was received"), False
    return (f"That the bank's return {memo_w} in respect of the said {word} {'were' if len(chq) > 1 else 'was'} "
            f"received by the Company {when}" + (" respectively" if resp else "")
            + ", and this notice is issued within 30 (thirty) days of such receipt, as required by proviso "
              "(b) to Section 138 of the Negotiable Instruments Act, 1881.")


def multi(case) -> bool:
    """Company+directors or Partnership+partners — both give numbered noticees."""
    t = str(case.get("noticee_type", "") or "")
    return t.startswith("Company") or t.startswith("Partnership")


def sole(case) -> bool:
    """One addressee: no director or partner named. CEAT's approved force
    majeure notice numbers no one when it writes to one company; "Noticee No.
    1" with no Noticee No. 2 was a tester item."""
    return not any(str(d.get("name") or "").strip() for d in rows(case, "directors"))


_SIR = re.compile(r"(?i)^\s*(?:mr|shri|sri|sh)\.?\s")
_MADAM = re.compile(r"(?i)^\s*(?:ms|mrs|smt|kum|km|miss)\.?\s")


def salutation(case, kind: str) -> str:
    """"Dear Sir," to a Mr., "Dear Madam," to a Ms. or Mrs., where the notice
    goes to one named person (round five). With no honorific the sex is not
    guessed: the approved cease-and-desist and consumer replies say "Dear
    Sir/Madam,"; every other notice keeps its template's "Sir/Madam,"."""
    if kind == "consumer":
        name = str(case.get("advocate_name") or "")
    elif kind in ("cnd", "generic"):
        # several noticees: no one person to address (the C&D sample's
        # "Dear Sir/Madam," then, as for an unnamed one)
        name = "" if multi(case) else str(case.get("noticee_name") or "")
    else:
        return "Sir/Madam,"
    if _SIR.match(name):
        return "Dear Sir,"
    if _MADAM.match(name):
        return "Dear Madam,"
    return "Sir/Madam," if kind == "generic" else "Dear Sir/Madam,"


def _that_you(case) -> str:
    return "That you, " if sole(case) else "That you Noticee No. 1, "


def capacity(case) -> str:
    if is_llp(case):
        return "Designated Partner"
    return "Partner" if str(case.get("noticee_type", "") or "").startswith("Partnership") else "Director"


# In these notices CEAT asserts nothing against anyone personally — it invokes a
# clause or gives information. A company's director is a contact, not a noticee;
# naming him as one implies he is personally answerable. A partnership is
# different: the partners are parties to the agreement and stay as noticees.
CONTACT_ONLY = ("fm", "price", "renewal")


def contact_line(case, kind: str = "") -> str:
    who = str(case.get("attn_name") or "").strip()
    desig = str(case.get("attn_desig") or "").strip()
    if not who:
        return ""
    return "Kind Attn.: " + who + (f", {desig}" if desig else "")


_ENDED = re.compile(r"(?i)\b(?:dealership|agreement|appointment|distributorship)\s+(?:ended|expired|"
                    r"terminated|came\s+to\s+an\s+end)\b|"
                    r"\b(?:dealership|agreement|appointment|distributorship)\b[^.]{0,60}\b(?:was|has\s+been|"
                    r"stands?|stood|having\s+been)\s+(?:duly\s+)?(?:terminated|ended|expired|come\s+to\s+an\s+end|"
                    r"discontinued|cancelled)|\bterminated\s+(?:the|your)\s+(?:dealership|agreement|appointment)|"
                    r"\bformer\s+(?:dealer|distributor)|\bceased\s+to\s+be\s+(?:a|an|our|the\s+company'?s)\s+"
                    r"(?:authori[sz]ed\s+)?(?:dealer|distributor)")


def dealership_ended(kind: str, case: dict) -> bool:
    """Has the dealership ended, or does this notice end it? Then a dealer code
    is not a current status and is not printed as one."""
    if kind == "termination":
        return True
    if kind == "renewal" and str(case.get("intent") or "").startswith("Do not"):
        return True
    said = " ".join(str(case.get(k) or "") for k in ("background", "relationship", "gen_facts", "facts",
                                                       "breach_facts", "extra_notes", "_narrative"))
    return bool(_ENDED.search(said))


_HONORIFIC = re.compile(r"^\s*(?:Mr|Mrs|Ms|Miss|Shri|Smt|Sri|Dr|Kumari|Prof|M/s|Messrs)\b\.?\s*", re.I)
_FIRMISH = re.compile(r"(?i)\b(?:m/s|ltd|limited|llp|pvt|private|company|co\.|traders?|enterprises?|agenc(?:y|ies)|"
                      r"tyres?|motors|automobiles?|stores?|sales|centre|center|logistics|transport)\b")


def person_name(name, case: dict) -> str:
    """A person's name with the honorific the case itself gives them.

    The generic notice went to "R. Selvakumar" with no "Mr.", though the facts
    called him "Mr. R. Selvakumar". An honorific already written is kept; one
    the case's own text uses for that name is added; none is ever guessed from
    the name (validate asks for it instead)."""
    n = str(name or "").strip()
    if not n or _HONORIFIC.match(n) or _FIRMISH.search(n):
        return n
    blob = " ".join(str(v) for k, v in case.items() if isinstance(v, str) and not k.startswith("_fit"))
    m = re.search(r"\b(Mr|Mrs|Ms|Miss|Shri|Smt|Sri|Dr|Kumari)(\.?)\s+" + re.escape(n) + r"(?![\w])", blob)
    if not m:
        return n
    hon = m.group(1) + (m.group(2) or ("." if m.group(1) in ("Mr", "Mrs", "Ms", "Dr") else ""))
    return f"{hon} {n}"


def with_honorifics(case: dict) -> dict:
    """The case with each person's name carrying the honorific its text gives."""
    upd = {}
    if str(case.get("noticee_type") or "").startswith("Individual"):
        nn = person_name(case.get("noticee_name"), case)
        if nn != str(case.get("noticee_name") or "").strip():
            upd["noticee_name"] = nn
    an = person_name(case.get("attn_name"), case)
    if an != str(case.get("attn_name") or "").strip():
        upd["attn_name"] = an
    ds = case.get("directors")
    if isinstance(ds, list):
        new_ = []
        hit = False
        for d in ds:
            if isinstance(d, dict) and str(d.get("name") or "").strip():
                # "Mr. Jignesh Patel, Designated Partner": the notice adds the role
                pn = person_name(re.sub(r"(?i)\s*(?:,\s*|\(\s*)(?:designated\s+partner|partner|director)\s*\)?\s*$", "",
                                        str(d.get("name"))) or d.get("name"), case)
                if pn != str(d.get("name")).strip():
                    d = dict(d, name=pn)
                    hit = True
            new_.append(d)
        if hit:
            upd["directors"] = new_
    return dict(case, **upd) if upd else case


def noticee_block(case, kind: str = "") -> str:
    lines = []
    # Only when the user actually named a contact. Demoting whoever was listed
    # cost a renewal notice its Noticees 2 and 3 — and partners are parties to
    # the agreement, not contacts.
    company_only = (kind in CONTACT_ONLY
                    and str(case.get("noticee_type") or "").startswith("Company")
                    and str(case.get("attn_name") or "").strip() != "")
    if multi(case) and company_only:
        lines += [V(case, "noticee_name"), V(case, "noticee_address")]
        attn = contact_line(case, kind)
        named = [d.get("name") for d in rows(case, "directors") if str(d.get("name") or "").strip()]
        if not attn and named:
            d0 = rows(case, "directors")[0]
            cap0 = str(d0.get("capacity") or "").strip()
            attn = "Kind Attn.: " + str(d0.get("name")) + (f", {cap0}" if cap0 else "")
        if attn:
            lines += ["", attn]
    elif multi(case):
        lines += ([] if sole(case) else ["Noticee No. 1"]) + [V(case, "noticee_name"), V(case, "noticee_address")]
        for i, d in enumerate(rows(case, "directors"), start=2):
            if str(d.get("name") or "").strip():
                lines += ["", f"Noticee No. {i}", d["name"]]
                # The reference names the capacity and the company under each
                # director, so the block reads as a proper addressee.
                company = str(case.get("noticee_name") or "").strip()
                cap = str(d.get("capacity") or capacity(case)).strip()
                lines.append(f"{cap}, {company}" if company else cap)
                addr = str(d.get("address") or "").strip()
                if company:
                    # "Director, M/s X Pvt Ltd, 14 Industrial Area…" already has its
                    # capacity line above — printing it again doubled the line.
                    addr = re.sub(rf"^\s*(?:{re.escape(cap)}\s*,\s*)?{re.escape(company)}\s*,\s*", "",
                                  addr, flags=re.I)
                    addr = re.sub(rf"^\s*{re.escape(cap)}\s*,\s*", "", addr, flags=re.I)
                if not addr:
                    # No separate address: a director or partner is served at
                    # the firm's own address, not left without one (the
                    # hosted termination printed "None" here).
                    addr = str(case.get("noticee_address") or "").strip()
                if addr:
                    lines.append(addr)
    else:
        lines.append(V(case, "noticee_name"))
        if str(case.get("firm_name") or "").strip():
            lines.append("Proprietor, " + case["firm_name"])
        lines.append(V(case, "noticee_address"))
        attn = contact_line(case, kind)
        if attn:
            lines += ["", attn]
    code = str(case.get("dealer_code") or "").strip()
    # A cease-and-desist goes to someone CEAT has not appointed: a dealer code
    # under their name says the opposite (the hosted one carried the genuine
    # Jalandhar dealer's code, read from another row of the same table). Nor is
    # a code printed for a dealership that has ended, in a notice whose whole
    # basis is that it ended.
    if code and kind != "cnd" and not dealership_ended(kind, case):
        lines.insert(min(2, len(lines)), f"(Dealer Code: {code})")
    em = str(case.get("email") or "").strip()
    if em and _emailed(case):
        lines += ["", f"Email: {em}"]
    return "\n".join(lines)


def _emailed(case) -> bool:
    """Is email itself one of the modes of service? If not, the address shows
    no email line and a "(Copy by email to …)" line sits under the mode."""
    return "EMAIL" in str(case.get("mode") or "").upper()


def _copy_by_email(case) -> str:
    em = str(case.get("email") or "").strip()
    return f"(Copy by email to {em})" if em and not _emailed(case) else ""


def _our_ref(case) -> str:
    r = str(case.get("our_ref") or "").strip()
    r = re.sub(r"(?i)^\s*(?:our\s+)?ref(?:erence)?\.?\s*(?:no\.?)?\s*[:.-]?\s*", "", r)
    return f"Ref.: {r}" if r else ""


def _join(xs: list[str]) -> str:
    xs = [x for x in xs if x]
    if len(xs) <= 1:
        return xs[0] if xs else ""
    return ", ".join(xs[:-1]) + " and " + xs[-1]


def _dir_phrase(dirs: list[str]) -> str:
    """Noticee numbering that follows the actual count of directors, so two
    directors do not silently render as the hard-coded 'Nos. 2 and 3'."""
    if not dirs:
        return blank("director names")
    # "Mr. Jignesh Patel, Designated Partner and Mrs. Hetal Patel, Designated
    # Partner, are its designated partners" (29.12.2026): the paragraph says it
    dirs = [re.sub(r"(?i)\s*(?:,|\()\s*(?:the\s+)?(?:designated\s+partner|partner|director)\)?\s*$", "", str(d)) or d for d in dirs]
    nos = _join([str(i) for i in range(2, 2 + len(dirs))])
    word = "Noticee Nos." if len(dirs) > 1 else "Noticee No."
    return f"{word} {nos}, {_join(dirs)}"


def _one_dir(t: str, dirs: list) -> str:
    """A single director or partner "is its director", never "are its
    directors" (edge cases, 24.12.2026: the cheque and recovery notices)."""
    if len(dirs) != 1:
        return t
    t = re.sub(r"\bare its (designated partner|partner|director)s responsible", r"is its \1 responsible", t)
    t = t.replace("operations, and are liable under Section 141", "operations, and is liable under Section 141")
    return t.replace("operations, and are jointly and severally liable for the obligations",
                     "operations, and is liable for the obligations")


def _discharge(inv, chq) -> str:
    """A cheque for less than the invoiced total is a PART discharge. Saying
    'in discharge' of a liability larger than the cheque misdescribes the debt."""
    it = sum(to_float(r.get("amt")) or 0 for r in (inv or []) if isinstance(r, dict))
    ct = sum(to_float(c.get("amt")) or 0 for c in (chq or []) if isinstance(c, dict))
    return "in part discharge" if (it and ct and ct < it - 0.5) else "in discharge"


def _presented(case) -> str:
    d = fmt_date(case.get("presented_date"))
    return f" on {d}" if d else " " + blank("date of presentation")


def _drawer_phrase(case) -> str:
    """Who signed the cheque — material where the drawer is a company."""
    if not multi(case):
        return ""
    return (", issued by Noticee No. 1 under the signature of its authorised "
            "signatory/director")


def _rate(case) -> str:
    """Bare rate. The answer box often already holds "8% p.a.", and the template
    appends "% p.a." itself — which printed "@ 8% p.a.% p.a."."""
    r = str(case.get("interest") or "8").strip()
    r = re.sub(r"\s*%?\s*(p\.?\s*a\.?|per\s+annum)\s*$", "", r, flags=re.I)
    return r.rstrip("%").strip() or "8"


def _authorised_dealer(case) -> bool:
    """Was the purchase from an authorised CEAT dealer?

    The no-privity defence asserts the client did NOT buy from us or our
    authorised dealer. Asserting that when the invoice says "Authorised Dealer –
    CEAT Limited" is a false statement in a signed reply, so the block switches.
    """
    blob = " ".join(str(case.get(k) or "") for k in
                    ("dealer", "client_relation", "product", "incoming", "extra_notes"))
    # the para-wise answers too: the old check missed "…Sterling Tyre World, an
    # authorised dealer…" sitting in the reply to para 2, and the reply then
    # asserted the opposite in block C
    blob += " " + " ".join(str(p.get("text") or "") for p in rows(case, "paras"))
    if re.search(r"\bOEM\b|original equipment", blob, re.I):
        return False
    hit = re.search(r"(?<!not an )(?<!not our )authori[sz]ed\s+(?:CEAT\s+)?dealer|CEAT\s+authori[sz]ed",
                    blob, re.I)
    return bool(hit)


def _as_sentence(rel: str, case) -> str:
    """The answer box holds a fragment — "appointed as an authorised dealer in
    2021..." — which cannot simply be appended. Give it a subject."""
    r = str(rel or "").strip().rstrip(".")
    if not r:
        return ""
    if re.match(r"^(appointed|engaged|supplied|introduced|nominated|granted)\b", r, re.I):
        r = ("Noticee No. 1 was " + r[0].lower() + r[1:] if multi(case) and not sole(case)
             else "You were " + r[0].lower() + r[1:])
    else:
        r = r[0].upper() + r[1:]
    return r + "."


def you(case) -> str:
    return ("you Noticees, jointly and severally,"
            if multi(case) and not sole(case) else "you")


def _bare_clause(v) -> str:
    """'Clause 12.1(a)' and 'Cl. 12.1(a)' as '12.1(a)' — the notice supplies the word."""
    return re.sub(r"(?i)^\s*(?:clauses?|cl\.?|section|article|para(?:graph)?)\s*(?:no\.?)?\s*", "",
                  str(v or "").strip()).strip(" .,;")


_SIG_NOISE = re.compile(r"(?i)[\s,.;:–-]*\(?\b(?:authority\s+confirmed|authori[sz]ed\s+to\s+sign"
                        r"|currently\s+authori[sz]ed[^)]*|signing\s+authority[^)]*)\b\)?\.?\s*$")


def sig_name(case) -> str:
    """The signatory's name and nothing else. The hosted notices signed off as
    "Sameer Khan, Senior Manager – Legal. Authority confirmed." and as
    "Ramesh Iyer, General Manager – Legal / General Manager – Legal": the
    designation, and the console's own check, had come in with the name."""
    name = str(case.get("signatory_name") or "").strip()
    desig = str(case.get("signatory_desig") or "").strip()
    for _ in range(3):
        name = _SIG_NOISE.sub("", name).strip()
    if desig:
        name = re.sub(rf"\s*[,–-]\s*{re.escape(desig)}\s*\.?\s*$", "", name, flags=re.I).strip()
    # "Name, Some Designation" where the designation is only in the name
    name = re.sub(r"(?i)\s*,\s*(?:(?:sr\.?|senior|deputy|assistant|asst\.?|chief|head|general|joint)\s+)?"
                  r"(?:manager|general manager|head|officer|director|counsel|vice president|president)"
                  r"\b[^,]*$", "", name).strip() if desig else name
    return name.rstrip(" ,.;")


def sig_block(case, kind: str = "") -> str:
    """The sign-off as the type's approved template has it: "Yours faithfully,"
    only where CEAT's own sample notice of that type carries it."""
    name = sig_name(case)
    desig = _SIG_NOISE.sub("", str(case.get("signatory_desig") or "").strip()).strip()
    # "General Manager - Legal" typed with a hyphen: the house dash is an en dash
    desig = re.sub(r"\s+[-\u2014]\s+", " \u2013 ", desig)
    yf = "Yours faithfully,\n" if kind and T.faithfully(kind) else ""
    return (yf + "For CEAT Limited\n\n\n_________________\n"
            + (name or V(case, "signatory_name")) + "\n"
            + (desig or V(case, "signatory_desig")))


# --------------------------------------------------------------------------
# approved wording, looked up in the skill at draft time
# --------------------------------------------------------------------------
def TP(kind: str, anchor: str, fallback: str, values: dict | None = None, n: int | None = None) -> str:
    """The approved paragraph that opens with `anchor`, filled in.

    Taken from the skill's reference file so an edit there changes the notice.
    Only if the reference file no longer has it is the built-in copy used —
    and that is recorded, so the review notes can say the template drifted.
    """
    tpl = T.para(kind, anchor)
    if tpl is None:
        T.record(kind, f"paragraph beginning “{anchor}”")
        tpl = fallback
    try:
        return T.fill(tpl, values or {}, n)
    except T.MissingSlot as e:
        T.record(kind, f"paragraph beginning “{anchor}” now has a slot {{{{{e.args[0]}}}}} the app does not fill")
        return T.fill(fallback, values or {}, n)


def CL(heading: str, fallback: str, values: dict | None = None) -> str:
    """A block from clause-library.md, filled."""
    tpl = T.clause(heading)
    if tpl is None:
        T.record("clause-library", f"block “{heading}”")
        tpl = fallback
    try:
        return T.fill(tpl, values or {})
    except T.MissingSlot:
        return T.fill(fallback, values or {})


def BL(kind: str, label_: str, fallback: str, values: dict | None = None) -> str:
    """A labelled standard block from a reference file (consumer reply)."""
    tpl = T.block(kind, label_)
    if tpl is None:
        T.record(kind, f"block {label_}")
        tpl = fallback
    try:
        return T.fill(tpl, values or {})
    except T.MissingSlot:
        return T.fill(fallback, values or {})


def _clauses(s: str) -> str:
    """'Clause 9.1, 9.2 and 18.1' -> 'Clauses 9.1, 9.2 and 18.1'."""
    return re.sub(r"\bClause (\d[\d.()a-z]*(?:\s*(?:,|and|&)\s*(?:Clause\s+)?\d[\d.()a-z]*)+)",
                  r"Clauses \1", s)


_CLAUSE_LED = re.compile(r"^\s*(Clauses?\s+[\d.]+(?:\s*\([a-z0-9]+\))*(?:\s*(?:and|,)\s*[\d.]+(?:\s*\([a-z0-9]+\))*)*)"
                         r"\s*[:\-\u2013\u2014]\s+(.+)$", re.S)


def _restore_est(t: str) -> str:
    """The restoration estimate, said as a sentence and without the plant's own
    work plan ("comprising de-watering 5 days, electrical inspection 6 days…"),
    which belongs in the incident report, not in a notice to the buyer."""
    t = re.sub(r"(?i),?\s*comprising\s+[^;.]*", "", str(t or ""))
    m = re.match(r"(?i)^\s*(?:the\s+expected\s+impact\s+and\s+duration\s+is\s+)?(approximately|about|around)\s+(\d+\s*days?\s+from\s+(?:the\s+date\s+of\s+the\s+event|\d{2}\.\d{2}\.\d{4}))"
                 r"(.*)$", t, re.S)
    if m:
        t = f"The Company presently estimates that normal operations will resume {m.group(1).lower()} {m.group(2)}{m.group(3)}"
    t = re.sub(r"(?i)[;.]\s*(?:the\s+|this\s+)?estimate\s+(?:is\s+)?subject\s+to", ". This estimate is subject to", t)
    return C.end_stop(t.strip())


def clause_last(s: str) -> str:
    """"Clause 18.1(a): Hand over all goods…" reads as an extract from a
    checklist. In a letter the duty comes first and the clause after it."""
    m = _CLAUSE_LED.match(str(s or ""))
    if not m:
        return s
    m2 = re.match(r"^(.*?)(\s*[;,]\s*(?:and|or)?\s*|\.\s*)?$", m.group(2).strip(), re.S)
    body, tail_ = m2.group(1).strip(), (m2.group(2) or "")
    tail_ = tail_.strip()                    # "", ".", ";", ",", "; and", "; or"
    if tail_ and tail_ != "." and tail_[1:].strip():
        tail_ = tail_[0] + " " + tail_[1:].strip()
    return C.lower_first(body) + f" ({m.group(1)})" + tail_


def _price_step(x: str) -> str:
    """One line of the price working, in the approved notice's form."""
    def _cl(c):
        return "Clause" + c[6:]

    def label_value(rhs, src):
        m = re.match(r"(?i)^(?:the\s+)?(.{3,80}?)\s+(?:is|was|stands\s+at|works\s+out\s+to)\s+(.+)$", rhs)
        if m and ":" not in m.group(1):
            return f"{C.cap_first(m.group(1))} {src}: {m.group(2)}"
        return f"{C.cap_first(src)}: {rhs}"

    x = re.sub(r"(?i)\bvs\.?(?=\s)", "against", x)
    m = re.match(r"(?i)^[^:]*?\b(?:agreement|contract)\b[^:]*?,\s*(clause\s+[\d.]+(?:\([a-z0-9]+\))*)\s*:\s*(.+)$", x)
    if m:
        x = label_value(m.group(2), "under " + _cl(m.group(1)))
    else:
        m = re.match(r"(?i)^[^:]*?\b(?:sheet|statement|report|index|workbook|file)\b[^:]*?,\s*"
                     r"((?:for\s+the\s+)?(?:month|quarter|year|period)\s+(?:ended|ending)\s+[\d./-]+)\s*:\s*(.+)$", x)
        if m:
            per = m.group(1) if m.group(1).lower().startswith("for the") else "for the " + m.group(1)
            x = label_value(m.group(2), per)
        else:
            # "Clause 7.3 threshold: …" -> "Threshold under Clause 7.3: …"
            m = re.match(r"(?i)^(clause\s+[\d.]+(?:\([a-z0-9]+\))*)\s+([A-Za-z][^:]{2,60}):\s*(.+)$", x)
            if m:
                x = f"{C.cap_first(m.group(2))} under {_cl(m.group(1))}: {m.group(3)}"
    # "Percentage applied for this notice: 8" — the figure lost its % sign
    x = re.sub(r"(?i)^((?=.*\b(?:percent(?:age)?|rate of (?:increase|revision|change)|increase|hike|revision)\b)"
               r"[^:\d]*:\s*)(\d+(?:\.\d+)?)\s*$", r"\1\2%", x)
    x = re.sub(r"(?i)[;,]\s*(threshold|limit|trigger)\s+(crossed|met|exceeded|satisfied)\s*[:\-]\s*yes\b",
               lambda m: ", which has been " + m.group(2).lower(), x)
    x = re.sub(r"(?i)\bfor\s+(month|quarter)\s+end(ed|ing)\b", r"for the \1 end\2", x)
    x = re.sub(r"\bagainst\s+base\b(?!\s+[A-Z])", "against the base", x)    # not "Base Price"
    # the clause's paraphrases, in the register of the clause itself
    x = re.sub(r"(?i)\bhowever\s+much\s+(the\s+)?([\w-]+(?:\s+[\w-]+)?)\s+may\s+have\s+moved\b",
               lambda m: "irrespective of the extent of the movement in " + (m.group(1) or "the ") + m.group(2), x)
    x = re.sub(r"(?i)\bcan\s+take\s+effect\b", "may take effect", x)
    return x


_ABBR_SKIP = {"CEAT", "INR", "GST", "CGST", "SGST", "IGST", "TDS", "SKU", "TBR", "PCR", "OEM", "LLP", "CIN",
              "PAN", "NEFT", "RTGS", "UTR", "MSME", "HSN", "PO", "CN", "GSTIN", "NOS", "PR", "XL", "LCV", "RSS",
              "YES", "NO", "LTD", "PVT", "LR", "GRN", "SR", "DC", "MH", "WITHOUT", "PREJUDICE"}


def _expansion(abbr: str, src: str):
    """"CRMI" -> "composite Raw Material Index" when the answers spell it out."""
    rx = r"\b" + r"[\s-]+".join(f"({L}[A-Za-z]+)" for L in abbr) + r"\b"
    for m in re.finditer(rx, src, re.I):
        words = m.groups()
        if sum(w[0].isupper() for w in words) * 2 >= len(words) and not m.group(0).isupper():
            return m.group(0)
    return None


def _define_abbrevs(li: list, src: str) -> list:
    """An abbreviation used two or more times and never defined ("CRMI") is
    defined once, at its first use, from the expansion found in the answers:
    "the composite Raw Material Index (“CRMI”)". Later spellings of the name,
    and source labels such as "Raw Material Index Sheet", then read "CRMI"."""
    flat = []
    for it in li:
        if isinstance(it, tuple):
            flat.append(it[0])
            flat.extend(x for x in (it[1].get("sub") or []) if isinstance(x, str))
        else:
            flat.append(str(it))
    joined = " ".join(flat)
    for abbr in dict.fromkeys(re.findall(r"\b([A-Z]{3,6})\b", joined)):
        if abbr in _ABBR_SKIP or joined.count(abbr) < 2 or re.search(r"[“\"]" + abbr + r"[”\"]", joined):
            continue
        exp = _expansion(abbr, src) or _expansion(abbr, joined)
        if not exp:
            continue
        core_ = re.search(r"\b[A-Z][\w-]*(?:\s+[\w-]+)*$", exp)
        core_ = core_.group(0) if core_ else exp
        lead_ = exp[:len(exp) - len(core_)].strip()
        # "Composite Raw Material Index" capitalised whole: the sheet is still
        # the "Raw Material Index Sheet", so the qualifier may be left off
        # later (hosted e2e, 22.12.2026)
        w_ = core_.split()
        core_rx = (r"(?:" + re.escape(w_[0]) + r"\s+)?" + re.escape(" ".join(w_[1:]))
                   if not lead_ and len(w_) >= 3 else re.escape(core_))
        later = re.compile(r"(?:\b" + re.escape(lead_) + r"\s+)?" + core_rx
                           + r"(?:\s+(?:Sheet|Statement|Workbook|Report|Data))?\b" if lead_ else
                           r"\b" + core_rx + r"(?:\s+(?:Sheet|Statement|Workbook|Report|Data))?\b")
        # The name as written (any case), with a plain "(CRMI)" after it taken
        # as the definition and only quoted: it was defined a second time,
        # "… Index (“CRMI”) (CRMI)" (hosted e2e, 22.12.2026).
        first = re.compile(r"(?i:(" + re.escape(exp) + r"))(?:\s*\(\s*" + abbr + r"\s*\))?|\b" + abbr + r"\b")
        state = {"done": False}

        def fix(t):
            if not state["done"]:
                m = first.search(t)
                if not m:
                    return t
                state["done"] = True
                head_ = t[:m.start()] + f"{m.group(1) or exp} (“{abbr}”)"
                return head_ + later.sub(abbr, t[m.end():])
            return later.sub(abbr, t)

        out = []
        for it in li:
            if isinstance(it, tuple):
                lead = fix(it[0])
                d_ = dict(it[1])
                if d_.get("sub"):
                    d_["sub"] = [fix(x) if isinstance(x, str) else x for x in d_["sub"]]
                out.append((lead, d_))
            else:
                out.append(fix(it))
        li = out
    return li


def _frag(s: str) -> str:
    """A list item or a clause that continues the sentence before it: polished,
    but not capitalised and not given a full stop of its own."""
    return C.polish(C.house_dates(C.tidy(_clauses(clause_last(s)))), sentence=False)


def _final(s: str) -> str:
    """Last pass over every paragraph: house dates, clause plurals, punctuation
    and capitalisation. Nothing reaches the page without going through here."""
    return C.polish(C.house_dates(C.tidy(_clauses(s))))


_SCHED_UNIT = re.compile(r"(?i)\b(claim|invoice|order|transaction|consignment)s?\b")


def schedule_unit(case: dict, unit: str = "") -> str:
    """What the Schedule's rows are — "claims", "invoices" — from the facts,
    so the notice does not call 19 warranty claims "items"."""
    if unit:
        return unit
    m = _SCHED_UNIT.search(" ".join(str(case.get(k) or "") for k in
                                    ("facts", "breach_facts", "obligation")))
    return m.group(1).lower() + "s" if m else ""


_CAPS_WORD = re.compile(r"[A-Z]{2,}(?:['\u2019-][A-Z]+)*")
_KEEP_CAPS = {"CEAT", "GST", "TDS", "NEFT", "RTGS", "UTR", "LLP", "INR", "FIR", "NH", "TBR", "PCR", "LCV", "OEM", "SKU",
              "UPI", "PAN", "CN", "DN", "PO", "LR", "GR", "SAP", "MRP", "MIDC", "GIDC", "SIDCO", "II", "III", "IV"}


def remark(text, case: dict) -> str:
    """A Schedule remark as the notice says it: "LOST IN GODOWN FIRE
    21.11.2026; lying at the Transporter's Khurda transit godown on 21.11.2026"
    -> "lost in godown fire 21.11.2026; lying at your Khurda transit godown"
    (round six). Capitals only where the rest of the matter has them, one date
    once in a cell, and the other side is "you"."""
    t = re.sub(r"\s+", " ", C.house_dates(str(text or ""))).strip()
    if not t:
        return t
    parts = re.split(r"\s*;\s*", t)
    seen_case = None
    out = []
    for k, x in enumerate(parts):
        ws = [w for w in re.findall(r"[A-Za-z][A-Za-z'\u2019-]*", x) if len(w) > 1]
        shout = [w for w in ws if _CAPS_WORD.fullmatch(w) and w not in _KEEP_CAPS]
        if len(shout) >= 2 and len(shout) >= 0.6 * len([w for w in ws if w not in _KEEP_CAPS]):
            if seen_case is None:
                blob = " ".join(str(v) for kk, v in case.items() if isinstance(v, str) and kk != "_narrative")
                blob += " " + " ".join(p_ for r_ in rows(case, "schedule") for p_ in [str(r_.get("finding") or "")])
                # a name is a word capitalised in the middle of a sentence
                seen_case = {m.group(1).lower(): m.group(1) for m in re.finditer(r"(?<=[a-z,] )([A-Z][a-z]{2,})\b", blob)}
            x = re.sub(r"[A-Za-z][A-Za-z'\u2019-]*", lambda m: m.group(0) if (
                m.group(0) in _KEEP_CAPS or not _CAPS_WORD.fullmatch(m.group(0)) or re.search(
                    r"[\d/]$", x[:m.start()]) or re.match(r"[\d/]", x[m.end():])) else
                seen_case.get(m.group(0).lower(), m.group(0).lower()), x)
            if k == 0:
                x = C.cap_first(x)
        out.append(x)
    t = "; ".join(out)
    first = {}
    def once(m):
        d = m.group(2)
        if d in first:
            return ""
        first[d] = True
        return m.group(0)
    t = re.sub(r"(\s*,?\s*(?:(?:on|dated|as\s+on)\s+)?)(\d{2}\.\d{2}\.\d{4})", once, t)
    t = re.sub(r"\s+([;,.])", r"\1", t)
    return re.sub(r"(?:;\s*)+$", "", C.house_you(t)[0]).strip()


def schedule_parts(case: dict, unit: str = "") -> dict | None:
    """The item-by-item particulars as a Schedule with a total. For a notice
    that rests on 19 false claims or a run of unpaid invoices, these are the
    evidence — a sentence saying "19 claims" is not.

    ref      the sentence that points to the Schedule
    summary  "in 4 claims, …" per finding, when the rows carry more than one
    table    the Schedule itself; table["annex"] when it goes after the signature
    """
    sched = [r for r in rows(case, "schedule") if str(r.get("ref") or "").strip()]
    if not sched:
        return None
    unit = schedule_unit(case, unit)
    total = sum(to_float(r.get("amt")) or 0 for r in sched)
    groups: dict[str, list] = {}
    for r in sched:
        key = str(r.get("finding") or "").strip()
        if key:
            groups.setdefault(key, []).append(to_float(r.get("amt")) or 0)
    body = [[r.get("ref") or blank("reference"), fmt_date(r.get("date")) or "—",
             fmt_amount(r.get("amt")) or "—", remark(r.get("finding"), case) or "—"] for r in sched]
    summary = []
    if len(groups) > 1:
        # "in 4 claims, the serial number had been buffed; in 4 claims, …" — the
        # reader should not have to count the rows themselves.
        one = (unit or "cases")[:-1]
        summary = [f"in {len(v)} {one if len(v) == 1 else unit or 'cases'}, {C.lower_first(k)}"
                   for k, v in groups.items()]
    n = len(sched)
    if n > ANNEX_AFTER:
        # A long schedule goes after the signature, as the approved termination
        # notice has it; the body says where to find it.
        return dict(ref=f"The particulars of each of the {n} {unit or 'items'} are set out in the "
                        "Schedule annexed to this notice, which forms part of it.",
                    summary=summary,
                    table=dict(annex=True, n=n, unit=unit or "items",
                               head=["Sr.", "Reference", "Date", "Amount (INR)", "Finding / remark"],
                               rows=[[str(i)] + r for i, r in enumerate(body, 1)]
                               + ([["Total", "", "", fmt_amount(total), ""]] if total else [])))
    if total:
        body.append(["Total", "", fmt_amount(total), ""])
    return dict(ref="The particulars are set out in the Schedule below, which forms part of this notice:",
                summary=summary,
                table=dict(head=["Reference", "Date", "Amount (INR)", "Finding / remark"], rows=body))


def place_schedule(li: list, annex: list, case: dict, unit: str = "") -> None:
    """The Schedule reference, with its summary as one point per finding (as
    the approved termination notice lays it out), and the Schedule itself —
    inline when short, after the signature when long."""
    p = schedule_parts(case, unit)
    if not p:
        return
    if not p["table"].get("annex"):
        # six rows or fewer sit right under the reference; counting them again
        # in a summary only repeats the table
        li.append((p["ref"], p["table"]))
        return
    if p["summary"]:
        li.append((C.strip_end(p["ref"]) + ". In summary:",
                   dict(sub=[_frag(x) for x in C.punctuate(p["summary"], last=".")])))
    else:
        li.append(p["ref"])
    annex.append(p["table"])


ANNEX_AFTER = 6     # rows; a longer schedule is annexed after the signature


def discount_para(case: dict, demanded, kind: str = "") -> str:
    """The early payment discount, where CEAT has offered one.

    Every figure here is calculated from the sum demanded, so the discounted
    amount cannot disagree with the principal on the page — the reason this is
    not simply another free-text answer. A Section 138 notice never gets one:
    the statutory demand must be for the cheque amount.
    """
    if kind == "s138":
        return ""
    d = SCHEMA.discount(case, demanded)
    if not d or d.get("bad") or d.get("net") is None:
        return ""                       # validate.py reports why
    base = to_float(demanded)
    pct = d["pct"] if d["pct"] is not None else (d["off"] / base * 100.0 if base else 0)
    pct_txt = (f"{pct:g}%" if abs(pct - round(pct)) < 0.005 else f"{pct:.2f}%")
    # The offer runs from receipt, as the demand does: "on or before
    # 20.12.2026" on a notice dated 16.12.2026 and sent by post could lapse
    # before it arrived (final fix list, round four). The days are the
    # difference between the date entered and the notice date.
    n_off = SCHEMA.discount_days(case)
    days_txt = (f"{n_off} ({NORM._num_words(n_off).lower()}) {'day' if n_off == 1 else 'days'}" if n_off
                else blank("period the offer is open"))
    return CL("Early payment discount",
              "Without prejudice to the Company's rights and remedies, and without in any manner "
              "admitting or reducing the liability stated above, the Company is willing to accept "
              "INR {{DISCOUNT_NET_FIGURES}} ({{DISCOUNT_NET_WORDS}}) in full and final settlement of "
              "the said principal sum and all interest thereon, being a reduction of INR "
              "{{DISCOUNT_OFF_FIGURES}} ({{DISCOUNT_PERCENT}}), provided the said amount is received by "
              "the Company within {{DISCOUNT_DAYS}} of receipt of this notice. If the said amount is not "
              "so received, this offer shall stand withdrawn without further intimation and the "
              "Company's demand for the full sum of INR {{AMOUNT_FIGURES}}, together with interest, "
              "shall stand.",
              dict(DISCOUNT_NET_FIGURES=fmt_amount(d["net"]) + "/-",
                   DISCOUNT_NET_WORDS=to_words(d["net"]),
                   DISCOUNT_OFF_FIGURES=fmt_amount(d["off"]) + "/-",
                   DISCOUNT_PERCENT=pct_txt,
                   DISCOUNT_DAYS=days_txt,
                   AMOUNT_FIGURES=fmt_amount(base) + "/-"))


_LINE_OF_BUSINESS = (
    (r"transport|carriage|carrier|logistic|roadline|freight|haulage|fleet", "the business of transportation of goods"),
    (r"carrying\s+and\s+forwarding|c\s*&\s*f|forwarding\s+agent|warehous|depot",
     "the business of carrying and forwarding and warehousing of goods"),
    (r"job\s*work|retread|contract\s+manufactur|conversion", "the business of job work and processing"),
)


def line_of_business(case: dict, goods: str) -> str:
    """"engaged in the business of …", by what the agreement says they do. A
    transporter is not in the business of purchase and sale of tyres."""
    blob = " ".join(str(case.get(k) or "") for k in ("agreement_name", "subject_of", "relationship",
                                                     "noticee_name"))
    for rx, phrase in _LINE_OF_BUSINESS:
        if re.search(rx, blob, re.I):
            return phrase
    return f"the business of purchase and sale of {goods}"


def is_llp(case: dict) -> bool:
    """A limited liability partnership: by the type chosen, or the name."""
    return (str(case.get("noticee_type") or "").startswith("LLP")
            or bool(re.search(r"\bLLP\b|limited\s+liability\s+partnership", str(case.get("noticee_name") or ""),
                              re.I)))


def _llpin(case: dict) -> str:
    c = str(case.get("noticee_cin") or "").strip()
    return f" (LLPIN {c})" if c and is_llp(case) else ""


def _cin(case: dict) -> str:
    c = str(case.get("noticee_cin") or "").strip()
    return f" (CIN {c})" if c and not is_llp(case) else ""


def company_kind(case: dict) -> str:
    """"a company incorporated under the Companies Act, 2013 (CIN …)" when the CIN
    gives the year of incorporation; "a company registered in India" otherwise.
    Section 7 of the 2013 Act came into force on 01.04.2014."""
    c = str(case.get("noticee_cin") or "").strip().upper()
    m = re.match(r"^[LU]\d{5}[A-Z]{2}(\d{4})[A-Z]{3}\d{6}$", c)
    if not m:
        return "a company registered in India"
    act = "2013" if int(m.group(1)) >= 2014 else "1956"
    return f"a company incorporated under the Companies Act, {act} (CIN {c})"


def parties_para(case: dict, goods: str = "the Products", business: bool = True) -> str:
    """Who the noticee is — the paragraph the cheque and recovery notices have
    always carried and the contract notices did not, which is how a
    partnership and its partners' joint and several liability disappeared."""
    typ = str(case.get("noticee_type") or "")
    dirs = [d.get("name", "") for d in rows(case, "directors") if d.get("name")]
    # One director is "is its director", two are "are its directors". The
    # paragraph used to say "Mr. Bhanwar Singh, are its directors" on a company
    # with a single director on the record.
    one = len(dirs) == 1
    be, dword, pword = ("is", "director", "partner") if one else ("are", "directors", "partners")
    biz = line_of_business(case, goods)
    if not business and biz.startswith("the business of purchase and sale"):
        # A buyer under a supply agreement is not a dealer: say nothing rather
        # than "engaged in the business of purchase and sale of the Products".
        biz = ""
    eng = f", engaged in {biz}" if biz else ""
    if is_llp(case):
        # Not a firm: an LLP partner is not liable for the LLP's obligations
        # (LLP Act, 2008, s. 27-28), so no "jointly and severally liable".
        dp = "designated partner" if one else "designated partners"
        return (_that_you(case) + f"{V(case,'noticee_name')}{_llpin(case)}, are a limited liability "
                f"partnership incorporated under the Limited Liability Partnership Act, 2008{eng}"
                + (f"; and {_dir_phrase(dirs)}, {be} its {dp} responsible for its management and "
                   "day-to-day operations." if dirs else "."))
    if typ.startswith("Partnership"):
        return (_that_you(case) + f"{V(case,'noticee_name')}, are a partnership firm "
                f"registered under the Indian Partnership Act, 1932{eng}"
                + (f"; and {_dir_phrase(dirs)}, {be} its {pword} responsible for its management and "
                   "day-to-day operations, and "
                   + ("is liable" if one else "are jointly and severally liable")
                   + " for the obligations of the said firm." if dirs else "."))
    if typ.startswith("Company"):
        return (_that_you(case) + f"{V(case,'noticee_name')}, are {company_kind(case)}{eng}"
                + (f"; and {_dir_phrase(dirs)}, {be} its {dword} responsible for its management "
                   "and day-to-day operations." if dirs else "."))
    return CL("Noticee — individual",
              "That you are the sole proprietor and the person in control and management of the "
              "proprietorship concern {{FIRM_NAME}}, having your office and residential address at "
              "{{ADDRESS}}, engaged in the business of purchase and sale of Goods.",
              dict(FIRM_NAME=V(case, "firm_name", "firm name"),
                   ADDRESS=V(case, "noticee_address"))).replace(
        ", engaged in the business of purchase and sale of Goods", eng).replace(
        # Only the address of the business is known; calling it the proprietor's
        # residence is a fact nobody gave.
        "having your office and residential address at", "carrying on business at")


def _pct(row: dict) -> str:
    """The % change cell: as given, or worked out from the two prices."""
    p = str(row.get("pct") or "").strip()
    if p:
        return p if p.endswith("%") else p + "%"
    o, n = to_float(row.get("old")), to_float(row.get("nw"))
    if o and n:
        return f"{(n - o) / o * 100:+.1f}%"
    return "—"


def reg_city(ro: str) -> str:
    m = re.search(r"([A-Z][a-z]+)\s*[–-]\s*\d{6}", ro)
    return m.group(1) if m else "Mumbai"


def _prior_para(kind: str, case: dict, note) -> str:
    """The clause library's prior-notice block, when an earlier notice exists."""
    if not str(case.get("prior") or "").lower().startswith("y"):
        return ""
    pd_ = fmt_date(case.get("prior_date"))
    pref = C.strip_end(C.clean(case.get("prior_ref")))
    cur = C.strip_end(C.clean(case.get("current_instrument")))
    # The answer is often a whole sentence ("This notice is confined to the
    # invoices … and does not repeat the demand …"). The template already says
    # "This notice pertains solely to", so keep only what it pertains to.
    cur = re.sub(r"(?i)^(?:this|the present|the current)\s+notice\s+(?:is\s+)?(?:confined|limited|restricted|"
                 r"pertains|relates|covers|is|deals)\s*(?:solely|only|strictly)?\s*(?:to|with)?\s*(?:only\s+)?", "", cur)
    cur = re.sub(r"(?i)^(?:covers|concerns)\s+(?:only\s+)?", "", cur)
    cur = re.split(r"(?i),?\s+and\s+(?:does|do|shall|will)\s+not\b", cur)[0].strip()
    # "Notice dated 20.06.2026 under Section 138 … in respect of cheque no. 004512,
    # which was issued against …" — the template names the notice and its date
    # itself, so keep what the notice was about.
    pref = re.sub(r"(?i)^(?:our\s+|the\s+|a\s+)?(?:legal\s+|demand\s+|earlier\s+|prior\s+)?notice\s+dated\s+"
                  r"[\d./-]+\s*(?:(?:under|u/s)\b.*?\s+)?(?:in\s+respect\s+of|regarding|for|concerning|covering)\s+",
                  "", pref)
    pref = re.sub(r"(?i),?\s+which\s+(?:was|were)\s+", " ", pref)
    if re.match(r"(?i)(?:dishonoured|bounced|returned|unpaid|outstanding|cheques?|invoices?|dues|breach)\b", pref):
        pref = "the " + C.lower_first(pref)
    if not cur:
        cur = {"s138": "the dishonoured cheque(s) described above",
               "recovery": "the outstanding dues set out in the Statement of Account above",
               "breach": "the breach described above"}.get(kind, "the matter described above")
    if not pd_ or not pref:
        note("An earlier notice was reported, but its date or what it covered is missing, so the "
             "prior-notice paragraph could not be added. Give both to include it.")
        return ""
    # A reminder is not a separate notice. Treating one as such produced a
    # paragraph saying the demand "does not include" the very sum demanded.
    if re.search(r"remind|follow[- ]?up|email|e-mail|whatsapp|call|letter of demand", pref, re.I):
        note("What was described as an earlier notice reads as a reminder "
             f"(“{pref[:60]}…”). Reminders are not excluded from this demand, so the "
             "prior-notice paragraph was left out and the reminders are recited in the facts "
             "instead. If a formal notice was in fact issued for a different amount, say which "
             "amount it covered.")
        return ""
    return CL("Prior notice reference",
              "This notice pertains solely to {{CURRENT_INSTRUMENT_OR_BREACH}} and the amount/relief "
              "claimed herein does not include {{PRIOR_INSTRUMENT_OR_BREACH}}, which is the subject of "
              "our separate notice dated {{PRIOR_NOTICE_DATE}}. Nothing in this notice affects the "
              "Company's rights in respect of that separate matter, all of which are expressly reserved.",
              dict(CURRENT_INSTRUMENT_OR_BREACH=C.lower_first(cur),
                   PRIOR_INSTRUMENT_OR_BREACH=C.lower_first(pref), PRIOR_NOTICE_DATE=pd_))


_COURTS_AT = re.compile(r"(?i)\bcourts?\s+(?:of\s+competent\s+jurisdiction\s+)?(?:at|in|of)\s+(?:the\s+)?(?:city\s+of\s+)?")


def court_place(v) -> str:
    """The bare place out of the jurisdiction answer. The reading step gives
    the clause's whole sentence as often as the place, and "the courts at
    Mumbai shall have exclusive jurisdiction" printed as "the jurisdiction of
    the courts at Mumbai shall have" (hosted check, 24.12.2026)."""
    t = re.sub(r"\s+", " ", str(v or "")).strip()
    t = re.sub(r"(?i)[,;(]?\s*(?:under\s+|as\s+per\s+|per\s+|in\s+terms\s+of\s+)?clause\s+\d[\d.]*(?:\([a-z0-9]+\))*\)?", "", t)
    m = _COURTS_AT.search(t)
    if m:
        t = t[m.end():]
    t = re.split(r"(?i)\s+(?:(?:alone|only)\s+)?(?:shall|will|have|has|to\s+have|having)\b", t, maxsplit=1)[0]
    t = re.sub(r"(?i)^\s*subject\s+to\s+(?:the\s+)?|\s+(?:alone|only)\s*$", "", t)
    t = re.sub(r"(?i)\(?\b(?:exclusive|sole)\b(?:\s+jurisdiction)?\)?|(?:^|\s+)(?:the\s+)?courts?$|\s+jurisdiction$", "", t)
    return re.sub(r"\s{2,}", " ", t).strip(" ,;.")


def _jurisdiction(place: str, opener: bool = True) -> str:
    t = CL("Jurisdiction",
           "Without prejudice to the Company's other rights, any legal proceedings arising out of or "
           "in connection with this notice shall be subject to the jurisdiction of the courts at "
           "{{JURISDICTION_PLACE}}.", dict(JURISDICTION_PLACE=place))
    if not opener:
        t = re.sub(r"^Without prejudice to the Company['\u2019]s other rights,\s*any\b", "Any", t)
    return t


def _breaches(t: str) -> str:
    """"the aforesaid breach" -> "the aforesaid breaches", with its verb."""
    verb = {"is": "are", "has": "have", "was": "were", "continues": "continue", "subsists": "subsist", "remains": "remain"}
    return re.sub(r"\b([Tt]he|[Ss]aid|[Aa]foresaid)(\s+(?:said|aforesaid))?\s+breach\b(?!\s+of\b)(?:(\s+)(is|has|was|continues|subsists|remains)\b)?",
                  lambda m: m.group(1) + (m.group(2) or "") + " breaches" + ((m.group(3) + verb[m.group(4)]) if m.group(4) else ""),
                  str(t or ""))


def one_forum(li: list, place: str) -> list:
    """Sentences that only name the courts the closing paragraph names again
    ("Proceedings, if required, are contemplated before the courts at
    Coimbatore."), taken out of the body in place. Returns what was removed."""
    # only filler between "proceedings" and the courts: what the proceedings are
    # for, or that the courts have exclusive jurisdiction, is not a repetition
    filler = (r"(?:if|where|when|as|and|required|necessary|needed|any|are|is|will|shall|would|may|be|being|to|contemplated|proposed|filed|"
              r"initiated|instituted|commenced|brought|taken|pursued|lie|subject|against|you)")
    rx = re.compile(r"(?i)^(?:(?:any|all|such|the|legal|civil|court|said|further)\s+)*(?:proceedings?|suits?|actions?)(?:,?\s+" + filler
                    + r")*,?\s+(?:before|in|to|of)?\s*(?:the\s+)?(?:jurisdiction\s+of\s+(?:the\s+)?)?(?:competent\s+|appropriate\s+)?"
                    r"courts?\s+(?:at|in|of)\s+" + re.escape(place) + r"\s*\.?$")
    gone = []
    for i, x in enumerate(li):
        if not isinstance(x, str):
            continue
        parts = C.sentences(x)
        keep = [y for y in parts if not rx.match(y.strip())]
        if keep and len(keep) < len(parts):
            gone += [y for y in parts if y not in keep]
            li[i] = " ".join(keep)
    return gone


# Where the agreement sends disputes to arbitration the notice does too, and
# does not threaten the courts in its place (testers' decision for every type,
# 28.12.2026). A cheque prosecution, a trade mark suit and a consumer complaint
# are not disputes under the agreement and are left alone.
ARB_KINDS = ("recovery", "breach", "termination", "renewal", "price", "fm", "generic")
_THREAT_V = (r"(?:initiate|institute|commence|take|file|pursue|start)\s+(?:such\s+|any\s+|all\s+)?(?:appropriate\s+|necessary\s+|"
             r"suitable\s+|further\s+)?(?:(?P<crim1>civil\s+(?:and|as\s+well\s+as|and/or)\s+criminal)\s+)?(?:legal\s+|civil\s+|"
             r"court\s+|recovery\s+)*(?:proceedings?|action|suits?)(?P<crim2>,?\s+civil\s+as\s+well\s+as\s+criminal,?)?"
             r"(?:\s+(?:before|in)\s+(?:the\s+)?(?:competent\s+|appropriate\s+)?(?:courts?|forum)(?:\s+(?:at|in|of)\s+"
             r"[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?|\s+of\s+competent\s+jurisdiction)?)?(?:\s+against\s+you)?"
             r"(?:\s+as\s+(?:it|the\s+Company)\s+may\s+be\s+advised)?")
_COURT_THREAT = re.compile(r"(?P<subj>\b[Tt]he\s+Company\s+(?:(?:will|shall|may|would|can)\s+)(?:be\s+(?:constrained|compelled|forced|"
                     r"entitled|at\s+liberty)\s+to\s+)?)?(?<![a-z])" + _THREAT_V)
_AGR_NAMED = re.compile(r"\b((?:[A-Z][A-Za-z&-]+\s+(?:and\s+|of\s+)?){1,6}Agreement)\b")


def arb_clause(case: dict, said: str = "") -> str:
    """"Clause 20.1 of the Agreement" — the arbitration clause as this notice
    refers to it, or "" when the agreement has none."""
    dc = str(case.get("dispute_clause") or "").strip()
    if not dc or re.match(r"(?i)(?:no|none|nil|n/?a)\b", dc):
        return ""
    m = re.search(_CLAUSE_NO, dc)
    if re.search(r"(?i)[(\u201c\"]the\s+Agreement[)\u201d\"]", said):
        agr = "the Agreement"
    else:
        nm = str(case.get("agreement_name") or "").strip()
        if not nm:
            mm = _AGR_NAMED.search(said) or _AGR_NAMED.search(
                " ".join(str(case.get(k) or "") for k in ("relationship", "gen_facts", "background")))
            nm = re.sub(r"^(?:Under|The|This|By|In)\s+(?:the\s+)?", "", mm.group(1)) if mm else ""
        agr = ("the " + re.sub(r"(?i)^the\s+", "", nm)) if nm else "the agreement between the parties"
    return (f"Clause {m.group(0)} of {agr}" if m else f"the arbitration clause of {agr}")


def arbitrate(t: str, ref: str) -> str:
    """A threat of legal proceedings -> a reference to arbitration."""
    def one(m):
        crim = m.group("crim1") or m.group("crim2")
        lead = m.group("subj") or ""
        if lead:
            lead = ("The" if lead[0] == "T" else "the") + " Company shall "
        out = f"{lead}refer the dispute to arbitration in terms of {ref}"
        if crim:
            out += ", and " + ("shall " if lead else "") + "initiate appropriate criminal proceedings against you"
        rest = m.string[m.end():]
        if re.match(r"\s+(?:at|entirely)\s+", rest):
            out += ","
        elif re.match(r"\s+(?:for|to\s+recover)\b", rest):
            out += ", including"
        return out
    return _COURT_THREAT.sub(one, t)


def _arbitrate_all(li: list, case: dict, kind: str, note) -> bool:
    """The whole body turned to arbitration; True when a threat was replaced."""
    if kind not in ARB_KINDS or not arb_clause(case):
        return False
    said = " ".join(x if isinstance(x, str) else str(x[0]) for x in li)
    ref = arb_clause(case, said)
    hit = False
    for i, x in enumerate(li):
        if isinstance(x, str):
            y = arbitrate(x, ref)
            if y != x:
                li[i], hit = (Whole(y) if isinstance(x, Whole) else y), True
        elif isinstance(x, tuple):
            head = arbitrate(x[0], ref)
            lay = dict(x[1])
            if lay.get("sub"):
                lay["sub"] = [arbitrate(z, ref) for z in lay["sub"]]
            if head != x[0] or lay.get("sub") != x[1].get("sub"):
                li[i], hit = (head, lay), True
    if hit:
        note(f"The agreement refers disputes to arbitration, so the notice says the Company will refer the dispute "
             f"to arbitration under {ref} instead of threatening court proceedings.")
    return hit


def dealer_status(case: dict) -> str:
    """'Yes' / 'No' / 'Not sure' — asked directly now; the old keyword guess is
    only a fallback, and it reads the para-wise answers too."""
    v = str(case.get("dealer_authorised") or "").strip()
    if v in ("Yes", "No", "Not sure"):
        return v
    if re.match(r"(?i)(y|true|1)\b", v):
        return "Yes"
    if re.match(r"(?i)(n|false|0)\b", v) and not v.lower().startswith("not"):
        return "No"
    return "Yes" if _authorised_dealer(case) else "Not sure"


_AUTH_DEALER = (r"(?:(?:an?|our|the|your|its|the\s+Company['\u2019]s|CEAT['\u2019]s)\s+)?(?:duly\s+)?authori[sz]ed\s+(?:CEAT\s+)?dealer"
                r"(?:\s+(?:of|for)\s+(?:CEAT(?:\s+Limited)?|the\s+Company|our\s+Products|us))?")
_SELF_DESCRIBED = "describes itself as an authorised dealer of the Company"


def dealer_voice(text: str, case: dict) -> tuple[str, list]:
    """(the answer, sentences still at odds). Paragraph C says the dealer
    "describes itself as an authorised dealer"; paragraph 1 of the same letter
    said "our records identify" it as one (29.12.2026). CEAT's defence is that
    the sale was one step removed, so every mention takes the first form. What
    the Said Notice or the other side says is reported as they said it."""
    if dealer_status(case) == "No":
        return text, []
    full = C.strip_end(C.clean(case.get("dealer")))
    core = re.sub(r"(?i)^m/s\.?\s+", "", full.split(",")[0]).strip()
    if len(core) < 4:
        return text, []
    place = full.split(",", 1)[1].strip() if "," in full else ""
    nm = r"(?:M/s\.?\s+)?" + re.escape(core).replace(r"\ ", r"\s+") + (r"(?:,?\s+" + re.escape(place) + r")?" if place else "")
    who = r"(?P<who>" + nm + r"|the\s+(?:said\s+)?dealer)"
    out, odd = [], []
    for x in C.sentences(text):
        if re.search("(?i)" + who + r"\s+(?:is|was|has\s+been)\s+(?:duly\s+)?(?:authori[sz]ed|appointed)\s+by\s+(?:us|CEAT|the\s+Company)\b", x) \
                and not re.match(r"(?i)\W*(?:the\s+said\s+notice|your\s+client|you\b|it\s+is\s+alleged)", x):
            odd.append(x)
            out.append(x)
            continue
        if (not re.search(r"(?i)\bauthori[sz]ed\s+(?:CEAT\s+)?dealer\b", x) or not re.search("(?i)" + who, x)
                or re.search(r"(?i)describes\s+itself|\bnot\s+(?:an?|our|the)\s+authori[sz]ed", x)
                or re.match(r"(?i)\W*(?:(?:in|as\s+per|according\s+to)\s+)?(?:the\s+said\s+notice|your\s+client|you\b|it\s+is\s+alleged|the\s+allegation)", x)):
            out.append(x)
            continue
        def cap(m):
            w = m.group("who")
            return (w[0].upper() if not m.start() else w[0].lower() if w.lower().startswith("the ") else w[0]) + w[1:] \
                + " " + _SELF_DESCRIBED
        # "Our records show X as our dealer and invoice 12 dated …": two facts
        two = re.match(r"(?i)^((?:our|the|CEAT['\u2019]?s?)\s+(?:\w+\s+){0,2}?(?:records?|documents?)\s+\w+\s+)" + who + r"\s+as\s+"
                       + _AUTH_DEALER + r"\s+and\s+(?=(?:the\s+|an?\s+)?(?:tax\s+)?(?:invoices?|claims?|suppl(?:y|ies)|sales?|tyres?)\b)(.+)$", x)
        if two:
            out += [C.cap_first(two.group("who")) + " " + _SELF_DESCRIBED + ".", two.group(1) + two.group(two.lastindex)]
            continue
        y = re.sub(r"(?i)^(?:(?:as\s+per|per|according\s+to)\s+[^,]{3,40},\s*)?(?:[^.;,]{0,60}?\b(?:records?|documents?|we|company|CEAT(?:\s+Limited)?|"
                   r"invoice)\b[^.;,]{0,30}?\s(?:identif\w+|shows?|confirms?|records?|lists?|describes?|recogni[sz]es?|acknowledges?|treats?|"
                   r"names?|reflects?|indicates?|accepts?|admits?|states?)\s+(?:that\s+)?)" + who
                   + r"\s+(?:as|is|was|has\s+been|to\s+be|being)\s+(?:listed\s+as\s+|registered\s+as\s+)?" + _AUTH_DEALER, cap, x)
        y = y if y != x else re.sub("(?i)" + who + r"\s+(?:is|was|has\s+been)\s+(?:also\s+)?(?:(?:described|shown|named|identified|recorded|"
                                    r"listed|registered|appointed)\b[^.;,]{0,60}?\bas\s+)?" + _AUTH_DEALER, cap, x)
        y = y if y != x else re.sub("(?i)" + who + r"\s*(?:,|\()\s*(?:(?:which|who)\s+(?:is|was)\s+|being\s+)?" + _AUTH_DEALER + r"\)?(,?)",
                                    lambda m: m.group("who") + ", which " + _SELF_DESCRIBED + m.group(m.lastindex), x)
        y = y if y != x else re.sub("(?i)" + _AUTH_DEALER + r",?\s+" + who, lambda m: m.group("who"), x)
        if y == x:
            odd.append(x)
        out.append(y)
    return (" ".join(out), odd) if out else (text, odd)


def _said_already(answer: str, record: str) -> tuple[str, list]:
    """(the answer without sentences the "For the record" paragraph states in
    the same words, those sentences). An answer is never emptied."""
    key = lambda x: re.sub(r"\W+", " ", C.finish(x, "consumer")).strip().lower()                    # noqa: E731
    have = {key(x) for x in C.sentences(re.sub(r"^For the record:\s*", "", record or ""))}
    parts = C.sentences(answer or "")
    gone = [x for x in parts if len(x) >= 40 and key(x) in have]
    if not gone or len(gone) == len(parts):
        return answer, []
    return " ".join(x for x in parts if x not in gone), gone


ADMIT_PHRASE = "admit only to the limited extent stated below and deny the remainder"
_NO_RECORD = re.compile(r"(?i)\bno\s+(?:ceat\s+|such\s+)?records?\s+(?:is\s+|was\s+|were\s+)?"
                        r"(?:found|available|traced|exists?)\b\s*((?:of|for|regarding|about|in respect of|"
                        r"supporting|answering)\b(?:[^.;]|\.(?=\d|\w\.|\s*\d))*)?[.;]?")


def part_accepted(case: dict, insp: str = "") -> bool:
    """Was any part of the claim accepted? Then a summary may not say the claim
    is not eligible — only the part not accepted is."""
    # "claim not accepted", "no pro-rata allowed", "rejected — not approved": a
    # refusal names the same words, and is taken out before looking.
    said = re.sub(r"(?i)\b(?:not|no|never|nor|neither|cannot\s+be|could\s+not\s+be|is\s+not|was\s+not|were\s+not)\s+"
                  r"(?:\w+\s+){0,2}?(?:accepted|approved|allowed|admitted|pro[- ]?rata|replacement|granted|offered|"
                  r"issued|eligible)\w*(?:\s+(?:basis\s+)?(?:is\s+|was\s+)?(?:accepted|approved|allowed|granted|"
                  r"offered|given|issued))?", " ", insp or "")
    said = re.sub(r"(?i)\b(?:accepted|approved|allowed)\s*[:—–-]?\s*(?:no|nil|none)\b", " ", said)
    if re.search(r"(?i)\baccepted\b|\bapproved\b|\ballowed\b|\bpro[- ]?rata\b|replacement\s+(?:offered|"
                 r"granted|given|issued)|credit\s+note\s+(?:no\.?\s*\S+\s+)?(?:has\s+been\s+)?issued", said):
        return True
    for r in rows(case, "demands"):
        if re.match(r"(?i)\s*(?:conced|admit|accept|agree|partly|in part)", str(r.get("stance") or "")):
            return True
    return False


_NO_DEFECT = re.compile(r"(?i)\bno\s+manufactur\w*\s+defect|\bnot\s+(?:a\s+|due\s+to\s+(?:a\s+)?)?manufactur\w*\s+defect|"
                        r"\b(?:impact|cuts?|punctured?|puncture|misuse|over-?load\w*|under-?inflat\w*|abuse)\b")
_DEFECT_FOUND = re.compile(r"(?i)\bmanufactur\w*\s+defect\s+(?:is\s+|was\s+|has\s+been\s+)?(?:found|observed|noted|"
                           r"confirmed|established|accepted)\b")


def governing_act_para(case: dict, insp: str = "", part: bool = False) -> str:
    """Every reply names the Act the claim is made under and the provision
    relied on. Round two: a reply denied the allegations without once naming it.

    It says no more than is so: the claim "is made under" the Act only when the
    incoming notice names it; a goods claim rests on a "defect", though the Act
    also knows other grounds; and where part of the claim was accepted, the
    denial is confined to the rest."""
    inc = " ".join(str(case.get(k) or "") for k in ("incoming", "_narrative"))
    m = re.search(r"(?i)consumer\s+protection\s+act,?\s*(\d{4})", inc)
    year = m.group(1) if m else "2019"
    act = f"the Consumer Protection Act, {year}"
    sec = re.findall(r"(?i)\bsections?\s+(\d+(?:\(\d+\))?(?:\s*(?:,|and|&)\s*\d+(?:\(\d+\))?)*)\s+of\s+the\s+"
                     r"consumer\s+protection\s+act", inc)
    theirs = f" Section {sec[0]} of" if sec else ""
    lead = (f"Your client's claim, as set out in the Said Notice, is made under{theirs} {act} (“the Act”). " if m else
            f"Your client's claim, as set out in the Said Notice, is in substance a claim under {act} (“the Act”). ")
    t = (lead + "In so far as it concerns the Company's product, it rests on an alleged “defect” within the "
         "meaning of Section 2(10) of the Act, that is, a fault, imperfection or shortcoming in the quality or "
         "standard of the goods. "
         + ("Save as to the items the Company has accepted, no such defect" if part else "No such defect")
         + " in the Company's product is made out")
    if year == "1986":
        t = t.replace("Section 2(10)", "Section 2(1)(f)")
    insp = str(insp or case.get("inspection") or "")
    if not part and _NO_DEFECT.search(insp) and not _DEFECT_FOUND.search(insp):
        t += ", the inspection having found no manufacturing defect"
    return t + "."


_NO_RECORD_VERB = re.compile(
    r"(?i)\bno\s+(?:further\s+|other\s+)?(?:ceat\s+|such\s+|company\s+)?(?:internal\s+)?records?\s+"
    r"(?:(?:so\s+)?(?:provided|produced|supplied|furnished|available|shared)\s+)?"
    r"(?:confirms?|verif(?:y|ies)|supports?|shows?|establish(?:es)?|bears?\s+out|corroborates?|evidences?|"
    r"substantiates?)\s+((?:[^.;]|\.(?=\d|\w\.|\s*\d))+)[.;]?")
# Denials said three ways, so a reply with several does not repeat itself.
_DENIALS = (("We have no record of {w}", "We have no record that {w}"),
            ("Our records do not bear out {w}", "Our records do not show that {w}"),
            ("There is nothing in our records to support {w}", "There is nothing in our records to show that {w}"))
_PROOF = "; the same is denied and your client is put to strict proof thereof."


def _denial(what: str, turn: int, proof: bool) -> str:
    what = C.strip_end(what.strip())
    # "no record of the allegation of purchases": the record wanted is of the
    # purchases, not of the allegation (hosted e2e, 22.12.2026)
    what = re.sub(r"(?i)^(?:the\s+|any\s+)?(?:allegations?|averments?|assertions?|contentions?)\s+"
                  r"(?:(?:of|regarding|about|as\s+to)\s+|(?=that\s))", "", what)
    that = re.match(r"(?i)that\s+", what)
    w = C.lower_first(what[that.end():] if that else what)
    if not w:
        return ("We have no record of the same; it is denied and your client is put to strict proof thereof."
                if proof else "We have no record of the same.")
    if not that and re.match(r"(?i)(?:fitments?|uses?|purchases?|sales?|receipts?|deliver(?:y|ies)|loss(?:es)?|"
                             r"idling|damages?)\b", w):
        w = "the alleged " + w          # "do not bear out fitment or use" read as a fragment
    return _DENIALS[turn % 3][1 if that else 0].format(w=w) + (_PROOF if proof else ".")


def _was_lodged(body: str) -> str:
    """"Our records show that claim no. WC/PN/2026/3341 lodged through the
    dealer on 18.10.2026" has no verb: it becomes "… was lodged through …",
    unless the sentence has its own verb later."""
    def one(m):
        rest = re.split(r"(?<=[.!?])\s+(?=[A-Z])", body[m.end():], maxsplit=1)[0]
        if re.search(r"(?i)\b(?:was|were|is|are|has|have|had)\b", rest):
            return m.group(0)
        return f"{m.group(1)} was {m.group(2)}"
    return re.sub(r"(?i)\b(claim\s+(?:no\.?\s*)?[A-Z0-9][\w/.-]*\d[\w/-]*)\s+(?!was\b|is\b|has\b|had\b)"
                  r"(lodged|registered|filed|submitted|raised)\b", one, body)


def reply_voice(body: str, turn: int = 0) -> tuple[str, bool]:
    """CEAT's records check, said as a reply says it. "No CEAT record found of X"
    is a denial put to strict proof; "CEAT internal record notes that" is "our
    records show that"; "Credit Note No. … dated …" alone is a label.

    Round four: "No CEAT record provided confirms X" is a denial too, and
    "CEAT's internal note records that" is "our records show that" — an
    internal note is not named in a reply. Denials rotate among three forms
    (`turn` picks the first) and strict proof is put once per paragraph."""
    no_record = False
    proof = True

    def deny(what):
        nonlocal turn, proof
        out = _denial(what, turn, proof)
        turn, proof = turn + 1, False
        return out

    while True:
        m = _NO_RECORD_VERB.search(body)
        if not m:
            break
        no_record = True
        body = re.sub(r"\s{2,}", " ", body[:m.start()] + deny(m.group(1)) + " " + body[m.end():]).strip()
    while True:
        m = _NO_RECORD.search(body)
        if not m:
            break
        no_record = True
        if re.match(r"(?i)answering|responding", (m.group(1) or "").strip()):
            # "No CEAT record found answering this demand": nothing to say beyond the denial
            body = re.sub(r"\s{2,}", " ", body[:m.start()] + " " + body[m.end():]).strip()
            continue
        what = C.strip_end((m.group(1) or "").strip())
        what = re.sub(r"(?i)^(?:of|for|regarding|about|in respect of|supporting|answering)\s+", "", what)
        if what or proof:
            body = re.sub(r"\s{2,}", " ", body[:m.start()] + deny(what) + " " + body[m.end():]).strip()
        else:
            body = re.sub(r"\s{2,}", " ", body[:m.start()] + " " + body[m.end():]).strip()
    # "CEAT's internal note records that…": an internal note is not named in a reply
    body = re.sub(r"(?i)\b(?:CEAT(?:'s)?|our|the\s+Company's)\s+internal\s+(?:notes?|records?|files?|"
                  r"memos?|reports?)\s+(?:records?|notes?|shows?|states?|says|indicates?|reflects?)\s+"
                  r"(?:that\s+)?", "our records show that ", body)
    body = _was_lodged(body)
    # "The supplied CEAT records show…" printed "The supplied our records show".
    body = re.sub(r"(?i)\b(?:the|these|those|such)\s+(?:(?:supplied|available|internal|relevant|said)\s+)*"
                  r"(?=CEAT(?:'s)?\s+(?:internal\s+)?records?\b)", "", body)
    body = re.sub(r"(?i)\bCEAT(?:'s)?\s+(?:internal\s+)?records?\s+(?:notes?|shows?|show|indicates?|reflects?|"
                  r"records?)\s+(?:that\s+)?", "our records show that ", body)
    body = re.sub(r"(?i)(^|[.!?]\s+)our records", lambda m: m.group(1) + "Our records", body)
    body = re.sub(r"(?i)\b(?:the\s+)?claimant\b", "your client", body)
    body = re.sub(r"\bthe client\b", "your client", body)
    body = re.sub(r"(?i)\b(?:the\s+)?incoming\s+notice\b", "the Said Notice", body)
    body = re.sub(r"(?i)\bthrough\s+dealer\b", "through the dealer", body)
    body = re.sub(r"(?i)(^|[.!?]\s+)the Said Notice", lambda m: m.group(1) + "The Said Notice", body)
    # a sentence that is only a label: "Credit Note No. CN/PN/2026/0612 dated 20.11.2026."
    body = re.sub(r"(?i)(^|[.!?]\s+)(Credit\s+Note\s+No\.?\s*\S+(?:\s+dated\s+[\d./-]+)?)\.(?=\s|$)",
                  lambda m: m.group(1) + m.group(2) + " has been issued.", body)
    return body, no_record


_THREAT = re.compile(r"(?i)no\s+reply\s+(?:is\s+)?(?:called\s+for|required|needed)|statement\s+of\s+(?:your\s+client'?s?\s+)?"
                     r"intention|intention\s+to\s+(?:sue|initiate|file|approach|proceed)|threat(?:ens|ened)?\s+to\s+"
                     r"(?:sue|file|initiate|approach)|answered\s+by\s+the\s+closing")


def threat_para(p: dict) -> bool:
    """The incoming notice's "else my client will sue" paragraph. It cannot be
    admitted or denied; the approved closing line answers it."""
    return bool(_THREAT.search(str(p.get("text") or "")))


THREAT_LINE = ("the same is merely a statement of your client's intention and calls for no reply; it is "
               "answered by the closing paragraph of this reply")


# "are addressed separately in the demands table", "are dealt with below",
# "will be answered hereinafter": the answer to the demands is somewhere else.
_FWD_DEMANDS = re.compile(
    r"(?i)\b(?:addressed|dealt\s+with|answered|responded\s+to|covered|replied\s+to)\s+"
    r"(?=separately|below|hereinafter|later|in\s+the\s+(?:demands?\s+)?table)"
    r"(?:separately\s*|below\s*|hereinafter\s*|later\s*)*"
    r"(?:in\s+the\s+(?:demands?\s+)?table(?:\s+below)?)?")


def para_stance(p: dict) -> tuple[str, str, str]:
    """(stance phrase, cleaned body, note) for one para-wise answer.

    A body that admits part of the paragraph can no longer sit behind "we deny
    the contents thereof" — the stance becomes a limited admission and the
    lawyer is told. A body that merely restates the denial is trimmed.
    """
    n = str(p.get("n") or "").strip()
    stance = str(p.get("stance", "") or "").strip()
    # figures in a reply read as money too: "refund of 32000" -> "INR 32,000/-"
    body = C.money_full(C.clean(p.get("text", "")), words=False)
    body = re.sub(r"^with reference to (?:para|paragraph)\s*\d+[^,]*,\s*", "", body, flags=re.I)
    body = re.sub(r"^the contents of (?:para|paragraph)\s*\d+(?: of the (?:said |legal )?notice)?\s+"
                  r"(?:are|is)\s+(?:specifically |wholly |hereby |all )?denied\.?\s*", "", body, flags=re.I)
    body, no_record = reply_voice(body, int(n) - 1 if n.isdigit() else 0)
    body = C.cap_first(body) if body else ""
    note = ""
    if no_record and not stance.startswith("Admit"):
        phrase = "deny the contents thereof"
    elif stance.startswith("Admit"):
        phrase = ADMIT_PHRASE
    elif stance.startswith("Not aware"):
        phrase = "are not aware of the averments and put your client to strict proof thereof"
    else:
        phrase = "deny the contents thereof"
        if body and C.ADMIT_RX.search(body):
            phrase = ADMIT_PHRASE
            note = (f"Para {n}: the answer admits part of the paragraph (“{C.ADMIT_RX.search(body).group(0)}”), "
                    "so “we deny the contents thereof” was changed to a limited admission. A limited "
                    "admission can be used in a later complaint — the lawyer must confirm it.")
    return phrase, body, note


# --------------------------------------------------------------------------
_CREDIT_DAYS = re.compile(r"(?i)\b(\d{1,3})\s*(?:\([A-Za-z -]+\)\s*)?days?\s+(?:of\s+credit\s+)?"
                          r"from\s+the\s+date\s+of\s+(?:the\s+|each\s+|its\s+)?invoice")


def interest_working(rows_: list, rate, upto, start_of, ref_key="ref", amt_key="amt"):
    """Simple interest on each row from its own start date to `upto` (the
    notice date): the working the testers asked for in place of a bare rate.

    Returns (table rows, total interest) — rows are [reference, amount, from,
    days, interest]; a row whose start is on or after `upto` carries none."""
    r = to_float(rate)
    if not (r and upto and rows_):
        return [], 0.0
    out, total = [], 0.0
    for row in rows_:
        amt = to_float(row.get(amt_key))
        start = start_of(row)
        if not (amt and start):
            return [], 0.0                    # one row unknown: no partial working
        days = max((upto - start).days, 0)
        i = round(amt * r / 100 * days / 365)
        total += i
        out.append([str(row.get(ref_key) or "—"), fmt_amount(amt), fmt_date(start), str(days), fmt_amount(i) or "0"])
    return out, total


def _add_interest_cols(li: list, annex: list, irows: list, itot: float, upto) -> bool:
    """Put the interest working into the Schedule itself: two columns, days to
    the notice date and the interest, against each item."""
    tables = [a for a in annex if isinstance(a, dict) and a.get("rows")]
    tables += [it[1] for it in li if isinstance(it, tuple) and isinstance(it[1], dict) and it[1].get("rows")]
    for t in tables:
        body = [r for r in t["rows"] if not any(str(c).strip().lower() == "total" for c in r)]
        if len(body) != len(irows):
            continue
        t["head"] = list(t["head"]) + [f"Days to {fmt_date(upto)}", "Interest (INR)"]
        it = iter(irows)
        new = []
        for r in t["rows"]:
            if any(str(c).strip().lower() == "total" for c in r):
                new.append(list(r) + ["", fmt_amount(itot) or "0"])
            else:
                w = next(it)
                new.append(list(r) + [w[3], w[4]])
        t["rows"] = new
        return True
    return False


_NONE_ANSWER = re.compile(
    r"(?i)^\s*(?:n\s*/\s*a|na|nil|none|nothing|unknown|not\s+(?:applicable|known|any|relevant|sure)|"
    r"no(?:\s*[,.;:—–-]|\s*$|\s+(?:such|facts?|dishonest\w*|evidence|known|intention|information|"
    r"criminal|goods|stock|cap|limit|steps?|other)\b))")


def answered(v) -> str:
    """The answer as given, or "" when it says there is none ("No", "N/A",
    "No such facts", "None known"): such an answer is never printed as fact."""
    t = str(v or "").strip()
    return "" if not t or _NONE_ANSWER.match(t) else t


_NO_LIEN = ("You hold them on the Company's behalf and have no lien over them, nor any other right to "
            "retain them, whether for any sum you claim from the Company or otherwise.")
# The wind-down hands back the Company's own goods: "all goods of the Company
# then lying with the Agent", "the Company's stock", "consignment stock".
_COMPANY_GOODS = re.compile(r"(?i)\b(?:goods|stocks?|products|inventory|tyres)\s+of\s+the\s+company\b|"
                            r"\bcompany['\u2019]?s\s+(?:own\s+)?(?:goods|stocks?|products|inventory|tyres)\b|"
                            r"\bconsignment\s+stock\b")


_WORKING_NOTE = re.compile(r"(?i)\bto\s+be\s+(?:called\s+for|obtained|sought|confirmed|checked|verified|reconciled)\b|"
                          r"\b(?:tbd|tbc)\b|\bpending\s+(?:confirmation|verification)\b")


def _date_is_notice_plus_period(case: dict) -> bool:
    """An effective date that is just the notice date plus the notice period
    ("90 days' notice", dated 16.12.2026, effective 16.03.2027) assumes the
    notice is received the day it is written."""
    from datetime import timedelta
    nd, ed = parse_date(case.get("notice_date")), parse_date(case.get("effective_date"))
    m = re.search(r"(?i)(\d{1,3})\s*(?:\([^)]*\)\s*)?days?\b", str(case.get("notice_period") or ""))
    if not (nd and ed and m):
        return False
    return ed == nd + timedelta(days=int(m.group(1)))


def _owner_clause(case: dict, what: str) -> str:
    """The clause that keeps these goods the Company's: the equipment under
    one clause, consignment stock under another (round five: both were cited
    to Clause 1.2). Read from the typed facts ("Under Clause 4.1, consignment
    stock remains the Company's property"), then from the attached agreement."""
    from . import clauses as K
    if re.search(r"(?i)equipment|machine|asset", what):
        key = re.compile(r"(?i)\b(?:equipment|machine\w*|assets?)\b")
    elif re.search(r"(?i)consign", what):
        key = re.compile(r"(?i)\bconsign\w*")
    else:
        key = re.compile(r"(?i)\b(?:goods|stocks?|products|tyres|consign\w*)\b")
    own = re.compile(r"(?i)\bproperty\b|\btitle\b|\bownership\b")
    text = " ".join(str(case.get(k) or "") for k in ("gen_facts", "facts", "stock_held", "_narrative", "obligation"))
    # Each "Under Clause N, …" up to the full stop, the line's end or the
    # next clause: "… without consent\n(c) Under Clause 4.1, goods on
    # consignment …" was read as part of Clause 1.3.
    for m in re.finditer(r"(?i)\b(?:under|per|in\s+terms\s+of|as\s+per)\s+clause\s+(\d+(?:\.\d+)*(?:\([a-z0-9]+\))?)"
                         r"[,:]?\s+((?:(?!\b(?:under|per|in\s+terms\s+of|as\s+per)\s+clause\b)[^.\n]){0,240})", text):
        if key.search(m.group(2)) and own.search(m.group(2)):
            return m.group(1)
    for no, body in case.get("_clauses") or []:
        if no and key.search(body) and own.search(body) and K._TITLE_RX.search(body) and not K._THEIRS.search(body):
            return str(no)
    return ""


def stock_para(case: dict, wind: str = "", note=None, gs: dict | None = None):
    """Goods of the Company's in the other side's hands: whose they are, how
    many and what they are worth, and that the holder has no lien over them.

    Given the wind-down text, a notice that hands back "all goods of the
    Company lying with you" says whose they are even when no quantity was
    given — the non-renewal notice asked for the goods back without saying so."""
    raw_held = C.clean(answered(case.get("stock_held")))
    # "8420 tyres of consignment stock/property of CEAT Limited valued at …"
    # under "the following goods … are the property of the Company"
    raw_held = re.sub(r"(?i)(?<=\w)\s*(?:/|,|\bbeing\b|\bwhich\s+(?:is|are)\b)\s*(?:the\s+)?property\s+of\s+(?:the\s+Company|CEAT(?:\s+Limited)?)\b", "", raw_held)
    # "approx. 240 units of unsold CEAT stock; statement to be called for": the
    # second half is a note to the file, not something to tell the other side.
    # "… at dealer — statement to be called for" (round five): a dash marks a
    # note as surely as a semicolon does.
    # Only a note after the last dash goes: "Tyres - 240 nos, tubes - 120 nos"
    # keeps its dashes (recheck).
    parts_ = re.split(r"\s*;\s*", raw_held) if raw_held else []
    notes_, kept_ = [], []
    for x in parts_:
        if not _WORKING_NOTE.search(x):
            kept_.append(x)
            continue
        dashes_ = list(re.finditer(r"\s+[\u2014\u2013-]\s+|\s*\u2014\s*", x))
        d_ = dashes_[-1] if dashes_ else None
        if d_ and not _WORKING_NOTE.search(x[:d_.start()]) and _WORKING_NOTE.search(x[d_.end():]):
            kept_.append(x[:d_.start()])
            notes_.append(x[d_.end():])
        else:
            notes_.append(x)
    if notes_ and kept_:
        raw_held = "; ".join(kept_)
        if note:
            note("Left out of the goods paragraph as a working note: "
                 + "; ".join(f"“{C.strip_end(x)}”" for x in notes_) + ".")
    # "unsold CEAT stock at dealer": the lead already says "in your possession"
    raw_held = re.sub(r"(?i)\s+(?:lying\s+)?at\s+(?:the\s+)?dealer(?:['\u2019]s)?(?:\s+premises)?\b(?=\s*[;.,]|\s*$)",
                      "", raw_held or "")
    cl = _bare_clause(case.get("stock_clause"))
    # A clause the wind-down cites for another duty ("submit a statement of
    # unsold stock (Clause 17.1(b))") is not the clause keeping the goods the
    # Company's (round five).
    wd_all_ = str(case.get("wind_down") or "") + "\n" + str(wind or "")
    cl_rx_ = r"(?i)\bclause\s+" + re.escape(cl) + r"(?![\d.(])" if cl else ""
    other_ = False
    if cl and re.search(cl_rx_, wd_all_):
        # Another obligation only if the clause's own words say nothing about
        # title, or, with no agreement attached, the item citing it is a
        # statement or account. "return the goods, which remain the Company's
        # property (Clause 10.3)" cites the title clause (recheck).
        from . import clauses as K
        idx_ = dict((str(a), str(b)) for a, b in (case.get("_clauses") or []))
        body_ = idx_.get(cl) or idx_.get(re.sub(r"(?:\([a-z0-9]+\))+$", "", cl), "")
        if body_:
            other_ = not K._TITLE_RX.search(body_)
        else:
            items_ = [x for x in re.split(r"[;\n]|\(\w\)\s", wd_all_) if re.search(cl_rx_, x)]
            other_ = bool(items_) and all(
                re.search(r"(?i)\b(?:statement|account|list|inventory|report|reconcil\w*)\b", x)
                and not re.search(r"(?i)\b(?:propert\w*|title|owner\w*)\b", x) for x in items_)
    if other_:
        alt_ = _owner_clause(case, raw_held)
        if note:
            note(f"Clause {cl} was given as the clause keeping the goods the Company's, but the wind-down relies on "
                 "it for another obligation. "
                 + (f"The goods paragraph cites Clause {alt_}, the clause that keeps title with the Company. "
                    if alt_ else "No clause is cited in the goods paragraph. ")
                 + "Check this.")
        cl = alt_
    if (raw_held and not cl and not other_ and case.get("_clauses")
            and not re.search(r"(?i)\bconsign|\bon\s+loan\b|\bequipment\b|\bbail|\bproperty\b", raw_held)
            and not (wind and _COMPANY_GOODS.search(str(wind)))):
        # Stock sold to a dealer is the dealer's unless a clause keeps title;
        # the attached agreement has none (testers' decision, 28.12.2026).
        if note:
            note("The attached agreement has no clause keeping title to the goods with the Company, so the notice "
                 f"does not claim “{C.strip_end(raw_held)[:80]}” as the Company's property.")
        return ""
    lead_ = (f"The following goods in your possession are, and remain, the property of the Company"
             + (f" under Clause {cl} of the Agreement" if cl else ""))
    # "Equipment on loan still lying at the premises: …. Unsold consignment
    # stock lying at the premises: …": two parts, each a label and a list. The
    # second printed as a paragraph of its own with no verb (final fix list,
    # round four); they are one lead and lettered parts now, each pointing to
    # the Schedule when there is one.
    parts_ = [x.strip() for x in re.split(r"(?<=[.;])\s+(?=[A-Z][a-z][^:.;]{2,80}:)", raw_held or "") if x.strip()]
    if len(parts_) >= 2 and all(re.match(r"^[A-Z][^:]{2,80}:", x) for x in parts_):
        subs_ = []
        # Each part under its own clause when they differ (round five:
        # equipment 1.2, consignment stock 4.1).
        own_ = [_owner_clause(case, x.split(":", 1)[0]) for x in parts_]
        per_ = all(own_) and len(set(own_)) > 1
        if per_:
            lead_ = "The following goods in your possession are, and remain, the property of the Company"
        for x, oc_ in zip(parts_, own_):
            lab, body_ = x.split(":", 1)
            tag_ = f" (Clause {oc_} of the Agreement)" if per_ else ""
            if gs and (gs["assets"] and _is_asset(body_)):
                subs_.append(f"the {C.lower_first(lab.strip())}, as set out in {gs['a_ref']}{tag_}")
            elif gs and (gs["stock"] and _STOCK_ROW.match(body_.split(";")[0])):
                subs_.append(f"the {C.lower_first(lab.strip())}, as set out in {gs['b_ref']}{tag_}")
            else:
                subs_.append(f"the {C.lower_first(lab.strip())}{tag_}: "
                             + C.strip_end(C.money_full(C.house_you(body_.strip())[0])))
        return [(lead_ + ", namely:", dict(sub=[_frag(C.house_you(x)[0]) for x in C.punctuate(subs_, last=".")])),
                _NO_LIEN]
    # "held by the Agent on CEAT Limited's account" -> "held by you on …"
    held = C.strip_end(C.money_full(C.house_you(sched_ref(raw_held, gs) if gs else raw_held)[0]))
    # "…, held by you on the Company's account. You hold them on the Company's
    # behalf and have no lien…" said it twice (hosted e2e, 22.12.2026)
    held = re.sub(r"(?i),?\s*(?:and\s+)?(?:held|kept)\s+by\s+you\s+(?:(?:on|for)\s+(?:the\s+Company|CEAT"
                  r"(?:\s+Limited)?)[’']s\s+(?:account|behalf)|in\s+trust\s+for\s+(?:the\s+Company|CEAT"
                  r"(?:\s+Limited)?))$", "", held).strip()
    if not held:
        if wind and _COMPANY_GOODS.search(str(wind)):
            return ("All goods of the Company lying with you are, and remain, the property of the Company"
                    + (f" under Clause {cl} of the Agreement" if cl else "") + ". " + _NO_LIEN)
        return ""
    return lead_ + f": {C.lower_first(held)}. " + _NO_LIEN


_ASSET = re.compile(r"(?i)\basset\s*(?:code|no\.?|number|tag)\s*[:#-]?\s*([A-Z0-9][A-Z0-9/\-.]*[A-Z0-9])")
_SERIAL = re.compile(r"(?i)\b(?:serial|sr\.?|s/n)\s*(?:no\.?|number|nos\.?)?\s*[:#-]?\s*"
                     r"([A-Z0-9][A-Z0-9/\-]*[A-Z0-9](?:\s*/\s*\d+)*)")
_BOOK = re.compile(r"(?i)\b(?:book\s+value|written\s+down\s+value|wdv|value|valued\s+at)\s*(?:of\s*)?"
                   r"(?:INR|Rs\.?|\u20b9)?\s*([\d,]+(?:\.\d{1,2})?)")
_HANDBACK = re.compile(r"(?i)\b(?:return|hand\s+over|deliver(?:\s+up)?|surrender|restore|make\s+available)\b")


def asset_rows(text: str, remarks: bool = False) -> list[list[str]]:
    """[item, asset code, serial no., value] for each item the facts identify by
    an asset code or serial number — "Wheel aligner, 3D camera type, asset code
    CL/EQ/2023/0447, serial no. WA-3307-K, book value 385000". With `remarks`,
    a fifth column carries what follows the value ("in place and appears
    working", "still mounted outside the shop")."""
    out = []
    for seg in re.split(r";|\n", str(text or "")):
        a, sn = _ASSET.search(seg), _SERIAL.search(seg)
        if not (a or sn):
            continue
        first = min(m.start() for m in (a, sn) if m)
        name = seg[:first]
        name = re.split(r"(?i)\b(?:consists?\s+of|comprising|comprises|namely|includ(?:es|ing)|being)\b|:",
                        name)[-1]
        name = re.sub(r"(?i)^\s*(?:and|or|[-\u2022*\d.)(]+)\s+", "", name).strip(" ,;.(")
        if not name or len(name) > 90:
            continue
        v = _BOOK.search(seg[first:])
        row = [C.cap_first(name), a.group(1) if a else "\u2014", sn.group(1).replace(" ", "") if sn else "\u2014",
               fmt_amount(v.group(1)) if v else "\u2014"]
        if remarks:
            tail = seg[first + v.end():] if v else ""
            tail = tail[:_sentence_end(tail)].strip(" ,;.")
            tail = re.sub(r"(?i)\bappears\s+(?:to\s+be\s+)?working\b", "appearing to be in working order", tail)
            row.append(C.cap_first(tail))
        out.append(row)
    return out


_STOCK_ROW = re.compile(r"(?i)^\s*(?:[^:;]*:\s*)?(?P<d>[A-Za-z][A-Za-z0-9 /&().-]*?)\s+(?P<q>\d[\d,]*)\s*"
                        r"(?:nos?\.?|units?|pcs\.?|pieces|tyres?|sets?)\s*,?\s*(?:of\s+)?(?:invoice\s+value|value)\s*"
                        r"(?:of\s*)?(?:INR|Rs\.?|\u20b9)?\s*(?P<v>[\d,]+(?:\.\d{1,2})?)")


def _sentence_end(t: str) -> int:
    """Where the first sentence of `t` ends (after its full stop), knowing that
    "serial no. SB-2231" and "(2 nos.)" are not sentence ends."""
    for m in re.finditer(r"\.(?=\s+[A-Z(]|\s*$)", t):
        if not re.search(r"(?i)\b(?:no|nos|sr|s|co|ltd|pvt|mr|mrs|ms|dr|st|rs|vs|approx)$", t[:m.start()]):
            return m.end()
    return len(t)


def stock_rows(text: str) -> list[list[str]]:
    """[description, quantity, invoice value] for each line of consignment
    stock — "Passenger radial 28 nos., invoice value 294000"."""
    out = []
    for seg in re.split(r";|\n|\.\s+(?=[A-Z])", str(text or "")):
        if _ASSET.search(seg) or _SERIAL.search(seg):
            continue
        m = _STOCK_ROW.match(seg)
        if not m or re.match(r"(?i)\s*(?:total|in\s+all|aggregate)\b", m.group("d")):
            continue
        out.append([C.cap_first(m.group("d").strip()), m.group("q").replace(",", ""), fmt_amount(m.group("v"))])
    return out


_HON = r"(?:Mr|Mrs|Ms|Miss|Shri|Smt|Sri|Dr|Kumari)\.?\s+"
_SAID_VERB = (r"(?=\s+(?:\w+ed|has|had|is|was|did|does|wrote|said|sent|gave|made|told|took|paid|sold|kept|met|"
              r"spoke|sought|came|went|began|undertook|promised|assured|continues|continued|remains)\b)")


def name_to_you(text: str, case: dict) -> str:
    """The noticee, named in the facts, is "you" (final fix list, round four):
    "By email dated 27.11.2026, Mr. R. Selvakumar responded that he would
    attend" read as if about someone else. The name as the subject of a verb
    becomes "the Noticee", which house_you then turns into "you", carrying
    "he" and "his" with it; "a proprietary concern of Mr. R. Selvakumar" is
    "your proprietary concern". A firm or company's name is left alone."""
    name = str(case.get("noticee_name") or "").strip()
    if not name or re.search(r"(?i)\bM/s\b|\b(?:ltd|limited|llp|pvt|private|company|firm)\b", name):
        return text
    bare = re.sub(r"(?i)^" + _HON, "", name).strip()
    if len(bare) < 3:
        return text
    rx = r"\b(?:" + _HON + r")?" + re.escape(bare).replace(r"\ ", r"\s+") + r"\b"
    text = re.sub(r"(?i)\ba\s+(proprietary|proprietorship)\s+concern\s+of\s+" + rx,
                  lambda m: f"your {m.group(1).lower()} concern", text)
    return re.sub(rx + _SAID_VERB, "the Noticee", text)


def generic_schedule(case: dict) -> dict | None:
    """One Schedule for the goods a generic notice is about: Part A the
    equipment (by asset code and serial number), Part B the consignment stock.
    The testers' notice set the same four machines and three stock lines out
    four times over — in the facts, the property paragraph, the demands and a
    table (final fix list, round four). They are now set out once, here."""
    src = [str(case.get(k) or "") for k in ("gen_facts", "stock_held", "gen_demand")]
    assets = next((r for r in (asset_rows(x, remarks=True) for x in src) if r), [])
    stock = next((r for r in (stock_rows(x) for x in src) if r), [])
    if len(assets) < 2 and len(stock) < 2:
        return None
    both = bool(assets) and bool(stock)
    out = dict(assets=assets, stock=stock, tables=[],
               a_ref="Part A of the Schedule" if both else "the Schedule",
               b_ref="Part B of the Schedule" if both else "the Schedule")
    if assets:
        rem = any(r[4] for r in assets)
        head = ["Sr.", "Item", "Asset code", "Serial no.", "Book value (INR)"] + (["Condition when verified"] if rem else [])
        body = [[str(i), r[0], r[1], r[2], r[3]] + ([r[4] or "\u2014"] if rem else []) for i, r in enumerate(assets, 1)]
        tot = sum(to_float(r[3]) or 0 for r in assets)
        if tot and len(assets) > 1:
            body.append(["", "Total", "", "", fmt_amount(tot)] + ([""] if rem else []))
        out["tables"].append(dict(annex=True, n=len(assets), unit="items", head=head, rows=body,
                                  part="Part A \u2013 Equipment" if both else ""))
    if stock:
        body = [[str(i)] + r for i, r in enumerate(stock, 1)]
        tq = sum(int(r[1]) for r in stock if r[1].isdigit())
        tv = sum(to_float(r[2]) or 0 for r in stock)
        if len(stock) > 1:
            body.append(["", "Total", str(tq) if tq else "", fmt_amount(tv) if tv else ""])
        out["tables"].append(dict(annex=True, n=len(stock), unit="items",
                                  head=["Sr.", "Description", "Quantity (nos.)", "Invoice value (INR)"], rows=body,
                                  part="Part B \u2013 Consignment stock" if both else ""))
    out["encl"] = ("Schedule (Part A: equipment; Part B: consignment stock)" if both else
                   "Schedule (particulars of the " + ("equipment" if assets else "consignment stock")
                   + " referred to above)")
    return out


def _is_asset(seg: str) -> bool:
    return bool(_ASSET.search(seg) or _SERIAL.search(seg))


def _is_stock(seg: str) -> bool:
    return not _is_asset(seg) and bool(_STOCK_ROW.match(seg)) and not re.match(
        r"(?i)\s*(?:total|in\s+all)\b", seg.split(":")[-1])


def sched_ref(text: str, gs: dict | None) -> str:
    """Each list of the Schedule's items in `text` becomes a reference to the
    Schedule: "the following CEAT equipment was still lying at the premises:
    Wheel aligner, …; …. Total book value is 580000" -> "the CEAT equipment set
    out in Part A of the Schedule was still lying at the premises."."""
    if not gs:
        return text

    def one_line(line):
        for test, ref in ((_is_asset, gs["a_ref"]), (_is_stock, gs["b_ref"])):
            if not (gs["assets"] if test is _is_asset else gs["stock"]):
                continue
            segs = line.split(";")
            idx = [i for i, x in enumerate(segs) if test(x)]
            if len(idx) < 2 and not (len(idx) == 1 and len(gs["assets"] if test is _is_asset else gs["stock"]) == 1):
                continue
            first, last = idx[0], idx[-1]
            if idx != list(range(first, last + 1)):
                continue
            upto = ((_ASSET.search(segs[first]) or _SERIAL.search(segs[first])).start()
                    if test is _is_asset else len(segs[first]))
            colon = segs[first].rfind(":", 0, upto)
            if colon >= 0:
                cut = colon
            else:
                # "The equipment at the premises consists of Wheel aligner, …"
                kw = list(re.finditer(r"(?i)\b(?:consists?\s+of|comprises?|includes?)(?=\s)", segs[first][:upto]))
                if not kw:
                    continue
                cut = kw[-1].end()
            lead = ";".join(segs[:first] + [segs[first][:cut]]).rstrip()
            # "…; total 46 nos., invoice value 512000" closes the list too
            while last + 1 < len(segs) and re.match(r"(?i)\s*(?:total|in\s+all)\b", segs[last + 1]):
                last += 1
            tail = ";".join(segs[last:])
            tail = tail[_sentence_end(tail):]
            # "Total book value is 580000." / "Total quantity is 46 nos. and …" follow it
            while re.match(r"\s*Total\b", tail):
                tail = tail[_sentence_end(tail):]
            m = re.search(r"(?i)\bthe\s+following\s+((?:[\w\u2019']+\s+){0,3}?)(equipment|assets?|items?|machines?|"
                          r"goods|stock)\b", lead)
            if m:
                lead = lead[:m.start()] + f"the {m.group(1)}{m.group(2)} set out in {ref}" + lead[m.end():]
            elif re.search(r"(?i)\b(?:is|are|was|were)$", lead):
                lead += f" as set out in {ref}"
            elif re.search(r"(?i)\b(?:comprises?|consists?\s+of|includes?)$", lead):
                # "The equipment at the premises consists of: …" keeps a verb
                many = re.search(r"(?i)\b(?:comprise|consist\s+of|include)$", lead)
                lead = re.sub(r"(?i)\s*\b(?:comprises?|consists?\s+of|includes?)$", "", lead) + \
                    (" are" if many else " is") + f" as set out in {ref}"
            else:
                lead += f", as set out in {ref}"
            line = lead.rstrip(" ,") + "." + (" " + tail.strip() if tail.strip() else "")
        return line

    return "\n".join(one_line(x) for x in str(text or "").split("\n"))


def sched_demands(subs: list, gs: dict | None) -> list:
    """The demands hand back the Schedule's items by reference: four "hand over
    the Wheel aligner, asset code …" lines become one "hand over the
    equipment set out in Part A of the Schedule"."""
    if not gs or not subs:
        return subs
    out = list(subs)
    rows_ = gs["assets"]
    if len(rows_) >= 2:
        hit = []
        for i, x in enumerate(out):
            own = [r for r in rows_ if (r[1] != "\u2014" and r[1] in x) or (r[2] != "\u2014" and r[2] in x)]
            if len(own) == 1:
                hit.append((i, own[0]))
        if len(hit) >= 2 and len({r[1] + r[2] for _, r in hit}) == len(rows_):
            i0, r0 = hit[0]
            w = re.search(r"(?i)\b" + re.escape(r0[0].split(",")[0].split()[0]), out[i0])
            pre = out[i0][:w.start()] if w else ""
            pre = re.sub(r"(?i)\b(?:the|a|an)\s*$", "", pre).rstrip()
            out[i0] = (pre + " the equipment set out in " + gs["a_ref"]).strip()
            drop = {i for i, _ in hit[1:]}
            out = [x for i, x in enumerate(out) if i not in drop]
    if out == list(subs) and not any(_is_stock(x) or _is_asset(x) for x in out):
        return subs
    # items keep the list's punctuation ("…;", "…; and"), the last its own end
    last_end = re.search(r"[.;,]?$", str(subs[-1])).group(0) if subs else ""

    def bare_(x):
        return C.strip_end(re.sub(r"\s*[;,]\s*(?:and|or)?\s*$", "", str(x)))
    return C.punctuate([bare_(sched_ref(bare_(x), gs)) for x in out], last=last_end)





def demand_assets(case: dict) -> tuple[str, dict] | None:
    """The equipment a generic notice asks to be handed back, identified by
    asset code and serial number in a table under the demand. The testers'
    notice asked for "the wheel aligner, wheel balancer, nitrogen inflator and
    signage boards" — the codes and serials, in the facts, had been dropped
    from the demand, leaving room to argue about which machine was meant."""
    dem = str(case.get("gen_demand") or "")
    if not _HANDBACK.search(dem) or _ASSET.search(dem) or _SERIAL.search(dem):
        return None
    rows_ = asset_rows(case.get("gen_facts"))
    if not rows_:
        return None
    named = [r for r in rows_ if re.search(r"(?i)\b" + re.escape(r[0].split(",")[0].split()[0]) + r"\w*", dem)]
    if not (named or re.search(r"(?i)\b(?:equipment|machines?|assets?|items?)\b", dem)):
        return None
    head = ["Item", "Asset code", "Serial no.", "Book value (INR)"]
    tot = sum(to_float(r[3]) or 0 for r in rows_)
    body = rows_ + ([["Total", "", "", fmt_amount(tot)]] if tot and len(rows_) > 1 else [])
    return ("The equipment to be returned is identified as follows:", dict(head=head, rows=body))


_CLAUSE_NO = r"\d+(?:\.\d+)*(?:\([a-z0-9]{1,4}\))*"


def _clause_nos(v) -> list:
    return list(dict.fromkeys(re.findall(_CLAUSE_NO, str(v or ""))))


def also_cited(case: dict) -> list:
    """Clauses the obligation text itself names besides the one cited: the
    recital and the Ref line cite them too ("Clause 12.1 read with Clause
    9.1"), so the notice does not prove one clause and cite another."""
    own = set(re.findall(r"\d+(?:\.\d+)*(?:\([a-z0-9]+\))?", str(case.get("clause_no") or "")))
    out = []
    # Each duty's own clause, when the obligation is set out duty by duty
    # (round five).
    for _n, _d, c in C.duty_map(case):
        if c not in own and c not in out:
            out.append(c)
    for c in re.findall(r"(?i)clauses?\s+(\d+(?:\.\d+)*(?:\([a-z0-9]+\))?)", str(case.get("obligation") or "")):
        if c not in own and c not in out and c != _bare_clause(case.get("cap_clause")):
            out.append(c)
    return out


def _cited(case: dict, cl: str) -> str:
    more = also_cited(case)
    own = _clause_nos(cl)
    if len(own) > 1 and not re.search(r"(?i)[a-z]{3,}", cl):
        # "Clause 9.1, 11.1" after "Clause": one list, each clause once
        cl = ", ".join(own[:-1]) + " and " + own[-1]
    return cl + "".join(f" read with Clause {c}" for c in more) if more and cl else cl


def _your_default(t: str) -> str:
    """"the wilful default of the Transporter or of any person to whom it has
    entrusted the goods" -> "your wilful default or that of any person to whom
    you have entrusted the goods"."""
    t = re.sub(r"(?i)\bthe\s+((?!breach\b|clause\b|custody\b)[a-z]+(?:\s+[a-z]+)?)\s+of\s+the\s+(?:Transporter|Dealer|Distributor|Agent|"
               r"Noticee|Carrier|Contractor)\b(?!['\u2019])", r"your \1", t)
    t = re.sub(r"(?i)\bto\s+whom\s+it\s+has\b", "to whom you have", t)
    return re.sub(r"\b(your\s+[a-z]+(?:\s+[a-z]+)?)\s+or\s+of\s+any\b", r"\1 or that of any", t)


def cap_para(case: dict) -> str:
    """A provision that caps, limits, excludes or time-bars the claim, dealt
    with in the notice: what it says, and why it does not limit this demand
    (or that the demand has been limited to it)."""
    cc = str(case.get("cap_clause") or "").strip()
    ans = C.strip_end(C.clean(answered(case.get("cap_answer"))))
    if not (cc and ans):
        return ""
    # "Clause 14.3: text", "Cl. 14.3 – text", "14.3: text", "Clause 14.3", "14.3"
    m = (re.match(r"(?i)^(?:clauses?|cl\.?)\s*(?:no\.?)?\s*(\d+(?:\.\d+)*(?:\s*\([a-z0-9]+\))*)"
                  r"(?:\s*[:\u2013\u2014-]\s*|\s+|$)(.*)$", cc)
         # a bare number is a clause only when dotted or labelled: "30 days after…" is not
         or re.match(r"(?i)^(\d+\.\d+(?:\.\d+)*(?:\s*\([a-z0-9]+\))*)(?:\s*[:\u2013\u2014-]\s*|\s+|$)(.*)$", cc)
         or re.match(r"(?i)^(\d+(?:\s*\([a-z0-9]+\))*)\s*[:\u2013\u2014-]\s*(.*)$", cc))
    num, sent = (m.group(1).replace(" ", ""), m.group(2)) if m else ("", cc)
    sent = C.strip_end(sent.strip().strip("“”\"'").strip())
    where = f"Clause {num} of the Agreement" if num else "the provision of the Agreement"
    # Only a number, no words: the clause is named, not quoted. Breach para 12
    # printed "which provides that “”" — an empty quotation in a signed notice.
    said = f", which provides that “{sent}”" if len(sent.split()) >= 3 else ""
    if not said and not num:
        return ""
    ans = re.sub(r"(?i)^(?:because|as|since)\s+", "", ans)
    # The answer restates the cap and its proviso ("… shall not exceed INR
    # 25,00,000/- …, provided that the said limit shall NOT apply … where …").
    # "does not limit the present claim, because [the cap]" argued backwards:
    # the reason is the proviso, so the paragraph says that.
    # "Clause 9.3 caps liability at …, but states that the limit shall NOT
    # apply …" is the same thing said another way (round six).
    ans_ = C.sentences(ans)
    pm = re.search(r"(?i)^(?P<cap>.*?\b(?:shall\s+not\s+exceed|limit(?:s|ed)?\b[^.;]{0,60}?\bto|cap(?:s|ped)?\b[^.;]{0,60}?\bat|"
                   r"not\s+be\s+liable|maximum\s+of)\b.*?),?\s*(?:;\s*)?"
                   r"(?:provided\s+(?:always\s+|however,?\s+)?that|(?:but|however,?|and)\s+(?:it\s+|the\s+clause\s+|the\s+proviso\s+)?"
                   r"(?:also\s+)?(?:states?|provides?|says|adds|stipulates?)\s+that|(?:except|save)\s+that|but)\s+"
                   r"(?P<prov>(?:the|this|that|such|said)\b.+)$", C.strip_end(ans_[0]), re.S) if ans_ else None
    if pm and not re.search(r"(?i)\bnot\s+(?:\w+\s+)?apply\b|\bnot\s+be\s+(?:limited|capped)\b", pm.group("prov")):
        pm = None
    if pm:
        prov = pm.group("prov")
        prov = re.sub(r"\bNOT\b", "not", prov)
        prov = re.sub(r"(?i)^(?:the|this|that|such)\s+(limit|cap|limitation)\s+shall\s+not\s+apply",
                      r"the \1 does not apply", prov)
        prov = re.sub(r"(?i)^the\s+said\s+(limit|cap|limitation)\s+shall\s+not\s+apply", r"the \1 does not apply", prov)
        prov = re.sub(r"(?i)\bshall\s+be\s+liable\b", "is liable", prov)
        prov = _your_default(prov)
        prov, _ = C.house_you(prov)
        prov = re.sub(r"(?i)\byou\s+was\b", "you were", prov)
        return (f"The Company has considered {where}. The limit in that Clause does not apply to the present "
                f"claim: by its proviso, {C.lower_first(C.strip_end(prov))}."
                # what follows the proviso: the facts that bring the claim within it
                + "".join(" " + C.end_stop(C.cap_first(C.house_you(x)[0])) for x in ans_[1:]))
    ans = _your_default(C.quiet(ans))
    ans = C.house_you(ans)[0]
    # "Clause 9.3 …" straight after "considered Clause 9.3": it, not the number again
    if num:
        ans = re.sub(r"(?i)^clause\s+" + re.escape(num) + r"(?![\d(.])", "it", ans)
    if re.search(r"(?i)\b(?:it\s+)?(?:does|do)\s+apply\b|\bapplies\b|\breduced\s+to\b|\blimited\s+to\b|\bcapped\b", ans):
        return (f"The Company has considered {where}{said}. Accordingly, "
                f"{C.lower_first(ans)}.")
    return (f"The Company has considered {where}{said}. That provision does not "
            f"limit the present claim, because {C.lower_first(ans)}.")


_KEEP_PERFORMING = re.compile(r"(?i)\b(?:until|up\s+to|till|pending|during)\b[^.;]{0,60}\b(?:effective\s+date|notice\s+period|termination)\b"
                              r"[^.;]{0,60}\b(?:continue|perform)|\bcontinue\s+to\s+perform\b[^.;]{0,80}\b(?:until|up\s+to|till|during)\b")


def repurchase_para(case: dict) -> str:
    """The Company's option to take back unsold stock, reserved (testers'
    decision, 28.12.2026). Only where the attached agreement gives one."""
    from . import clauses as K
    wd = str(case.get("wind_down") or "")
    if re.search(r"(?i)\bre-?purchase|\bbuy\s+back\b", wd):
        return ""
    r = K.repurchase_option(case.get("_clauses"))
    if not r:
        return ""
    no, price = r
    stmt = re.search(r"(?i)\bstatement\b|\binventory\b|\blist\s+of\b", wd)
    return (f"The Company reserves its option under Clause {no} to repurchase the unsold stock"
            + (f" at {price}" if price else "")
            + (", to be exercised after the statement is received." if stmt else "."))


def undertaking_default(cease_by: str) -> str:
    """The longer of the standard pair: stop within 48 hours, undertake within 7
    days; stop within 7 days, undertake within 15."""
    m = re.match(r"^(\d+) \([^)]*\) (?:(working|clear|calendar)\s+)?(\w+)", cease_by or "")
    if not m:
        return "7 (SEVEN) days"
    n, unit = int(m.group(1)), m.group(3).lower()
    if unit.startswith("hour") or (unit.startswith("day") and n < 7):
        return "7 (SEVEN) days"
    if unit.startswith("day") and n < 15:
        return "15 (FIFTEEN) days"
    return NORM.period(f"{2 * n} {(m.group(2) + ' ') if m.group(2) else ''}{unit}") or "30 (THIRTY) days"


def days_phrase(n: int) -> str:
    """4 -> "4 days", 1 -> "1 day". Never "day(s)"."""
    return f"{n} day" if n == 1 else f"{n} days"


_FROM_STOCK = re.compile(r"(?i)(\d[\d,]*)\s*(?:units?|tyres?|nos\.?|pieces?|pcs)\b"
                         r"(?:[^.;\n]|(?<=\d)\.(?=\d)){0,80}?\bfrom\s+"
                         r"(?:the\s+)?(?:company'?s\s+)?([A-Z][\w ]{0,40}?\s*(?:warehouse|depot|stock|plant|"
                         r"godown|inventory))")
# Units "from" a place are met from it only when they are supplied, not when
# their despatch from the affected plant is what the event has stopped.
_STOPPED = re.compile(r"(?i)\b(?:suspended|stopped|halted|disrupted|affected|cannot|could\s+not|unable|not\s+possible|"
                      r"shut|closed|flooded|damaged)\b")
_MET = re.compile(r"(?i)\b(?:meet|met|suppl\w*|fulfil\w*|deliver\w*|despatch\w*|dispatch\w*|sourc\w*|ship\w*|"
                  r"servic\w*|cover\w*|divert\w*|transfer\w*|drawn|made\s+good|allocat\w*)\b")


_UNITS = r"(?:units?|tyres?|nos\.?|pieces?|pcs)\b"
# "only 900 tyres of size 11R22.5 16PR are prevented": the part of the pending
# quantity the event actually stops. No other count may sit between the number
# and the verb, and "not affected" is not a claim.
_PREVENTED = re.compile(
    r"(?i)\b(?:only\s+)?(\d[\d,]*)\s*" + _UNITS
    + r"((?:(?!\d[\d,]*\s*" + _UNITS + r")(?:[^.;\n]|(?<=\d)\.(?=\d))){0,70}?)"
    r"\b(?:prevented|affected|stopped|cannot\s+be\s+(?:supplied|delivered|met|despatched|dispatched)|"
    r"undeliverable)\b")


def _from_where(text: str):
    """The first "N units … from the X plant/warehouse" that is a supply, not
    the despatch the event has stopped."""
    for m_ in _FROM_STOCK.finditer(text):
        # sentence ends, not the point in a tyre size ("11R22.5")
        ends = [x.start() for x in re.finditer(r"\.(?!\d)|;|\n", text)]
        a = max([e for e in ends if e < m_.start()], default=-1) + 1
        b = min([e for e in ends if e >= m_.end()], default=len(text))
        sent = text[a:b]
        if _MET.search(sent) and not _STOPPED.search(sent):
            return m_
    return None


# A row the person marked as not affected ("Nashik, unaffected", "divertible
# to Nashik") is not a quantity the force majeure claims (round five: the
# table totalled 2400 while the text said only 900 were prevented).
# "non-divertible", "cannot be diverted", "not divertible": affected, and
# claimed (recheck: they were dropped with the divertible rows).
_NOT_AFFECTED_ROW = re.compile(r"(?i)(?<!non-)(?<!non\s)(?<!in)\b(?:un-?affected|not\s+(?:affected|prevented|claimed)|"
                               r"(?<!not\s)(?<!non-)divertible|(?<!not\s)(?<!be\s)diverted|"
                               r"(?<!not\s)(?<!cannot\s)(?<!can't\s)can\s+be\s+(?:supplied|met|diverted|delivered)|"
                               r"to\s+be\s+(?:supplied|met)\s+from|(?<!not\s)(?<!be\s)met\s+from)\b")
_AFFECTED_ROW = re.compile(r"(?i)\bnon-?\s?divertible|\b(?:not|cannot|can't|could\s+not)\s+be\s+(?:diverted|supplied|"
                           r"met|delivered)|\bnot\s+divertible|\bindivertible")


_ROW_MARK = re.compile(r"(?i)[,;\s\u2013(-]+(?:prevented|affected|unaffected|not\s+(?:affected|prevented|claimed)|divertible(?:\s+to\s+"
                       r"[A-Z]\w+)?|to\s+be\s+(?:supplied|met)\s+from\s+[A-Z]\w+|met\s+from\s+[A-Z]\w+|can\s+be\s+(?:supplied|met)"
                       r"\s+from\s+[A-Z]\w+)\)?\s*$")
# "11R22.5 16PR", "295/80 R22.5", "10.00-20 16PR": what tells one row from another
_SIZE = re.compile(r"(?i)(?<![\w/.])(?:\d{1,3}(?:\.\d{1,2})?(?:/\d{2,3})?\s?R\s?\d{2}(?:\.\d)?|\d{1,2}\.\d{2}\s?-\s?\d{2}|"
                   r"\d{2,3}/\d{2,3}\s?-\s?\d{2}(?:\.\d)?)(?![\w/])")
_NOT_HIT = re.compile(r"(?i)\b(?:not\s+(?:be\s+)?(?:affected|prevented|claim\w*)|un-?affected|(?:can|will|shall)\s+(?:be\s+)?(?:suppl\w+|"
                      r"met|meet|deliver\w*|divert\w*)|not\s+claiming)\b")
_HIT = re.compile(r"(?i)\b(?:prevented|affected|stopped|cannot\s+(?:be\s+)?(?:suppl\w+|deliver\w*|met|meet|despatch\w*|dispatch\w*)|"
                  r"undeliverable)\b")


def _size_key(t: str) -> str:
    m = _SIZE.search(re.sub(r"\b\d{2}\.\d{2}\.\d{4}\b", " ", str(t or "")))
    return re.sub(r"[\s-]", "", m.group(0)).upper() if m else ""


def _row_hit(row: dict, told: str):
    """True when the affected-obligations text says this row's quantity is
    prevented, False when it says it is not, None when it does not say."""
    key = _size_key(row.get("period"))
    n = to_float(row.get("pend")) or to_float(row.get("sched"))
    if not key or not n:
        return None
    for sent in C.sentences(told):
        # each count with the words up to the next count: "supply 600 … from
        # Nashik, and the Nashik quantities of 520 … and 380 … are not affected"
        cuts = [m for m in re.finditer(r"(?<![\w./-])(\d[\d,]*)\s+(?:nos\.?\s+)?(?:tyres?|units?|tubes?|flaps?)\b", sent)]
        for m in cuts:
            if (to_float(m.group(1)) or 0) != n:
                continue
            seg_end = next((c.start() for c in cuts if c.start() > m.start()), len(sent))
            if _size_key(sent[m.end():seg_end]) not in ("", key):
                continue
            # the verb may stand before the count or after the last one listed
            clause = re.split(r"(?i),\s+and\s+(?:the|only)\s+|;\s*|,\s+while\s+|,\s+but\s+", sent[:m.start()])[-1] \
                + re.split(r"(?i),\s+and\s+the\s+|;\s*|,\s+while\s+|,\s+but\s+", sent[m.start():])[0]
            if _NOT_HIT.search(clause):
                return False
            if _HIT.search(clause):
                return True
    return None


# "The restoration estimate includes de-watering for five days, electrical
# inspection and certification for six days, …": how long the plant takes to
# restart, not a step to mitigate (testers' decision, 28.12.2026).
_DURATION = re.compile(r"(?i)\b(?:\d{1,3}|one|two|three|four|five|six|seven|eight|nine|ten|\w+teen|twenty(?:[\s-]\w+)?)\s*(?:\([a-z -]+\)\s*)?"
                       r"(?:working\s+)?(?:days?|weeks?)\b")
_ESTIMATE = re.compile(r"(?i)\b(?:restoration|restart|resumption|recovery|time)\b[^.;]{0,40}\b(?:estimate[sd]?|schedule|timeline|plan)\b|"
                       r"\bestimate[sd]?\b[^.;]{0,60}\b(?:days?|weeks?|resum\w+|restor\w+|restart\w*)\b")
# the plant's own name, then at most why it can be done from there
_PLANT = (r"(?P<where>(?:the\s+|its\s+)?(?:Company's\s+)?(?-i:[A-Z][\w-]*(?:\s+[A-Z][\w-]*)*)"
          r"(?:\s+(?:plant|factory|works|unit|facility|depot|warehouse))?)"
          r"(?:\s*,?\s+(?:because|as|since|where|which|whose|while|so|following|after)\b.*)?\s*$")
_ELSEWHERE = re.compile(r"(?i)^(?:the\s+company\s+|ceat(?:\s+limited)?\s+|we\s+)?(?:(?:can|will|shall|is\s+able\s+to)\s+(?:also\s+)?|is\s+|has\s+"
                        r"(?:arranged\s+to\s+|offered\s+to\s+)?)?(?:suppl(?:y|ying|ied)|meet(?:ing)?|divert(?:ing|ed)?|deliver(?:ing)?)\s+"
                        r"(?P<what>(?:the\s+)?\d[\d,]*\s+.+?)\s+from\s+" + _PLANT)
_ELSEWHERE_P = re.compile(r"(?i)^(?P<what>(?:the\s+)?\d[\d,]*\s+.+?)\s+(?:(?:can|will|shall|are\s+to|is\s+to)\s+be|are\s+being|is\s+being|are|is)\s+"
                          r"(?:supplied|met|diverted|delivered|divertible)\s+(?:from|to)\s+" + _PLANT)


def _elsewhere(x: str) -> str:
    """"CEAT can supply 600 tyres of 295/80 R22.5 from Nashik" -> "the supply
    of 600 tyres of 295/80 R22.5 from Nashik"."""
    t = C.strip_end(C.clean(x))
    m = _ELSEWHERE.match(t) or _ELSEWHERE_P.match(t)
    if not m or re.search(r"(?i)\bnot\b|\bcannot\b", t):
        return ""
    what = re.sub(r"(?i)^the\s+", "", m.group("what"))
    return f"the supply of {what} from {m.group('where')}"


# "Applications for movement passes … may be made to the Tahsildar" is what the
# Collector's order allows, printed as a step the Company was taking
# (29.12.2026). A step is an act done, under way or committed to.
_PURPOSE = re.compile(r"(?i),?\s+(?:so\s+that|so\s+as\s+to|in\s+order\s+(?:that|to)|to\s+ensure\s+that|such\s+that|which|who|where|until|once|"
                      r"as\s+soon\s+as|if|when|that|as)\s+.*$")
_ONLY_ALLOWED = re.compile(r"(?i)\b(?:may|might|can|could|should|must|would)\b|\b(?:is|are|was|were|be)\s+(?:\w+ly\s+)?(?:permitted|allowed|"
                           r"entitled|eligible|required|advised|directed|requested|permissible|possible|proposed|contemplated|considered|"
                           r"open|to\s+(?:be\s+(?:obtained|applied|sought|made|taken|procured)|apply|obtain|seek))\b|\b(?:subject\s+to|under)\s+(?:consideration|discussion|evaluation)\b|"
                           r"^(?:permission|provision|option|possibility|entitlement|liberty)\b")


_UNAFFECTED = re.compile(r"(?i)\b(?:not|un)[\s-]*(?:affected|prevented|impacted)\b|\bunaffected\b")


def only_allowed(x: str) -> bool:
    """A permission, an entitlement or a possibility, not something done."""
    t = C.strip_end(C.clean(x))
    main = _PURPOSE.sub("", t)
    return bool(_ONLY_ALLOWED.search(main if len(main.split()) >= 3 else t))


def allowed_steps(items: list) -> tuple[list, list]:
    """(steps, what is only allowed). Supply from another plant is stated as a
    step on the testers' decision of 28.12.2026, "can supply" or not."""
    kept, left = [], []
    for x in items:
        (left if only_allowed(x) and not _elsewhere(x) else kept).append(x)
    return kept, left


def _fm_clause(case: dict, key: str, role: str) -> tuple[str, str]:
    """(the sub-clause that carries `role`, what was said if it differs). The
    mitigation steps were introduced "as Clauses 14.2, 14.3 requires"; 14.2 is
    the notice clause (29.12.2026)."""
    from . import clauses as K
    raw = _bare_clause(case.get(key))
    nums = _clause_nos(raw)
    if not nums:
        return raw, ""
    idx = {str(n): str(t) for n, t in (case.get("_clauses") or [])}
    got = [n for n in nums if K.fm_role(idx.get(n)) == role]
    if not got and all(n in idx for n in nums):
        top = nums[0].split(".")[0] + "."
        got = [n for n, t in idx.items() if n.startswith(top) and K.fm_role(t) == role]
    if not got and len(nums) > 1:
        others = {_bare_clause(case.get(k)) for k in ("fm_def_clause", "fm_notice_clause", "fm_relief_clause", "fm_mitigate_clause",
                                                      "fm_continue_clause", "fm_payment_clause", "fm_end_clause") if k != key}
        left = [n for n in nums if n not in others]
        got = left if len(left) == 1 else []
    one = got[0] if got else " and ".join([", ".join(nums[:-1]), nums[-1]] if len(nums) > 1 else nums)
    return one, (raw if got and nums != [one] else "")


_MONTH_YEAR = re.compile(r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{4}\b")


def fm_schedule(case: dict) -> tuple[str, str]:
    """("December 2026 Schedule No. MCW/DS/2026/12", its number). The number
    identifies the obligations affected; it was split between two items in one
    round and dropped in the next (29.12.2026)."""
    from . import clauses as K
    said = C.strip_end(C.clean(answered(case.get("fm_schedule"))))
    per = [str(r.get("period") or "") for r in rows(case, "quantities")]
    told = [str(case.get(k) or "") for k in ("affected", "relief", "impact")]
    # an id typed on its own needs no "Schedule No." before it
    m = re.search(r"(?=[A-Z0-9/-]*\d)[A-Z0-9]+(?:[/-][A-Z0-9]+)+", said)
    no = K.schedule_no([said]) or (m.group(0) if m else "") or (said if re.fullmatch(r"[\w/.-]*\d[\w/.-]*", said) else "") \
        or K.schedule_no(per + told)
    if not no:
        return "", ""
    if re.search(r"(?i)\b(?:order|p\.?o\.?)\b", said) and not re.search(r"(?i)\bschedule\b", said):
        return said, no
    months = {x for p in per for x in _MONTH_YEAR.findall(p)}
    mon = (_MONTH_YEAR.search(said) or [""])[0] if _MONTH_YEAR.search(said) else (months.pop() if len(months) == 1 else "")
    return (mon + " " if mon else "") + "Schedule No. " + no, no


def mitigation_steps(items: list, case: dict) -> tuple[list, list, str]:
    """(steps, estimates left out, the supply step). The supply of part of the
    order from another plant is a step; it was dropped as repeating the
    affected paragraph until the testers' decision of 28.12.2026. When only
    that paragraph says it, it is taken from there."""
    out, est, sup = [], [], ""
    for x in items:
        if (_ESTIMATE.search(x) and _DURATION.search(x)) or len(_DURATION.findall(x)) >= 2:
            est.append(x)
            continue
        if re.search(r"(?i)\bnot\s+affected\b|\bunaffected\b", x):
            continue
        e = _elsewhere(x)
        if e:
            sup = sup or e
            out.append(e)
            continue
        out.append(x)
    if not sup:
        for sent in C.sentences(str(case.get("affected") or "")):
            for part in re.split(r"(?i);\s*|:\s+|,\s+(?:and|but|while)\s+(?=the\b|\d|[A-Z])", C.strip_end(sent)):
                e = _elsewhere(part)
                if e:
                    sup = e
                    break
            if sup:
                out.append(sup)
                break
    figs = lambda t: set(re.findall(r"\d+(?:[.,/-]\d+)*", t))
    if sup:
        # said once: "Nashik is supplying the 600 tyres" beside the step itself
        out = [x for x in out if x == sup or not (figs(x) and figs(x) <= figs(sup) and re.search(r"(?i)\bsuppl|\bdivert", x))]
    return list(dict.fromkeys(out)), est, sup


def fm_rows(case: dict) -> tuple[list, list]:
    """(rows claimed, rows not claimed). Read from the row's own label
    ("…, unaffected") or, where the labels are plain, from the affected-
    obligations text (round six: four plain rows totalled 2,400 pending over a
    paragraph that claimed 900). Unless every row can be placed and one of
    them is claimed, all are taken as claimed."""
    qty = [r for r in rows(case, "quantities") if str(r.get("period") or "").strip()]
    told = str(case.get("affected") or "") + " " + str(case.get("relief") or "")
    def out_(r):
        p_ = str(r.get("period") or "")
        return bool(_NOT_AFFECTED_ROW.search(p_)) and not _AFFECTED_ROW.search(p_)
    off = [out_(r) for r in qty]
    if not any(off):
        hits = [_row_hit(r, told) for r in qty]
        if any(h is True for h in hits) and all(h is not None for h in hits):
            off = [h is False for h in hits]
    if not any(off) or all(off):
        return qty, []
    return [r for r, o in zip(qty, off) if not o], [r for r, o in zip(qty, off) if o]


def _qn(v) -> str:
    f = to_float(v)
    if f is None:
        return str(v or "")
    return fmt_amount(f) if float(f).is_integer() else f"{f:g}"


def fm_split(case: dict, qty: list) -> dict:
    """How much of the pending quantity the force majeure claims, and how much
    is met some other way: dict(other, claimed, where, said).

    The round-two notice showed the whole pending quantity in its table while
    the text claimed only the part not met from stock; in round three the
    table showed all 2,400 tyres pending while the paragraph under it said
    only 900 were prevented. Table and text now take their figures from here.
    `said` is True when the affected/impact text already states the split, so
    the notice does not say it twice."""
    pend = sum(to_float(r.get("pend")) or 0 for r in qty)
    out = dict(other=0, claimed=pend, where="", said=False)
    if not pend:
        return out
    told = " ".join(str(case.get(k) or "") for k in ("affected", "impact"))
    for m_ in _PREVENTED.finditer(told):
        if re.search(r"(?i)\bnot\b|\bno\s+longer\b", m_.group(2) or ""):
            continue
        n = to_float(m_.group(1)) or 0
        if 0 < n < pend:
            w = _from_where(told + "\n" + str(case.get("mitigation") or ""))
            place_ = re.sub(r"(?i)^the\s+", "", w.group(2).strip()) if w else ""
            where = ("the Company's " + place_) if w and (to_float(w.group(1)) or 0) == pend - n else ""
            return dict(other=pend - n, claimed=n, where=where, said=True)
    m = _from_where(str(case.get("mitigation") or ""))
    if not m:
        return out
    n = to_float(m.group(1)) or 0
    if not 0 < n < pend:
        return out
    where = re.sub(r"(?i)^the\s+", "", m.group(2).strip())
    return dict(other=n, claimed=pend - n, where=f"the Company's {where}", said=False)


def fm_claimed(case: dict, qty: list) -> tuple[float, float, str]:
    """(units met otherwise, units claimed under force majeure, where from)."""
    s = fm_split(case, qty)
    return s["other"], s["claimed"], s["where"]


# A duty to pay the Company — not "pay the premium" on one's own policy.
_PAY_DUTY = re.compile(r"(?i)\b(?:make\s+payment|payment\s+(?:for|of|to\s+the\s+company|within)|"
                       r"pay(?:\s+to\s+the\s+company)?\s+(?:for|within|all|the\s+(?:price|invoices?|dues|outstanding|"
                       r"amounts?|sums?|balance)|invoices?|dues|amounts?\s+due)|paid\s+(?:for|within)|remit|"
                       r"settle\s+(?:the\s+|all\s+|your\s+)?(?:invoices?|dues|outstanding|account|bills?)|overdue|dues|"
                       r"outstanding|unpaid|credit\s+(?:period|terms)|invoices?\s+within)\b")
# What undoes each kind of breach. Read from the obligation (and the facts) when
# the person has not said what the cure is.
_CURES = (
    (r"\binsur\w*|\b(?:goods[- ]in[- ]transit|transit|stock|fire|marine|burglary)\s+(?:insurance\s+)?polic(?:y|ies)\b",
     "take out (or reinstate) the insurance cover the Agreement requires and produce to the "
                 "Company a copy of the policy and of the premium receipt"),
    (r"\bsub-?contract|\bsub-?let|\bsub-?licen|\bassign(?:s|ed|ing|ment)?\s+(?:or\s+\w+\s+)?(?:any\s+of\s+)?"
     r"(?:your\s+|its\s+|the\s+|this\s+)?(?:rights|obligations|benefit|agreement|contract|dealership)\b|"
     r"\bassignment\s+of\s+(?:the\s+|this\s+)?(?:agreement|rights|obligations|contract)",
     "stop the sub-contracting, bring to an end every arrangement under which any other person performs "
     "your obligations under the Agreement, and confirm the same to the Company in writing"),
    (r"\bminimum\s+(?:off-?take|lift|purchase|quantity)|\boff-?take\b",
     "place and lift orders making up the minimum quantity the Agreement requires"),
    (r"\bsecurity\s+deposit|\bbank\s+guarantee",
     "furnish (or replenish) the security deposit or bank guarantee the Agreement requires"),
    (r"\bcompet(?:ing|itor)|\bnon-?compet|\brival\s+brand",
     "stop dealing in competing products and confirm the same to the Company in writing"),
    (r"\boutside\s+(?:the|your)\s+(?:assigned\s+|allotted\s+)?territor|\bterritor(?:y|ial)\s+restrict|"
     r"\bonly\s+within\s+(?:the\s+|your\s+)?(?:assigned\s+|allotted\s+|agreed\s+)?territor",
     "confine your sales to the territory allotted under the Agreement"),
    (r"\b(?:books|records|accounts)\b.*\binspect|\baudit\b",
     "give the Company access to your books and records for inspection as the Agreement requires"),
)


_LOSS = re.compile(r"(?i)\b(?:loss|losses|lost|damage[sd]?|destroy\w*|stolen|theft|suffered|compensat\w*|indemn\w*)\b")
_DUES = re.compile(r"(?i)\b(?:outstanding|unpaid|overdue|invoice[sd]?|dues)\b")


def loss_claim(case: dict) -> bool:
    """The sum claimed is a loss the breach caused (tyres damaged while
    uninsured), not money owed under the Agreement: the facts speak of a loss
    or damage and not of unpaid invoices or dues."""
    facts = str(case.get("breach_facts") or "")
    return bool(_LOSS.search(facts)) and not _DUES.search(facts)


def payment_breach(case: dict) -> bool:
    """Is the obligation breached a duty to pay? Only then does paying cure it."""
    ob = str(case.get("obligation") or "")
    return bool(_PAY_DUTY.search(ob)) or (not ob.strip() and bool(_PAY_DUTY.search(
        str(case.get("breach_facts") or ""))) and not any(
        re.search(rx, str(case.get("breach_facts") or ""), re.I) for rx, _ in _CURES))


def cure_steps(case: dict) -> tuple[list[str], str]:
    """What the noticee must do to undo the breach, one step each.

    Typed steps are used as given; otherwise they are worked out from the
    obligation. The payment step is added by the caller, only for a breach
    that is non-payment."""
    typed = answered(case.get("cure_steps"))
    if typed:
        parts = [C.strip_end(x.strip(" ,")) for x in re.split(r"\s*(?:;|\n|\.\s+(?=[A-Z]))\s*", typed)]
        parts = [re.sub(r"(?i)^(?:and\s+|to\s+|by\s+|\(?[a-z0-9]\)\s*|[-•*]\s*)", "", x) for x in parts]
        return [C.lower_first(x) for x in parts if x], ""
    hay = " ".join(str(case.get(k) or "") for k in ("obligation", "breach_facts"))
    steps = [text for rx, text in _CURES if re.search(rx, hay, re.I)]
    if not steps and not payment_breach(case):
        return [], ("The notice calls on them to cure the breach but cannot say how: nothing in the "
                    "obligation says what undoes it. Answer “What must they do to cure it?” so the cure "
                    "is something they can actually do.")
    return steps, ""


_ENTRUSTED = re.compile(r"(?i)\bconsign|\bentrust|\bin\s+trust\b|\bbailment\b|\bon\s+approval\b|"
                        r"\bheld\s+(?:by\s+you\s+)?(?:for|on\s+behalf\s+of)\s+the\s+Company")


_AT_OUTSET = re.compile(r"(?i)never\s+intend|no\s+intention|from\s+the\s+(?:very\s+)?(?:start|outset|beginning)|"
                        r"\bfalse(?:ly)?\b|misrepresent|\bfake\b|forged|fictitious|non-existent|"
                        r"\bbefore\s+(?:handing|issuing|placing|taking|obtaining|receiving|giving)|"
                        r"already\s+(?:closed|stopped|insolvent)|abscond|closed\s+the\s+[\w\s-]{0,30}account|\binduc")


class Whole(str):
    """A paragraph of CEAT's approved wording: printed as one paragraph, never
    split at its sentences or laid out as points (the Section 29 paragraph of
    the approved cease-and-desist notice came out as two)."""


# --- cease and desist: which of CEAT's approved statute paragraphs apply ------
_TM_RIGHT = re.compile(r"(?i)trade\s*-?\s*marks?|\blogo\b|\bdevice\b|\bbrand\b|\(word\)|\bmarks?\b")
_TM_REGISTERED = re.compile(r"(?i)\bregistered\b|\breg(?:istration)?\.?\s*(?:no|number)\b|\bTM\s*No\b|"
                            r"\bclass\s+\d+\b")
_COUNTERFEIT = re.compile(r"(?i)\b(?:counterfeit\w*|fake|spurious|duplicate\s+(?:ceat\s+)?tyres?|"
                          r"false(?:ly)?\s+(?:applied\s+)?(?:trade\s*)?marks?|falsely\s+appl\w+|"
                          r"false\s+trade\s+description|not\s+(?:genuine|manufactured\s+by\s+(?:the\s+company|ceat)))\b")
_SIMILAR = re.compile(r"(?i)deceptively\s+similar|similar\s+(?:mark|name|logo|device|get-?up)|resembl\w*|"
                      r"phonetically|look[- ]?alike|variant\s+of")
_TM_GOODS = re.compile(r"(?i)\btyres?\b|\btubes?\b|\bflaps?\b")


def tm_facts(case: dict) -> dict:
    """What the cease-and-desist facts support, paragraph by paragraph of CEAT's
    approved notice: a trade mark at all; a registered one; used as it is (an
    identical mark) on the very goods; and counterfeit goods or a false mark.
    Each statute paragraph asserts its facts, so each needs them."""
    right = str(case.get("cnd_right") or "")
    acts = " ".join(str(case.get(k) or "") for k in ("cnd_acts", "cnd_stop", "_narrative"))
    tm = bool(_TM_RIGHT.search(right))
    fake = False
    for m in _COUNTERFEIT.finditer(acts):
        before = acts[max(0, m.start() - 25):m.start()]
        if not re.search(r"(?i)\b(?:not|no|nor|never|neither)\s+(?:\w+\s+){0,2}$", before):
            fake = True
            break
    marks = re.findall(r"(?i)\breg(?:istration)?\.?\s*(?:no|number)\b", right)
    many = (len(marks) > 1 or bool(re.search(r"(?i)trade\s*marks\b|\bmarks\b", right))
            or len(re.findall(r"(?i)\b(?:word\s+mark|logo|label|trade\s*mark)\b", right)) >= 2)
    own = re.findall(r"\b[A-Z][A-Z0-9]{2,}\b", right)
    named = [w for w in own if w not in ("CEAT", "TM", "INR", "CIN", "LLP", "PVT", "LTD")] + ["CEAT"]
    used_as_is = any(re.search(r"(?i)\b" + re.escape(w) + r"\b", acts) for w in named)
    identical = tm and (fake or (used_as_is and not _SIMILAR.search(acts)))
    return dict(tm=tm, registered=tm and bool(_TM_REGISTERED.search(right)),
                identical=identical, goods=bool(_TM_GOODS.search(acts)) or fake,
                counterfeit=tm and fake, n=2 if many else 1)


def cnd_statutes(case: dict) -> tuple[list[str], str, str]:
    """(paragraphs after "The said acts are without…", the s.135 sentences for
    the consequences paragraph, a note) — only CEAT's approved wording, from the
    cease-and-desist reference file, and only on the facts each one states."""
    f = tm_facts(case)
    if not f["tm"]:
        return [], "", ("No statutory provision is cited: CEAT's approved cease-and-desist notice has "
                        "statute paragraphs only for trade marks, and this right is not one. Counsel should "
                        "add the provisions settled for this matter before issue.")
    vals = dict(MARKS="the said trade mark" + ("s" if f["n"] > 1 else ""))

    def blk(label):
        t = T.block("cnd", label)
        if t is None:
            T.record("cnd", "block " + label)
            return ""
        return T.fill(t, vals, n=f["n"])

    paras, cons, why = [], [], []
    if f["registered"] and f["identical"] and f["goods"]:
        paras.append(blk("**TM s.29 infringement"))
    elif f["registered"]:
        why.append("the Section 29 paragraph is not used: CEAT's approved wording is for a mark used as it "
                   "is on the very goods it is registered for, and the facts do not show that")
    pass_off = blk("**TM s.27(2) passing off")
    if f["counterfeit"]:
        tail_ = blk("**TM passing off, counterfeit goods")
        pass_off = (pass_off + " " + tail_).strip()
    paras.append(pass_off)
    if f["counterfeit"]:
        paras.append(blk("**TM offences ss.103 to 105"))
        paras.append(blk("**BNS, counterfeit goods"))
    cons.append(blk("**TM s.135 reliefs"))
    if f["counterfeit"]:
        cons.append(blk("**TM criminal complaint"))
    note_ = ("The statute paragraphs are CEAT's approved cease-and-desist wording, used only on the facts "
             "each states" + ("" if f["counterfeit"] else
                              "; the offence paragraphs (Sections 103 to 105, and the BNS) are left out "
                              "because the facts do not show counterfeit goods or a false mark")
             + (". " + why[0][0].upper() + why[0][1:] if why else "")
             + ". Legal should confirm them against the facts before issue.")
    return [Whole(p) for p in paras if p], " ".join(c for c in cons if c), note_


def criminal_para(case: dict, goods: str, lead: str = "") -> str:
    """A criminal section only where the pleaded facts support it.

    The testers' round two: criminal breach of trust and cheating were cited in
    every cheque and recovery notice, with "fraudulent intention from the
    beginning", on nothing more than non-payment. Cheating needs a dishonest
    intention when the goods were obtained; criminal breach of trust needs
    property entrusted (consignment stock), and goods sold on credit are not.
    Each goes in only with the facts that show it, and the sentence that ties
    the facts to the offence says what those facts show for that offence."""
    facts = C.strip_end(C.clean(answered(case.get("dishonest_facts"))))
    if not facts:
        return ""
    facts = re.sub(r"(?i)^that\s+", "", facts)
    sentence = (lead + C.lower_first(facts)) if lead else (facts[:1].upper() + facts[1:])
    cheat = "cheating punishable under Section 318(4) of the Bharatiya Nyaya Sanhita, 2023"
    if _ENTRUSTED.search(facts):
        shows = ("These facts show that you dishonestly misappropriated, or converted to your own use, "
                 f"the {goods} entrusted to you, or their proceeds.")
        offences = "criminal breach of trust punishable under Section 316(2) of the Bharatiya Nyaya Sanhita, 2023"
        if _AT_OUTSET.search(facts):
            shows = shows[:-1] + f", and that you never intended to account for them when you obtained them."
            offences += ", and cheating punishable under Section 318(4) of the said Sanhita"
    else:
        shows = f"These facts show that you never intended to pay when you obtained the {goods}."
        offences = cheat
    return CL("Criminal offence — only on pleaded facts",
              "{{DISHONEST_FACTS}} {{WHAT_THE_FACTS_SHOW}} Your conduct therefore constitutes {{OFFENCES}}, "
              "causing wrongful loss to the Company and wrongful gain to {{GAINER}}.",
              dict(DISHONEST_FACTS=sentence + ".", WHAT_THE_FACTS_SHOW=shows, OFFENCES=offences,
                   GAINER="yourselves" if multi(case) else "yourself"))


_GOODS_LOST = re.compile(r"(?i)\b(?:fire|theft|stolen|flood\w*|burglary|destroy\w*|gutted|total\s+loss|damaged|lost)\b")
_IN_THEIR_HANDS = re.compile(r"(?i)\b(?:godown|warehouse|premises|depot|yard|custody|possession|transit)\b")


def with_custody(case: dict) -> tuple[dict, str]:
    """(case, note). Goods lost in the other side's hands, under an agreement
    with a safe-custody clause the obligation leaves out: the duty is pleaded
    from the clause's own words (round six: a godown fire notice cited only
    insurance and sub-contracting). An obligation the person typed is left as
    it is, with a note."""
    from . import clauses as K
    ob = str(case.get("obligation") or "").strip()
    facts = str(case.get("breach_facts") or "")
    if not ob or not (_GOODS_LOST.search(facts) and _IN_THEIR_HANDS.search(facts)):
        return case, ""
    found = K.custody_clause(case.get("_clauses"))
    if not found:
        return case, ""
    no, sent = found
    if no in _clause_nos(case.get("clause_no")) + _clause_nos(" ".join(re.findall(r"(?i)clauses?\s+[\d.()a-z]+", ob))) \
            or K._CUSTODY_RX.search(ob):
        return case, ""
    if "obligation" not in (case.get("_from_docs") or []):
        return case, (f"The goods were lost in the other side's hands, and Clause {no} of the attached agreement "
                      f"requires them to be kept safe (“{C.strip_end(sent)[:120]}”). The obligation does not mention "
                      "it. Consider adding it.")
    duties = C._duties(ob)
    if not duties:
        duties = [(False, re.sub(r"(?i)^to\s+", "", C.strip_end(ob)))]
    own = _clause_nos(case.get("clause_no"))
    parts = []
    for neg, d in duties:
        if not C._DUTY_TAG.search(d):
            c = C.clause_for(d, case.get("_clauses")) or (own[0] if len(own) == 1 else "")
            if not c:
                return case, (f"Clause {no} of the attached agreement requires the goods to be kept safe, and is not "
                              "cited. Consider adding it to the obligation.")
            d = f"{d} (Clause {c})"
        parts.append(("not " if neg else "") + d)
    m = re.match(r"(?i)^(?:the\s+)?[\w&' ]{2,40}?\s+shall\s+(.+)$", C.strip_end(sent), re.S)
    if not m:
        return case, ""
    duty = C._shall_rest(m.group(1))
    duty = re.sub(r"(?i)^to\s+", "", duty)
    nos = sorted(dict.fromkeys([no] + own), key=lambda c: [int(x) for x in re.findall(r"\d+", c)])
    out = dict(case, obligation="; ".join([f"{duty} (Clause {no})"] + parts), clause_no=", ".join(nos))
    return out, (f"Clause {no} (safe custody) is pleaded too: the goods were lost in the other side's hands and the "
                 "attached agreement lays that duty on them. Check the facts support it, or take it out of the "
                 "obligation.")


def build(kind: str, case: dict, notes: list | None = None) -> tuple[str, list[Block]]:
    case = without_placeholders(case)
    if kind == "breach":
        case, cust_ = with_custody(case)
    else:
        cust_ = ""
    ro = reg_office(case)
    T.reset(kind)
    head: list[Block] = []
    body: list[Block] = []            # free paragraphs that come before the numbered list
    li: list = []
    tail: list[str] = []
    annex: list[dict] = []      # schedules printed after the signature
    subject = ""
    opening = None
    collected: list[str] = [] if notes is None else notes

    def note(msg: str):
        if msg and msg not in collected:
            collected.append(msg)

    if cust_:
        note(cust_)
    # An agreement's title in title case, with "and", "of", "the" in lower case:
    # a title read with str.title() printed "Carrying And Forwarding".
    an_ = str(case.get("agreement_name") or "").strip()
    if an_ and C.title_case(an_) != an_:
        case = dict(case, agreement_name=C.title_case(an_))
    case = with_honorifics(case)

    multi_ = multi(case)
    if (kind in CONTACT_ONLY and str(case.get("noticee_type") or "").startswith("Company")
            and str(case.get("attn_name") or "").strip()
            and [d for d in rows(case, "directors") if str(d.get("name") or "").strip()]):
        note("A contact person was given, so the named individuals are shown as “Kind Attn.” rather "
             "than as noticees. This notice asserts nothing against anyone personally. Clear the "
             "‘Kind attention’ field if they should be addressed as parties.")
    elif (kind in CONTACT_ONLY and str(case.get("noticee_type") or "").startswith("Company")
          and [d for d in rows(case, "directors") if str(d.get("name") or "").strip()]):
        note("The individuals named are addressed as Noticees. For a notice that alleges nothing "
             "against them personally, a company's director is usually a contact rather than a "
             "party — put the name in ‘Kind attention’ if that is the case here.")
    if kind == "consumer":
        # the same heading treatment every other notice type gets
        if _our_ref(case):
            head.append(Block("p", text=_our_ref(case), bold=True))
        head.append(Block("p", text="Date: " + D(case, "reply_date", "date of this reply")))
        head.append(Block("stamp", text=case.get("mode") or MODES_DEFAULT, bold=True))
        head.append(Block("stamp", text="WITHOUT PREJUDICE", bold=True, underline=True))
        addr = "To,\n" + V(case, "advocate_name", "advocate") + ", Advocate\n" \
               + V(case, "advocate_address", "advocate's address")
        em_ = str(case.get("email") or "").strip()
        if em_:
            addr += f"\n\nCopy by email: {em_}"
        head.append(Block("addr", text=addr))
        ref_ = str(case.get("notice_ref") or "").strip()
        who_ = str(case.get("client_name") or "").strip()
        head.append(Block("re", text="Re: Your Notice dated "
                                     + D(case, "notice_date", "date of the incoming notice")
                                     + (f" bearing Ref. No. {ref_}" if ref_ else "")
                                     + (f", issued on behalf of {who_}" if who_ else "")
                                     + " (“Said Notice”)"))
        subject = "Reply to your Said Notice."
    else:
        if _our_ref(case):
            head.append(Block("p", text=_our_ref(case), bold=True))
        head.append(Block("p", text=D(case, "notice_date")))
        head.append(Block("stamp", text=case.get("mode") or MODES_DEFAULT, bold=True))
        if _copy_by_email(case):
            head.append(Block("stamp", text=_copy_by_email(case)))
        head.append(Block("stamp", text="WITHOUT PREJUDICE", bold=True, underline=True))
        head.append(Block("addr", text="To,\n" + noticee_block(case, kind)))

    # ------------------------------------------------------------ s138 ---
    if kind == "s138":
        # the review panel says what was left out (validate.py, as a critical flag)
        case, _late = SCHEMA.drop_late_cheques(case)
        chq = rows(case, "cheques")
        inv = rows(case, "invoices")
        n_chq = max(len(chq), 1)
        many = len(chq) > 1
        paid = part_paid(case)
        subject = T.subject("s138") or "Legal Notice u/s 138 r/w Section 141 of the Negotiable Instruments Act, 1881."
        opening = TP("s138", "We, CEAT Limited, having our Registered Office",
                     f"We, CEAT Limited, having our Registered Office at {ro}, serve upon you the following notice:")
        li.append(TP("s138", "That we are a Public Limited Company",
                     "That we are a Public Limited Company duly registered under the provisions of the "
                     "Companies Act, 1956, having our registered office at the address mentioned above. We deal "
                     "in the business of manufacture and sale of Tyres, Tubes and Flaps (hereinafter referred "
                     "to as the \"Goods\")."))

        business, role, bnote = C.fit_business(case.get("business"), case)
        note(bnote)
        if not business:
            business = "the business of purchase and sale of the Goods"
            if multi_:
                note("No nature of business was given; the standard wording “the business of purchase "
                     "and sale of the Goods” was used. Correct it if the noticee does something else.")
        dirs = [d.get("name", "") for d in rows(case, "directors") if d.get("name")]
        if is_llp(case):
            # An LLP is a body corporate; Section 141 reaches the designated
            # partners in charge, and a partner is not liable for its debts as a
            # partner of a firm would be.
            li.append(_one_dir(f"That you Noticee No. 1, {V(case,'noticee_name')}{_llpin(case)}, are a limited liability "
                      f"partnership incorporated under the Limited Liability Partnership Act, 2008, engaged in "
                      f"{business}; and {_dir_phrase(dirs)}, are its designated partners responsible for its "
                      "management and day-to-day operations, and are liable under Section 141 of the "
                      "Negotiable Instruments Act, 1881.", dirs))
        elif str(case.get("noticee_type") or "").startswith("Partnership"):
            li.append(_one_dir(f"That you Noticee No. 1, {V(case,'noticee_name')}, are a partnership firm "
                      f"registered under the Indian Partnership Act, 1932, engaged in {business}; and "
                      f"{_dir_phrase(dirs)}, are its partners responsible for its management and "
                      "day-to-day operations, and are jointly and severally liable for the obligations "
                      "of the said firm.", dirs))
        elif str(case.get("noticee_type") or "").startswith("Company"):
            li.append(_one_dir(f"That you Noticee No. 1, {V(case,'noticee_name')}{_cin(case)}, are a company registered in India "
                      f"engaged in {business}; and {_dir_phrase(dirs)}, are its directors responsible for "
                      "its management and day-to-day operations, and are liable under Section 141 of the "
                      "Negotiable Instruments Act, 1881.", dirs))
        else:
            li.append(CL("Noticee — individual",
                         "That you are the sole proprietor and the person in control and management of the "
                         "proprietorship concern {{FIRM_NAME}}, having your office and residential address "
                         "at {{ADDRESS}}, engaged in the business of purchase and sale of Goods.",
                         dict(FIRM_NAME=V(case, "firm_name", "firm name"),
                              ADDRESS=V(case, "noticee_address"))))

        bg, bgnote = C.fit_background(case.get("background"), case, multi_ and not sole(case))
        note(bgnote)
        if not bg and role:
            bg, _ = C.fit_dealing(role, case, "Noticee No. 1" if multi_ and not sole(case) else "you")
        if bg:
            li.append(bg)

        li.append(TP("s138", "That in the course of business",
                     "That in the course of business and against orders placed by you, the Company sold, "
                     "supplied and delivered the said Goods from time to time as per your requirements, which "
                     "were duly received, acknowledged and accepted by you without demur as to quality and/or "
                     "quantity."))
        if inv:
            lead = TP("s138", "That the Company supplied Goods vide",
                      "That the Company supplied Goods vide the following invoice(s), received by you "
                      "without complaint, against which you are liable to make payment:", n=len(inv))
            lead = lead.split(":")[0] + ":"
            li.append((lead, dict(head=["Invoice No.", "Invoice Date", "Amount (INR)"],
                                  rows=[[r.get("no") or blank("invoice no."),
                                         fmt_date(r.get("date")) or blank("invoice date"),
                                         fmt_amount(r.get("amt")) or blank("invoice amount")] for r in inv]
                                  + _total_row(inv, 3, 2))))
        else:
            li.append("That the Company supplied Goods vide invoices received by you without complaint, "
                      "against which you are liable to make payment: " + blank("invoice particulars"))
        if inv and case.get("_late_rows"):
            keep_t = sum(to_float(c.get("amt")) or 0 for c in chq)
            late_t = sum(to_float(c.get("amt")) or 0 for c in case["_late_rows"])
            nos = _join([str(c.get("no") or "") for c in case["_late_rows"]])
            n_late = len(case["_late_rows"])
            li.append("That this notice concerns the dishonoured "
                      + (f"cheques set out below, for {inr(keep_t)} in all. " if len(chq) > 1 else
                         f"cheque set out below, for {inr(keep_t)}. ")
                      + f"The sum of {inr(late_t)} covered by cheque no{'s' if n_late > 1 else ''}. {nos}, "
                      f"also issued against the said invoice{'s' if len(inv) > 1 else ''}, is dealt with "
                      "separately below.")

        disc = _discharge(inv, chq)
        if many:
            li.append((f"That {disc} of your admitted liability you issued the following cheques:",
                       dict(head=["Cheque No.", "Cheque Date", "Amount (INR)", "Drawn on"],
                            # Never an em dash here: a missing cheque date or bank
                            # printed as "—" was invisible to the blank check, and
                            # the notice downloaded as ready to issue without it.
                            rows=[[c.get("no") or blank("cheque no."),
                                   fmt_date(c.get("date")) or blank("cheque date"),
                                   fmt_amount(c.get("amt")) or blank("cheque amount"),
                                   c.get("bank") or blank("drawn-on bank")] for c in chq]
                            + _total_row(chq, 4, 2))))
        else:
            c = chq[0] if chq else {}
            amt_w = to_words(c.get("amt")) if to_float(c.get("amt")) else ""
            li.append(f"That {disc} of your admitted liability you issued cheque no. "
                      f"{c.get('no') or blank('cheque no.')} dated "
                      f"{fmt_date(c.get('date')) or blank('cheque date')} for INR "
                      f"{fmt_amount(c.get('amt')) or blank('cheque amount')}/-"
                      + (f" ({amt_w})" if amt_w else "")
                      + f" drawn on {c.get('bank') or blank('drawn-on bank')}{_drawer_phrase(case)}.")

        facts, uniform = chq_facts(case, chq)
        pres = fmt_date(case.get("presented_date"))
        pres_rows = [fmt_date(str(c.get("pres") or "").strip()) for c in chq]
        own_pres = any(pres_rows) and len(set(pres_rows)) > 1
        if len(facts) > 1 and not uniform:
            head_ = ["Cheque No."] + (["Presented on"] if own_pres else []) + \
                    ["Returned unpaid on", "Reason", "Bank memo dated"]
            li.append((f"That the aforesaid cheques were presented for clearance"
                       + (f" on {pres}" if pres and not own_pres else "")
                       + " and, to our shock, were returned unpaid by the drawee bank, as follows:",
                       dict(head=head_,
                            rows=[[n_ or blank("cheque no.")]
                                  + ([pr or blank("date of presentation")] if own_pres else [])
                                  + [fmt_date(d) or blank("date of dishonour"),
                                     f"“{r}”" if r else blank("reason on memo"),
                                     fmt_date(m) or blank("bank memo date")]
                                  for (n_, d, r, m), pr in zip(facts, pres_rows)])))
        else:
            if facts:
                _, d0, r0, m0 = facts[0]
            else:
                d0 = str(case.get("dishonour_date") or "").strip()
                r0 = str(case.get("dishonour_reason") or "").strip()
                m0 = str(case.get("memo_date") or "").strip()
            t7 = TP("s138", "That the aforesaid cheque(s) was/were presented for clearance",
                    "That the aforesaid cheque(s) was/were presented for clearance and, to our shock, returned "
                    "unpaid on {{DISHONOUR_DATE}} for the reason \"{{DISHONOUR_REASON}}\" vide bank memo dated "
                    "{{DISHONOUR_MEMO_DATE}}.",
                    dict(DISHONOUR_DATE=fmt_date(d0) or blank("date of dishonour"),
                         DISHONOUR_REASON=r0 or blank("reason on memo"),
                         DISHONOUR_MEMO_DATE=fmt_date(m0) or blank("bank memo date")), n=n_chq)
            pres = pres or next((x for x in pres_rows if x), "")
            if pres:
                t7 = t7.replace("presented for clearance", f"presented for clearance on {pres}", 1)
            li.append(t7)
        if in_time_line(case, chq):
            li.append(in_time_line(case, chq))
        # A cheque left out as out of time is said to be left out, with the
        # reason, and the right that survives is reserved. Round two: it was
        # dropped in silence and the invoice table still showed the full sum.
        late_rows = case.get("_late_rows") or []
        if late_rows:
            import datetime as _dt
            lt = sum(to_float(c.get("amt")) or 0 for c in late_rows)
            descr, exp_ = [], []
            for c in late_rows:
                m_ = parse_date(c.get("_memo"))
                memo_d = fmt_date(c.get("memo")) if c.get("_recd") else fmt_date(m_)
                descr.append(f"cheque no. {c.get('no') or blank('cheque no.')} dated "
                             f"{fmt_date(c.get('date')) or blank('cheque date')} for "
                             f"{inr(c.get('amt')) if to_float(c.get('amt')) else blank('cheque amount')}, "
                             "returned unpaid" + (f" vide bank memo dated {memo_d}" if memo_d else ""))
                exp_.append(fmt_date(m_ + _dt.timedelta(days=30)))
            one = len(late_rows) == 1
            n_inv = len(rows(case, "invoices"))
            against = ("against the invoice set out above" if n_inv == 1 else
                       "against the invoices set out above" if n_inv else "to the Company")
            li.append(f"That {_join(descr)}, {'is' if one else 'are'} not the subject of this notice: the period "
                      "of 30 (THIRTY) days from " + ("receipt of " if all(c.get("_recd") for c in late_rows) else "")
                      + "the bank's memo, within which a notice under Section 138 of the "
                      "Negotiable Instruments Act, 1881 had to be given, expired on "
                      + _join(list(dict.fromkeys(exp_))) + f". The sum of {inr(lt)} ({to_words(lt)}) covered by "
                      f"{'that cheque' if one else 'those cheques'} nevertheless remains due "
                      + ("to the Company " + against if n_inv else against)
                      + ", and the Company expressly reserves its right to recover it, "
                      "together with interest, by civil proceedings.")

        # Part-payments: stated as facts with the balance, or not at all. The
        # answer box's own words are never printed — that is how "No further
        # part-payment has been made… the demand is limited to…" became para 8.
        if paid:
            tot = sum(to_float(c.get("amt")) or 0 for c in chq)
            pdate = fmt_date(case.get("part_paid_date"))
            bal = tot - paid
            li.append(f"That after the dishonour of the aforesaid {'cheques' if many else 'cheque'}, you "
                      f"have paid a sum of {inr(paid)} ({to_words(paid)})" + (f" on {pdate}" if pdate else "")
                      + f", and a balance of {inr(bal)} ({to_words(bal)}) remains payable against the "
                      f"dishonoured {'cheques' if many else 'cheque'}.")
        elif paid is None:
            note("A part-payment is mentioned but no amount is given, so no part-payment paragraph was "
                 "added. State the amount received and its date.")

        t9 = TP("s138", "That despite our repeated efforts",
                "That despite our repeated efforts to contact you for payment of the balance amount against "
                "the dishonoured cheque(s), you have failed and neglected to pay, demonstrating your disregard "
                "for the consequences of non-payment.", n=n_chq)
        if not paid:
            t9 = t9.replace("the balance amount", "the amount")   # nothing has been paid — no "balance"
        li.append(t9)
        # No criminal section by default. A cheque that bounced is the Section
        # 138 offence and nothing more; goods on credit are not held in trust,
        # and non-payment alone does not show a dishonest plan at the start.
        crim = criminal_para(case, "Goods", lead="That ")
        if crim:
            li.append(crim)
        amt = to_float(case.get("amount"))
        t11 = TP("s138", "Hence, through this notice, you are called upon",
                 "Hence, through this notice, you are called upon to remit to the Company the entire legally "
                 "enforceable debt of INR {{AMOUNT_DEMANDED_FIGURES}} ({{AMOUNT_DEMANDED_WORDS}}) against the "
                 "dishonoured cheque(s), within a period of 15 (FIFTEEN) days from the date of receipt of this "
                 "notice, failing which the Company shall be constrained to initiate appropriate legal "
                 "proceedings against you, for which you shall be solely responsible for the costs and "
                 "consequences arising therefrom.",
                 dict(AMOUNT_DEMANDED_FIGURES=(fmt_amount(amt) + "/-") if amt else blank("amount demanded"),
                      AMOUNT_DEMANDED_WORDS=W(case)), n=n_chq)
        li.append(t11.replace("you are called upon", f"{you(case)} are called upon", 1))
        tail.append(CL("Retention note", "Please note that a copy of this notice has been retained by us "
                                         "for future reference."))

    # -------------------------------------------------------- recovery ---
    elif kind == "recovery":
        rate = _rate(case)
        amt = to_float(case.get("amount"))
        figs = (fmt_amount(amt) + "/-") if amt else blank("amount")
        words = W(case)
        subj = T.subject("recovery") or ("Demand notice for recovery of dues amounting to INR {{AMOUNT_FIGURES}} "
                                         "({{AMOUNT_WORDS}}) along with interest @ {{INTEREST_RATE}}% p.a.")
        subject = T.fill(subj, dict(AMOUNT_FIGURES=figs, AMOUNT_WORDS=words, INTEREST_RATE=rate))
        vals = dict(AMOUNT_FIGURES=figs, AMOUNT_WORDS=words, INTEREST_RATE=rate,
                    AS_ON_DATE=D(case, "as_on_date", "as-on date"))
        li.append(TP("recovery", "CEAT Limited (\"the Company\") is a Public Limited Company",
                     f"CEAT Limited (\"the Company\") is a Public Limited Company duly incorporated under the "
                     f"provisions of the Companies Act, 1956, having its Registered Office at {ro}."))
        li.append(TP("recovery", "The Company deals in the business",
                     "The Company deals in the business of manufacture and sale of Tyres, Tubes and Flaps "
                     "(hereinafter referred to as the \"Said Materials\")."))
        rel = C.appointment_sentence(case.get("relationship"))
        fit = C.fitted(case, "relationship", rel)
        dirs = [d.get("name", "") for d in rows(case, "directors") if d.get("name")]
        if multi_:
            # A company or firm with no director or partner named is still a
            # company: it was described as "the sole proprietor … of the
            # proprietorship concern [● firm name]" (edge cases, 24.12.2026).
            kindword = "partners" if str(case.get("noticee_type") or "").startswith("Partnership") else "directors"
            firmword = ("a partnership firm registered under the Indian Partnership Act, 1932"
                        if kindword == "partners" else "a company registered in India")
            if is_llp(case):
                kindword = "designated partners"
                firmword = ("a limited liability partnership incorporated under the Limited Liability "
                            "Partnership Act, 2008")
            # "Act, 1932 engaged" wants its comma; "registered in India engaged" is
            # the approved recovery notice's own wording and stays.
            if firmword[-1].isdigit():
                firmword += ","
            who = _one_dir(f"{_that_you(case)}{V(case,'noticee_name')}{_llpin(case) or _cin(case)}, are {firmword} engaged "
                           "in the business of purchase and sale of the Said Materials"
                           + (f"; and {_dir_phrase(dirs)}, are its {kindword} responsible for its management and "
                              "day-to-day operations." if dirs else "."), dirs)
            relsent = (C.end_stop(fit["text"]) if fit else
                       C.fit_dealing(rel, case, "Noticee No. 1" if dirs else "you", prefix="")[0])
            li.append(who + (f" {relsent}" if relsent else ""))
        else:
            who = CL("Noticee — individual",
                     "That you are the sole proprietor and the person in control and management of the "
                     "proprietorship concern {{FIRM_NAME}}, having your office and residential address at "
                     "{{ADDRESS}}, engaged in the business of purchase and sale of Goods.",
                     dict(FIRM_NAME=V(case, "firm_name", "firm name"), ADDRESS=V(case, "noticee_address")))
            who = who.replace("purchase and sale of Goods", "purchase and sale of the Said Materials")
            relsent = (C.end_stop(fit["text"]) if fit else C.fit_dealing(rel, case, "you", prefix="")[0])
            li.append(who + (f" {relsent}" if relsent else ""))
        li.append(TP("recovery", "That in the course of business",
                     "That in the course of business and against orders placed by you, the Company sold, "
                     "supplied and delivered the Said Materials from time to time, duly received, acknowledged "
                     "and accepted by you without demur as to quality and/or quantity."))
        li.append(TP("recovery", "Towards the supply",
                     "Towards the supply, the Company raised various invoices and maintained a running and "
                     "continuous account of your transactions reflecting the amounts due and payable."))
        p6 = TP("recovery", "The Said Materials were received by you",
                "The Said Materials were received by you in full satisfaction, and you were liable to pay "
                "the invoice amounts, the Company having supplied on the assurance of payment within 30 "
                "days from the date of invoice. However, you have failed to pay the outstanding invoices.")
        # The template's 30 days is the usual credit period, not this one's: where
        # the relationship states another, the notice says that one throughout.
        cm6 = _CREDIT_DAYS.search(str(case.get("relationship") or ""))
        if cm6 and int(cm6.group(1)) != 30:
            n6 = int(cm6.group(1))
            p6 = p6.replace("within 30 days from the date of invoice",
                            f"within {n6} ({NORM._num_words(n6).lower()}) days from the date of invoice")
        li.append(p6)
        p7 = TP("recovery", "As per the Company's records",
                "As per the Company's records, as on {{AS_ON_DATE}} a total outstanding amount of INR "
                "{{AMOUNT_FIGURES}} ({{AMOUNT_WORDS}}) is pending from you towards the Said Materials supplied. "
                "The Statement of Account is as follows:", vals)
        soa = rows(case, "soa")
        if soa:
            total = sum(to_float(r.get("amt")) or 0 for r in soa)
            li.append((p7, dict(head=["SR No.", "Invoice / Reference", "Document Date", "Outstanding (INR)"],
                                rows=[[str(i), r.get("ref") or blank("invoice / reference"),
                                       fmt_date(r.get("date")) or blank("document date"),
                                       fmt_amount(r.get("amt")) or blank("outstanding amount")]
                                      for i, r in enumerate(soa, 1)]
                                     + [["", "Total", "", fmt_amount(total)]])))
        else:
            li.append(re.sub(r"\s*The Statement of Account is as follows:\s*$", "", p7))
        li.append(TP("recovery", "Despite the Company's vigorous follow-ups",
                     "Despite the Company's vigorous follow-ups, you have failed to make payment as per the "
                     "agreed terms and conditions."))
        p9 = TP("recovery", "As per the agreed terms of the invoices",
                "As per the agreed terms of the invoices, you are liable and duty-bound to pay the outstanding "
                "amount of INR {{AMOUNT_FIGURES}} ({{AMOUNT_WORDS}}) as on {{AS_ON_DATE}}.", vals)
        li.append(p9.replace("you are liable", f"{you(case)} are liable", 1))
        if str(case.get("principal") or "").strip() or str(case.get("tax") or "").strip():
            li.append(CL("Amount breakup",
                         "The aforesaid outstanding amount of INR {{AMOUNT_FIGURES}} comprises a principal sum "
                         "of INR {{PRINCIPAL_AMOUNT}} and applicable GST/tax of INR {{TAX_AMOUNT}}, as reflected "
                         "in the invoices referred to above.",
                         dict(AMOUNT_FIGURES=figs,
                              PRINCIPAL_AMOUNT=(fmt_amount(case.get("principal")) + "/-")
                              if to_float(case.get("principal")) else blank("principal"),
                              TAX_AMOUNT=(fmt_amount(case.get("tax")) + "/-")
                              if to_float(case.get("tax")) else blank("tax component"))))
        for extra_ in (stock_para(case, note=note), cap_para(case)):
            if extra_:
                li.extend(extra_) if isinstance(extra_, list) else li.append(extra_)
        p11 = TP("recovery", "In the aforesaid circumstances",
                 "In the aforesaid circumstances, the Company hereby calls upon you to pay the aforesaid sum of "
                 "INR {{AMOUNT_FIGURES}} ({{AMOUNT_WORDS}}) along with interest @ {{INTEREST_RATE}}% p.a.", vals)
        if multi_ and not sole(case):
            p11 = p11.replace("calls upon you to pay", "calls upon you, jointly and severally, to pay", 1)
        frm = C.strip_end(C.clean(case.get("interest_from")))
        if frm:
            base11 = p11 if p11.endswith("p.a.") else p11.rstrip(" .")
            p11 = base11 + " " + (frm if frm.lower().startswith("from") else "from " + frm) \
                  + " until realisation."
        li.append(p11)
        # The interest worked out, not just its rate: the round-two notice
        # claimed 8% "from the due date of each invoice" with no figure.
        nd_i = parse_date(case.get("notice_date"))
        start_of = None
        how = ""
        from datetime import timedelta as _td
        frm_date = parse_date(re.sub(r"(?i)^\s*(?:from|w\.?e\.?f\.?)\s+", "", frm or "").strip(" .,"))
        if re.search(r"(?i)due\s+date", frm or ""):
            cm = _CREDIT_DAYS.search(" ".join(str(case.get(k) or "") for k in ("relationship", "interest_from")))
            credit = int(cm.group(1)) if cm else 30
            if not cm:
                note("Interest is worked out from the due date of each invoice, taken as 30 days from its "
                     "date because no credit period is stated. Check the credit period and correct it if different.")
            start_of = lambda r_, d=credit: (parse_date(r_.get("date")) + _td(days=d)
                                             if parse_date(r_.get("date")) else None)
            how = (f"from the due date of each invoice ({credit} days from its date"
                   + (", as stated above)" if cm else ")"))
        elif re.search(r"(?i)date\s+of\s+(?:each|the\s+respective|the)\s+invoices?", frm or ""):
            start_of = lambda r_: parse_date(r_.get("date"))
            how = "from the date of each invoice"
        elif re.search(r"(?i)as[- ]on", frm or "") and parse_date(case.get("as_on_date")):
            start_of = lambda r_: parse_date(case.get("as_on_date"))
            how = f"from {fmt_date(case.get('as_on_date'))}, the date the outstanding is stated as on"
        elif frm_date:
            start_of = lambda r_: frm_date
            how = f"from {fmt_date(frm_date)}"
        if start_of and nd_i:
            irows, itot = interest_working(soa, rate, nd_i, start_of)
            if irows and not itot:
                # "INR 0/- ()" (edge cases, 24.12.2026)
                note(f"No interest has accrued by the date of this notice ({fmt_date(nd_i)}), so no working is "
                     "printed. Check the notice date against the due dates of the invoices.")
            elif irows:
                # "@ 12% p.a." as the approved recovery notice writes it, and an SR
                # No. column so "Total" sits under the reference in both tables.
                li.append((f"The interest @ {rate}% p.a. {how}, worked out to the date of this notice, "
                           "is as follows:",
                           dict(keep=True,
                                head=["SR No.", "Invoice / Reference", "Outstanding (INR)", "Interest from",
                                      f"Days to {fmt_date(nd_i)}", "Interest (INR)"],
                                rows=[[str(i_)] + r_ for i_, r_ in enumerate(irows, 1)]
                                + [["", "Total", fmt_amount(sum(to_float(r_.get("amt")) or 0 for r_ in soa)),
                                    "", "", fmt_amount(itot) or "0"]])))
                li.append(f"The interest due as on {fmt_date(nd_i)} is accordingly {inr(itot)} "
                          f"({to_words(itot)}), and interest continues to run @ {rate}% p.a. on the "
                          "outstanding sum until realisation.")
        elif re.search(r"(?i)this\s+notice", frm or ""):
            pass                                   # nothing has accrued at the notice date
        elif frm and not start_of:
            note(f"Interest runs “{frm}”, which could not be turned into a date for each invoice, so the "
                 "interest is not worked out and no figure is given. Give a date, or say “from the due date "
                 "of each invoice”.")
        disc = discount_para(case, case.get("amount"), kind)
        if disc:
            li.append(disc)
        # Unpaid invoices are a civil debt: no BNS section and no threat of
        # criminal proceedings unless the facts pleaded show a dishonest plan.
        crim = criminal_para(case, "Said Materials")
        if crim:
            li.append(crim)
        last_ = TP("recovery", "In case you fail to pay the aforesaid amount",
                   "In case you fail to pay the aforesaid amount within 10 days from the date of receipt of "
                   "this notice, the Company will initiate appropriate legal proceedings against you at your "
                   "entire risk as to costs and consequences.")
        if crim:
            last_ = last_.replace("appropriate legal proceedings against you",
                                  "appropriate legal proceedings, civil as well as criminal, against you", 1)
        dd_ = re.match(r"^\s*(\d{1,3})\b", str(case.get("demand_days") or ""))
        if dd_ and dd_.group(1) != "10":
            # The agreement's period, not the template's: a suit on day 11 of a
            # 15-day contractual period is CEAT breaking its own contract.
            last_ = re.sub(r"within 10 days", f"within {dd_.group(1)} days", last_, count=1)
        li.append(last_)

    # -------------------------------------------------------- consumer ---
    elif kind == "consumer":
        opening_tpl = T.block("consumer", "**Opening / general denial:**") or (
            "We, CEAT Limited (\"Company\"), are in receipt of the Said Notice dated {{NOTICE_DATE}} issued on "
            "behalf of your client {{CLIENT_NAME}}, {{CLIENT_RELATION}}, residing at {{CLIENT_ADDRESS}}. At the "
            "outset, the Said Notice is factually baseless, patently incorrect, mala fide and unsustainable "
            "under law. Unless specifically admitted, nothing in the Said Notice shall be deemed admitted or "
            "accepted by us. It also appears that your client has not properly apprised you of the facts.")
        if T.block("consumer", "**Opening / general denial:**") is None:
            T.record("consumer", "block **Opening / general denial:**")
        # Optional details drop out cleanly instead of leaving a blank in the reply.
        if not str(case.get("client_relation") or "").strip():
            opening_tpl = opening_tpl.replace(", {{CLIENT_RELATION}}", "")
        if not str(case.get("client_address") or "").strip():
            opening_tpl = opening_tpl.replace(", residing at {{CLIENT_ADDRESS}}", "")
        # A firm does not reside: "M/s Shivneri Logistics, a proprietary concern of
        # Mr. X … residing at" put the firm in someone's home.
        cname_ = str(case.get("client_name") or "")
        if re.search(r"(?i)\bM/s\b|proprietary concern|\b(?:pvt|private|ltd|limited|llp|transport|logistics|"
                     r"traders|enterprises|agencies|company|co\.)\b", cname_):
            opening_tpl = opening_tpl.replace("residing at {{CLIENT_ADDRESS}}",
                                              "having its place of business at {{CLIENT_ADDRESS}}")
        rel_ = C.strip_end(C.clean(case.get("client_relation")))
        # "Proprietary concern operating a fleet of goods carriages" restates the
        # name and describes the business; it is not the client's relation to anyone.
        if rel_ and re.match(r"(?i)(?:a\s+)?(?:proprietary|partnership|private|public)?\s*concern\b|"
                             r"(?:a\s+)?(?:firm|company|business)\s+(?:operating|engaged|running|carrying)", rel_):
            rel_ = ""
            opening_tpl = opening_tpl.replace(", {{CLIENT_RELATION}}", "")
        body.append(Block("p", text=T.fill(opening_tpl, dict(
            NOTICE_DATE=D(case, "notice_date", "date of the incoming notice"),
            CLIENT_NAME=V(case, "client_name", "client's name"),
            CLIENT_RELATION=rel_,
            CLIENT_ADDRESS=C.strip_end(C.clean(case.get("client_address")))))))
        if case.get("blk_a") is not False:
            body.append(Block("p", text="A) " + BL(
                "consumer", "**(A) Business / principal-to-principal:**",
                "We are engaged, inter alia, in manufacturing and marketing of tyres, tubes and flaps "
                "(\"Products\"). We sell our Products to our authorized dealers and to Original Equipment "
                "Manufacturers on a principal-to-principal basis. After such sale, we are not aware of onward "
                "sales by those dealers/OEMs to their customers/consumers.")))
        if case.get("blk_b") is not False:
            wnote = C.strip_end(C.clean(case.get("warranty_note")))
            body.append(Block("p", text="B) " + BL(
                "consumer", "**(B) Warranty procedure:**",
                "The Products are subject to the warranty obligations detailed on our Company website, along "
                "with the procedure to claim warranty. Our procedure requires the tyre(s)/tube(s) under claim to "
                "be submitted to the dealer/OEM/us for inspection; on receipt we issue a claim receipt, our "
                "Technical Service Engineer examines the item, and the disposition is communicated to the "
                "consumer with a copy of the inspection report. For sizes that cannot be transported, our "
                "Engineer may inspect at the consumer's premises if desired.")))
            if wnote:
                # Round four: the added sentences repeated paragraph C ("the dealer
                # invoice was issued on its own account") inside CEAT's approved
                # block. The block prints as approved; legal may add them back.
                note("Paragraph B prints CEAT's approved warranty block only. Your warranty note was not "
                     f"added to it: “{C.end_stop(wnote)}” Add it back by hand if legal wants it.")
        if case.get("blk_c") is not False:
            status = dealer_status(case)
            dealer = C.strip_end(C.clean(case.get("dealer"))) or blank("dealer / OEM")
            if status == "No":
                c_text = BL("consumer", "**(C) No privity of contract:**",
                            "It is an admitted fact that your client has not purchased tyres from us or our "
                            "authorized dealer. Your client purchased {{VEHICLE/PRODUCT}} from {{DEALER/OEM}}. We "
                            "have no contractual, commercial or legal relationship with your client, who is "
                            "admittedly not our direct customer. In the absence of privity of contract or other "
                            "legal nexus, we neither owe any obligation nor bear any responsibility towards your "
                            "client, and cannot be held liable for any representations or acts of {{DEALER/OEM}}. "
                            "Any such claims lie solely against the parties who dealt directly with your client.",
                            {"VEHICLE/PRODUCT": C.strip_end(C.clean(case.get("product"))) or blank("vehicle / product"),
                             "DEALER/OEM": dealer})
            elif status == "Yes":
                # The purchase WAS from an authorised dealer. The approved block
                # would assert the opposite — a false statement in a signed reply.
                c_text = ("We note that the purchase relied upon was made from " + dealer + ", which describes "
                          "itself as an authorised dealer of the Company. That invoice is the dealer's own "
                          "document, and the sale recorded therein is a sale by the dealer to your client on a "
                          "principal-to-principal basis. Our obligations, if any, are confined to the limited "
                          "warranty referred to above and to the procedure prescribed thereunder.")
                note("The purchase was from an authorised CEAT dealer, so the approved no-privity block "
                     "(which says the opposite) was replaced with a limited-warranty paragraph. That "
                     "paragraph is not CEAT-approved wording — legal must confirm it.")
            else:
                c_text = ("Your client has not purchased any Product directly from us. The purchase relied upon "
                          "was made from " + dealer + ", and the sale recorded in that dealer's invoice is a sale "
                          "by the dealer to your client on the dealer's own account. Our obligations, if any, are "
                          "confined to the limited warranty referred to above and the procedure prescribed "
                          "thereunder. Our right to verify the said invoice and the status of the said dealer "
                          "from our records is expressly reserved.")
                note("It is not confirmed whether the dealer is an authorised CEAT dealer, so the approved "
                     "no-privity block was NOT used (it would assert they are not). A cautious paragraph "
                     "that reserves the point was used instead — answer the dealer question to use the "
                     "approved block, and have legal confirm the wording.")
            body.append(Block("p", text="C) " + c_text))

        claim = fmt_date(case.get("claim_date"))
        insp = C.strip_end(reply_voice(C.clean(case.get("inspection")))[0])
        if insp:
            # "on inspection the item was found inspection report … records that…"
            # stitched a finding to a sentence that has its own verb; and "not
            # eligible" contradicted a finding that accepted some of the items.
            whole = bool(C._FINITE.search(insp)) and not re.match(
                r"(?i)(?:to be|that|not|beyond|outside|caused|due|damaged|worn|cut|bulg|under|over)\b", insp)
            part_ok = part_accepted(case, insp)
            rep_ = re.match(r"(?i)^(?:the\s+|our\s+)?(?:tse\s+|technical\s+)?inspection\s+report\s*"
                            r"(?:no\.?|number)?\s*([\w/.-]*\d[\w/.-]*)?(?:\s+dated\s+([\d./-]+))?\s*[,:;—–-]*\s*(.*)$",
                            insp)
            if rep_ and rep_.group(3) and not whole:
                # "on inspection the item was found inspection Report No. …" — a
                # report reference stitched where a finding belongs.
                ref_ = " ".join(x for x in (f"No. {rep_.group(1)}" if rep_.group(1) else "",
                                            f"dated {fmt_date(rep_.group(2)) or rep_.group(2)}"
                                            if rep_.group(2) else "") if x)
                rest_ = C.lower_first(re.sub(r"(?i)^(?:records|states|finds|found)\s+(?:that\s+)?", "", rep_.group(3)))
                insp = (f"our Inspection Report{(' ' + ref_) if ref_ else ''} records "
                        + ("that " if C._FINITE.search(rest_) else "") + rest_)
                whole = True
            if whole:
                t = ("For the record: " + (f"we received the warranty claim on {claim}. " if claim else "")
                     + C.cap_first(C.end_stop(insp)))
                tail_ = ("" if part_ok else
                         " The claim is accordingly not eligible under our warranty policy")
                if part_ok:
                    tail_ = (" The items not accepted are accordingly not eligible under our warranty "
                             "policy")
                t = C.strip_end(t) + "." + tail_
            else:
                t = ("For the record: " + (f"we received the warranty claim on {claim}; " if claim else "")
                     + f"on inspection the item was found {C.lower_first(insp)}, and "
                     + ("the items not accepted are accordingly not eligible under our warranty policy"
                        if part_ok else "it is accordingly not eligible under our warranty policy"))
            if str(case.get("rejection") or "").strip():
                t += f", which disposition was communicated to your client on {fmt_date(case['rejection'])}"
            body.append(Block("p", text=C.strip_end(t) + "."))
        elif claim:
            body.append(Block("p", text=f"For the record: we received the warranty claim on {claim}."))
            note("A warranty-claim date is recorded but no inspection finding, so the reply states only that "
                 "the claim was received — it asserts no outcome. Add the finding if there was one.")
        record_ = " ".join(b.text for b in body if b.kind == "p" and str(b.text or "").startswith("For the record:"))
        _insp_raw = str(case.get("inspection") or "")
        body.append(Block("p", text=governing_act_para(case, _insp_raw,
                                                        part=part_accepted(case, _insp_raw))))
        body.append(Block("p", text="Now, we respond para-wise to your Said Notice as follows:"))

        def _dealer_said(t_, where_):
            new_, odd_ = dealer_voice(t_, case)
            for x_ in odd_:
                note(f"{where_}: “{x_[:160]}” says the dealer is an authorised dealer, while paragraph C says only that it "
                     "describes itself as one. Take one position throughout.")
            if new_ != t_ and _SELF_DESCRIBED in new_:
                note(f"{where_}: the dealer is said to “describe itself as” an authorised dealer, as in paragraph C, so the reply takes "
                     "one position. If CEAT accepts that the dealer is authorised, legal should say so once, in paragraph C.")
            return new_

        _paras = rows(case, "paras")
        answered_demands = False
        have_demands = any(len(str(x.get("d") or "").strip()) > 3 for x in rows(case, "demands"))
        pw: list[str] = []     # numbered 1, 2, 3… as in the approved reply
        i = 0
        while i < len(_paras):
            p = _paras[i]
            stance = str(p.get("stance", "") or "").strip()
            if threat_para(p):
                pw.append(f"With reference to para {p.get('n')} of the Said Notice, {THREAT_LINE}.")
                i += 1
                continue
            phrase, ptext, pnote = para_stance(p)
            note(pnote)
            ptext = _dealer_said(ptext, f"Para {p.get('n')}")
            ptext, twice_ = _said_already(ptext, record_)
            for x_ in twice_:
                note(f"Para {p.get('n')}: “{C.strip_end(x_)}” is already stated in the “For the record” paragraph, so it is not repeated.")
            # "The remaining demands are addressed separately in the demands
            # table": a pointer, not an answer. It once hid the demands
            # paragraph and pointed at a table the reply does not have. It now
            # points to the paragraph below, which answers them.
            if _FWD_DEMANDS.search(ptext):
                if have_demands:
                    ptext = _FWD_DEMANDS.sub(lambda m: "dealt with below", ptext)
                else:
                    ptext = " ".join(x for x in C.sentences(ptext) if not _FWD_DEMANDS.search(x)).strip()
                    note(f"Para {p.get('n')}: the answer said the demands are dealt with separately, but no "
                         "demands were entered, so that sentence was left out. Enter the demands to answer "
                         "them in the reply.")
            # "the demands for…", not "strict proof thereof is demanded"
            elif re.search(r"\bdemands?\b", ptext, re.I):
                answered_demands = True
            if not stance and not ptext:
                pw.append(((f"With reference to para {p.get('n')} of the Said Notice, "
                                             + blank("stance — admit / deny / not aware, and CEAT's answer"))))
                i += 1
                continue
            if not stance and ptext:
                pw.append((f"With reference to para {p.get('n')} of the Said Notice, "
                                            + blank("stance — admit / deny / not aware") + f" {ptext}"))
                i += 1
                continue
            if ptext:
                pw.append((f"With reference to para {p.get('n')} of the Said Notice, "
                                            f"we {phrase}. {ptext}"))
                i += 1
                continue
            j = i
            while (j + 1 < len(_paras)
                   and str(_paras[j + 1].get("stance", "") or "").strip() == stance
                   and not str(_paras[j + 1].get("text", "") or "").strip()):
                j += 1
            ref = (f"paras {_paras[i].get('n')} to {_paras[j].get('n')}" if j > i else f"para {p.get('n')}")
            pw.append((f"With reference to {ref} of the Said Notice, we {phrase}."))
            i = j + 1
        if pw:
            body.append(Block("ol", items=[_final(x) for x in pw]))
        if not _paras:
            body.append(Block("p", text=blank("para-wise responses — one per numbered paragraph")))

        # A demand of one or two characters is a placeholder, not a demand: the
        # reply once printed "(a) A; (b) B; (c) C; and (d) D".
        dem = [x for x in rows(case, "demands") if len(str(x.get("d") or "").strip()) > 3]
        denied = [C.strip_end(x["d"]) for x in dem if not str(x.get("resp") or "").startswith("Conceded")]
        if denied and not answered_demands:
            if len(denied) == 1:
                body.append(Block("p", text="The demand raised in the Said Notice, namely "
                                            + C.lower_first(C.money_full(denied[0], words=False))
                                            + ", is wholly untenable and is "
                                            "hereby expressly denied and rejected."))
            elif any(str(x.get("note") or "").strip() for x in dem
                     if not str(x.get("resp") or "").startswith("Conceded")):
                # each demand answered with its own reason
                body.append(Block("p", text="As to the demands raised in the Said Notice, we say as "
                                            "follows:"))
                items_ = []
                for i_, x in enumerate(dem):
                    if str(x.get("resp") or "").startswith("Conceded"):
                        continue
                    why = C.strip_end(_dealer_said(reply_voice(C.clean(x.get("note")), i_ + 1)[0], f"Demand {i_ + 1}"))
                    d_ = C.lower_first(C.money_full(C.strip_end(x["d"]), words=False))
                    # "The demand for replace four tyres" -> "The demand that we replace…"
                    stem = ("The demand that we " if C.shape(d_) == "verb" else "The demand for ")
                    line = (stem + d_ + " is denied and rejected"
                            + (". " + C.end_stop(C.cap_first(C.money_full(why, words=False)))
                               if why else "."))
                    items_.append(line)
                body.append(Block("list", items=[_final(i) for i in items_]))
            else:
                # One long sentence listing four demands is hard to read and
                # harder to answer paragraph by paragraph later.
                body.append(Block("p", text="The demands raised in the Said Notice, namely:"))
                body.append(Block("list", items=[_frag(x) for x in C.punctuate(
                    [C.cap_first(C.money_full(d, words=False)) for d in denied], last=",")]))
                body.append(Block("p", text="Each of the aforesaid demands is wholly untenable and "
                                            "is hereby expressly denied and rejected."))
        elif denied:
            note("The demands are already answered in the para-wise reply, so the separate “demands are "
                 "denied” paragraph was not repeated.")
        for x in dem:
            if str(x.get("resp") or "").startswith("Conceded"):
                body.append(Block("p", text=f"In respect of your client's demand for {C.strip_end(x['d'])}, "
                                            f"{str(x.get('note','')).strip() or 'we shall act as stated separately'}."))
        offer = C.strip_end(C.clean(case.get("goodwill")))
        offer = re.sub(r"(?i)^(?:we\s+)?", "", offer)
        if re.match(r"(?i)(?:willing|ready|prepared|agreeable|open)\b", offer):
            offer = "are " + offer          # "we willing to inspect" read as broken English
        elif re.match(r"(?i)(?:the|a|an|all|any|\d+|its|their)\b", offer) and C._FINITE.search(offer):
            offer = "state that " + C.lower_first(offer)   # "we the 9 rejected tyres are retained…"
        elif re.match(r"(?i)(?:to\s+)?(?:inspect|examine|replace|offer|consider|arrange)\b", offer):
            offer = "are willing " + ("" if offer.lower().startswith("to ") else "to ") + offer
        if offer:
            body.append(Block("p", text="Notwithstanding and without prejudice to the whole of the "
                                        "foregoing, and purely in the interest of customer goodwill "
                                        "and without admission of liability of any nature, we "
                                        + C.lower_first(offer)
                                        + ". This offer is made without prejudice to our rights and "
                                          "contentions, all of which are expressly reserved."))
        body.append(Block("p", text=BL(
            "consumer", "**Closing:**",
            "Under such circumstances, notwithstanding the above, if your client initiates proceedings against "
            "us, kindly note that we shall have no alternative but to defend the same at your client's entire "
            "risk as to the costs and consequences thereof.")))
        body.append(Block("p", text="All our rights, contentions and remedies in law and in equity "
                                    "are hereby expressly reserved."))
        body.append(Block("p", text="Please note that a copy of this reply has been retained by us for "
                                    "future reference."))

    # ------------------------------------------------- cease and desist ---
    elif kind == "cnd":
        right_raw = str(case.get("cnd_right") or "")
        right_short = C.right_short(right_raw)
        subject = f"Cease and desist — unauthorised use of the Company's {right_short}." \
            if right_short else "Cease and desist — unauthorised use of the Company's rights."
        li.append(TP("cnd", "CEAT Limited (\"the Company\") is a Public Limited Company",
                     f"CEAT Limited (“the Company”) is a Public Limited Company incorporated under the "
                     f"Companies Act, 1956, having its Registered Office at {ro}, engaged in the "
                     f"manufacture and sale of Tyres, Tubes and Flaps."))
        li.append(parties_para(case))
        marks_, after_ = C.registered_marks(right_raw)
        if marks_:
            # Three registrations run together in one sentence (round six): a
            # table, one mark to a row, and what follows as its own paragraph.
            cols_ = [c for c in C.MARK_COLS if any(m_.get(c[0]) for m_ in marks_)]
            many_ = len(marks_) > 1
            li.append((f"The Company is the proprietor of, and exclusively entitled to, the following registered trade "
                       f"mark{'s' if many_ else ''}:",
                       dict(head=["Sr."] + [c[1] for c in cols_],
                            rows=[[str(i_)] + [m_.get(c[0]) or "\u2014" for c in cols_]
                                  for i_, m_ in enumerate(marks_, 1)])))
            held = ("The said rights are valid, subsisting and enforceable." + (" " + after_ if after_ else ""))
            hnote = ""
        else:
            held, hnote = C.fit_right(right_raw, case, T.para("cnd", "The Company is the proprietor of"))
        note(hnote)
        li.append(held or (T.para("cnd", "The Company is the proprietor of")
                           or "The Company is the proprietor of, and exclusively entitled to, "
                              "{{RIGHT_ASSERTED}}. The said rights are valid, subsisting and "
                              "enforceable, and the Company has not authorised you to use them in "
                              "any manner.").replace("{{RIGHT_ASSERTED}}", blank("the right asserted")))
        acts_tpl = T.para("cnd", "The Company has learnt that")
        if acts_tpl is None:
            T.record("cnd", "paragraph beginning “The Company has learnt that”")
            acts_tpl = ("The Company has learnt that {{OFFENDING_ACTS}}. The said acts came to the "
                        "Company's notice on {{FIRST_NOTICED_DATE}}.")
        seen_on = fmt_date(case.get("cnd_first_noticed"))
        if seen_on:
            acts_tpl = acts_tpl.replace("{{FIRST_NOTICED_DATE}}", seen_on)
        else:
            # No date, so the sentence that exists only to carry it goes. Left in,
            # it either leaked the slot onto the page or demanded a blank for a
            # detail the notice can perfectly well do without.
            acts_tpl = " ".join(s for s in C.sentences(acts_tpl)
                                if "{{FIRST_NOTICED_DATE}}" not in s)
        if str(case.get("dealer_code") or "").strip():
            note("A dealer code was given for the noticee. It was not printed: a cease-and-desist goes to "
                 "a party CEAT has not appointed, and a code under their name says otherwise. If they are "
                 "in fact a CEAT dealer, use the breach or termination notice instead.")
        blob_ = " ".join(str(case.get(k) or "") for k in ("cnd_acts", "cnd_stop"))
        # Ownership and the absence of authority are each stated once: the
        # hosted notice said the content belonged to the Company in two
        # paragraphs and that it had not authorised the noticee in two more.
        if (re.search(r"(?i)website|photograph|description|specification|content|artwork|brochure", right_raw)
                and not re.search(r"(?i)copyright", " ".join(map(str, li)))):
            owned_ = re.search(r"(?i)\b(?:owns?|owned|belong(?:s|ing)?\s+to)\b", right_raw)
            li.append("Copyright subsists in the said content as original literary and artistic works"
                      + ("." if owned_ else ", of which the Company is the owner."))
            note("A copyright line was added because the rights include the Company's website or product "
                 "content. Confirm with legal that the content is original and owned by CEAT.")
        if re.search(r"(?i)authori[sz]ed\s+(?:CEAT\s+)?dealer", blob_) and \
                not re.search(r"(?i)not\s+an?\s+authori[sz]ed\s+(?:CEAT\s+)?dealer", " ".join(map(str, li))):
            for i_, x_ in enumerate(li):
                if isinstance(x_, str) and ", and the Company has not authorised you to use them in any manner" in x_:
                    li[i_] = x_.replace(", and the Company has not authorised you to use them in any manner", "")
            li.append("You are not an authorised dealer of the Company. The Company has not appointed, licensed "
                      "or authorised you in any capacity, nor authorised you to use the said rights in any manner.")
        acts, anote = C.fit_acts(case.get("cnd_acts"), case, acts_tpl)
        acts = C.introduce_investigator(C.same_date(acts)) if acts else acts
        note(anote)
        li.append(acts or acts_tpl.replace("{{OFFENDING_ACTS}}", blank("the offending acts")))
        li.append(TP("cnd", "The said acts are without the Company's licence",
                     "The said acts are without the Company's licence, consent or authority and amount "
                     "to infringement of the Company's rights and to passing off, and are calculated to "
                     "deceive members of the trade and the public into believing that your goods or "
                     "business originate from or are approved by the Company. They cause the Company "
                     "loss of goodwill and reputation which cannot be compensated in money alone."))
        stat_paras, stat_cons, stat_note = cnd_statutes(case)
        li.extend(stat_paras)
        note(stat_note)
        # A lettered list under a colon, always. "Cease and desist from" takes a
        # gerund or a noun phrase, so anything typed as an imperative — "remove
        # all signage" — would otherwise produce "cease and desist from remove
        # all signage". Under a colon every phrasing reads correctly, and each
        # act being on its own line is what makes compliance measurable.
        acts_all = C.split_acts(C.as_items(C.clean(case.get("cnd_stop"))))
        perform = [C.lower_first(C.strip_end(C.clean(x))) for x in acts_all if C.is_perform(x)]
        stop_items = [C.as_cease(x) for x in acts_all if x.strip() and not C.is_perform(x)]
        stop_items = [x for x in stop_items if x]
        # The raw template, not a filled one: the slot is replaced by a list, so
        # TP() would raise on it as an unfilled slot.
        stop_tpl = T.para("cnd", "You are hereby called upon to immediately CEASE AND DESIST")
        if stop_tpl is None:
            T.record("cnd", "paragraph beginning “You are hereby called upon to immediately "
                            "CEASE AND DESIST”")
            stop_tpl = ("You are hereby called upon to immediately CEASE AND DESIST from "
                        "{{WHAT_MUST_STOP}}.")
        stop_lead = C.strip_end(stop_tpl.split("{{WHAT_MUST_STOP}}")[0]).rstrip(" ,")
        if not stop_lead:
            stop_lead = "You are hereby called upon to immediately CEASE AND DESIST from"
        cease_by = NORM.period(case.get("cnd_cease_by")) or ""
        if cease_by and stop_lead.startswith("You are hereby called upon to immediately"):
            stop_lead = ("You are hereby called upon, immediately and in any event within "
                         f"{cease_by} of receipt of this notice, to CEASE AND DESIST from")
        if stop_items:
            li.append((stop_lead + " the following acts:",
                       dict(sub=[_frag(x) for x in C.punctuate(stop_items, last=".")])))
        else:
            li.append(stop_lead + " " + blank("what must stop") + ".")
        und = NORM.period(case.get("cnd_undertaking")) or ""
        if not und and cease_by:
            # Two periods were indicated — a short one to stop, a longer one for the
            # rest — but only the first was given. The standard pair supplies the
            # second rather than leaving a blank that stops the notice issuing.
            und = undertaking_default(cease_by)
            note(f"No period was given for the undertaking, so the standard {und} that follows a stop "
                 f"within {cease_by} was used. Change it under “By when must they complete the rest…”.")
        # Delivery up is threatened in court below; it is asked for first.
        if (re.search(r"(?i)\btrade\s*marks?\b|\blogo\b|\bmarks?\b", right_raw + " " + blob_)
                and not any(re.search(r"(?i)deliver|destroy|hand\s+over|surrender", x) for x in perform)):
            perform.append("deliver up to the Company, or destroy and certify the destruction of, all boards, "
                           "cards, stickers, labels, packaging and other material, and all tyres, bearing the "
                           "Company's marks without its authority")
        # "furnish a written undertaking confirming cessation of the above acts"
        # typed as a demand: the approved undertaking below says it, so it was
        # asked for twice, as (e) and (g) (hosted e2e, 22.12.2026)
        dup_und = [x for x in perform if re.match(
            r"(?i)\s*(?:(?:furnish|give|provide|submit|execute|send)\s+(?:to\s+the\s+Company\s+)?(?:an?\s+)?"
            r"(?:written\s+)?undertaking|confirm\s+in\s+writing)\b", x) and re.search(
            r"(?i)\bceas|\bdesist|\bnot\s+to\s+resume|\bdiscontinu|\b(?:above|said|aforesaid)\s+acts\b", x)
            and not re.search(r"(?i)\b(?:accounts?|deliver|destroy|remove|take\s+down|pay)\b", x)
            # "provide a written undertaking confirming compliance" (round five)
            or re.match(r"(?i)\s*(?:furnish|give|provide|submit|execute|send)\s+(?:to\s+the\s+Company\s+)?(?:an?\s+)?"
                        r"(?:written\s+)?undertaking\s+(?:confirming|of|as\s+to)\s+(?:your\s+)?(?:full\s+)?compliance\b", x)]
        if dup_und:
            perform = [x for x in perform if x not in dup_und]
            note("Left out of the demands because the notice's own undertaking already asks for it: "
                 + "; ".join(f"“{C.strip_end(x)}”" for x in dup_und) + ".")
        if perform and und:
            # One paragraph for everything due within the period, the written
            # undertaking last — two "further called upon … within 7 days"
            # paragraphs in a row read as a drafting slip.
            perform.append("confirm in writing that you have ceased the said acts and undertake not "
                           "to resume them")
            li.append((f"You are further called upon, within {und} from the date of receipt of this "
                       "notice, to:", dict(sub=[_frag(x) for x in C.punctuate(perform, last=".")])))
        elif perform:
            li.append(("You are further called upon to:",
                       dict(sub=[_frag(x) for x in C.punctuate(perform, last=".")])))
        if not (perform and und):
            li.append(TP("cnd", "You are further called upon to confirm in writing",
                         "You are further called upon to confirm in writing, within {{UNDERTAKING_PERIOD}} "
                         "from the date of receipt of this notice, that you have ceased the said acts and "
                         "undertake not to resume them.",
                         dict(UNDERTAKING_PERIOD=und or blank("period for the undertaking"))))
        if re.search(r"(?i)\btrade\s*marks?\b|\blogo\b", right_raw + " " + blob_):
            # What CEAT does not object to: without it, "stop using the CEAT name on
            # any material" reaches genuine tyres the noticee may lawfully resell.
            li.append("Nothing in this notice objects to the resale of genuine CEAT tyres lawfully acquired "
                      "from the Company or an authorised dealer of the Company, in the condition in which "
                      "they were put on the market, or to describing them truthfully as CEAT tyres.")
        cq, cnote = C.fit_consequences(case.get("consequences"), case,
                                       T.para("cnd", "Should you fail to comply"))
        note(cnote)
        cq_text = cq or (T.para("cnd", "Should you fail to comply")
                         or "Should you fail to comply, the Company shall be constrained to "
                            "{{CONSEQUENCES}}, entirely at your risk as to the costs and consequences "
                            "arising therefrom.").replace(
            "{{CONSEQUENCES}}", "initiate such civil and criminal proceedings as it may be advised, "
                                "including for a permanent injunction, delivery-up and destruction of "
                                "infringing material, damages or an account of profits, and costs")
        # The approved s.135 sentence, split in two where it turns to the interim
        # reliefs: punctuation only, the approved words are kept.
        stat_cons = re.sub(r",\s+as well as an ex parte injunction and interlocutory orders under Section 135\(2\)",
                           ". The Company may also seek an ex parte injunction and interlocutory orders under "
                           "Section 135(2)", stat_cons or "")
        li.append(Whole(C.end_stop(C.strip_end(cq_text)) + " " + stat_cons) if stat_cons else cq_text)
        tail.append(CL("Retention note", "Please note that a copy of this notice has been retained by us "
                                         "for future reference."))
        li.append(TP("cnd", "This notice is issued without prejudice",
                     "This notice is issued without prejudice to the Company's rights and remedies, all "
                     "of which are expressly reserved, including the right to proceed without further "
                     "notice."))

    # ----------------------------------------------------------- generic ---
    elif kind == "generic":
        title = C.strip_end(C.clean(case.get("gen_title"))) or "Notice"
        subj = C.strip_end(C.clean(case.get("gen_subject")))
        subject = (subj or title) + ("" if (subj or title).endswith(".") else ".")
        li.append(TP("generic", "CEAT Limited (\"the Company\") is a Public Limited Company",
                     f"CEAT Limited (“the Company”) is a Public Limited Company incorporated under the "
                     f"Companies Act, 1956, having its Registered Office at {ro}, engaged in the "
                     f"manufacture and sale of Tyres, Tubes and Flaps."))
        li.append(parties_para(case))
        gs = generic_schedule(case)
        facts_src, swapped = C.house_you(sched_ref(name_to_you(str(case.get("gen_facts") or ""), case), gs))
        if swapped:
            note("The facts referred to the other side in the third person (“the Dealer”, “the "
                 "Transporter”), so the notice now addresses them as “you”. Check the verbs read "
                 "correctly.")
        facts = C.house_self(facts_src)
        if str(facts).strip():
            # layout() in the assembly step below turns this into numbered
            # paragraphs, lettered points or a table with a total as the text
            # requires — the same treatment every other type's long answers get.
            li.append(facts)
        else:
            li.append(blank("the facts"))
        # The period goes before the "to", not after it: "calls upon you to,
        # within 15 days, acknowledge" put a comma between a verb and its
        # infinitive. "calls upon you, within 15 days, to acknowledge" reads.
        # A number and a unit only (normalise.period). Free text here printed
        # "within Within 15 days of receipt of the notice from the date of
        # receipt of this notice"; anything that is not a period is refused by
        # the check and shown as a blank, never pasted in.
        for extra_ in (stock_para(case, note=note, gs=gs), cap_para(case)):
            if extra_:
                li.extend(extra_) if isinstance(extra_, list) else li.append(extra_)
        by = NORM.period(case.get("gen_deadline"))
        when = (f", within {by or blank('the deadline')} from the date of receipt of this notice,")
        dem_lead = ("In the aforesaid circumstances, the Company hereby calls upon you"
                    + when + " to")
        dlead, dsubs = C.fit_called_upon(case.get("gen_demand"), case, "gen_demand", dem_lead)
        dsubs = sched_demands(dsubs, gs)
        if dsubs:
            li.append((C.strip_end(dlead) + ":", dict(sub=[_frag(x) for x in dsubs])))
        else:
            li.append(dlead or dem_lead + " " + blank("what the Company requires") + ".")
        assets_ = None if gs else demand_assets(case)
        if assets_:
            li.append(assets_)
        dem_ = str(case.get("gen_demand") or "")
        if (gs and gs["assets"] and _HANDBACK.search(dem_) and not (_ASSET.search(dem_) or _SERIAL.search(dem_))
                and not any("Schedule" in str(x) for x in dsubs + [dlead])):
            # "return the wheel aligner and the wheel balancer": which machines
            li.append(f"The equipment to be returned is identified in {gs['a_ref']}.")
        if gs:
            annex.extend(gs["tables"])
            annex[0]["encl"] = gs["encl"]
            note("The equipment and stock are set out once, in the Schedule after the signature "
                 + ("(Part A equipment, Part B consignment stock)" if gs["assets"] and gs["stock"] else "")
                 + "; the facts, the property paragraph and the demands refer to it.")
        # fit_consequences falls back to the breach template, which would say
        # "Should you fail to cure the breach" in a notice about something else.
        cq, cnote = C.fit_consequences(
            case.get("gen_consequences"), case,
            "Should you fail to comply within the said period, the Company shall be constrained "
            "to {{CONSEQUENCES}}, entirely at your risk as to the costs and consequences arising "
            "therefrom.")
        note(cnote)
        li.append(cq or "Should you fail to comply within the said period, the Company shall be "
                  "constrained to " + blank("the consequences")
                  + ", entirely at your risk as to the costs and consequences arising therefrom.")
        li.append("This notice is issued without prejudice to the Company's rights and remedies, all "
                  "of which are expressly reserved.")

    # -------------------------------------------- contract notice types ---
    # These four (termination, renewal, force majeure, price) are NON-STANDARD in
    # the skill — no CEAT sample exists yet — so their wording comes from the
    # reference file's own template and every answer is fitted into it rather
    # than pasted mid-sentence.
    else:
        agr = V(case, "agreement_name", "agreement title")
        # Mid-sentence the title needs an article ("entered into the Dealership
        # Agreement"); the stored answer is the bare title.
        if case.get("agreement_name") and not re.match(r"(?i)^(?:the|a|an|this|your|our)\s", agr):
            agr = "the " + agr
        dt = D(case, "agreement_date")
        cl = _bare_clause(case.get("clause_no")) or V(case, "clause_no", "clause")
        if kind == "breach":
            av = dict(AGREEMENT_NAME=agr, AGREEMENT_DATE=dt, CLAUSE_NO=cl,
                      CURE_PERIOD=NORM.period(case.get("cure_period")) or blank("cure period"))
            subject = T.fill(T.subject("breach") or "Notice of Breach of {{AGREEMENT_NAME}} dated "
                             "{{AGREEMENT_DATE}} — call to cure.", av)
            # The approved breach notice names the money and the cure period in
            # the subject, so the reader knows what is asked before reading on.
            # "Outstanding dues" only when dues were given. A sum worked out from
            # the schedule of a loss is a claim: calling a fire loss "default in
            # payment of outstanding dues" hands the other side its answer.
            pay_breach = payment_breach(case)
            # A payment breach is cured by paying. When no dues figure was given
            # but the facts state the sum outstanding, that sum is the cure.
            facts_due = None
            if pay_breach and not to_float(case.get("dues")) and not to_float(case.get("amount")):
                bf_ = str(case.get("breach_facts") or "")
                _AMT = r"(?:INR|Rs\.?|₹)\s*([\d,]+(?:\.\d+)?)"
                # A stated total wins; otherwise one sum said to be outstanding,
                # on its own line. Several line items and no total: none is taken
                # (the last invoice was once demanded as if it were the whole).
                tot_ = re.search(r"(?i)\b(?:total|aggregate|in\s+all|altogether)\b[^.;\n]{0,60}?" + _AMT, bf_) or \
                    re.search(r"(?i)" + _AMT + r"\s*(?:/-)?[^.;\n]{0,20}?\b(?:in\s+all|in\s+total|in\s+aggregate)\b", bf_)
                each_ = [m_.group(1) or m_.group(2) for m_ in re.finditer(
                    r"(?i)" + _AMT + r"\s*(?:/-)?(?:\s*\([^)\n]*\))?[^.;\n]{0,60}?\b(?:stands?|is|are|remains?|being)?"
                    r"\s*(?:outstanding|unpaid|overdue|due)\b|(?:outstanding|unpaid|overdue|due)\b[^.;\n]{0,12}?" + _AMT, bf_)]
                each_ = [x for x in each_ if x]
                pick_ = (tot_.group(1) if tot_ else
                         each_[0] if len({to_float(x) for x in each_ if to_float(x)}) == 1 else None)
                if pick_ and to_float(pick_):
                    facts_due = to_float(pick_)
                    case = dict(case, dues=str(facts_due))
                    note(f"The sum outstanding ({inr(facts_due)}) was taken from the particulars of the breach, "
                         "so the cure calls for its payment. Enter it under the dues if that is not right.")
                elif len(each_) > 1:
                    note("The particulars give several sums and no total, so the cure does not name a sum to "
                         "pay. Enter the total outstanding under the dues.")
            owed_s = to_float(case.get("dues"))
            if owed_s and not pay_breach and loss_claim(case):
                owed_s = None                  # a loss the breach caused, not dues under the Agreement
            due_s = to_float(case.get("dues")) or to_float(case.get("amount"))
            cp_s = NORM.period(case.get("cure_period")) or ""
            if subject.rstrip().endswith("call to cure.") and (due_s or cp_s):
                subject = subject.rstrip()[:-len("call to cure.")].rstrip(" —-")
                # "Default in payment" only when the breach IS non-payment. A
                # lapsed policy with a sum attached is a breach plus a claim:
                # the subject must say which, or it hands the other side its answer.
                if owed_s and pay_breach:
                    subject += (f" — default in payment of outstanding dues of {inr(due_s)} "
                                f"({to_words(due_s)})")
                subject += " — call to cure" + (f" within {cp_s}" if cp_s else "")
                if due_s and not pay_breach:
                    subject += (f" — and separate claim of {inr(due_s)} ({to_words(due_s)})"
                                + ("" if owed_s else " for loss caused by the breach"))
                subject += "."
            li.append(TP("breach", "CEAT Limited (\"the Company\") is a Public Limited Company",
                         f"CEAT Limited (\"the Company\") is a Public Limited Company incorporated under the "
                         f"Companies Act, 1956, having its Registered Office at {ro}, engaged in the manufacture "
                         f"and sale of Tyres, Tubes and Flaps."))
            li.append(parties_para(case))
            li.append(TP("breach", "The Company and you entered into",
                         "The Company and you entered into {{AGREEMENT_NAME}} dated {{AGREEMENT_DATE}} (\"the "
                         "Agreement\").", av))
            # The three answers below used to be pasted into the middle of the
            # approved sentences verbatim ("obliged to Timely payment…",
            # "constrained to If you fail…"). They are now fitted to them.
            p3 = T.para("breach", "In terms of Clause")
            if p3 is None:
                T.record("breach", "paragraph beginning “In terms of Clause”")
            p3 = (p3 or "In terms of Clause {{CLAUSE_NO}} of the Agreement, you were obliged to {{OBLIGATION}}.")
            p3 = p3.replace("{{CLAUSE_NO}}", _cited(case, av["CLAUSE_NO"]))
            ob, onote = C.fit_obligation(case.get("obligation"), case, p3)
            ob = C.house_you(ob)[0] if ob else ob          # "the Transporter was required" -> "you were"
            note(onote)
            # Each duty under its own clause is one paragraph, not split at its
            # sentences (round five).
            li.append(Whole(ob) if ob and C.duty_map(case) else
                      (ob or p3.replace("{{OBLIGATION}}", blank("the obligation"))))
            p4 = T.para("breach", "You are in breach of the said obligation")
            if p4 is None:
                T.record("breach", "paragraph beginning “You are in breach of the said obligation”")
            # Two duties ("insure… also not to sub-contract") are two obligations; "the
            # said obligation" then covered only the first.
            if p4 and (re.search(r"(?i)\balso\b|;|\band\s+(?:not|to)\b|\bClauses\b",
                                 str(case.get("obligation") or "") + " " + str(case.get("clause_no") or ""))
                       or len(re.findall(r"(?i)\bshall\b", str(case.get("obligation") or ""))) >= 2):
                p4 = p4.replace("the said obligation", "the said obligations")
            fx, fnote = C.fit_breach_facts(C.noticee_named(case.get("breach_facts"), case.get("noticee_name")), case, p4)
            fx = C.house_you(fx)[0] if fx else fx
            note(fnote)
            # "The breach subsists." at the end of a long account of the facts
            # read as tacked on (round five): there it is a paragraph of its own,
            # after the Schedule. A short account keeps the approved wording as is.
            subsist_ = ""
            ms_ = re.search(r"\s*((?:Despite the Company['\u2019]s follow-ups, )?[Tt]he breach subsists\.)\s*$", fx or "")
            if ms_ and len(C.sentences(fx[:ms_.start()])) > 3:
                fx = fx[:ms_.start()].rstrip()
                many_ = "the said obligations" in fx
                subsist_ = (ms_.group(1) if ms_.group(1).startswith("Despite") else
                            ("The said breaches subsist" if many_ else "The said breach subsists")
                            + " as on the date of this notice.")
            li.append(fx or (p4 or "You are in breach of the said obligation, in that {{BREACH_FACTS}}. "
                             "Despite the Company's follow-ups, the breach subsists.").replace(
                "{{BREACH_FACTS}}", blank("particulars of the breach")))
            place_schedule(li, annex, case)
            if subsist_:
                li.append(subsist_)
            cure = TP("breach", "You are hereby called upon to remedy",
                      "You are hereby called upon to remedy/cure the aforesaid breach within "
                      "{{CURE_PERIOD}} from the date of receipt of this notice.", av)
            # "The said breaches subsist", then "cure the aforesaid breach"
            # (hosted check, 30.12.2026): one number all through.
            plural_ = "breaches subsist" in subsist_
            brs_ = "breaches" if plural_ else "breach"
            if plural_:
                cure = _breaches(cure)
                subject = _breaches(subject)
            # The cure must undo the breach. Money cures non-payment and nothing
            # else: "cure the lapsed policy by paying" would let them pay, keep
            # the goods uninsured and take away CEAT's right to terminate.
            due_ = to_float(case.get("dues")) or to_float(case.get("amount"))
            rate_ = str(case.get("interest") or "").strip()
            steps, snote = cure_steps(case)
            note(snote)
            if due_ and pay_breach:
                steps.append(f"pay to the Company the outstanding sum of {inr(due_)} ({to_words(due_)})"
                             + (f", together with interest at {rate_}% per annum until realisation"
                                if rate_ else ""))
            # "to remedy/cure the aforesaid breach …, and for that purpose to
            # remedy the breach by maintaining …" said remedy twice. The
            # approved notice: "…from the date of receipt of this notice, by
            # paying to the Company …".
            steps = [re.sub(r"(?i)^(?:remedy|cure|rectify|make\s+good)\s+(?:the\s+)?(?:said\s+|aforesaid\s+)?"
                            r"breach(?:es)?\s+by\s+", "", x) for x in steps]
            if due_ and not pay_breach:
                # The loss is claimed in the next paragraph, which says payment
                # does not cure the breach: it is not a cure step (round five).
                steps, gone_ = C.drop_money_steps(steps)
                if gone_:
                    note("Left out of the cure because the money is claimed separately in the next paragraph, "
                         "and payment does not cure the breach: "
                         + "; ".join(f"“{C.strip_end(x)}”" for x in gone_) + ".")
            ger_ = [bool(re.match(r"(?i)^[a-z]+ing\b", x)) for x in steps]
            if len(steps) == 1 and ger_[0]:
                li.append(C.strip_end(cure) + f", by {steps[0]}.")
            elif len(steps) == 1:
                li.append(C.strip_end(cure) + f", and for that purpose to {steps[0]}.")
            elif steps:
                # "-ing" steps follow "by", as the approved notice's "by paying";
                # "to" takes the plain form — "to: (a) maintaining" was a
                # tester item (round five).
                if all(ger_):
                    lead_, items_ = ", by:", steps
                else:
                    lead_, items_ = ", and for that purpose to:", [C.step_to_base(x) for x in steps]
                li.append((C.strip_end(cure) + lead_,
                           dict(sub=[x + (";" if i < len(items_) - 2 else "; and" if i == len(items_) - 2
                                          else ".") for i, x in enumerate(items_)])))
            else:
                li.append(cure)
            if due_ and not pay_breach:
                owed_ = to_float(case.get("dues")) and not loss_claim(case)
                what_ = ("being the dues outstanding to the Company under the Agreement" if owed_ else
                         "towards the loss caused to the Company by reason of the said " + brs_)
                li.append(f"Separately, and in addition to curing the {brs_}, you are called upon to pay to the "
                          f"Company, within the said period, the sum of {inr(due_)} ({to_words(due_)}), {what_}"
                          + (f", together with interest at {rate_}% per annum until realisation" if rate_ else "")
                          + f". This is a separate claim: payment of it does not cure the {brs_}, and curing "
                            f"the {brs_} does not discharge it.")
            for extra_ in (stock_para(case, note=note), cap_para(case)):
                if extra_:
                    li.extend(extra_) if isinstance(extra_, list) else li.append(extra_)
            disc = discount_para(case, due_, kind)
            if disc:
                li.append(disc)
            p6 = T.para("breach", "Should you fail to cure the breach")
            if p6 is None:
                T.record("breach", "paragraph beginning “Should you fail to cure the breach”")
            cq, cnote = C.fit_consequences(case.get("consequences"), case, p6)
            note(cnote)
            cq = cq or (p6 or "Should you fail to cure the breach within the said period, the Company "
                        "shall be constrained to {{CONSEQUENCES}}, at your entire risk as to costs and "
                        "consequences.").replace("{{CONSEQUENCES}}", blank("consequences"))
            li.append(_breaches(cq) if plural_ else cq)
            li.append(TP("breach", "This notice is issued without prejudice",
                         "This notice is issued without prejudice to the Company's rights and remedies, all of "
                         "which are expressly reserved."))
            tail.append(CL("Retention note", "Please note that a copy of this notice has been retained by "
                                             "us for future reference."))
        elif kind == "termination":
            intro = TP("termination", "CEAT Limited (\"the Company\") is a Public Limited Company",
                       f"CEAT Limited (“the Company”) is a Public Limited Company incorporated under the "
                       f"Companies Act, 1956, having its Registered Office at {ro}, engaged in the "
                       f"manufacture and sale of Tyres, Tubes and Flaps.")
            li.append(intro)
            subject = f"Notice of Termination of {agr} dated {dt}."
            li.append(parties_para(case))
            li.append(TP("termination", "The Company and you entered into",
                         "The Company and you entered into {{AGREEMENT_NAME}} dated {{AGREEMENT_DATE}} "
                         "(\"the Agreement\"), governing {{SUBJECT_OF_AGREEMENT}}.",
                         dict(AGREEMENT_NAME=agr, AGREEMENT_DATE=dt,
                              SUBJECT_OF_AGREEMENT=C.fit_inline(case.get("subject_of"))
                              or blank("what the agreement governs"))))
            g = str(case.get("ground") or "").strip().capitalize()
            placed = False      # the Schedule, once the facts have said where it goes
            if g.startswith("Convenience"):
                np0 = re.sub(r"(?i)\s+(?:prior\s+)?(?:written\s+)?notice$", "",
                             C.strip_end(C.fit_inline(case.get("notice_period")) or ""))
                li.append(f"In terms of Clause {cl}, the Company is entitled to terminate the Agreement "
                          f"by giving {np0 or blank('notice period')} written notice, and has elected to do so.")
            elif g.startswith("Expiry"):
                li.append(f"In terms of Clause {cl}, the Agreement stands terminated upon expiry of its term.")
            else:
                # The obligation clause is its own field: citing the termination
                # clause as the source of the obligation (12.1(a) instead of 7.2)
                # misstates the agreement.
                ocl = _bare_clause(case.get("obligation_clause"))
                if not ocl:
                    ocl = str(case.get("clause_no") or "").strip()
                    if ocl:
                        note(f"No separate clause was given for the obligation, so the termination clause "
                             f"({ocl}) is cited for both. If the obligation sits in a different clause, "
                             "say which — citing the termination clause as the source of the obligation "
                             "misstates the agreement.")
                lead, subs = C.fit_required_to(case.get("obligation"), case, ocl or blank("clause"))
                li.append((lead, dict(sub=[_frag(x) for x in subs])) if subs else
                          (lead or f"In terms of Clause {ocl or blank('clause')}, you were required to "
                           + blank("the obligation")))
                fp = C.fit_failed_as_parts(case.get("facts"), case)
                cure = ""
                if str(case.get("cure_given_date") or "").strip():
                    cure = (f" This is despite the cure period given on "
                            f"{fmt_date(case['cure_given_date'])}")
                    if str(case.get("cure_lapsed_date") or "").strip():
                        cure += f", which lapsed on {fmt_date(case['cure_lapsed_date'])}"
                    cure += "."
                if fp["items"]:
                    # The breakdown is said once, as a list after "In summary:"
                    # — the facts, the Schedule reference, then one point a
                    # category; what the facts say after it is its own paragraph.
                    sp = schedule_parts(case, fp["unit"])
                    lead = fp["lead"]
                    if sp and sp["table"].get("annex"):
                        lead += " " + sp["ref"]
                    li.append((lead + " In summary:",
                               dict(sub=[_frag(x) for x in C.punctuate(fp["items"], last=".")])))
                    if sp and not sp["table"].get("annex"):
                        li.append((sp["ref"], sp["table"]))
                    elif sp:
                        annex.append(sp["table"])
                    if fp["rest"] or cure:
                        li.append((fp["rest"] + cure).strip())
                    placed = True
                else:
                    li.append((fp["lead"] or "You have failed to do so, as " + blank("what happened"))
                              + cure)
            if not placed:
                place_schedule(li, annex, case)
            # The sentence that joins the facts to the right being exercised.
            ocl2 = _bare_clause(case.get("obligation_clause"))
            if str(case.get("ground") or "").strip().lower().startswith("breach"):
                li.append(f"You are thus in breach of "
                          + (f"Clause {ocl2} of the Agreement" if ocl2 else "the Agreement")
                          + f". Under Clause {cl} of the Agreement, the Company is entitled to "
                            "terminate the Agreement by written notice on that ground"
                          + (", without any cure period"
                             if not str(case.get("cure_given_date") or "").strip() else "") + ".")
            # Most agreements make termination bite when the notice is received,
            # not on a date the sender picks.
            if str(case.get("effect_on_receipt") or "").strip().lower().startswith("y"):
                li.append(f"Accordingly, the Company hereby gives notice of termination of the "
                          f"Agreement under Clause {cl}, with immediate effect, such termination "
                          "taking effect upon your receipt of this notice.")
            elif (g.startswith("Convenience") and C.fit_inline(case.get("notice_period"))
                  and (not str(case.get("effective_date") or "").strip() or _date_is_notice_plus_period(case))):
                # The notice period runs from receipt; a date picked now would be a guess.
                np_ = re.sub(r"(?i)\s+(?:prior\s+)?(?:written\s+)?notice$", "",
                             C.strip_end(C.fit_inline(case.get("notice_period"))))
                np_ = re.sub(r"(?i)(days|weeks|months)['\u2019]$", r"\1", np_)
                # "not less than 90 days" is what the clause requires; the date
                # termination takes effect has to be one date (hosted, 28.12.2026)
                np_ = re.sub(r"(?i)^(?:a\s+)?(?:(?:period\s+of\s+)?(?:not?\s+less\s+than|at\s+least)|minimum(?:\s+period)?(?:\s+of)?)\s+"
                             r"(?:a\s+period\s+of\s+)?", "", np_)
                li.append(f"Accordingly, the Company hereby gives notice of termination of the Agreement "
                          f"under Clause {cl}, such termination to take effect on the expiry of {np_} from "
                          "the date of receipt of this notice (“the Effective Date”). Until the Effective "
                          "Date, the Agreement shall continue and each party shall perform its obligations "
                          "under it, including supplies against orders accepted by the Company.")
                if str(case.get("effective_date") or "").strip():
                    note(f"The effective date given ({fmt_date(case.get('effective_date'))}) is the date of this "
                         f"notice plus {np_}, but the notice period runs from receipt, not from the date of the "
                         f"notice. The notice therefore says termination takes effect on the expiry of {np_} from "
                         "receipt. Put the date back if the agreement counts the period from the date of the notice.")
                else:
                    note(f"No effective date was given, so termination is stated to take effect on the expiry of "
                         f"{np_} from receipt. Put a date in if the agreement counts the period differently.")
            else:
                li.append(TP("termination", "Accordingly, the Company hereby gives notice of termination",
                             "Accordingly, the Company hereby gives notice of termination of the Agreement "
                             "under Clause {{CLAUSE_NO}}, with effect from {{EFFECTIVE_DATE}}.",
                             dict(CLAUSE_NO=cl, EFFECTIVE_DATE=D(case, "effective_date"))))
            # deposit first, then the balance — the order the money actually moves
            dep = to_float(case.get("deposit_held"))
            owed = to_float(case.get("dues"))
            if dep and g.startswith("Convenience"):
                # Nobody is in default on a termination for convenience: the deposit
                # comes back at the final settlement, net of what is then due.
                li.append(f"The security deposit of {inr(dep)} ({to_words(dep)}) held by the Company shall be "
                          "refunded to you at the final settlement of accounts after termination takes effect, after "
                          "adjustment of any amounts then due from you to the Company.")
                dep = 0
            elif dep:
                t_ = (f"The Company holds a security deposit of {inr(dep)} ({to_words(dep)}), which "
                      "it hereby appropriates towards the amounts due from you")
                if owed and owed > dep:
                    bal = owed - dep
                    t_ += (f" of {inr(owed)} ({to_words(owed)}), leaving a balance of {inr(bal)} "
                           f"({to_words(bal)}) payable by you")
                li.append(t_ + ".")
            lead = "Upon termination, you are called upon"
            wd_raw = str(case.get("wind_down") or "")
            dues_txt = str(case.get("dues") or "").strip()
            # Don't lead with the dues when the wind-down list already says to pay
            # them — the old version demanded the same money twice in one sentence.
            # With a deposit appropriated above, what is still payable is the
            # balance — demanding the full dues here as well asked for the
            # deposit twice ("clear dues of 2,24,400 and pay the balance of 1,24,400").
            net_ = (owed - dep) if (dep and owed and owed > dep) else owed
            net_digits = str(int(net_)) if net_ else ""
            dues_shown = (bool(dues_txt) and bool(net_digits)
                          and net_digits not in re.sub(r"[^\d]", "", wd_raw)
                          # "pay the said balance within 15 days" already demands it
                          # …and so does "pay to the Company all amounts due"
                          and not re.search(r"(?i)\b(?:pay|clear|remit)\b[^.\n;]{0,40}\b(?:balance|dues?|"
                                            r"amounts?|sums?|outstanding)\b", wd_raw))
            if dues_txt and dues_shown:
                lead += (f" to pay the balance of {inr(net_)} ({to_words(net_)})" if net_ != owed
                         else f" to clear all outstanding dues of {M(case,'dues')}") + " and"
            wd_src = str(case.get("wind_down") or "")
            # "appropriation of the security deposit" / "the Company may appropriate
            # the security deposit under Clause 6.2"
            _approp = r"appropriat\w*\s+(?:of\s+)?the\s+(?:said\s+)?security\s+deposit"
            if dep and re.search(_approp, wd_src, re.I):
                # already stated as its own paragraph above
                wd_src = "\n".join(l for l in wd_src.split("\n")
                                   if not re.search(_approp, l, re.I)) \
                    if "\n" in wd_src else wd_src
                items_ = [i for i in C.as_items(wd_src) if not re.search(_approp, i, re.I)]
                wd_src = "\n".join(items_)
            if dep and owed and owed > dep:
                # The deposit was appropriated in the paragraph above, so the
                # wind-down cannot still demand the gross dues: the notice would
                # ask for the deposit twice.
                gross = [re.escape(fmt_amount(owed)), re.escape(str(int(owed)))]
                rx = re.compile(r"(?i)\b(?:clear|pay|remit)\s+(?:all\s+)?(?:the\s+)?(?:outstanding\s+)?"
                                r"(?:dues|amount|sum)\s+of\s+(?:INR|Rs\.?|₹)?\s*(?:" + "|".join(gross)
                                + r")(?:\.00)?(?:/-)?")
                if rx.search(wd_src):
                    bal_ = owed - dep
                    wd_src = rx.sub(f"pay the balance of {inr(bal_)}", wd_src)
                    note(f"The wind-down asked for the full dues of {inr(owed)}, but the security deposit "
                         f"is appropriated against them, so it now asks for the balance of {inr(bal_)}. "
                         "Check this is what was meant.")
            # "current outstanding invoices are INR 3,18,000 … and are all within
            # the 30-day credit period or marginally beyond": a note, not an
            # obligation, and money not yet due cannot be demanded as overdue.
            # Item (a) asks for it at the final settlement of accounts, the sum is
            # stated as not presently overdue, and the closing paragraph does not
            # demand it (final fix list, round four).
            if "(“the Effective Date”)" in " ".join(x if isinstance(x, str) else "" for x in li):
                wd_src = re.sub(r"(?i)\bthe\s+effective\s+date(?:\s+of\s+(?:the\s+)?termination)?\b",
                                "the Effective Date", wd_src)
            not_overdue = None
            if g.startswith("Convenience") and re.search(
                    r"(?i)\bwithin\s+(?:the\s+)?(?:\d+[- ]?days?\s+)?credit\s+period\b|\bnot\s+(?:yet\s+)?(?:due|overdue)\b",
                    wd_src):
                # A list typed one duty per line keeps "pay all amounts then due
                # (Clause 17.1(a)); current outstanding invoices are …" as one
                # item, so the statement after the semicolon is split off first
                # (hosted e2e, 22.12.2026).
                items_ = []
                for it_ in C.as_items(wd_src):
                    items_.extend(x for x in re.split(
                        r";\s+(?=(?:the\s+|all\s+)?(?:current(?:ly)?\s+|present(?:ly)?\s+)?(?:outstanding|"
                        r"invoices|dues)\b[^;]*\bcredit\s+period\b)", it_, flags=re.I) if x.strip())
                stmt_ = [i for i in items_ if not re.match(r"(?i)\s*(?:pay|clear|remit|settle)\b", i) and re.search(
                    r"(?i)\boutstanding\b|\bcredit\s+period\b|\boverdue\b", i)]
                if stmt_:
                    wd_src = "\n".join(i for i in items_ if i not in stmt_)
                    s0 = " ".join(stmt_)
                    ason_ = find_dates(s0)
                    cd_ = re.search(r"(?i)(\d{1,3})[- ]?days?\s+credit\s+period", s0)
                    not_overdue = dict(asOn=fmt_date(ason_[0]) if ason_ else "",
                                       credit=int(cd_.group(1)) if cd_ else None,
                                       hedge=bool(re.search(r"(?i)\bor\s+(?:marginally|slightly)\s+(?:beyond|over)", s0)))
                    wd_src = re.sub(r"(?i)\bpay\s+all\s+amounts\s+(?:then\s+)?(?:due|payable)\s+to\s+the\s+Company\b",
                                    "pay all amounts due to the Company at the final settlement of accounts", wd_src)
                    note("The wind-down said the outstanding invoices are within the credit period"
                         + (" “or marginally beyond”" if not_overdue["hedge"] else "")
                         + ". The notice treats them as not yet overdue: it asks for them at the final settlement "
                           "of accounts and does not demand them now. Confirm nothing is overdue; if something is, "
                           "give that sum under the dues to demand it.")
            its_ = C.as_items(wd_src)
            keep_on_ = [x for x in its_ if _KEEP_PERFORMING.search(x)]
            if keep_on_ and len(keep_on_) < len(its_) and re.search(
                    r"(?i)until\s+the\s+Effective\s+Date,\s+the\s+Agreement\s+shall\s+continue",
                    " ".join(x if isinstance(x, str) else "" for x in li)):
                # "Until the Effective Date, the Dealer shall continue to perform
                # its obligations": the paragraph above says it, and it is not
                # something to do "upon termination" (found on the 24.12 draft).
                wd_src = "\n".join(x for x in its_ if x not in keep_on_)
                note("Left out of the wind-down list because the termination paragraph already says it: "
                     + "; ".join(f"“{C.strip_end(x)}”" for x in keep_on_) + ".")
            wd_effects: list[str] = []
            wlead, wsubs = C.fit_called_upon(wd_src, case, "wind_down", lead + " to",
                                             lead_noun="Upon termination, the following shall apply",
                                             effects=wd_effects)
            if wsubs:
                li.append((wlead, dict(sub=[_frag(x) for x in wsubs])))
            elif wlead:
                li.append(wlead)
            elif lead.endswith(" and"):
                li.append(lead[:-4] + ".")      # the balance is still demanded
            elif not wd_effects:
                li.append(lead + " to " + blank("wind-down obligations") + ".")
            if wd_effects:
                li.append(C.effects_para(wd_effects, "termination"))
            if not_overdue is not None:
                owed_n = to_float(case.get("dues"))
                if owed_n:
                    li.append(f"The invoices presently outstanding"
                              + (f" as on {not_overdue['asOn']}" if not_overdue["asOn"] else "")
                              + f", amounting to {inr(owed_n)} ({to_words(owed_n)}), are "
                              + (f"within the credit period of {not_overdue['credit']} "
                                 f"({NORM._num_words(not_overdue['credit']).lower()}) days" if not_overdue["credit"]
                                 else "within the credit period")
                              + " and are not presently overdue. They are payable on their respective due dates "
                                "and, in any event, at the final settlement of accounts.")
            for extra_ in (repurchase_para(case), stock_para(case, wd_src, note=note), cap_para(case)):
                if extra_:
                    li.extend(extra_) if isinstance(extra_, list) else li.append(extra_)
            owed2 = to_float(case.get("dues"))
            # `dep` is 0 when the deposit is to be refunded rather than appropriated
            due2 = (owed2 - dep) if (owed2 and dep and owed2 > dep) else owed2
            # Interest claimed "from the respective dates of credit" is worked
            # out against each item in the Schedule, with the total as at the
            # notice date — a rate alone was the round-two finding.
            wd_all = str(case.get("wind_down") or "")
            mi = re.search(r"(?i)interest\s+(?:at|@)\s*(\d+(?:\.\d+)?)\s*%", wd_all)
            sched_ = [r for r in rows(case, "schedule") if str(r.get("ref") or "").strip()]
            nd_t = parse_date(case.get("notice_date"))
            if (mi and sched_ and nd_t and owed2 and re.search(
                    r"(?i)respective\s+dates?|dates?\s+of\s+(?:credit|claim|payment|debit)", wd_all)
                    and abs(sum(to_float(r.get("amt")) or 0 for r in sched_) - owed2) <= 1):
                irows, itot = interest_working(sched_, mi.group(1), nd_t, lambda r_: parse_date(r_.get("date")))
                if irows and _add_interest_cols(li, annex, irows, itot, nd_t):
                    li.append(f"Interest at {mi.group(1)}% per annum on each sum, from its date to the date of this "
                              f"notice, amounts to {inr(itot)} ({to_words(itot)}); the working is shown against "
                              "each item in the Schedule. Interest continues to run at "
                              f"{mi.group(1)}% per annum on the sum payable by you until realisation.")
            if not_overdue is not None:
                due2 = None              # not overdue: not demanded
            # Items due within different periods, from different starting points
            # ("15 days of receipt", "15 days of the effective date"): "within the
            # period stated above from receipt" misstated all but one of them.
            periods_ = re.findall(r"(?i)\bwithin\s+\d{1,3}\b", wd_src)
            when_ = (", within the respective periods stated above, " if len(periods_) > 1 else
                     ", within the period stated above from the date of receipt of this notice, ")
            # "the said sum of INR 3,18,000/-" with the figure nowhere above
            # (round five): the sum is stated where it is demanded, in the
            # wind-down item that asks for the amounts due, or else here in full.
            said_ = "the said sum of"
            if due2 and fmt_amount(due2) not in " ".join(x if isinstance(x, str) else
                                                         (x[0] + " " + " ".join(x[1].get("sub") or []))
                                                         for x in li):
                hit_ = False
                for i_, x_ in enumerate(li):
                    if isinstance(x_, tuple) and x_[1].get("sub"):
                        subs_ = list(x_[1]["sub"])
                        for j_, sx_ in enumerate(subs_):
                            m_ = re.search(r"(?i)\bpay\s+all\s+amounts\s+(?:then\s+)?(?:due|payable)(?:\s+to\s+the\s+Company)?",
                                           sx_)
                            if m_ and not hit_:
                                # the whole bracket, "(Clause 17.1(a) of the Agreement)" too
                                tg_ = re.match(r"\s*\((?:under\s+)?clause\s+(?:[^()]|\([^()]*\))*\)", sx_[m_.end():], re.I)
                                at_ = m_.end() + (tg_.end() if tg_ else 0)
                                subs_[j_] = (sx_[:at_] + f", being {inr(due2)} ({to_words(due2)})" + sx_[at_:])
                                hit_ = True
                        if hit_:
                            li[i_] = (x_[0], dict(x_[1], sub=subs_))
                            break
                if not hit_:
                    said_ = "the sum of"
                note(f"The closing paragraph demands {inr(due2)}, which was not stated earlier in the notice; "
                     + ("it is now stated in the item asking for the amounts due." if hit_ else
                        "it is stated there in full.") + " Check the figure is what is due now.")
            li.append("In case you fail to comply with the aforesaid"
                      + (f", and to pay {said_} {inr(due2)}" + ("" if said_ == "the said sum of" else
                                                                f" ({to_words(due2)})") if due2 else "")
                      + when_ + "the Company shall be constrained to initiate appropriate legal proceedings "
                        "against you, at your entire risk as to the costs and consequences arising "
                        "therefrom.")
            # The discount applies to what is actually payable after the deposit
            # is appropriated — the figure the paragraph above demands.
            net_owed = (owed2 - (to_float(case.get("deposit_held")) or 0)) if owed2 else None
            disc = discount_para(case, net_owed, kind)
            if disc:
                li.append(disc)
            li.append(TP("termination", "This termination is without prejudice",
                         "This termination is without prejudice to the Company's rights and remedies, all "
                         "of which are expressly reserved, including for recovery of dues and losses."))

        elif kind == "renewal":
            li.append(f"CEAT Limited (“the Company”) is a Public Limited Company incorporated under the "
                      f"Companies Act, 1956, having its Registered Office at {ro}, engaged in the "
                      f"manufacture and sale of Tyres, Tubes and Flaps.")
            renew = case.get("intent") != "Do not renew"
            subject = f"Notice of {'Renewal' if renew else 'Non-Renewal'} of {agr} dated {dt}."
            li.append(parties_para(case))
            li.append(TP("renewal", "CEAT Limited (\"the Company\") and you are parties to",
                         "CEAT Limited (\"the Company\") and you are parties to {{AGREEMENT_NAME}} dated "
                         "{{AGREEMENT_DATE}} (\"the Agreement\"), which is due to expire on {{EXPIRY_DATE}}.",
                         dict(AGREEMENT_NAME=agr, AGREEMENT_DATE=dt,
                              EXPIRY_DATE=D(case, "expiry_date"))).replace(
                "CEAT Limited (“the Company”) and you", "The Company and you", 1))
            if renew:
                term = C.fit_inline(case.get("renewal_term")) or blank("renewal term")
                has_terms = bool(str(case.get("revised_terms") or "").strip())
                lead = (f"In terms of Clause {cl}, the Company hereby conveys its intention to renew the "
                        f"Agreement for a further term of {term}"
                        + (" on the following revised terms" if has_terms else " on the existing terms"))
                tlead, tsubs = C.fit_terms(case.get("revised_terms"), case, lead)
                li.append((tlead, dict(sub=[_frag(x) for x in tsubs])) if tsubs else tlead)
                by = D(case, "confirm_by", "confirm-by date")
                li.append(f"Kindly confirm your acceptance of the aforesaid terms in writing on or before "
                          f"{by}. The renewal is offered on the terms stated above and is open for "
                          f"acceptance until that date; if your written acceptance is not received by then, "
                          f"the Agreement shall expire on {D(case,'expiry_date')} in accordance with its "
                          "own terms, without further notice.")
            else:
                # "does NOT" in capitals was a tester item; no approved CEAT sample
                # covers non-renewal, and the reference file now reads "does not".
                li.append(TP("renewal", "In terms of Clause {{CLAUSE_NO}}, the Company hereby gives notice "
                             "that it does not",
                             "In terms of Clause {{CLAUSE_NO}}, the Company hereby gives notice that it does "
                             "not intend to renew the Agreement, which shall accordingly stand expired on "
                             "{{EXPIRY_DATE}} without further notice.",
                             dict(CLAUSE_NO=cl, EXPIRY_DATE=D(case, "expiry_date"))).replace(
                    "expired/terminated", "expired").replace(
                    "stand expired on " + D(case, "expiry_date") + " without further notice",
                    "stand expired by efflux of time on " + D(case, "expiry_date") + ", without further notice"))
                exp_ = parse_date(case.get("expiry_date"))
                nd_ = parse_date(case.get("notice_date"))
                nper = re.search(r"(\d+)\s*(?:\([a-z\s-]+\)\s*)?days?", str(case.get("notice_period") or ""), re.I)
                if exp_ and nd_ and nper:
                    from datetime import timedelta as _td
                    last_ = exp_ - _td(days=int(nper.group(1)))
                    if nd_ <= last_:
                        n_p = int(nper.group(1))
                        li.append(f"This notice is given more than {n_p} ({NORM._num_words(n_p).lower()}) days "
                                  f"before the expiry of the Agreement, the last date for giving such notice under "
                                  f"Clause {cl} being {fmt_date(last_)}.")
                if exp_:
                    li.append(f"Until {fmt_date(exp_)}, the Agreement shall continue in force and each party "
                              "shall continue to perform its obligations under it.")
                # Whose the goods lying with them are, before asking for them back.
                sp_ = stock_para(case, str(case.get("wind_down") or ""), note=note)
                if sp_:
                    li.extend(sp_) if isinstance(sp_, list) else li.append(sp_)
                lead = "Upon expiry, you are called upon"
                wd_raw = str(case.get("wind_down") or "")
                dues_txt = str(case.get("dues") or "").strip()
                if dues_txt and not re.search(re.escape(re.sub(r"[^\d]", "", dues_txt)[:6]),
                                              re.sub(r"[^\d]", "", wd_raw)):
                    lead += f" to clear outstanding dues of {M(case,'dues')} and"
                wd_effects: list[str] = []
                wlead, wsubs = C.fit_called_upon(case.get("wind_down"), case, "wind_down", lead + " to",
                                                 lead_noun="Upon expiry, the following shall apply",
                                                 effects=wd_effects)
                # "within 30 (thirty) days" after expiry is a date: say it.
                exp2 = parse_date(case.get("expiry_date"))
                if exp2 and wsubs:
                    from datetime import timedelta as _td

                    def _by(m):
                        return f"{m.group(0)} of expiry, that is, on or before {fmt_date(exp2 + _td(days=int(m.group(1))))}"
                    wsubs = [re.sub(r"(?i)within\s+(\d+)\s*(?:\([a-z\s-]+\))?\s*days(?!\s+(?:of|from|after))",
                                    _by, x, count=1) for x in wsubs]
                if wsubs:
                    li.append((wlead, dict(sub=[_frag(x) for x in wsubs])))
                elif wlead:
                    li.append(wlead)
                elif lead.endswith(" and"):
                    li.append(lead[:-4] + ".")
                if wd_effects:
                    li.append(C.effects_para(wd_effects, "expiry"))
            li.append("This notice is without prejudice to the Company’s rights and remedies, all of "
                      "which are expressly reserved.")

        elif kind == "fm":
            li.append(f"CEAT Limited (“the Company”) is a Public Limited Company incorporated under the "
                      f"Companies Act, 1956, having its Registered Office at {ro}, engaged in the "
                      f"manufacture and sale of Tyres, Tubes and Flaps.")
            subject = f"Notice invoking Force Majeure under {agr} dated {dt}."
            if str(case.get("noticee_cin") or "").strip() or is_llp(case):
                li.append(parties_para(case, business=False))
            li.append(TP("fm", "The Company and you are parties to",
                         "The Company and you are parties to {{AGREEMENT_NAME}} dated {{AGREEMENT_DATE}} "
                         "(\"the Agreement\"), which contains a force majeure provision at Clause "
                         "{{CLAUSE_NO}}.", dict(AGREEMENT_NAME=agr, AGREEMENT_DATE=dt, CLAUSE_NO=cl)))
            # Cite down to the sub-clause that carries each rule (read from the
            # attached agreement by clauses.fm_map): the definition for the
            # event, the notice sub-clause for timing, the suspension for relief.
            def _sub(key):
                v_ = _bare_clause(case.get(key))
                return v_ or cl
            # one sub-clause for each rule, and the one that carries it
            for key_, role_ in (("fm_def_clause", "definition"), ("fm_notice_clause", "notice"), ("fm_relief_clause", "relief"),
                                ("fm_mitigate_clause", "mitigate"), ("fm_payment_clause", "payment"), ("fm_end_clause", "end_notice")):
                one_, was_ = _fm_clause(case, key_, role_)
                if was_:
                    note(f"The answer gave {'Clauses' if len(_clause_nos(was_)) > 1 else 'Clause'} {was_} for “{SCHEMA.label(key_)}”. The notice cites Clause {one_} only, as the "
                         "sub-clause that carries it. Check it against the agreement.")
                if one_ and one_ != _bare_clause(case.get(key_)):
                    case = dict(case, **{key_: one_})
            cl_def, cl_note, cl_rel = _sub("fm_def_clause"), _sub("fm_notice_clause"), _sub("fm_relief_clause")
            sch_, sch_no = fm_schedule(case)
            sch_rows = any(sch_no in str(r.get("period") or "") for r in rows(case, "quantities")) if sch_no else True
            li.append(C.fit_event(case.get("fm_event"), case, D(case, "fm_date", "event date"), cl_def)
                      or (f"On {D(case,'fm_date','event date')}, " + blank("the force majeure event")
                          + f" has occurred, being an event beyond the Company’s reasonable control "
                            f"within the meaning of Clause {cl_def}."))
            aff = C.fit_affected(case.get("affected"), case)
            imp = C.fit_impact(case.get("impact"), case)
            qty, qty_out = fm_rows(case)
            if qty_out:
                note("The quantities table has a Claimed column: "
                     + "; ".join(f"“{_ROW_MARK.sub('', str(r.get('period')))}” ({_qn(r.get('pend'))} pending)" for r in qty_out)
                     + " is not claimed, because the affected obligations say it is not prevented.")
            aff_txt = ((aff or "As a direct consequence, the Company is prevented or delayed from "
                        "performing " + blank("affected obligations") + ".")
                       + (" " + imp if imp else " The expected impact and duration is "
                          + blank("impact / duration") + "."))
            # Rows left out of the table already account for the quantities met
            # otherwise; the remaining rows are what is claimed.
            split_ = (fm_split(case, qty) if not qty_out else
                      dict(other=0, claimed=sum(to_float(r.get("pend")) or 0 for r in qty), where="", said=True))
            stock_n, claimed_n, stock_where = split_["other"], split_["claimed"], split_["where"]
            if qty and qty_out:
                # All the rows of the schedule, with what is claimed against
                # each: the total pending and the quantity the text claims are
                # then both on the page and agree (testers' decision, 28.12.2026).
                out_ids_ = {id(r) for r in qty_out}
                all_ = [r for r in rows(case, "quantities") if str(r.get("period") or "").strip()]
                un_ = {str(r.get("period")) + str(r.get("pend")) for r in qty_out}
                cl_of = [0.0 if (id(r) in out_ids_ or str(r.get("period")) + str(r.get("pend")) in un_)
                         else (to_float(r.get("pend")) or 0) for r in all_]
                lead_sent = C.sentences(aff or "")[0] if aff else ""
                li.append((C.strip_end(lead_sent or "As a direct consequence, the Company is prevented or delayed from "
                                       "performing its obligations under the Agreement")
                           + (", in respect of the quantities shown as claimed below:" if sch_rows else
                              f", in respect of the quantities under the {sch_} shown as claimed below:"),
                           dict(head=["Month / period", "Scheduled", "Delivered", "Pending", "Claimed",
                                      "Delivery window" if any(window(r.get("due")) or re.search(
                                          r"\s[\u2013-]\s|\bto\b", str(r.get("due") or "")) for r in all_)
                                      else "Due date"],
                                rows=[[_ROW_MARK.sub("", str(r.get("period"))),
                                       _qn(r.get("sched")) or blank("scheduled quantity"),
                                       _qn(r.get("done")) or "Nil",
                                       _qn(r.get("pend")) or blank("pending quantity"),
                                       _qn(c_) if c_ else "Nil",
                                       fmt_window(r.get("due")) or blank("due date")]
                                      for r, c_ in zip(all_, cl_of)]
                                + [["Total"] + [_qn(sum(to_float(r.get(k)) or 0 for r in all_))
                                                for k in ("sched", "done", "pend")] + [_qn(sum(cl_of)), ""]])))
                rest = " ".join(C.sentences(aff or "")[1:]).strip()
                rest = re.sub(r"^Its\b", "The Company's", rest)
                if imp:
                    rest = (rest + " " + _restore_est(imp)).strip()
                if rest:
                    li.append(rest)
            elif qty:
                # The affected deliveries as a table. The lead keeps the WHOLE
                # affected sentence — cutting it at the first full stop left a
                # headless fragment ("The Company's obligation under Clause 4.1 …").
                tot = {k: sum(to_float(r.get(k)) or 0 for r in qty) for k in ("sched", "done", "pend")}
                lead_sent = C.sentences(aff or "")[0] if aff else ""
                li.append((C.strip_end(lead_sent or "As a direct consequence, the Company is "
                                       "prevented or delayed from performing its obligations under "
                                       "the Agreement")
                           + (", in respect of the following quantities:" if sch_rows else
                              f", in respect of the following quantities under the {sch_}:"),
                           dict(head=["Month / period", "Scheduled", "Delivered", "Pending",
                                      # a window is not a due date
                                      "Delivery window" if any(window(r.get("due")) or re.search(
                                          r"\s[\u2013-]\s|\bto\b", str(r.get("due") or "")) for r in qty)
                                      else "Due date"],
                                rows=[[r.get("period") or blank("month / period"),
                                       _qn(r.get("sched")) or blank("scheduled quantity"),
                                       _qn(r.get("done")) or "Nil",
                                       _qn(r.get("pend")) or blank("pending quantity"),
                                       fmt_window(r.get("due")) or blank("due date")]
                                      for r in qty]
                                     + ([["Total", _qn(tot['sched']), _qn(tot['done']), _qn(tot['pend']), ""]]
                                        if len(qty) > 1 or stock_n else [])
                                     # The table and the text are built from the same
                                     # figures: when part of the pending quantity is met
                                     # from stock, the table shows the part claimed.
                                     + ([[(f"Less: to be met from {stock_where}" if stock_where else
                                            "Less: not prevented by the event"), "", "", _qn(stock_n), ""],
                                         ["Affected by the event (claimed)", "", "", _qn(claimed_n), ""]]
                                        if stock_n else []))))
                rest = " ".join(C.sentences(aff or "")[1:]).strip()
                rest = re.sub(r"^Its\b", "The Company's", rest)
                if imp:
                    rest = (rest + " " + _restore_est(imp)).strip()
                if rest:
                    li.append(rest)
            else:
                li.append(aff_txt)
            mit_cl = _bare_clause(case.get("fm_mitigate_clause"))
            mit_req = (f", as Clauses {mit_cl} require" if len(_clause_nos(mit_cl)) > 1 else f", as Clause {mit_cl} requires") if mit_cl else ""
            mlead, msubs = C.fit_called_upon(
                case.get("mitigation"), case, "mitigation",
                "The Company is taking the following steps to mitigate the effect of the said event"
                + mit_req)
            if mlead or msubs:
                steps_ = [re.sub(r"(?:;\s*(?:and|or)|[;.,])\s*$", "", x.strip()) for x in msubs] or (
                    C.as_items(case.get("mitigation")))
                steps_, may_ = allowed_steps(steps_)
                # "can continue supply of 520 tyres … because that quantity is not
                # affected" is no step to ask about (hosted check, 30.12.2026)
                same_ = [x for x in may_ if _UNAFFECTED.search(x)]
                may_ = [x for x in may_ if x not in same_]
                if same_:
                    note("Left out of the mitigation steps, because it is about supply the event does not affect: "
                         + "; ".join(f"“{C.strip_end(x)}”" for x in same_) + ". Nothing needs to be added for it.")
                if may_:
                    note("Left out of the mitigation steps, because it says what may be done and not what the Company has done: "
                         + "; ".join(f"“{C.strip_end(x)}”" for x in may_) + ". Has CEAT taken " + ("these steps" if len(may_) > 1 else "this step") + "? If so, put it in the "
                         "answer as something done, with its date, and keep the proof.")
                steps_, est_, sup_ = mitigation_steps(steps_, case)
                if est_:
                    note("Left out of the mitigation steps, as an estimate of the time to restore the plant and not a "
                         "step taken: " + "; ".join(f"“{C.strip_end(x)}”" for x in est_) + ".")
                if sup_:
                    note(f"The supply from another plant is stated as a mitigation step (“{sup_}”).")
                if not steps_ and (may_ or same_ or est_):
                    mlead, msubs = "", []
                if steps_ and (may_ or same_ or est_ or sup_ or msubs):
                    base_ = (f"The Company is taking the following step{'s' if len(steps_) > 1 else ''} to mitigate the effect of the said event"
                             + mit_req)
                    msubs = C.punctuate(steps_) if len(steps_) > 1 else []
                    mlead = base_ + (":" if msubs else ": " + C.end_stop(C.lower_first(C.verbless_to_sentence(steps_[0]))))
            if msubs:
                # "surveyor appointed 13.12.2026" -> "a surveyor was appointed
                # on 13.12.2026" (round five)
                msubs = [C.verbless_to_sentence(x) for x in msubs]
                li.append((mlead, dict(sub=[_frag(x) for x in msubs])))
            else:
                li.append(mlead or "The Company is taking the following steps to mitigate the effect of "
                                   "the said event: " + blank("mitigation steps") + ".")
            if stock_n and qty and not split_["said"]:
                li.append(f"Of the {_qn(tot['pend'])} units pending, {_qn(stock_n)} units will be met from "
                          f"{stock_where}. The force majeure claimed by this notice is confined to the "
                          f"balance of {_qn(claimed_n)} units.")
            elif stock_n and qty:
                li.append(f"The force majeure claimed by this notice is accordingly confined to those "
                          f"{_qn(claimed_n)} units, and not to the whole of the {_qn(tot['pend'])} units pending.")
            # In time? Force majeure claims are lost on late notice more often
            # than on the merits. Rule, facts, conclusion: what the clause
            # allows, when the event began and this notice went, and so whether
            # it is in time — not a bare count of days.
            fmd_ = parse_date(case.get("fm_date"))
            nd_ = parse_date(case.get("notice_date"))
            allowed_ = re.match(r"^\s*(\d{1,3})", str(case.get("fm_notice_days") or ""))
            if fmd_ and nd_ and nd_ >= fmd_:
                gap_ = (nd_ - fmd_).days
                facts_ = (f"The said event commenced on {fmt_date(fmd_)}, and this notice is given on "
                          f"{fmt_date(nd_)}, {days_phrase(gap_)} later.")
                if allowed_:
                    n_ = int(allowed_.group(1))
                    # a recital of the clause, not a demand: the words in lower case
                    rule_ = (f"Clause {cl_note} of the Agreement requires notice to be given within "
                             f"{n_} ({NORM._num_words(n_).lower()}) days of the occurrence of the event.")
                    concl_ = ("This notice is therefore given within the time allowed by Clause "
                              f"{cl_note}." if gap_ <= n_ else "")
                    if gap_ <= n_:
                        li.append(" ".join(x for x in (rule_, facts_, concl_) if x))
                    else:
                        # Out of time: the Company's own notice does not set out the
                        # rule and the dates that show it late. Legal decides how
                        # the delay is dealt with (a reason for it, or a waiver).
                        note(f"LATE: this notice is {days_phrase(gap_)} after the event, and Clause {cl_note} "
                             f"requires notice within {n_} days. The timing paragraph has been left out so the "
                             "notice does not state its own lateness. Legal must decide how the delay is dealt "
                             "with (a reason for it, a waiver, or a reservation) before this notice issues.")
                else:
                    li.append(facts_)
                    note("The notice states when the event began and when it is given, but not whether that "
                         "is in time: the period the clause allows for the notice is not known. Attach the "
                         "agreement, or answer “Within how many days of the event must the notice be given?”.")
            cont = C.fit_inline(C.contract_text(str(case.get("fm_continue") or "")))
            # The clause names the other side by its role; the notice says "you".
            cont = re.sub(r"\bthe\s+(?:Buyer|Purchaser|Customer)['\u2019]s\b", "your", cont)
            cont = re.sub(r"\bthe\s+(?:Buyer|Purchaser|Customer)\b", "you", cont)
            cont_cl = _bare_clause(case.get("fm_continue_clause"))
            if cont and cont_cl and not re.search(r"(?i)\bclause\s+\d", cont):
                cont = C.strip_end(cont) + f" (Clause {cont_cl})"
            if cont:
                li.append(C.cap_first(C.end_stop(cont)))
                # The clause's cancellation right, quoted bare, reads as an invitation.
                # Where the facts give an estimate shorter than its threshold, say so.
                thr = re.search(r"(?i)more than\s+(\d+)\s*(?:\([a-z\s-]+\)\s*)?days", cont)
                est = re.search(r"(?i)(?:approximately|about|around|estimated?\s+(?:at\s+)?)?\s*(\d+)\s*days?\s+"
                                r"from\s+the\s+date\s+of\s+the\s+event", str(case.get("impact") or ""))
                if thr and est and int(est.group(1)) < int(thr.group(1)):
                    # The estimate is stated once, where the impact is; this
                    # paragraph refers back to it (final fix list, round four).
                    n_t = int(thr.group(1))
                    li.append(f"On the Company's present estimate stated in paragraph "
                              f"{_ref('presently estimates that normal operations')}, the event is not "
                              f"expected to continue for more than {n_t} ({NORM._num_words(n_t).lower()}) days.")
            rlead, rsubs = C.fit_relief(case.get("relief"), case, cl_rel)
            if sch_no and sch_no not in rlead + " ".join(rsubs):
                rlead = rlead.replace("hereby invokes force majeure and calls",
                                      f"hereby invokes force majeure in respect of the {sch_} and calls", 1)
            keep = " The Company will keep you informed and resume performance as soon as reasonably " \
                   "practicable."
            # The sub-clause that requires notice when the event ends (read from
            # the agreement by clauses.fm_map): the testers' Clause 14.7, "notify
            # within 3 days of the event ending", was left out of the notice.
            end_cl = _bare_clause(case.get("fm_end_clause"))
            end_n = re.match(r"^\s*(\d{1,3})", str(case.get("fm_end_days") or ""))
            if end_cl:
                n_e = int(end_n.group(1)) if end_n else 0
                keep = (" The Company will keep you informed and, in terms of Clause " + end_cl + ", will notify "
                        "you " + (f"within {n_e} ({NORM._num_words(n_e).lower()}) {'day' if n_e == 1 else 'days'} of "
                                  if n_e else "promptly upon ")
                        + "the said event coming to an end, and will resume performance as soon as "
                          "reasonably practicable.")
            if rsubs:
                li.append((rlead, dict(sub=[_frag(x) for x in rsubs])))
                li.append(keep.strip())
            else:
                li.append(rlead + keep)
            # Money already due is not excused (the testers' Clause 14.5): said in
            # terms, so the event is not taken as a reason to hold back payment
            # for goods already delivered.
            pay_cl = _bare_clause(case.get("fm_payment_clause"))
            if pay_cl:
                li.append(f"In terms of Clause {pay_cl}, the said event does not excuse any obligation to pay "
                          "money already due under the Agreement. All sums due to the Company, including for "
                          "goods already delivered, remain payable on their due dates.")
            li.append("This notice is without prejudice to the Company’s rights and remedies under the "
                      "Agreement and in law, all of which are expressly reserved.")

        elif kind == "price":
            subject = f"Notice of Price Revision effective {D(case,'effective_date')}."
            basis = (f"Clause {case['clause_no']}" if str(case.get("clause_no") or "").strip()
                     else "the Company’s right to revise prices")
            li.append(f"CEAT Limited (“the Company”) supplies its Tyres, Tubes and Flaps (“Goods”) to you "
                      f"under {agr}" + (f" dated {fmt_date(case['agreement_date'])}"
                                        if str(case.get("agreement_date") or "").strip() else "") + ".")
            reason_ = str(case.get("reason") or "").strip()
            # "composite Raw Material Index / raw-material movement": a name, then
            # the same thing again as a note. The notice says it once.
            mr_ = re.match(r"^(.+?)\s+/\s+[\w\s-]*?\b(movement|increase|rise|variation|change|fluctuation)s?\.?$",
                           reason_)
            if mr_ and len(re.findall(r"\b[A-Z][a-z]+", mr_.group(1))) >= 2:
                name_ = re.sub(r"(?i)^the\s+", "", mr_.group(1))
                noun_ = mr_.group(2).lower()
                # "Increase in Composite Raw Material Index / raw material
                # movement" read "the movement in the Increase in …" (round five)
                mi2_ = re.match(r"(?i)^(movement|increase|rise|variation|change|fluctuation)s?\s+in\s+(?:the\s+)?(.+)$",
                                name_)
                if mi2_:
                    noun_, name_ = mi2_.group(1).lower(), mi2_.group(2)
                reason_ = f"the {noun_} in the {name_}"
            else:
                # "Composite Raw Material Index (CRMI) movement", or the index's
                # name alone: "On account of composite Raw Material Index" read
                # as if the index itself were the reason
                mi_ = re.match(r"^(?:the\s+)?((?:[A-Z][\w-]*\s+){1,5}Index(?:\s*\([A-Z]{2,6}\))?)"
                               r"(?:\s+(movement|increase|rise|variation|change|fluctuation)s?)?\.?$", reason_)
                if mi_:
                    reason_ = f"the {(mi_.group(2) or 'movement').lower()} in the {mi_.group(1)}"
                elif re.match(r"(?i)^(?:the\s+)?(?:composite\s+)?(?:[A-Z][\w-]*\s+){1,5}Index\b", reason_):
                    # "composite Raw Material Index (“CRMI”) movement from the base
                    # value of 100.00 as at …" (29.12.2026)
                    mj_ = re.match(r"(?i)^(?:the\s+)?((?:composite\s+)?(?:[A-Z][\w-]*\s+){1,5}Index(?:\s*\([^)]{2,12}\))?)\s+"
                                   r"(movement|increase|rise|variation|change|fluctuation)s?\b\s*(.*)$", reason_)
                    nm_ = lambda x: "Composite" + x[9:] if x.lower().startswith("composite") else x     # noqa: E731
                    reason_ = (f"the {mj_.group(2).lower()} in the {nm_(mj_.group(1))}"
                               + (" " + mj_.group(3) if mj_.group(3) else "") if mj_ else
                               "the " + re.sub(r"(?i)^the\s+", "", reason_))
                elif re.match(r"(?i)(?:movement|increase|rise|variation|change|fluctuation)s?\s+in\b", reason_):
                    reason_ = "the " + reason_[0].lower() + reason_[1:]
            reason = C.fit_inline(C.house_self(reason_)) or blank("reason for the revision")
            pct = str(case.get("price_change_pct") or "").strip().rstrip("%").strip()
            li.append(f"On account of {reason}, and in terms of {basis}, the Company hereby gives notice of "
                      f"a revision in the prices of the Goods"
                      + (f", by {pct}%," if pct and not rows(case, "prices") else "")
                      + f" with effect from {D(case,'effective_date')}.")
            def _one_pct(m):
                # "17.84% / 0.178378378378378": the sheet's shown value and its
                # raw cell value, both copied. Keep the percentage when the
                # fraction is the same number.
                p, f = float(m.group(1)), float(m.group(2))
                return m.group(1) + "%" if abs(p / 100 - f) < 0.0051 else m.group(0)
            working = [re.sub(r"(\d+(?:\.\d+)?)\s*%\s*/\s*(0?\.\d+)\b", _one_pct, x)
                       for x in C.as_items(C.clean(case.get("price_working"))) if x.strip()]
            # Round four: each step reads as CEAT's approved price notice has it,
            # "Label under Clause N (source): value.", a capital to each and a
            # full stop at the end. "Supply Agreement dated 01.10.2025, Clause
            # 7.2: the base CRMI … is 100.00" becomes "Base CRMI … under Clause
            # 7.2: 100.00."; "Raw Material Index Sheet, month ended …: CRMI is
            # 111.40" becomes "CRMI for the month ended …: 111.40.".
            working = [_price_step(x) for x in working]
            if working:
                li.append(("The revision has been worked out as follows:",
                           dict(sub=[C.end_stop(C.cap_first(_frag(x))) for x in working])))
            prows = [r for r in rows(case, "prices") if str(r.get("sku") or "").strip()]
            if prows:
                li.append(("The revised prices are as follows:",
                           dict(head=["Product / SKU", "Existing price (INR)", "Revised price (INR)",
                                      "% change"],
                                rows=[[r.get("sku") or blank("product / SKU"),
                                       fmt_amount(r.get("old")) or blank("existing price"),
                                       fmt_amount(r.get("nw")) or blank("revised price"),
                                       _pct(r)] for r in prows])))
            elif pct:
                li.append(f"The revision is a uniform {pct}% across the products supplied under the said "
                          "arrangement; the revised price of each product is its existing price so revised.")
                note(f"Only an overall percentage ({pct}%) was given, so the notice states the percentage "
                     "and no size-wise table. A product-wise table is clearer and harder to dispute — add "
                     "one if you have it.")
            else:
                li.append("The revised prices are as follows: " + blank("price table, or the overall % change"))
            pre = C.fit_inline(C.house_self(str(case.get("pre_orders") or "")))
            # "Clause 7.5: Orders accepted by the Supplier before…" recites the
            # contract back at the buyer. Say its effect, citing the clause; the
            # supplier in a CEAT price notice is CEAT.
            mcl = re.match(r"(?i)^\s*(clause\s+[\d.]+(?:\([a-z0-9]+\))*)\s*[:\-\u2013]\s*(.+)$", pre)
            if mcl:
                pre = f"In terms of {mcl.group(1)[:1].upper()}{mcl.group(1)[1:]}, " + C.lower_first(mcl.group(2))
            pre = re.sub(r"\bthe Supplier\b", "the Company", pre)
            # The open order book, stated (round five: "3,180 tyres" was in the
            # papers but not in the notice).
            oo_ = C.strip_end(str(case.get("open_orders") or "").strip())
            if oo_ and not re.search(re.escape(re.split(r"\s", oo_)[0]), pre):
                # Whatever the sentence it goes into already says is left out:
                # "3,180 tyres as on 15.12.2026 accepted and not yet delivered as
                # on 15.12.2026" (hosted check, 24.12.2026)
                q_ = re.sub(r"(?i)[\s,(]+(?:(?:accepted|placed)\s+(?:and|but)\s+(?:not\s+yet\s+|un)delivered|"
                            r"not\s+yet\s+delivered|undelivered|pending|as\s+(?:on|at)|on\s+\d).*$", "", oo_)
                if re.search(r"(?i)\bthe\s+open\s+orders\b", pre):
                    pre = re.sub(r"(?i)\bthe\s+open\s+orders\b", lambda _m: f"the open orders for {q_}", pre, count=1)
                else:
                    on_ = re.search(r"\d{2}\.\d{2}\.\d{4}", oo_)
                    pre = (C.strip_end(pre) + f". The orders accepted and not yet delivered amount to {q_}"
                           + (f" as on {on_.group(0)}" if on_ else "") if pre else pre)
            after_ = (f"All orders accepted on or after {D(case,'effective_date')} shall be at the "
                      "revised prices.")
            if pre and re.search(r"\b(?:shall|will|are\s+to|is\s+to)\b", pre, re.I):
                # Already a whole statement ("Purchase orders accepted by CEAT
                # before 01.11.2026 shall be supplied at …"): slotted after the
                # lead it read "… shall be purchase orders accepted … shall be".
                said = C.end_stop(C.cap_first(pre))
                li.append(said + ("" if re.search(r"\bon\s+or\s+after\b", pre, re.I) else " " + after_))
            else:
                li.append(f"Orders placed and accepted before {D(case,'effective_date')} shall be "
                          + (pre or blank("treatment of pre-existing orders")) + ". " + after_)
            li.append(f"The prices under the Agreement stand revised to the above extent only, with effect "
                      f"from {D(case,'effective_date')}. All other terms and conditions of supply remain "
                      "unchanged. This notice is without prejudice to the Company’s rights, all of which are "
                      "expressly reserved.")
            li[:] = _define_abbrevs(li, " ".join(str(case.get(k) or "") for k in
                                                 ("reason", "price_working", "pre_orders", "_narrative")))

    arb_said = _arbitrate_all(li, case, kind, note)
    forum_ = court_place(str(case.get("jurisdiction") or "").strip())
    if forum_ and kind in ("recovery", "breach", "termination", "generic") and not arb_clause(case):
        for x_ in one_forum(li, forum_):
            note(f"“{C.strip_end(x_)}” was left out of the body, because the last paragraph names the courts at {forum_}.")

    # ---------------------------------------------------------- assemble ---
    prior = _prior_para(kind, case, note) if kind in ("s138", "recovery", "breach", "termination") else ""
    blocks = list(head)
    blocks.append(Block("subject", text="Sub: " + _final(subject), bold=True))
    # What the notice is given under — the skill's versions carry this line and
    # it saves the reader hunting for the agreement and clause.
    if kind in ("breach", "termination", "renewal", "fm", "price"):
        agr_ = str(case.get("agreement_name") or "").strip()
        dt_ = fmt_date(case.get("agreement_date"))
        cl_ = _bare_clause(case.get("clause_no"))
        agr_ = re.sub(r"(?i)^(?:the|this|said)\s+", "", agr_)
        agr_ = agr_[:1].upper() + agr_[1:]
        if agr_:
            ref_ = f"Ref: {agr_}" + (f" dated {dt_}" if dt_ else "")
            dm_ = [c for *_, c in C.duty_map(case)] if kind == "breach" else []
            if kind == "fm" and _bare_clause(case.get("fm_notice_clause")):
                # the notice is given under the notice sub-clause (round five)
                cl_ = _bare_clause(case.get("fm_notice_clause"))
            if dm_ and cl_:
                # "Clauses 3.1, 9.1, 11.1 and 12.1": every clause the notice
                # relies on, not "12.1 read with …" three times (round five)
                # clause_no may itself be a list, "9.1, 11.1": taken one by one, or
                # the line reads "Clauses 9.1, 11.1 and 9.1, 11.1" (round six)
                all_ = list(dict.fromkeys(dm_ + [x for x in also_cited(case) if x not in dm_]
                                          + (_clause_nos(cl_) or [cl_])))
                ref_ += " — Clauses " + ", ".join(all_[:-1]) + " and " + all_[-1]
            elif cl_:
                ref_ += f" — Clause {_cited(case, cl_) if kind == 'breach' else cl_}"
            blocks.append(Block("subject", text=_final(ref_ + "."), bold=True))
    blocks.append(Block("p", text=salutation(case, kind)))
    if opening:
        blocks.append(Block("p", text=_final(opening)))
    for b in body:
        if b.kind in ("list", "ol"):
            blocks.append(b)
            continue
        lay = C.layout(b.text)
        if lay["items"]:
            blocks.append(Block("p", text=_final(lay["lead"] or "The particulars are as follows:")))
            if lay["table"]:
                blocks.append(Block("table", head=lay["table"]["head"], rows=lay["table"]["rows"]))
            else:
                blocks.append(Block("list", items=[_frag(x) for x in C.punctuate(lay["items"])]))
            if lay["tail"]:
                blocks.append(Block("p", text=_final(lay["tail"])))
            continue
        b.text = _final(b.text)
        blocks.append(b)
    if li:
        items = []
        for it in li:
            if isinstance(it, tuple):
                items.append((_final(it[0]), it[1]))
                continue
            # Anything that lists things is laid out as points, or as a table
            # with a total when each line carries an amount — never as a
            # paragraph with line breaks buried in it. This applies to every
            # notice type, whatever slot the text came from.
            if isinstance(it, Whole):
                items.append(_final(it))     # approved wording, kept as one paragraph
                continue
            lay = C.layout(it)
            if not lay["items"]:
                # A pasted briefing note printed as one 430-word paragraph with
                # twelve sentences in it. One point belongs in one paragraph.
                chunks = C.split_paragraph(it)
                if len(chunks) > 1:
                    items.extend(_final(x) for x in chunks)
                    continue
            if lay["items"]:
                if lay["table"]:
                    items.append((_final(lay["lead"] or "The particulars are as follows:"),
                                  lay["table"]))
                else:
                    items.append((_final(lay["lead"] or "The particulars are as follows:"),
                                  dict(sub=[_frag(x) for x in C.punctuate(lay["items"])])))
                if lay["tail"]:
                    items.append(_final(lay["tail"]))
            else:
                items.append(_final(it))
        if prior:
            items.append(_final(prior))
        blocks.append(Block("ol", items=items))
    elif prior:
        blocks.append(Block("p", text=_final(prior)))
    for t in tail:
        blocks.append(Block("p", text=_final(t)))
    place_raw = str(case.get("jurisdiction") or "").strip()
    place = court_place(place_raw)
    arb_ref_ = (arb_clause(case, " ".join(x if isinstance(x, str) else str(x[0]) for x in li))
                if kind in ("recovery", "breach", "termination", "generic") else "")
    if arb_ref_:
        # Disputes go to arbitration. The courts are named only where the
        # agreement itself names them, and then subject to the arbitration.
        jc_a = re.search(_CLAUSE_NO, str(case.get("jurisdiction_clause") or ""))
        lead_a = "Any dispute arising out of or in connection with this notice shall be referred to arbitration in terms of "
        if place and jc_a:
            excl_a = "exclusive " if re.search(r"(?i)\b(?:exclusive|sole)\b", str(case.get("jurisdiction_clause"))) else ""
            own_a = "" if jc_a.group(0) == (re.search(_CLAUSE_NO, arb_ref_) or [""])[0] else f" (Clause {jc_a.group(0)})"
            blocks.append(Block("p", text=_final(
                lead_a + f"{arb_ref_} and, subject thereto, to the {excl_a}jurisdiction of the courts at {place}{own_a}.")))
        elif not arb_said:
            blocks.append(Block("p", text=_final(lead_a + arb_ref_ + ".")))
        if place and not jc_a:
            note(f"No paragraph on the courts at {place} is printed: the agreement sends disputes to arbitration and "
                 "names no courts, so the two would contradict each other.")
        place = ""
    elif kind == "recovery" and not place:
        # The recovery reference file: "default to CEAT's registered office unless
        # the user specifies otherwise".
        place = reg_city(ro)
        note(f"No place of jurisdiction was given, so it defaults to the courts at {place} (CEAT's "
             "registered office), as the recovery template directs. Change it if proceedings would be "
             "filed elsewhere.")
    # The contract notices carry it too when a place is given: the agreement's
    # own jurisdiction clause is what the testers expected to see.
    tmf = tm_facts(case) if kind == "cnd" else {}
    if (kind == "cnd" and tmf.get("tm") and place and place.lower() != str(reg_city(ro)).lower()
            and ("jurisdiction" in (case.get("_from_docs") or [])
                 or re.search(r"(?i)\b" + re.escape(place) + r"\b",
                              " ".join(str(case.get(k) or "") for k in ("noticee_address", "firm_address"))))):
        # The noticee's own city, read from the papers, displaced CEAT's
        # approved Section 134(2) paragraph (round six: the courts at Ludhiana).
        note(f"The place of jurisdiction given is {place}, where the noticee is. CEAT's approved cease-and-desist "
             f"notice founds jurisdiction at {reg_city(ro)}, where the Company carries on business (Section 134(2) of "
             "the Trade Marks Act, 1999), so that is what is printed.")
        place = reg_city(ro)
    if kind == "cnd" and tmf.get("tm") and not place:
        # The approved cease-and-desist notice founds jurisdiction where CEAT
        # actually and voluntarily carries on business (Section 134(2)).
        place = reg_city(ro)
        note(f"No place of jurisdiction was given, so it is the courts at {place}, where the Company "
             "carries on business (Section 134(2) of the Trade Marks Act, 1999), as in CEAT's approved "
             "cease-and-desist notice. Change it if proceedings would be filed elsewhere.")
    if place and kind == "cnd" and tmf.get("tm") and place.lower() == str(reg_city(ro)).lower():
        j_ = T.block("cnd", "**TM s.134(2) jurisdiction")
        if j_ is None:
            T.record("cnd", "block **TM s.134(2) jurisdiction")
            j_ = ""
        j_ = T.fill(j_, dict(JURISDICTION_PLACE=place)) if j_ else _jurisdiction(place)
        if tmf.get("counterfeit"):
            j2 = T.block("cnd", "**TM criminal proceedings elsewhere") or ""
            j_ = (j_ + " " + T.fill(j2, {})).strip() if j2 else j_
        blocks.append(Block("p", text=_final(j_)))
    elif place and kind in ("recovery", "cnd"):
        blocks.append(Block("p", text=_final(_jurisdiction(place))))
    elif place and kind == "generic":
        # The notice already reserves the Company's rights twice (the legend
        # and the closing paragraph); a third reservation here was a tester
        # item (round five). The approved recovery and C&D samples keep theirs.
        blocks.append(Block("p", text=_final(_jurisdiction(place, opener=False))))
    elif place and kind in ("termination", "breach"):
        # Printed when the agreement or the inputs name the place (user's
        # decision, 23.12.2026), citing the agreement's clause when known.
        jc_ = str(case.get("jurisdiction_clause") or "")
        jm_ = (re.search(r"(?i)(?:clause\s+)?(\d+(?:\.\d+)*(?:\([a-z0-9]+\))?)", jc_)
               or re.search(r"(?i)\bclause\s+(\d+(?:\.\d+)*(?:\([a-z0-9]+\))?)", place_raw))
        # "exclusive" is said once, before "jurisdiction" (recheck)
        place_ = place
        excl_ = bool(re.search(r"(?i)\b(?:exclusive|sole)\b", jc_ + " " + place_raw))
        blocks.append(Block("p", text=_final(
            "Any legal proceedings arising out of or in connection with this notice shall be subject to the "
            + ("exclusive " if excl_ else "") + f"jurisdiction of the courts at {place_}"
            + (f", in terms of Clause {jm_.group(1)} of the Agreement" if jm_ else "") + ".")))
        what_ = {"termination": "termination notice", "breach": "breach notice"}[kind]
        note(f"The {what_} template has no jurisdiction paragraph. One is printed because "
             + (f"the agreement (Clause {jm_.group(1)}) names" if jm_ else "the inputs name")
             + f" the courts at {place_}. Remove it if legal does not want it.")
    elif place and kind == "s138":
        # Only the approved recovery and cease-and-desist notices carry a
        # jurisdiction paragraph; CEAT's approved cheque, breach and termination
        # notices end without one.
        what_ = "Section 138 notice"
        # "the template", not "CEAT's approved notice": the termination template
        # is still marked as having no CEAT sample, and the two notes sat side
        # by side contradicting each other (hosted e2e, 22.12.2026)
        note(f"A place of jurisdiction was given ({place}), but the {what_} template carries no "
             "jurisdiction paragraph, so none is printed. Add one by hand if legal wants it.")
    blocks.append(Block("sig", text=sig_block(case, kind)))
    encl = str(case.get("enclosures") or "").strip()
    encl = re.sub(r"(?i)^\s*encl(?:osures?)?\.?\s*:?\s*", "", encl)
    if annex and not re.search(r"(?i)schedule", encl):
        sch_e = annex[0].get("encl") or (f"Schedule (particulars of the {annex[0]['n']} "
                                         f"{annex[0].get('unit') or 'items'} referred to above)")
        encl = sch_e + ("; " + encl if encl else "")
    if encl:
        blocks.append(Block("p", text="Encl.: " + _final(encl)))
    for k_, a in enumerate(annex):
        if k_ and a.get("part"):
            blocks.append(Block("p", text=a["part"], bold=True))
            blocks.append(Block("table", head=a["head"], rows=a["rows"]))
            continue
        blocks.append(Block("subject", text="SCHEDULE", bold=True))
        who_ = str(case.get("firm_name") or case.get("noticee_name") or "").strip()
        code_ = "" if dealership_ended(kind, case) else str(case.get("dealer_code") or "").strip()
        blocks.append(Block("p", text=_final(
            "Particulars referred to in the notice dated " + fmt_date(case.get("notice_date"))
            + (f" to {who_}" if who_ else "") + (f" (Dealer Code {code_})" if code_ else "") + ".")))
        if a.get("part"):
            blocks.append(Block("p", text=a["part"], bold=True))
        blocks.append(Block("table", head=a["head"], rows=a["rows"]))
    dropped = dedupe_particulars(blocks)
    for d in dropped:
        note(d)
    for d in T.drift(kind) + T.drift("clause-library"):
        note(f"Template drift: the skill no longer contains the {d}, so the app's built-in copy was used. "
             "Sync the skill and the app before issuing.")
    _slips_pass(blocks)
    _name_case(blocks, case)
    _finish_pass(blocks, kind)
    return C.smart_quotes(C.slips(subject)), blocks


def _name_case(blocks: list, case: dict) -> None:
    """"M/s NILGIRI TYRE CENTRE" in the facts under "M/s Nilgiri Tyre Centre"
    in the address: one party, written two ways. A name the case holds in
    ordinary capitals is written that way throughout; one given only in
    capitals is left as given (hosted check, 24.12.2026)."""
    names = []
    for k in ("noticee_name", "firm_name", "client_name"):
        n = re.sub(r"(?i)^\s*m/s\.?\s+", "", str(case.get(k) or "")).strip()
        if len(n) > 5 and " " in n and "\n" not in n and n != n.upper():
            names.append((n.upper(), n))

    def run(t):
        for up, n in names:
            t = re.sub(r"(?<!\w)" + re.escape(up) + r"(?!\w)", lambda _m: n, t)
        return t

    if not names:
        return
    for b in blocks:
        if b.kind in ("sig", "addr", "stamp"):
            continue
        if b.text:
            new = run(b.text)
            b.text = type(b.text)(new) if new != b.text else b.text
        for i, it in enumerate(b.items):
            if isinstance(it, str):
                new = run(it)
                b.items[i] = type(it)(new) if new != it else it
            elif isinstance(it, tuple):
                extra = dict(it[1] or {})
                if extra.get("sub"):
                    extra["sub"] = [run(x) if isinstance(x, str) else x for x in extra["sub"]]
                b.items[i] = (run(it[0]), extra)


def _slips_pass(blocks: list) -> None:
    """compose.slips over every paragraph, list item and table cell, so a
    table no longer carries an ISO date the paragraphs above it do not."""
    def cells(rows_, head=None):
        money = {i for i, h in enumerate(head or []) if re.search(r"(?i)\bINR\b|amount|value|outstanding|interest\s*\(",
                                                                   str(h))}
        def one(i, c):
            if not isinstance(c, str):
                return c
            c = C.slips(c, table=True)
            # one number format: a bare "790500" in an amount column beside "2,84,000"
            if i in money and re.fullmatch(r"\d{4,}(?:\.\d{1,2})?", c.strip()):
                return fmt_amount(c.strip())
            return c
        return [[one(i, c) for i, c in enumerate(r)] for r in rows_]
    for b in blocks:
        if b.text:
            b.text = C.slips(b.text)
        if b.head:
            b.head = [C.slips(h, table=True) if isinstance(h, str) else h for h in b.head]
        if b.rows:
            b.rows = cells(b.rows, b.head)
        items = []
        for it in b.items:
            if isinstance(it, tuple):
                txt, extra = it
                extra = dict(extra or {})
                if extra.get("sub"):
                    extra["sub"] = [C.slips(x) for x in extra["sub"]]
                if extra.get("rows"):
                    extra["rows"] = cells(extra["rows"], extra.get("head"))
                items.append((C.slips(txt), extra))
            elif isinstance(it, str):
                items.append(C.slips(it))
            else:
                items.append(it)
        b.items = items


# Words that open a sentence and may be lowered when a list continues its lead
# ("to: (a) pay …"). A name or a defined term is never lowered.
_LOWERABLE = re.compile(
    r"^(?:The|This|That|These|Those|Under|On|In|By|As|At|For|From|With|Without|Upon|Despite|After|"
    r"Before|During|Since|Until|A|An|All|Any|Each|Every|No|Our|Your|Its|Their|There|If|Where|When|"
    r"Although|Pay|Hand|Render|Remove|Cease|Return|Submit|Deliver|Stop|Desist|Refrain|Confirm|"
    r"Furnish|Provide|Maintain|Settle|Withdraw|Destroy|Surrender|Disclose|Take|Make|Give|Issue|"
    r"Suspension|Extension|Non-application|Payment|Removal|Delivery|Refund|Latest|Movement|"
    r"Percentage|Excess|Notice|Base)\b(?!\s+(?:Limited|Act)\b)")


def _list_case(subs: list) -> list:
    """Sub-items start alike: the testers found (a) in lower case under
    (b)–(i) in capitals, and the reverse. The majority sets the case; a word
    that is a name or a defined term is never lowered."""
    firsts = [re.match(r"\s*([A-Za-z\u201c\u2018])", x) for x in subs]
    letters = [m.group(1) for m in firsts if m and m.group(1).isalpha()]
    if len(letters) < 2:
        return subs
    upper = sum(1 for c in letters if c.isupper())
    lower = len(letters) - upper
    if upper == lower:
        return subs
    out = []
    for x in subs:
        if upper > lower and re.match(r"\s*[a-z]", x):
            x = re.sub(r"^(\s*)([a-z])", lambda m: m.group(1) + m.group(2).upper(), x, count=1)
        elif lower > upper and _LOWERABLE.match(x.lstrip()):
            x = re.sub(r"^(\s*)([A-Z])", lambda m: m.group(1) + m.group(2).lower(), x, count=1)
        out.append(x)
    return out


def _run_in(lead: str, item: str) -> str | None:
    """A lettered list of one: the item joins its lead sentence. "the Company
    records the following: (a) suspension of …" read as an unfinished list."""
    item = C.strip_end(item.strip())
    # "records suspension of …" wants its article
    if re.match(r"(?i)(?:non-)?[a-z]+(?:ion|ment|ance|ence|al)\s+of\b", item):
        item = "the " + C.lower_first(item)
    m = re.search(r"(?i)\b(?:records|seeks|requires|claims|states)\s+the\s+following\s*:\s*$", lead)
    if m:
        return lead[:m.end()].rsplit(" the following", 1)[0].rstrip(": ") + " " + C.lower_first(item) + "."
    if re.search(r"(?i)\bto\s*:\s*$", lead):
        return re.sub(r"\s*:\s*$", "", lead) + " " + C.lower_first(item) + "."
    return None


_REF_TOK = re.compile("\u2063ref=([^\u2063]+)\u2063")


def _ref(key: str) -> str:
    """A reference to the numbered paragraph containing `key`, resolved once
    the paragraphs are numbered (layout can split or merge them)."""
    return f"\u2063ref={key}\u2063"


def _resolve_refs(blocks: list) -> None:
    paras = []
    for b in blocks:
        if b.kind == "ol":
            for i, it in enumerate(b.items, 1):
                paras.append((i, it[0] if isinstance(it, tuple) else it))

    def sub(text):
        def one(m):
            for n, ptxt in paras:
                if isinstance(ptxt, str) and m.group(1) in ptxt and m.group(0) not in ptxt:
                    return str(n)
            return "\u2063above\u2063"
        out = _REF_TOK.sub(one, text)
        return re.sub(r"\s+in\s+paragraph\s+\u2063above\u2063|\s*\u2063above\u2063", " above", out)
    for b in blocks:
        if b.text:
            b.text = sub(b.text)
        b.items = [(sub(it[0]), it[1]) if isinstance(it, tuple) and isinstance(it[0], str)
                   else sub(it) if isinstance(it, str) else it for it in b.items]


def _define_products(blocks: list, kind: str) -> None:
    """"engaged in the business of purchase and sale of the Products" with no
    Products defined: paragraph 1 defines them, as CEAT's approved breach
    notice does (“Products”)."""
    if kind in ("consumer", "s138", "recovery", "price"):
        return
    texts = []
    for b in blocks:
        texts.append(b.text or "")
        for it in b.items:
            texts.append(it[0] if isinstance(it, tuple) else str(it))
            if isinstance(it, tuple) and isinstance(it[1], dict):
                texts += [str(x) for x in it[1].get("sub") or []]
    allt = " ".join(texts)
    if "the Products" not in allt or re.search(r"[“\"]the Products[”\"]", allt):
        return
    for b in blocks:
        if b.kind != "ol":
            continue
        for j, it in enumerate(b.items):
            txt = it[0] if isinstance(it, tuple) else it
            if isinstance(txt, str) and re.search(r"Tyres, Tubes and Flaps\.$", txt.strip()):
                new_ = re.sub(r"Tyres, Tubes and Flaps\.$", "Tyres, Tubes and Flaps (“the Products”).", txt.strip())
                b.items[j] = (new_, it[1]) if isinstance(it, tuple) else new_
                return
        return


def _finish_pass(blocks: list, kind: str) -> None:
    """compose.finish over every paragraph and list item, then list hygiene.
    Table cells, the address, the date stamp and the signature are left alone
    except for the quotation marks."""
    _resolve_refs(blocks)
    _define_products(blocks, kind)
    for b in blocks:
        if b.kind in ("sig", "addr", "stamp", "subject", "re"):
            if b.text:
                b.text = C.smart_quotes(b.text)
                if b.kind == "addr":
                    b.text = C.pin_dash(b.text)        # "Ludhiana 141003" (round five)
                if b.kind == "subject":
                    b.text = C.trade_mark(b.text)
            continue
        if b.text:
            b.text = C.finish(b.text, kind)
        if b.rows:
            b.rows = [[C.smart_quotes(c) if isinstance(c, str) else c for c in r] for r in b.rows]
        if b.head:
            b.head = [C.smart_quotes(h) if isinstance(h, str) else h for h in b.head]
        items = []
        for it in b.items:
            if isinstance(it, tuple):
                txt, extra = it
                extra = dict(extra or {})
                txt = C.finish(txt, kind)
                if extra.get("sub"):
                    subs = _list_case([C.finish(x, kind) for x in extra["sub"]])
                    one = _run_in(txt, subs[0]) if len(subs) == 1 else None
                    if one:
                        items.append(one)
                        continue
                    extra["sub"] = subs
                if extra.get("rows"):
                    extra["rows"] = [[C.smart_quotes(c) if isinstance(c, str) else c for c in r]
                                     for r in extra["rows"]]
                items.append((txt, extra))
            elif isinstance(it, str):
                items.append(C.finish(it, kind))
            else:
                items.append(it)
        if b.kind == "list":
            items = _list_case(items)
        b.items = items


# --------------------------------------------------------------------------
# One set of particulars, stated once
#
# The same invoices used to reach the page twice: spelled out in the facts
# paragraph, and again in the Schedule immediately below it. On a cheque notice
# the invoice appeared in the opening recital, in the invoice table, and a third
# time in the part-discharge paragraph. Nothing was wrong in any one of them,
# which is why it survived so long — but a reader comparing three statements of
# the same figure is being invited to find a discrepancy, and CEAT asked for it
# to stop.
# --------------------------------------------------------------------------
# A document reference carries a digit. Without that, "credited" and "Thousand"
# counted as references and every comparison below silently failed.
_TBL_REF = re.compile(r"(?=[A-Za-z0-9/._-]*\d)[A-Za-z0-9][A-Za-z0-9/._-]{4,}")


def _ref_tokens(s: str) -> set:
    """Every document reference in a string: 'CEAT/CH/2026/0298', '004521'."""
    out = set()
    for m in _TBL_REF.finditer(str(s or "")):
        tok = m.group(0).rstrip(".,;").upper()
        if re.fullmatch(r"[\d,./-]+", tok):
            continue                       # a date, a pincode or a bare figure
        if len(tok) >= 5:
            out.add(tok)
    return out


def _refs_in(value) -> set:
    """Document references inside a table: invoice numbers, cheque numbers."""
    out = set()
    if isinstance(value, (list, tuple)):
        for v in value:
            out |= _refs_in(v)
    elif isinstance(value, dict):
        for k, v in value.items():
            if k != "head":
                out |= _refs_in(v)
    elif value is not None:
        s = str(value).strip()
        if s and s.lower() not in ("total", "—", "-"):
            out |= _ref_tokens(s)
    return out


def _tables_of(blocks: list) -> list[tuple]:
    """Every table in the document as (where it is, how to reach it, the table,
    what to call it in a cross-reference)."""
    found = []
    for bi, b in enumerate(blocks):
        if b.kind == "table":
            lead = blocks[bi - 1].text if bi and blocks[bi - 1].kind == "p" else ""
            found.append((bi, None, dict(head=b.head, rows=b.rows), _name_of(lead)))
        elif b.kind == "ol":
            for ii, it in enumerate(b.items):
                if isinstance(it, tuple) and isinstance(it[1], dict) and it[1].get("rows"):
                    found.append((bi, ii, it[1], _name_of(it[0])))
    return found


_INTRO_RX = re.compile(
    r"(?:particulars|as\s+follows|the\s+following|set\s+out\s+(?:below|in\s+the)|"
    r"statement\s+of\s+account|schedule|annexure|are\s+as\s+under)", re.I)


def _is_table_intro(text: str) -> bool:
    """A sentence whose whole job is to introduce the table under it.

    A colon promises something, so once the table it introduced has gone the
    sentence has to go with it. A notice reading "the particulars are set out
    below:" and then showing nothing is worse than the repeat this was meant to
    cure. `_INTRO_RX` is kept as a second signal for the clearest cases.
    """
    t = str(text or "").strip()
    return t.endswith(":") or bool(_INTRO_RX.search(t) and t.endswith(("below.", "under.")))


def _name_of(lead: str) -> str:
    """How the notice itself refers to the table, so a cross-reference matches.
    A notice that calls it the Statement of Account must not be pointed at a
    "Schedule" that appears nowhere in it."""
    t = str(lead or "")
    for word, phrase in (("Schedule", "the Schedule below"),
                         ("Statement of Account", "the Statement of Account below"),
                         ("Annexure", "the Annexure below")):
        if re.search(word, t, re.I):
            return phrase
    return "the table below"


def dedupe_particulars(blocks: list) -> list[str]:
    """Drop a table whose particulars an earlier table already carries, and
    reduce a paragraph that merely re-lists them to a cross-reference.

    Returns a note for anything it changed, so the change is visible in Review
    notes rather than silent.
    """
    notes: list[str] = []

    # --- 1. two tables of the same references -------------------------------
    # The typed table wins over one derived from prose; otherwise the first.
    tables = _tables_of(blocks)
    groups: list[list] = []
    for entry in tables:
        if entry[2].get("keep"):
            continue                   # a working (interest) built on the particulars, not a repeat
        refs = _refs_in(entry[2].get("rows"))
        if not refs:
            continue
        for g in groups:
            if refs <= g[0] or g[0] <= refs:
                g[0] |= refs
                g[1].append(entry)
                break
        else:
            groups.append([set(refs), [entry]])

    drop: list[tuple] = []
    for refs, members in groups:
        if len(members) < 2:
            continue
        typed = [m for m in members if m[2].get("src") != "derived"]
        keep = (typed or members)[0]
        for m in members:
            if m is not keep:
                drop.append((m[0], m[1]))
        notes.append("The same particulars were set out in two tables; one was removed. "
                     f"They are now stated once, in {keep[3]}.")

    for bi, ii in sorted(drop, reverse=True):
        if ii is None:
            lead = bi - 1 if bi and blocks[bi - 1].kind == "p" else None
            blocks.pop(bi)
            if lead is not None and _is_table_intro(blocks[lead].text):
                blocks.pop(lead)
        else:
            it = blocks[bi].items[ii]
            if _is_table_intro(it[0]):
                blocks[bi].items.pop(ii)          # a pointer to a table that has gone
            else:
                blocks[bi].items[ii] = C.strip_end(it[0]).rstrip(":") + "."

    # --- 2. prose that re-lists what the table below it shows ---------------
    where_of: dict = {}
    for _bi, _ii, tbl, where in _tables_of(blocks):
        for ref in _refs_in(tbl.get("rows")):
            where_of.setdefault(ref, where)
    if not where_of:
        return notes

    def trim(text: str) -> str:
        out, changed = [], False
        for s in C.sentences(str(text)):
            refs = _ref_tokens(s)
            hit = {r for r in refs if r in where_of}
            # Only a sentence that enumerates two or more of the very references
            # the table lists, and nothing the table does not cover. Anything
            # looser would be rewriting the notice rather than de-duplicating it.
            if len(hit) >= 2 and hit == refs:
                where = where_of[sorted(hit)[0]]
                out.append(C.cross_reference(s, where))
                changed = True
            else:
                out.append(s)
        return " ".join(out) if changed else str(text)

    for b in blocks:
        if b.kind == "p" and b.text:
            new = trim(b.text)
            if new != b.text:
                b.text = new
                notes.append("A paragraph restated the invoices the Schedule already lists; it now "
                             "refers to the Schedule instead. The particulars are stated once.")
        elif b.kind == "ol":
            for ii, it in enumerate(b.items):
                if isinstance(it, tuple):
                    continue                       # the sentence that introduces a table
                new = trim(it)
                if new != it:
                    b.items[ii] = new
                    notes.append("A paragraph restated the invoices the Schedule already lists; it now "
                                 "refers to the Schedule instead. The particulars are stated once.")
    return list(dict.fromkeys(notes))


def block_blanks(blocks: list[Block]) -> list[str]:
    """Every [● …] in the document, read from the blocks themselves.

    Reading the rendered text instead meant that anything which failed to
    render — a table block, a cell — took its missing-field markers with it,
    and the download unlocked on a notice that was missing a cheque date.
    """
    found: list[str] = []

    def scan(value):
        if value is None:
            return
        if isinstance(value, (list, tuple)):
            for v in value:
                scan(v)
        elif isinstance(value, dict):
            for v in value.values():
                scan(v)
        else:
            found.extend(C.blanks(str(value)))

    def empty_cells(head, rows_):
        head = [str(h).strip() for h in (head or [])]
        for i, row in enumerate(rows_ or [], start=1):
            if any(re.fullmatch(r"(?:grand\s+)?total|sum", str(c).strip(), re.I) for c in row) or \
                    re.match(r"(?i)^(?:less:|add:|affected by the event|balance\b)", str(row[0] if row else "")):
                continue                       # a total (or reconciling) row is mostly empty by design
            for col, cell in enumerate(row):
                if str(cell).strip() == "":
                    found.append(f"{head[col] if col < len(head) else f'column {col + 1}'} (row {i})")

    for b in blocks:
        scan(b.text)
        scan(b.items)
        scan(b.head)
        scan(b.rows)
        if b.kind == "table":
            empty_cells(b.head, b.rows)
        elif b.kind == "ol":
            for it in b.items:
                if isinstance(it, tuple) and isinstance(it[1], dict) and it[1].get("rows"):
                    empty_cells(it[1].get("head"), it[1]["rows"])
    return list(dict.fromkeys(found))


def blanks(kind: str, case: dict) -> list[str]:
    """Every [● …] still in the notice. None may reach an issued .docx."""
    _, blocks = build(kind, case)
    return block_blanks(blocks)


# --------------------------------------------------------------------------
# in-page edits
# --------------------------------------------------------------------------
def _apply_edits(blocks: list, edits: dict | None) -> list:
    """Overlay the user's in-page edits onto freshly built blocks.

    build() is re-run on every render, so edits cannot live in the blocks
    themselves. They are held separately, keyed by position, and laid over the
    top — a later change to a field still regenerates everything the user has
    not personally touched. Tables are never editable here: their figures are
    what the validator reconciles.
    """
    if not edits:
        return blocks
    for i, b in enumerate(blocks):
        if b.kind == "ol":
            items = []
            for j, it in enumerate(b.items):
                key = f"b{i}.{j}"
                if isinstance(it, tuple):          # paragraph + its table or points
                    tbl = it[1]
                    if isinstance(tbl, dict) and tbl.get("sub"):
                        tbl = dict(tbl, sub=[edits.get(f"{key}.{k}", x) for k, x in enumerate(tbl["sub"])])
                    items.append((edits.get(key, it[0]), tbl))
                else:
                    items.append(edits.get(key, it))
            b.items = items
        elif b.kind == "list":
            b.items = [edits.get(f"b{i}.{j}", x) for j, x in enumerate(b.items)]
        elif b.kind != "table":
            b.text = edits.get(f"b{i}", b.text)
    return blocks


def editable(kind: str, case: dict) -> list[dict]:
    """Every piece of the notice a person may edit on the page (tables excluded)."""
    _subject, blocks = build(kind, case)
    out = []
    names = {"addr": "Addressee block", "subject": "Subject line",
             "sig": "Signature block", "re": "Reference line"}
    for i, b in enumerate(blocks):
        if b.kind == "ol":
            for j, it in enumerate(b.items):
                txt = it[0] if isinstance(it, tuple) else it
                sub = it[1].get("sub") if isinstance(it, tuple) and isinstance(it[1], dict) else None
                out.append({"id": f"b{i}.{j}", "label": f"Paragraph {j + 1}", "text": str(txt),
                            "note": ("has a table beneath it" if isinstance(it, tuple) and not sub else "")})
                for k, x in enumerate(sub or []):
                    out.append({"id": f"b{i}.{j}.{k}", "label": f"Paragraph {j + 1}({chr(97 + k)})",
                                "text": str(x), "note": ""})
        elif b.kind == "list":
            for j, x in enumerate(b.items):
                out.append({"id": f"b{i}.{j}", "label": f"Point ({chr(97 + j)})", "text": str(x), "note": ""})
        elif b.kind == "table":
            continue
        elif str(b.text).strip():
            label_ = names.get(b.kind)
            if not label_:
                first = str(b.text).strip().split("\n")[0]
                low = first.lower()
                if "without prejudice" in low and len(first) < 30:
                    label_ = "Without-prejudice line"
                elif b.kind == "stamp":
                    label_ = "Mode of sending"
                elif re.fullmatch(r"(?:Date:\s*)?[\d./-]{6,12}", first):
                    label_ = "Date of the notice"
                elif len(first) < 40:
                    label_ = f"Line — “{first[:30]}”"
                else:
                    label_ = "Text"
            out.append({"id": f"b{i}", "label": label_, "text": str(b.text), "note": ""})
    return out


SPECIMEN_BANNER = ("FILL-IN SPECIMEN — NOT FOR ISSUE. Details still to be completed are "
                   "marked [● …]. Fill them and draft again before this notice is signed or sent.")


# --------------------------------------------------------------------------
def to_text(kind: str, case: dict, edits: dict | None = None,
            specimen: bool = False) -> str:
    lh = head_for(case)
    subject, blocks = build(kind, case)
    blocks = _apply_edits(blocks, edits)
    out = ([SPECIMEN_BANNER, ""] if specimen else []) + [lh["name"], lh["address"], lh["meta"], ""]
    for b in blocks:
        if b.kind == "ol":
            for i, it in enumerate(b.items, 1):
                if isinstance(it, tuple):
                    out.append(f"{i}. {it[0]}")
                    t = it[1]
                    if t.get("sub"):
                        for j, sub in enumerate(t["sub"]):
                            out.append(f"   ({chr(97 + j)}) {sub}")
                    else:
                        out.append("   " + " | ".join(t["head"]))
                        for r in t["rows"]:
                            out.append("   " + " | ".join(str(c) for c in r))
                else:
                    out.append(f"{i}. {it}")
                out.append("")
        elif b.kind == "list":
            for j, it in enumerate(b.items):
                out.append(f"   ({chr(97 + j)}) {it}")
            out.append("")
        elif b.kind == "table":
            out.append("   " + " | ".join(b.head))
            for r in b.rows:
                out.append("   " + " | ".join(str(c) for c in r))
            out.append("")
        else:
            out.append(b.text)
            out.append("")
    return "\n".join(out).strip() + "\n"


def _empty_body(doc) -> None:
    """Clear a template's body, keeping its headers, footers, styles and margins.

    CEAT's letterhead template carries the artwork in the page header; whatever
    placeholder text sits in the body is theirs to show the layout, not part of
    a notice, and it must not be issued inside one.
    """
    body = doc.element.body
    for child in list(body.iterchildren()):
        if child.tag.endswith("}sectPr"):          # the page setup must survive
            continue
        body.remove(child)


def _field(paragraph, instr: str, size=8, cached: str = ""):
    """A Word field, so the page number is live rather than typed.

    Word and LibreOffice work the number out as they lay the page. A viewer
    that does not (a browser or mail preview) shows the stored result, and
    without one the testers saw "Page of" with no numbers; `cached` is that
    stored result."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt
    run = paragraph.add_run()
    run.font.size = Pt(size)

    def fld(kind_):
        e = OxmlElement("w:fldChar")
        e.set(qn("w:fldCharType"), kind_)
        return e
    txt = OxmlElement("w:instrText")
    txt.set(qn("xml:space"), "preserve")
    txt.text = f" {instr} "
    run._r.append(fld("begin"))
    run._r.append(txt)
    run._r.append(fld("separate"))
    shown = OxmlElement("w:t")
    shown.text = cached or "1"
    run._r.append(shown)
    run._r.append(fld("end"))
    return shown


def _page_furniture(doc, lh: dict, art: dict, subject: str):
    """The letterhead at the top of page 1 and one footer on every page.

    October's builder put the letterhead in a first-page header and a running
    head ("CEAT Limited — <subject>") on the pages after it. Word shows those
    one at a time, but viewers that ignore "different first page" show both:
    the testers saw a second title line above the date, cut off mid-word, and
    "Page of" printed twice. The letterhead is now the first lines of the
    body, there is no running head, and there is a single footer, so every
    viewer shows the same page. Returns the NUMPAGES result for to_docx to
    fill in once the length is known.
    """
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt, RGBColor, Cm
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    def line(container, text, *, size=9, bold=False, grey=False, border=False, after=1,
             rule_color="000000", rule_space=6):
        p = container.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_after = Pt(after)
        p.paragraph_format.space_before = Pt(0)
        for i, part in enumerate(str(text).split("\n")):
            r = p.add_run(part)
            r.bold = bold
            r.font.size = Pt(size)
            if grey:
                r.font.color.rgb = RGBColor(0x70, 0x70, 0x70)
            if i < len(str(text).split("\n")) - 1:
                r.add_break()
        if border:
            pPr = p._p.get_or_add_pPr()
            bdr = OxmlElement("w:pBdr")
            bot = OxmlElement("w:bottom")
            bot.set(qn("w:val"), "single")
            bot.set(qn("w:sz"), "12")                 # eighths of a point: 1.5 pt
            bot.set(qn("w:space"), str(rule_space))   # points between text and line
            bot.set(qn("w:color"), rule_color)
            bdr.append(bot)
            # Schema order: pBdr comes before shd, tabs, spacing, ind and jc. Word
            # reports a file with it after jc as damaged.
            pPr.insert_element_before(
                bdr, "w:shd", "w:tabs", "w:suppressAutoHyphens", "w:kinsoku", "w:wordWrap",
                "w:overflowPunct", "w:topLinePunct", "w:autoSpaceDE", "w:autoSpaceDN", "w:bidi",
                "w:adjustRightInd", "w:snapToGrid", "w:spacing", "w:ind", "w:contextualSpacing",
                "w:mirrorIndents", "w:suppressOverlap", "w:jc", "w:textDirection", "w:textAlignment",
                "w:textboxTightWrap", "w:outlineLvl", "w:divId", "w:cnfStyle", "w:rPr", "w:sectPr",
                "w:pPrChange")
        return p

    section = doc.sections[0]
    section.different_first_page_header_footer = False
    for part in (section.header, section.footer):
        for p in list(part.paragraphs):           # a fresh document gives one empty one
            p._p.getparent().remove(p._p)
    section.header.add_paragraph()                # Word wants one, even if empty

    # --- page 1: the letterhead, as the first lines of the body -------------
    drawn = False
    if art.get("logo"):
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_after = Pt(6)
        try:
            p.add_run().add_picture(str(art["logo"]),
                                    width=Cm(float(art.get("logo_width_cm") or 16.0)))
            drawn = True
        except Exception:
            # Unreadable artwork must never cost the notice its letterhead.
            p._p.getparent().remove(p._p)
    if not drawn:
        line(doc, lh["name"], size=15, bold=True, after=2)
        line(doc, lh["address"], size=9)
        # The approved notice puts www.ceat.com on a line of its own, with a
        # solid black rule under it across the text width: a bottom paragraph
        # border, single, 1.5 pt, 6 pt below the text. (An earlier round took
        # out a brass-coloured rule; the testers asked for the black one back.)
        meta, www = split_www(lh["meta"])
        if www:
            if meta:
                line(doc, meta, size=8, after=0)
            line(doc, www, size=8, border=True, after=10)
        else:
            line(doc, meta, size=8, border=True, after=10)

    # --- every page: the footer -------------------------------------------
    # Only the page number, and CEAT's own footer line if house-style.md has
    # one. The running "CEAT Limited — <subject>" title is gone: CEAT's own
    # notices carry none, and a long subject was cut short in it.
    foot = section.footer
    if art.get("footer"):
        line(foot, art["footer"], size=7, grey=True, after=2)
    p = foot.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_after = Pt(0)
    r = p.add_run("Page ")
    r.font.size = Pt(8)
    r.font.color.rgb = RGBColor(0x70, 0x70, 0x70)
    _field(p, "PAGE", cached="1")
    r = p.add_run(" of ")
    r.font.size = Pt(8)
    r.font.color.rgb = RGBColor(0x70, 0x70, 0x70)
    return _field(p, "NUMPAGES", cached="1")


HOUSE_FONT = "Times New Roman"


def split_www(meta: str) -> tuple[str, str]:
    """("Tel … | CIN …", "www.ceat.com"): the website comes off the contact line
    to sit on its own line, with the rule under it."""
    parts = [x.strip() for x in re.split(r"\s*\|\s*", str(meta or "")) if x.strip()]
    www = next((x for x in parts if re.match(r"(?i)^(?:https?://)?www\.", x)), "")
    rest = [x for x in parts if x != www]
    return "   |   ".join(rest), www


def _set_default_font(doc, name: str, size_pt: float) -> None:
    """The document defaults (docDefaults/rPrDefault) name the font and size, so
    nothing in the file falls back to the reader's own default."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    styles = doc.styles.element
    dd = styles.find(qn("w:docDefaults"))
    if dd is None:
        dd = OxmlElement("w:docDefaults")
        styles.insert(0, dd)
    rpd = dd.find(qn("w:rPrDefault"))
    if rpd is None:
        rpd = OxmlElement("w:rPrDefault")
        dd.insert(0, rpd)
    rpr = rpd.find(qn("w:rPr"))
    if rpr is None:
        rpr = OxmlElement("w:rPr")
        rpd.append(rpr)
    rf = rpr.find(qn("w:rFonts"))
    if rf is None:
        rf = OxmlElement("w:rFonts")
        rpr.insert(0, rf)
    for a in ("w:asciiTheme", "w:hAnsiTheme", "w:cstheme", "w:eastAsiaTheme"):
        if rf.get(qn(a)) is not None:
            del rf.attrib[qn(a)]
    for a in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        rf.set(qn(a), name)
    for tag in ("w:sz", "w:szCs"):
        el = rpr.find(qn(tag))
        if el is None:
            el = OxmlElement(tag)
            rpr.append(el)
        el.set(qn("w:val"), str(int(size_pt * 2)))


def _estimate_pages(doc) -> int:
    """Roughly how many pages the notice runs to: about 86 characters a line
    and 43 lines a page (11 pt Times New Roman, 1.35 spacing, the house margins),
    tables by row. Fitted to LibreOffice's page count for every type's test
    notice; Word and LibreOffice replace it with the real count anyway."""
    import math
    lines = 0.0
    for p in doc.paragraphs:
        t = p.text or ""
        lines += max(1, math.ceil(len(t) / 86)) + 0.4
    for t in doc.tables:
        lines += 1.6 * len(t.rows) + 1
    return max(1, math.ceil(lines / 43))


def to_docx(kind: str, case: dict, edits: dict | None = None,
            specimen: bool = False) -> bytes:
    """The notice as a .docx. `specimen=True` (only on explicit request) marks
    the document itself as a fill-in specimen, as the skill's Step 5a requires
    when blanks are left in."""
    import docx
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt, RGBColor, Cm, Inches
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement

    lh = head_for(case)
    art = SK.letterhead_assets()
    subject, blocks = build(kind, case)
    blocks = _apply_edits(blocks, edits)

    if art.get("template"):
        # CEAT's own Word template: the notice is generated inside it, so the
        # header, footer, margins and fonts are theirs and not an imitation.
        doc = docx.Document(str(art["template"]))
        _empty_body(doc)
    else:
        doc = docx.Document()

    for s in doc.sections:
        if not art.get("template"):
            s.top_margin = s.bottom_margin = Cm(2)
            s.left_margin = s.right_margin = Cm(2)

    if not art.get("template"):
        # Inside CEAT's own template the fonts are theirs; do not overwrite them.
        # Times New Roman, as in CEAT's approved notices. Set in the document
        # defaults as well as the Normal style: the testers opened a file whose
        # defaults named no font, and it showed in whatever the reader had.
        _set_default_font(doc, HOUSE_FONT, 11)
        style = doc.styles["Normal"]
        style.font.name = HOUSE_FONT
        style.font.size = Pt(11)
        rf = style.element.rPr.rFonts
        for a in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
            rf.set(qn(a), HOUSE_FONT)

    def _grid(doc_, head, rows_):
        t = doc_.add_table(rows=1, cols=len(head))
        t.style = "Table Grid"
        for c, h in zip(t.rows[0].cells, head):
            run = c.paragraphs[0].add_run(str(h))
            run.bold = True
            run.font.size = Pt(9)
        for row in rows_:
            cells = t.add_row().cells
            for c, v in zip(cells, row):
                r = c.paragraphs[0].add_run(str(v))
                r.font.size = Pt(9)
        if len(t.rows) <= 15:
            # a short table stays on one page: a Total row left alone at the top
            # of the next page (the round-four Schedule) reads as a stray line
            for tr in t.rows[:-1]:
                for c in tr.cells:
                    for cp in c.paragraphs:
                        cp.paragraph_format.keep_with_next = True
        for tr in t.rows:
            trPr = tr._tr.get_or_add_trPr()
            cs = OxmlElement("w:cantSplit")
            trPr.append(cs)
        doc_.add_paragraph().paragraph_format.space_after = Pt(4)

    def para(text, *, size=11, bold=False, underline=False, align=None,
             space_after=8, pre=False):
        p = doc.add_paragraph()
        if align:
            p.alignment = align
        pf = p.paragraph_format
        pf.space_after = Pt(space_after)
        pf.line_spacing = 1.35
        for i, line in enumerate(str(text).split("\n")):
            r = p.add_run(("" if i == 0 else "") + line)
            r.bold = bold
            r.underline = underline
            r.font.size = Pt(size)
            if i < len(str(text).split("\n")) - 1:
                r.add_break()
        return p

    def bottom_border(p, color="9C7A3C", sz=12):
        pPr = p._p.get_or_add_pPr()
        bdr = OxmlElement("w:pBdr")
        bot = OxmlElement("w:bottom")
        bot.set(qn("w:val"), "single"); bot.set(qn("w:sz"), str(sz))
        bot.set(qn("w:space"), "4"); bot.set(qn("w:color"), color)
        bdr.append(bot); pPr.append(bdr)

    if specimen:
        sp = para(SPECIMEN_BANNER,
                  size=10, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER, space_after=10)
        for r in sp.runs:
            r.font.color.rgb = RGBColor(0xB0, 0x1E, 0x1E)

    # ---- letterhead ------------------------------------------------------
    # Three sources, in order: CEAT's Word template (already applied above and
    # carrying its own header), their header artwork, or the text block in
    # house-style.md, as the first lines of the body (see _page_furniture).
    numpages = None
    if not art.get("template"):
        numpages = _page_furniture(doc, lh, art, subject)

    for b in blocks:
        if b.kind == "ol":
            for i, it in enumerate(b.items, 1):
                text, tbl = (it if isinstance(it, tuple) else (it, None))
                p = doc.add_paragraph(style="List Number")
                p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
                p.paragraph_format.space_after = Pt(7)
                p.paragraph_format.line_spacing = 1.35
                p.add_run(str(text))
                if tbl and tbl.get("sub"):
                    for j, sub in enumerate(tbl["sub"]):
                        sp = doc.add_paragraph()
                        sp.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
                        sp.paragraph_format.left_indent = Inches(0.6)
                        sp.paragraph_format.space_after = Pt(5)
                        sp.paragraph_format.line_spacing = 1.35
                        sp.add_run(f"({chr(97 + j)})\t{sub}")
                elif tbl:
                    _grid(doc, tbl["head"], tbl["rows"])
        elif b.kind == "table":
            _grid(doc, b.head, b.rows)
        elif b.kind == "list":
            for j, it in enumerate(b.items):
                lp = doc.add_paragraph()
                lp.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
                lp.paragraph_format.left_indent = Inches(0.4)
                lp.paragraph_format.space_after = Pt(5)
                lp.paragraph_format.line_spacing = 1.35
                lp.add_run(f"({chr(97 + j)})\t{it}")
        elif b.kind in ("stamp", "subject"):
            para(b.text, bold=True, underline=b.underline, size=11, space_after=4)
        elif b.kind in ("addr", "sig"):
            para(b.text, space_after=14)
        else:
            p_ = para(b.text, align=WD_ALIGN_PARAGRAPH.JUSTIFY, bold=b.bold)
            if b.bold:
                # a caption ("Part A – Equipment") stays with the table under it
                p_.paragraph_format.keep_with_next = True

    if numpages is not None:
        # Word and LibreOffice count the pages themselves; this is only what a
        # viewer that does not count is shown instead of a blank.
        numpages.text = str(_estimate_pages(doc))
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def filename(kind: str, case: dict, specimen: bool = False) -> str:
    import re
    key = {"s138": "Section138_Notice", "recovery": "Recovery_Notice",
           "consumer": "Consumer_Notice_Reply", "breach": "Breach_Notice",
           "termination": "Termination_Notice", "renewal": "Renewal_Notice",
           "fm": "Force_Majeure_Notice", "price": "Price_Revision_Notice",
           "cnd": "Cease_and_Desist_Notice", "generic": "Notice"}.get(kind, "Notice")
    if kind == "generic":
        # The file is named after what the drafter called it, so a folder of
        # these is not a row of files all called CEAT_Notice_<party>.
        t = re.sub(r"[^A-Za-z0-9]+", "_", str(case.get("gen_title") or "")).strip("_")
        if len(t) > 40:
            # cut at a word, and not after "and"/"of": "…Equipment_and__Mr_R…"
            # (hosted e2e, 22.12.2026)
            t = t[:41].rsplit("_", 1)[0]
            t = re.sub(r"(?i)(?:_(?:and|or|of|for|the|to|in|on|by|with|a|an))+$", "", t)
        key = t.strip("_") or "Notice"
    if kind in ("recovery", "breach", "termination") and (
            str(case.get("discount_pct") or "").strip() or str(case.get("discount_amt") or "").strip()):
        # the copy with a settlement offer is told apart from the plain one
        key += "_Settlement_Offer"
    party = case.get("client_name") if kind == "consumer" else case.get("noticee_name")
    party = re.sub(r"[^A-Za-z0-9]+", "_", str(party or "Party")).strip("_")[:40] or "Party"
    d = case.get("reply_date") if kind == "consumer" else case.get("notice_date")
    from .words import parse_date
    dt = parse_date(d) or __import__("datetime").date.today()
    return f"CEAT_{key}_{party}_{dt:%Y%m%d}{'_FILL-IN' if specimen else ''}.docx"
