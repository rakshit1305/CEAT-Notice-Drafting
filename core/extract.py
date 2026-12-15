"""Turn an uploaded file into something the analyser can reason over.

Spreadsheets come back as tables (every sheet), documents as text, images as
base64 for the vision model. A scanned PDF comes back as its pages, rendered as
pictures; the photos inside a PDF or Word file travel with its text. Nothing is
interpreted here — that is analyse.py.
"""
from __future__ import annotations
import base64
import hashlib
import io
import re
import threading
from dataclasses import dataclass, field

from .config import MAX_DOC_CHARS, MAX_SHEET_ROWS

# Pictures for the vision model. analyse.py sends at most models.max_images()
# of them per request, photos and scanned PDFs before pictures found inside a
# document whose text was read anyway.
SCAN_PAGES = 6            # pages of a scanned PDF rendered
SCAN_DPI = 150
MAX_PICTURES = 8          # pictures taken from inside one PDF or Word file
MIN_PICTURE_PX = 150      # shorter side in pixels; smaller is an icon, a rule, a bullet
MIN_PICTURE_BYTES = 3000  # smaller is blank or nearly so
MIN_PICTURE_PT = 72       # shorter side as placed on the page (1 inch): logos, signatures
PICTURE_SIDE = 1800       # longest side sent, in pixels (A4 at 150 dpi fits); larger is scaled down

# PDFium is not thread-safe, and Streamlit serves each session from a thread of
# its own: two people uploading PDFs at once must not render at the same time.
_PDFIUM = threading.Lock()

IMAGE_EXT = {"jpg", "jpeg", "png", "webp", "gif", "bmp", "tif", "tiff"}
SHEET_EXT = {"xlsx", "xls", "xlsm", "csv"}
MAIL_EXT = {"msg", "eml"}
DOC_EXT = {"pdf", "docx", "doc", "txt", "md"} | MAIL_EXT

# Every extension the uploader accepts, in one place, so the widget and the
# reader can never drift apart — an extension the uploader allowed but the
# reader did not know simply fell through to "decode as UTF-8" and produced a
# page of mojibake.
UPLOAD_EXT = sorted(SHEET_EXT | DOC_EXT | IMAGE_EXT - {"gif", "bmp", "tif", "tiff"})


