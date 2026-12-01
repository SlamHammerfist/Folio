"""Comments panel: every annotation (highlights, notes, text boxes, drawings, stamps) in one list."""
import pymupdf as fitz
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QComboBox, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMenu, QVBoxLayout, QWidget,
)

from . import theme

KINDS = {  # annotation type -> (label, filter group)
    fitz.PDF_ANNOT_HIGHLIGHT: ("Highlight", "markup"), fitz.PDF_ANNOT_UNDERLINE: ("Underline", "markup"),
    fitz.PDF_ANNOT_STRIKE_OUT: ("Strikethrough", "markup"), fitz.PDF_ANNOT_SQUIGGLY: ("Squiggly", "markup"),
    fitz.PDF_ANNOT_TEXT: ("Note", "notes"), fitz.PDF_ANNOT_FREE_TEXT: ("Text box", "notes"),
    fitz.PDF_ANNOT_INK: ("Drawing", "drawings"), fitz.PDF_ANNOT_SQUARE: ("Box", "drawings"),
    fitz.PDF_ANNOT_CIRCLE: ("Ellipse", "drawings"), fitz.PDF_ANNOT_LINE: ("Line", "drawings"),
    fitz.PDF_ANNOT_POLYGON: ("Polygon", "drawings"), fitz.PDF_ANNOT_POLY_LINE: ("Polyline", "drawings"),
    fitz.PDF_ANNOT_STAMP: ("Stamp", "stamps"),
}
FILTERS = [("all", "All comments"), ("markup", "Highlights & markup"), ("notes", "Notes & text"),
           ("drawings", "Drawings & shapes"), ("stamps", "Stamps")]


def _swatch(rgb):
    pm = QPixmap(14, 14)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    c = QColor.fromRgbF(*rgb) if rgb else QColor("#9ca3af")
    p.setPen(c.darker(130))
    p.setBrush(c)
    p.drawRoundedRect(1, 1, 12, 12, 3, 3)
    p.end()
    return QIcon(pm)


def collect(doc):
    """[(page, xref, type, label, group, preview, rgb, author)] for every comment in the document."""
    out = []
    for i in range(len(doc)):
        page = doc[i]
        for a in page.annots():
            t = a.type[0]
            if t not in KINDS:
                continue
            label, group = KINDS[t]
            info = a.info or {}
            text = (info.get("content") or "").strip()
            if group == "markup":  # whole words whose centre lies inside the marked area
                try:
                    r = a.rect
                    words = [w[4] for w in page.get_text("words")
                             if r.contains(fitz.Point((w[0] + w[2]) / 2, (w[1] + w[3]) / 2))]
                    text = " ".join(words) or text
                except Exception:
                    pass
            if t == fitz.PDF_ANNOT_STAMP and not text:
                text = " ".join(page.get_text("text", clip=a.rect).split())
            if t == fitz.PDF_ANNOT_FREE_TEXT and (a.info.get("content") or "") in ("4", "8", "l"):
                text = {"4": "✓", "8": "✗", "l": "●"}[a.info["content"]]  # quick marks
                label = "Mark"
            colors = a.colors or {}
            rgb = colors.get("stroke") or colors.get("fill")
            if t == fitz.PDF_ANNOT_STAMP:
                from .viewer import STAMPS
                key = next((k for k in STAMPS if text.startswith(k.replace(" (date)", ""))), None)
                if key:
                    c = QColor(STAMPS[key])
                    rgb = (c.redF(), c.greenF(), c.blueF())
            if t == fitz.PDF_ANNOT_FREE_TEXT:
                try:
                    rgb = a.get_text_color() if hasattr(a, "get_text_color") else rgb
                except Exception:
                    pass
            out.append((i, a.xref, t, label, group, text, tuple(rgb) if rgb else None, info.get("title") or ""))
    return out


class CommentsPanel(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.stale = True
        self.items = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        top = QHBoxLayout()
        top.setContentsMargins(8, 6, 8, 6)
        self.header = QLabel("")
        self.filter = QComboBox()
        for key, label in FILTERS:
            self.filter.addItem(label, key)
        self.filter.currentIndexChanged.connect(self._fill)
        top.addWidget(self.header, 1)
        top.addWidget(self.filter)
        lay.addLayout(top)
        self.list = QListWidget()
        self.list.setIconSize(QSize(14, 14))
        self.list.setWordWrap(True)
        self.list.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.list.itemClicked.connect(self._go)
        self.list.itemActivated.connect(self._go)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        lay.addWidget(self.list, 1)
        self.restyle()

    def restyle(self):
        t = theme.current
        self.setStyleSheet(f"CommentsPanel {{ background:{t['panel']}; }}")
        self.header.setStyleSheet(f"color:{t['subtext']};")
        self.list.setStyleSheet(f"QListWidget {{ background:{t['panel']}; border:none; color:{t['text']}; }}"
                                f"QListWidget::item {{ padding:5px 6px; border-bottom:1px solid {t['border']}; }}"
                                f"QListWidget::item:selected {{ background:{t['thumb_sel']}; color:{t['text']}; }}")

    def invalidate(self):
        """Mark out of date; refresh now only if the panel is on screen (cheap on big documents)."""
        self.stale = True
        if self.isVisible():
            self.refresh()

    def showEvent(self, e):
        super().showEvent(e)
        if self.stale:
            self.refresh()

    def refresh(self):
        self.stale = False
        m = self.win.model
        self.items = collect(m.doc) if m.is_open else []
        self._fill()

    def _fill(self):
        key = self.filter.currentData()
        self.list.clear()
        shown = [c for c in self.items if key == "all" or c[4] == key]
        n = len(self.items)
        self.header.setText(("No comments in this document." if not n else
                             f"{n} comment{'s' if n != 1 else ''}")
                            + (f" · {len(shown)} shown" if key != "all" and n else ""))
        for page, xref, t, label, group, text, rgb, author in shown:
            preview = text if len(text) <= 90 else text[:87] + "…"
            line1 = f"{label}  ·  page {page + 1}" + (f"  ·  {author}" if author else "")
            it = QListWidgetItem(_swatch(rgb), line1 + (f"\n{preview}" if preview else ""))
            it.setData(Qt.UserRole, (page, xref))
            it.setToolTip(text or label)
            self.list.addItem(it)

    def _go(self, it):
        page, xref = it.data(Qt.UserRole)
        v = self.win.view
        if page >= len(v.widgets):
            return
        self.win.set_tool("select")
        rect = next((r for x, r, _t in v.annots(page) if x == xref), None)
        v.go_to_page(page)
        v.selected_annot = (page, xref)
        if rect is not None:
            v.ensure_rect_visible(page, rect)
        v.widgets[page].update()
        v.selection_changed.emit()

    def _menu(self, pos):
        it = self.list.itemAt(pos)
        if not it:
            return
        self._go(it)
        m = QMenu(self)
        m.addAction("Go to Comment", lambda: self._go(it))
        m.addAction("Change Color...", self.win.view.recolor_selected_annot)
        m.addAction("Delete", self.win.view.delete_selected_annot)
        m.exec(self.list.viewport().mapToGlobal(pos))
