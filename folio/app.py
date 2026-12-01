"""Folio main window."""
import json
import os
import sys
import time
import uuid

import pymupdf as fitz
from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, QSettings, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QAction, QActionGroup, QColor, QIcon, QImage, QIntValidator, QKeySequence, QPainter, QPalette, QPen, QPixmap,
)
from PySide6.QtPrintSupport import QPrintDialog, QPrinter
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QColorDialog, QComboBox, QDockWidget, QDoubleSpinBox,
    QFileDialog, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMainWindow, QMenu, QMessageBox, QPushButton, QStackedWidget, QStyle, QStyledItemDelegate,
    QStyleOptionViewItem, QTabWidget, QToolBar, QToolButton, QVBoxLayout, QWidget,
)

from . import APP_NAME, APP_VERSION
from . import dialogs as dlg
from . import ocr as ocrmod
from . import session
from .bookmarks import BookmarkPanel
from .chrome import FloatPanel, SideTabs, ToolGroupButton, icon_file
from .searchpanel import SearchPanel
from .comments import CommentsPanel
from .viewer import STAMPS
from . import theme
from .document import Document
from .icons import app_icon, icon
from .viewer import DocumentView, rgb
from .updater import UpdateChecker, current_version, install_root, launch_app_update, launch_installer

LAYOUT_LABELS = {"single": "&Single Page", "continuous": "&Continuous", "two": "&Two Pages",
                 "two_cover": "Two Pages, &Cover Separate"}

TOOLS = [
    # (key, label, tooltip, shortcut)
    ("select", "Select", "Select text, move annotations, fill forms", "V"),
    ("hand", "Hand", "Scroll by dragging", "H"),
    None,
    ("text", "Add Text", "Type new text anywhere on the page", "T"),
    ("edit_text", "Edit Text", "Click existing text to change it", "E"),
    None,
    ("highlight", "Highlight", "Highlight text", "U"),
    ("underline", "Underline", "Underline text", None),
    ("strike", "Strike", "Strike through text", None),
    ("note", "Note", "Add a sticky-note comment", "N"),
    None,
    ("ink", "Draw", "Draw freehand", "D"),
    ("rect", "Box", "Draw a rectangle", None),
    ("ellipse", "Ellipse", "Draw an ellipse", None),
    ("line", "Line", "Draw a line", None),
    ("arrow", "Arrow", "Draw an arrow", None),
    None,
    ("image", "Image", "Place an image", None),
    ("signature", "Sign", "Place your signature", "S"),
    ("stamp", "Stamp", "Place a stamp (Approved, Draft, ...): use the arrow to choose", None),
    ("mark", "Mark", "Place a check mark, cross, dot or today's date: use the arrow to choose", None),
    None,
    ("whiteout", "Whiteout", "Cover content with white (removes text underneath)", None),
    ("redact", "Redact", "Permanently black out content", None),
    None,
    ("field_text", "Text Field", "Prepare form: add a fillable text field", None),
    ("field_check", "Checkbox", "Prepare form: add a fillable checkbox", None),
    None,
    ("crop", "Crop", "Crop pages: drag a box around what to keep", None),
]


class ThumbDelegate(QStyledItemDelegate):
    """Draws a page thumbnail with its number underneath; selection is a soft background."""
    ICON = QSize(122, 158)

    def paint(self, painter, option, index):
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        r = option.rect
        selected = bool(option.state & QStyle.State_Selected)
        if option.state & QStyle.State_MouseOver and not selected:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(theme.current["thumb_hover"]))
            painter.drawRoundedRect(r.adjusted(3, 2, -3, -2), 8, 8)
        ic = index.data(Qt.DecorationRole)
        top = r.top() + 6
        if isinstance(ic, QIcon) and not ic.isNull():
            pm = ic.pixmap(self.ICON)
            sz = pm.deviceIndependentSize()
            x = int(r.center().x() - sz.width() / 2 + 1)
            if selected:  # accent ring around the page
                pen = QPen(QColor(theme.current["accent"]), 2.5)
                painter.setPen(pen)
                painter.setBrush(Qt.NoBrush)
                painter.drawRoundedRect(QRectF(x - 4, top - 4, sz.width() + 8, sz.height() + 8), 5, 5)
            painter.drawPixmap(x, top, pm)
        painter.setPen(QColor(theme.current["accent"] if selected else theme.current["thumb_text"]))
        f = painter.font()
        f.setBold(selected)
        painter.setFont(f)
        painter.drawText(QRect(r.left(), top + self.ICON.height() + 2, r.width(), 18),
                         Qt.AlignHCenter | Qt.AlignVCenter, str(index.data(Qt.DisplayRole) or ""))
        painter.restore()

    def sizeHint(self, option, index):
        return QSize(150, 190)


class ThumbList(QListWidget):
    """Page thumbnails. Drag to reorder; emits the new order."""

    def __init__(self, on_reorder):
        super().__init__()
        self.on_reorder = on_reorder
        self.setItemDelegate(ThumbDelegate(self))
        self.setViewMode(QListWidget.ListMode)
        self.setIconSize(QSize(120, 156))
        self.setSpacing(6)
        self.setUniformItemSizes(True)
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.restyle()

    def restyle(self):
        self.setStyleSheet(f"QListWidget {{ background:{theme.current['panel']}; border:none; }}")

    def dropEvent(self, e):
        before = [self.item(k).data(Qt.UserRole) for k in range(self.count())]
        super().dropEvent(e)
        after = [self.item(k).data(Qt.UserRole) for k in range(self.count())]
        if after != before and sorted(after) == sorted(before):
            QTimer.singleShot(0, lambda: self.on_reorder(after))


class Welcome(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.buttons = []
        lay = QVBoxLayout(self)
        lay.setSpacing(6)
        lay.addStretch(2)
        logo = QLabel()
        logo.setPixmap(app_icon().pixmap(80, 80))
        logo.setAlignment(Qt.AlignCenter)
        title = QLabel(APP_NAME)
        self.title = title
        title.setAlignment(Qt.AlignCenter)
        sub = QLabel("Read, edit and prepare PDFs. Drop a file here or open one.")
        self.sub = sub
        sub.setAlignment(Qt.AlignCenter)
        row = QHBoxLayout()
        row.setAlignment(Qt.AlignCenter)
        for text, ic, fn in (("Open PDF...", "open", win.open_dialog),
                             ("Combine files...", "merge", win.combine_files)):
            b = QPushButton(icon(ic), "  " + text)
            b.setIconSize(QSize(20, 20))
            b.setMinimumHeight(40)
            b.setMinimumWidth(170)
            b.clicked.connect(fn)
            b.setProperty("icon_name", ic)
            self.buttons.append(b)
            row.addWidget(b)
        self.recent = QListWidget()
        self.recent.setFixedWidth(480)
        self.recent.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.recent.setTextElideMode(Qt.ElideMiddle)

        self.recent.itemActivated.connect(lambda it: win.open_path(it.data(Qt.UserRole)))
        self.recent_label = QLabel("Recent files")
        for w in (logo, title, sub):
            lay.addWidget(w)
        lay.addSpacing(16)
        lay.addLayout(row)
        lay.addWidget(self.recent_label, 0, Qt.AlignHCenter)
        lay.addWidget(self.recent, 0, Qt.AlignHCenter)
        lay.addStretch(3)

    def restyle(self):
        t = theme.current
        self.title.setStyleSheet(f"font-size:28px; font-weight:600; color:{t['text']};")
        self.sub.setStyleSheet(f"color:{t['subtext']}; font-size:14px;")
        self.recent.setStyleSheet(f"QListWidget {{ border:1px solid {t['border']}; border-radius:12px; padding:4px;"
                                  f" background:{t['base']}; color:{t['text']}; outline:none; }}"
                                  f" QListWidget::item {{ padding:6px 8px; border-radius:8px; }}"
                                  f" QListWidget::item:hover {{ background:{t['hover']}; }}"
                                  f" QListWidget::item:selected {{ background:{t['checked_bg']}; color:{t['text']}; }}")
        self.recent_label.setStyleSheet(f"color:{t['muted']}; margin-top:18px;")
        for k, b in enumerate(self.buttons):
            primary = k == 0
            b.setIcon(icon(b.property("icon_name"), t["accent_text"] if primary else None))
            b.setStyleSheet(
                f"QPushButton {{ background:{t['accent']}; color:{t['accent_text']}; border:none; border-radius:10px;"
                " padding:8px 18px; font-weight:600; }"
                f"QPushButton:hover {{ background:{t['checked_fg']}; }}" if primary else
                f"QPushButton {{ background:{t['base']}; color:{t['text']}; border:1px solid {t['border']};"
                " border-radius:10px; padding:8px 18px; }"
                f"QPushButton:hover {{ background:{t['hover']}; }}")
        for k in range(self.recent.count()):
            self.recent.item(k).setIcon(icon("page"))

    def refresh(self, recent):
        self.recent.clear()
        for p in recent:
            it = QListWidgetItem(icon("page"), f"{os.path.basename(p)}    —    {os.path.dirname(p)}")
            it.setData(Qt.UserRole, p)
            self.recent.addItem(it)
        self.recent.setFixedHeight(min(len(recent), 6) * 36 + 10)
        self.recent.setVisible(bool(recent))
        self.recent_label.setVisible(bool(recent))


class ScanBanner(QWidget):
    """'This document looks scanned' notice with a Recognize Text button."""

    def __init__(self, on_ocr, on_close):
        super().__init__()
        self.setObjectName("scanBanner")
        self.setAttribute(Qt.WA_StyledBackground, True)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 6, 6, 6)
        self.label = QLabel("This document looks scanned, so its text can't be searched or selected yet.")
        self.button = QPushButton("Recognize Text")
        self.button.clicked.connect(on_ocr)
        self.close_btn = QToolButton()
        self.close_btn.setText("\u2715")
        self.close_btn.setAutoRaise(True)
        self.close_btn.setToolTip("Dismiss")
        self.close_btn.clicked.connect(on_close)
        lay.addWidget(self.label, 1)
        lay.addWidget(self.button)
        lay.addWidget(self.close_btn)
        self.hide()

    def restyle(self):
        t = theme.current
        self.setStyleSheet(f"#scanBanner {{ background:{t['banner_bg']}; border-bottom:1px solid {t['banner_border']}; }}"
                           f"#scanBanner QLabel {{ color:{t['banner_text']}; }}")
        self.button.setIcon(icon("text"))


def app_settings():
    """Folio's settings. FOLIO_SETTINGS (an .ini path) keeps test runs away from the real ones."""
    path = os.environ.get("FOLIO_SETTINGS")
    return QSettings(path, QSettings.IniFormat) if path else QSettings("Folio", "Folio")


class Tab:
    """One open document: its model and its page view."""

    def __init__(self, win):
        self.key = uuid.uuid4().hex   # names this tab's recovery copy
        self.rev_saved = None         # document revision last copied for recovery
        self.recovered = False
        self.model = Document()
        self.view = DocumentView(self.model)
        self.view.signature_provider = win.get_signature


