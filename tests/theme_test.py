"""Light / dark / system themes and Dark Pages.

Usage: python tests/theme_test.py <output_dir>
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
OUT = sys.argv[1] if len(sys.argv) > 1 else "."
os.makedirs(OUT, exist_ok=True)
os.environ["FOLIO_SETTINGS"] = os.path.join(OUT, "inproc-settings.ini")  # never touch real settings
os.makedirs(OUT, exist_ok=True)
os.environ["FOLIO_INSTANCE"] = f"Folio-test-{os.getpid()}"

import pymupdf as fitz
from PySide6.QtCore import QSettings, QStandardPaths
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""))


def lightness(c):
    return QColor(c).lightness()


def icon_lightness(action):
    img = action.icon().pixmap(24, 24).toImage()
    vals = [QColor(img.pixelColor(x, y)).lightness() for x in range(24) for y in range(24)
            if img.pixelColor(x, y).alpha() > 200]
    return sum(vals) / len(vals) if vals else -1


def main():
    from folio import theme
    from folio.app import MainWindow, make_app
    app = make_app(sys.argv[:1])
    QStandardPaths.setTestModeEnabled(True)
    ini = os.path.join(OUT, "theme.ini")
    QSettings(ini, QSettings.IniFormat).clear()
    sample = os.path.join(OUT, "theme.pdf")
    d = fitz.open()
    for k in range(3):
        p = d.new_page()
        p.insert_text((72, 100), f"Dark mode test page {k + 1}", fontsize=22)
        p.draw_rect(fitz.Rect(72, 140, 300, 260), color=(0.8, 0.1, 0.1), fill=(1, 0.9, 0.2))
    d.save(sample)

    win = MainWindow()
    win.settings = QSettings(ini, QSettings.IniFormat)
    win.resize(1400, 900)
    win.show()
    win.set_theme("light")
    QApplication.processEvents()
    check("light theme active", theme.current is theme.LIGHT and lightness(app.palette().color(QPalette.Window)) > 200)
    light_icon = icon_lightness(win.act_open)
    win.grab().save(os.path.join(OUT, "t1_welcome_light.png"))

    win.set_theme("dark")
    QApplication.processEvents()
    check("dark theme active", theme.current is theme.DARK)
    check("dark window palette", lightness(app.palette().color(QPalette.Window)) < 60)
    check("dark text palette", lightness(app.palette().color(QPalette.WindowText)) > 180)
    check("toolbar stylesheet dark", theme.DARK["toolbar"] in win.styleSheet())
    check("tab bar stylesheet dark", theme.DARK["tab_bg"] in win.tabs.styleSheet())
    dark_icon = icon_lightness(win.act_open)
    check("icons redrawn light on dark", dark_icon > light_icon + 80, f"{light_icon:.0f} -> {dark_icon:.0f}")
    check("toolbar toggle shows sun in dark", "light" in win.act_theme_toggle.toolTip())
    check("menu radio reflects choice", win.theme_actions["dark"].isChecked())
    win.grab().save(os.path.join(OUT, "t2_welcome_dark.png"))

    win.open_path(sample)
    QApplication.processEvents()
    win.view.fit_width()
    QApplication.processEvents()
    check("new tab gets dark canvas", theme.DARK["canvas"] in win.view.styleSheet())
    pm = win.view.pixmap_for(0).toImage()
    check("pages stay white in dark theme", lightness(pm.pixelColor(5, 5)) > 245)
    win.grab().save(os.path.join(OUT, "t3_document_dark.png"))

    # Dark Pages: display inverted, file untouched
    win.act_dark_pages.setChecked(True)
    QApplication.processEvents()
    pm = win.view.pixmap_for(0).toImage()
    check("Dark Pages inverts the display", lightness(pm.pixelColor(5, 5)) < 10)
    check("Dark Pages doesn't modify the PDF", not win.model.dirty and win.model.page(0).get_pixmap(clip=fitz.Rect(0, 0, 5, 5)).pixel(1, 1) == (255, 255, 255))
    for _ in range(50):
        QApplication.processEvents()
    win.grab().save(os.path.join(OUT, "t4_dark_pages.png"))
    win.act_dark_pages.setChecked(False)
    QApplication.processEvents()
    check("Dark Pages off restores white", lightness(win.view.pixmap_for(0).toImage().pixelColor(5, 5)) > 245)

    # the quick toggle flips explicitly
    win.act_theme_toggle.trigger()
    QApplication.processEvents()
    check("toolbar toggle -> light", theme.current is theme.LIGHT and win.settings.value("theme") == "light")
    check("existing tab canvas follows", theme.LIGHT["canvas"] in win.view.styleSheet())
    win.act_theme_toggle.trigger()
    QApplication.processEvents()
    check("toolbar toggle -> dark", theme.current is theme.DARK)

    # system mode follows Windows' own setting
    win.set_theme("system")
    QApplication.processEvents()
    expected = theme.DARK if theme.system_is_dark() else theme.LIGHT
    check("system mode follows Windows", theme.current is expected, expected["name"])

    # persistence across restarts
    win.set_theme("dark")
    win.model.dirty = False
    win.close()
    win2 = MainWindow()
    win2.settings = QSettings(ini, QSettings.IniFormat)
    win2.apply_theme(win2.settings.value("theme"))
    check("theme remembered", theme.current is theme.DARK and win2.theme_actions["dark"].isChecked())

    # dialogs pick up the theme
    from folio import dialogs as D
    from folio.updater import UpdateInfo
    dlg = D.UpdateDialog(UpdateInfo("9.9.9", "## What's new\n- Dark mode", "", "x", "y", 1, "z"), "1.3.0", True, win2)
    dlg.show()
    QApplication.processEvents()
    img = dlg.grab().toImage()
    check("dialogs are dark too", lightness(img.pixelColor(3, 3)) < 70)
    dlg.grab().save(os.path.join(OUT, "t5_dialog_dark.png"))
    dlg.close()
    win2.set_theme("light")
    win2.close()

    fails = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(fails)}/{len(results)} checks passed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
