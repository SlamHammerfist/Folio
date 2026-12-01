"""Bookmarks (the PDF outline / table of contents): browse, jump, add, rename, delete, reorder."""
import pymupdf as fitz
from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView, QHBoxLayout, QInputDialog, QLabel, QMenu, QToolButton, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
)

from . import theme
from .icons import icon

PAGE = Qt.UserRole
DEST = Qt.UserRole + 1


class _Tree(QTreeWidget):
    def __init__(self, on_moved):
        super().__init__()
        self.on_moved = on_moved

    def dropEvent(self, e):
        super().dropEvent(e)
        QTimer.singleShot(0, self.on_moved)


class BookmarkPanel(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self._loading = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        bar = QHBoxLayout()
        bar.setContentsMargins(6, 4, 6, 4)
        self.buttons = {}
        for key, ic, tip, fn in (("add", "add", "Add a bookmark for the current page", self.add_bookmark),
                                 ("rename", "edit_text", "Rename the selected bookmark", self.rename_selected),
                                 ("delete", "delete", "Delete the selected bookmark", self.delete_selected)):
            b = QToolButton()
            b.setAutoRaise(True)
            b.setIconSize(QSize(18, 18))
            b.setToolTip(tip)
            b.setProperty("icon_name", ic)
            b.clicked.connect(fn)
            bar.addWidget(b)
            self.buttons[key] = b
        bar.addStretch()
        lay.addLayout(bar)
        self.tree = _Tree(self._apply_tree)
        self.tree.setHeaderHidden(True)
        self.tree.setDragDropMode(QAbstractItemView.InternalMove)
        self.tree.setDefaultDropAction(Qt.MoveAction)
        self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tree.setExpandsOnDoubleClick(False)
        self.tree.itemClicked.connect(self._jump)
        self.tree.itemActivated.connect(self._jump)
        self.tree.itemDoubleClicked.connect(lambda it, _c: self.rename(it))
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        self.tree.itemSelectionChanged.connect(self._update_buttons)
        lay.addWidget(self.tree, 1)
        self.empty = QLabel("This document has no bookmarks.\nClick + to bookmark the current page.")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        lay.addWidget(self.empty, 1)
        self.restyle()
        self.load()

    # ------------------------------------------------------------------ model
    @property
    def model(self):
        return self.win.model

    def restyle(self):
        t = theme.current
        self.tree.setStyleSheet(f"QTreeWidget {{ background:{t['panel']}; border:none; color:{t['text']}; }}"
                                f"QTreeWidget::item {{ padding:3px 2px; }}"
                                f"QTreeWidget::item:selected {{ background:{t['thumb_sel']}; color:{t['text']}; }}")
        self.empty.setStyleSheet(f"color:{t['muted']}; padding:16px;")
        self.setStyleSheet(f"BookmarkPanel {{ background:{t['panel']}; }}")
        for b in self.buttons.values():
            b.setIcon(icon(b.property("icon_name")))

    def load(self):
        """Rebuild the tree from the current document's outline."""
        self._loading = True
        self.tree.clear()
        toc = []
        if self.model.is_open:
            try:
                toc = self.model.doc.get_toc(simple=False)
            except Exception:
                toc = []
        stack = [(0, self.tree.invisibleRootItem())]
        expand = []
        for entry in toc:
            level, title, page = entry[0], entry[1], entry[2]
            dest = entry[3] if len(entry) > 3 else {}
            while stack and stack[-1][0] >= level:
                stack.pop()
            parent = stack[-1][1] if stack else self.tree.invisibleRootItem()
            it = self._item(title, page - 1, dest)
            parent.addChild(it)
            if not (isinstance(dest, dict) and dest.get("collapse", False)):
                expand.append(it)
            stack.append((level, it))
        for it in expand:  # after the children exist (Qt ignores expanding an empty item)
            it.setExpanded(True)
        has = bool(toc)
        self.tree.setVisible(has)
        self.empty.setVisible(not has)
        self._loading = False
        self._update_buttons()
        self.sync(self.win.view.current_page() if self.model.is_open else 0)

    def _item(self, title, page0, dest=None):
        it = QTreeWidgetItem([title])
        it.setData(0, PAGE, page0)
        it.setData(0, DEST, dest if isinstance(dest, dict) else {})
        it.setToolTip(0, f"{title}  (page {page0 + 1})" if page0 >= 0 else title)
        it.setFlags(it.flags() | Qt.ItemIsDragEnabled | Qt.ItemIsDropEnabled)
        return it

    def _update_buttons(self):
        open_ = self.model.is_open
        sel = bool(self.tree.selectedItems())
        self.buttons["add"].setEnabled(open_)
        self.buttons["rename"].setEnabled(open_ and sel)
        self.buttons["delete"].setEnabled(open_ and sel)

    def _walk(self, parent=None, depth=1):
        parent = parent or self.tree.invisibleRootItem()
        for k in range(parent.childCount()):
            it = parent.child(k)
            yield it, depth
            yield from self._walk(it, depth + 1)

    def toc_from_tree(self):
        toc = []
        for it, depth in self._walk():
            page0 = it.data(0, PAGE)
            dest = dict(it.data(0, DEST) or {})
            dest["collapse"] = not it.isExpanded() and it.childCount() > 0
            entry = [depth, it.text(0), (page0 + 1) if page0 is not None and page0 >= 0 else -1]
            if dest.get("kind") is not None or "to" in dest:
                entry.append(dest)
            toc.append(entry)
        return toc

    def _apply_tree(self):
        """Write the tree back into the PDF (undoable)."""
        if self._loading or not self.model.is_open:
            return
        self.model.checkpoint()
        doc = self.model.doc
        doc.set_toc(self.toc_from_tree(), collapse=0)
        # set_toc ignores per-entry open/closed state; write it into each outline item's /Count sign
        try:
            for (it, _d), xref in zip(list(self._walk()), doc.get_outline_xrefs()):
                if it.childCount():
                    kind, val = doc.xref_get_key(xref, "Count")
                    if kind == "int":
                        n = abs(int(val))
                        doc.xref_set_key(xref, "Count", str(n if it.isExpanded() else -n))
        except Exception:
            pass
        self.model.mark_changed(set())
        has = self.tree.topLevelItemCount() > 0
        self.tree.setVisible(has)
        self.empty.setVisible(not has)
        self._update_buttons()

    # ---------------------------------------------------------------- actions
    def _jump(self, it, _col=0):
        page0 = it.data(0, PAGE)
        if page0 is None or page0 < 0 or not self.model.is_open:
            return
        view = self.win.view
        view.go_to_page(page0)
        dest = it.data(0, DEST) or {}
        to = dest.get("to")
        if isinstance(to, fitz.Point) and to.y > 1 and page0 < len(view.widgets):
            y = view.point_to_widget(page0, to).y()
            w = view.widgets[page0]
            view.verticalScrollBar().setValue(int(w.y() + y - 20))
        view.setFocus()

    def _default_title(self, page0):
        try:
            for line in self.model.doc[page0].get_text("text").splitlines():
                line = " ".join(line.split())
                if len(line) >= 3:
                    return line[:80]
        except Exception:
            pass
        return f"Page {page0 + 1}"

    def add_bookmark(self):
        if not self.model.is_open:
            return
        page0 = self.win.view.current_page()
        title, ok = QInputDialog.getText(self, "Add Bookmark", f"Bookmark for page {page0 + 1}:",
                                         text=self._default_title(page0))
        if not ok or not title.strip():
            return
        it = self._item(title.strip(), page0, {"kind": fitz.LINK_GOTO, "page": page0, "to": fitz.Point(0, 0)})
        # keep bookmarks in page order at the top level
        root = self.tree.invisibleRootItem()
        pos = root.childCount()
        for k in range(root.childCount()):
            p = root.child(k).data(0, PAGE)
            if p is not None and p > page0:
                pos = k
                break
        root.insertChild(pos, it)
        self.tree.setCurrentItem(it)
        self._apply_tree()

    def rename(self, it):
        title, ok = QInputDialog.getText(self, "Rename Bookmark", "Name:", text=it.text(0))
        if ok and title.strip() and title.strip() != it.text(0):
            it.setText(0, title.strip())
            self._apply_tree()

    def rename_selected(self):
        items = self.tree.selectedItems()
        if items:
            self.rename(items[0])

    def delete_selected(self):
        items = self.tree.selectedItems()
        if not items:
            return
        it = items[0]
        parent = it.parent() or self.tree.invisibleRootItem()
        # children move up a level instead of disappearing
        idx = parent.indexOfChild(it)
        kids = it.takeChildren()
        parent.removeChild(it)
        for k, kid in enumerate(kids):
            parent.insertChild(idx + k, kid)
        self._apply_tree()

    def _menu(self, pos):
        it = self.tree.itemAt(pos)
        m = QMenu(self)
        m.addAction(icon("add"), "Add Bookmark for Current Page", self.add_bookmark)
        if it:
            self.tree.setCurrentItem(it)
            m.addAction("Go to Bookmark", lambda: self._jump(it))
            m.addAction(icon("edit_text"), "Rename...", lambda: self.rename(it))
            m.addAction(icon("delete"), "Delete", self.delete_selected)
        m.exec(self.tree.viewport().mapToGlobal(pos))

    def sync(self, page0):
        """Select the bookmark for the section that contains page0."""
        best = None
        for it, _d in self._walk():
            p = it.data(0, PAGE)
            if p is not None and 0 <= p <= page0:
                best = it
        if best is not None and not self.tree.hasFocus():
            self.tree.blockSignals(True)
            self.tree.setCurrentItem(best)
            self.tree.blockSignals(False)
            self._update_buttons()
