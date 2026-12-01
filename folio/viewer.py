"""Continuous-scroll PDF page view with annotation / editing tools."""
import math
import re
from collections import OrderedDict

import pymupdf as fitz
from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QBrush, QColor, QCursor, QDesktopServices, QFont, QFontMetricsF, QImage,
    QPainter, QPainterPath, QPen, QPixmap,
)
from .richedit import FontCatalog, RichParagraphEditor, build_html, build_runs, place_html, plain_text
from PySide6.QtWidgets import (
    QApplication, QColorDialog, QFileDialog, QInputDialog, QLineEdit, QMenu,
    QMessageBox, QPlainTextEdit, QScrollArea, QVBoxLayout, QWidget,
)

PAGE_GAP = 14
MARGIN = 24
LAYOUTS = ("single", "continuous", "two", "two_cover")
MIN_ZOOM, MAX_ZOOM = 0.1, 8.0

TOOL_HINTS = {
    "select": "Select: drag to select text, click annotations to move/delete, click form fields to fill them.",
    "hand": "Hand: drag to scroll the page.",
    "text": "Add Text: click where the text should go, type, then click elsewhere.",
    "edit_text": "Edit Text: click a paragraph to edit it. Text re-wraps to fit; Enter adds a line break, Ctrl+Enter finishes.",
    "highlight": "Highlight: drag across text.",
    "underline": "Underline: drag across text.",
    "strike": "Strikethrough: drag across text.",
    "ink": "Draw: drag to draw freehand.",
    "rect": "Rectangle: drag to draw.",
    "ellipse": "Ellipse: drag to draw.",
    "line": "Line: drag to draw.",
    "arrow": "Arrow: drag to draw.",
    "note": "Sticky Note: click to place a comment.",
    "image": "Image: click or drag a box to place an image.",
    "signature": "Signature: click or drag a box to place your signature.",
    "whiteout": "Whiteout: drag over content to erase it with white.",
    "redact": "Redact: drag over content to permanently black it out (text underneath is removed).",
    "field_text": "Text Field: drag a box to add a fillable text field.",
    "field_check": "Checkbox: click or drag to add a fillable checkbox.",
    "crop": "Crop: drag a box around what to keep, then choose which pages to crop.",
    "stamp": "Stamp: click to place the stamp (choose which one from the arrow next to the tool).",
    "mark": "Mark: click to place a check mark, cross, dot or today's date (choose from the arrow).",
}

STAMPS = {  # label -> ink colour. Folio draws stamps itself so they read upright on rotated pages too.
    "Approved": "#15803d", "Not Approved": "#b91c1c", "Draft": "#b91c1c", "Final": "#1d4ed8",
    "Confidential": "#b91c1c", "For Comment": "#1d4ed8", "Expired": "#b45309", "Top Secret": "#b91c1c",
    "Received (date)": "#1d4ed8",
}


def stamp_png(label, rotation=0):
    """Stamp artwork (rounded border + bold lettering) as PNG bytes, turned to suit the page rotation."""
    import time
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF
    from PySide6.QtGui import QFont, QFontMetricsF, QPen, QTransform
    lines = ["RECEIVED", time.strftime("%d %b %Y").lstrip("0")] if label.startswith("Received") else [label.upper()]
    w, h = 900, (275 if len(lines) == 1 else 300)
    img = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.TextAntialiasing)
    ink = QColor(STAMPS.get(label, "#b91c1c"))
    p.setPen(QPen(ink, 16))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(QRectF(12, 12, w - 24, h - 24), 34, 34)
    f = QFont("Arial")
    f.setBold(True)
    if len(lines) == 1:
        f.setPixelSize(150)
        fm = QFontMetricsF(f)
        if fm.horizontalAdvance(lines[0]) > w - 120:
            f.setPixelSize(int(150 * (w - 120) / fm.horizontalAdvance(lines[0])))
        p.setFont(f)
        p.setPen(ink)
        p.drawText(QRectF(0, 0, w, h), Qt.AlignCenter, lines[0])
    else:
        f.setPixelSize(120)
        p.setFont(f)
        p.setPen(ink)
        p.drawText(QRectF(0, 30, w, 150), Qt.AlignCenter, lines[0])
        f.setPixelSize(80)
        f.setBold(False)
        p.setFont(f)
        p.drawText(QRectF(0, 165, w, 100), Qt.AlignCenter, lines[1])
    p.end()
    if rotation:
        img = img.transformed(QTransform().rotate(-rotation))
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    return bytes(ba)


MARKS = {"check": ("4", "ZaDb"), "cross": ("8", "ZaDb"), "dot": ("l", "ZaDb"), "date": (None, "helv")}

MARKUP_TYPES = {
    fitz.PDF_ANNOT_HIGHLIGHT, fitz.PDF_ANNOT_UNDERLINE,
    fitz.PDF_ANNOT_STRIKE_OUT, fitz.PDF_ANNOT_SQUIGGLY,
}
VERTEX_TYPES = {fitz.PDF_ANNOT_INK, fitz.PDF_ANNOT_LINE, fitz.PDF_ANNOT_POLY_LINE, fitz.PDF_ANNOT_POLYGON}
SKIP_TYPES = {fitz.PDF_ANNOT_LINK, fitz.PDF_ANNOT_POPUP}


def rgb(c: QColor):
    return (c.redF(), c.greenF(), c.blueF())


def base14_for(flags, fontname=""):
    """Pick the closest built-in font for a text span."""
    name = fontname.lower()
    bold = bool(flags & 16) or "bold" in name or "black" in name or "heavy" in name
    italic = bool(flags & 2) or "italic" in name or "oblique" in name
    mono = bool(flags & 8) or "courier" in name or "mono" in name
    serif = bool(flags & 4) or "times" in name or "serif" in name and "sans" not in name or "georgia" in name or "garamond" in name
    fam = "co" if mono else ("ti" if serif else "he")
    if fam == "he":
        return {(0, 0): "helv", (1, 0): "hebo", (0, 1): "heit", (1, 1): "hebi"}[(bold, italic)]
    if fam == "ti":
        return {(0, 0): "tiro", (1, 0): "tibo", (0, 1): "tiit", (1, 1): "tibi"}[(bold, italic)]
    return {(0, 0): "cour", (1, 0): "cobo", (0, 1): "coit", (1, 1): "cobi"}[(bold, italic)]


def _dist_to_rect(p, r):
    dx = max(r[0] - p.x, 0, p.x - r[2])
    dy = max(r[1] - p.y, 0, p.y - r[3])
    return math.hypot(dx, dy)


def _split_nbsp_words(words):
    """Some fonts read back spaces as U+00A0, gluing words together; split those 'words' apart."""
    out = []
    for w in words:
        text = w[4]
        if " " not in text:
            out.append(w)
            continue
        parts = [p for p in text.split(" ") if p]
        if not parts:
            continue
        x0, x1 = w[0], w[2]
        per = (x1 - x0) / max(1, len(text))
        pos = 0
        for k, part in enumerate(parts):
            start = text.index(part, pos)
            a = x0 + start * per
            out.append((a, w[1], a + len(part) * per, w[3], part, w[5], w[6], w[7] + k))
            pos = start + len(part)
    return out


class InlineEditor(QPlainTextEdit):
    """In-place text box used for adding/editing text and filling form fields."""

    def __init__(self, parent, pos, text, font_px, color, on_commit, single_line=False, min_width=60, fixed_rect=None,
                 wrap_width=None, family="Arial", bold=False, italic=False, min_height=0):
        super().__init__(parent)
        self.on_commit = on_commit
        self.single_line = single_line
        self._done = False
        self.fixed_rect = fixed_rect
        self.wrap_width = wrap_width
        self.min_height = min_height
        f = QFont(family)
        f.setPixelSize(max(6, int(round(font_px))))
        f.setBold(bold)
        f.setItalic(italic)
        self.setFont(f)
        self.setFrameStyle(0)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setLineWrapMode(QPlainTextEdit.WidgetWidth if wrap_width else QPlainTextEdit.NoWrap)
        self.document().setDocumentMargin(2)
        self.setStyleSheet(
            "QPlainTextEdit { background: rgb(255,255,255); color: %s;"
            " border: 1px dashed #2563eb; }" % color.name()
        )
        self.min_width = min_width
        self.setPlainText(text)
        self.move(pos)
        self.textChanged.connect(self._fit)
        self._fit()
        self.show()
        self.setFocus()
        self.selectAll()

    def _fit(self):
        if self.fixed_rect is not None:
            self.setGeometry(self.fixed_rect)
            return
        fm = QFontMetricsF(self.font())
        if self.wrap_width:
            pad = 2 * self.document().documentMargin() + 4
            text = self.toPlainText() or " "
            br = fm.boundingRect(QRectF(0, 0, self.wrap_width, 1e7), Qt.TextWordWrap, text + (" " if text.endswith("\n") else ""))
            h = max(br.height(), fm.lineSpacing()) + pad + fm.lineSpacing() * 0.5
            self.resize(int(self.wrap_width + pad), int(max(h, self.min_height)))
            return
        lines = self.toPlainText().split("\n") or [""]
        w = max([fm.horizontalAdvance(l) for l in lines] + [self.min_width]) + 16
        h = fm.lineSpacing() * max(1, len(lines)) + 10
        self.resize(int(w), int(h))

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.finish(False)
            return
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and (self.single_line or e.modifiers() & Qt.ControlModifier):
            self.finish(True)
            return
        super().keyPressEvent(e)

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        # Defer: focus may move to a context menu briefly.
        QTimer.singleShot(0, lambda: (not self.hasFocus()) and self.finish(True))

    def finish(self, accept):
        if self._done:
            return
        self._done = True
        text = self.toPlainText()
        self.hide()
        self.deleteLater()
        self.on_commit(text if accept else None)