@dataclass
class Doc:
    name: str
    kind: str = "text"                 # text | tables | image | error
    text: str = ""
    tables: list[dict] = field(default_factory=list)   # {sheet, rows:[[...]]}
    b64: str = ""
    mime: str = ""
    note: str = ""
    digest: str = ""
    # Files that travelled inside this one — an Outlook message's attachments.
    # extract_many() turns each into a Doc of its own.
    attachments: list[tuple] = field(default_factory=list)
    # More pictures for the vision model, as (mime, base64): the pages of a
    # scanned PDF, the photos inside a PDF or Word file. A photo uploaded on its
    # own still travels in b64/mime. vision_images() gives them all.
    images: list[tuple] = field(default_factory=list)

    def vision_images(self) -> list[tuple]:
        """Every picture of this file the vision model should see, as (mime, base64)."""
        if self.b64 and not (self.mime or "").startswith("image/") and not self.images:
            # A scanned PDF restored from the database: store.py keeps the file
            # itself for an "image" document, not the rendered pages.
            try:
                raw = base64.b64decode(self.b64)
                if b"%PDF" in raw[:1024]:
                    self.images = _pdf_pages(raw)[0]
            except Exception:
                pass
        own = [(self.mime, self.b64)] if self.b64 and (self.mime or "").startswith("image/") else []
        return own + list(self.images or [])

    @property
    def dropped_rows(self) -> int:
        """Rows in the file that MAX_SHEET_ROWS kept from the model.

        validate.py already blocks on this; without the property it read 0
        through getattr and a truncated ledger passed silently.
        """
        if self.kind != "tables":
            return 0
        return sum(max(0, len(t["rows"]) - MAX_SHEET_ROWS) for t in self.tables)

    @property
    def dropped_chars(self) -> int:
        if self.kind == "tables":
            full = 0
            for t in self.tables:
                for r in t["rows"]:
                    full += len(" | ".join("" if c is None else str(c).strip() for c in r)) + 1
        else:
            full = len(self.text or "")
        return max(0, full - MAX_DOC_CHARS)

    def as_prompt(self, focus: list[str] | None = None) -> str:
        """A compact, faithful rendering for the model.

        `focus` names this notice's counterparty (name, firm, dealer code). A
        sheet too long to send whole — an AR ageing covering every dealer — is
        then sent as its header plus only the rows that name the counterparty.
        Cutting it at the character limit instead sent the first 141 of 510
        rows, whichever dealers they belonged to, and dropped the rest unseen.
        """
        self.focused = None
        if self.kind == "tables":
            out = []
            for t in self.tables:
                out.append(f"--- sheet: {t['sheet']} ({len(t['rows'])} rows) ---")
                for r in t["rows"][:MAX_SHEET_ROWS]:
                    cells = ["" if c is None else str(c).strip() for c in r]
                    if any(cells):
                        out.append(" | ".join(cells))
                if len(t["rows"]) > MAX_SHEET_ROWS:
                    out.append(f"... {len(t['rows']) - MAX_SHEET_ROWS} further rows not shown")
            whole = "\n".join(out)
            if len(whole) > MAX_DOC_CHARS and focus:
                kept = self._focused(focus)
                if kept is not None:
                    return kept[:MAX_DOC_CHARS]
            return whole[:MAX_DOC_CHARS]
        return (self.text or "")[:MAX_DOC_CHARS]

    _GENERIC = {"private", "limited", "pvt", "ltd", "the", "and", "m/s", "messrs", "tyres", "tyre",
                "company", "co", "llp", "proprietor", "prop", "shri", "smt", "mr", "mrs", "ms",
                "enterprises", "traders", "trading", "agencies", "services", "auto", "motors"}

    def _focused(self, focus: list[str]) -> str | None:
        """Header rows plus the rows that name the counterparty, or None when
        no row does (then the caller falls back to the plain cut)."""
        codes = [f.strip().lower() for f in focus if f and re.search(r"\d", f)]
        words = set()
        for f in focus:
            if f and not re.search(r"\d", f):
                words |= {w for w in re.findall(r"[a-z]{3,}", f.lower()) if w not in self._GENERIC}
        if not words and not codes:
            return None
        need = min(2, len(words))
        out, n_kept, n_all = [], 0, 0
        for t in self.tables:
            rows = [["" if c is None else str(c).strip() for c in r] for r in t["rows"][:MAX_SHEET_ROWS]]
            rows = [r for r in rows if any(r)]
            n_all += len(rows)
            hit = []
            for r in rows:
                low = " | ".join(r).lower()
                if any(c and c in low for c in codes) or (
                        need and sum(1 for w in words if re.search(rf"\b{re.escape(w)}\b", low)) >= need):
                    hit.append(r)
            if not hit:
                continue
            out.append(f"--- sheet: {t['sheet']} ({len(rows)} rows; the header and the {len(hit)} "
                       f"row(s) naming this notice's counterparty are shown — every other row belongs "
                       f"to another party and was not sent) ---")
            out += [" | ".join(r) for r in rows[:3] if r not in hit]
            out += [" | ".join(r) for r in hit]
            n_kept += len(hit)
        if not n_kept:
            return None
        self.focused = (n_kept, n_all)
        return "\n".join(out)

    _PARTY_HEAD = re.compile(r"(?i)\b(?:customer|cust|party|dealer|debtor|distributor|buyer|"
                             r"account|client)\b|^\s*name\s*$")
    _NOT_PARTY_HEAD = re.compile(r"(?i)contact|person|city|state|gst|pan\b|phone|mobile|e-?mail|"
                                 r"address|invoice|constitution|type|group|region|zone|branch")
    _CODE_HEAD = re.compile(r"(?i)\b(?:code|id|no)\b")

    def parties_named_in(self, text: str) -> list[str]:
        """The counterparties of this sheet that `text` names.

        A ledger of every dealer is too long to send whole, and it is cut down
        to the noticee's rows by name. Before anyone has typed the name, that
        name is still in the other attachments — "Noticee No. 1: M/s Highway
        Auto Spares Private Limited" — so the sheet's own party names are
        looked for there. Without this the model was sent whichever dealers
        came first in the file.
        """
        low = " ".join(str(text or "").lower().split())
        if self.kind != "tables" or not low:
            return []
        names, codes = [], []
        for t in self.tables:
            rows = [["" if c is None else str(c).strip() for c in r] for r in t["rows"][:MAX_SHEET_ROWS]]
            hi = next((i for i, r in enumerate(rows[:15])
                       if sum(1 for c in r if c) >= 3
                       and any(self._PARTY_HEAD.search(c) and not self._NOT_PARTY_HEAD.search(c)
                               for c in r)), None)
            if hi is None:
                continue
            head = rows[hi]
            party = [j for j, c in enumerate(head)
                     if self._PARTY_HEAD.search(c) and not self._NOT_PARTY_HEAD.search(c)]
            for j in party:
                is_code = bool(self._CODE_HEAD.search(head[j]))
                for v in dict.fromkeys(r[j] for r in rows[hi + 1:] if j < len(r) and r[j]):
                    if is_code:
                        if re.search(r"\d", v) and len(v) >= 4 and re.search(
                                rf"(?<![\w/-]){re.escape(v.lower())}(?![\w/-])", low):
                            codes.append(v)
                        continue
                    sig = [w for w in re.findall(r"[a-z]{3,}", v.lower()) if w not in self._GENERIC]
                    if not sig or (len(sig) == 1 and len(sig[0]) < 5):
                        continue
                    if all(re.search(rf"\b{re.escape(w)}\b", low) for w in sig):
                        names.append(v)
        # One counterparty, or a few; a text that names half the ledger
        # identifies nobody.
        names = list(dict.fromkeys(names))
        return (names if len(names) <= 3 else []) + list(dict.fromkeys(codes))[:3]


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:16]


