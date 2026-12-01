"""Tests paragraph-level Edit Text: reflow, hard line breaks, alignment, neighbours untouched.

Usage: python tests/paragraph_test.py <output_dir>
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pymupdf as fitz
from PySide6.QtCore import QEvent, QPointF, QSettings, QStandardPaths, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

OUT = sys.argv[1] if len(sys.argv) > 1 else "."
os.makedirs(OUT, exist_ok=True)
os.environ["FOLIO_SETTINGS"] = os.path.join(OUT, "inproc-settings.ini")  # never touch real settings
os.makedirs(OUT, exist_ok=True)
results = []

PARA = ("Folio lets you change whole paragraphs, not just single lines. When you add or remove "
        "words, the text wraps again inside the original column so the layout stays tidy and "
        "readable for whoever opens the document next.")


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""))


def make_sample(path):
    doc = fitz.open()
    p = doc.new_page()
    p.insert_text((72, 80), "Paragraph Test", fontsize=20, fontname="hebo")
    p.insert_textbox(fitz.Rect(72, 100, 372, 220), PARA, fontsize=11, fontname="helv", align=0)
    p.insert_textbox(fitz.Rect(72, 240, 372, 320), "Jane Smith\n12 Oak Street\nSpringfield", fontsize=11, fontname="tiro")
    p.insert_textbox(fitz.Rect(36, 340, p.rect.width - 36, 400), "Centered Title Line", fontsize=16, fontname="hebo",
                     align=fitz.TEXT_ALIGN_CENTER)
    p.insert_text((400, 120), "Side note", fontsize=9)
    doc.save(path)


def mouse(widget, kind, pos):
    types = {"press": QEvent.MouseButtonPress, "release": QEvent.MouseButtonRelease}
    gp = widget.mapToGlobal(pos.toPoint())
    btns = Qt.NoButton if kind == "release" else Qt.LeftButton
    QApplication.sendEvent(widget, QMouseEvent(types[kind], pos, QPointF(gp), Qt.LeftButton, btns, Qt.NoModifier))
    QApplication.processEvents()


def click(v, i, pt):
    q = v.point_to_widget(i, pt)
    mouse(v.widgets[i], "press", q)
    mouse(v.widgets[i], "release", q)


def word_center(v, i, word):
    w = [w for w in v.words(i) if w[4] == word][0]
    return fitz.Point((w[0] + w[2]) / 2, (w[1] + w[3]) / 2)


def main():
    QMessageBox.warning = staticmethod(lambda *a, **k: print("WARNING DIALOG:", a[2] if len(a) > 2 else a))
    from folio.app import MainWindow, make_app
    app = make_app(sys.argv[:1])
    QStandardPaths.setTestModeEnabled(True)
    sample = os.path.join(OUT, "para.pdf")
    make_sample(sample)
    win = MainWindow()
    win.settings = QSettings(os.path.join(OUT, "t.ini"), QSettings.IniFormat)
    win.resize(1300, 900)
    win.show()
    win.open_path(sample)
    QApplication.processEvents()
    v = win.view
    global ORIG_BASELINE
    ORIG_BASELINE = [ln for b in win.model.page(0).get_text("dict")["blocks"] for ln in b.get("lines", [])
                     if "Folio lets" in "".join(s["text"] for s in ln["spans"])][0]["spans"][0]["origin"][1]
    v.set_tool("edit_text")

    # 1) whole paragraph opens in the editor, reflowed as one paragraph
    click(v, 0, word_center(v, 0, "paragraphs,"))
    ed = v.editor
    check("paragraph editor opened", ed is not None)
    check("editor holds whole paragraph as one flowing text", ed and ed.toPlainText() == PARA,
          repr(ed.toPlainText()[:80]) if ed else "")
    win.grab().save(os.path.join(OUT, "p1_editing.png"))
    # add a sentence and change a word
    new = PARA.replace("tidy", "clean") + " This extra sentence was added to test that longer text wraps onto more lines."
    ed.selectAll()
    QTest.keyClicks(ed, new)
    v._close_editor()
    QApplication.processEvents()
    page = win.model.page(0)
    text = " ".join(page.get_text().split())
    check("new paragraph text present", "clean and readable" in text and "This extra sentence was added" in text)
    check("old word gone", "tidy" not in text)
    # wrapped within original column
    # only this paragraph's lines (extraction may group nearby text into the same block)
    para_lines = [ln for b in page.get_text("dict")["blocks"] for ln in b.get("lines", [])
                  if 70 < ln["bbox"][0] < 80 and 95 < ln["bbox"][1] < 235]
    box = fitz.Rect(para_lines[0]["bbox"])
    for ln in para_lines:
        box |= fitz.Rect(ln["bbox"])
    check("reflowed text stays in its column", box.x0 >= 71 and box.x1 <= 375, str(box.round()))
    first = para_lines[0]["spans"][0]
    orig_first_baseline = ORIG_BASELINE
    check("first baseline preserved", abs(first["origin"][1] - orig_first_baseline) < 1.0,
          f"{first['origin'][1]:.1f} vs {orig_first_baseline:.1f}")
    check("font size preserved", all(abs(s["size"] - 11) < 0.1 for ln in para_lines for s in ln["spans"]))
    blk = {"lines": para_lines}
    check("neighbours intact", "Side note" in page.get_text() and "Paragraph Test" in page.get_text()
          and "Jane Smith" in page.get_text())
    nlines = len(blk["lines"])
    check("paragraph grew to more lines", nlines >= 5, str(nlines))

    # 2) hard line breaks preserved (address block)
    click(v, 0, word_center(v, 0, "Oak"))
    ed = v.editor
    check("address keeps line breaks", ed and ed.toPlainText() == "Jane Smith\n12 Oak Street\nSpringfield",
          repr(ed.toPlainText()) if ed else "")
    ed.selectAll()
    QTest.keyClicks(ed, "Jane Smith")
    QTest.keyClick(ed, Qt.Key_Return)          # Enter = new line in paragraph mode
    QTest.keyClicks(ed, "98 Elm Avenue")
    QTest.keyClick(ed, Qt.Key_Return)
    QTest.keyClicks(ed, "Shelbyville")
    QTest.keyClick(ed, Qt.Key_Return, Qt.ControlModifier)  # Ctrl+Enter = done
    QApplication.processEvents()
    check("Ctrl+Enter commits", v.editor is None)
    page = win.model.page(0)
    addr = [b for b in page.get_text("dict")["blocks"] if "Elm" in str(b)]
    lines = ["".join(s["text"] for s in ln["spans"]).strip() for ln in addr[0]["lines"]] if addr else []
    check("address edited with 3 lines", lines == ["Jane Smith", "98 Elm Avenue", "Shelbyville"], str(lines))
    check("serif font kept (Times or its metric twin)", addr and any(n in addr[0]["lines"][0]["spans"][0]["font"] for n in ("Times", "NimbusRoman")),
          addr[0]["lines"][0]["spans"][0]["font"] if addr else "")

    # 3) centered text stays centered
    click(v, 0, word_center(v, 0, "Title"))
    ed = v.editor
    ed.selectAll()
    QTest.keyClicks(ed, "A Much Longer Centered Title")
    v._close_editor()
    QApplication.processEvents()
    page = win.model.page(0)
    t = [b for b in page.get_text("dict")["blocks"] if "Much Longer" in str(b)]
    ok = False
    if t:
        b = fitz.Rect(t[0]["bbox"])
        ok = abs((b.x0 + b.x1) / 2 - page.rect.width / 2) < 3
    check("centered title re-centered", ok, str(fitz.Rect(t[0]["bbox"]).round()) if t else "none")
    check("bold kept", t and "Bold" in t[0]["lines"][0]["spans"][0]["font"], t[0]["lines"][0]["spans"][0]["font"] if t else "")

    # 4) Esc cancels without changes
    before = page.get_text()
    click(v, 0, word_center(v, 0, "Side"))
    QTest.keyClicks(v.editor, "XXXX")
    QTest.keyClick(v.editor, Qt.Key_Escape)
    QApplication.processEvents()
    check("Esc cancels", win.model.page(0).get_text() == before)

    # 5) undo restores original paragraph
    for _ in range(3):
        win.model_undo()
    check("undo restores original", "tidy" in " ".join(win.model.page(0).get_text().split()))
    win.model_redo()
    win.model_redo()
    win.model_redo()
    v.go_to_page(0)
    QApplication.processEvents()
    win.grab().save(os.path.join(OUT, "p2_after.png"))

    win.model.dirty = False
    win.close()
    fails = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(fails)}/{len(results)} checks passed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