class PageWidget(QWidget):
    def __init__(self, view, index):
        super().__init__()
        self.view = view
        self.index = index
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.setFocusPolicy(Qt.ClickFocus)

    def paintEvent(self, e):
        p = QPainter(self)
        pm = self.view.pixmap_for(self.index)
        if pm is not None:
            p.drawPixmap(0, 0, pm)
        else:
            p.fillRect(self.rect(), Qt.white)
        p.setRenderHint(QPainter.Antialiasing)
        self.view.paint_overlay(p, self.index)
        p.end()

    def mousePressEvent(self, e):
        self.view.on_mouse("press", self, e)

    def mouseMoveEvent(self, e):
        self.view.on_mouse("move", self, e)

    def mouseReleaseEvent(self, e):
        self.view.on_mouse("release", self, e)

    def mouseDoubleClickEvent(self, e):
        self.view.on_mouse("double", self, e)

    def contextMenuEvent(self, e):
        self.view.on_context_menu(self, e)


class PageContainer(QWidget):
    """Holds the page widgets; paints the canvas and a soft shadow under each page."""

    def __init__(self, view):
        super().__init__()
        self.view = view
        self.bg = QColor("#e5e7eb")
        self.shadow = 40

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(e.rect(), self.bg)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        clip = e.rect().adjusted(-12, -12, 12, 12)
        for w in self.view.widgets:
            if not w.isVisible() or not w.geometry().intersects(clip):
                continue
            r = QRectF(w.geometry())
            for k in range(8, 0, -1):
                a = int(self.shadow * (1 - k / 9) ** 2 / 3)
                if a <= 0:
                    continue
                p.setBrush(QColor(0, 0, 0, a))
                g = k * 0.9
                p.drawRoundedRect(r.adjusted(-g, -g + 2, g, g + 2), 2 + g, 2 + g)
        p.end()