def extract(name: str, data: bytes) -> Doc:
    ext = (name.rsplit(".", 1)[-1] if "." in name else "").lower()
    d = Doc(name=name, digest=_digest(data))

    if ext in IMAGE_EXT:
        d.kind = "image"
        d.b64 = base64.b64encode(data).decode()
        d.mime = f"image/{'jpeg' if ext in ('jpg', 'jpeg') else ext}"
        return d

    try:
        if ext == "csv":
            d.kind = "tables"
            d.tables = [dict(sheet="csv", rows=_csv_rows(data))]
        elif ext in ("xlsx", "xls", "xlsm"):
            d.kind = "tables"
            d.tables = _excel_tables(data)
            d.note = _formula_note(data, ext, d.tables) or d.note
        elif ext == "pdf":
            d.text, pages, has_text = _pdf_text(data)
            if has_text:
                d.kind = "text"
                _add_pictures(d, _pdf_pictures, data)
            else:
                # A scan: its pages go to the vision model as pictures, the way
                # a photo would. Not an error — with no model key it is listed
                # and the matter carries on, as it does for a photo.
                d.text = ""
                try:
                    d.images, pages = _pdf_pages(data)
                except Exception:
                    d.images = []
                if d.images:
                    d.kind = "image"
                    n = len(d.images)
                    d.note = ("a scan with no text layer — "
                              + (f"{n} page(s) sent to the vision model as pictures" if n == pages else
                                 f"the first {n} of its {pages} pages sent to the vision model as "
                                 "pictures (the rest are not read)")
                              + "; reading them needs a model key.")
                else:
                    d.kind = "error"
                    d.note = (f"no text layer across {pages} page(s) — this is a scan, and its pages "
                              "could not be rendered as pictures. Export it as an image and attach that.")
        elif ext == "docx":
            d.kind = "text"
            d.text = _docx_text(data)
            _add_pictures(d, _docx_pictures, data)
        elif ext == "doc":
            d.kind = "error"
            d.note = "legacy .doc cannot be parsed — save as .docx or PDF"
        elif ext in MAIL_EXT:
            d.kind = "text"
            d.text, atts, note = _mail(ext, data)
            d.attachments = atts
            d.note = note or d.note
        else:
            d.kind = "text"
            d.text = data.decode("utf-8", errors="replace")
    except Exception as e:                                  # never crash the app on a bad file
        d.kind = "error"
        d.note = f"{type(e).__name__}: {e}"
    return d


def extract_many(name: str, data: bytes) -> list[Doc]:
    """The file, plus anything that travelled inside it.

    An Outlook message is dragged in once and gives up both the mail and the
    ledger attached to it. Before this, someone opened the mail, saved the
    attachment, saved the body as a Word file, and uploaded two files — which
    is the preparation time this was meant to remove.
    """
    first = extract(name, data)
    out = [first]
    stem = re.sub(r"\.(msg|eml)$", "", first.name, flags=re.I)
    for att_name, blob in (first.attachments or [])[:]:
        ext = (att_name.rsplit(".", 1)[-1] if "." in att_name else "").lower()
        if ext not in (SHEET_EXT | DOC_EXT | IMAGE_EXT):
            # A .p7s signature or an .ics invite is not evidence of anything.
            continue
        if not blob:
            continue
        child = extract(att_name, blob)
        child.name = f"{att_name}  (attached to {stem})"
        out.append(child)
    return out


