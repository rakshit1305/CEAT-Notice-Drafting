"""Scanned PDFs and the pictures inside PDF and Word files reach the vision model.

Run:  python -m pytest -q core/test_extract.py
Every file is built here, on the fly; the model is simulated.
"""
import base64
import io
import os
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pytest                                                    # noqa: E402
from PIL import Image, ImageDraw, ImageFont                      # noqa: E402

from core import analyse as A                                    # noqa: E402
from core import models as MODELS                                # noqa: E402
from core.extract import Doc, extract                            # noqa: E402


# ------------------------------------------------------------------ fixtures
def _font(size):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:                                            # Pillow < 10.1
        return ImageFont.load_default()


def _picture(w, h, words="CHEQUE No 004521  INR 2,00,000", noisy=True) -> Image.Image:
    """A photo-like picture: noise (so it does not compress to nothing) and words."""
    img = (Image.effect_noise((w, h), 60).convert("RGB") if noisy
           else Image.new("RGB", (w, h), "white"))
    ImageDraw.Draw(img).text((20, h // 3), words, fill="black", font=_font(max(12, h // 8)))
    return img


def _bytes(img, fmt):
    buf = io.BytesIO()
    img.save(buf, fmt, **({"quality": 90} if fmt == "JPEG" else {}))
    return buf.getvalue()


def _scan_pdf(pages=1) -> bytes:
    """A PDF with no text layer: pages that are only pictures of typed text."""
    imgs = []
    for n in range(pages):
        page = Image.new("RGB", (850, 1100), "white")
        d = ImageDraw.Draw(page)
        d.text((60, 80), f"STATE BANK OF INDIA  -  CHEQUE RETURN MEMO  page {n + 1}", fill="black",
               font=_font(28))
        d.text((60, 160), "Cheque No 004521  Amount INR 2,00,000  Reason: FUNDS INSUFFICIENT",
               fill="black", font=_font(22))
        imgs.append(page)
    buf = io.BytesIO()
    imgs[0].save(buf, "PDF", save_all=True, append_images=imgs[1:], resolution=100)
    return buf.getvalue()


def _text_pdf(lines, pictures=()) -> bytes:
    """A one-page A4 PDF with a real text layer (Helvetica) and JPEG pictures.
    `pictures`: (jpeg bytes, (px w, px h), (x, y, w, h) in points)."""
    content = "BT /F1 12 Tf 72 780 Td 16 TL " + " ".join(f"({t}) Tj T*" for t in lines) + " ET\n"
    xobj, images = [], []
    for i, (jpg, (pw, ph), (x, y, w, h)) in enumerate(pictures):
        content += f"q {w} 0 0 {h} {x} {y} cm /Im{i} Do Q\n"
        xobj.append(f"/Im{i} {6 + i} 0 R")
        images.append(f"<< /Type /XObject /Subtype /Image /Width {pw} /Height {ph} /ColorSpace "
                      f"/DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length {len(jpg)} >>"
                      .encode() + b"\nstream\n" + jpg + b"\nendstream")
    body = content.encode()
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 5 0 R /Resources "
         f"<< /Font << /F1 4 0 R >> /XObject << {' '.join(xobj)} >> >> >>").encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        f"<< /Length {len(body)} >>".encode() + b"\nstream\n" + body + b"\nendstream",
    ] + images
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for n, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{n} 0 obj\n".encode() + o + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def _docx(pictures) -> bytes:
    """A Word file with a paragraph of text and pictures: (PNG bytes, width in inches)."""
    import docx
    from docx.shared import Inches
    doc = docx.Document()
    doc.add_paragraph("Legal notice under the Consumer Protection Act, 2019, on behalf of our client.")
    for png, inches in pictures:
        doc.add_picture(io.BytesIO(png), width=Inches(inches))
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _decoded(pic) -> Image.Image:
    mime, b64 = pic
    assert mime == "image/jpeg"
    return Image.open(io.BytesIO(base64.b64decode(b64)))


def _has_ink(img) -> bool:
    """Something dark was rendered — the picture is not a blank page."""
    hist = img.convert("L").histogram()
    return sum(hist[:80]) > 50


