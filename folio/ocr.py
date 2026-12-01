"""OCR for scanned pages: adds an invisible, searchable text layer; the page looks exactly the same.

Uses the Tesseract engine built into PyMuPDF/MuPDF plus language data in <app>/tessdata, so no
extra program is installed or started.
"""
import os
import sys

import pymupdf as fitz

DEFAULT_DPI = 300


def tessdata_dir():
    """Where *.traineddata live: next to the app (installed) or the project root (source)."""
    here = os.path.dirname(os.path.abspath(__file__))
    for cand in (os.path.join(os.path.dirname(here), "tessdata"), os.path.join(here, "tessdata")):
        if os.path.isdir(cand):
            return cand
    return None


def languages():
    d = tessdata_dir()
    if not d:
        return []
    return sorted(f[:-len(".traineddata")] for f in os.listdir(d)
                  if f.endswith(".traineddata") and f != "osd.traineddata")


def page_needs_ocr(page):
    """True for pages that are essentially pictures: images present, (almost) no real text."""
    text = page.get_text("text").strip()
    if len(text) > 20:
        return False
    try:
        return bool(page.get_images(full=False)) or bool(page.get_drawings()) and not text
    except Exception:
        return bool(page.get_images(full=False))


def looks_scanned(doc, sample=8):
    """A document looks scanned when most of its first pages need OCR."""
    n = min(len(doc), sample)
    if not n:
        return False
    return sum(1 for i in range(n) if page_needs_ocr(doc[i])) >= max(1, (n + 1) // 2)


def recognize(page, language="eng", dpi=DEFAULT_DPI):
    """OCR a page as it is displayed. Returns words in *display* coordinates:
    [(Rect, text, baseline_y, fontsize)], all in points."""
    tess = tessdata_dir()
    if not tess:
        raise RuntimeError("OCR language data isn't installed.")
    zoom = dpi / 72.0
    # RGB: MuPDF's OCR writer returns no text for greyscale pixmaps
    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), colorspace=fitz.csRGB, alpha=False)
    pix.set_dpi(dpi, dpi)
    ocr = fitz.open("pdf", pix.pdfocr_tobytes(language=language, tessdata=tess))
    op = ocr[0]
    sx = page.rect.width / op.rect.width
    sy = page.rect.height / op.rect.height
    out = []
    # Each word takes the baseline/size of the text line whose box contains it. (Block numbers in
    # "words" and "dict" output don't match on OCR pages, so match geometrically.)
    lines = []
    for b in op.get_text("dict")["blocks"]:
        for ln in b.get("lines", []):
            if ln["spans"]:
                s = ln["spans"][0]
                lines.append((fitz.Rect(ln["bbox"]), s["origin"][1], s["size"]))
    for x0, y0, x1, y1, text, *_ in op.get_text("words"):
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        best = None
        for r, base, size in lines:
            if r.x0 - 1 <= cx <= r.x1 + 1 and r.y0 - 1 <= cy <= r.y1 + 1:
                if best is None or r.height < best[0].height:
                    best = (r, base, size)
        base, size = (best[1], best[2]) if best else (y1 - (y1 - y0) * 0.2, (y1 - y0) * 0.8)
        out.append((fitz.Rect(x0 * sx, y0 * sy, x1 * sx, y1 * sy), text, base * sy, size * sy))
    ocr.close()
    return out


def add_text_layer(page, words):
    """Write recognised words invisibly so they line up with the picture (any page rotation)."""
    der = page.derotation_matrix
    dx, dy = der.a, der.b  # display x-axis expressed in page (unrotated) coordinates
    rot = page.rotation
    count = 0
    for rect, text, base, size in words:
        if not text.strip() or size <= 0:
            continue
        width = fitz.get_text_length(text, "helv", size)
        if width <= 0:
            continue
        k = rect.width / width - 1.0  # stretch along the text direction to cover the word
        m = fitz.Matrix(1 + k * dx * dx, k * dx * dy, k * dx * dy, 1 + k * dy * dy, 0, 0)
        origin = fitz.Point(rect.x0, base) * der
        page.insert_text(origin, text, fontsize=size, fontname="helv", render_mode=3,
                         rotate=rot, morph=(origin, m), overlay=True)
        count += 1
    return count