# --------------------------------------------------------------------------
def _mail(ext: str, data: bytes) -> tuple[str, list[tuple], str]:
    from . import email_in
    if ext == "eml":
        return email_in.read_eml(data)
    return email_in.read_msg(data)


# --------------------------------------------------------------------------
def _csv_rows(data: bytes) -> list[list]:
    import csv
    text = data.decode("utf-8-sig", errors="replace")
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except Exception:
        dialect = csv.excel
    rows = [r for r in csv.reader(io.StringIO(text), dialect)]
    return [r for r in rows if any(str(c).strip() for c in r)]


def _excel_tables(data: bytes) -> list[dict]:
    import pandas as pd
    book = pd.read_excel(io.BytesIO(data), sheet_name=None, header=None, dtype=object)
    out = []
    for sheet, df in book.items():
        df = df.dropna(how="all").dropna(axis=1, how="all")
        rows = [["" if (v is None or (isinstance(v, float) and v != v)) else v for v in row]
                for row in df.values.tolist()]
        if rows:
            out.append(dict(sheet=str(sheet), rows=rows))
    return out


def _formula_note(data: bytes, ext: str, tables: list[dict]) -> str:
    """A sheet written by a script holds formulas with no saved result. Excel
    files are read for their saved values, so those cells arrive empty — which
    looks to everyone like the app simply ignored the figures."""
    if ext != "xlsx":
        return ""
    try:
        from openpyxl import load_workbook
        raw = load_workbook(io.BytesIO(data), data_only=False, read_only=True)
        cached = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
        formulas = empty = 0
        for ws in raw.worksheets:
            cs = cached[ws.title]
            for row in ws.iter_rows():
                for c in row:
                    if isinstance(c.value, str) and c.value.startswith("="):
                        formulas += 1
                        if cs.cell(c.row, c.column).value in (None, ""):
                            empty += 1
        raw.close()
        cached.close()
    except Exception:
        return ""
    if not formulas:
        return ""
    if empty:
        return (f"{empty} of this workbook's {formulas} formula cell(s) have no saved result, so those "
                "figures read as EMPTY here. Open the file in Excel and save it, or type the figures "
                "into the answer box — otherwise they cannot reach the notice.")
    return f"{formulas} cell(s) are formulas; their saved results were read."


def _pdf_text(data: bytes) -> tuple[str, int, bool]:
    import pdfplumber
    chunks: list[str] = []
    pages = 0
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        pages = len(pdf.pages)
        for page in pdf.pages[:30]:
            chunks.append(page.extract_text() or "")
            for tbl in (page.extract_tables() or []):
                for row in tbl:
                    cells = [("" if c is None else str(c).strip()) for c in row]
                    if any(cells):
                        chunks.append(" | ".join(cells))
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(chunks)).strip()
    return text, pages, len(re.sub(r"\s", "", text)) >= 40


def _docx_text(data: bytes) -> str:
    import docx
    doc = docx.Document(io.BytesIO(data))
    parts = [p.text for p in doc.paragraphs]
    for t in doc.tables:
        for row in t.rows:
            cells = [c.text.strip() for c in row.cells]
            if any(cells):
                parts.append(" | ".join(cells))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(parts)).strip()


# --------------------------------------------------------------------------
# pictures for the vision model
# --------------------------------------------------------------------------
def _jpeg(img) -> tuple[str, str]:
    """A picture as the vision model is sent it: (mime, base64) of an RGB JPEG
    no longer than PICTURE_SIDE, so several fit in one request."""
    from PIL import Image
    if img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")              # transparent is white on paper, not black
        img = Image.new("RGB", rgba.size, "white")
        img.paste(rgba, mask=rgba.getchannel("A"))
    elif img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    img.thumbnail((PICTURE_SIDE, PICTURE_SIDE))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return "image/jpeg", base64.b64encode(buf.getvalue()).decode()


def _pdf_pages(data: bytes, limit: int = SCAN_PAGES) -> tuple[list[tuple], int]:
    """The first `limit` pages of a PDF rendered as pictures, and its page count."""
    import pypdfium2 as pdfium
    out: list[tuple] = []
    with _PDFIUM:
        pdf = pdfium.PdfDocument(data)
        try:
            total = len(pdf)
            for i in range(min(total, limit)):
                page = pdf[i]
                try:
                    w, h = page.get_size()
                    img = page.render(scale=min(SCAN_DPI / 72, PICTURE_SIDE / max(w, h, 1))).to_pil()
                finally:
                    page.close()
                out.append(_jpeg(img))
        finally:
            pdf.close()
    return out, total


