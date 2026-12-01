"""Document model: wraps a PyMuPDF document with undo/redo snapshots."""
import os

import pymupdf as fitz
from PySide6.QtCore import QObject, Signal

MAX_UNDO = 50
MAX_UNDO_BYTES = 500 * 1024 * 1024


class Document(QObject):
    # pages: None = everything changed (structure), set() = only state (dirty/saved), {i,...} = those pages
    changed = Signal(object)

    def __init__(self):
        super().__init__()
        self.doc = None
        self.path = None
        self.password = None
        self.dirty = False
        self.revision = 0  # bumped on every change; used to decide when to refresh recovery copies
        self._undo = []
        self._redo = []

    # ---- basics -------------------------------------------------------
    @property
    def is_open(self):
        return self.doc is not None

    def __len__(self):
        return len(self.doc) if self.doc else 0

    def page(self, i):
        return self.doc[i]

    @property
    def title(self):
        if self.path:
            return os.path.basename(self.path)
        return "Untitled.pdf"

    # ---- open / close -------------------------------------------------
    @staticmethod
    def probe(path):
        """Return a fitz doc opened from memory (so the file is never locked)."""
        with open(path, "rb") as f:
            data = f.read()
        ext = os.path.splitext(path)[1].lower()
        if ext == ".pdf":
            return fitz.open(stream=data, filetype="pdf")
        # images / xps / epub etc: convert to PDF
        src = fitz.open(stream=data, filetype=ext.lstrip(".") or None)
        pdf_bytes = src.convert_to_pdf()
        src.close()
        return fitz.open(stream=pdf_bytes, filetype="pdf")

    def set_doc(self, doc, path, password=None, dirty=False):
        if self.doc is not None:
            self.doc.close()
        self.doc = doc
        self.path = path
        self.password = password
        self.dirty = dirty
        self.revision += 1
        self._undo.clear()
        self._redo.clear()
        self.changed.emit(None)

    def close(self):
        if self.doc is not None:
            self.doc.close()
        self.doc = None
        self.path = None
        self.dirty = False
        self._undo.clear()
        self._redo.clear()
        self.changed.emit(None)

    # ---- undo / redo --------------------------------------------------
    def _snapshot(self):
        return self.doc.tobytes()

    def _restore(self, data):
        doc = fitz.open(stream=data, filetype="pdf")
        if doc.needs_pass and self.password:
            doc.authenticate(self.password)
        self.doc.close()
        self.doc = doc

    def checkpoint(self):
        """Call before every modification."""
        self._undo.append(self._snapshot())
        while len(self._undo) > MAX_UNDO or (
            len(self._undo) > 1 and sum(len(b) for b in self._undo) > MAX_UNDO_BYTES
        ):
            self._undo.pop(0)
        self._redo.clear()

    def discard_checkpoint(self):
        """Drop the last checkpoint when an operation turned out to be a no-op."""
        if self._undo:
            self._undo.pop()

    def can_undo(self):
        return bool(self._undo)

    def can_redo(self):
        return bool(self._redo)

    def undo(self):
        if not self._undo:
            return
        self._redo.append(self._snapshot())
        self._restore(self._undo.pop())
        self.dirty = True
        self.revision += 1
        self.changed.emit(None)

    def redo(self):
        if not self._redo:
            return
        self._undo.append(self._snapshot())
        self._restore(self._redo.pop())
        self.dirty = True
        self.revision += 1
        self.changed.emit(None)

    def mark_changed(self, pages=None):
        self.dirty = True
        self.revision += 1
        self.changed.emit(pages)

    # ---- save ---------------------------------------------------------
    def _trim_fonts(self):
        """Paragraph edits may embed whole fonts; shrink them to the characters actually used."""
        if getattr(self, "fonts_added", False):
            try:
                self.doc.subset_fonts()
            except Exception:
                pass
            self.fonts_added = False

    def save(self, path=None, **opts):
        path = path or self.path
        self._trim_fonts()
        kw = dict(garbage=3, deflate=True)
        kw.update(opts)
        tmp = path + ".folio-tmp"
        try:
            self.doc.save(tmp, **kw)
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
        self.path = path
        self.dirty = False
        self.changed.emit(set())

    def save_copy(self, path, **opts):
        """Save without changing the current file path / dirty state."""
        self._trim_fonts()
        kw = dict(garbage=3, deflate=True)
        kw.update(opts)
        self.doc.save(path, **kw)
