"""Find next / previous: buttons, F3 / Shift+F3, Enter, wrap-around, counter, page jumps.

Usage: python tests/find_test.py <output_dir>
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
OUT = os.path.normpath(os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "."))
os.makedirs(OUT, exist_ok=True)
os.environ["FOLIO_SETTINGS"] = os.path.join(OUT, "inproc-settings.ini")  # never touch real settings
os.environ["FOLIO_INSTANCE"] = f"Folio-test-{os.getpid()}"

import pymupdf as fitz
from PySide6.QtCore import QStandardPaths, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""))


def main():
    from folio.app import MainWindow, make_app
    app = make_app(sys.argv[:1])
    QStandardPaths.setTestModeEnabled(True)
    path = os.path.join(OUT, "find.pdf")
    d = fitz.open()
    # 'apple' x2 on page 1, x1 on page 3, x2 on page 5  -> 5 matches; 'pear' once
    texts = ["apple pie and apple juice", "nothing here", "an apple a day", "still nothing", "apple tart, apple cake. pear"]
    for t in texts:
        d.new_page().insert_text((72, 100), t, fontsize=14)
    d.save(path)

    win = MainWindow()
    win.resize(1300, 850)
    win.show()
    check("next/previous disabled with no document", not win.act_find_next.isEnabled())
    win.open_path(path)
    QApplication.processEvents()
    v = win.view
    check("disabled while search box is empty", not win.act_find_next.isEnabled() and not win.act_find_prev.isEnabled())

    win.find_edit.setText("apple")
    check("enabled once text is typed", win.act_find_next.isEnabled() and win.act_find_prev.isEnabled())
    check("buttons sit next to the search box", win.main_tb.widgetForAction(win.act_find_next) is not None
          and win.main_tb.widgetForAction(win.act_find_prev) is not None)

    win.act_find_next.trigger()  # first press runs the search
    check("first Next runs the search", len(v.search_hits) == 5 and v.search_index == 0)
    check("counter shows 1 of 5", win.find_label.text().strip() == "1 of 5", win.find_label.text())

    seq = []
    for _ in range(5):
        win.act_find_next.trigger()
        seq.append((v.search_index, v.search_hits[v.search_index][0]))
    check("Next steps through all matches and wraps", [s[0] for s in seq] == [1, 2, 3, 4, 0], str(seq))
    check("matches on the right pages", [s[1] for s in seq] == [0, 2, 4, 4, 0], str(seq))
    check("counter follows", win.find_label.text().strip() == "1 of 5", win.find_label.text())

    win.act_find_prev.trigger()
    check("Previous wraps to the last match", v.search_index == 4 and win.find_label.text().strip() == "5 of 5")
    QApplication.processEvents()
    pg, rect = v.search_hits[v.search_index]
    r = v.rect_to_widget(pg, rect).translated(v.widgets[pg].pos())
    top, bottom = v.verticalScrollBar().value(), v.verticalScrollBar().value() + v.viewport().height()
    check("view scrolled to show that match", pg == 4 and top <= r.top() and r.bottom() <= bottom,
          f"page {pg + 1}, match y {r.top():.0f}-{r.bottom():.0f}, view {top}-{bottom}")
    win.act_find_prev.trigger()
    win.act_find_prev.trigger()
    check("Previous steps back", v.search_index == 2 and win.find_label.text().strip() == "3 of 5")

    # keyboard: F3 / Shift+F3 from the page view, Enter / Shift+Enter in the box
    v.setFocus()
    QTest.keyClick(win, Qt.Key_F3)
    check("F3 = next", v.search_index == 3, str(v.search_index))
    QTest.keyClick(win, Qt.Key_F3, Qt.ShiftModifier)
    check("Shift+F3 = previous", v.search_index == 2, str(v.search_index))
    win.find_edit.setFocus()
    QTest.keyClick(win.find_edit, Qt.Key_Return)
    check("Enter = next", v.search_index == 3)
    QTest.keyClick(win.find_edit, Qt.Key_Return, Qt.ShiftModifier)
    check("Shift+Enter = previous", v.search_index == 2)

    # new text -> new search on the next press
    win.find_edit.setText("pear")
    check("counter clears when the text changes", win.find_label.text().strip() == "")
    win.act_find_next.trigger()
    check("new text searched on Next", len(v.search_hits) == 1 and win.find_label.text().strip() == "1 of 1")
    win.act_find_next.trigger()
    check("single match stays put", v.search_index == 0)

    win.find_edit.setText("banana")
    win.act_find_next.trigger()
    check("no matches reported", win.find_label.text().strip() == "No matches" and not v.search_hits)
    check("next/previous disabled with no matches", not win.act_find_next.isEnabled())
    win.find_edit.setText("")
    check("clearing the box clears highlights", not v.search_hits and not win.act_find_next.isEnabled())

    # Shift+F3 on a fresh search starts from the match before the current page
    win.find_edit.setText("apple")
    v.go_to_page(3)
    QApplication.processEvents()
    win.act_find_prev.trigger()
    check("fresh Previous starts before the current page", v.search_hits[v.search_index][0] == 2,
          str(v.search_hits[v.search_index][0]))

    # per tab
    path2 = os.path.join(OUT, "find2.pdf")
    d2 = fitz.open()
    d2.new_page().insert_text((72, 100), "apple apple apple", fontsize=14)
    d2.save(path2)
    win.open_path(path2)
    QApplication.processEvents()
    check("switching tabs resets the counter", win.find_label.text().strip() == "")
    win.act_find_next.trigger()
    check("search runs in the new tab", len(win.view.search_hits) == 3 and win.find_label.text().strip() == "1 of 3",
          f"{len(win.view.search_hits)} hits, label {win.find_label.text().strip()!r}, tab {win.model.title}")
    win.grab().save(os.path.join(OUT, "find.png"))

    win.close()
    fails = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(fails)}/{len(results)} checks passed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