def _pdf_pictures(data: bytes) -> tuple[list[tuple], int, int, int]:
    """Photos placed in a PDF that has text: (pictures, over the cap, small, unreadable)."""
    import pypdfium2 as pdfium
    import pypdfium2.raw as pdfium_c
    pics: list[tuple] = []
    seen: set = set()
    extra = small = bad = 0
    with _PDFIUM:
        pdf = pdfium.PdfDocument(data)
        try:
            for i in range(min(len(pdf), 30)):            # the pages _pdf_text reads
                page = pdf[i]
                try:
                    for obj in page.get_objects(filter=(pdfium_c.FPDF_PAGEOBJ_IMAGE,), max_depth=4):
                        try:
                            pw, ph = obj.get_px_size()
                            left, bottom, right, top = obj.get_bounds()
                            raw = bytes(obj.get_data())
                        except Exception:
                            bad += 1
                            continue
                        key = hashlib.sha256(raw).digest()    # a letterhead repeats on every page
                        if key in seen:
                            continue
                        seen.add(key)
                        if (min(pw, ph) < MIN_PICTURE_PX or len(raw) < MIN_PICTURE_BYTES
                                or min(abs(right - left), abs(top - bottom)) < MIN_PICTURE_PT):
                            small += 1
                            continue
                        if len(pics) >= MAX_PICTURES:
                            extra += 1
                            continue
                        if pw * ph > 50_000_000:
                            bad += 1
                            continue
                        try:
                            # rendered: the soft mask and the rotation it is shown with
                            pics.append(_jpeg(obj.get_bitmap(render=True).to_pil()))
                        except Exception:
                            try:
                                pics.append(_jpeg(obj.get_bitmap(render=False).to_pil()))
                            except Exception:
                                bad += 1
                finally:
                    page.close()
        finally:
            pdf.close()
    return pics, extra, small, bad


def _docx_pictures(data: bytes) -> tuple[list[tuple], int, int, int]:
    """Pictures in a Word file's body, in reading order: (pictures, over the cap,
    small, unreadable). Headers and footers — the letterhead — are not read."""
    import docx
    from docx.oxml.ns import qn
    from PIL import Image
    doc = docx.Document(io.BytesIO(data))
    rels = doc.part.related_parts
    pics: list[tuple] = []
    seen: set = set()
    extra = small = bad = 0
    vml = "{urn:schemas-microsoft-com:vml}imagedata"
    for el in doc.element.body.iter(qn("a:blip"), vml):
        part = rels.get(el.get(qn("r:embed")) or el.get(qn("r:id")) or "")
        if part is None or part.partname in seen:
            continue
        seen.add(part.partname)
        shown = None                                   # shorter side on the page, in points
        for anc in el.iterancestors(qn("wp:inline"), qn("wp:anchor")):
            ext = anc.find(qn("wp:extent"))
            if ext is not None:
                shown = min(int(ext.get("cx", 0)), int(ext.get("cy", 0))) / 12700   # EMU per point
            break
        blob = part.blob
        if len(blob) < MIN_PICTURE_BYTES or (shown is not None and shown < MIN_PICTURE_PT):
            small += 1
            continue
        try:
            img = Image.open(io.BytesIO(blob))
            img.load()                                 # EMF/WMF and the like fail here
        except Exception:
            bad += 1
            continue
        if min(img.size) < MIN_PICTURE_PX:
            small += 1
            continue
        if len(pics) >= MAX_PICTURES:
            extra += 1
            continue
        try:
            pics.append(_jpeg(img))
        except Exception:
            bad += 1
    return pics, extra, small, bad


def _add_pictures(d: Doc, reader, data: bytes) -> None:
    """Attach the pictures inside a document whose text was read, and say so.
    A picture that cannot be read never costs the text."""
    try:
        pics, extra, small, bad = reader(data)
    except Exception as e:
        d.note = "; ".join(filter(None, [d.note, f"the pictures inside could not be read ({type(e).__name__})"]))
        return
    d.images = pics
    bits = []
    if pics:
        bits.append((f"the first {len(pics)} of {len(pics) + extra} pictures inside are"
                     if extra else f"{len(pics)} picture(s) inside are")
                    + " also sent to the vision model (needs a model key)")
    if small:
        bits.append(f"{small} small picture(s) inside (icons, logos, signatures) left out")
    if bad:
        bits.append(f"{bad} picture(s) inside in a format that cannot be sent (e.g. EMF) left out")
    d.note = "; ".join(filter(None, [d.note] + bits))
