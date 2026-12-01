"""Editing & preparing: comments panel, stamps and marks, crop / trim / remove crop, export, copy/move pages.

Usage: python tests/prepare_test.py <output_dir>
"""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
OUT = os.path.normpath(os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "."))
os.makedirs(OUT, exist_ok=True)
SETTINGS = os.path.join(OUT, "inproc-settings.ini")
if os.path.exists(SETTINGS):
    os.remove(SETTINGS)
os.environ["FOLIO_SETTINGS"] = SETTINGS
os.environ["FOLIO_INSTANCE"] = f"Folio-test-{os.getpid()}"

import pymupdf as fitz
from PySide6.QtCore import QEvent, QPointF, QStandardPaths, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QMessageBox

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""))


def mouse(w, kind, pos):
    types = {"press": QEvent.MouseButtonPress, "move": QEvent.MouseMove, "release": QEvent.MouseButtonRelease}
    btn = Qt.NoButton if kind == "move" else Qt.LeftButton
    btns = Qt.NoButton if kind == "release" else Qt.LeftButton
    QApplication.sendEvent(w, QMouseEvent(types[kind], pos, QPointF(w.mapToGlobal(pos.toPoint())), btn, btns,
                                          Qt.NoModifier))
    QApplication.processEvents()


def drag_display(v, i, a, b, steps=5):
    """Drag between two points given in display (page) coordinates."""
    w = v.widgets[i]
    pa, pb = QPointF(a[0] * v.zoom, a[1] * v.zoom), QPointF(b[0] * v.zoom, b[1] * v.zoom)
    mouse(w, "press", pa)
    for k in range(1, steps + 1):
        t = k / steps
        mouse(w, "move", QPointF(pa.x() + (pb.x() - pa.x()) * t, pa.y() + (pb.y() - pa.y()) * t))
    mouse(w, "release", pb)


def click_display(v, i, pt):
    w = v.widgets[i]
    q = QPointF(pt[0] * v.zoom, pt[1] * v.zoom)
    mouse(w, "press", q)
    mouse(w, "release", q)


def make_doc(path):
    d = fitz.open()
    p = d.new_page()
    p.insert_text((100, 150), "The quick brown fox jumps over the lazy dog.", fontsize=14)
    p.insert_text((100, 400), "Second paragraph in the middle of the page.", fontsize=12)
    h = p.add_highlight_annot(p.search_for("quick brown fox")[0])
    h.update()
    n = p.add_text_annot((450, 140), "Please check this sentence")
    n.set_info(title="Reviewer")
    n.update()
    p2 = d.new_page()
    p2.draw_rect(p2.rect, color=None, fill=(1, 1, 1))  # a full-page white background, as many PDFs have
    p2.insert_text((150, 300), "Content only in the centre", fontsize=16)
    f = p2.add_freetext_annot(fitz.Rect(150, 320, 350, 350), "A text box", fontsize=12)
    f.update()
    ink = p2.add_ink_annot([[(160, 380), (220, 420), (260, 390)]])
    ink.update()
    p3 = d.new_page()
    p3.insert_text((72, 100), "Page three", fontsize=16)
    p3.set_rotation(90)
    d.save(path)