class MainWindow(QMainWindow):
    error_reported = Signal(str)  # unhandled errors from any thread -> shown on the UI thread

    def __init__(self):
        super().__init__()
        self.settings = app_settings()
        self.tab_list = []
        # Stand-in used when no document is open, so code can always ask self.model / self.view.
        self._empty = Tab(self)
        self._empty.view.setParent(self)
        self._empty.view.hide()
        self.tool_state = {"tool": "select", "pen_color": QColor(self._empty.view.pen_color),
                           "highlight_color": QColor(self._empty.view.highlight_color),
                           "text_color": QColor(self._empty.view.text_color),
                           "stroke_width": self._empty.view.stroke_width,
                           "stamp_kind": "Approved", "mark_kind": "check",
                           "font_size": self._empty.view.font_size}
        self.setWindowIcon(app_icon())
        self.resize(1360, 900)
        self.setAcceptDrops(True)

        self.welcome = Welcome(self)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.setElideMode(Qt.ElideMiddle)
        self.tabs.setUsesScrollButtons(True)
        self.tabs.tabCloseRequested.connect(lambda idx: self.close_tab(self._tab_at(idx)))
        self.tabs.currentChanged.connect(self._on_tab_switched)
        self.tabs.tabBar().installEventFilter(self)
        self.tabs.tabBar().setContextMenuPolicy(Qt.CustomContextMenu)
        self.tabs.tabBar().customContextMenuRequested.connect(self._tab_menu)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.welcome)
        self.stack.addWidget(self.tabs)
        self.scan_banner = ScanBanner(lambda: self.run_ocr(), self._dismiss_scan_banner)
        central = QWidget()
        cl = QVBoxLayout(central)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        cl.addWidget(self.scan_banner)
        # the document area: the tab stack, with the palette, tool options and page pill floating over it
        self.doc_area = QWidget()
        dl = QVBoxLayout(self.doc_area)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.addWidget(self.stack)
        self.doc_area.installEventFilter(self)
        cl.addWidget(self.doc_area, 1)
        self.setCentralWidget(central)

        self.thumbs = ThumbList(self.reorder_pages)
        self.thumbs.itemSelectionChanged.connect(self._thumb_clicked)
        self.thumbs.setContextMenuPolicy(Qt.CustomContextMenu)
        self.thumbs.customContextMenuRequested.connect(self._thumb_menu)
        self.bookmarks = BookmarkPanel(self)
        self.side = SideTabs()
        self.side.add_panel(self.thumbs, "Pages", "pages")
        self.side.add_panel(self.bookmarks, "Bookmarks", "bookmark")
        self.search_panel = SearchPanel(self)
        self.comments = CommentsPanel(self)
        self.side.add_panel(self.search_panel, "Search", "search")
        self.side.add_panel(self.comments, "Comments", "comment")
        self.dock = QDockWidget("Navigation", self)
        self.dock.setTitleBarWidget(QWidget())  # the icon rail is enough of a header
        self.dock.setObjectName("pagesDock")
        self.dock.setWidget(self.side)
        self.dock.setFeatures(QDockWidget.DockWidgetClosable | QDockWidget.DockWidgetMovable)
        self.dock.setMinimumWidth(170)
        self.addDockWidget(Qt.LeftDockWidgetArea, self.dock)
        self._thumb_queue = []
        self._thumb_timer = QTimer(self)
        self._thumb_timer.setInterval(0)
        self._thumb_timer.timeout.connect(self._render_thumb_batch)

        # crash safety: recovery copies of unsaved work
        self.recovery = session.Recovery()
        self._autosave_timer = QTimer(self)
        self._autosave_timer.setInterval(int(os.environ.get("FOLIO_AUTOSAVE_SECS", "60")) * 1000)
        self._autosave_timer.timeout.connect(self.autosave)
        self._autosave_timer.start()
        self.error_reported.connect(self._show_error, Qt.QueuedConnection)
        self._last_error_box = 0.0

        self._build_actions()
        self._build_menus()
        self._build_toolbars()
        self._build_status()

        self.dark_pages = False
        self._applying_theme = False
        self.apply_theme(self.settings.value("theme", "system"))
        self.act_dark_pages.setChecked(self.settings.value("dark_pages", False, bool))
        try:
            QApplication.styleHints().colorSchemeChanged.connect(self._system_scheme_changed)
        except AttributeError:
            pass
        geo = self.settings.value("geometry")
        if geo:
            self.restoreGeometry(geo)
        self.resizeDocks([self.dock], [max(self.dock.width(), 236)], Qt.Horizontal)
        self._on_model_changed(None)
        self.set_tool("select")

        self.updater = UpdateChecker(self)
        self.updater.found.connect(self._update_found)
        self.updater.up_to_date.connect(self._update_none)
        self.updater.failed.connect(self._update_failed)
        self.updater.progress.connect(self._update_progress)
        self.updater.downloaded.connect(self._update_downloaded)
        self.updater.download_failed.connect(self._update_download_failed)
        self._manual_update_check = False
        self._updating = False
        QTimer.singleShot(5000, self._auto_update_check)
        self._update_timer = QTimer(self)  # keep checking while Folio stays open
        self._update_timer.setInterval(int(os.environ.get("FOLIO_UPDATE_PERIOD_SECS", str(6 * 3600))) * 1000)
        self._update_timer.timeout.connect(self._auto_update_check)
        self._update_timer.start()

    # ================================================================== tabs
    @property
    def current_tab(self):
        w = self.tabs.currentWidget()
        for t in self.tab_list:
            if t.view is w:
                return t
        return self._empty

    @property
    def model(self):
        return self.current_tab.model

    @property
    def view(self):
        return self.current_tab.view

    def _tab_at(self, idx):
        w = self.tabs.widget(idx)
        return next((t for t in self.tab_list if t.view is w), None)

    def _is_current(self, tab):
        return tab is self.current_tab

    def new_tab(self):
        """Create an (empty) tab, wire it up and make it current."""
        tab = Tab(self)
        v = tab.view
        v.set_canvas_color(theme.current["canvas"], theme.current["page_shadow"])
        v.bottom_pad = 76
        v.set_dark_pages(self.dark_pages)
        for k in ("pen_color", "highlight_color", "text_color", "stroke_width", "font_size", "stamp_kind", "mark_kind"):
            setattr(v, k, self.tool_state[k])
        tab.model.changed.connect(lambda pages, t=tab: self._on_tab_model_changed(t, pages))
        v.page_changed.connect(lambda i, t=tab: self._is_current(t) and self._on_page_changed(i))
        v.zoom_changed.connect(lambda z, t=tab: self._is_current(t) and self._on_zoom_changed(z))
        v.status.connect(lambda m, t=tab: self._is_current(t) and self.status_msg.setText(m))
        v.tool_changed.connect(lambda k, t=tab: self._is_current(t) and self._on_tool_changed(k))
        v.selection_changed.connect(lambda t=tab: self._is_current(t) and self._update_actions())
        v.crop_requested.connect(lambda i, r, t=tab: self._is_current(t) and self._crop_from_box(i, r))
        self.tab_list.append(tab)
        self.tabs.blockSignals(True)
        idx = self.tabs.addTab(v, icon("page"), "Untitled")
        self.tabs.setCurrentIndex(idx)
        self.tabs.blockSignals(False)
        v.set_tool(self.tool_state["tool"])
        v.set_layout_mode(self.settings.value("page_layout", "continuous"))
        self._last_find = None  # the previous tab's matches don't apply here
        self._update_find_ui()
        return tab

    def find_tab(self, path):
        key = os.path.normcase(os.path.abspath(path))
        for t in self.tab_list:
            if t.model.path and os.path.normcase(os.path.abspath(t.model.path)) == key:
                return t
        return None

    def switch_to(self, tab):
        self.tabs.setCurrentWidget(tab.view)

    def _on_tab_model_changed(self, tab, pages):
        idx = self.tabs.indexOf(tab.view)
        if not tab.model.dirty:
            tab.recovered = False
            if tab.rev_saved is not None:
                self.recovery.drop(tab.key)
                tab.rev_saved = None
        if idx >= 0:
            self.tabs.setTabText(idx, tab.model.title + (" (recovered)" if tab.recovered else "")
                                 + (" *" if tab.model.dirty else ""))
            self.tabs.setTabToolTip(idx, tab.model.path or "Not saved yet")
        if self._is_current(tab):
            self._on_model_changed(pages)

    def _on_tab_switched(self, _idx):
        v = self.view
        if v is not self._empty.view:
            v.set_tool(self.tool_state["tool"])
            for k in ("pen_color", "highlight_color", "text_color", "stroke_width", "font_size", "stamp_kind", "mark_kind"):
                setattr(v, k, self.tool_state[k])
        self._last_find = None
        self.search_panel.clear()
        self._update_find_ui()
        self._on_model_changed(None)
        self._on_zoom_changed(v.zoom)
        self._place_overlays()

    def close_tab(self, tab=None):
        """Close one tab (asking to save). Returns False if the user cancelled."""
        tab = tab or self.current_tab
        if tab is self._empty:
            return True
        self.switch_to(tab)
        if not self.maybe_save():
            return False
        tab.view._close_editor()
        self._remember_position(tab)
        self.tabs.removeTab(self.tabs.indexOf(tab.view))
        self.tab_list.remove(tab)
        self.recovery.drop(tab.key)
        tab.model.close()
        tab.view.deleteLater()
        self._on_model_changed(None)
        return True

    def step_tab(self, delta):
        n = self.tabs.count()
        if n > 1:
            self.tabs.setCurrentIndex((self.tabs.currentIndex() + delta) % n)

    def eventFilter(self, obj, e):
        if obj is self.doc_area and e.type() in (QEvent.Resize, QEvent.Show):
            self._queue_place_overlays()
        # middle-click a tab to close it
        if obj is self.tabs.tabBar() and e.type() == QEvent.MouseButtonRelease and e.button() == Qt.MiddleButton:
            idx = obj.tabAt(e.position().toPoint())
            if idx >= 0:
                self.close_tab(self._tab_at(idx))
                return True
        return super().eventFilter(obj, e)

    # =================================================================== OCR
    def _update_scan_banner(self, recheck=True):
        tab = self.current_tab
        if tab is self._empty or not tab.model.is_open:
            self.scan_banner.hide()
            return
        if recheck or not hasattr(tab, "scanned"):
            try:
                tab.scanned = ocrmod.looks_scanned(tab.model.doc)
            except Exception:
                tab.scanned = False
        show = tab.scanned and not getattr(tab, "banner_dismissed", False) and bool(ocrmod.languages())
        self.scan_banner.setVisible(show)

    def _dismiss_scan_banner(self):
        self.current_tab.banner_dismissed = True
        self.scan_banner.hide()

    def run_ocr(self, pages=None, language=None, skip_text=True):
        """Recognise text on scanned pages and add an invisible, searchable layer."""
        tab = self.current_tab
        if tab is self._empty or not tab.model.is_open:
            return
        langs = ocrmod.languages()
        if not langs:
            QMessageBox.warning(self, APP_NAME, "The OCR language data is missing. Reinstall Folio to restore it.")
            return
        doc = tab.model.doc
        if pages is None:
            d = dlg.OcrDialog(len(doc), self.view.current_page(), langs, self)
            if not d.exec():
                return
            pages, language, skip_text = d.pages, d.language, d.skip.isChecked()
        language = language or ("eng" if "eng" in langs else langs[0])
        todo = [i for i in pages if not skip_text or ocrmod.page_needs_ocr(doc[i])]
        if not todo:
            QMessageBox.information(self, APP_NAME, "The selected pages already contain text, so there's "
                                                    "nothing to recognize.")
            return
        from PySide6.QtWidgets import QProgressDialog
        pd = QProgressDialog("Recognizing text...", "Cancel", 0, len(todo), self)
        pd.setWindowTitle("Recognize Text (OCR)")
        pd.setWindowModality(Qt.WindowModal)
        pd.setMinimumDuration(0)
        pd.setAutoClose(False)
        pd.setValue(0)
        results, error = {}, None
        QApplication.setOverrideCursor(Qt.BusyCursor)
        try:
            for k, i in enumerate(todo):
                if pd.wasCanceled():
                    break
                pd.setLabelText(f"Recognizing text on page {i + 1}  ({k + 1} of {len(todo)})...")
                pd.setValue(k)
                QApplication.processEvents()
                try:
                    results[i] = ocrmod.recognize(doc[i], language)
                except Exception as e:
                    error = f"Page {i + 1}: {e}"
                    break
                QApplication.processEvents()
        finally:
            QApplication.restoreOverrideCursor()
            cancelled = pd.wasCanceled()
            pd.setValue(len(todo))
            pd.close()
        words = sum(len(w) for w in results.values())
        if results and words:
            tab.model.checkpoint()
            for i, w in results.items():
                ocrmod.add_text_layer(doc[i], w)
            tab.model.mark_changed(None)
            self._last_find = None  # earlier "no matches" results are stale now
            self._update_find_ui()
        done = len(results)
        if error:
            QMessageBox.warning(self, APP_NAME, f"Text recognition stopped.\n\n{error}")
        elif done and not words:
            QMessageBox.information(self, APP_NAME, "No text was found on the selected pages.")
        else:
            note = f"Recognized text on {done} of {len(todo)} page(s)." if cancelled else \
                f"Recognized text on {done} page(s). You can now search, select and copy it."
            self.status_msg.setText(note + " (Undo removes it.)")

    # =========================================================== page layout
    def set_page_layout(self, mode):
        self.settings.setValue("page_layout", mode)
        if mode in self.layout_actions:
            self.layout_actions[mode].setChecked(True)
        for t in self.tab_list + [self._empty]:
            t.view.set_layout_mode(mode)
        v = self.view
        if v.widgets:  # fit the new layout to the window
            v.fit_page() if mode == "single" else v.fit_width()
        self.status_msg.setText({"single": "Single page: the mouse wheel turns pages at the top and bottom.",
                                 "continuous": "Continuous scrolling.", "two": "Two pages side by side.",
                                 "two_cover": "Two pages side by side, with the cover page on its own."}[mode])

    def set_full_screen(self, on):
        """Full screen reading: only the pages. Esc or F11 to leave."""
        if on == self.isFullScreen():
            return
        if on:
            self._pre_fs = {"max": self.isMaximized(), "dock": self.dock.isVisible(),
                            "banner": self.scan_banner.isVisible()}
            for w in (self.main_tb, self.statusBar(), self.tabs.tabBar(), self.dock, self.scan_banner):
                w.hide()
            self.showFullScreen()
            self._fs_hint()
        else:
            if getattr(self, "_fs_label", None) is not None:
                self._fs_label.hide()
            pre = getattr(self, "_pre_fs", {"max": True, "dock": True, "banner": False})
            for w in (self.main_tb, self.statusBar(), self.tabs.tabBar()):
                w.show()
            self.dock.setVisible(pre["dock"])
            self.scan_banner.setVisible(pre["banner"])
            self.showMaximized() if pre["max"] else self.showNormal()
        self.act_exit_fullscreen.setEnabled(on)
        self.act_fullscreen.setChecked(on) if self.act_fullscreen.isCheckable() else None
        self._place_overlays()
        QTimer.singleShot(50, lambda: (self._place_overlays(), self.view.widgets and self.view._relayout()))

    def _fs_hint(self):
        hint = getattr(self, "_fs_label", None)
        if hint is None:
            hint = QLabel("Full screen  ·  press Esc or F11 to exit", self)
            hint.setStyleSheet("background: rgba(20,20,24,210); color: white; padding: 8px 16px; border-radius: 8px;")
            self._fs_label = hint
        hint.adjustSize()
        hint.move((self.width() - hint.width()) // 2, 24)
        hint.raise_()
        hint.show()
        QTimer.singleShot(2500, hint.hide)

    # ================================================================= theme
    def set_theme(self, mode):
        self.settings.setValue("theme", mode)
        self.apply_theme(mode)

    def _system_scheme_changed(self, *_):
        if self.settings.value("theme", "system") == "system" and not self._applying_theme:
            self.apply_theme("system")

    def apply_theme(self, mode=None):
        mode = mode or self.settings.value("theme", "system")
        if mode not in theme.MODES:
            mode = "system"
        self._applying_theme = True
        try:
            theme.apply(QApplication.instance(), mode)
        finally:
            self._applying_theme = False
        self.theme_actions[mode].setChecked(True)
        self._apply_styles()
        for a in self.findChildren(QAction):
            name = a.property("icon_name")
            if name:
                a.setIcon(icon(name))
        for b in (getattr(self, "layout_btn", None), getattr(self, "find_opts_btn", None),
                  getattr(self, "menu_btn", None)):
            if b is not None:
                b.setIcon(icon(b.property("icon_name")))
        dark = theme.current is theme.DARK
        self.act_theme_toggle.setIcon(icon("sun" if dark else "moon"))
        self.act_theme_toggle.setToolTip("Switch to light theme" if dark else "Switch to dark theme")
        self.find_icon.setIcon(icon("search", theme.current["icon_soft"]))
        for t in self.tab_list + [self._empty]:
            t.view.set_canvas_color(theme.current["canvas"], theme.current["page_shadow"])
        for i in range(self.tabs.count()):
            self.tabs.setTabIcon(i, icon("page"))
        self.welcome.restyle()
        self.thumbs.restyle()
        self.bookmarks.restyle()
        self.search_panel.restyle()
        self.comments.restyle()
        self.scan_banner.restyle()
        self._paint_color_btn()
        for i in range(self.thumbs.count()):
            self._queue_thumb(i)
        self.thumbs.viewport().update()

    def set_dark_pages(self, on):
        self.dark_pages = bool(on)
        self.settings.setValue("dark_pages", self.dark_pages)
        for t in self.tab_list + [self._empty]:
            t.view.set_dark_pages(self.dark_pages)
        for i in range(self.thumbs.count()):
            self._queue_thumb(i)

    def _apply_styles(self):
        t = theme.current
        close = icon_file("close", t["icon_soft"])
        close_hover = icon_file("close", t["text"])
        self.setStyleSheet(
            f"QMainWindow {{ background:{t['chrome']}; }}"
            f"QToolBar {{ background:{t['toolbar']}; border:none; spacing:2px; padding:6px 8px 4px 8px; }}"
            f"QToolBar::separator {{ background:{t['border']}; width:1px; margin:6px 6px; }}"
            f"QToolBar QToolButton {{ padding:5px; border:none; border-radius:8px; color:{t['text']}; }}"
            f"QToolBar QToolButton:hover {{ background:{t['hover']}; }}"
            f"QToolBar QToolButton:pressed {{ background:{t['checked_bg']}; }}"
            f"QToolBar QToolButton:checked {{ background:{t['checked_bg']}; color:{t['checked_fg']}; }}"
            "QToolBar QToolButton::menu-indicator { image:none; width:0; }"
            f"QLabel#appTitle {{ color:{t['text']}; font-size:14px; font-weight:600; padding:0 6px 0 2px; }}"
            f"QLabel#findLabel {{ color:{t['muted']}; padding-left:4px; }}"
            f"QLineEdit#findEdit {{ background:{t['input']}; border:1px solid {t['border']}; border-radius:16px;"
            f" padding:5px 8px; color:{t['text']}; }}"
            f"QLineEdit#findEdit:focus {{ border:1px solid {t['accent']}; }}"
            f"QDockWidget {{ background:{t['panel']}; }}"
            f"QStatusBar {{ background:{t['chrome']}; border:none; color:{t['muted']}; font-size:12px; }}"
            "QStatusBar::item { border:none; }"
            "QStatusBar QLabel { padding:2px 10px; }"
            f"QMenu {{ background:{t['base']}; color:{t['text']}; border:1px solid {t['border']}; padding:5px 4px; }}"
            "QMenu::item { padding:6px 28px 6px 12px; border-radius:6px; margin:0 2px; }"
            "QMenu::item:has-icon, QMenu::item:checkable { padding-left:6px; }"
            f"QMenu::item:selected {{ background:{t['hover']}; color:{t['text']}; }}"
            f"QMenu::item:disabled {{ color:{t['icon_disabled']}; }}"
            f"QMenu::separator {{ height:1px; background:{t['border']}; margin:5px 10px; }}"
            f"QToolTip {{ background:{t['tooltip_bg']}; color:{t['tooltip_text']}; border:none; padding:5px 8px;"
            " border-radius:6px; }"
            f"QScrollBar:vertical {{ background:transparent; width:12px; margin:2px; }}"
            f"QScrollBar:horizontal {{ background:transparent; height:12px; margin:2px; }}"
            f"QScrollBar::handle {{ background:{t['scroll']}; border-radius:4px; min-height:30px; min-width:30px; }}"
            f"QScrollBar::handle:hover {{ background:{t['muted']}; }}"
            "QScrollBar::add-line, QScrollBar::sub-line { width:0; height:0; }"
            "QScrollBar::add-page, QScrollBar::sub-page { background:transparent; }"
        )
        self.tabs.setStyleSheet(
            f"QTabWidget::pane {{ border:none; }}"
            f"QTabBar {{ background:{t['chrome']}; }}"
            f"QTabBar::tab {{ padding:6px 8px 6px 10px; min-width:90px; max-width:240px; background:{t['tab_bg']};"
            f" border:none; border-radius:8px; margin:2px 2px 6px 2px; color:{t['subtext']}; }}"
            f"QTabBar::tab:first {{ margin-left:8px; }}"
            f"QTabBar::tab:selected {{ background:{t['tab_sel']}; color:{t['text']}; border:1px solid {t['border']}; }}"
            f"QTabBar::tab:hover:!selected {{ background:{t['tab_hover']}; }}"
            f"QTabBar::close-button {{ image:url({close}); subcontrol-position:right; margin:2px; padding:2px;"
            " border-radius:4px; width:10px; height:10px; }"
            f"QTabBar::close-button:hover {{ image:url({close_hover}); background:{t['hover']}; }}"
            f"QTabBar QToolButton {{ background:{t['chrome']}; border:none; }}"
        )
        for w in getattr(self, "overlays", ()):
            w.restyle()
        if hasattr(self, "page_pill"):
            line = (f"background:transparent; border:none; border-radius:6px; color:{t['text']};"
                    f" selection-background-color:{t['accent']};")
            self.page_pill.setStyleSheet(self.page_pill.styleSheet()
                                         + f"QLineEdit#pillEdit {{ {line} }} QLineEdit#pillEdit:hover {{ background:{t['hover']}; }}"
                                         f"QComboBox#pillZoom {{ {line} padding:2px 4px; }}"
                                         f"QComboBox#pillZoom:hover {{ background:{t['hover']}; }}"
                                         "QComboBox#pillZoom::drop-down { width:0; border:none; }"
                                         f"QComboBox#pillZoom QAbstractItemView {{ background:{t['base']}; color:{t['text']};"
                                         f" border:1px solid {t['border']}; selection-background-color:{t['hover']};"
                                         f" selection-color:{t['text']}; }}")
            spin = (f"QDoubleSpinBox {{ background:{t['input']}; border:1px solid {t['border']}; border-radius:6px;"
                    f" padding:3px 4px; color:{t['text']}; }}")
            self.tool_opts.setStyleSheet(self.tool_opts.styleSheet() + spin)
        if hasattr(self, "side"):
            self.side.restyle()
        if hasattr(self, "dock"):
            self.dock.setStyleSheet(f"QDockWidget {{ border:none; }}")

    def bring_to_front(self):
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()

    def set_tool(self, key):
        self.tool_state["tool"] = key
        self.view.set_tool(key)

    def _set_tool_prop(self, name, value):
        self.tool_state[name] = value
        for t in self.tab_list:
            setattr(t.view, name, value)

    # ================================================================ actions
    def _act(self, text, slot, shortcut=None, ic=None, tip=None, checkable=False):
        a = QAction(text, self)
        if ic:
            a.setIcon(icon(ic))
            a.setProperty("icon_name", ic)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        if tip:
            a.setToolTip(tip)
            a.setStatusTip(tip)
        a.setCheckable(checkable)
        if slot:
            a.triggered.connect(slot)
        self.addAction(a)
        return a

    def _build_actions(self):
        A = self._act
        self.act_open = A("&Open...", self.open_dialog, QKeySequence.Open, "open", "Open a PDF (Ctrl+O)")
        self.act_save = A("&Save", self.save, QKeySequence.Save, "save", "Save (Ctrl+S)")
        self.act_saveas = A("Save &As...", self.save_as, "Ctrl+Shift+S", "saveas", "Save a copy under a new name")
        self.act_print = A("&Print...", self.print_doc, QKeySequence.Print, "print", "Print (Ctrl+P)")
        self.act_close = A("&Close Tab", self.close_doc, "Ctrl+W")
        self.act_next_tab = A("Next Tab", lambda: self.step_tab(1), "Ctrl+Tab")
        self.act_prev_tab = A("Previous Tab", lambda: self.step_tab(-1), "Ctrl+Shift+Tab")
        self.act_close_all = A("Close &All Tabs", self.close_all_tabs, "Ctrl+Shift+W")
        self.act_exit = A("E&xit", self.close)
        self.act_props = A("Document &Properties...", self.edit_properties, "Ctrl+D", "info")
        self.act_protect = A("Protect with &Password...", self.protect, None, "lock")
        self.act_unprotect = A("Remove Password...", self.unprotect)
        self.act_optimize = A("Reduce File &Size...", self.optimize, None, "compress")

        self.act_undo = A("&Undo", self.model_undo, QKeySequence.Undo, "undo", "Undo (Ctrl+Z)")
        self.act_redo = A("&Redo", self.model_redo, "Ctrl+Y", "redo", "Redo (Ctrl+Y)")
        self.act_copy = A("&Copy Text", lambda: self.view.copy_selection(), QKeySequence.Copy, "copy")
        self.act_delete_annot = A("Delete Annotation", lambda: self.view.delete_selected_annot(), None, "delete")
        self.act_find = A("&Find...", self.focus_find, QKeySequence.Find, "search")
        self.act_find_next = A("Find &Next", lambda: self.find_step(1), "F3", "next", "Next match (F3)")
        self.act_find_prev = A("Find Pre&vious", lambda: self.find_step(-1), "Shift+F3", "prev",
                               "Previous match (Shift+F3)")
        self.act_find_next.setEnabled(False)
        self.act_match_case = A("Match &Case", lambda: self._search_options_changed(), None, None,
                                "Only find text with the same upper/lower case", checkable=True)
        self.act_whole_words = A("&Whole Words Only", lambda: self._search_options_changed(), None, None,
                                 "Don't match inside longer words", checkable=True)
        self.act_match_case.setChecked(self.settings.value("find_case", False, bool))
        self.act_whole_words.setChecked(self.settings.value("find_whole", False, bool))
        self.act_fullscreen = A("&Full Screen", lambda: self.set_full_screen(not self.isFullScreen()), "F11",
                                "fullscreen", "Full screen reading (F11)")
        self.act_exit_fullscreen = A("Exit Full Screen", lambda: self.set_full_screen(False), "Esc")
        self.act_exit_fullscreen.setEnabled(False)
        self.layout_group = QActionGroup(self)
        self.layout_actions = {}
        for mode, label in LAYOUT_LABELS.items():
            a = A(label, None, None, None, None, checkable=True)
            a.triggered.connect(lambda _=False, md=mode: self.set_page_layout(md))
            self.layout_group.addAction(a)
            self.layout_actions[mode] = a
        cur_layout = self.settings.value("page_layout", "continuous")
        self.layout_actions.get(cur_layout, self.layout_actions["continuous"]).setChecked(True)
        self.act_find_prev.setEnabled(False)
        self.act_signature = A("Change Saved Signature...", lambda: self.get_signature(force=True))

        self.act_zoom_in = A("Zoom &In", lambda: self.view.set_zoom(self.view.zoom * 1.2), "Ctrl+=", "zoom_in", "Zoom in (Ctrl +)")
        self.act_zoom_out = A("Zoom &Out", lambda: self.view.set_zoom(self.view.zoom / 1.2), "Ctrl+-", "zoom_out", "Zoom out (Ctrl -)")
        self.act_actual = A("&Actual Size", lambda: self.view.set_zoom(1.0), "Ctrl+1")
        self.act_fit_width = A("Fit &Width", lambda: self.view.fit_width(), "Ctrl+2", "fit", "Fit width (Ctrl+2)")
        self.act_fit_page = A("Fit &Page", lambda: self.view.fit_page(), "Ctrl+0")
        self.act_prev = A("Previous Page", lambda: self.view.go_to_page(self.view.current_page() - 1), None, "prev")
        self.act_next = A("Next Page", lambda: self.view.go_to_page(self.view.current_page() + 1), None, "next")

        self.act_rotate_right = A("Rotate Clockwise", lambda: self.rotate_pages(90), "Ctrl+Shift+=", "rotate_right", "Rotate selected pages clockwise")
        self.act_rotate_left = A("Rotate Counterclockwise", lambda: self.rotate_pages(-90), "Ctrl+Shift+-", "rotate_left", "Rotate selected pages counterclockwise")
        self.act_delete_pages = A("Delete Pages...", self.delete_pages, None, "delete", "Delete selected pages")
        self.act_insert_blank = A("Insert Blank Page", self.insert_blank, None, "page", "Insert a blank page after the current page")
        self.act_insert_file = A("Insert Pages from File...", self.insert_from_file, None, "add", "Insert another PDF or image after the current page")
        self.act_extract = A("Extract Pages...", self.extract_pages, None, "extract", "Save chosen pages as a new PDF")
        self.act_split = A("Split Document...", self.split_doc, None, "split", "Split into several PDFs")

        self.act_trim = A("Trim White Margins", self.trim_margins, None, "crop",
                          "Crop away blank margins around the content")
        self.act_uncrop = A("Remove Crop", self.remove_crop, None, None, "Show the whole page again")
        self.act_export_images = A("Pages as &Images...", self.export_images, None, "image")
        self.act_export_text = A("&Text...", self.export_text, None, "text")
        self.act_combine = A("Combine Files...", self.combine_files, None, "merge", "Combine PDFs and images into one PDF")
        self.act_numbers = A("Add Page Numbers...", self.add_page_numbers, None, "numbers")
        self.act_watermark = A("Add Watermark...", self.add_watermark, None, "watermark")
        self.act_ocr = A("&Recognize Text (OCR)...", lambda: self.run_ocr(), None, "text",
                         "Make scanned pages searchable and selectable")
        self.act_flatten = A("Flatten Annotations && Forms", self.flatten, None, "flatten",
                             "Make annotations and form values a permanent part of the page")

        self.tool_group = QActionGroup(self)
        self.tool_group.setExclusive(True)
        self.tool_actions = {}
        for t in TOOLS:
            if t is None:
                continue
            key, label, tip, sc = t
            a = A(label, None, sc, key, f"{tip}" + (f" ({sc})" if sc else ""), checkable=True)
            a.triggered.connect(lambda _=False, k=key: self.set_tool(k))
            self.tool_group.addAction(a)
            self.tool_actions[key] = a

        self.doc_actions = [
            self.act_save, self.act_saveas, self.act_print, self.act_close, self.act_close_all, self.act_props, self.act_protect,
            self.act_unprotect, self.act_optimize, self.act_find, self.act_zoom_in, self.act_zoom_out,
            self.act_actual, self.act_fit_width, self.act_fit_page, self.act_prev, self.act_next,
            self.act_rotate_left, self.act_rotate_right, self.act_delete_pages, self.act_insert_blank,
            self.act_insert_file, self.act_extract, self.act_split, self.act_numbers, self.act_watermark,
            self.act_flatten, self.act_ocr, self.act_trim, self.act_uncrop, self.act_export_images,
            self.act_export_text, *self.tool_actions.values(),
        ]

    def _build_menus(self):
        mb = self.app_menu = QMenu(self)
        m = mb.addMenu("&File")
        m.addActions([self.act_open])
        self.recent_menu = m.addMenu("Open &Recent")
        m.addSeparator()
        m.addActions([self.act_save, self.act_saveas])
        m.addSeparator()
        m.addActions([self.act_protect, self.act_unprotect, self.act_optimize, self.act_props])
        m.addSeparator()
        em = m.addMenu("&Export")
        em.addAction(self.act_export_images)
        em.addAction(self.act_export_text)
        m.addActions([self.act_print])
        m.addSeparator()
        m.addActions([self.act_close, self.act_close_all, self.act_exit])

        m = mb.addMenu("&Edit")
        m.addActions([self.act_undo, self.act_redo])
        m.addSeparator()
        m.addActions([self.act_copy, self.act_delete_annot])
        m.addSeparator()
        m.addActions([self.act_find, self.act_find_next, self.act_find_prev])
        m.addActions([self.act_match_case, self.act_whole_words])
        m.addSeparator()
        m.addAction(self.act_signature)

        m = mb.addMenu("&View")
        m.addActions([self.act_zoom_in, self.act_zoom_out, self.act_actual, self.act_fit_width, self.act_fit_page])
        m.addSeparator()
        m.addActions([self.act_prev, self.act_next])
        m.addSeparator()
        m.addAction(self.dock.toggleViewAction())
        lm = m.addMenu("Page &Layout")
        for a in self.layout_actions.values():
            lm.addAction(a)
        m.addAction(self.act_fullscreen)
        m.addSeparator()
        self.act_restore_session = m.addAction("Reopen Tabs from Last Time")
        self.act_restore_session.setCheckable(True)
        self.act_restore_session.setChecked(self.settings.value("restore_session", True, bool))
        self.act_restore_session.toggled.connect(lambda on: self.settings.setValue("restore_session", on))
        m.addSeparator()
        tm = m.addMenu("&Theme")
        self.theme_group = QActionGroup(self)
        self.theme_actions = {}
        for mode, label in (("system", "&System (follow Windows)"), ("light", "&Light"), ("dark", "&Dark")):
            a = tm.addAction(label)
            a.setCheckable(True)
            a.triggered.connect(lambda _=False, md=mode: self.set_theme(md))
            self.theme_group.addAction(a)
            self.theme_actions[mode] = a
        self.act_dark_pages = m.addAction("Dark &Pages (night reading)")
        self.act_dark_pages.setCheckable(True)
        self.act_dark_pages.setToolTip("Show pages with inverted colours. Display only; the PDF isn't changed.")
        self.act_dark_pages.toggled.connect(self.set_dark_pages)
        m.addSeparator()
        m.addActions([self.act_next_tab, self.act_prev_tab])

        m = mb.addMenu("&Tools")
        for t in TOOLS:
            if t is None:
                m.addSeparator()
            else:
                m.addAction(self.tool_actions[t[0]])

        m = mb.addMenu("&Pages")
        m.addActions([self.act_rotate_right, self.act_rotate_left])
        m.addSeparator()
        m.addActions([self.act_insert_blank, self.act_insert_file, self.act_delete_pages])
        m.addSeparator()
        m.addActions([self.act_extract, self.act_split])
        m.addSeparator()
        m.addAction(self.tool_actions["crop"])
        m.addActions([self.act_trim, self.act_uncrop])
        m.addSeparator()
        self.copy_to_menu = m.addMenu("Copy Pages To")
        self.move_to_menu = m.addMenu("Move Pages To")
        self.copy_to_menu.aboutToShow.connect(lambda: self._fill_tab_menu(self.copy_to_menu, move=False))
        self.move_to_menu.aboutToShow.connect(lambda: self._fill_tab_menu(self.move_to_menu, move=True))

        m = mb.addMenu("P&repare")
        m.addActions([self.act_combine])
        m.addSeparator()
        m.addAction(self.act_ocr)
        m.addSeparator()
        m.addAction(self.tool_actions["field_text"])
        m.addAction(self.tool_actions["field_check"])
        m.addSeparator()
        m.addActions([self.act_numbers, self.act_watermark])
        m.addSeparator()
        m.addActions([self.act_flatten, self.act_optimize, self.act_protect, self.act_props])

        m = mb.addMenu("&Help")
        m.addAction("&Keyboard Shortcuts", self.show_shortcuts)
        m.addSeparator()
        m.addAction("Check for &Updates...", lambda: self.check_for_updates(manual=True))
        m.addAction("Open &Log Folder", self.open_log_folder)
        self.act_auto_update = m.addAction("Check for Updates Automatically")
        self.act_auto_update.setCheckable(True)
        self.act_auto_update.setChecked(self.settings.value("auto_update", True, bool))
        self.act_auto_update.toggled.connect(lambda on: self.settings.setValue("auto_update", on))
        m.addSeparator()
        m.addAction(f"&About {APP_NAME}", self.about)

    # palette groups: each becomes one button showing the group's last-used tool
    TOOL_GROUPS = [["select", "hand"], None, ["text", "edit_text"], ["highlight", "underline", "strike"], ["note"],
                   ["ink", "rect", "ellipse", "line", "arrow"], None, ["signature", "image"], ["stamp", "mark"],
                   ["whiteout", "redact"], ["field_text", "field_check"], None, ["crop"]]
    COLOR_TOOLS = ("text", "highlight", "underline", "strike", "note", "ink", "rect", "ellipse", "line", "arrow",
                   "mark")

    def _build_toolbars(self):
        # ---- slim top bar: menu, file, history, rotate ... search, theme
        tb = QToolBar("Main")
        tb.setObjectName("mainToolbar")
        tb.setMovable(False)
        tb.setIconSize(QSize(18, 18))
        self.menu_btn = QToolButton()
        self.menu_btn.setObjectName("menuButton")
        self.menu_btn.setToolTip("Menu (Alt+F)")
        self.menu_btn.setPopupMode(QToolButton.InstantPopup)
        self.menu_btn.setProperty("icon_name", "menu")
        self.menu_btn.setIcon(icon("menu"))
        self.menu_btn.setMenu(self.app_menu)
        tb.addWidget(self.menu_btn)
        show_menu = self._act("Menu", lambda: self.menu_btn.showMenu())
        show_menu.setShortcuts([QKeySequence("Alt+F"), QKeySequence("F10")])
        self.app_title = QLabel(APP_NAME)
        self.app_title.setObjectName("appTitle")
        tb.addWidget(self.app_title)
        tb.addSeparator()
        tb.addActions([self.act_open, self.act_save, self.act_print])
        tb.addSeparator()
        tb.addActions([self.act_undo, self.act_redo])
        tb.addSeparator()
        tb.addActions([self.act_rotate_left, self.act_rotate_right])
        spacer = QWidget()
        spacer.setSizePolicy(spacer.sizePolicy().horizontalPolicy().Expanding, spacer.sizePolicy().verticalPolicy())
        tb.addWidget(spacer)
        self.find_edit = QLineEdit()
        self.find_edit.setObjectName("findEdit")
        self.find_edit.setPlaceholderText("Search  (Ctrl+F)")
        self.find_edit.setClearButtonEnabled(True)
        self.find_edit.setFixedWidth(260)
        self.find_icon = self.find_edit.addAction(icon("search", theme.current["icon_soft"]), QLineEdit.LeadingPosition)
        self.find_edit.returnPressed.connect(self._find_enter)
        self.find_edit.textChanged.connect(self._find_text_changed)
        tb.addWidget(self.find_edit)
        tb.addAction(self.act_find_prev)
        tb.addAction(self.act_find_next)
        self.find_opts_btn = QToolButton()
        self.find_opts_btn.setToolTip("Search options")
        self.find_opts_btn.setPopupMode(QToolButton.InstantPopup)
        self.find_opts_btn.setProperty("icon_name", "options")
        self.find_opts_btn.setIcon(icon("options"))
        omenu = QMenu(self.find_opts_btn)
        omenu.addActions([self.act_match_case, self.act_whole_words])
        self.find_opts_btn.setMenu(omenu)
        tb.addWidget(self.find_opts_btn)
        self.find_label = QLabel("  ")
        self.find_label.setObjectName("findLabel")
        self.find_label.setMinimumWidth(64)
        tb.addWidget(self.find_label)
        tb.addSeparator()
        self.act_theme_toggle = QAction(self)
        self.act_theme_toggle.triggered.connect(
            lambda: self.set_theme("light" if theme.current is theme.DARK else "dark"))
        tb.addAction(self.act_theme_toggle)
        self.addToolBar(Qt.TopToolBarArea, tb)
        self.main_tb = tb

        # ---- floating tool palette at the left of the document
        pal = FloatPanel(self.doc_area, vertical=True)
        self.palette_buttons = []
        for group in self.TOOL_GROUPS:
            if group is None:
                pal.add_separator()
                continue
            menu = self._stamp_menu() if group == ["stamp", "mark"] else None
            b = ToolGroupButton([self.tool_actions[k] for k in group], menu)
            pal.lay.addWidget(b)
            self.palette_buttons.append(b)
        self.tools_tb = pal

        # ---- floating tool options (colour, width, size) at the top of the document
        opts = FloatPanel(self.doc_area, radius=10)
        opts.lay.setSpacing(6)
        self.color_btn = QToolButton()
        self.color_btn.setToolTip("Color for the current tool")
        self.color_btn.setFixedSize(30, 30)
        self.color_btn.setIconSize(QSize(18, 18))
        self.color_btn.clicked.connect(self._pick_color)
        self.width_spin = QDoubleSpinBox()
        self.width_spin.setRange(0.5, 20)
        self.width_spin.setSingleStep(0.5)
        self.width_spin.setValue(self.view.stroke_width)
        self.width_spin.setSuffix(" pt")
        self.width_spin.setToolTip("Line width")
        self.width_spin.valueChanged.connect(lambda v: self._set_tool_prop("stroke_width", v))
        self.size_spin = QDoubleSpinBox()
        self.size_spin.setRange(4, 144)
        self.size_spin.setValue(self.view.font_size)
        self.size_spin.setSuffix(" pt")
        self.size_spin.setToolTip("Font size")
        self.size_spin.valueChanged.connect(lambda v: self._set_tool_prop("font_size", v))
        self.opts_label = QLabel("")
        self.width_label = QLabel("Width")
        self.size_label = QLabel("Size")
        for sp in (self.width_spin, self.size_spin):
            sp.setButtonSymbols(QDoubleSpinBox.NoButtons)  # type or use the mouse wheel
            sp.setAlignment(Qt.AlignCenter)
            sp.setFixedWidth(68)
        for w in (self.opts_label, self.color_btn, self.width_label, self.width_spin, self.size_label, self.size_spin):
            opts.lay.addWidget(w)
        self.tool_opts = opts

        # ---- floating page / zoom pill at the bottom of the document
        pill = FloatPanel(self.doc_area, radius=18)
        pill.lay.setSpacing(1)

        def btn(action):
            b = QToolButton()
            b.setDefaultAction(action)
            b.setIconSize(QSize(16, 16))
            return b
        self.page_edit = QLineEdit()
        self.page_edit.setObjectName("pillEdit")
        self.page_edit.setFixedWidth(38)
        self.page_edit.setAlignment(Qt.AlignCenter)
        self.page_edit.setValidator(QIntValidator(1, 999999))
        self.page_edit.returnPressed.connect(lambda: self.view.go_to_page(int(self.page_edit.text() or 1) - 1))
        self.page_total = QLabel(" / 0 ")
        self.zoom_box = QComboBox()
        self.zoom_box.setObjectName("pillZoom")
        self.zoom_box.setEditable(True)
        self.zoom_box.setFixedWidth(78)
        self.zoom_box.addItems(["Fit width", "Fit page", "50%", "75%", "100%", "125%", "150%", "200%", "300%", "400%"])
        self.zoom_box.activated.connect(self._zoom_chosen)
        self.zoom_box.lineEdit().returnPressed.connect(lambda: self._zoom_chosen(-1))
        self.zoom_box.lineEdit().setAlignment(Qt.AlignCenter)
        self.layout_btn = QToolButton()
        self.layout_btn.setToolTip("Page layout")
        self.layout_btn.setPopupMode(QToolButton.InstantPopup)
        self.layout_btn.setProperty("icon_name", "pages")
        self.layout_btn.setIcon(icon("pages"))
        self.layout_btn.setIconSize(QSize(16, 16))
        lmenu = QMenu(self.layout_btn)
        for a in self.layout_actions.values():
            lmenu.addAction(a)
        lmenu.addSeparator()
        lmenu.addAction(self.act_fullscreen)
        self.layout_btn.setMenu(lmenu)
        for w in (btn(self.act_prev), self.page_edit, self.page_total, btn(self.act_next)):
            pill.lay.addWidget(w)
        pill.add_separator()
        for w in (btn(self.act_zoom_out), self.zoom_box, btn(self.act_zoom_in), btn(self.act_fit_width), self.layout_btn):
            pill.lay.addWidget(w)
        self.page_pill = pill
        self.overlays = (self.tools_tb, self.tool_opts, self.page_pill)

        self._apply_styles()

    def _place_overlays(self):
        """Keep the floating palette, tool options and page pill in place over the current document."""
        on = bool(self.tab_list) and self.model.is_open and not self.isFullScreen()
        self.tools_tb.setVisible(on)
        self.page_pill.setVisible(on)
        self.tool_opts.setVisible(on and self.tool_state["tool"] in self.COLOR_TOOLS)
        inset = self.tools_tb.sizeHint().width() - 8 if on else 0
        for t in self.tab_list:
            t.view.set_left_inset(inset)
        if not on:
            return
        v = self.view
        top_left = v.mapTo(self.doc_area, QPoint(0, 0))
        vp = v.viewport()
        vp_pos = vp.mapTo(self.doc_area, QPoint(0, 0))
        for w in self.overlays:
            w.layout().invalidate()
            w.layout().activate()
            w.resize(w.sizeHint())
        self.tools_tb.move(top_left.x() - 6, top_left.y() + 2)
        cx = vp_pos.x() + vp.width() // 2
        self.tool_opts.move(cx - self.tool_opts.width() // 2, vp_pos.y() - 2)
        self.page_pill.move(cx - self.page_pill.width() // 2, vp_pos.y() + vp.height() - self.page_pill.height() + 2)
        for w in self.overlays:
            w.raise_()

    def _queue_place_overlays(self):
        QTimer.singleShot(0, self._place_overlays)

    def _build_status(self):
        sb = self.statusBar()
        sb.setSizeGripEnabled(False)
        self.status_msg = QLabel("")
        sb.addWidget(self.status_msg, 1)
        self.status_page = QLabel("")  # page and zoom now live in the floating pill

    # ============================================================ state sync
    def _on_model_changed(self, pages):
        has = self.model.is_open
        self.stack.setCurrentWidget(self.tabs if self.tab_list else self.welcome)
        self.dock.setVisible(has and self.settings.value("thumbs", True, bool))
        for a in self.doc_actions:
            a.setEnabled(has)
        for a in (self.act_next_tab, self.act_prev_tab):
            a.setEnabled(len(self.tab_list) > 1)
        self.page_edit.setEnabled(has)
        self.zoom_box.setEnabled(has)
        self.find_edit.setEnabled(has)
        self.tools_tb.setEnabled(has)
        self._place_overlays()
        self._queue_place_overlays()
        n = len(self.model)
        self.page_total.setText(f" / {n} ")
        if has:
            name = self.model.title + ("*" if self.model.dirty else "")
            self.setWindowTitle(f"{name} — {APP_NAME}")
        else:
            self.setWindowTitle(APP_NAME)
            self.welcome.refresh(self.recent_files())
        if pages is None:
            self._rebuild_thumbs()
            self.bookmarks.load()
        elif pages:
            for i in pages:
                self._queue_thumb(i, front=True)
        self._update_actions()
        self._on_page_changed(self.view.current_page())
        self._update_scan_banner(pages is None)
        self.comments.invalidate()
        self._update_find_ui()

    def _update_actions(self):
        self.act_undo.setEnabled(self.model.can_undo())
        self.act_redo.setEnabled(self.model.can_redo())
        self.act_copy.setEnabled(bool(self.view.text_sel))
        self.act_delete_annot.setEnabled(bool(self.view.selected_annot))
        enc = bool(self.model.is_open and (self.model.doc.is_encrypted or self.model.password))
        self.act_unprotect.setEnabled(enc)

    def _on_page_changed(self, i):
        n = len(self.model)
        self.page_edit.setText(str(i + 1) if n else "")
        self.status_page.setText(f"Page {i + 1} of {n}   |   {int(round(self.view.zoom * 100))}%" if n else "")
        self.bookmarks.sync(i)
        if 0 <= i < self.thumbs.count():
            self.thumbs.blockSignals(True)
            if len(self.thumbs.selectedItems()) <= 1:
                self.thumbs.setCurrentRow(i)
            self.thumbs.scrollToItem(self.thumbs.item(i))
            self.thumbs.blockSignals(False)

    def _on_zoom_changed(self, z):
        self.zoom_box.setEditText(f"{int(round(z * 100))}%")
        self._queue_place_overlays()
        self._on_page_changed(self.view.current_page())

    def _zoom_chosen(self, _idx):
        t = self.zoom_box.currentText().strip().lower()
        if t.startswith("fit w"):
            self.view.fit_width()
        elif t.startswith("fit p"):
            self.view.fit_page()
        else:
            try:
                self.view.set_zoom(float(t.rstrip("%")) / 100)
            except ValueError:
                pass
        self.view.setFocus()

    def _on_tool_changed(self, tool):
        self.tool_state["tool"] = tool
        a = self.tool_actions.get(tool)
        if a and not a.isChecked():
            a.setChecked(True)
        self.width_spin.setVisible(tool in ("ink", "rect", "ellipse", "line", "arrow"))
        self.width_label.setVisible(tool in ("ink", "rect", "ellipse", "line", "arrow"))
        self.size_spin.setVisible(tool in ("text", "mark"))
        self.size_label.setVisible(tool in ("text", "mark"))
        a = self.tool_actions.get(tool)
        self.opts_label.setText(a.text().replace("&", "") if a else "")
        self._paint_color_btn()
        self._place_overlays()

    def _color_target(self):
        t = self.tool_state["tool"]
        if t in ("highlight", "note"):
            return "highlight_color"
        if t in ("text",):
            return "text_color"
        return "pen_color"

    def _paint_color_btn(self):
        c = self.tool_state[self._color_target()]
        pm = QPixmap(36, 36)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QColor(theme.current["swatch_ring"]))
        p.setBrush(c)
        p.drawEllipse(2, 2, 32, 32)
        p.end()
        self.color_btn.setIcon(QIcon(pm))

    def _pick_color(self):
        attr = self._color_target()
        c = QColorDialog.getColor(self.tool_state[attr], self, "Choose color")
        if c.isValid():
            self._set_tool_prop(attr, c)
            self._paint_color_btn()

    # ============================================================ thumbnails
    def _rebuild_thumbs(self):
        self.thumbs.clear()
        self._thumb_queue = []
        if not self.model.is_open:
            self._thumb_timer.stop()
            return
        blank = QPixmap(1, 1)
        blank.fill(Qt.white)
        for i in range(len(self.model)):
            it = QListWidgetItem(str(i + 1))
            it.setData(Qt.UserRole, i)
            it.setFlags(it.flags() | Qt.ItemIsDragEnabled)
            self.thumbs.addItem(it)
        self._thumb_queue = list(range(len(self.model)))
        self._thumb_timer.start()

    def _queue_thumb(self, i, front=False):
        if i in self._thumb_queue:
            self._thumb_queue.remove(i)
        if front:
            self._thumb_queue.insert(0, i)
        else:
            self._thumb_queue.append(i)
        self._thumb_timer.start()

    def _render_thumb_batch(self):
        if not self._thumb_queue or not self.model.is_open:
            self._thumb_timer.stop()
            return
        for _ in range(6):
            if not self._thumb_queue:
                break
            i = self._thumb_queue.pop(0)
            if i >= len(self.model) or i >= self.thumbs.count():
                continue
            page = self.model.page(i)
            r = page.rect
            s = min(120 / r.width, 156 / r.height) * self.devicePixelRatioF()
            pix = page.get_pixmap(matrix=fitz.Matrix(s, s), annots=True, alpha=False)
            img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
            if self.dark_pages:
                img.invertPixels()
            pm = QPixmap.fromImage(img)
            pm.setDevicePixelRatio(self.devicePixelRatioF())
            framed = QPixmap(int(122 * self.devicePixelRatioF()), int(158 * self.devicePixelRatioF()))
            framed.setDevicePixelRatio(self.devicePixelRatioF())
            framed.fill(Qt.transparent)
            p = QPainter(framed)
            w, h = pm.width() / pm.devicePixelRatio(), pm.height() / pm.devicePixelRatio()
            x, y = (122 - w) / 2, (158 - h) / 2
            p.fillRect(int(x) + 2, int(y) + 2, int(w), int(h), QColor(0, 0, 0, 40))
            p.drawPixmap(int(x), int(y), pm)
            p.setPen(QColor(theme.current["thumb_frame"]))
            p.drawRect(int(x), int(y), int(w) - 1, int(h) - 1)
            p.end()
            it = self.thumbs.item(i)
            it.setIcon(QIcon(framed))
            it.setText(str(i + 1))
            it.setData(Qt.UserRole, i)

    def _thumb_clicked(self):
        items = self.thumbs.selectedItems()
        if len(items) == 1:
            self.view.go_to_page(self.thumbs.row(items[0]))

    def _thumb_menu(self, pos):
        if not self.model.is_open:
            return
        m = QMenu(self)
        m.addActions([self.act_rotate_right, self.act_rotate_left])
        m.addSeparator()
        m.addActions([self.act_insert_blank, self.act_insert_file])
        m.addSeparator()
        m.addActions([self.act_extract, self.act_delete_pages])
        m.addSeparator()
        m.addActions([self.act_trim, self.act_uncrop])
        if len(self.tab_list) > 1:
            m.addSeparator()
            cm = m.addMenu("Copy Pages To")
            self._fill_tab_menu(cm, move=False)
            mm = m.addMenu("Move Pages To")
            self._fill_tab_menu(mm, move=True)
        m.exec(self.thumbs.mapToGlobal(pos))

    def _stamp_menu(self):
        """Menu of the stamp + mark palette button: choose which stamp or mark to place."""
        menu = QMenu(self)

        def section(title, tool, kinds, prop):
            if menu.actions():
                menu.addSeparator()
            head = menu.addAction(title)
            head.setEnabled(False)
            group = QActionGroup(menu)
            for key, label in kinds:
                a = menu.addAction(label)
                a.setCheckable(True)
                a.setChecked(key == self.tool_state[prop])
                group.addAction(a)
                a.triggered.connect(lambda _=False, k=key: (self._set_tool_prop(prop, k), self.set_tool(tool),
                                                             self.tool_actions[tool].setChecked(True)))
        section("Stamps", "stamp", [(k, k) for k in STAMPS], "stamp_kind")
        section("Marks", "mark", [("check", "✓  Check mark"), ("cross", "✗  Cross"), ("dot", "●  Dot"),
                                  ("date", "Today's date")], "mark_kind")
        return menu

    def _fill_tab_menu(self, menu, move):
        menu.clear()
        others = [t for t in self.tab_list if t is not self.current_tab]
        if not others:
            a = menu.addAction("(open another PDF first)")
            a.setEnabled(False)
        for t in others:
            menu.addAction(t.model.title, lambda t=t: self.copy_pages_to(t, move))

    def copy_pages_to(self, target, move=False):
        """Copy (or move) the selected pages into another open document, after its current page."""
        src = self.current_tab
        pages = self.selected_pages()
        if target is src or target not in self.tab_list:
            return
        if move and len(pages) >= len(src.model):
            QMessageBox.information(self, APP_NAME, "A PDF needs at least one page, so not every page can be moved. "
                                                    "Use Copy Pages To instead.")
            return
        at = target.view.current_page() + 1 if target.model.is_open and len(target.model) else 0
        target.model.checkpoint()
        for k, p in enumerate(pages):
            target.model.doc.insert_pdf(src.model.doc, from_page=p, to_page=p, start_at=at + k)
        target.model.mark_changed(None)
        if move:
            src.model.checkpoint()
            src.model.doc.delete_pages(pages)
            src.model.mark_changed(None)
        n = len(pages)
        self.status_msg.setText(f"{'Moved' if move else 'Copied'} {n} page{'s' if n != 1 else ''} to "
                                f"{target.model.title} (after page {at}).")

    # ------------------------------------------------------------------ crop
    def _crop_from_box(self, i, rect_d):
        d = dlg.CropDialog(len(self.model), i, self.selected_pages(), (rect_d.width, rect_d.height), self)
        if not d.exec():
            return
        doc = self.model.doc
        keep = (rect_d * self.view.infos[i][3]).normalize()  # in page (unrotated) coordinates
        self.model.checkpoint()
        done = 0
        for p in d.pages():
            page = doc[p]
            cb = page.cropbox
            box = fitz.Rect(keep.x0 + cb.x0, keep.y0 + cb.y0, keep.x1 + cb.x0, keep.y1 + cb.y0) & page.mediabox
            if box.width >= 10 and box.height >= 10:
                page.set_cropbox(box)
                done += 1
        if done:
            self.model.mark_changed(None)
            self.status_msg.setText(f"Cropped {done} page{'s' if done != 1 else ''}. Pages > Remove Crop undoes it.")
        else:
            self.model.discard_checkpoint()
        self.set_tool("select")

    def _page_scope(self, title):
        """Selected pages if several are selected, else ask: this page or all pages."""
        sel = self.selected_pages()
        if len(sel) > 1:
            return sel
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setText(f"{title}:")
        b_all = box.addButton("All Pages", QMessageBox.AcceptRole)
        b_one = box.addButton(f"This Page ({sel[0] + 1})", QMessageBox.ActionRole)
        box.addButton(QMessageBox.Cancel)
        box.exec()
        if box.clickedButton() is b_all:
            return list(range(len(self.model)))
        if box.clickedButton() is b_one:
            return sel
        return []

    @staticmethod
    def content_box(page):
        """Union of everything painted on the page (ignoring full-page backgrounds), in page coordinates."""
        area = page.rect.width * page.rect.height
        box = None
        try:
            items = page.get_bboxlog()
        except Exception:
            items = []
        for _kind, r in items:
            r = fitz.Rect(r) & page.cropbox.__class__(0, 0, page.cropbox.width, page.cropbox.height)
            if r.is_empty or r.width * r.height > 0.95 * area:
                continue
            box = r if box is None else box | r
        return box

    def trim_margins(self, pages=None, pad=8):
        pages = pages if pages is not None else self._page_scope("Trim white margins")
        if not pages:
            return
        doc = self.model.doc
        self.model.checkpoint()
        done = 0
        for p in pages:
            page = doc[p]
            box = self.content_box(page)
            if box is None:
                continue
            cb = page.cropbox
            new = fitz.Rect(box.x0 - pad + cb.x0, box.y0 - pad + cb.y0, box.x1 + pad + cb.x0, box.y1 + pad + cb.y0)
            new &= page.mediabox
            if new.width >= 20 and new.height >= 20 and (abs(new.width - cb.width) > 1 or abs(new.height - cb.height) > 1):
                page.set_cropbox(new)
                done += 1
        if done:
            self.model.mark_changed(None)
            self.status_msg.setText(f"Trimmed margins on {done} page{'s' if done != 1 else ''}.")
        else:
            self.model.discard_checkpoint()
            self.status_msg.setText("No blank margins to trim.")

    def remove_crop(self, pages=None):
        pages = pages if pages is not None else self._page_scope("Remove crop")
        if not pages:
            return
        doc = self.model.doc
        todo = [p for p in pages if doc[p].cropbox != doc[p].mediabox]
        if not todo:
            self.status_msg.setText("Those pages aren't cropped.")
            return
        self.model.checkpoint()
        for p in todo:
            doc[p].set_cropbox(doc[p].mediabox)
        self.model.mark_changed(None)
        self.status_msg.setText(f"Removed the crop from {len(todo)} page{'s' if len(todo) != 1 else ''}.")

    # ---------------------------------------------------------------- export
    def export_images(self):
        base = os.path.splitext(self.model.title)[0]
        folder = os.path.dirname(self.model.path) if self.model.path else self._last_dir()
        d = dlg.ExportImagesDialog(len(self.model), self.view.current_page(), base, folder, self)
        if not d.exec():
            return
        from PySide6.QtWidgets import QProgressDialog
        pages, ext, dpi = d.selected_pages, d.ext, d.dpi.value()
        width = len(str(len(self.model)))
        pd = QProgressDialog("Exporting pages...", "Cancel", 0, len(pages), self)
        pd.setWindowModality(Qt.WindowModal)
        pd.setMinimumDuration(300)
        written = []
        try:
            for k, p in enumerate(pages):
                if pd.wasCanceled():
                    break
                pd.setValue(k)
                QApplication.processEvents()
                pix = self.model.doc[p].get_pixmap(dpi=dpi, annots=True, alpha=False)
                path = os.path.join(d.folder.text(), f"{d.prefix.text() or base}-{str(p + 1).zfill(width)}.{ext}")
                if ext == "jpg":
                    pix.save(path, jpg_quality=90)
                else:
                    pix.save(path)
                written.append(path)
        except Exception as e:
            QMessageBox.critical(self, APP_NAME, f"Export failed:\n{e}")
        finally:
            pd.close()
        if written:
            self.status_msg.setText(f"Exported {len(written)} image(s) to {d.folder.text()}")

    def export_text(self):
        base = os.path.splitext(self.model.title)[0]
        start = os.path.join(os.path.dirname(self.model.path) if self.model.path else self._last_dir(), base + ".txt")
        path, _ = QFileDialog.getSaveFileName(self, "Export Text", start, "Text files (*.txt)")
        if not path:
            return
        if not path.lower().endswith(".txt"):
            path += ".txt"
        parts = []
        for i, page in enumerate(self.model.doc):
            parts.append(f"===== Page {i + 1} =====\n{page.get_text('text').replace(chr(0xa0), ' ').rstrip()}\n")
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write("\n".join(parts))
        except OSError as e:
            QMessageBox.critical(self, APP_NAME, f"Couldn't save the text:\n{e}")
            return
        self.status_msg.setText(f"Saved the text of {len(parts)} page(s) to {path}")

    def selected_pages(self):
        rows = sorted(self.thumbs.row(it) for it in self.thumbs.selectedItems())
        return rows if rows else [self.view.current_page()]

    # ============================================================== files
    def recent_files(self):
        lst = self.settings.value("recent", [], list) or []
        return [p for p in lst if os.path.exists(p)][:10]

    def _add_recent(self, path):
        lst = [p for p in self.recent_files() if os.path.normcase(p) != os.path.normcase(path)]
        lst.insert(0, path)
        self.settings.setValue("recent", lst[:10])
        self._fill_recent_menu()

    def _fill_recent_menu(self):
        self.recent_menu.clear()
        for p in self.recent_files():
            self.recent_menu.addAction(os.path.basename(p), lambda p=p: self.open_path(p)).setToolTip(p)
        self.recent_menu.setEnabled(bool(self.recent_files()))

    def _last_dir(self):
        return self.settings.value("lastdir", os.path.expanduser("~/Documents"))

    def maybe_save(self):
        if not self.model.is_open or not self.model.dirty:
            return True
        r = QMessageBox.question(self, APP_NAME, f"Save changes to {self.model.title}?",
                                 QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Save)
        if r == QMessageBox.Save:
            return self.save()
        return r == QMessageBox.Discard

    def open_dialog(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Open", self._last_dir(), dlg.OPENABLE_FILTER + ";;All files (*)")
        for path in paths:
            self.open_path(path)

    def open_path(self, path):
        if not os.path.exists(path):
            QMessageBox.warning(self, APP_NAME, f"File not found:\n{path}")
            return
        existing = self.find_tab(path)
        if existing:
            self.switch_to(existing)
            return
        try:
            doc = Document.probe(path)
        except Exception as e:
            QMessageBox.critical(self, APP_NAME, f"Couldn't open this file:\n{e}")
            return
        password = None
        if doc.needs_pass:
            while True:
                pw, ok = QInputDialog.getText(self, "Password required",
                                              f"{os.path.basename(path)} is protected. Enter the password:",
                                              QLineEdit.Password)
                if not ok:
                    return
                if doc.authenticate(pw):
                    password = pw
                    break
                QMessageBox.warning(self, APP_NAME, "Incorrect password.")
        is_pdf = path.lower().endswith(".pdf")
        self.settings.setValue("lastdir", os.path.dirname(path))
        tab = self.new_tab()
        tab.model.set_doc(doc, path if is_pdf else None, password, dirty=not is_pdf)
        if is_pdf:
            self._add_recent(path)
        QTimer.singleShot(0, lambda t=tab: self._restore_position(t))

    def save(self):
        if not self.model.is_open:
            return False
        if not self.model.path:
            return self.save_as()
        try:
            self.model.save()
        except Exception as e:
            QMessageBox.critical(self, APP_NAME, f"Couldn't save:\n{e}\n\nTry Save As to a different location.")
            return False
        self.status_msg.setText(f"Saved {self.model.path}")
        return True

    def _ask_save_path(self, title, suggested):
        path, _ = QFileDialog.getSaveFileName(self, title, os.path.join(self._last_dir(), suggested), dlg.PDF_FILTER)
        if path and not path.lower().endswith(".pdf"):
            path += ".pdf"
        if path:
            self.settings.setValue("lastdir", os.path.dirname(path))
        return path or None

    def save_as(self):
        path = self._ask_save_path("Save As", self.model.title)
        if not path:
            return False
        try:
            self.model.save(path)
        except Exception as e:
            QMessageBox.critical(self, APP_NAME, f"Couldn't save:\n{e}")
            return False
        self._add_recent(path)
        self.status_msg.setText(f"Saved {path}")
        return True

    def close_doc(self):
        self.close_tab()

    def model_undo(self):
        self.view._close_editor()
        self.model.undo()

    def model_redo(self):
        self.view._close_editor()
        self.model.redo()

    def edit_properties(self):
        doc = self.model.doc
        meta = doc.metadata or {}
        info = [
            f"File: {self.model.path or '(not saved)'}",
            f"Pages: {len(doc)}",
            f"PDF format: {meta.get('format', '')}",
            f"Producer: {meta.get('producer', '')}",
            f"Encrypted: {'yes' if doc.is_encrypted or self.model.password else 'no'}",
        ]
        if self.model.path and os.path.exists(self.model.path):
            info.append(f"Size: {os.path.getsize(self.model.path) / 1024:.0f} KB")
        d = dlg.MetadataDialog(meta, info, self)
        if d.exec():
            self.model.checkpoint()
            new = dict(meta)
            new.update(d.values())
            doc.set_metadata({k: v for k, v in new.items() if k in
                              ("title", "author", "subject", "keywords", "creator", "producer", "creationDate", "modDate")})
            self.model.mark_changed(set())

    def protect(self):
        d = dlg.PasswordDialog(self)
        if not d.exec():
            return
        path = self._ask_save_path("Save protected copy", os.path.splitext(self.model.title)[0] + "-protected.pdf")
        if not path:
            return
        pw = d.pw1.text()
        perms = fitz.PDF_PERM_PRINT | fitz.PDF_PERM_PRINT_HQ
        if not d.restrict.isChecked():
            perms = -1
        try:
            self.model.save_copy(path, encryption=fitz.PDF_ENCRYPT_AES_256, user_pw=pw,
                                 owner_pw=pw + "\u0001owner" if d.restrict.isChecked() else pw,
                                 permissions=perms)
        except Exception as e:
            QMessageBox.critical(self, APP_NAME, f"Couldn't save:\n{e}")
            return
        QMessageBox.information(self, APP_NAME, f"Saved password-protected copy:\n{path}")

    def unprotect(self):
        path = self._ask_save_path("Save unprotected copy", os.path.splitext(self.model.title)[0] + "-unlocked.pdf")
        if not path:
            return
        try:
            self.model.save_copy(path, encryption=fitz.PDF_ENCRYPT_NONE)
        except Exception as e:
            QMessageBox.critical(self, APP_NAME, f"Couldn't save:\n{e}")
            return
        QMessageBox.information(self, APP_NAME, f"Saved copy without password:\n{path}")

    def optimize(self):
        d = dlg.OptimizeDialog(self)
        if not d.exec():
            return
        path = self._ask_save_path("Save smaller copy", os.path.splitext(self.model.title)[0] + "-small.pdf")
        if not path:
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            before = len(self.model.doc.tobytes())
            tmp = fitz.open(stream=self.model.doc.tobytes(), filetype="pdf")
            if self.model.password:
                tmp.authenticate(self.model.password)
            if d.images.isChecked():
                try:
                    tmp.rewrite_images(dpi_threshold=d.dpi.value() + 10, dpi_target=d.dpi.value(),
                                       quality=d.quality.value())
                except Exception:
                    pass
            try:
                tmp.subset_fonts()
            except Exception:
                pass
            tmp.save(path, garbage=4, deflate=True, deflate_images=True, deflate_fonts=True, clean=True,
                     use_objstms=1)
            tmp.close()
            after = os.path.getsize(path)
        except Exception as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, APP_NAME, f"Couldn't optimize:\n{e}")
            return
        QApplication.restoreOverrideCursor()
        QMessageBox.information(self, APP_NAME,
                                f"Saved {path}\n\n{before / 1024:.0f} KB  →  {after / 1024:.0f} KB")

    # ============================================================== print
    def print_doc(self):
        doc = self.model.doc
        printer = QPrinter(QPrinter.HighResolution)
        printer.setDocName(self.model.title)
        d = QPrintDialog(printer, self)
        d.setMinMax(1, len(doc))
        d.setOption(QPrintDialog.PrintPageRange, True)
        d.setOption(QPrintDialog.PrintCurrentPage, True)
        if not d.exec():
            return
        rng = printer.printRange()
        if rng == QPrinter.PageRange:
            pages = list(range(printer.fromPage() - 1, printer.toPage()))
        elif rng == QPrinter.CurrentPage:
            pages = [self.view.current_page()]
        else:
            pages = list(range(len(doc)))
        dpi = min(300, printer.resolution())
        QApplication.setOverrideCursor(Qt.WaitCursor)
        painter = QPainter()
        try:
            if not painter.begin(printer):
                raise RuntimeError("Could not start the print job.")
            for k, i in enumerate(pages):
                if k:
                    printer.newPage()
                page = doc[i]
                pix = page.get_pixmap(dpi=dpi, annots=True, alpha=False)
                img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888)
                target = painter.viewport()
                s = min(target.width() / img.width(), target.height() / img.height())
                w, h = img.width() * s, img.height() * s
                painter.drawImage(
                    int((target.width() - w) / 2), int((target.height() - h) / 2),
                    img.scaled(int(w), int(h), Qt.KeepAspectRatio, Qt.SmoothTransformation))
                QApplication.processEvents()
        except Exception as e:
            QMessageBox.critical(self, APP_NAME, f"Printing failed:\n{e}")
        finally:
            if painter.isActive():
                painter.end()
            QApplication.restoreOverrideCursor()

    # ============================================================== pages
    def rotate_pages(self, delta):
        pages = self.selected_pages()
        self.model.checkpoint()
        for i in pages:
            p = self.model.page(i)
            p.set_rotation((p.rotation + delta) % 360)
        self.model.mark_changed(None)
        self._reselect(pages)

    def _reselect(self, pages):
        self.thumbs.blockSignals(True)
        self.thumbs.clearSelection()
        for i in pages:
            if i < self.thumbs.count():
                self.thumbs.item(i).setSelected(True)
        self.thumbs.blockSignals(False)

    def delete_pages(self):
        pages = self.selected_pages()
        n = len(self.model)
        if len(pages) >= n:
            QMessageBox.information(self, APP_NAME, "A PDF needs at least one page.")
            return
        label = f"page {pages[0] + 1}" if len(pages) == 1 else f"{len(pages)} pages"
        if QMessageBox.question(self, APP_NAME, f"Delete {label}? (You can undo this.)") != QMessageBox.Yes:
            return
        self.model.checkpoint()
        self.model.doc.delete_pages(pages)
        self.model.mark_changed(None)

    def insert_blank(self):
        i = self.view.current_page()
        r = self.model.page(i).rect
        self.model.checkpoint()
        self.model.doc.new_page(i + 1, width=r.width, height=r.height)
        self.model.mark_changed(None)
        self.view.go_to_page(i + 1)

    def insert_from_file(self, paths=None, at=None):
        if not paths:
            paths, _ = QFileDialog.getOpenFileNames(self, "Insert pages from", self._last_dir(), dlg.OPENABLE_FILTER)
        if not paths:
            return
        at = self.view.current_page() + 1 if at is None else at
        self.model.checkpoint()
        added = 0
        try:
            for p in paths:
                src = Document.probe(p)
                if src.needs_pass:
                    pw, ok = QInputDialog.getText(self, "Password", f"Password for {os.path.basename(p)}:", QLineEdit.Password)
                    if not ok or not src.authenticate(pw):
                        continue
                self.model.doc.insert_pdf(src, start_at=at + added)
                added += len(src)
                src.close()
        except Exception as e:
            QMessageBox.critical(self, APP_NAME, f"Couldn't insert:\n{e}")
        if added:
            self.model.mark_changed(None)
            self.view.go_to_page(at)
            self.status_msg.setText(f"Inserted {added} page(s).")
        else:
            self.model.discard_checkpoint()

    def reorder_pages(self, order):
        self.model.checkpoint()
        self.model.doc.select(order)
        self.model.mark_changed(None)

    def _ranges_text(self, pages):
        out, k = [], 0
        while k < len(pages):
            j = k
            while j + 1 < len(pages) and pages[j + 1] == pages[j] + 1:
                j += 1
            out.append(str(pages[k] + 1) if j == k else f"{pages[k] + 1}-{pages[j] + 1}")
            k = j + 1
        return ", ".join(out)

    def extract_pages(self):
        n = len(self.model)
        text, ok = QInputDialog.getText(self, "Extract Pages", f"Pages to extract (1-{n}), e.g. 1-3, 7:",
                                        text=self._ranges_text(self.selected_pages()))
        if not ok:
            return
        try:
            pages = [p for g in dlg.parse_ranges(text, n) for p in g]
        except ValueError as e:
            QMessageBox.warning(self, APP_NAME, str(e))
            return
        path = self._ask_save_path("Save extracted pages", os.path.splitext(self.model.title)[0] + "-extract.pdf")
        if not path:
            return
        out = fitz.open()
        for p in pages:
            out.insert_pdf(self.model.doc, from_page=p, to_page=p)
        out.save(path, garbage=3, deflate=True)
        out.close()
        if QMessageBox.question(self, APP_NAME, f"Saved {len(pages)} page(s) to:\n{path}\n\nOpen it now?") == QMessageBox.Yes:
            self.open_path(path)

    def split_doc(self):
        base = os.path.splitext(self.model.title)[0]
        d = dlg.SplitDialog(len(self.model), base, self)
        d.folder.setText(os.path.dirname(self.model.path) if self.model.path else self._last_dir())
        if not d.exec():
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        written = []
        try:
            width = len(str(len(d.groups)))
            for k, g in enumerate(d.groups, 1):
                out = fitz.open()
                for p in g:
                    out.insert_pdf(self.model.doc, from_page=p, to_page=p)
                path = os.path.join(d.folder.text(), f"{d.prefix.text() or base}-{str(k).zfill(width)}.pdf")
                out.save(path, garbage=3, deflate=True)
                out.close()
                written.append(path)
        except Exception as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, APP_NAME, f"Split failed:\n{e}")
            return
        QApplication.restoreOverrideCursor()
        QMessageBox.information(self, APP_NAME, f"Created {len(written)} files in:\n{d.folder.text()}")

    # ============================================================== prepare
    def combine_files(self):
        initial = [self.model.path] if self.model.is_open and self.model.path else []
        d = dlg.CombineDialog(self, initial)
        if not d.exec():
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        out = fitz.open()
        try:
            for p in d.files():
                src = Document.probe(p)
                if src.needs_pass:
                    QApplication.restoreOverrideCursor()
                    pw, ok = QInputDialog.getText(self, "Password", f"Password for {os.path.basename(p)}:", QLineEdit.Password)
                    QApplication.setOverrideCursor(Qt.WaitCursor)
                    if not ok or not src.authenticate(pw):
                        continue
                out.insert_pdf(src)
                src.close()
        except Exception as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, APP_NAME, f"Couldn't combine:\n{e}")
            return
        QApplication.restoreOverrideCursor()
        if not len(out):
            return
        out = fitz.open(stream=out.tobytes(garbage=3, deflate=True), filetype="pdf")
        tab = self.new_tab()
        tab.model.set_doc(out, None, dirty=True)
        QTimer.singleShot(0, tab.view.fit_width)
        self.status_msg.setText(f"Combined {len(d.files())} file(s) into {len(out)} pages. Use Save to name it.")

    def _place_text(self, page, text, fontsize, color, where, margin, opacity=1.0, angle=None):
        """Place text in display (rotated) space so it reads upright on rotated pages."""
        R = page.rect
        width = fitz.get_text_length(text, "helv", fontsize)
        if angle is not None:  # centered, rotated watermark
            c = fitz.Point(R.width / 2, R.height / 2) * page.derotation_matrix
            start = fitz.Point(c.x - width / 2, c.y + fontsize / 3)
            m = fitz.Matrix(angle + page.rotation)
            page.insert_text(start, text, fontsize=fontsize, fontname="helv", color=color,
                             fill_opacity=opacity, morph=(c, m), overlay=True)
            return
        v, h = where.split()
        x = {"left": margin, "center": (R.width - width) / 2, "right": R.width - margin - width}[h]
        y = margin + fontsize if v == "top" else R.height - margin
        pt = fitz.Point(x, y) * page.derotation_matrix
        page.insert_text(pt, text, fontsize=fontsize, fontname="helv", color=color,
                         rotate=page.rotation, overlay=True)

    def add_page_numbers(self):
        n = len(self.model)
        d = dlg.PageNumbersDialog(n, self)
        if not d.exec():
            return
        try:
            pages = [p for g in dlg.parse_ranges(d.pages.text(), n) for p in g]
        except ValueError as e:
            QMessageBox.warning(self, APP_NAME, str(e))
            return
        where = d.pos.currentText().lower()
        fmt = d.fmt.currentText()
        total = len(pages) + d.start.value() - 1
        self.model.checkpoint()
        for k, i in enumerate(pages):
            text = fmt.replace("{n}", str(d.start.value() + k)).replace("{total}", str(total))
            self._place_text(self.model.page(i), text, d.size.value(), rgb(d.color.color), where, d.margin.value())
        self.model.mark_changed(None)

    def add_watermark(self):
        n = len(self.model)
        d = dlg.WatermarkDialog(n, self)
        if not d.exec() or not d.text.text().strip():
            return
        try:
            pages = [p for g in dlg.parse_ranges(d.pages.text(), n) for p in g]
        except ValueError as e:
            QMessageBox.warning(self, APP_NAME, str(e))
            return
        self.model.checkpoint()
        for i in pages:
            self._place_text(self.model.page(i), d.text.text(), d.size.value(), rgb(d.color.color), None, 0,
                             opacity=d.opacity.value() / 100, angle=d.angle.value())
        self.model.mark_changed(None)

    def flatten(self):
        if QMessageBox.question(
                self, APP_NAME,
                "Flatten all annotations and form fields into the page content?\n\n"
                "They will look the same but can no longer be edited. (You can undo this.)") != QMessageBox.Yes:
            return
        self.model.checkpoint()
        self.model.doc.bake(annots=True, widgets=True)
        self.model.mark_changed(None)

    # ============================================================== misc
    def get_signature(self, force=False):
        path = dlg.signature_path()
        if force or not os.path.exists(path):
            d = dlg.SignatureDialog(self)
            if not d.exec():
                return None
            path = d.result_path
        return path

    def focus_find(self):
        self.find_edit.setFocus()
        self.find_edit.selectAll()

    def _find_enter(self):
        shift = QApplication.keyboardModifiers() & Qt.ShiftModifier
        self.find_step(-1 if shift else 1)

    def find_step(self, delta):
        """Next (+1) / previous (-1) match. Runs the search first if the text is new."""
        text = self.find_edit.text()
        if not text or not self.model.is_open:
            self.focus_find()
            return
        key = self._find_key()
        if self.view.search_hits and getattr(self, "_last_find", None) == key:
            self.view.search_step(delta)
        else:
            count = self.view.search(text, self.act_match_case.isChecked(), self.act_whole_words.isChecked())
            self._last_find = key
            self._show_search_results(text)
            if count and delta < 0:
                self.view.search_step(-1)  # Shift+F3 on a fresh search starts from the previous match
            if not count:
                hint = ""
                if ocrmod.looks_scanned(self.model.doc):
                    hint = "  This document looks scanned: use Prepare > Recognize Text (OCR) to make it searchable."
                self.status_msg.setText(f"No matches for “{text}”." + hint)
        self.search_panel.select(self.view.search_index)
        self._update_find_ui()

    def _find_key(self):
        return (self.find_edit.text(), self.act_match_case.isChecked(), self.act_whole_words.isChecked())

    def _search_options_changed(self):
        self.settings.setValue("find_case", self.act_match_case.isChecked())
        self.settings.setValue("find_whole", self.act_whole_words.isChecked())
        if self.find_edit.text() and getattr(self, "_last_find", None) is not None:
            self._last_find = None
            self.find_step(1)  # re-run the current search with the new options
        self._update_find_ui()

    def _show_search_results(self, text):
        opts = [n for n, a in (("match case", self.act_match_case), ("whole words", self.act_whole_words))
                if a.isChecked()]
        v = self.view
        self.search_panel.show_results((text, f" ({', '.join(opts)})" if opts else "", list(v.search_hits),
                                        list(v.search_context)))
        if v.search_hits and self.dock.isVisible():
            self.side.setCurrentWidget(self.search_panel)

    def _find_text_changed(self, text):
        if not text:
            self.view.search("")
            self._last_find = None
            self.search_panel.clear()
        self._update_find_ui()

    def _update_find_ui(self):
        """Match counter and the enabled state of Next/Previous."""
        text = self.find_edit.text()
        current = text and getattr(self, "_last_find", None) == self._find_key()
        n = len(self.view.search_hits) if current else 0
        if current:
            self.find_label.setText(f"  {self.view.search_index + 1} of {n}  " if n else "  No matches  ")
        else:
            self.find_label.setText("  ")
        can_step = bool(text) and self.model.is_open and (not current or n > 0)
        self.act_find_next.setEnabled(can_step)
        self.act_find_prev.setEnabled(can_step)

    # ============================================================== updates
    def check_for_updates(self, manual=True):
        self._manual_update_check = manual
        if manual:
            self.status_msg.setText("Checking for updates...")
        self.updater.check()

    UPDATE_REMIND_GAP = 12 * 3600  # automatic "update available" window: once per version every 12 hours

    def _auto_update_check(self):
        """Runs at every start-up and every few hours while open. Requests are conditional (ETag), so
        repeated checks don't use up GitHub's allowance for anonymous requests."""
        if not self.settings.value("auto_update", True, bool):
            return
        self.check_for_updates(manual=False)

    def _update_check_succeeded(self):
        self.settings.setValue("last_update_check", time.time())  # failed checks don't count

    def _update_found(self, info):
        self._update_check_succeeded()
        session.log(f"Update check: {info.version} available ({'manual' if self._manual_update_check else 'automatic'})")
        self.status_msg.setText(f"{APP_NAME} {info.version} is available. Use Help > Check for Updates to install it.")
        if not self._manual_update_check:
            if self.settings.value("skip_version", "") == info.version:
                return
            # don't pop the window up on every start after "Remind Me Later"
            last_v = self.settings.value("reminded_version", "")
            last_t = float(self.settings.value("reminded_at", 0) or 0)
            if last_v == info.version and time.time() - last_t < self.UPDATE_REMIND_GAP:
                return
            self.settings.setValue("reminded_version", info.version)
            self.settings.setValue("reminded_at", time.time())
        d = dlg.UpdateDialog(info, current_version(), can_install=install_root() is not None, parent=self)
        d.exec()
        if d.choice == "skip":
            self.settings.setValue("skip_version", info.version)
        elif d.choice == "install":
            self._start_update_download(info)
        elif d.choice == "page" and info.page_url:
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            QDesktopServices.openUrl(QUrl(info.page_url))

    def _update_none(self, latest):
        self._update_check_succeeded()
        session.log(f"Update check: up to date ({current_version()})")
        self.status_msg.setText(f"{APP_NAME} is up to date.")
        if self._manual_update_check:
            QMessageBox.information(self, APP_NAME, f"You're up to date.\n\n{APP_NAME} {current_version()} "
                                                    f"is the latest version.")

    def _update_failed(self, msg):
        session.log(f"Update check failed: {msg}")
        self.status_msg.setText("Couldn't check for updates.")
        if self._manual_update_check:
            QMessageBox.warning(self, APP_NAME, f"Couldn't check for updates.\n\n{msg}")

    def _start_update_download(self, info):
        from PySide6.QtWidgets import QProgressDialog
        self._update_info = info
        pd = QProgressDialog(f"Downloading {APP_NAME} {info.version}...", "Cancel", 0, 1000, self)
        pd.setWindowTitle(APP_NAME)
        pd.setWindowModality(Qt.WindowModal)
        pd.setMinimumDuration(0)
        pd.setAutoClose(False)
        pd.setAutoReset(False)
        pd.canceled.connect(self.updater.cancel)
        pd.setValue(0)
        self._update_progress_dlg = pd
        self.updater.download(info)

    def _update_progress(self, done, total):
        pd = getattr(self, "_update_progress_dlg", None)
        if pd is not None and total:
            pd.setValue(int(done * 1000 / total))
            pd.setLabelText(f"Downloading {APP_NAME} {self._update_info.version}...  "
                            f"{done / 1048576:.1f} of {total / 1048576:.1f} MB")

    def _close_update_progress(self):
        pd = getattr(self, "_update_progress_dlg", None)
        if pd is not None:
            pd.canceled.disconnect()
            pd.close()
            pd.deleteLater()
        self._update_progress_dlg = None

    def _update_download_failed(self, msg):
        self._close_update_progress()
        if msg:
            QMessageBox.warning(self, APP_NAME, f"The update couldn't be downloaded.\n\n{msg}")

    def _update_downloaded(self, result):
        self._close_update_progress()
        # save (or deliberately discard) unsaved work before Folio closes for the update
        for tab in list(self.tab_list):
            if tab.model.dirty:
                self.switch_to(tab)
                if not self.maybe_save():
                    QMessageBox.information(self, APP_NAME, "Update postponed. Use Help > Check for Updates "
                                                            "when you're ready.")
                    return
        kind, path, sha, version = result
        try:
            if kind == "package":
                launch_app_update(path, sha, install_root(), version)
            else:
                launch_installer(path, install_root())
        except Exception as e:
            QMessageBox.critical(self, APP_NAME, f"Couldn't start the update:\n\n{e}")
            return
        self._updating = True
        self.close()

    def show_shortcuts(self):
        lines = [
            "Ctrl+O  Open      Ctrl+S  Save      Ctrl+P  Print      Ctrl+W  Close tab",
            "Ctrl+Tab / Ctrl+Shift+Tab  Next / previous tab      Ctrl+Shift+W  Close all tabs",
            "Middle-click a tab to close it; right-click a tab for Close Other Tabs / Close All Tabs",
            "Ctrl+Z  Undo      Ctrl+Y  Redo      Ctrl+F  Find",
            "F3 / Enter  Next match      Shift+F3 / Shift+Enter  Previous match",
            "Ctrl + mouse wheel / Ctrl+= / Ctrl+-  Zoom      Ctrl+2  Fit width      Ctrl+0  Fit page",
            "PageUp / PageDown  Previous / next page",
            "V Select   H Hand   T Add Text   E Edit Text   U Highlight   N Note   D Draw   S Sign",
            "Delete  Remove selected annotation      Esc  Back to Select tool",
            "Double-click a text box or note to edit it. Right-click for more options.",
            "Drag page thumbnails to reorder pages.",
        ]
        QMessageBox.information(self, "Keyboard Shortcuts", "\n\n".join(lines))

    def about(self):
        QMessageBox.about(self, f"About {APP_NAME}",
                          f"<b>{APP_NAME}</b> {APP_VERSION}<br>A lightweight PDF reader and editor.<br><br>"
                          f"PDF engine: PyMuPDF {fitz.VersionBind}<br>UI: Qt for Python")

    # ============================================================== events
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if not paths:
            return
        if not self.model.is_open:
            for p in paths:
                self.open_path(p)
            return
        m = QMenu(self)
        a_open = m.addAction(f"Open in new tab{'s' if len(paths) > 1 else ''}")
        a_ins = m.addAction(f"Insert {len(paths)} file(s) after page {self.view.current_page() + 1}")
        chosen = m.exec(self.mapToGlobal(e.position().toPoint()))
        if chosen is a_open:
            for p in paths:
                self.open_path(p)
        elif chosen is a_ins:
            self.insert_from_file(paths)

    def _ask_close_scope(self):
        """Window close with several tabs open: 'all', 'current' or 'cancel'."""
        if self.settings.value("close_all_without_asking", False, bool):
            return "all"
        box = QMessageBox(self)
        box.setWindowTitle(APP_NAME)
        box.setIcon(QMessageBox.Question)
        box.setText(f"You have {len(self.tab_list)} tabs open.")
        box.setInformativeText("Close all tabs, or just the current one?")
        b_all = box.addButton("Close All Tabs", QMessageBox.AcceptRole)
        b_cur = box.addButton("Close Current Tab", QMessageBox.ActionRole)
        box.addButton(QMessageBox.Cancel)
        box.setDefaultButton(b_all)
        again = QCheckBox("Don't ask again (always close all tabs)")
        box.setCheckBox(again)
        box.exec()
        clicked = box.clickedButton()
        if clicked is b_all:
            if again.isChecked():
                self.settings.setValue("close_all_without_asking", True)
            return "all"
        if clicked is b_cur:
            return "current"
        return "cancel"

    def close_all_tabs(self, except_tab=None):
        """Close every tab (asking to save each unsaved one). Returns False if cancelled."""
        for tab in list(self.tab_list):
            if tab is not except_tab and not self.close_tab(tab):
                return False
        if except_tab is not None:
            self.switch_to(except_tab)
        return True

    def _tab_menu(self, pos):
        tab = self._tab_at(self.tabs.tabBar().tabAt(pos))
        if tab is None:
            return
        m = QMenu(self)
        m.addAction("Close", lambda: self.close_tab(tab))
        a = m.addAction("Close Other Tabs", lambda: self.close_all_tabs(except_tab=tab))
        a.setEnabled(len(self.tab_list) > 1)
        m.addAction("Close All Tabs", self.close_all_tabs)
        m.exec(self.tabs.tabBar().mapToGlobal(pos))

    def closeEvent(self, e):
        if self._updating:  # work was already saved before the update started
            self._closing_cleanly()
            e.accept()
            return
        if len(self.tab_list) > 1:
            scope = self._ask_close_scope()
            if scope == "cancel":
                e.ignore()
                return
            if scope == "current":
                self.close_tab()
                e.ignore()  # keep the window open with the remaining tabs
                return
        for tab in list(self.tab_list):
            if tab.model.dirty:
                self.switch_to(tab)
                if not self.maybe_save():
                    e.ignore()
                    return
        self._closing_cleanly()
        e.accept()

    def _closing_cleanly(self):
        for tab in self.tab_list:
            self._remember_position(tab)
            self.recovery.drop(tab.key)
        self._save_session()
        self.settings.setValue("geometry", self.saveGeometry())

    # ================================================== remembering your place
    def _positions(self):
        try:
            data = json.loads(self.settings.value("positions", "{}") or "{}")
            return data if isinstance(data, dict) else {}
        except ValueError:
            return {}

    @staticmethod
    def _path_key(path):
        return os.path.normcase(os.path.abspath(path))

    def _remember_position(self, tab):
        m, v = tab.model, tab.view
        if not m.is_open or not m.path or not v.widgets:
            return
        i = v.current_page()
        w = v.widgets[i]
        frac = (v.verticalScrollBar().value() - w.y()) / max(1, w.height())
        pos = self._positions()
        key = self._path_key(m.path)
        pos.pop(key, None)
        pos[key] = {"page": i, "zoom": round(v.zoom, 4), "frac": round(max(-0.5, min(1.0, frac)), 4)}
        while len(pos) > 300:
            pos.pop(next(iter(pos)))
        self.settings.setValue("positions", json.dumps(pos))

    def _restore_position(self, tab):
        if tab not in self.tab_list or not tab.model.is_open:
            return
        v = tab.view
        pos = self._positions().get(self._path_key(tab.model.path)) if tab.model.path else None
        if not pos or not isinstance(pos, dict) or not (0 <= int(pos.get("page", -1)) < len(tab.model)):
            v.fit_width()
            return
        v.set_zoom(float(pos.get("zoom", 1.0)))
        page = int(pos["page"])
        v.go_to_page(page)
        w = v.widgets[page]
        v.verticalScrollBar().setValue(int(w.y() + float(pos.get("frac", 0)) * w.height()))
        v._on_scroll()

    def _save_session(self):
        files = [t.model.path for t in self.tab_list if t.model.path and os.path.exists(t.model.path)]
        current = self.current_tab.model.path if self.current_tab is not self._empty else None
        self.settings.setValue("session", json.dumps({"files": files, "current": current}))

    def restore_session(self):
        """Reopen the tabs that were open when Folio last closed."""
        if not self.settings.value("restore_session", True, bool):
            return False
        try:
            data = json.loads(self.settings.value("session", "{}") or "{}")
        except ValueError:
            return False
        files = [f for f in data.get("files", []) if isinstance(f, str) and os.path.exists(f)]
        for f in files:
            self.open_path(f)
        cur = data.get("current")
        if cur and self.find_tab(cur):
            self.switch_to(self.find_tab(cur))
        return bool(files)

    # ======================================================== crash safety
    def autosave(self):
        """Keep a recovery copy of every document with unsaved changes."""
        for t in self.tab_list:
            m = t.model
            if not m.is_open:
                continue
            if m.dirty and not m.password:  # password-protected files are never written unencrypted
                if t.rev_saved != m.revision:
                    try:
                        self.recovery.save(t.key, m.doc.tobytes(), {"path": m.path or "", "title": m.title})
                        t.rev_saved = m.revision
                    except Exception as ex:
                        session.log(f"Couldn't write recovery copy for {m.title}: {ex}")
            elif t.rev_saved is not None:
                self.recovery.drop(t.key)
                t.rev_saved = None

    def startup(self, paths=(), crashed=False):
        """After the window appears: offer recovered work, then open files or the last session."""
        items = self.recovery.pending()
        if crashed:
            session.log("The previous session ended unexpectedly.")
        restored = self.offer_recovery(items, crashed) if items else []
        if not items and crashed:
            self.status_msg.setText("Folio closed unexpectedly last time. Details are in the log "
                                    "(Help > Open Log Folder).")
        if paths:
            for p in paths:
                self.open_path(p)
        else:
            self.restore_session()
        if restored:  # recovered work stays in front
            self.switch_to(restored[0])

    def offer_recovery(self, items, crashed=True):
        """Ask which recovered documents to restore; returns the restored tabs."""
        d = dlg.RecoveryDialog(items, crashed, self)
        d.exec()
        restored = []
        for item in items:
            if item["key"] in d.restore_keys:
                try:
                    with open(item["file"], "rb") as f:
                        data = f.read()
                    doc = fitz.open(stream=data, filetype="pdf")
                except Exception as ex:
                    QMessageBox.warning(self, APP_NAME, f"Couldn't restore {item.get('title', '')}:\n{ex}")
                    continue
                tab = self.new_tab()
                tab.key = item["key"]
                tab.recovered = True
                path = item.get("path") or None
                tab.model.set_doc(doc, path, dirty=True)
                tab.rev_saved = tab.model.revision  # the recovery copy already holds this state
                self._on_tab_model_changed(tab, set())
                restored.append(tab)
                QTimer.singleShot(0, lambda t=tab: self._restore_position(t))
            else:
                self.recovery.drop(item["key"])
        return restored

    def _show_error(self, text):
        if time.time() - self._last_error_box < 10:  # don't flood the screen if errors repeat
            return
        self._last_error_box = time.time()
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle(APP_NAME)
        box.setText("Something went wrong, but Folio kept running and your documents are still open.")
        box.setInformativeText("If something looks off, save your work. Details were written to the log.")
        box.setDetailedText(text[-4000:])
        logs = box.addButton("Open Log Folder", QMessageBox.ActionRole)
        box.addButton(QMessageBox.Ok)
        box.exec()
        if box.clickedButton() is logs:
            self.open_log_folder()

    def open_log_folder(self):
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl.fromLocalFile(session.log_dir()))

    def showEvent(self, e):
        super().showEvent(e)
        self._fill_recent_menu()


