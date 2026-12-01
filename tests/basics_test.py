"""Bookmarks panel, remembering your place / last tabs, and crash safety (log, autosave, recovery).

Usage: python tests/basics_test.py <output_dir>
"""
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.normpath(os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "."))
os.makedirs(OUT, exist_ok=True)
SETTINGS = os.path.join(OUT, "inproc-settings.ini")
if os.path.exists(SETTINGS):
    os.remove(SETTINGS)
os.environ["FOLIO_SETTINGS"] = SETTINGS  # never touch real settings / data
os.environ["FOLIO_INSTANCE"] = f"Folio-test-{os.getpid()}"

import shutil
import pymupdf as fitz
from PySide6.QtCore import QStandardPaths, Qt, QTimer
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""))


def make_book(path, pages=30, toc=True):
    d = fitz.open()
    for k in range(pages):
        d.new_page().insert_text((72, 100), f"Page {k + 1} heading", fontsize=18)
    if toc:
        d.set_toc([[1, "Introduction", 1], [1, "Part One", 3], [2, "Chapter 1", 4], [3, "Section 1.1", 5],
                   [2, "Chapter 2", 10], [1, "Part Two", 20], [2, "Chapter 3", 21], [1, "Index", 28]])
    d.save(path)


def tree_titles(panel):
    return [(d, it.text(0)) for it, d in panel._walk()]


