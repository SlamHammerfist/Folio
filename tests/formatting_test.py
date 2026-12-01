"""Edit Text keeps formatting: per-word bold/italic/colour/size, original fonts, Ctrl+B/I/U.

Usage: python tests/formatting_test.py <output_dir>
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pymupdf as fitz
from PySide6.QtCore import QEvent, QPointF, QSettings, QStandardPaths, Qt
from PySide6.QtGui import QMouseEvent, QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

OUT = sys.argv[1] if len(sys.argv) > 1 else "."
os.makedirs(OUT, exist_ok=True)
os.environ["FOLIO_SETTINGS"] = os.path.join(OUT, "inproc-settings.ini")  # never touch real settings
os.makedirs(OUT, exist_ok=True)
FONTS = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""))


def make_sample(path):
    doc = fitz.open()
    page = doc.new_page()
    reg = fitz.Font(fontfile=os.path.join(FONTS, "georgia.ttf"))
    bold = fitz.Font(fontfile=os.path.join(FONTS, "georgiab.ttf"))
    ital = fitz.Font(fontfile=os.path.join(FONTS, "georgiai.ttf"))
    # one line built from differently styled pieces, like a word processor export
    pieces = [("The contract is ", reg, 11, (0, 0, 0)), ("binding", bold, 11, (0, 0, 0)),
              (" from the ", reg, 11, (0, 0, 0)), ("signing date", ital, 11, (0, 0, 0)),
              (" and the fee is ", reg, 11, (0, 0, 0)), ("due now", reg, 11, (0.8, 0, 0)),
              (" for ", reg, 11, (0, 0, 0)), ("ACME", bold, 14, (0.1, 0.2, 0.6)), (".", reg, 11, (0, 0, 0))]
    x = 72
    for text, font, size, color in pieces:
        tw = fitz.TextWriter(page.rect, color=color)
        tw.append((x, 120), text, font=font, fontsize=size)
        x = tw.last_point.x
        tw.write_text(page)
    page.insert_text((72, 300), "Unrelated text below.", fontsize=11)
    doc.subset_fonts()  # like real PDFs: fonts only contain the characters used
    doc.save(path, garbage=3, deflate=True)


def mouse(widget, kind, pos):
    types = {"press": QEvent.MouseButtonPress, "release": QEvent.MouseButtonRelease}
    gp = widget.mapToGlobal(pos.toPoint())
    btns = Qt.NoButton if kind == "release" else Qt.LeftButton
    QApplication.sendEvent(widget, QMouseEvent(types[kind], pos, QPointF(gp), Qt.LeftButton, btns, Qt.NoModifier))
    QApplication.processEvents()


def click_word(v, word):
    w = [w for w in v.words(0) if w[4].startswith(word)][0]
    q = v.point_to_widget(0, fitz.Point((w[0] + w[2]) / 2, (w[1] + w[3]) / 2))
    mouse(v.widgets[0], "press", q)
    mouse(v.widgets[0], "release", q)


def spans(page, y0=90, y1=200):
    out = []
    for b in page.get_text("dict", clip=fitz.Rect(0, y0, page.rect.width, y1))["blocks"]:
        for ln in b.get("lines", []):
            for s in ln["spans"]:
                if s["text"].strip():
                    out.append(s)
    return out


def span_with(page, text):
    return next((s for s in spans(page) if text in s["text"].replace(" ", " ")), None)


def select_word(ed, word):
    doc_text = ed.toPlainText()
    k = doc_text.index(word)
    c = ed.textCursor()
    c.setPosition(k)
    c.setPosition(k + len(word), QTextCursor.KeepAnchor)
    ed.setTextCursor(c)


def main():
    QMessageBox.warning = staticmethod(lambda *a, **k: print("WARNING DIALOG:", a[2] if len(a) > 2 else a))
    from folio.app import MainWindow, make_app
    app = make_app(sys.argv[:1])
    QStandardPaths.setTestModeEnabled(True)
    sample = os.path.join(OUT, "formatted.pdf")
    make_sample(sample)
    size_before = os.path.getsize(sample)
    win = MainWindow()
    win.settings = QSettings(os.path.join(OUT, "t.ini"), QSettings.IniFormat)
    win.resize(1300, 900)
    win.show()
    win.open_path(sample)
    QApplication.processEvents()
    v = win.view
    page = win.model.page(0)
    orig = {s["text"].replace(" ", " ").strip(): s for s in spans(page)}
    print("original spans:", [(k, s["font"], s["size"], f"{s['color']:06x}") for k, s in orig.items()])

    # --- 1. editor shows the formatting
    v.set_tool("edit_text")
    click_word(v, "contract")
    ed = v.editor
    check("rich editor opened", ed is not None and ed.__class__.__name__ == "RichParagraphEditor")
    fmt_at = lambda word: (ed.document().find(word).charFormat())
    check("editor shows bold word as bold", fmt_at("binding").font().bold())
    check("editor shows italic word as italic", fmt_at("signing").font().italic())
    check("editor shows red word in red", fmt_at("due now").foreground().color().name() == "#cc0000",
          fmt_at("due now").foreground().color().name())
    check("editor shows larger word larger", fmt_at("ACME").font().pixelSize() > fmt_at("contract").font().pixelSize())
    win.grab().save(os.path.join(OUT, "f1_editor.png"))

    # --- 2. change one plain word; everything else keeps its style
    select_word(ed, "contract")
    QTest.keyClicks(ed, "agreement")
    v._close_editor()
    QApplication.processEvents()
    page = win.model.page(0)
    txt = " ".join(page.get_text().replace(" ", " ").split())
    check("edit applied", "The agreement is binding" in txt, txt[:80])
    s = span_with(page, "binding")
    check("bold word still bold Georgia", s and "Georgia" in s["font"] and "Bold" in s["font"], s and s["font"])
    s = span_with(page, "signing")
    check("italic word still italic Georgia", s and "Georgia" in s["font"] and "Italic" in s["font"], s and s["font"])
    s = span_with(page, "due now")
    check("red word still red", s and s["color"] == orig["due now"]["color"], s and f"{s['color']:06x}")
    s = span_with(page, "ACME")
    check("large word keeps size + colour", s and abs(s["size"] - 14) < 0.1 and s["color"] == orig["ACME"]["color"],
          s and f"{s['size']} {s['color']:06x}")
    s = span_with(page, "agreement")
    check("new word uses the original regular font", s and "Georgia" in s["font"] and "Bold" not in s["font"]
          and abs(s["size"] - 11) < 0.1, s and s["font"])
    first = spans(page)[0]
    check("first baseline unchanged", abs(first["origin"][1] - 120) < 0.6, str(first["origin"][1]))
    check("left edge unchanged (no drift)", abs(first["origin"][0] - 72) < 0.3, str(first["origin"][0]))
    check("other text untouched", "Unrelated text below." in page.get_text())

    # --- 3. Ctrl+B / Ctrl+I / Ctrl+U on words, plus a character the subset font lacks
    click_word(v, "agreement")
    ed = v.editor
    select_word(ed, "fee")
    QTest.keyClick(ed, Qt.Key_B, Qt.ControlModifier)
    select_word(ed, "date")
    QTest.keyClick(ed, Qt.Key_I, Qt.ControlModifier)  # italic -> upright
    select_word(ed, "from")
    QTest.keyClick(ed, Qt.Key_U, Qt.ControlModifier)
    select_word(ed, "now")
    # (QTest.keyClicks crashes Qt on "ü" even in a stock QTextEdit, so insert it like typing/pasting does)
    ed.insertPlainText("now (Qz§ü)")  # Q, z, §, ü are not in the subset font
    QTest.keyClick(ed, Qt.Key_Return, Qt.ControlModifier)
    QApplication.processEvents()
    page = win.model.page(0)
    s = span_with(page, "fee")
    check("Ctrl+B made word bold (Georgia Bold)", s and "Georgia" in s["font"] and "Bold" in s["font"], s and s["font"])
    s = span_with(page, "date")
    check("Ctrl+I made italic word upright", s and "Italic" not in s["font"] and "Georgia" in s["font"], s and s["font"])
    s = span_with(page, "(Qz§ü)")
    check("missing characters filled from installed Georgia", s and "Georgia" in s["font"], s and s["font"])
    check("characters render (not dropped)", "(Qz§ü)" in page.get_text().replace(" ", " "))
    has_line = any(abs(d["rect"].height) < 2 for d in page.get_drawings()) if hasattr(page, "get_drawings") else True
    check("Ctrl+U drew an underline", has_line)
    first = spans(page)[0]
    check("left edge still unchanged after 2nd edit", abs(first["origin"][0] - 72) < 0.3, str(first["origin"][0]))
    win.grab().save(os.path.join(OUT, "f2_after.png"))

    # --- 4. undo restores the original exactly
    win.model_undo()
    win.model_undo()
    page = win.model.page(0)
    check("undo restores original", "The contract is binding" in " ".join(page.get_text().replace(" ", " ").split()))

    # --- 5. file size stays sensible
    win.model_redo()
    win.model_redo()
    out = os.path.join(OUT, "formatted-edited.pdf")
    win.model.save(out)
    size_after = os.path.getsize(out)
    check("saved file size reasonable", size_after < size_before * 2.5, f"{size_before} -> {size_after} bytes")

    win.model.dirty = False
    win.close()
    fails = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(fails)}/{len(results)} checks passed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