def make_app(argv):
    app = QApplication(argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_NAME)
    app.setStyle("Fusion")
    theme.apply(app, app_settings().value("theme", "system"))
    f = app.font()
    f.setFamily("Segoe UI")
    f.setPointSizeF(9.5)
    app.setFont(f)
    app.setWindowIcon(app_icon())
    return app


def _server_name():
    import getpass
    # FOLIO_INSTANCE lets tests use their own channel so they never talk to a real running Folio
    return os.environ.get("FOLIO_INSTANCE") or f"Folio-{getpass.getuser()}"


def send_to_running_instance(paths):
    """If Folio is already running, hand it the files and return True."""
    from PySide6.QtNetwork import QLocalSocket
    sock = QLocalSocket()
    sock.connectToServer(_server_name())
    if not sock.waitForConnected(400):
        return False
    if sys.platform == "win32":
        try:  # let the running window come to the front (we hold the user's foreground rights)
            import ctypes
            ctypes.windll.user32.AllowSetForegroundWindow(-1)
        except Exception:
            pass
    sock.write(("\n".join(paths) + "\n\x00").encode("utf-8"))
    sock.flush()
    sock.waitForBytesWritten(1000)
    sock.disconnectFromServer()
    return True


def start_instance_server(win):
    """Listen for other Folio launches and open their files as tabs here."""
    from PySide6.QtNetwork import QLocalServer
    QLocalServer.removeServer(_server_name())  # clear a stale name left by a crash
    server = QLocalServer(win)
    if not server.listen(_server_name()):
        return None

    def on_conn():
        conn = server.nextPendingConnection()
        buf = bytearray()

        def read():
            buf.extend(bytes(conn.readAll()))
            if buf.endswith(b"\x00"):
                paths = [p for p in buf[:-1].decode("utf-8").split("\n") if p.strip()]
                conn.disconnectFromServer()
                win.bring_to_front()
                for p in paths:
                    win.open_path(p)

        conn.readyRead.connect(read)

    server.newConnection.connect(on_conn)
    return server


def main():
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Folio.PDF.1")
        except Exception:
            pass
    app = make_app(sys.argv)
    paths = [os.path.abspath(a) for a in sys.argv[1:] if not a.startswith("-")]
    if "--new-window" not in sys.argv and send_to_running_instance(paths):
        return 0
    guard = session.CrashGuard()
    crashed = guard.previous_crashed()
    guard.start()
    session.log(f"{APP_NAME} {APP_VERSION} started")
    win = MainWindow()
    session.install_error_logging(lambda text: win.error_reported.emit(text))
    win._instance_server = start_instance_server(win)
    win.show()
    QTimer.singleShot(0, lambda: win.startup(paths, crashed))
    code = app.exec()
    guard.stop()
    session.log(f"{APP_NAME} closed normally")
    return code