def main():
    from folio import session
    from folio.app import MainWindow, make_app
    app = make_app(sys.argv[:1])
    QStandardPaths.setTestModeEnabled(True)
    QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.Ok)
    book = os.path.join(OUT, "book.pdf")
    make_book(book)
    plain = os.path.join(OUT, "plain.pdf")
    make_book(plain, pages=5, toc=False)

    # ================================================================ bookmarks
    win = MainWindow()
    win.resize(1300, 900)
    win.show()
    win.open_path(book)
    QApplication.processEvents()
    bm = win.bookmarks
    check("sidebar has Pages, Bookmarks, Search and Comments tabs", [win.side.tabText(i) for i in range(win.side.count())]
          == ["Pages", "Bookmarks", "Search", "Comments"])
    check("outline shown as a tree", tree_titles(bm) == [(1, "Introduction"), (1, "Part One"), (2, "Chapter 1"),
                                                         (3, "Section 1.1"), (2, "Chapter 2"), (1, "Part Two"),
                                                         (2, "Chapter 3"), (1, "Index")], str(tree_titles(bm)))
    item = next(it for it, _ in bm._walk() if it.text(0) == "Chapter 2")
    bm._jump(item)
    QApplication.processEvents()
    check("clicking a bookmark jumps to its page", win.view.current_page() == 9, str(win.view.current_page()))
    win.view.go_to_page(21)
    QApplication.processEvents()
    check("panel follows the current section", bm.tree.currentItem() and bm.tree.currentItem().text(0) == "Chapter 3",
          bm.tree.currentItem().text(0) if bm.tree.currentItem() else None)

    win.view.go_to_page(14)
    QInputDialog.getText = staticmethod(lambda *a, **k: ("Midpoint", True))
    bm.add_bookmark()
    toc = win.model.doc.get_toc()
    check("add bookmark writes it into the PDF", [1, "Midpoint", 15] in toc, str(toc))
    check("adding marks the file as changed", win.model.dirty)
    it = next(i for i, _ in bm._walk() if i.text(0) == "Midpoint")
    QInputDialog.getText = staticmethod(lambda *a, **k: ("Halfway", True))
    bm.rename(it)
    check("rename", [1, "Halfway", 15] in win.model.doc.get_toc())
    bm.tree.setCurrentItem(next(i for i, _ in bm._walk() if i.text(0) == "Part One"))
    bm.delete_selected()
    toc = win.model.doc.get_toc()
    check("delete keeps its children (moved up a level)", not any(t[1] == "Part One" for t in toc)
          and [1, "Chapter 1", 4] in toc and [2, "Section 1.1", 5] in toc, str(toc[:5]))
    # reorder: move "Index" to the top (as a drag would), then write back
    idx = bm.tree.invisibleRootItem()
    index_item = next(idx.child(k) for k in range(idx.childCount()) if idx.child(k).text(0) == "Index")
    idx.removeChild(index_item)
    idx.insertChild(0, index_item)
    bm._apply_tree()
    check("reorder saved", win.model.doc.get_toc()[0][1] == "Index")
    win.model_undo()
    QApplication.processEvents()
    check("undo restores previous bookmarks (panel too)", win.model.doc.get_toc()[0][1] != "Index"
          and tree_titles(bm)[0][1] != "Index")
    saved = os.path.join(OUT, "book-edited.pdf")
    win.model.save(saved)
    check("bookmarks saved in the file", [1, "Halfway", 15] in fitz.open(saved).get_toc())

    win.open_path(plain)
    QApplication.processEvents()
    check("document without bookmarks shows the hint", not bm.empty.isHidden() and bm.tree.isHidden())
    win.switch_to(win.find_tab(saved))
    QApplication.processEvents()
    check("panel switches with the tab", any(t == "Halfway" for _, t in tree_titles(bm)))
    win.side.setCurrentIndex(1)
    QApplication.processEvents()
    win.grab().save(os.path.join(OUT, "b1_bookmarks.png"))

    # ======================================================= remembering your place
    v = win.view
    v.set_zoom(1.5)
    v.go_to_page(17)
    QApplication.processEvents()
    page_before, zoom_before = v.current_page(), v.zoom
    win.close_doc()  # closes the saved book tab
    win.open_path(saved)
    QApplication.processEvents()
    QApplication.processEvents()
    check("reopened file returns to its page", win.view.current_page() == page_before,
          f"{win.view.current_page()} vs {page_before}")
    check("...and zoom", abs(win.view.zoom - zoom_before) < 0.01, f"{win.view.zoom:.2f}")
    fresh = os.path.join(OUT, "fresh.pdf")
    make_book(fresh, pages=3, toc=False)
    win.open_path(fresh)
    for _ in range(3):
        QApplication.processEvents()
    check("never-opened file starts at fit width on page 1", win.view.current_page() == 0)

    # last session: close the window with three tabs, reopen
    win.switch_to(win.find_tab(plain))
    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Discard)
    win._ask_close_scope = lambda: "all"
    win.close()
    check("window closed", not win.isVisible())
    win2 = MainWindow()
    win2.show()
    win2.startup([], crashed=False)
    QApplication.processEvents()
    names = sorted(t.model.title for t in win2.tab_list)
    check("last tabs reopened", names == ["book-edited.pdf", "fresh.pdf", "plain.pdf"], str(names))
    check("the tab you were on is current", win2.model.title == "plain.pdf", win2.model.title)
    win2._ask_close_scope = lambda: "all"
    win2.act_restore_session.setChecked(False)
    win2.close()
    win3 = MainWindow()
    win3.startup([], crashed=False)
    check("setting off -> no tabs reopened", not win3.tab_list)
    win3.act_restore_session.setChecked(True)
    win3.startup([plain], crashed=False)
    check("files given on the command line win over the session", [t.model.title for t in win3.tab_list] == ["plain.pdf"])
    win3.close()

    # =============================================================== crash safety
    rec = session.Recovery()
    for it in rec.pending():
        rec.drop(it["key"])
    win4 = MainWindow()
    win4.show()
    win4.open_path(book)
    QApplication.processEvents()
    win4.autosave()
    check("no recovery copy while nothing changed", not rec.pending())
    win4.rotate_pages(90)
    win4.autosave()
    pend = rec.pending()
    check("unsaved change -> recovery copy written", len(pend) == 1 and pend[0]["path"] == book
          and os.path.getsize(pend[0]["file"]) > 1000, str([p.get("title") for p in pend]))
    t0 = os.path.getmtime(pend[0]["file"])
    time.sleep(1.1)
    win4.autosave()
    check("copy not rewritten when nothing new changed", os.path.getmtime(pend[0]["file"]) == t0)
    win4.model.save(os.path.join(OUT, "book-saved.pdf"))
    check("saving removes the recovery copy", not rec.pending())
    win4.rotate_pages(90)
    win4.autosave()
    check("new change -> copy again", len(rec.pending()) == 1)
    # simulate a crash: the window never closes cleanly; a new Folio starts
    win5 = MainWindow()
    win5.show()
    chosen = {}

    def fake_dialog_exec(dlg):
        chosen["text"] = dlg.list.item(0).text()
        dlg._restore()
        return True
    from folio import dialogs as D
    D.RecoveryDialog.exec = fake_dialog_exec
    win5.startup([], crashed=True)
    QApplication.processEvents()
    t = win5.current_tab
    check("recovery offered after a crash", "book-saved.pdf" in chosen.get("text", ""), chosen.get("text", ""))
    check("restored document has the unsaved change (2nd rotation -> 180)", t.model.is_open and t.model.page(0).rotation == 180
          and t.model.dirty, str(t.model.page(0).rotation if t.model.is_open else None))
    check("restored tab is marked (recovered)", "(recovered)" in win5.tabs.tabText(win5.tabs.currentIndex()),
          win5.tabs.tabText(win5.tabs.currentIndex()))
    check("Save goes back to the original file", t.model.path and t.model.path.endswith("book-saved.pdf"))
    t.model.save()
    QApplication.processEvents()
    check("saving clears recovered state + copy", "(recovered)" not in win5.tabs.tabText(win5.tabs.currentIndex())
          and not rec.pending())
    win4.model.dirty = False
    win4._ask_close_scope = lambda: "all"
    win4.close()
    win5._ask_close_scope = lambda: "all"
    win5.close()
    check("clean close leaves no recovery copies", not rec.pending())

    # a real Folio process killed mid-session is detected next time
    env = dict(os.environ, FOLIO_INSTANCE=f"Folio-crash-{os.getpid()}")
    p = subprocess.Popen([sys.executable, os.path.join(ROOT, "folio_main.py"), plain], env=env)
    time.sleep(5)
    guard = session.CrashGuard()
    check("running Folio is not mistaken for a crash", not guard.previous_crashed())
    subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
    time.sleep(1)
    check("killed Folio is detected as a crash", guard.previous_crashed())
    log = open(session.log_path(), encoding="utf-8").read()
    check("start-up written to the log", "started" in log)

    # unhandled errors are logged and reported instead of vanishing
    reported = []
    hook = session.install_error_logging(lambda text: reported.append(text))
    try:
        raise ValueError("boom for the test")
    except ValueError:
        hook(*sys.exc_info())
    log = open(session.log_path(), encoding="utf-8").read()
    check("unhandled error logged with traceback", "ValueError: boom for the test" in log and "Traceback" in log)
    check("user is told about the error", reported and "boom" in reported[0])
    sys.excepthook = sys.__excepthook__

    fails = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(fails)}/{len(results)} checks passed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
