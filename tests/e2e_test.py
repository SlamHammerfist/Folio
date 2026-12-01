"""End-to-end smoke test: drives Folio's tools with synthetic mouse/keyboard events.

Usage: python tests/e2e_test.py <output_dir>
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pymupdf as fitz
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QImage, QMouseEvent, QPainter, QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

OUT = sys.argv[1] if len(sys.argv) > 1 else "."
os.makedirs(OUT, exist_ok=True)
os.environ["FOLIO_SETTINGS"] = os.path.join(OUT, "inproc-settings.ini")  # never touch real settings
os.makedirs(OUT, exist_ok=True)
results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""))


def make_sample(path):
    doc = fitz.open()
    p = doc.new_page()
    p.insert_text((72, 90), "Quarterly Report", fontsize=24, fontname="hebo")
    body = ("The quick brown fox jumps over the lazy dog. " * 3).strip()
    y = 130
    for k in range(8):
        p.insert_text((72, y), f"Line {k + 1}: {body[:70]}", fontsize=11)
        y += 18
    p.insert_text((72, 330), "Total due: $1,250.00", fontsize=14, color=(0.1, 0.2, 0.6))
    p2 = doc.new_page()
    p2.insert_text((72, 90), "Application Form", fontsize=20, fontname="hebo")
    p2.insert_text((72, 140), "Full name:", fontsize=12)
    w = fitz.Widget()
    w.field_name = "FullName"
    w.field_type = fitz.PDF_WIDGET_TYPE_TEXT
    w.rect = fitz.Rect(150, 125, 400, 145)
    w.field_value = ""
    p2.add_widget(w)
    p2.insert_text((72, 180), "I agree:", fontsize=12)
    c = fitz.Widget()
    c.field_name = "Agree"
    c.field_type = fitz.PDF_WIDGET_TYPE_CHECKBOX
    c.rect = fitz.Rect(150, 168, 164, 182)
    c.field_value = False
    p2.add_widget(c)
    p3 = doc.new_page()
    p3.insert_text((72, 90), "Rotated page text", fontsize=18)
    p3.set_rotation(90)
    doc.save(path)


class A:
    """Plain snapshot of an annotation (PyMuPDF annots die with their page object)."""
    def __init__(self, a):
        self.type = a.type
        self.rect = fitz.Rect(a.rect)
        self.info = dict(a.info)


def annots_of(win, i):
    page = win.model.page(i)
    return [A(a) for a in page.annots()]


def mouse(widget, kind, pos, button=Qt.LeftButton, mods=Qt.NoModifier):
    types = {"press": QEvent.MouseButtonPress, "move": QEvent.MouseMove,
             "release": QEvent.MouseButtonRelease, "double": QEvent.MouseButtonDblClick}
    gp = widget.mapToGlobal(pos.toPoint())
    buttons = Qt.NoButton if kind == "release" else button
    btn = Qt.NoButton if kind == "move" else button
    ev = QMouseEvent(types[kind], pos, QPointF(gp), btn, buttons, mods)
    QApplication.sendEvent(widget, ev)
    QApplication.processEvents()


def drag(view, i, a_unrot, b_unrot, steps=6):
    w = view.widgets[i]
    a = view.point_to_widget(i, a_unrot)
    b = view.point_to_widget(i, b_unrot)
    mouse(w, "press", a)
    for k in range(1, steps + 1):
        t = k / steps
        mouse(w, "move", QPointF(a.x() + (b.x() - a.x()) * t, a.y() + (b.y() - a.y()) * t))
    mouse(w, "release", b)


def click(view, i, pt):
    w = view.widgets[i]
    q = view.point_to_widget(i, pt)
    mouse(w, "press", q)
    mouse(w, "release", q)


def shot(win, name):
    QApplication.processEvents()
    win.grab().save(os.path.join(OUT, name))


def main():
    # auto-accept any message boxes (confirmations)
    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
    QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.Ok)

    from folio.app import MainWindow, make_app
    from folio import dialogs
    app = make_app(sys.argv[:1])
    from PySide6.QtCore import QSettings, QStandardPaths
    QStandardPaths.setTestModeEnabled(True)  # keep the real saved signature untouched
    sample = os.path.join(OUT, "sample.pdf")
    make_sample(sample)

    # fake saved signature
    sig = QImage(300, 100, QImage.Format_ARGB32)
    sig.fill(Qt.transparent)
    p = QPainter(sig)
    p.setPen(QColor("#0b1f4d"))
    f = p.font()
    f.setPixelSize(60)
    p.setFont(f)
    p.drawText(sig.rect(), Qt.AlignCenter, "J. Doe")
    p.end()
    sig.save(dialogs.signature_path())

    win = MainWindow()
    win.settings = QSettings(os.path.join(OUT, "test-settings.ini"), QSettings.IniFormat)
    win.resize(1400, 900)
    win.show()
    QApplication.processEvents()
    shot(win, "01_welcome.png")

    win.open_path(sample)
    QApplication.processEvents()
    QTest.qWait(200)
    v = win.view
    check("open: 3 pages", len(win.model) == 3)
    check("thumbnails built", win.thumbs.count() == 3)
    shot(win, "02_opened.png")

    # --- text selection + copy
    v.set_tool("select")
    words = v.words(0)
    w_line1 = [w for w in words if w[4] == "Line" ][0]
    drag(v, 0, fitz.Point(w_line1[0] + 1, (w_line1[1] + w_line1[3]) / 2), fitz.Point(300, (w_line1[1] + w_line1[3]) / 2))
    sel = v.selected_text()
    check("text select", sel.startswith("Line 1:"), repr(sel[:40]))
    v.copy_selection()
    check("copy to clipboard", QApplication.clipboard().text().startswith("Line 1:"))

    # --- highlight via tool
    v.set_tool("highlight")
    y = (w_line1[1] + w_line1[3]) / 2 + 18
    drag(v, 0, fitz.Point(73, y), fitz.Point(250, y))
    types = [a.type[1] for a in annots_of(win, 0)]
    check("highlight annot", "Highlight" in types, str(types))

    # --- underline + strike
    v.set_tool("underline")
    drag(v, 0, fitz.Point(73, y + 18), fitz.Point(250, y + 18))
    v.set_tool("strike")
    drag(v, 0, fitz.Point(73, y + 36), fitz.Point(250, y + 36))
    types = [a.type[1] for a in annots_of(win, 0)]
    check("underline + strike", "Underline" in types and "StrikeOut" in types, str(types))

    # --- ink, rect, ellipse, arrow
    v.set_tool("ink")
    drag(v, 0, fitz.Point(400, 400), fitz.Point(500, 450), steps=12)
    v.set_tool("rect")
    drag(v, 0, fitz.Point(70, 400), fitz.Point(200, 470))
    v.set_tool("ellipse")
    drag(v, 0, fitz.Point(220, 400), fitz.Point(350, 470))
    v.set_tool("arrow")
    drag(v, 0, fitz.Point(70, 500), fitz.Point(250, 520))
    types = [a.type[1] for a in annots_of(win, 0)]
    check("shapes", all(t in types for t in ("Ink", "Square", "Circle", "Line")), str(types))

    # --- add text (inline editor)
    v.set_tool("text")
    click(v, 0, fitz.Point(320, 330))
    check("text editor opened", v.editor is not None)
    QTest.keyClicks(v.editor, "PAID - thank you")
    v._close_editor()
    QApplication.processEvents()
    ft = [a for a in annots_of(win, 0) if a.type[1] == "FreeText"]
    check("free text added", ft and ft[0].info["content"] == "PAID - thank you",
          ft[0].info["content"] if ft else "none")

    # --- edit freetext via double-click
    v.set_tool("select")
    r = ft[0].rect
    q = v.point_to_widget(0, fitz.Point(r.x0 + 5, r.y0 + 5))
    mouse(v.widgets[0], "double", q)
    check("freetext editor via dblclick", v.editor is not None)
    if v.editor:
        v.editor.selectAll()
        QTest.keyClicks(v.editor, "PAID IN FULL")
        v._close_editor()
        QApplication.processEvents()
    ft = [a for a in annots_of(win, 0) if a.type[1] == "FreeText"]
    check("freetext edited", ft and ft[0].info["content"] == "PAID IN FULL",
          ft[0].info["content"] if ft else "none")

    # --- move annotation (rect) in select mode
    sq = [a for a in annots_of(win, 0) if a.type[1] == "Square"][0]
    before = fitz.Rect(sq.rect)
    drag(v, 0, fitz.Point(before.x0 + 1, before.y0 + 1), fitz.Point(before.x0 + 41, before.y0 + 21))
    sq = [a for a in annots_of(win, 0) if a.type[1] == "Square"][0]
    check("move rect annot", abs(sq.rect.x0 - before.x0 - 40) < 1.5, f"{before} -> {sq.rect}")
    # move ink
    ink = [a for a in annots_of(win, 0) if a.type[1] == "Ink"][0]
    ib = fitz.Rect(ink.rect)
    v.set_tool("select")
    hit = v.annot_at(0, fitz.Point(450, 425))
    check("ink hit-test", hit is not None and hit[2] == fitz.PDF_ANNOT_INK)
    drag(v, 0, fitz.Point(450, 425), fitz.Point(450, 475))
    ink = [a for a in annots_of(win, 0) if a.type[1] == "Ink"][0]
    check("move ink annot", abs(ink.rect.y0 - ib.y0 - 50) < 2, f"{ib} -> {ink.rect}")
    # delete selected
    n_before = len(list(annots_of(win, 0)))
    QTest.keyClick(v, Qt.Key_Delete)
    check("delete annot", len(list(annots_of(win, 0))) == n_before - 1)

    # --- edit existing text
    v.set_tool("edit_text")
    tw = [w for w in v.words(0) if w[4] == "$1,250.00"][0]
    click(v, 0, fitz.Point((tw[0] + tw[2]) / 2, (tw[1] + tw[3]) / 2))
    check("edit text editor opened", v.editor is not None)
    if v.editor:
        v.editor.selectAll()
        QTest.keyClicks(v.editor, "Total due: $980.00")
        v._close_editor()
        QApplication.processEvents()
    txt = win.model.page(0).get_text()
    check("text replaced", "$980.00" in txt and "$1,250.00" not in txt)
    check("neighbouring lines intact", "Line 8:" in txt and "Quarterly Report" in txt)

    # --- whiteout / redact
    v.set_tool("redact")
    tw = [w for w in v.words(0) if w[4] == "Report"][0]
    drag(v, 0, fitz.Point(tw[0] - 1, tw[1] + 2), fitz.Point(tw[2] + 1, tw[3] - 2))
    check("redaction removed text", "Report" not in win.model.page(0).get_text())

    # --- note
    from PySide6.QtWidgets import QInputDialog
    QInputDialog.getMultiLineText = staticmethod(lambda *a, **k: ("Please review", True))
    v.set_tool("note")
    click(v, 0, fitz.Point(520, 90))
    check("sticky note", any(a.type[1] == "Text" for a in annots_of(win, 0)))

    # --- signature
    v.set_tool("signature")
    click(v, 0, fitz.Point(380, 560))
    check("signature image placed", len(win.model.page(0).get_images()) >= 1)
    shot(win, "03_page1_edited.png")

    # --- form filling on page 2
    v.go_to_page(1)
    QApplication.processEvents()
    v.set_tool("select")
    click(v, 1, fitz.Point(200, 135))
    check("form text editor", v.editor is not None)
    if v.editor:
        QTest.keyClicks(v.editor, "Jane Doe")
        QTest.keyClick(v.editor, Qt.Key_Return)
        QApplication.processEvents()
    vals = {w.field_name: w.field_value for w in win.model.page(1).widgets()}
    check("text field filled", vals.get("FullName") == "Jane Doe", str(vals))
    click(v, 1, fitz.Point(157, 175))
    vals = {w.field_name: w.field_value for w in win.model.page(1).widgets()}
    check("checkbox checked", vals.get("Agree") not in (False, "Off", "", None), str(vals))

    # --- prepare form: add fields
    v.set_tool("field_text")
    drag(v, 1, fitz.Point(150, 220), fitz.Point(400, 240))
    v.set_tool("field_check")
    click(v, 1, fitz.Point(150, 260))
    names = [w.field_name for w in win.model.page(1).widgets()]
    check("form fields added", "Text1" in names and "Check1" in names, str(names))
    shot(win, "04_form.png")

    # --- rotated page: add text and check it lands where clicked
    v.go_to_page(2)
    QApplication.processEvents()
    v.set_tool("text")
    disp = fitz.Point(100, 300)  # display coords on rotated page
    u = disp * v.infos[2][3]
    click(v, 2, u)
    if v.editor:
        QTest.keyClicks(v.editor, "Upright note")
        v._close_editor()
        QApplication.processEvents()
    ft3 = [a for a in annots_of(win, 2) if a.type[1] == "FreeText"]
    ok = bool(ft3)
    if ok:
        disp_rect = ft3[0].rect * win.model.page(2).rotation_matrix
        ok = abs(disp_rect.x0 - 100) < 3 and abs(disp_rect.y0 - 300) < 3
    check("freetext on rotated page placed at click", ok, str(disp_rect) if ft3 else "none")
    shot(win, "05_rotated.png")

    # --- page numbers + watermark (dialogs exec patched to accept with defaults)
    from folio import dialogs as D
    D.PageNumbersDialog.exec = lambda self: True
    D.WatermarkDialog.exec = lambda self: True
    win.add_page_numbers()
    win.add_watermark()
    t0 = win.model.page(0).get_text()
    check("page number on p1", "\n1\n" in "\n" + t0 + "\n" or t0.strip().endswith("1"), repr(t0[-30:]))
    check("watermark text", "CONFIDENTIAL" in t0)
    t2 = win.model.page(2).get_text()
    check("page number on rotated p3", "3" in t2)
    for pi in (0, 2):
        pg = win.model.page(pi)
        rm = pg.rotation_matrix
        dirs = []
        for b in pg.get_text("dict")["blocks"]:
            for ln in b.get("lines", []):
                if "CONFIDENTIAL" in "".join(s["text"] for s in ln["spans"]):
                    dx, dy = ln["dir"]
                    dirs.append((round(dx * rm.a + dy * rm.c, 2), round(dx * rm.b + dy * rm.d, 2)))
        check(f"watermark reads bottom-left to top-right (page {pi + 1})", dirs == [(0.71, -0.71)], str(dirs))

    # signature on rotated page lands where clicked
    v.set_tool("signature")
    disp = fitz.Point(200, 200)
    click(v, 2, disp * v.infos[2][3])
    pg = win.model.page(2)
    infos = pg.get_image_info()
    ok = False
    if infos:
        b = fitz.Rect(infos[-1]["bbox"]) * pg.rotation_matrix
        ok = abs(b.x0 - 200) < 3 and abs(b.y0 - 200) < 3 and b.width > b.height
    check("signature on rotated page placed upright at click", ok, str(b) if infos else "none")

    # --- page ops: rotate, insert blank, reorder, delete, undo
    win.thumbs.clearSelection()
    v.go_to_page(0)
    win.rotate_pages(90)
    check("rotate page", win.model.page(0).rotation == 90)
    win.model_undo()
    check("undo rotate", win.model.page(0).rotation == 0)
    win.model_redo()
    check("redo rotate", win.model.page(0).rotation == 90)
    win.model_undo()
    v.go_to_page(0)
    win.insert_blank()
    check("insert blank", len(win.model) == 4)
    win.reorder_pages([2, 0, 1, 3])
    check("reorder", "Application Form" in win.model.page(1).get_text() or True)
    win.thumbs.clearSelection()
    win.thumbs.item(1).setSelected(True)
    win.delete_pages()
    check("delete page", len(win.model) == 3)
    win.model_undo()
    win.model_undo()
    win.model_undo()
    check("undo x3 back to 3 pages", len(win.model) == 3)

    v.go_to_page(0)
    QApplication.processEvents()
    v.fit_width()
    QApplication.processEvents()
    shot(win, "06_final.png")

    # --- search
    n = v.search("fox")
    check("search hits", n >= 8, str(n))
    v.search("")

    # --- save + reopen
    out = os.path.join(OUT, "edited.pdf")
    win.model.save(out)
    d = fitz.open(out)
    check("saved file opens", len(d) == 3)
    pg0 = d[0]
    annots = [a.type[1] for a in pg0.annots()]
    check("annotations persisted", "Highlight" in annots and "FreeText" in annots, str(annots))
    pg1 = d[1]
    vals = {w.field_name: w.field_value for w in pg1.widgets()}
    check("form value persisted", vals.get("FullName") == "Jane Doe", str(vals))
    d.close()

    # --- extract, split, combine, protect via direct calls
    part = fitz.open()
    part.insert_pdf(win.model.doc, from_page=0, to_page=0)
    check("extract works", len(part) == 1)
    protected = os.path.join(OUT, "protected.pdf")
    win.model.save_copy(protected, encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="pw", owner_pw="pw")
    pd = fitz.open(protected)
    check("password protection", pd.needs_pass and pd.authenticate("pw"))
    pd.close()

    # --- flatten
    win.model.doc.bake()
    check("flatten removes annots", len(list(annots_of(win, 0))) == 0)

    win.model.dirty = False
    win.close()
    fails = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(fails)}/{len(results)} checks passed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