def main():
    from folio.app import MainWindow, make_app
    from folio import dialogs as D
    app = make_app(sys.argv[:1])
    QStandardPaths.setTestModeEnabled(True)
    QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.Ok)
    path = os.path.join(OUT, "prep.pdf")
    make_doc(path)

    win = MainWindow()
    win.resize(1400, 950)
    win.show()
    win.open_path(path)
    for _ in range(3):
        QApplication.processEvents()
    v = win.view
    v.set_zoom(1.0)
    QApplication.processEvents()

    # ------------------------------------------------------------------ comments
    cp = win.comments
    check("comments panel is lazy while hidden", cp.stale)
    win.side.setCurrentWidget(cp)
    QApplication.processEvents()
    check("lists every comment", cp.list.count() == 4, f"{cp.list.count()}: " +
          " | ".join(cp.list.item(k).text().replace(chr(10), " / ") for k in range(cp.list.count())))
    texts = [cp.list.item(k).text() for k in range(cp.list.count())]
    check("highlight shows exactly the highlighted words",
          any(t.startswith("Highlight") and t.split(chr(10))[-1] == "quick brown fox" for t in texts),
          str([t for t in texts if t.startswith("Highlight")]))
    check("note shows its text and author", any("Note" in t and "Reviewer" in t and "Please check" in t for t in texts))
    cp.filter.setCurrentIndex(3)  # drawings & shapes
    check("filter: drawings only", cp.list.count() == 1 and cp.list.item(0).text().startswith("Drawing"))
    cp.filter.setCurrentIndex(0)
    item = next(cp.list.item(k) for k in range(cp.list.count()) if cp.list.item(k).text().startswith("Text box"))
    cp._go(item)
    QApplication.processEvents()
    check("clicking a comment jumps to it and selects it", v.current_page() == 1 and v.selected_annot
          and v.selected_annot[0] == 1, str(v.selected_annot))
    v.delete_selected_annot()
    QApplication.processEvents()
    check("list refreshes after an edit (while visible)", cp.list.count() == 3)
    win.side.setCurrentIndex(0)
    QApplication.processEvents()
    win.model_undo()
    check("hidden panel just marks itself stale", cp.stale)
    win.side.setCurrentWidget(cp)
    QApplication.processEvents()
    check("...and refreshes when shown again", cp.list.count() == 4 and not cp.stale)

    # ------------------------------------------------------------ stamps & marks
    win._set_tool_prop("stamp_kind", "Draft")
    win.set_tool("stamp")
    v.go_to_page(0)
    click_display(v, 0, (300, 600))
    page = win.model.page(0)
    stamps = [a for a in page.annots() if a.type[1] == "Stamp"]
    def coloured(pg, rect):
        pix = pg.get_pixmap(clip=rect, dpi=72)
        return sum(1 for k in range(0, len(pix.samples), 3) if max(pix.samples[k:k + 3]) - min(pix.samples[k:k + 3]) > 80)
    check("stamp placed with one click", len(stamps) == 1 and stamps[0].info.get("content") == "Draft"
          and coloured(page, stamps[0].rect) > 300, str([(a.info.get("content"), coloured(page, a.rect)) for a in stamps]))
    check("stamp lands where clicked", stamps and abs(stamps[0].rect.x0 - 300) < 3 and abs(stamps[0].rect.y0 - 600) < 15,
          str(stamps[0].rect) if stamps else "")
    win._set_tool_prop("stamp_kind", "Received (date)")
    click_display(v, 0, (300, 680))
    page = win.model.page(0)
    today = time.strftime("%d %b %Y").lstrip("0")
    rec = [a for a in page.annots() if a.type[1] == "Stamp" and today in (a.info.get("content") or "")]
    check("Received stamp with today's date", rec and rec[0].info["content"].startswith("Received"),
          rec[0].info["content"] if rec else str([a.info.get("content") for a in page.annots()]))
    win._set_tool_prop("mark_kind", "check")
    win.set_tool("mark")
    click_display(v, 0, (80, 150))
    win._set_tool_prop("mark_kind", "date")
    click_display(v, 0, (80, 700))
    page = win.model.page(0)
    marks = [a.info.get("content") for a in page.annots() if a.type[1] == "FreeText"]
    check("check mark placed", "4" in marks, str(marks))
    check("date mark placed", today in marks, str(marks))
    pix = page.get_pixmap(clip=fitz.Rect(70, 135, 100, 165), dpi=72)
    inked = sum(1 for k in range(0, len(pix.samples), 3) if min(pix.samples[k:k + 3]) < 160)
    check("check mark actually draws", inked > 10, str(inked))
    cp.refresh()
    check("marks and stamps appear in the comments list",
          any("✓" in cp.list.item(k).text() for k in range(cp.list.count()))
          and any(cp.list.item(k).text().startswith("Stamp") for k in range(cp.list.count())))
    # rotated page: the stamp should read upright where clicked
    v.go_to_page(2)
    win._set_tool_prop("stamp_kind", "Approved")
    win.set_tool("stamp")
    click_display(v, 2, (200, 200))
    p3 = win.model.page(2)
    st = [a for a in p3.annots() if a.type[1] == "Stamp"]
    disp = st[0].rect * p3.rotation_matrix if st else None
    check("stamp on a rotated page lands where clicked", disp and abs(disp.x0 - 200) < 3 and abs(disp.y0 - 200) < 15,
          str(disp))
    check("...and is wider than tall on screen (upright)", disp and disp.width > disp.height, str(disp))
    cp.refresh()
    labels = [cp.list.item(k).text() for k in range(cp.list.count())]
    check("check mark listed as a Mark", any(t.startswith("Mark") and "✓" in t for t in labels))
    win.side.setCurrentWidget(cp)
    QApplication.processEvents()
    bar = win.side.tabBar()
    check("all four sidebar tabs fit", all(bar.tabRect(k).right() <= bar.width() for k in range(bar.count())),
          f"bar {bar.width()}, last tab ends {bar.tabRect(bar.count() - 1).right()}")
    win.grab().save(os.path.join(OUT, "p1_stamps.png"))

    # ------------------------------------------------------------------- crop
    chosen = {"pages": "all"}

    def fake_crop_exec(dlg):
        {"all": dlg.r_all, "this": dlg.r_cur}[chosen["pages"]].setChecked(True)
        return True
    D.CropDialog.exec = fake_crop_exec
    win.set_tool("crop")
    v.go_to_page(0)
    QApplication.processEvents()
    word_before = win.model.page(0).search_for("Second paragraph")[0]
    drag_display(v, 0, (80, 120), (520, 450))
    doc = win.model.doc
    sizes = [(round(doc[i].rect.width), round(doc[i].rect.height)) for i in range(2)]
    check("crop drag applied to all pages", sizes == [(440, 330), (440, 330)], str(sizes))
    word_after = win.model.page(0).search_for("Second paragraph")[0]
    check("content keeps its place (shifted by the crop corner)",
          abs(word_after.x0 - (word_before.x0 - 80)) < 1 and abs(word_after.y0 - (word_before.y0 - 120)) < 1,
          f"{word_before} -> {word_after}")
    check("tool returns to Select after cropping", v.tool == "select")
    # crop an already-cropped page
    chosen["pages"] = "this"
    win.set_tool("crop")
    drag_display(v, 0, (10, 10), (210, 110))
    cb = win.model.page(0).cropbox
    check("cropping a cropped page nests correctly", abs(cb.x0 - 90) < 1 and abs(cb.y0 - 130) < 1
          and round(cb.width) == 200 and round(cb.height) == 100, str(cb))
    win.model_undo()
    win.model_undo()
    check("undo restores the full page", round(win.model.page(0).rect.width) == 595)
    # remove crop
    win.set_tool("crop")
    drag_display(v, 0, (50, 50), (300, 300))
    win.remove_crop(pages=list(range(len(win.model))))
    check("remove crop shows whole pages again",
          all(win.model.page(i).cropbox == win.model.page(i).mediabox for i in range(len(win.model))))
    # trim white margins
    win.trim_margins(pages=[0, 1])
    c0, c1 = win.model.page(0).cropbox, win.model.page(1).cropbox
    # page 1 also carries the stamps and marks added above; everything must stay inside the trimmed area
    pg0 = win.model.page(0)
    inside = all(fitz.Rect(0, 0, pg0.rect.width + 0.5, pg0.rect.height + 0.5).contains(a.rect) for a in pg0.annots())
    check("trim: smaller page that still holds every word and comment", c0.width < 520 and c0.height < 700
          and inside and pg0.search_for("Second paragraph"), str(c0))
    check("trim ignores a page-sized white background", c1.width < 300 and c1.height < 200, str(c1))
    check("trimmed content still searchable", win.model.page(1).search_for("Content only"))
    win.model_undo()

    # ------------------------------------------------------------------ export
    from folio import dialogs as D2
    outdir = os.path.join(OUT, "export")
    os.makedirs(outdir, exist_ok=True)
    for f in os.listdir(outdir):
        os.remove(os.path.join(outdir, f))

    def fake_export_exec(dlg, fmt_index):
        dlg.folder.setText(outdir)
        dlg.pages_box.setCurrentIndex(2)
        dlg.range.setText("1-2")
        dlg.fmt.setCurrentIndex(fmt_index)
        dlg.dpi.setValue(100)
        dlg._ok()
        return dlg.result() == 1
    D2.ExportImagesDialog.exec = lambda dlg: fake_export_exec(dlg, 0)
    win.export_images()
    pngs = sorted(f for f in os.listdir(outdir) if f.endswith(".png"))
    check("export pages as PNG", pngs == ["prep-1.png", "prep-2.png"], str(pngs))
    pix = fitz.Pixmap(os.path.join(outdir, pngs[0])) if pngs else None
    check("image resolution follows the dpi", pix and abs(pix.width - 595 * 100 / 72) < 3, str(pix.width if pix else None))
    D2.ExportImagesDialog.exec = lambda dlg: fake_export_exec(dlg, 1)
    win.export_images()
    check("export as JPEG", sorted(f for f in os.listdir(outdir) if f.endswith(".jpg")) == ["prep-1.jpg", "prep-2.jpg"])
    from PySide6.QtWidgets import QFileDialog
    txt = os.path.join(outdir, "prep.txt")
    QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (txt, ""))
    win.export_text()
    content = open(txt, encoding="utf-8").read() if os.path.exists(txt) else ""
    check("export text", "===== Page 1 =====" in content and "quick brown fox" in content
          and "===== Page 3 =====" in content and "Page three" in content)

    # ------------------------------------------------------- copy / move pages
    other = os.path.join(OUT, "other.pdf")
    d2 = fitz.open()
    for k in range(2):
        d2.new_page().insert_text((72, 100), f"Other {k + 1}", fontsize=16)
    d2.save(other)
    win.open_path(other)
    QApplication.processEvents()
    tab_b = win.current_tab
    tab_b.view.go_to_page(0)
    win.switch_to(win.find_tab(path))
    QApplication.processEvents()
    win.thumbs.clearSelection()
    for r in (0, 1):
        win.thumbs.item(r).setSelected(True)
    win.copy_pages_to(tab_b)
    tb = tab_b.model.doc
    order = [" ".join(tb[i].get_text().split())[:12] for i in range(len(tb))]
    check("copy pages into another tab (after its current page)", len(tb) == 4 and order[0].startswith("Other 1")
          and "quick" in tb[1].get_text() and order[3].startswith("Other 2"), str(order))
    check("copied pages keep their comments", any(a.type[1] == "Highlight" for a in tb[1].annots()))
    check("source unchanged by copy", len(win.model) == 3)
    win.thumbs.clearSelection()
    win.thumbs.item(2).setSelected(True)
    win.copy_pages_to(tab_b, move=True)
    check("move pages: removed from source, added to target", len(win.model) == 2 and len(tab_b.model) == 5)
    win.thumbs.clearSelection()
    for r in range(win.thumbs.count()):
        win.thumbs.item(r).setSelected(True)
    win.copy_pages_to(tab_b, move=True)
    check("moving every page is refused (a PDF needs a page)", len(win.model) == 2)
    tab_b.model.undo()
    check("undo in the target tab", len(tab_b.model) == 4)

    for t in list(win.tab_list):
        t.model.dirty = False
    win._ask_close_scope = lambda: "all"
    win.close()
    fails = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(fails)}/{len(results)} checks passed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