class DocumentView(QScrollArea):
    page_changed = Signal(int)
    zoom_changed = Signal(float)
    status = Signal(str)
    tool_changed = Signal(str)
    selection_changed = Signal()
    crop_requested = Signal(int, object)  # page, crop box in display coordinates

    def __init__(self, model, parent=None):
        super().__init__(parent)
        self.model = model
        self.zoom = 1.0
        self.tool = "select"
        self.pen_color = QColor("#e11d48")
        self.highlight_color = QColor("#facc15")
        self.text_color = QColor("#111827")
        self.stroke_width = 2.0
        self.font_size = 12.0
        self.signature_provider = None  # callable -> path or None
        self.stamp_kind = "Approved"
        self.mark_kind = "check"

        self.infos = []        # per page: (w, h, rot_mat, derot_mat, rotation)
        self.widgets = []
        self._pix = OrderedDict()
        self._words = {}
        self._annots = {}
        self._fields = {}
        self._links = {}
        self._drag = None
        self.text_sel = None         # (page, lo, hi)
        self.selected_annot = None   # (page, xref)
        self.search_hits = []        # [(page, Rect)] - first line of each match
        self.search_rects = []       # [[Rect, ...]] - every line of each match
        self.search_context = []     # [(before, match, after)]
        self.search_index = -1
        self._tindex = {}            # page -> (text, [char bbox or None])
        self.editor = None
        self._current_page = 0

        self.container = PageContainer(self)
        self.container.setObjectName("pageContainer")
        self.bottom_pad = MARGIN   # room below the last page (the floating page pill sits there)
        self.layout_mode = "continuous"
        self._rows = []        # [[page, ...], ...] in display order
        self._row_tops = []    # y of each displayed row
        self._wheel_accum = 0
        self.setWidget(self.container)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)  # stable width for centring
        self.setWidgetResizable(False)
        self.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        self.dark_pages = False
        from . import theme
        self.set_canvas_color(theme.current["canvas"])
        self.verticalScrollBar().valueChanged.connect(self._on_scroll)
        self.setFocusPolicy(Qt.StrongFocus)

        model.changed.connect(self._on_model_changed)

    def set_canvas_color(self, color, shadow=None):
        self.setStyleSheet(f"QScrollArea {{ background: {color}; border: none; }}")
        self.container.bg = QColor(color)
        if shadow is not None:
            self.container.shadow = shadow
        self.container.update()

    def set_left_inset(self, px):
        """Keep a strip on the left free of pages (the floating tool palette sits there)."""
        if self.viewportMargins().left() != px:
            self.setViewportMargins(px, 0, 0, 0)

    def set_dark_pages(self, on):
        """Night reading: show pages with inverted colours (display only)."""
        if bool(on) != self.dark_pages:
            self.dark_pages = bool(on)
            self._pix.clear()
            for w in self.widgets:
                w.update()

    # ------------------------------------------------------------------ build
    @property
    def doc(self):
        return self.model.doc

    def _on_model_changed(self, pages):
        if pages is None:
            self.rebuild()
        elif pages:
            for i in pages:
                self.refresh_page(i)

    def rebuild(self):
        keep = self._current_page
        self._close_editor()
        for w in self.widgets:
            w.setParent(None)
            w.deleteLater()
        self.widgets = []
        self.infos = []
        self._clear_caches()
        self.text_sel = None
        self.selected_annot = None
        self.search_hits = []
        self.search_rects = []
        self.search_context = []
        self.search_index = -1
        if self.doc is None:
            self.container.resize(10, 10)
            return
        for i, page in enumerate(self.doc):
            r = page.rect
            self.infos.append((r.width, r.height, page.rotation_matrix, page.derotation_matrix, page.rotation))
            pw = PageWidget(self, i)
            self.widgets.append(pw)
            pw.setParent(self.container)
            pw.show()  # children added to a visible parent stay hidden until shown
        self._apply_sizes()
        if self.widgets:
            self.go_to_page(min(keep, len(self.widgets) - 1))
        self.selection_changed.emit()

    def _clear_caches(self):
        self._pix.clear()
        self._words.clear()
        self._annots.clear()
        self._fields.clear()
        self._links.clear()
        self._tindex.clear()

    def refresh_page(self, i):
        if not (0 <= i < len(self.widgets)):
            return
        page = self.doc[i]
        r = page.rect
        old = self.infos[i]
        self.infos[i] = (r.width, r.height, page.rotation_matrix, page.derotation_matrix, page.rotation)
        for c in (self._pix, self._words, self._annots, self._fields, self._links, self._tindex):
            c.pop(i, None)
        if (old[0], old[1]) != (r.width, r.height):
            self._apply_sizes()
        self.widgets[i].update()

    def _apply_sizes(self):
        for pw, info in zip(self.widgets, self.infos):
            pw.setFixedSize(max(1, int(info[0] * self.zoom)), max(1, int(info[1] * self.zoom)))
        self._relayout()

    # ------------------------------------------------------------ page layout
    def rows(self):
        """Pages grouped into display rows for the current layout."""
        n = len(self.widgets)
        if self.layout_mode in ("two", "two_cover"):
            out, k = [], 0
            if self.layout_mode == "two_cover" and n:
                out.append([0])
                k = 1
            while k < n:
                out.append(list(range(k, min(k + 2, n))))
                k += 2
            return out
        return [[i] for i in range(n)]

    def row_of(self, i):
        for r, row in enumerate(self._rows):
            if i in row:
                return r
        return 0

    def set_layout_mode(self, mode):
        if mode not in LAYOUTS or mode == self.layout_mode:
            return
        keep = self.current_page()
        self.layout_mode = mode
        self._relayout()
        if self.widgets:
            self.go_to_page(keep)

    def _relayout(self):
        """Position every page widget for the current layout and zoom."""
        self._rows = self.rows()
        two = self.layout_mode in ("two", "two_cover")
        vw = self.viewport().width()
        widths = [sum(self.widgets[i].width() for i in row) + PAGE_GAP * (len(row) - 1) for row in self._rows]
        if two:  # pages meet at the centre line, so reserve room for two of the widest page
            half = max((w.width() for w in self.widgets), default=0)
            content_w = 2 * half + PAGE_GAP + 2 * MARGIN
        else:
            content_w = max(widths, default=0) + 2 * MARGIN
        cw = max(content_w, vw)
        shown = range(len(self._rows))
        if self.layout_mode == "single" and self._rows:
            shown = [min(self.row_of(self._current_page), len(self._rows) - 1)]
        visible = set()
        self._row_tops = [0] * len(self._rows)
        y = MARGIN
        mid = cw / 2
        for r in shown:
            row = self._rows[r]
            h = max(self.widgets[i].height() for i in row)
            self._row_tops[r] = y
            if two:
                if len(row) == 2:
                    a, b = self.widgets[row[0]], self.widgets[row[1]]
                    a.move(int(mid - PAGE_GAP / 2 - a.width()), y)
                    b.move(int(mid + PAGE_GAP / 2), y)
                else:  # the cover sits on the right; a last odd page on the left
                    w = self.widgets[row[0]]
                    right = self.layout_mode == "two_cover" and row[0] == 0
                    w.move(int(mid + PAGE_GAP / 2) if right else int(mid - PAGE_GAP / 2 - w.width()), y)
            else:
                w = self.widgets[row[0]]
                w.move(int((cw - w.width()) / 2), y)
            visible.update(row)
            y += h + PAGE_GAP
        for i, w in enumerate(self.widgets):
            w.setVisible(i in visible)
        self.container.resize(int(cw), int(max(y - PAGE_GAP + self.bottom_pad, 10)))
        self.container.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.widgets:
            self._relayout()

    # ---------------------------------------------------------------- render
    def pixmap_for(self, i):
        if i in self._pix:
            self._pix.move_to_end(i)
            return self._pix[i]
        if self.doc is None or i >= len(self.doc):
            return None
        dpr = self.devicePixelRatioF()
        scale = self.zoom * dpr
        try:
            pix = self.doc[i].get_pixmap(matrix=fitz.Matrix(scale, scale), annots=True, alpha=False)
        except Exception:
            return None
        img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
        if self.dark_pages:
            img.invertPixels()
        pm = QPixmap.fromImage(img)
        pm.setDevicePixelRatio(dpr)
        self._pix[i] = pm
        while len(self._pix) > 30:
            self._pix.popitem(last=False)
        return pm

    # ------------------------------------------------------------ coord maps
    def to_display(self, pos):
        return fitz.Point(pos.x() / self.zoom, pos.y() / self.zoom)

    def to_unrot(self, i, pos):
        return self.to_display(pos) * self.infos[i][3]

    def rect_to_widget(self, i, rect):
        r = fitz.Rect(rect) * self.infos[i][2]
        z = self.zoom
        return QRectF(r.x0 * z, r.y0 * z, r.width * z, r.height * z)

    def point_to_widget(self, i, pt):
        p = fitz.Point(pt) * self.infos[i][2]
        return QPointF(p.x * self.zoom, p.y * self.zoom)

    # ------------------------------------------------------------- caches
    def words(self, i):
        if i not in self._words:
            try:
                self._words[i] = _split_nbsp_words(self.doc[i].get_text("words"))
            except Exception:
                self._words[i] = []
        return self._words[i]

    def annots(self, i):
        if i not in self._annots:
            out = []
            page = self.doc[i]
            for a in page.annots():
                t = a.type[0]
                if t in SKIP_TYPES:
                    continue
                out.append((a.xref, fitz.Rect(a.rect), t))
            self._annots[i] = out
        return self._annots[i]

    def fields(self, i):
        if i not in self._fields:
            page = self.doc[i]
            self._fields[i] = [(w.xref, fitz.Rect(w.rect), w.field_type) for w in page.widgets()]
        return self._fields[i]

    def links(self, i):
        if i not in self._links:
            self._links[i] = self.doc[i].get_links()
        return self._links[i]

    def annot_at(self, i, u):
        hits = [(r.width * r.height, xref, r, t) for xref, r, t in self.annots(i)
                if fitz.Rect(r.x0 - 3, r.y0 - 3, r.x1 + 3, r.y1 + 3).contains(u)]
        if not hits:
            return None
        hits.sort(key=lambda h: h[0])
        return hits[0][1], hits[0][2], hits[0][3]

    def field_at(self, i, u):
        for xref, r, t in self.fields(i):
            if r.contains(u):
                return xref, r, t
        return None

    def link_at(self, i, u):
        for ln in self.links(i):
            if fitz.Rect(ln["from"]).contains(u):
                return ln
        return None

    def word_index_at(self, i, u, tol=4.0):
        best, bd = None, tol
        for k, w in enumerate(self.words(i)):
            d = _dist_to_rect(u, w)
            if d == 0:
                return k
            if d < bd:
                best, bd = k, d
        return best

    # --------------------------------------------------------------- zoom
    def set_zoom(self, z):
        z = max(MIN_ZOOM, min(MAX_ZOOM, z))
        if abs(z - self.zoom) < 1e-4 or not self.widgets:
            self.zoom = z
            self.zoom_changed.emit(z)
            return
        i = self.current_page()
        w = self.widgets[i]
        vbar = self.verticalScrollBar()
        frac = (vbar.value() - w.y()) / max(1, w.height())
        self._close_editor()
        self.zoom = z
        self._pix.clear()
        self._apply_sizes()
        vbar.setValue(int(w.y() + frac * w.height()))
        self._center_h(i)
        self.zoom_changed.emit(z)

    def fit_width(self):
        if not self.infos:
            return
        avail = self.viewport().width() - 2 * MARGIN - 4
        row = self.rows()[self.row_of(self.current_page())] if self._rows else [self.current_page()]
        if self.layout_mode in ("two", "two_cover"):
            widest = max(info[0] for info in self.infos)
            self.set_zoom((avail - PAGE_GAP) / (2 * widest))
        else:
            self.set_zoom(avail / self.infos[row[0]][0])

    def fit_page(self):
        if not self.infos:
            return
        row = self.rows()[self.row_of(self.current_page())] if self._rows else [self.current_page()]
        width = sum(self.infos[i][0] for i in row)
        height = max(self.infos[i][1] for i in row)
        zw = (self.viewport().width() - 2 * MARGIN - PAGE_GAP * (len(row) - 1) - 4) / width
        zh = (self.viewport().height() - MARGIN - self.bottom_pad) / height
        self.set_zoom(min(zw, zh))
        self.go_to_page(self.current_page())

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            step = 1.12 if e.angleDelta().y() > 0 else 1 / 1.12
            self.set_zoom(self.zoom * step)
            e.accept()
            return
        if self.layout_mode == "single" and self.widgets:
            bar = self.verticalScrollBar()
            dy = e.angleDelta().y()
            at_end = (dy < 0 and bar.value() >= bar.maximum()) or (dy > 0 and bar.value() <= bar.minimum())
            if at_end:
                self._wheel_accum += dy
                if abs(self._wheel_accum) >= 120:  # one notch at the edge turns the page
                    step = -1 if self._wheel_accum > 0 else 1
                    self._wheel_accum = 0
                    self.step_row(step, from_bottom=step < 0)
                e.accept()
                return
            self._wheel_accum = 0
        super().wheelEvent(e)

    def step_row(self, delta, from_bottom=False):
        """Next/previous page (or pair of pages in two-page layouts)."""
        if not self._rows:
            return
        r = max(0, min(len(self._rows) - 1, self.row_of(self.current_page()) + delta))
        self.go_to_page(self._rows[r][0])
        if from_bottom and self.layout_mode == "single":
            self.verticalScrollBar().setValue(self.verticalScrollBar().maximum())

    # ---------------------------------------------------------- navigation
    def current_page(self):
        return self._current_page

    def _on_scroll(self, _v=None):
        if not self.widgets:
            return
        if self.layout_mode == "single" or not self._rows:
            return  # one row on screen; the current page only changes by turning pages
        mid = self.verticalScrollBar().value() + self.viewport().height() / 3
        lo, hi = 0, len(self._rows) - 1
        while lo < hi:
            m = (lo + hi + 1) // 2
            if self._row_tops[m] <= mid:
                lo = m
            else:
                hi = m - 1
        lo = self._rows[lo][0]
        if lo != self._current_page:
            self._current_page = lo
            self.page_changed.emit(lo)

    def go_to_page(self, i):
        if not self.widgets:
            return
        i = max(0, min(i, len(self.widgets) - 1))
        self._current_page = i
        if self.layout_mode == "single":
            self._relayout()  # show this page's row
            self.verticalScrollBar().setValue(0)
        else:
            self.verticalScrollBar().setValue(self.widgets[i].y() - 10)
        self._center_h(i)
        self.page_changed.emit(i)

    def _center_h(self, i):
        """Keep page i's row horizontally centred in the viewport (matters when zoomed in)."""
        if self.layout_mode in ("two", "two_cover"):
            centre = self.container.width() / 2
        else:
            w = self.widgets[i]
            centre = w.x() + w.width() / 2
        self.horizontalScrollBar().setValue(int(centre - self.viewport().width() / 2))

    def ensure_rect_visible(self, i, rect):
        if self.layout_mode == "single" and self.row_of(i) != self.row_of(self.current_page()):
            self.go_to_page(i)  # bring that page on screen first
        r = self.rect_to_widget(i, rect)
        w = self.widgets[i]
        self.ensureVisible(int(w.x() + r.center().x()), int(w.y() + r.center().y()), 80, 120)

    # --------------------------------------------------------------- tools
    def set_tool(self, tool):
        self._close_editor()
        self.tool = tool
        self._drag = None
        if tool not in ("select",):
            self.selected_annot = None
        cur = {
            "hand": Qt.OpenHandCursor, "select": Qt.ArrowCursor, "edit_text": Qt.IBeamCursor,
            "highlight": Qt.IBeamCursor, "underline": Qt.IBeamCursor, "strike": Qt.IBeamCursor,
            "text": Qt.IBeamCursor,
        }.get(tool, Qt.CrossCursor)
        for w in self.widgets:
            w.setCursor(cur)
            w.update()
        self.tool_changed.emit(tool)
        self.status.emit(TOOL_HINTS.get(tool, ""))

    def _close_editor(self):
        if self.editor is not None:
            ed = self.editor
            self.editor = None
            try:
                ed.finish(True)
            except RuntimeError:
                pass

    # ---------------------------------------------------------- mouse
    def on_mouse(self, kind, w, e):
        if self.doc is None:
            return
        i = w.index
        pos = e.position()
        d = self.to_display(pos)
        u = d * self.infos[i][3]
        tool = self.tool

        if kind == "double" and e.button() == Qt.LeftButton:
            if tool == "select":
                hit = self.annot_at(i, u)
                if hit and hit[2] in (fitz.PDF_ANNOT_FREE_TEXT, fitz.PDF_ANNOT_TEXT):
                    self.edit_annot_text(i, hit[0])
                    return
            return

        if kind == "press":
            if e.button() != Qt.LeftButton:
                return
            if self.editor is not None:
                self._close_editor()
                return
            self._drag = {"i": i, "w": w, "start_d": d, "cur_d": d, "start_u": u,
                          "points": [u], "moved": False, "mode": tool,
                          "gpos": e.globalPosition()}
            if tool == "hand":
                self._drag["scroll"] = (self.horizontalScrollBar().value(), self.verticalScrollBar().value())
                w.setCursor(Qt.ClosedHandCursor)
            elif tool == "select":
                fld = self.field_at(i, u)
                if fld:
                    self._drag = None
                    self.fill_field(i, fld[0], w)
                    return
                hit = self.annot_at(i, u)
                prev = self.selected_annot
                if hit:
                    self.selected_annot = (i, hit[0])
                    self._drag["mode"] = "move" if hit[2] not in MARKUP_TYPES else "none"
                    self._drag["annot_rect"] = hit[1]
                    self.text_sel = None
                else:
                    self.selected_annot = None
                    ln = self.link_at(i, u)
                    if ln:
                        self._drag["mode"] = "link"
                        self._drag["link"] = ln
                    else:
                        self._drag["mode"] = "textsel"
                    if self.text_sel:
                        old = self.text_sel[0]
                        self.text_sel = None
                        self.widgets[old].update()
                if prev and prev[0] != i and prev[0] < len(self.widgets):
                    self.widgets[prev[0]].update()
                self.selection_changed.emit()
            elif tool in ("highlight", "underline", "strike"):
                self.text_sel = None
            w.update()
            return

        if kind == "move":
            if self._drag is None or self._drag["i"] != i or not (e.buttons() & Qt.LeftButton):
                self._update_hover(w, i, u)
                return
            dr = self._drag
            dr["cur_d"] = d
            if (e.globalPosition() - dr["gpos"]).manhattanLength() > 3:
                dr["moved"] = True
            mode = dr["mode"]
            if mode == "hand":
                delta = e.globalPosition() - dr["gpos"]
                self.horizontalScrollBar().setValue(int(dr["scroll"][0] - delta.x()))
                self.verticalScrollBar().setValue(int(dr["scroll"][1] - delta.y()))
                return
            if mode == "ink":
                dr["points"].append(u)
            if mode in ("textsel", "highlight", "underline", "strike") and dr["moved"]:
                self._update_text_selection(i, dr["start_u"], u)
            w.update()
            return

        if kind == "release":
            if e.button() != Qt.LeftButton or self._drag is None:
                return
            dr = self._drag
            self._drag = None
            if dr["mode"] == "hand":
                w.setCursor(Qt.OpenHandCursor)
                return
            try:
                self._finish_drag(dr, i, d, u)
            except Exception as ex:  # never let a tool error kill the app
                QMessageBox.warning(self, "Folio", f"That action failed:\n{ex}")
            w.update()

    def _update_hover(self, w, i, u):
        if self.tool == "select":
            if self.field_at(i, u) or self.link_at(i, u):
                w.setCursor(Qt.PointingHandCursor)
            elif self.annot_at(i, u):
                hit = self.annot_at(i, u)
                w.setCursor(Qt.SizeAllCursor if hit[2] not in MARKUP_TYPES else Qt.ArrowCursor)
            elif self.word_index_at(i, u, tol=1.0) is not None:
                w.setCursor(Qt.IBeamCursor)
            else:
                w.setCursor(Qt.ArrowCursor)

    def _update_text_selection(self, i, a, b):
        ws = self.words(i)
        if not ws:
            self.text_sel = None
            return
        ka = self.word_index_at(i, a, tol=1e9)
        kb = self.word_index_at(i, b, tol=1e9)
        if ka is None or kb is None:
            self.text_sel = None
            return
        lo, hi = min(ka, kb), max(ka, kb)
        self.text_sel = (i, lo, hi)
        self.selection_changed.emit()

    def selected_line_rects(self):
        """Selected words merged into one rect per text line (unrotated coords)."""
        if not self.text_sel:
            return []
        i, lo, hi = self.text_sel
        lines = OrderedDict()
        for w in self.words(i)[lo:hi + 1]:
            key = (w[5], w[6])
            r = fitz.Rect(w[:4])
            lines[key] = lines[key] | r if key in lines else r
        return list(lines.values())

    def selected_text(self):
        if not self.text_sel:
            return ""
        i, lo, hi = self.text_sel
        out, last = [], None
        for w in self.words(i)[lo:hi + 1]:
            key = (w[5], w[6])
            if last is not None:
                out.append(" " if key == last else "\n")
            out.append(w[4])
            last = key
        return "".join(out)

    def copy_selection(self):
        t = self.selected_text()
        if t:
            QApplication.clipboard().setText(t)
            self.status.emit("Copied %d characters." % len(t))

    # ------------------------------------------------------- finish a drag
    def _drag_rect_d(self, dr):
        a, b = dr["start_d"], dr["cur_d"]
        return fitz.Rect(min(a.x, b.x), min(a.y, b.y), max(a.x, b.x), max(a.y, b.y))

    def _finish_drag(self, dr, i, d, u):
        mode = dr["mode"]
        page = self.doc[i]
        rot = self.infos[i][4]
        derot = self.infos[i][3]
        moved = dr["moved"]
        rect_d = self._drag_rect_d(dr)
        rect_u = (rect_d * derot).normalize()

        if mode == "textsel":
            if not moved:
                self.text_sel = None
            self.selection_changed.emit()
            return
        if mode == "link":
            if not moved:
                self._follow_link(dr["link"])
            return
        if mode == "move":
            if moved and self.selected_annot:
                du = d * derot - dr["start_u"]
                self.model.checkpoint()
                new_xref = self._move_annot(page, self.selected_annot[1], du.x, du.y)
                self.selected_annot = (i, new_xref)
                self.model.mark_changed({i})
            return
        if mode in ("highlight", "underline", "strike"):
            if not moved:
                self._update_text_selection(i, dr["start_u"], dr["start_u"])
            rects = self.selected_line_rects() if self.text_sel else []
            if not rects and mode == "highlight" and moved and rect_u.width > 2 and rect_u.height > 2:
                rects = [rect_u]
            if rects:
                self.add_markup(mode, i, rects)
            self.text_sel = None
            return
        if mode == "edit_text":
            self.begin_edit_text(i, u, dr["w"])
            return
        if mode == "text":
            self.begin_add_text(i, dr["start_d"], dr["w"])
            return
        if mode == "note":
            text, ok = QInputDialog.getMultiLineText(self, "Sticky Note", "Comment:")
            if ok and text.strip():
                self.model.checkpoint()
                a = page.add_text_annot(u, text, icon="Comment")
                a.set_colors(stroke=rgb(self.highlight_color))
                a.update()
                self.model.mark_changed({i})
            return

        # rectangle-ish tools
        if mode in ("rect", "ellipse", "whiteout", "redact", "field_text", "crop") and not moved:
            return
        if mode == "crop":
            if rect_d.width >= 20 and rect_d.height >= 20:
                self.crop_requested.emit(i, fitz.Rect(rect_d))
            return
        if mode in ("line", "arrow", "ink") and not moved:
            return
        self.model.checkpoint()
        changed = True
        if mode == "ink":
            pts = [(p.x, p.y) for p in dr["points"]]
            a = page.add_ink_annot([pts])
            a.set_border(width=self.stroke_width)
            a.set_colors(stroke=rgb(self.pen_color))
            a.update()
        elif mode == "rect":
            a = page.add_rect_annot(rect_u)
            a.set_border(width=self.stroke_width)
            a.set_colors(stroke=rgb(self.pen_color))
            a.update()
        elif mode == "ellipse":
            a = page.add_circle_annot(rect_u)
            a.set_border(width=self.stroke_width)
            a.set_colors(stroke=rgb(self.pen_color))
            a.update()
        elif mode in ("line", "arrow"):
            a = page.add_line_annot(dr["start_u"], u)
            a.set_border(width=self.stroke_width)
            a.set_colors(stroke=rgb(self.pen_color), fill=rgb(self.pen_color))
            if mode == "arrow":
                a.set_line_ends(fitz.PDF_ANNOT_LE_NONE, fitz.PDF_ANNOT_LE_OPEN_ARROW)
            a.update()
        elif mode in ("whiteout", "redact"):
            fill = (1, 1, 1) if mode == "whiteout" else (0, 0, 0)
            page.add_redact_annot(rect_u, fill=fill)
            page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_PIXELS)
        elif mode in ("image", "signature"):
            path = self._pick_image() if mode == "image" else (self.signature_provider() if self.signature_provider else None)
            if not path:
                self.model.discard_checkpoint()
                return
            if not moved or rect_d.width < 5:
                pm = QImage(path)
                aspect = pm.height() / max(1, pm.width())
                wpt = 160 if mode == "signature" else 200
                rect_d = fitz.Rect(d.x, d.y, d.x + wpt, d.y + wpt * aspect)
                rect_u = (rect_d * derot).normalize()
            page.insert_image(rect_u, filename=path, keep_proportion=True, rotate=rot, overlay=True)
        elif mode == "stamp":
            self._place_stamp(page, d, rect_d if moved and rect_d.width >= 20 else None, derot, rot)
        elif mode == "mark":
            self._place_mark(page, d, rect_d if moved and rect_d.width >= 6 else None, derot, rot)
        elif mode in ("field_text", "field_check"):
            if mode == "field_check" and (not moved or rect_d.width < 6):
                rect_d = fitz.Rect(d.x, d.y, d.x + 14, d.y + 14)
                rect_u = (rect_d * derot).normalize()
            wdg = fitz.Widget()
            wdg.rect = rect_u
            names = set()
            for pg in self.doc:
                names.update(f.field_name for f in pg.widgets())
            base = "Text" if mode == "field_text" else "Check"
            n = 1
            while f"{base}{n}" in names:
                n += 1
            wdg.field_name = f"{base}{n}"
            if mode == "field_text":
                wdg.field_type = fitz.PDF_WIDGET_TYPE_TEXT
                wdg.text_fontsize = 0
                wdg.field_value = ""
            else:
                wdg.field_type = fitz.PDF_WIDGET_TYPE_CHECKBOX
                wdg.field_value = False
            wdg.border_color = (0.4, 0.45, 0.55)
            wdg.border_width = 1
            wdg.fill_color = (0.93, 0.95, 1.0)
            page.add_widget(wdg)
        else:
            changed = False
        if changed:
            self.model.mark_changed({i})
        else:
            self.model.discard_checkpoint()

    def _place_stamp(self, page, d, rect_d, derot, rot):
        kind = self.stamp_kind if self.stamp_kind in STAMPS else "Approved"
        if rect_d is None:
            w, h = (170, 52) if not kind.startswith("Received") else (180, 60)
            rect_d = fitz.Rect(d.x, d.y, d.x + w, d.y + h)
        rect_u = (rect_d * derot).normalize()
        a = page.add_stamp_annot(rect_u, stamp=stamp_png(kind, rot))
        a.set_info(content=kind.replace(" (date)", "") if not kind.startswith("Received")
                   else "Received " + __import__("time").strftime("%d %b %Y").lstrip("0"), subject="Stamp")
        a.update()

    def _place_mark(self, page, d, rect_d, derot, rot):
        char, font = MARKS.get(self.mark_kind, MARKS["check"])
        size = self.font_size * 1.5
        color = rgb(self.pen_color)
        if char is None:  # today's date
            import time
            char = time.strftime("%d %b %Y").lstrip("0")
            size = self.font_size
            color = rgb(self.text_color)
        if rect_d is None:
            width = fitz.get_text_length(char, "zadb" if font == "ZaDb" else "helv", size) + size * 0.6
            rect_d = fitz.Rect(d.x - size * 0.3, d.y - size * 0.6, d.x - size * 0.3 + width, d.y + size * 0.8)
        else:
            size = max(6, rect_d.height * 0.7)
        rect_u = (rect_d * derot).normalize()
        a = page.add_freetext_annot(rect_u, char, fontsize=size, fontname=font, text_color=color, rotate=rot)
        a.update()

    def _pick_image(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose an image", "",
                                              "Images (*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff)")
        return path or None

    def _follow_link(self, ln):
        kind = ln.get("kind")
        if kind == fitz.LINK_GOTO and ln.get("page", -1) >= 0:
            self.go_to_page(ln["page"])
        elif kind == fitz.LINK_URI and ln.get("uri"):
            QDesktopServices.openUrl(QUrl(ln["uri"]))

    # ------------------------------------------------------- annotations
    def add_markup(self, mode, i, rects):
        page = self.doc[i]
        self.model.checkpoint()
        if mode == "highlight":
            a = page.add_highlight_annot(rects)
            a.set_colors(stroke=rgb(self.highlight_color))
        elif mode == "underline":
            a = page.add_underline_annot(rects)
            a.set_colors(stroke=rgb(self.pen_color))
        else:
            a = page.add_strikeout_annot(rects)
            a.set_colors(stroke=rgb(self.pen_color))
        a.update()
        self.model.mark_changed({i})

    def markup_selection(self, mode):
        if not self.text_sel:
            return
        i = self.text_sel[0]
        rects = self.selected_line_rects()
        self.text_sel = None
        if mode == "redact":
            self.model.checkpoint()
            page = self.doc[i]
            for r in rects:
                page.add_redact_annot(r, fill=(0, 0, 0))
            page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_PIXELS)
            self.model.mark_changed({i})
        else:
            self.add_markup(mode, i, rects)

    def _move_annot(self, page, xref, dx, dy):
        a = page.load_annot(xref)
        t = a.type[0]
        if t in VERTEX_TYPES:
            verts = a.vertices
            colors = a.colors
            width = (a.border or {}).get("width", 1) or 1
            opacity = a.opacity
            ends = a.line_ends
            page.delete_annot(a)
            if t == fitz.PDF_ANNOT_INK:
                new = page.add_ink_annot([[(x + dx, y + dy) for (x, y) in s] for s in verts])
            elif t == fitz.PDF_ANNOT_LINE:
                (x1, y1), (x2, y2) = verts[0], verts[1]
                new = page.add_line_annot((x1 + dx, y1 + dy), (x2 + dx, y2 + dy))
                if ends:
                    new.set_line_ends(*ends)
            elif t == fitz.PDF_ANNOT_POLY_LINE:
                new = page.add_polyline_annot([(x + dx, y + dy) for (x, y) in verts])
            else:
                new = page.add_polygon_annot([(x + dx, y + dy) for (x, y) in verts])
            new.set_border(width=width)
            new.set_colors(stroke=colors.get("stroke"), fill=colors.get("fill"))
            if opacity is not None and 0 <= opacity < 1:
                new.set_opacity(opacity)
            new.update()
            return new.xref
        r = a.rect
        a.set_rect(fitz.Rect(r.x0 + dx, r.y0 + dy, r.x1 + dx, r.y1 + dy))
        return xref

    def delete_selected_annot(self):
        if not self.selected_annot:
            return False
        i, xref = self.selected_annot
        page = self.doc[i]
        self.model.checkpoint()
        page.delete_annot(page.load_annot(xref))
        self.selected_annot = None
        self.model.mark_changed({i})
        self.selection_changed.emit()
        return True

    def recolor_selected_annot(self):
        if not self.selected_annot:
            return
        i, xref = self.selected_annot
        c = QColorDialog.getColor(self.pen_color, self, "Annotation color")
        if not c.isValid():
            return
        page = self.doc[i]
        a = page.load_annot(xref)
        self.model.checkpoint()
        if a.type[0] == fitz.PDF_ANNOT_FREE_TEXT:
            a.update(text_color=rgb(c))
        else:
            fill = a.colors.get("fill")
            a.set_colors(stroke=rgb(c), fill=rgb(c) if fill else None)
            a.update()
        self.model.mark_changed({i})

    # ------------------------------------------------------- text tools
    def _open_editor(self, w, pos, text, font_pt, color, commit, single_line=False, fixed_rect=None, **style):
        self._close_editor()

        def done(result):
            if self.editor is ed:
                self.editor = None
            try:
                commit(result)
            except Exception as ex:
                QMessageBox.warning(self, "Folio", f"Could not apply text:\n{ex}")

        ed = InlineEditor(w, pos, text, font_pt * self.zoom, color, done, single_line=single_line,
                          fixed_rect=fixed_rect, **style)
        self.editor = ed
        return ed

    def _freetext_rect(self, d, text, fs):
        lines = text.split("\n")
        width = max(fitz.get_text_length(l, "helv", fs) for l in lines) + fs * 0.9 + 4
        height = len(lines) * fs * 1.2 + fs * 0.6 + 2
        return fitz.Rect(d.x, d.y, d.x + width, d.y + height)

    def begin_add_text(self, i, d, w):
        fs = self.font_size
        pos = QPointF(d.x * self.zoom, d.y * self.zoom).toPoint()

        def commit(text):
            if not text or not text.strip():
                return
            page = self.doc[i]
            rect_u = (self._freetext_rect(d, text, fs) * self.infos[i][3]).normalize()
            self.model.checkpoint()
            a = page.add_freetext_annot(rect_u, text, fontsize=fs, fontname="helv",
                                        text_color=rgb(self.text_color), rotate=self.infos[i][4])
            a.update()
            self.model.mark_changed({i})

        self._open_editor(w, pos, "", fs, self.text_color, commit)

    def edit_annot_text(self, i, xref):
        page = self.doc[i]
        a = page.load_annot(xref)
        t = a.type[0]
        old = a.info.get("content", "")
        if t == fitz.PDF_ANNOT_TEXT:
            text, ok = QInputDialog.getMultiLineText(self, "Sticky Note", "Comment:", old)
            if ok:
                self.model.checkpoint()
                a.set_info(content=text)
                a.update()
                self.model.mark_changed({i})
            return
        # FreeText: edit in place
        fs =self._freetext_fontsize(a) or self.font_size
        r = self.rect_to_widget(i, a.rect)
        d0 = fitz.Point(a.rect.x0, a.rect.y0) * self.infos[i][2]
        w = self.widgets[i]

        def commit(text):
            if text is None or text == old:
                return
            page2 = self.doc[i]
            a2 = page2.load_annot(xref)
            self.model.checkpoint()
            if not text.strip():
                page2.delete_annot(a2)
                self.selected_annot = None
            else:
                newr = (self._freetext_rect(d0, text, fs) * self.infos[i][3]).normalize()
                a2.set_info(content=text)
                a2.set_rect(newr)
                a2.update(fontsize=fs)
            self.model.mark_changed({i})

        self._open_editor(w, r.topLeft().toPoint(), old, fs, self.text_color, commit)

    @staticmethod
    def _freetext_fontsize(a):
        try:
            da = a.parent.parent.xref_get_key(a.xref, "DA")[1]
            parts = da.replace("(", " ").split()
            for k, tok in enumerate(parts):
                if tok == "Tf" and k >= 1:
                    return float(parts[k - 1])
        except Exception:
            pass
        return None

    def _span_at(self, i, u):
        page = self.doc[i]
        best = None
        for b in page.get_text("dict")["blocks"]:
            if b.get("type") != 0:
                continue
            for line in b["lines"]:
                for s in line["spans"]:
                    if not s["text"].strip():
                        continue
                    r = fitz.Rect(s["bbox"])
                    dd = _dist_to_rect(u, r)
                    if dd < 3 and (best is None or dd < best[0]):
                        best = (dd, s, line)
        return best

    # ---- paragraph editing ------------------------------------------------
    def _block_at(self, i, u):
        page = self.doc[i]
        best = None
        for b in page.get_text("dict")["blocks"]:
            if b.get("type") != 0:
                continue
            d = _dist_to_rect(u, b["bbox"])
            if d < 3 and (best is None or d < best[0]):
                best = (d, b)
        return best[1] if best else None

    @staticmethod
    def _paragraph_model(block, page_rect):
        """Turn a text block into editable text plus the style needed to put it back."""
        lines = [ln for ln in block["lines"] if "".join(s["text"] for s in ln["spans"]).strip()]
        if not lines:
            return None
        if any(abs(ln["dir"][1]) > 0.01 or ln["dir"][0] < 0 for ln in lines):
            return None  # rotated / vertical text: not handled here
        # dominant style = the one covering most characters
        weight = {}
        for ln in lines:
            for s in ln["spans"]:
                key = (s["font"], round(s["size"], 1), s["color"], s["flags"] & (2 | 4 | 8 | 16))
                weight[key] = weight.get(key, 0) + len(s["text"].strip())
        font, size, color, flags = max(weight, key=weight.get)
        fontname = base14_for(flags, font)
        bbox = fitz.Rect(block["bbox"])
        for ln in lines:
            bbox |= fitz.Rect(ln["bbox"])
        texts = ["".join(s["text"] for s in ln["spans"]).rstrip() for ln in lines]
        baselines = [ln["spans"][0]["origin"][1] for ln in lines]
        gaps = sorted(b - a for a, b in zip(baselines, baselines[1:]) if b - a > 0)
        lineheight = (gaps[len(gaps) // 2] / size) if gaps else 1.2
        lineheight = min(max(lineheight, 0.9), 3.0)
        # Join lines that were soft-wrapped (next word would not have fit); keep real breaks.
        # A line only counts as "full" if the block shows a real right margin (2+ lines reach it)
        # or the line is wide relative to the page; otherwise the widest line of e.g. an address
        # would look full and get merged.
        tol_r = max(2.0, size * 0.6)
        at_margin = sum(1 for ln in lines[:-1] if ln["bbox"][2] > bbox.x1 - tol_r)
        joins = []
        for k in range(1, len(lines)):
            prev, nxt = lines[k - 1], texts[k].replace(" ", " ").strip()
            first_word = nxt.split(" ")[0] if nxt else ""
            need = fitz.get_text_length(" " + first_word, fontname, size)
            gap = baselines[k] - baselines[k - 1]
            wide = (prev["bbox"][2] - prev["bbox"][0]) > 0.55 * page_rect.width
            soft = ((at_margin >= 2 or wide)
                    and prev["bbox"][2] + need > bbox.x1 - size * 0.3
                    and (not gaps or gap < gaps[len(gaps) // 2] * 1.4))
            if not soft:
                joins.append("hard")
            elif texts[k - 1].endswith("-") and first_word[:1].islower():
                joins.append("hyph")  # re-join a hyphenated word
            else:
                joins.append("soft")
        reflowed = any(j != "hard" for j in joins)
        styles, blocks = build_runs(lines, joins)
        out = plain_text(blocks)
        # alignment
        lefts = [ln["bbox"][0] for ln in lines]
        rights = [ln["bbox"][2] for ln in lines]
        centers = [(a + b) / 2 for a, b in zip(lefts, rights)]
        tol = max(1.5, size * 0.2)
        align = fitz.TEXT_ALIGN_LEFT
        if len(lines) >= 2:
            if max(lefts) - min(lefts) < tol:
                body = rights[:-1]
                if len(lines) >= 3 and max(body) - min(body) < tol and "\n" not in out:
                    align = fitz.TEXT_ALIGN_JUSTIFY
            elif max(centers) - min(centers) < tol:
                align = fitz.TEXT_ALIGN_CENTER
            elif max(rights) - min(rights) < tol:
                align = fitz.TEXT_ALIGN_RIGHT
        elif abs(centers[0] - page_rect.width / 2) < 2.5 and (rights[0] - lefts[0]) < 0.8 * page_rect.width:
            align = fitz.TEXT_ALIGN_CENTER  # a lone line centred on the page (titles, headings)
        if align == fitz.TEXT_ALIGN_CENTER:
            # give centred text room to grow symmetrically around its centre
            c = (bbox.x0 + bbox.x1) / 2
            half = max(bbox.width / 2, min(c, page_rect.width - c) - 36)
            bbox = fitz.Rect(c - half, bbox.y0, c + half, bbox.y1)
        return {
            "lines": lines, "text": out, "bbox": bbox, "size": size, "color": color,
            "fontname": fontname, "lineheight": lineheight, "align": align,
            "first_baseline": baselines[0], "reflowed": reflowed,
            "styles": styles, "blocks": blocks,
        }

    def begin_edit_text(self, i, u, w):
        block = self._block_at(i, u) if self.infos[i][4] == 0 else None
        m = self._paragraph_model(block, self.doc[i].rect) if block else None
        if m is None:
            return self._begin_edit_span(i, u, w)
        bbox = m["bbox"]
        r = self.rect_to_widget(i, bbox)
        self.status.emit("Editing paragraph: Enter = new line, Ctrl+B / Ctrl+I / Ctrl+U = bold / italic / "
                         "underline, Ctrl+Enter or click outside = done, Esc = cancel.")

        def commit(frags):
            if frags is None:
                return
            page = self.doc[i]
            pr = page.rect
            slack = m["size"] * 0.15
            if m["align"] == fitz.TEXT_ALIGN_CENTER:
                rect = fitz.Rect(bbox.x0 - slack, 0, bbox.x1 + slack, pr.height - 4)
            elif m["align"] == fitz.TEXT_ALIGN_RIGHT:
                rect = fitz.Rect(bbox.x0 - slack, 0, bbox.x1, pr.height - 4)
            else:
                rect = fitz.Rect(bbox.x0, 0, bbox.x1 + slack, pr.height - 4)
            if not m["reflowed"]:
                # separate lines / single line: don't squeeze into the old width, allow it to grow
                if m["align"] == fitz.TEXT_ALIGN_RIGHT:
                    rect.x0 = min(rect.x0, 36)
                elif m["align"] != fitz.TEXT_ALIGN_CENTER:
                    rect.x1 = max(rect.x1, pr.width - 36)
            has_text = any(t.strip() for block in frags for t, *_ in block)
            target = html_text = css = archive = None
            if has_text:
                html_text, css, archive = build_html(m, frags, FontCatalog(self.doc, page))
                target = place_html(pr, rect, m["first_baseline"], html_text, css, archive)
                if target is None:
                    QMessageBox.warning(self, "Folio", "The edited text is too long to fit on the page. "
                                                       "Shorten it or reduce the content and try again.")
                    return
            self.model.checkpoint()
            for ln in m["lines"]:
                lsize = max(s["size"] for s in ln["spans"])
                base = ln["spans"][0]["origin"][1]
                lb = ln["bbox"]
                page.add_redact_annot(fitz.Rect(lb[0] + 0.3, base - lsize * 0.55, lb[2] - 0.3, base - lsize * 0.15))
            page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE)
            if target is not None:
                page.insert_htmlbox(target, html_text, css=css, archive=archive, scale_low=1)
                self.model.fonts_added = True  # trimmed to the used characters on save
            self.model.mark_changed({i})

        self._close_editor()

        def done(result):
            if self.editor is ed:
                self.editor = None
            try:
                commit(result)
            except Exception as ex:
                QMessageBox.warning(self, "Folio", f"Could not apply text:\n{ex}")

        ed = RichParagraphEditor(w, QPointF(r.x() - 4, r.y() - 3).toPoint(), m, self.zoom,
                                 r.width() + 4, r.height() + 8, done)
        self.editor = ed

    def _begin_edit_span(self, i, u, w):
        hit = self._span_at(i, u)
        if not hit:
            self.status.emit("No text found there. Use Add Text to place new text.")
            return
        _, span, line = hit
        size = span["size"]
        r = self.rect_to_widget(i, span["bbox"])
        color = QColor.fromRgbF(*fitz.sRGB_to_pdf(span["color"]))
        bbox = fitz.Rect(span["bbox"])
        origin = fitz.Point(span["origin"])
        dirx, diry = line["dir"]
        angle = round(math.degrees(math.atan2(-diry, dirx)) / 90) * 90 % 360
        fontname = base14_for(span["flags"], span.get("font", ""))
        old = span["text"]
        fixed = QRect(int(r.x()) - 2, int(r.y()) - 2, int(max(r.width() + 40, 60)), int(r.height()) + 6)

        def commit(text):
            if text is None or text == old:
                return
            page = self.doc[i]
            self.model.checkpoint()
            # remove only this span's glyphs: narrow band around the baseline
            if angle == 0:
                band = fitz.Rect(bbox.x0 + 0.3, origin.y - size * 0.55, bbox.x1 - 0.3, origin.y - size * 0.15)
            else:
                band = fitz.Rect(bbox.x0 + 0.3, bbox.y0 + 0.3, bbox.x1 - 0.3, bbox.y1 - 0.3)
            page.add_redact_annot(band)
            page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE,
                                  graphics=fitz.PDF_REDACT_LINE_ART_NONE)
            if text.strip():
                page.insert_text(origin, text, fontsize=size, fontname=fontname,
                                 color=fitz.sRGB_to_pdf(span["color"]), rotate=angle)
            self.model.mark_changed({i})

        ed = self._open_editor(w, fixed.topLeft(), old, size, color, commit, single_line=True)
        ed.min_width = fixed.width() - 16
        ed._fit()

    # ------------------------------------------------------------ forms
    def fill_field(self, i, xref, w):
        page = self.doc[i]
        wdg = page.load_widget(xref)
        ft = wdg.field_type
        if ft in (fitz.PDF_WIDGET_TYPE_CHECKBOX, fitz.PDF_WIDGET_TYPE_RADIOBUTTON):
            self.model.checkpoint()
            cur = wdg.field_value
            off = cur in (False, "Off", "", None)
            if ft == fitz.PDF_WIDGET_TYPE_RADIOBUTTON:
                wdg.field_value = True if off else wdg.field_value
            else:
                wdg.field_value = True if off else False
            wdg.update()
            self.model.mark_changed({i})
            return
        if ft in (fitz.PDF_WIDGET_TYPE_COMBOBOX, fitz.PDF_WIDGET_TYPE_LISTBOX):
            choices = [c[1] if isinstance(c, (list, tuple)) else c for c in (wdg.choice_values or [])]
            if not choices:
                return
            cur = wdg.field_value if wdg.field_value in choices else choices[0]
            val, ok = QInputDialog.getItem(self, wdg.field_name or "Choose", "Value:", choices,
                                           choices.index(cur), ft == fitz.PDF_WIDGET_TYPE_COMBOBOX)
            if ok:
                self.model.checkpoint()
                wdg.field_value = val
                wdg.update()
                self.model.mark_changed({i})
            return
        if ft == fitz.PDF_WIDGET_TYPE_TEXT:
            r = self.rect_to_widget(i, wdg.rect)
            multiline = bool(wdg.field_flags & fitz.PDF_TX_FIELD_IS_MULTILINE)
            fs = wdg.text_fontsize or min(12.0, max(6.0, wdg.rect.height * 0.65))
            old = wdg.field_value or ""

            def commit(text):
                if text is None or text == old:
                    return
                page2 = self.doc[i]
                w2 = page2.load_widget(xref)
                self.model.checkpoint()
                w2.field_value = text
                w2.update()
                self.model.mark_changed({i})

            self._open_editor(w, r.topLeft().toPoint(), old, fs, QColor("#111827"), commit,
                              single_line=not multiline, fixed_rect=r.toRect())
            return
        if ft == fitz.PDF_WIDGET_TYPE_SIGNATURE:
            self.status.emit("Digital signature fields aren't supported; use the Signature tool to place a signature image.")

    # ------------------------------------------------------- context menu
    def on_context_menu(self, w, e):
        if self.doc is None:
            return
        i = w.index
        u = self.to_unrot(i, QPointF(e.pos()))
        m = QMenu(self)
        hit = self.annot_at(i, u)
        if hit:
            self.selected_annot = (i, hit[0])
            w.update()
            if hit[2] in (fitz.PDF_ANNOT_FREE_TEXT, fitz.PDF_ANNOT_TEXT):
                m.addAction("Edit text", lambda: self.edit_annot_text(i, hit[0]))
            m.addAction("Change color...", self.recolor_selected_annot)
            m.addAction("Delete annotation", self.delete_selected_annot)
        elif self.text_sel and self.text_sel[0] == i:
            m.addAction("Copy", self.copy_selection)
            m.addSeparator()
            m.addAction("Highlight", lambda: self.markup_selection("highlight"))
            m.addAction("Underline", lambda: self.markup_selection("underline"))
            m.addAction("Strikethrough", lambda: self.markup_selection("strike"))
            m.addAction("Redact (black out)", lambda: self.markup_selection("redact"))
        else:
            win = self.window()
            for name in ("rotate_right", "rotate_left", "insert_blank", "delete_pages"):
                act = getattr(win, "act_" + name, None)
                if act is not None:
                    m.addAction(act)
        m.exec(e.globalPos())

    # ---------------------------------------------------------------- keys
    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Delete, Qt.Key_Backspace) and self.selected_annot:
            self.delete_selected_annot()
            return
        if e.key() == Qt.Key_Escape:
            self.selected_annot = None
            self.text_sel = None
            for w in self.widgets:
                w.update()
            self.set_tool("select")
            return
        if e.key() == Qt.Key_PageDown:
            self.step_row(1)
            return
        if e.key() == Qt.Key_PageUp:
            self.step_row(-1)
            return
        if e.key() == Qt.Key_Home and e.modifiers() & Qt.ControlModifier:
            self.go_to_page(0)
            return
        if e.key() == Qt.Key_End and e.modifiers() & Qt.ControlModifier:
            self.go_to_page(len(self.widgets) - 1)
            return
        super().keyPressEvent(e)

    # -------------------------------------------------------------- search
    def _text_index(self, i):
        """Page text as one string plus a bounding box per character (None for added spaces)."""
        if i not in self._tindex:
            chars, boxes = [], []
            try:
                raw = self.doc[i].get_text("rawdict", flags=fitz.TEXT_PRESERVE_LIGATURES | fitz.TEXT_PRESERVE_WHITESPACE)
            except Exception:
                raw = {"blocks": []}
            for b in raw.get("blocks", []):
                for line in b.get("lines", []):
                    for span in line.get("spans", []):
                        for ch in span.get("chars", []):
                            c = ch["c"]
                            chars.append(" " if c in "\u00a0\t" else c)
                            boxes.append(fitz.Rect(ch["bbox"]))
                    chars.append("\n")  # line break: a phrase may continue on the next line
                    boxes.append(None)
            self._tindex[i] = ("".join(chars), boxes)
        return self._tindex[i]

    @staticmethod
    def search_pattern(text, case=False, whole=False):
        parts = [re.escape(p) for p in text.split()]
        if not parts:
            return None
        pat = r"\s+".join(parts)
        if whole:
            pat = r"(?<!\w)" + pat + r"(?!\w)"
        return re.compile(pat, 0 if case else re.IGNORECASE)

    def search(self, text, case=False, whole=False):
        """Find all matches. Match case / whole words are honoured; phrases may span lines."""
        self.search_hits = []
        self.search_rects = []
        self.search_context = []
        self.search_index = -1
        pat = self.search_pattern(text, case, whole) if text else None
        if self.doc is None or pat is None:
            for w in self.widgets:
                w.update()
            return 0
        first_word = text.split()[0]
        for i, page in enumerate(self.doc):
            # quick case-insensitive pre-check in MuPDF, then the exact match on our text index
            try:
                if not page.search_for(first_word, quads=False):
                    continue
            except Exception:
                pass
            ptext, boxes = self._text_index(i)
            for m in pat.finditer(ptext):
                lines, cur = [], None
                for k in range(m.start(), m.end()):
                    bb = boxes[k]
                    if bb is None:
                        if cur is not None:
                            lines.append(cur)
                            cur = None
                        continue
                    cur = fitz.Rect(bb) if cur is None else cur | bb
                if cur is not None:
                    lines.append(cur)
                if not lines:
                    continue
                self.search_hits.append((i, lines[0]))
                self.search_rects.append(lines)
                before = " ".join(ptext[max(0, m.start() - 40):m.start()].split())
                after = " ".join(ptext[m.end():m.end() + 40].split())
                self.search_context.append((before, " ".join(m.group(0).split()), after))
        if self.search_hits:
            start = self.current_page()
            self.search_index = next((k for k, h in enumerate(self.search_hits) if h[0] >= start), 0)
            self._show_hit()
        for w in self.widgets:
            w.update()
        return len(self.search_hits)

    def search_step(self, delta):
        if not self.search_hits:
            return
        self.search_index = (self.search_index + delta) % len(self.search_hits)
        self._show_hit()
        for w in self.widgets:
            w.update()

    def _show_hit(self):
        i, r = self.search_hits[self.search_index]
        self.ensure_rect_visible(i, r)
        self.status.emit(f"Match {self.search_index + 1} of {len(self.search_hits)}")

    # ------------------------------------------------------------ overlay
    def paint_overlay(self, p, i):
        # search hits
        if self.search_hits:
            for k, (pi, r) in enumerate(self.search_hits):
                if pi != i:
                    continue
                cur = k == self.search_index
                col = QColor(249, 115, 22, 120) if cur else QColor(250, 204, 21, 90)
                for rr in (self.search_rects[k] if k < len(self.search_rects) else [r]):
                    p.fillRect(self.rect_to_widget(i, rr), col)
        # text selection
        if self.text_sel and self.text_sel[0] == i:
            for r in self.selected_line_rects():
                p.fillRect(self.rect_to_widget(i, r), QColor(37, 99, 235, 70))
        # selected annotation
        if self.selected_annot and self.selected_annot[0] == i:
            for xref, r, t in self.annots(i):
                if xref == self.selected_annot[1]:
                    rr = self.rect_to_widget(i, r).adjusted(-3, -3, 3, 3)
                    if self._drag and self._drag.get("mode") == "move" and self._drag["moved"]:
                        dd = self._drag["cur_d"] - self._drag["start_d"]
                        rr.translate(dd.x * self.zoom, dd.y * self.zoom)
                    p.setPen(QPen(QColor("#2563eb"), 1.5, Qt.DashLine))
                    p.setBrush(Qt.NoBrush)
                    p.drawRect(rr)
        # live drag preview
        dr = self._drag
        if not dr or dr["i"] != i or not dr["moved"]:
            return
        mode = dr["mode"]
        z = self.zoom
        a = QPointF(dr["start_d"].x * z, dr["start_d"].y * z)
        b = QPointF(dr["cur_d"].x * z, dr["cur_d"].y * z)
        box = QRectF(a, b).normalized()
        if mode == "ink":
            path = QPainterPath()
            pts = [self.point_to_widget(i, q) for q in dr["points"]]
            path.moveTo(pts[0])
            for q in pts[1:]:
                path.lineTo(q)
            p.setPen(QPen(self.pen_color, self.stroke_width * z, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)
        elif mode in ("rect", "image", "signature", "field_text", "field_check", "crop", "stamp", "mark"):
            p.setPen(QPen(self.pen_color if mode == "rect" else QColor("#2563eb"), max(1, self.stroke_width * z),
                          Qt.SolidLine if mode == "rect" else Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawRect(box)
        elif mode == "ellipse":
            p.setPen(QPen(self.pen_color, self.stroke_width * z))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(box)
        elif mode in ("line", "arrow"):
            p.setPen(QPen(self.pen_color, self.stroke_width * z, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(a, b)
        elif mode == "whiteout":
            p.setPen(QPen(QColor("#9ca3af"), 1, Qt.DashLine))
            p.setBrush(QBrush(QColor(255, 255, 255, 230)))
            p.drawRect(box)
        elif mode == "redact":
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(QColor(0, 0, 0, 200)))
            p.drawRect(box)
        elif mode in ("highlight", "underline", "strike"):
            col = QColor(self.highlight_color if mode == "highlight" else self.pen_color)
            col.setAlpha(110)
            if self.text_sel and self.text_sel[0] == i:
                pass  # selection already drawn
            else:
                p.fillRect(box, col)
