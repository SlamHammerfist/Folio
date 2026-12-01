"""OCR: scanned pages become searchable/selectable via an invisible layer; looks unchanged.

Usage: python tests/ocr_test.py <output_dir>
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.normpath(os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "."))
os.makedirs(OUT, exist_ok=True)
os.environ["FOLIO_SETTINGS"] = os.path.join(OUT, "inproc-settings.ini")  # never touch real settings
os.environ["FOLIO_INSTANCE"] = f"Folio-test-{os.getpid()}"

import pymupdf as fitz
from PySide6.QtCore import QStandardPaths
from PySide6.QtWidgets import QApplication, QMessageBox

results = []
TEXT = ("Invoice 2041\nBilled to: Northwind Traders, 42 Harbor Road, Seattle\n\n"
        "The quick brown fox jumps over the lazy dog. Payment is due within thirty days of the "
        "invoice date. Please quote the invoice number with your payment.\n\nTotal due: $1,284.50")


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""))


def scanned_page(out_doc, rot, text=TEXT):
    """Append a page that is only a picture of text; stored sideways and displayed upright via /Rotate."""
    s = fitz.open()
    p = s.new_page()
    p.insert_textbox(fitz.Rect(72, 72, 520, 400), text, fontsize=12, fontname="tiro")
    truth = p.search_for("Northwind Traders")[0]
    pix = p.get_pixmap(dpi=200, colorspace=fitz.csGRAY)
    i = fitz.open()
    ip = i.new_page(width=p.rect.width, height=p.rect.height)
    ip.insert_image(ip.rect, stream=pix.tobytes("png"))
    ip.set_rotation((360 - rot) % 360)
    sp = out_doc.new_page(width=ip.rect.width, height=ip.rect.height)
    sp.insert_image(sp.rect, stream=ip.get_pixmap(dpi=200, colorspace=fitz.csGRAY).tobytes("png"))
    sp.set_rotation(rot)
    return truth


def main():
    from folio import ocr
    from folio.app import MainWindow, make_app
    app = make_app(sys.argv[:1])
    QStandardPaths.setTestModeEnabled(True)
    QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.Ok)

    path = os.path.join(OUT, "scanned.pdf")
    d = fitz.open()
    truth = scanned_page(d, 0)
    scanned_page(d, 90)
    tp = d.new_page()
    tp.insert_text((72, 100), "A normal text page with real text that must stay untouched.", fontsize=12)
    scanned_page(d, 270)
    d.save(path, deflate=True)

    check("language data found", ocr.languages() == ["eng"], str(ocr.languages()))
    win = MainWindow()
    win.resize(1300, 900)
    win.show()
    win.open_path(path)
    QApplication.processEvents()
    v = win.view
    check("scanned document detected", ocr.looks_scanned(win.model.doc))
    check("banner offers Recognize Text", win.scan_banner.isVisible())
    win.find_edit.setText("Northwind")
    win._find_enter()
    check("search finds nothing before OCR", not v.search_hits)
    check("find suggests OCR", "Recognize Text" in win.status_msg.text(), win.status_msg.text()[:90])
    win.grab().save(os.path.join(OUT, "o1_banner.png"))

    doc = win.model.doc
    looks = [doc[i].get_pixmap(dpi=40).samples for i in range(len(doc))]
    text_page_before = doc[2].read_contents()

    # options dialog -> current page only
    from folio import dialogs as D

    def fake_exec(dlg):
        dlg.r_cur.setChecked(True)
        dlg._ok()
        return True
    D.OcrDialog.exec = fake_exec
    v.go_to_page(1)
    QApplication.processEvents()
    win.run_ocr()
    check("dialog: current page only", "Northwind" in doc[1].get_text() and not doc[0].get_text().strip())
    win.model_undo()
    doc = win.model.doc

    # cancel after the first page keeps that page
    from PySide6.QtWidgets import QProgressDialog
    real = QProgressDialog.wasCanceled
    calls = {"n": 0}

    def cancel_after_first(self):
        calls["n"] += 1
        return calls["n"] > 1  # cancel is checked once per page: page 1 runs, then Cancel
    QProgressDialog.wasCanceled = cancel_after_first
    win.run_ocr(pages=list(range(len(doc))))
    QProgressDialog.wasCanceled = real
    doc = win.model.doc
    done = [i for i in (0, 1, 3) if "Northwind" in doc[i].get_text()]
    check("cancel keeps finished pages only", done == [0], str(done))
    win.model_undo()
    doc = win.model.doc

    # the real thing: all pages, skipping pages that already have text
    win.run_ocr(pages=list(range(len(doc))))
    QApplication.processEvents()
    doc = win.model.doc
    for i in (0, 1, 3):
        txt = " ".join(doc[i].get_text().split())
        check(f"page {i + 1} text recognised", "Northwind Traders" in txt and "1,284.50" in txt)
    check("text page untouched", doc[2].read_contents() == text_page_before)
    check("pages look exactly the same", all(doc[i].get_pixmap(dpi=40).samples == looks[i] for i in range(len(doc))))
    n = v.search("Northwind Traders")
    check("search finds it on all 3 scanned pages", n == 3, str(n))
    hit = doc[1].search_for("Northwind Traders")[0] * doc[1].rotation_matrix
    off = (abs(hit.x0 - truth.x0) + abs(hit.x1 - truth.x1) + abs(hit.y0 - truth.y0) + abs(hit.y1 - truth.y1)) / 4
    check("highlight lines up with the scanned words (rotated page)", off < 3, f"{off:.1f}pt")
    v.search("")
    # select + copy on a rotated scanned page
    v.go_to_page(3)
    ws = v.words(3)
    k = next(j for j, w in enumerate(ws) if w[4] == "Billed")
    v.text_sel = (3, k, k + 4)
    sel = v.selected_text()
    check("select + copy works", sel.startswith("Billed to: Northwind Traders"), repr(sel))
    check("banner gone after OCR", not win.scan_banner.isVisible())
    v.go_to_page(1)
    QApplication.processEvents()
    win.grab().save(os.path.join(OUT, "o2_after.png"))

    win.model_undo()
    check("undo removes the text layer", not win.model.doc[0].get_text().strip())
    win.model_redo()
    check("redo brings it back", "Northwind" in win.model.doc[0].get_text())
    out = os.path.join(OUT, "scanned-ocr.pdf")
    win.model.save(out)
    r = fitz.open(out)
    check("saved file is searchable", all(r[i].search_for("Northwind Traders") for i in (0, 1, 3)))
    check("file size modest", os.path.getsize(out) < os.path.getsize(path) * 1.5,
          f"{os.path.getsize(path)} -> {os.path.getsize(out)}")
    r.close()
    win.model.dirty = False
    win.close()

    # the packaged app finds its language data and can OCR with its own runtime
    staged = os.path.join(ROOT, "dist", "FolioApp")
    if os.path.isdir(staged):
        py = os.path.join(staged, "runtime", "python.exe")
        code = ("import sys; sys.path.insert(0, r'%s'); import pymupdf as fitz; from folio import ocr; "
                "d = fitz.open(r'%s'); w = ocr.recognize(d[0]); print(ocr.languages(), len(w), "
                "any(t == 'Northwind' for _, t, *_ in w))") % (os.path.join(staged, "app"), path)
        r = subprocess.run([py, "-E", "-s", "-c", code], capture_output=True, text=True)
        check("staged app OCRs with its own runtime + data", "['eng']" in r.stdout and "True" in r.stdout,
              (r.stdout + r.stderr).strip()[-120:])

    fails = [x for x in results if not x[1]]
    print(f"\n{len(results) - len(fails)}/{len(results)} checks passed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
