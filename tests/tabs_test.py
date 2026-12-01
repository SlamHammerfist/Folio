"""Tabs + single-instance tests.

Usage: python tests/tabs_test.py <output_dir>
"""
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pymupdf as fitz
from PySide6.QtCore import QSettings, QStandardPaths, Qt
from PySide6.QtGui import QColor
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


def make(path, title, pages):
    d = fitz.open()
    for k in range(pages):
        d.new_page().insert_text((72, 90), f"{title} page {k + 1}", fontsize=18)
    d.save(path)


def main():
    answers = []
    QMessageBox.question = staticmethod(lambda *a, **k: answers.pop(0) if answers else QMessageBox.Discard)
    from folio.app import MainWindow, make_app
    app = make_app(sys.argv[:1])
    QStandardPaths.setTestModeEnabled(True)
    files = {}
    for name, n in (("alpha", 2), ("bravo", 3), ("charlie", 5)):
        files[name] = os.path.join(OUT, f"{name}.pdf")
        make(files[name], name.title(), n)

    win = MainWindow()
    win.settings = QSettings(os.path.join(OUT, "t.ini"), QSettings.IniFormat)
    win.resize(1300, 850)
    win.show()
    QApplication.processEvents()
    check("starts on welcome page", win.stack.currentWidget() is win.welcome and win.tabs.count() == 0)

    for name in ("alpha", "bravo", "charlie"):
        win.open_path(files[name])
        QApplication.processEvents()
    check("three tabs open", win.tabs.count() == 3)
    check("last opened is current", win.model.title == "charlie.pdf" and len(win.model) == 5)
    check("tab titles", [win.tabs.tabText(i) for i in range(3)] == ["alpha.pdf", "bravo.pdf", "charlie.pdf"],
          str([win.tabs.tabText(i) for i in range(3)]))
    check("thumbnails follow current tab (5)", win.thumbs.count() == 5)
    check("window title", win.windowTitle().startswith("charlie.pdf"))

    # re-opening an already-open file switches instead of duplicating
    win.open_path(files["alpha"])
    QApplication.processEvents()
    check("reopen switches to existing tab", win.tabs.count() == 3 and win.model.title == "alpha.pdf")
    check("thumbnails switched (2)", win.thumbs.count() == 2)
    check("page counter switched", win.page_total.text().strip() == "/ 2")

    # edit alpha only
    win.rotate_pages(90)
    check("alpha edited + dirty marker", win.model.dirty and win.tabs.tabText(0) == "alpha.pdf *",
          win.tabs.tabText(0))
    win.step_tab(1)
    QApplication.processEvents()
    check("Ctrl+Tab -> bravo", win.model.title == "bravo.pdf")
    check("bravo untouched", not win.model.dirty and win.model.page(0).rotation == 0 and not win.model.can_undo())
    check("bravo tab title clean", win.tabs.tabText(1) == "bravo.pdf")
    win.step_tab(-1)
    QApplication.processEvents()
    check("undo history is per tab", win.model.title == "alpha.pdf" and win.model.can_undo())
    win.model_undo()
    check("undo in alpha", win.model.page(0).rotation == 0)

    # tool + tool settings are shared across tabs
    win.set_tool("highlight")
    win._set_tool_prop("highlight_color", QColor("#00ff00"))
    win.step_tab(1)
    QApplication.processEvents()
    check("tool carries to other tab", win.view.tool == "highlight" and win.tool_actions["highlight"].isChecked())
    check("tool color carries to other tab", win.view.highlight_color.name() == "#00ff00")
    win.set_tool("select")

    # independent zoom
    win.view.set_zoom(2.0)
    z_bravo = win.view.zoom
    win.step_tab(1)
    QApplication.processEvents()
    check("zoom is per tab", abs(win.view.zoom - z_bravo) > 0.01, f"{win.view.zoom:.2f} vs {z_bravo:.2f}")

    # search only affects current tab
    n = win.view.search("Charlie")
    check("search in current tab", win.model.title == "charlie.pdf" and n == 5, str(n))

    # Ctrl+W on a dirty tab: Cancel keeps it, Discard closes it
    win.rotate_pages(90)
    answers[:] = [QMessageBox.Cancel]
    win.close_doc()
    check("close cancelled keeps tab", win.tabs.count() == 3)
    answers[:] = [QMessageBox.Discard]
    win.close_doc()
    QApplication.processEvents()
    check("close discards tab", win.tabs.count() == 2 and win.find_tab(files["charlie"]) is None)
    check("another tab becomes current", win.model.is_open and win.thumbs.count() == len(win.model))

    # combine opens as a new tab
    from folio import dialogs as D
    D.CombineDialog.exec = lambda self: True
    D.CombineDialog.files = lambda self: [files["alpha"], files["bravo"]]
    win.combine_files()
    QApplication.processEvents()
    check("combine opens new tab", win.tabs.count() == 3 and len(win.model) == 5 and win.model.path is None)
    check("unsaved combined tab marked", win.tabs.tabText(win.tabs.currentIndex()) == "Untitled.pdf *")
    win.grab().save(os.path.join(OUT, "tabs.png"))

    # close all remaining (discard) -> welcome page
    answers[:] = [QMessageBox.Discard] * 5
    while win.tab_list:
        win.close_tab()
    QApplication.processEvents()
    check("all closed -> welcome", win.stack.currentWidget() is win.welcome and not win.model.is_open)
    win.close()

    # ---- closing the window with several tabs: ask "all or current"
    from PySide6.QtCore import QTimer

    def answer_dialog(button_text, tick_checkbox=False):
        """Click a button in the next modal message box."""
        seen = {}

        def poke():
            box = QApplication.activeModalWidget()
            if not isinstance(box, QMessageBox):
                QTimer.singleShot(50, poke)
                return
            seen["text"] = box.text()
            if tick_checkbox and box.checkBox():
                box.checkBox().setChecked(True)
            for b in box.buttons():
                if b.text().replace("&", "") == button_text:
                    b.click()
                    return
        QTimer.singleShot(50, poke)
        return seen

    def fresh_window():
        w = MainWindow()
        w.settings = QSettings(os.path.join(OUT, "t2.ini"), QSettings.IniFormat)
        w.show()
        for name in ("alpha", "bravo", "charlie"):
            w.open_path(files[name])
        QApplication.processEvents()
        return w

    QSettings(os.path.join(OUT, "t2.ini"), QSettings.IniFormat).clear()
    w = fresh_window()
    w.switch_to(w.find_tab(files["bravo"]))
    seen = answer_dialog("Close Current Tab")
    w.close()
    QApplication.processEvents()
    check("asks when closing window with 3 tabs", seen.get("text") == "You have 3 tabs open.", seen.get("text"))
    check("'Close Current Tab' closes only that tab", w.isVisible() and w.tabs.count() == 2
          and w.find_tab(files["bravo"]) is None)
    seen = answer_dialog("Cancel")
    w.close()
    QApplication.processEvents()
    check("Cancel keeps window and tabs", w.isVisible() and w.tabs.count() == 2)
    # unsaved tab: Close All still asks to save it, and cancelling that keeps the window
    w.rotate_pages(90)
    answers[:] = [QMessageBox.Cancel]
    answer_dialog("Close All Tabs")
    w.close()
    QApplication.processEvents()
    check("Close All still asks about unsaved changes", w.isVisible() and w.tabs.count() >= 1)
    answers[:] = [QMessageBox.Discard]
    answer_dialog("Close All Tabs", tick_checkbox=True)
    w.close()
    QApplication.processEvents()
    check("'Close All Tabs' closes the window", not w.isVisible())
    check("'Don't ask again' remembered",
          QSettings(os.path.join(OUT, "t2.ini"), QSettings.IniFormat).value("close_all_without_asking", False, bool))
    w2 = fresh_window()
    seen = answer_dialog("Cancel")  # must not be needed
    w2.close()
    QApplication.processEvents()
    check("no question once remembered", not w2.isVisible() and not seen.get("text"))
    QSettings(os.path.join(OUT, "t2.ini"), QSettings.IniFormat).clear()
    w3 = fresh_window()
    w3.close_all_tabs(except_tab=w3.find_tab(files["bravo"]))
    QApplication.processEvents()
    check("Close Other Tabs keeps only that tab", w3.tabs.count() == 1 and w3.model.title == "bravo.pdf")
    seen = answer_dialog("Cancel")
    w3.close()
    QApplication.processEvents()
    check("single tab closes without the question", not w3.isVisible() and not seen.get("text"))

    # ---- single instance: a second launch hands its file to the first process
    env = dict(os.environ)
    env["FOLIO_INSTANCE"] = f"Folio-test-{os.getpid()}"  # never touch the user's running Folio
    env["FOLIO_SETTINGS"] = os.path.join(OUT, "subprocess-settings.ini")  # ...or their real settings
    main_py = os.path.join(os.path.dirname(__file__), "..", "folio_main.py")
    py = sys.executable
    first = subprocess.Popen([py, main_py, files["alpha"]], env=env)
    time.sleep(4)
    t0 = time.time()
    second = subprocess.run([py, main_py, files["bravo"]], env=env, timeout=30)
    dt = time.time() - t0
    check("second launch exits quickly", second.returncode == 0 and dt < 8, f"{dt:.1f}s")
    check("first process still running", first.poll() is None)
    time.sleep(1.5)
    # the first window's title shows the file it was handed
    # (the venv python.exe is a launcher, so look the window up by title, not by pid)
    titles = subprocess.run(["powershell", "-NoProfile", "-Command",
                             "Get-Process | Where-Object MainWindowTitle -like '*Folio' | "
                             "ForEach-Object { \"$($_.Id)|$($_.MainWindowTitle)\" }"],
                            capture_output=True, text=True).stdout.split()
    hits = [t for t in titles if "bravo.pdf" in t]
    check("first window opened the handed-over file", len(hits) == 1, str(titles))
    for t in hits:
        subprocess.run(["taskkill", "/PID", t.split("|")[0], "/F"], capture_output=True)
    first.kill()

    fails = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(fails)}/{len(results)} checks passed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