# -------------------------------------------------------------- scanned PDF
def test_scanned_pdf_goes_to_the_vision_model_not_an_error():
    d = extract("Bank Return Memo.pdf", _scan_pdf(1))
    assert d.kind == "image" and d.kind != "error"
    pics = d.vision_images()
    assert len(pics) == 1
    img = _decoded(pics[0])
    assert max(img.size) >= 1000 and _has_ink(img)              # a readable page, not a thumbnail
    assert "1 page(s)" in d.note and "model key" in d.note


def test_long_scan_is_capped_and_says_so():
    d = extract("scan.pdf", _scan_pdf(8))
    assert d.kind == "image"
    assert len(d.vision_images()) == 6
    assert "first 6 of its 8 pages" in d.note


def test_scan_restored_from_the_database_is_rendered_again():
    # store.py keeps the file itself for an "image" document and gives it back
    # as b64 with the file's own mime.
    raw = _scan_pdf(2)
    d = Doc(name="scan.pdf", kind="image", b64=base64.b64encode(raw).decode(), mime="application/pdf")
    pics = d.vision_images()
    assert len(pics) == 2 and all(m == "image/jpeg" for m, _ in pics)


def test_scan_with_no_model_key_is_listed_not_blocking(monkeypatch):
    monkeypatch.setattr(A, "llm_ready", lambda: False)
    d = extract("Cheque scan.pdf", _scan_pdf(1))
    found = A.analyse("s138", {}, [d])
    assert any("Cheque scan.pdf" in n for n in found.notes)
    assert not found.error


# ------------------------------------------------------- pictures inside PDF
def test_text_pdf_sends_its_photos_and_leaves_out_logos():
    photo = _picture(800, 600)
    logo = _picture(60, 60, "L", noisy=False)
    data = _text_pdf(
        ["EVIDENCE REPORT - counterfeit tyres seized at the depot",
         "Photographs of the seized stock follow."],
        [(_bytes(photo, "JPEG"), photo.size, (72, 300, 400, 300)),
         (_bytes(logo, "JPEG"), logo.size, (500, 780, 30, 30))])
    d = extract("Evidence Report.pdf", data)
    assert d.kind == "text" and "counterfeit tyres" in d.text
    pics = d.vision_images()
    assert len(pics) == 1
    assert _decoded(pics[0]).size == (800, 600)
    assert "1 picture(s) inside" in d.note and "1 small picture(s)" in d.note


def test_pictures_per_file_are_capped():
    from core import extract as X
    shots = [_picture(400, 300, f"photo {i}") for i in range(X.MAX_PICTURES + 2)]
    data = _text_pdf(["Site inspection photographs, numbered as in the report."],
                     [(_bytes(p, "JPEG"), p.size, (40 + 50 * i, 100 + 40 * i, 200, 150))
                      for i, p in enumerate(shots)])
    d = extract("Inspection.pdf", data)
    assert len(d.vision_images()) == X.MAX_PICTURES
    assert f"first {X.MAX_PICTURES} of {X.MAX_PICTURES + 2} pictures" in d.note


def test_text_pdf_without_pictures_is_unchanged():
    d = extract("Invoice.pdf", _text_pdf(["TAX INVOICE No INV-2291 dated 12.03.2026",
                                          "Amount INR 4,48,000"]))
    assert d.kind == "text" and d.vision_images() == [] and d.note == ""


# ------------------------------------------------------ pictures inside Word
def test_docx_sends_its_pictures_and_leaves_out_icons():
    photo = _bytes(_picture(900, 600), "PNG")
    icon = _bytes(_picture(16, 16, "", noisy=False), "PNG")
    d = extract("Consumer Notice.docx", _docx([(photo, 4.0), (icon, 0.2)]))
    assert d.kind == "text" and "Consumer Protection Act" in d.text
    pics = d.vision_images()
    assert len(pics) == 1 and _decoded(pics[0]).size == (900, 600)
    assert "1 picture(s) inside" in d.note and "1 small picture(s)" in d.note


def test_docx_picture_shown_tiny_is_left_out():
    # A signature or logo can be a large file shown small on the page.
    sig = _bytes(_picture(600, 220, "signature"), "PNG")
    d = extract("Reply.docx", _docx([(sig, 0.9)]))
    assert d.kind == "text" and d.vision_images() == []
    assert "1 small picture(s)" in d.note


