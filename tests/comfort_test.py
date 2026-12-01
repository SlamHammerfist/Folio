"""Reading comfort: page layouts, full screen, search options and the results list.

Usage: python tests/comfort_test.py <output_dir>
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
OUT = os.path.normpath(os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "."))
os.makedirs(OUT, exist_ok=True)
SETTINGS = os.path.join(OUT, "inproc-settings.ini")
if os.path.exists(SETTINGS):
    os.remove(SETTINGS)
os.environ["FOLIO_SETTINGS"] = SETTINGS
os.environ["FOLIO_INSTANCE"] = f"Folio-test-{os.getpid()}"

import pymupdf as fitz
from PySide6.QtCore import QPoint, QPointF, QStandardPaths, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""))


def wheel(view, dy):
    vp = view.viewport()
    pos = QPointF(vp.width() / 2, vp.height() / 2)
    ev = QWheelEvent(pos, QPointF(vp.mapToGlobal(pos.toPoint())), QPoint(0, 0), QPoint(0, dy),
                     Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
    QApplication.sendEvent(vp, ev)
    QApplication.processEvents()


def main():
    from folio.app import MainWindow, make_app
    app = make_app(sys.argv[:1])
    QStandardPaths.setTestModeEnabled(True)
    book = os.path.join(OUT, "seven.pdf")
    d = fitz.open()
    for k in range(7):
        d.new_page().insert_text((72, 100), f"Page {k + 1}", fontsize=30)
    d.save(book)

    win = MainWindow()
    win.resize(1400, 900)
    win.show()
    win.open_path(book)
    for _ in range(3):
        QApplication.processEvents()
    v = win.view
    vw = v.viewport().width()

    # ------------------------------------------------------------- continuous
    check("default layout is continuous", v.layout_mode == "continuous" and v._rows == [[i] for i in range(7)])
    centred = all(abs(w.x() + w.width() / 2 - v.container.width() / 2) <= 1 for w in v.widgets)
    check("continuous: pages centred, stacked", centred and all(v.widgets[i].y() < v.widgets[i + 1].y() for i in range(6)))

    # --------------------------------------------------------------- two pages
    win.set_page_layout("two")
    QApplication.processEvents()
    check("two pages: rows of two", v._rows == [[0, 1], [2, 3], [4, 5], [6]], str(v._rows))
    a, b = v.widgets[0], v.widgets[1]
    mid = v.container.width() / 2
    check("pair side by side around the centre", a.y() == b.y() and a.x() + a.width() <= mid <= b.x())
    check("odd last page on the left", v.widgets[6].x() + v.widgets[6].width() <= mid)
    check("fit width fits both pages", v.container.width() <= v.viewport().width() + 1,
          f"{v.container.width()} vs {v.viewport().width()}")
    v.go_to_page(0)
    v.setFocus()
    QTest.keyClick(v, Qt.Key_PageDown)
    check("Page Down moves a whole row", v.current_page() == 2, str(v.current_page()))
    QTest.keyClick(v, Qt.Key_End, Qt.ControlModifier)
    check("Ctrl+End -> last page", v.current_page() == 6)
    QTest.keyClick(v, Qt.Key_Home, Qt.ControlModifier)
    check("Ctrl+Home -> first page", v.current_page() == 0)
    win.grab().save(os.path.join(OUT, "c1_two.png"))

    win.set_page_layout("two_cover")
    QApplication.processEvents()
    check("cover layout rows", v._rows == [[0], [1, 2], [3, 4], [5, 6]], str(v._rows))
    check("cover sits on the right", v.widgets[0].x() >= v.container.width() / 2)
    check("then pairs: page 2 left, page 3 right", v.widgets[1].x() < v.container.width() / 2 <= v.widgets[2].x())

    # ------------------------------------------------------------- single page
    win.set_page_layout("single")
    QApplication.processEvents()
    v.go_to_page(3)
    QApplication.processEvents()
    vis = [i for i, w in enumerate(v.widgets) if w.isVisible()]
    check("single page: only the current page is shown", vis == [3], str(vis))
    check("fit page: the whole page fits", v.widgets[3].height() <= v.viewport().height())
    wheel(v, -120)
    check("wheel down at the end turns the page", v.current_page() == 4, str(v.current_page()))
    wheel(v, -120)
    wheel(v, 120)
    check("wheel up goes back", v.current_page() == 4, str(v.current_page()))
    QTest.keyClick(v, Qt.Key_PageDown)
    check("Page Down -> next page", v.current_page() == 5 and [i for i, w in enumerate(v.widgets) if w.isVisible()] == [5])
    win.find_edit.setText("Page 2")
    win.act_find_next.trigger()
    QApplication.processEvents()
    check("search jumps to the matching page in single-page mode", v.current_page() == 1
          and v.widgets[1].isVisible(), str(v.current_page()))
    win.find_edit.setText("")
    win.grab().save(os.path.join(OUT, "c2_single.png"))

    # setting remembered + new tabs use it
    other = os.path.join(OUT, "other.pdf")
    d2 = fitz.open()
    for k in range(3):
        d2.new_page().insert_text((72, 100), f"Other {k + 1}", fontsize=20)
    d2.save(other)
    win.open_path(other)
    QApplication.processEvents()
    check("new tab uses the chosen layout", win.view.layout_mode == "single")
    check("layout remembered", win.settings.value("page_layout") == "single")
    check("menu shows the choice", win.layout_actions["single"].isChecked())
    win.set_page_layout("continuous")
    QApplication.processEvents()
    check("back to continuous: every page shown", all(w.isVisible() for w in win.view.widgets))

    # -------------------------------------------------------------- full screen
    dock_before = win.dock.isVisible()
    win.set_full_screen(True)
    QApplication.processEvents()
    chrome = [w.isVisible() for w in (win.main_tb, win.tools_tb, win.page_pill, win.statusBar(), win.dock)]
    check("full screen hides menus, toolbars, sidebar and status bar", win.isFullScreen() and not any(chrome), str(chrome))
    check("hint shown", win._fs_label.isVisible())
    QTest.keyClick(win.view, Qt.Key_Escape)
    QApplication.processEvents()
    check("Esc leaves full screen", not win.isFullScreen())
    check("hint disappears with it", not win._fs_label.isVisible())
    check("everything comes back as it was", win.page_pill.isVisible() and win.main_tb.isVisible()
          and win.tools_tb.isVisible() and win.statusBar().isVisible() and win.dock.isVisible() == dock_before)
    QTest.keyClick(win.view, Qt.Key_Escape)
    check("Esc outside full screen still resets the tool", win.view.tool == "select")

    # ------------------------------------------------------------------ search
    sp = os.path.join(OUT, "search.pdf")
    d3 = fitz.open()
    d3.new_page().insert_text((72, 100), "Apple apple APPLE pineapple", fontsize=14)
    p2 = d3.new_page()
    p2.insert_text((72, 100), "Grandma's apple", fontsize=14)
    p2.insert_text((72, 120), "pie recipe", fontsize=14)
    d3.new_page().insert_text((72, 100), "Applesauce", fontsize=14)
    d3.save(sp)
    win.open_path(sp)
    QApplication.processEvents()
    v = win.view

    def run(text, case, whole):
        win.act_match_case.setChecked(case)
        win.act_whole_words.setChecked(whole)
        win._last_find = None
        win.find_edit.setText(text)
        win.act_find_next.trigger()
        QApplication.processEvents()
        return len(v.search_hits)

    check("plain search: any case, inside words", run("apple", False, False) == 6, str(len(v.search_hits)))
    check("results list shows every match", win.search_panel.list.count() == 6, str(win.search_panel.list.count()))
    check("results tab comes forward", win.side.currentWidget() is win.search_panel)
    check("header summarises", "6 matches on 3 pages" in win.search_panel.header.text(), win.search_panel.header.text())
    check("match case", run("apple", True, False) == 3, str(len(v.search_hits)))
    check("whole words", run("apple", False, True) == 4, str(len(v.search_hits)))
    check("match case + whole words", run("apple", True, True) == 2, str(len(v.search_hits)))
    check("options shown in the header", "match case, whole words" in win.search_panel.header.text())
    n = run("apple pie", False, False)
    check("phrase across a line break found", n == 1 and len(v.search_rects[0]) == 2,
          f"{n} hit(s), {len(v.search_rects[0]) if v.search_rects else 0} line box(es)")
    before, match, after = v.search_context[0]
    check("context snippet around the match", "Grandma's" in before and match == "apple pie" and "recipe" in after,
          str(v.search_context[0]))

    run("apple", False, False)
    item = win.search_panel.list.item(4)
    win.search_panel._jump(item)
    QApplication.processEvents()
    check("clicking a result jumps to it", v.search_index == 4 and win.find_label.text().strip() == "5 of 6",
          win.find_label.text())
    win.act_find_next.trigger()
    check("list follows Next", win.search_panel.list.currentRow() == 5)
    win.act_whole_words.setChecked(False)
    win.act_whole_words.trigger()  # a real click: turns it on and runs the handler
    QApplication.processEvents()
    check("changing an option re-runs the search", len(v.search_hits) == 4 and win.search_panel.list.count() == 4)
    check("options remembered", win.settings.value("find_whole", False, bool))
    win.find_edit.setText("")
    check("clearing the box clears the list", win.search_panel.list.count() == 0)
    win.act_whole_words.setChecked(False)
    win._search_options_changed()
    win.find_edit.setText("apple")
    win.act_find_next.trigger()
    QApplication.processEvents()
    QApplication.processEvents()
    lst = win.search_panel.list
    from folio.searchpanel import HTML, PAD_Y, result_doc
    fits = []
    for k in range(lst.count()):
        rect = lst.visualItemRect(lst.item(k))
        need = result_doc(lst.item(k).data(HTML), rect.width(), lst.font()).size().height() + 2 * PAD_Y
        fits.append(rect.height() >= need)
    check("every result row is tall enough for its drawn text", fits and all(fits), str(fits))
    win.grab().save(os.path.join(OUT, "c3_search.png"))

    win._ask_close_scope = lambda: "all"
    win.close()
    fails = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(fails)}/{len(results)} checks passed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
