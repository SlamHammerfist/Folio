"""Search results list: every match with its page and surrounding text; click to jump."""
import html

from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtGui import QAbstractTextDocumentLayout, QColor, QPalette, QTextDocument
from PySide6.QtWidgets import (
    QLabel, QListWidget, QListWidgetItem, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget,
)

from . import theme

MAX_LISTED = 1000
HTML = Qt.UserRole + 1
PAD_X, PAD_Y = 10, 6


def result_doc(html_text, width, font):
    """The laid-out text of one result row (used for both painting and sizing)."""
    doc = QTextDocument()
    doc.setDefaultFont(font)
    doc.setDocumentMargin(0)
    doc.setHtml(html_text or "")
    doc.setTextWidth(max(40, width - 2 * PAD_X))
    return doc


class _ResultDelegate(QStyledItemDelegate):
    """Paints each result as rich text (page number + context with the match in bold)."""

    def paint(self, painter, option, index):
        painter.save()
        t = theme.current
        r = option.rect
        if option.state & QStyle.State_Selected:
            painter.fillRect(r, QColor(t["thumb_sel"]))
        elif option.state & QStyle.State_MouseOver:
            painter.fillRect(r, QColor(t["thumb_hover"]))
        painter.setPen(QColor(t["border"]))
        painter.drawLine(r.bottomLeft(), r.bottomRight())
        doc = result_doc(index.data(HTML), r.width(), option.font)
        painter.translate(r.left() + PAD_X, r.top() + PAD_Y)
        ctx = QAbstractTextDocumentLayout.PaintContext()
        ctx.palette.setColor(QPalette.Text, QColor(t["text"]))
        doc.documentLayout().draw(painter, ctx)
        painter.restore()

    def sizeHint(self, option, index):
        view = self.parent()
        width = view.viewport().width() if view is not None else 240
        doc = result_doc(index.data(HTML), width, option.font)
        return QSize(width, int(doc.size().height()) + 2 * PAD_Y + 1)


class SearchPanel(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self._last = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.header = QLabel("Type in the search box (Ctrl+F) and press Enter.")
        self.header.setWordWrap(True)
        self.header.setContentsMargins(10, 8, 10, 8)
        lay.addWidget(self.header)
        self.list = QListWidget()
        self.list.setItemDelegate(_ResultDelegate(self.list))
        self.list.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setMouseTracking(True)
        self.list.itemClicked.connect(self._jump)
        self.list.itemActivated.connect(self._jump)
        self.list.viewport().installEventFilter(self)
        lay.addWidget(self.list, 1)
        self.restyle()

    def eventFilter(self, obj, e):
        if obj is self.list.viewport() and e.type() == QEvent.Resize:
            self.list.doItemsLayout()  # wrapped rows change height with the panel width
        return super().eventFilter(obj, e)

    def restyle(self):
        t = theme.current
        self.setStyleSheet(f"SearchPanel {{ background:{t['panel']}; }}")
        self.header.setStyleSheet(f"color:{t['subtext']};")
        self.list.setStyleSheet(f"QListWidget {{ background:{t['panel']}; border:none; color:{t['text']}; }}")
        self.show_results(self._last)  # rebuild rows so colours follow the theme

    def clear(self, message="Type in the search box (Ctrl+F) and press Enter."):
        self._last = None
        self.list.clear()
        self.header.setText(message)

    def show_results(self, data):
        """data = (query, options text, hits, contexts) or None."""
        self._last = data
        self.list.clear()
        if not data:
            return
        query, opts, hits, contexts = data
        n = len(hits)
        if not n:
            self.header.setText(f"No matches for “{html.escape(query)}”{opts}.")
            return
        pages = len({p for p, _ in hits})
        self.header.setText(f"{n} match{'es' if n != 1 else ''} on {pages} page{'s' if pages != 1 else ''} "
                            f"for “{html.escape(query)}”{opts}"
                            + (f" (showing the first {MAX_LISTED})" if n > MAX_LISTED else ""))
        t = theme.current
        for k, ((page, _r), (before, match, after)) in enumerate(zip(hits[:MAX_LISTED], contexts[:MAX_LISTED])):
            it = QListWidgetItem()
            it.setData(Qt.UserRole, k)
            it.setData(HTML, f"<span style='color:{t['muted']}'>Page {page + 1}</span><br>"
                             f"<span style='color:{t['text']}'>{'…' if before else ''}{html.escape(before)} "
                             f"<b style='color:{t['checked_fg']}'>{html.escape(match)}</b> "
                             f"{html.escape(after)}{'…' if after else ''}</span>")
            it.setToolTip(f"Page {page + 1}: {before} {match} {after}")
            self.list.addItem(it)

    def select(self, index):
        if 0 <= index < self.list.count():
            self.list.blockSignals(True)
            self.list.setCurrentRow(index)
            self.list.scrollToItem(self.list.item(index))
            self.list.blockSignals(False)

    def _jump(self, it):
        k = it.data(Qt.UserRole)
        v = self.win.view
        if k is None or not (0 <= k < len(v.search_hits)):
            return
        v.search_index = k
        v._show_hit()
        for w in v.widgets:
            w.update()
        self.win._update_find_ui()