# ------------------------------------------------------- single images still
def test_a_photo_upload_is_still_one_image():
    png = _bytes(_picture(640, 480), "PNG")
    d = extract("cheque.png", png)
    assert d.kind == "image"
    assert d.vision_images() == [("image/png", base64.b64encode(png).decode())]


# ------------------------------------------------------------ vision request
@pytest.fixture
def vision_spy(monkeypatch):
    sent = {}

    def chat(client, role, **kw):
        sent["role"], sent["content"] = role, kw["messages"][0]["content"]
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="{}"))])

    monkeypatch.setattr(A, "_client", lambda: (None, {}))
    monkeypatch.setattr(A, "_chat", chat)
    monkeypatch.setattr(MODELS, "pick", lambda role: ("test-vision", ""))
    return sent


def test_vision_call_sends_every_picture_named_by_file(vision_spy, monkeypatch):
    monkeypatch.setattr(MODELS, "max_images", lambda m: 5)
    scan = extract("Return Memo.pdf", _scan_pdf(2))
    word = extract("Notice.docx", _docx([(_bytes(_picture(900, 600), "PNG"), 4.0)]))
    photo = extract("cheque.jpg", _bytes(_picture(640, 300), "JPEG"))
    out = A._call_vision("s138", {}, [scan, photo, word])
    parts = vision_spy["content"]
    urls = [p["image_url"]["url"] for p in parts if p["type"] == "image_url"]
    assert len(urls) == 4
    assert urls[2].startswith("data:image/jpeg;base64,")          # the photo, as uploaded
    labels = [p["text"] for p in parts[1:] if p["type"] == "text"]
    assert labels == ["===== DOCUMENT: Return Memo.pdf =====", "===== DOCUMENT: cheque.jpg =====",
                      "===== DOCUMENT: Notice.docx ====="]
    assert not out.error and not out.notes


def test_vision_call_respects_the_model_cap(vision_spy, monkeypatch):
    monkeypatch.setattr(MODELS, "max_images", lambda m: 3)
    scan = extract("Return Memo.pdf", _scan_pdf(2))
    word = extract("Notice.docx", _docx([(_bytes(_picture(900, 600, f"p{i}"), "PNG"), 4.0)
                                         for i in range(3)]))
    out = A._call_vision("s138", {}, [scan, word])
    urls = [p for p in vision_spy["content"] if p["type"] == "image_url"]
    assert len(urls) == 3
    assert any("5 images attached" in n and "first 3 were read" in n and "2 from Notice.docx" in n
               for n in out.notes)


def test_analyse_sends_scans_first_then_pictures_inside_documents(monkeypatch):
    got = {}

    def vision(kind, case, images):
        got["images"] = images
        return A.Found(used_model=True)

    monkeypatch.setattr(A, "llm_ready", lambda: True)
    monkeypatch.setattr(A, "_call_text", lambda kind, case, docs: A.Found(used_model=True))
    monkeypatch.setattr(A, "_call_vision", vision)
    word = extract("Notice.docx", _docx([(_bytes(_picture(900, 600), "PNG"), 4.0)]))
    plain = extract("Invoice.pdf", _text_pdf(["TAX INVOICE No INV-2291 dated 12.03.2026",
                                               "Amount INR 4,48,000"]))
    scan = extract("Return Memo.pdf", _scan_pdf(1))
    A.analyse("s138", {}, [word, plain, scan])
    assert [d.name for d in got["images"]] == ["Return Memo.pdf", "Notice.docx"]


# ---------------------------------------------------------------- sheet rows
def test_a_510_row_ageing_sheet_is_read_whole():
    from core import config
    if "MAX_SHEET_ROWS" in os.environ:
        pytest.skip("MAX_SHEET_ROWS is set in this environment")
    assert config.MAX_SHEET_ROWS == 2000
    csv = "Customer,Invoice,Amount\n" + "".join(f"Dealer {i},INV-{i},{1000 + i}\n" for i in range(510))
    d = extract("AR Ageing.csv", csv.encode())
    assert len(d.tables[0]["rows"]) == 511 and d.dropped_rows == 0
