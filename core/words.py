"""Indian-format numbers, dates and amounts-in-words.

House style requires every amount in figures AND words, dates as DD.MM.YYYY,
and grouping in the Indian system (lakh, crore).
"""
from __future__ import annotations
import re
from decimal import Decimal, ROUND_HALF_UP
from datetime import date, datetime

ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten",
        "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen",
        "Eighteen", "Nineteen"]
TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]


def _u100(n: int) -> str:
    return ONES[n] if n < 20 else (TENS[n // 10] + (" " + ONES[n % 10] if n % 10 else ""))


def _u1000(n: int) -> str:
    h, r = divmod(n, 100)
    out = (ONES[h] + " Hundred" if h else "")
    if r:
        out += (" " if out else "") + _u100(r)
    return out


def _indian(n: int) -> str:
    """Any whole number of rupees, in the Indian system.

    The crore component is unbounded, but it used to be rendered by _u1000,
    which only reaches 999: 1,000 crore came out as "Ten Hundred Crore" and
    2,000 crore raised IndexError and killed the notice. Rendering the crore
    count with this same function instead — "One Thousand Crore" — removes the
    ceiling, because the count is itself just a number in the same system.
    """
    if n <= 0:
        return ""
    parts: list[str] = []
    crore, rest = divmod(n, 10_000_000)
    lakh, rest = divmod(rest, 100_000)
    thou, rest = divmod(rest, 1_000)
    if crore:
        parts.append(_indian(crore) + " Crore")
    if lakh:
        parts.append(_u1000(lakh) + " Lakh")
    if thou:
        parts.append(_u1000(thou) + " Thousand")
    if rest:
        parts.append(_u1000(rest))
    return " ".join(p for p in parts if p).strip()


def to_words(value) -> str:
    """7,50,400 -> 'Rupees Seven Lakh Fifty Thousand Four Hundred Only'"""
    n = to_float(value)
    if n is None:
        return ""
    # Round to paise FIRST. Taking int(n) and then rounding the remainder gave
    # paise = 100 for any amount at or above x.995 — _u100(100) then raised
    # IndexError and killed the notice. Money is rounded up to the rupee here,
    # exactly as fmt_amount does, so figures and words can never disagree.
    neg = n < 0
    cents = int(Decimal(str(abs(n))).quantize(Decimal("1"), rounding=ROUND_HALF_UP)) \
        if abs(n) >= 1e15 else int(Decimal(str(abs(n))).scaleb(2).quantize(Decimal("1"),
                                                                          rounding=ROUND_HALF_UP))
    whole, paise = divmod(cents, 100)
    if whole == 0 and paise == 0:
        return ""
    parts: list[str] = []
    body = _indian(whole) or "Zero"
    s = "Rupees " + ("Minus " if neg else "") + body
    if paise:
        s += " and Paise " + _u100(paise)
    return s + " Only"


_FILLER = r"\b(rupees|rupee|rs|inr|only|and)\b"


def words_key(value) -> str:
    """A comparison key for an amount in words.

    Keeps the number words, drops the currency prefix, the trailing "Only" and
    any "and" — so "Five Lakh Seventy Six Thousand Only" and "Rupees Five Lakh
    Seventy Six Thousand Only" compare equal, while a genuine difference in the
    figure still does not. "Paise" is deliberately kept.
    """
    t = re.sub(r"[^a-z]", " ", str(value).lower())
    t = re.sub(_FILLER, " ", t)
    return re.sub(r"\s+", "", t)


def house_words(value) -> str:
    """Put a typed amount-in-words into CEAT house form: 'Rupees ... Only'.

    draft.py prints the typed string verbatim, so without this a notice could
    read "Five Lakh Seventy Six Thousand Only" with no currency named.
    """
    t = " ".join(str(value or "").split()).strip().rstrip(".")
    if not t:
        return ""
    if re.match(r"^(rupees|rupee|rs|inr)\b", t, re.I):
        t = re.sub(r"^(rupees|rupee|rs|inr)\b\.?\s*", "Rupees ", t, flags=re.I)
    else:
        t = "Rupees " + t
    if not re.search(r"\bonly$", t, re.I):
        t = t + " Only"
    return t


_AMT_PLAIN = re.compile(r"(?i)\b(?:inr|rs)\b\.?|₹|/-|,|\s")
_AMT_CUE = re.compile(r"(?i)(?:\binr\b|\brs\b\.?|₹)\s*(-?\d[\d,]*(?:\.\d+)?)")
_AMT_GROUPED = re.compile(r"(?<![\d.,])(-?\d{1,3}(?:,\d{2,3})+(?:\.\d+)?)(?![\d,])")
_AMT_DATE = re.compile(r"\b\d{1,2}[./-]\d{1,2}[./-]\d{2,4}\b")
_AMT_FIGURE = re.compile(r"(?<![\w.,/])(-?\d+(?:\.\d+)?)(?![\d%]|\.\d)")
_AMT_ANY = re.compile(r"(?<![\w.,/])(-?\d+(?:\.\d+)?)")
_AMT_SCALE = re.compile(r"(?i)\s*(lakhs?|lacs?|crores?|cr\b\.?)")


def to_float(value):
    """The amount in a value: 224400, "2,24,400", "INR 2,24,400/-", or the first
    figure in a sentence. Digits are never run together across words — the old
    version read "124400 with 12% interest under Clause 7.4" as 12,44,00,127.40."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip()
    plain = _AMT_PLAIN.sub("", s)
    if re.fullmatch(r"-?\d+(?:\.\d+)?", plain):
        return float(plain)
    # A sentence: the figure after INR/Rs/₹, else a comma-grouped figure, else
    # the first bare number that is not part of a date or a percentage.
    undated = _AMT_DATE.sub(" ", s)
    for rx, text in ((_AMT_CUE, s), (_AMT_GROUPED, undated), (_AMT_FIGURE, undated),
                     (_AMT_ANY, undated)):
        m = rx.search(text)
        if m:
            try:
                n = float(m.group(1).replace(",", ""))
            except ValueError:
                continue
            sc = _AMT_SCALE.match(text, m.end())
            if sc:
                n = round(n * (1e7 if sc.group(1).lower().startswith("cr") else 1e5), 2)
            return n
    return None


def is_plain_amount(value) -> bool:
    """True when the value is just a figure, with nothing else said around it."""
    if value is None or isinstance(value, (int, float)):
        return True
    return bool(re.fullmatch(r"-?\d+(?:\.\d+)?", _AMT_PLAIN.sub("", str(value)).rstrip(".")))


def fmt_amount(value) -> str:
    """8,42,150 in the Indian grouping; paise shown only when they are real."""
    n = to_float(value)
    if n is None:
        return ""
    neg = n < 0
    # Round to paise before splitting: int(1000.996) dropped the rupee entirely
    # and printed 1,000 where the words said One Thousand and One.
    cents = int(Decimal(str(abs(n))).scaleb(2).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    whole, p_ = divmod(cents, 100)
    dec = f"{p_:02d}"
    s = str(whole)
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        head = re.sub(r"(\d)(?=(\d\d)+$)", r"\1,", head)
        s = head + "," + tail
    # A notice writes 2,00,000/- not 2,00,000.00/-. Real paise are kept.
    if dec == "00":
        return ("-" if neg else "") + s
    return ("-" if neg else "") + s + "." + dec


def inr(value) -> str:
    a = fmt_amount(value)
    return f"INR {a}/-" if a else ""


# --------------------------------------------------------------------------
MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def parse_date(value):
    """Anything date-ish -> a datetime.date, or None. Day-first, as in India."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    s = str(value).strip()
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        try:
            return date(int(m[1]), int(m[2]), int(m[3]))
        except ValueError:
            return None
    m = re.match(r"^(\d{1,2})[.\-/](\d{1,2})[.\-/](\d{2,4})$", s)
    if m:
        d_, mo, y = int(m[1]), int(m[2]), int(m[3])
        if y < 100:
            y += 2000 if y < 50 else 1900
        try:
            return date(y, mo, d_)
        except ValueError:
            return None
    m = re.match(r"^(\d{1,2})\s+([A-Za-z]{3,9})\.?\s+(\d{4})$", s)
    if m and m[2][:3].lower() in MONTHS:
        try:
            return date(int(m[3]), MONTHS[m[2][:3].lower()], int(m[1]))
        except ValueError:
            return None
    return None


def fmt_date(value) -> str:
    d = parse_date(value)
    return d.strftime("%d.%m.%Y") if d else (str(value) if value else "")


_APPROX = re.compile(r"(?i)^\s*(?:on\s+or\s+(?:about|around|before)|about|around|approx(?:\.|imately)?(?:\s+on)?|circa|"
                     r"c\.|~|or\s+about)\s*|\s*\(?(?:approx(?:\.|imately)?|or\s+(?:so|thereabouts|about))\)?\s*$")


def loose_date(value):
    """(date, approximate?) — "about 22.11.2026" is a date given as an
    approximate one, which a notice states "on or about" (round six)."""
    d = parse_date(value)
    if d:
        return d, False
    t = _APPROX.sub("", str(value or "")).strip()
    d = parse_date(t)
    return (d, True) if d else (None, False)


def iso(value) -> str:
    d = parse_date(value)
    return d.isoformat() if d else ""


_DATE_TOKEN = re.compile(r"\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}[./-]\d{1,2}[./-]\d{2,4}|"
                         r"\d{1,2}\s+[A-Za-z]{3,9}\.?\s+\d{4})\b")
_WINDOW_GLUE = re.compile(r"(?i)^\s*(?:[\u2013\u2014-]+|to|till|until|and|through|thru)\s*$")


def window(value):
    """(start, end) when the value is a delivery window — two dates joined by a
    dash, "to", "till" or "and" ("14.12.2026 – 24.12.2026", "between 14 Dec 2026
    and 24 Dec 2026") — else None. A window read as one date lost its end: the
    testers' force majeure table showed only the first day."""
    s = str(value or "")
    toks = list(_DATE_TOKEN.finditer(s))
    if len(toks) != 2 or not _WINDOW_GLUE.match(s[toks[0].end():toks[1].start()]):
        return None
    a, b = parse_date(toks[0].group(0)), parse_date(toks[1].group(0))
    return (a, b) if a and b else None


def iso_or_window(value) -> str:
    """A date as ISO, a window as "ISO – ISO", anything else as given."""
    w = window(value)
    if w:
        return f"{w[0].isoformat()} \u2013 {w[1].isoformat()}"
    return iso(value) or str(value or "")


def fmt_window(value) -> str:
    """fmt_date, keeping both ends of a window: 14.12.2026 – 24.12.2026."""
    w = window(value)
    if w:
        return f"{w[0]:%d.%m.%Y} \u2013 {w[1]:%d.%m.%Y}"
    return fmt_date(value)


def find_dates(text: str) -> list[str]:
    """Every date in a blob of text, in order of appearance, as ISO strings."""
    out: list[str] = []
    for m in re.finditer(r"\b(\d{1,2})[.\-/](\d{1,2})[.\-/](\d{2,4})\b", text or ""):
        d = parse_date(f"{m[1]}.{m[2]}.{m[3]}")
        if d and d.isoformat() not in out:
            out.append(d.isoformat())
    for m in re.finditer(r"\b(\d{1,2})\s+([A-Za-z]{3,9})\.?\s+(\d{4})\b", text or ""):
        d = parse_date(f"{m[1]} {m[2]} {m[3]}")
        if d and d.isoformat() not in out:
            out.append(d.isoformat())
    return out


def find_amounts(text: str) -> list[float]:
    out: list[float] = []
    for m in re.finditer(r"(?:INR|Rs\.?|₹)\s*([0-9][0-9,]*(?:\.\d{1,2})?)", text or "", re.I):
        v = to_float(m[1])
        if v is not None and v not in out:
            out.append(v)
    return sorted(out, reverse=True)
