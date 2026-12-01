"""Dialogs for the Prepare / Pages / File features."""
import os

from PySide6.QtCore import QPointF, QStandardPaths, Qt

from . import theme
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractItemView, QListWidgetItem, QButtonGroup, QCheckBox, QColorDialog, QComboBox, QDialog,
    QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout,
    QLabel, QLineEdit, QListWidget, QMessageBox, QPushButton, QRadioButton, QSpinBox,
    QTabWidget, QVBoxLayout, QWidget,
)

PDF_FILTER = "PDF files (*.pdf)"
OPENABLE_FILTER = "PDFs and images (*.pdf *.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff *.xps *.epub)"


def parse_ranges(text, count):
    """'1-3, 5, 8-' -> list of lists of 0-based page indexes. Raises ValueError."""
    groups = []
    for part in text.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            a = int(a) if a.strip() else 1
            b = int(b) if b.strip() else count
        else:
            a = b = int(part)
        if not (1 <= a <= count and 1 <= b <= count):
            raise ValueError(f"Page range '{part}' is outside 1-{count}")
        step = 1 if b >= a else -1
        groups.append([p - 1 for p in range(a, b + step, step)])
    if not groups:
        raise ValueError("No pages given")
    return groups


def data_dir():
    d = QStandardPaths.writableLocation(QStandardPaths.AppDataLocation)
    os.makedirs(d, exist_ok=True)
    return d


def signature_path():
    return os.path.join(data_dir(), "signature.png")


class ColorButton(QPushButton):
    def __init__(self, color, parent=None):
        super().__init__(parent)
        self.color = QColor(color)
        self.setFixedWidth(60)
        self.clicked.connect(self._pick)
        self._paint()

    def _paint(self):
        self.setStyleSheet(f"background:{self.color.name()}; border:1px solid #9ca3af; min-height:20px;")

    def _pick(self):
        c = QColorDialog.getColor(self.color, self)
        if c.isValid():
            self.color = c
            self._paint()


# --------------------------------------------------------------------- signature
class SignaturePad(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumSize(520, 180)
        self.strokes = []
        self.setCursor(Qt.CrossCursor)

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), Qt.white)
        p.setPen(QPen(QColor("#d1d5db"), 1, Qt.DashLine))
        y = self.height() * 0.75
        p.drawLine(20, int(y), self.width() - 20, int(y))
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor("#111827"), 2.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        for s in self.strokes:
            if len(s) > 1:
                path = QPainterPath(s[0])
                for q in s[1:]:
                    path.lineTo(q)
                p.drawPath(path)
        p.end()

    def mousePressEvent(self, e):
        self.strokes.append([e.position()])
        self.update()

    def mouseMoveEvent(self, e):
        if self.strokes and e.buttons() & Qt.LeftButton:
            self.strokes[-1].append(e.position())
            self.update()

    def clear(self):
        self.strokes = []
        self.update()

    def to_image(self):
        pts = [q for s in self.strokes for q in s]
        if not pts:
            return None
        x0 = min(q.x() for q in pts) - 6
        y0 = min(q.y() for q in pts) - 6
        x1 = max(q.x() for q in pts) + 6
        y1 = max(q.y() for q in pts) + 6
        scale = 3
        img = QImage(int((x1 - x0) * scale), int((y1 - y0) * scale), QImage.Format_ARGB32)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(scale, scale)
        p.translate(-x0, -y0)
        p.setPen(QPen(QColor("#0b1f4d"), 2.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        for s in self.strokes:
            if len(s) > 1:
                path = QPainterPath(s[0])
                for q in s[1:]:
                    path.lineTo(q)
                p.drawPath(path)
        p.end()
        return img


class SignatureDialog(QDialog):
    """Create a signature by drawing, typing or loading an image. Saved for reuse."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Create Signature")
        lay = QVBoxLayout(self)
        self.tabs = QTabWidget()
        # draw
        draw = QWidget()
        dl = QVBoxLayout(draw)
        dl.addWidget(QLabel("Sign with your mouse, pen or finger:"))
        self.pad = SignaturePad()
        dl.addWidget(self.pad)
        clr = QPushButton("Clear")
        clr.clicked.connect(self.pad.clear)
        dl.addWidget(clr, 0, Qt.AlignLeft)
        self.tabs.addTab(draw, "Draw")
        # type
        typ = QWidget()
        tl = QVBoxLayout(typ)
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("Type your name")
        self.font_box = QComboBox()
        for fam in ("Segoe Script", "Ink Free", "Lucida Handwriting", "Brush Script MT", "Segoe Print"):
            self.font_box.addItem(fam)
        self.preview = QLabel()
        self.preview.setMinimumHeight(90)
        self.preview.setStyleSheet("background:white; border:1px solid #d1d5db;")
        self.preview.setAlignment(Qt.AlignCenter)
        self.name_edit.textChanged.connect(self._update_preview)
        self.font_box.currentIndexChanged.connect(self._update_preview)
        tl.addWidget(self.name_edit)
        tl.addWidget(self.font_box)
        tl.addWidget(self.preview)
        self.tabs.addTab(typ, "Type")
        # image
        imgw = QWidget()
        il = QVBoxLayout(imgw)
        self.img_path = QLineEdit()
        b = QPushButton("Browse...")
        b.clicked.connect(self._browse)
        row = QHBoxLayout()
        row.addWidget(self.img_path)
        row.addWidget(b)
        il.addWidget(QLabel("Use a scanned signature image (PNG with transparency works best):"))
        il.addLayout(row)
        il.addStretch()
        self.tabs.addTab(imgw, "Image")
        lay.addWidget(self.tabs)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._save)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.result_path = None

    def _typed_image(self):
        name = self.name_edit.text().strip()
        if not name:
            return None
        f = QFont(self.font_box.currentText())
        f.setPixelSize(120)
        from PySide6.QtGui import QFontMetrics
        fm = QFontMetrics(f)
        w = fm.horizontalAdvance(name) + 40
        h = fm.height() + 20
        img = QImage(w, h, QImage.Format_ARGB32)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        p.setFont(f)
        p.setPen(QColor("#0b1f4d"))
        p.drawText(img.rect(), Qt.AlignCenter, name)
        p.end()
        return img

    def _update_preview(self):
        from PySide6.QtGui import QPixmap
        img = self._typed_image()
        if img is None:
            self.preview.clear()
        else:
            self.preview.setPixmap(QPixmap.fromImage(img).scaledToHeight(70, Qt.SmoothTransformation))

    def _browse(self):
        p, _ = QFileDialog.getOpenFileName(self, "Signature image", "", "Images (*.png *.jpg *.jpeg *.bmp)")
        if p:
            self.img_path.setText(p)

    def _save(self):
        tab = self.tabs.currentIndex()
        if tab == 0:
            img = self.pad.to_image()
        elif tab == 1:
            img = self._typed_image()
        else:
            img = QImage(self.img_path.text()) if self.img_path.text() else None
            if img is not None and img.isNull():
                img = None
        if img is None:
            QMessageBox.information(self, "Signature", "Please create a signature first.")
            return
        path = signature_path()
        img.save(path, "PNG")
        self.result_path = path
        self.accept()


# ----------------------------------------------------------------- combine files
class CombineDialog(QDialog):
    def __init__(self, parent=None, initial=None, title="Combine Files"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(560, 420)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Files are combined top to bottom. Drag to reorder. Images become pages."))
        self.list = QListWidget()
        self.list.setDragDropMode(QAbstractItemView.InternalMove)
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        for p in initial or []:
            self.list.addItem(p)
        lay.addWidget(self.list)
        row = QHBoxLayout()
        for text, fn in (("Add files...", self._add), ("Remove", self._remove),
                         ("Move up", lambda: self._move(-1)), ("Move down", lambda: self._move(1))):
            b = QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        lay.addLayout(row)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Combine")
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _add(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Add files", "", OPENABLE_FILTER)
        for p in paths:
            self.list.addItem(p)

    def _remove(self):
        for it in self.list.selectedItems():
            self.list.takeItem(self.list.row(it))

    def _move(self, delta):
        r = self.list.currentRow()
        if r < 0:
            return
        nr = r + delta
        if 0 <= nr < self.list.count():
            it = self.list.takeItem(r)
            self.list.insertItem(nr, it)
            self.list.setCurrentRow(nr)

    def _ok(self):
        if self.list.count() < 1:
            QMessageBox.information(self, self.windowTitle(), "Add at least one file.")
            return
        self.accept()

    def files(self):
        return [self.list.item(k).text() for k in range(self.list.count())]


# ----------------------------------------------------------------------- split
class SplitDialog(QDialog):
    def __init__(self, count, base_name, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Split Document")
        self.count = count
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"This document has {count} pages."))
        self.r_every = QRadioButton("Every")
        self.n = QSpinBox()
        self.n.setRange(1, max(1, count))
        self.n.setValue(1)
        self.r_ranges = QRadioButton("By page ranges, one file per range:")
        self.ranges = QLineEdit()
        self.ranges.setPlaceholderText("e.g. 1-3, 4-10, 11-")
        self.r_every.setChecked(True)
        row = QHBoxLayout()
        row.addWidget(self.r_every)
        row.addWidget(self.n)
        row.addWidget(QLabel("page(s) per file"))
        row.addStretch()
        lay.addLayout(row)
        lay.addWidget(self.r_ranges)
        lay.addWidget(self.ranges)
        self.ranges.textEdited.connect(lambda: self.r_ranges.setChecked(True))
        form = QFormLayout()
        self.folder = QLineEdit()
        b = QPushButton("Browse...")
        b.clicked.connect(self._browse)
        frow = QHBoxLayout()
        frow.addWidget(self.folder)
        frow.addWidget(b)
        form.addRow("Save to folder:", frow)
        self.prefix = QLineEdit(base_name)
        form.addRow("File name prefix:", self.prefix)
        lay.addLayout(form)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Split")
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.groups = None

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "Output folder", self.folder.text())
        if d:
            self.folder.setText(d)

    def _ok(self):
        if not self.folder.text() or not os.path.isdir(self.folder.text()):
            QMessageBox.information(self, "Split", "Choose an output folder.")
            return
        try:
            if self.r_every.isChecked():
                n = self.n.value()
                self.groups = [list(range(s, min(s + n, self.count))) for s in range(0, self.count, n)]
            else:
                self.groups = parse_ranges(self.ranges.text(), self.count)
        except ValueError as e:
            QMessageBox.warning(self, "Split", str(e))
            return
        self.accept()


# ---------------------------------------------------------------- page numbers
class PageNumbersDialog(QDialog):
    POSITIONS = ["Bottom center", "Bottom right", "Bottom left", "Top center", "Top right", "Top left"]

    def __init__(self, count, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Add Page Numbers")
        form = QFormLayout(self)
        self.pos = QComboBox()
        self.pos.addItems(self.POSITIONS)
        self.fmt = QComboBox()
        self.fmt.setEditable(True)
        self.fmt.addItems(["{n}", "Page {n}", "Page {n} of {total}", "{n} / {total}", "- {n} -"])
        self.start = QSpinBox()
        self.start.setRange(0, 100000)
        self.start.setValue(1)
        self.pages = QLineEdit(f"1-{count}")
        self.size = QDoubleSpinBox()
        self.size.setRange(4, 72)
        self.size.setValue(10)
        self.margin = QDoubleSpinBox()
        self.margin.setRange(4, 200)
        self.margin.setValue(28)
        self.color = ColorButton("#111827")
        form.addRow("Position:", self.pos)
        form.addRow("Format:", self.fmt)
        form.addRow("Start at:", self.start)
        form.addRow("Pages:", self.pages)
        form.addRow("Font size:", self.size)
        form.addRow("Margin (pt):", self.margin)
        form.addRow("Color:", self.color)
        form.addRow(QLabel("Use {n} for the number and {total} for the page count."))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        form.addRow(bb)


# -------------------------------------------------------------------- watermark
class WatermarkDialog(QDialog):
    def __init__(self, count, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Add Watermark")
        form = QFormLayout(self)
        self.text = QLineEdit("CONFIDENTIAL")
        self.size = QDoubleSpinBox()
        self.size.setRange(8, 300)
        self.size.setValue(60)
        self.angle = QSpinBox()
        self.angle.setRange(-180, 180)
        self.angle.setValue(45)
        self.opacity = QSpinBox()
        self.opacity.setRange(5, 100)
        self.opacity.setValue(20)
        self.opacity.setSuffix(" %")
        self.color = ColorButton("#dc2626")
        self.pages = QLineEdit(f"1-{count}")
        form.addRow("Text:", self.text)
        form.addRow("Font size:", self.size)
        form.addRow("Angle:", self.angle)
        form.addRow("Opacity:", self.opacity)
        form.addRow("Color:", self.color)
        form.addRow("Pages:", self.pages)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        form.addRow(bb)


# --------------------------------------------------------------------- metadata
class MetadataDialog(QDialog):
    FIELDS = ["title", "author", "subject", "keywords"]

    def __init__(self, meta, info_lines, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Document Properties")
        form = QFormLayout(self)
        self.edits = {}
        for k in self.FIELDS:
            e = QLineEdit(meta.get(k) or "")
            self.edits[k] = e
            form.addRow(k.capitalize() + ":", e)
        box = QGroupBox("Info")
        bl = QVBoxLayout(box)
        for line in info_lines:
            lb = QLabel(line)
            lb.setTextInteractionFlags(Qt.TextSelectableByMouse)
            bl.addWidget(lb)
        form.addRow(box)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        form.addRow(bb)

    def values(self):
        return {k: e.text() for k, e in self.edits.items()}


# --------------------------------------------------------------------- password
class PasswordDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Protect with Password")
        form = QFormLayout(self)
        form.addRow(QLabel("Saves an encrypted copy (AES-256). Anyone opening it will need the password."))
        self.pw1 = QLineEdit()
        self.pw1.setEchoMode(QLineEdit.Password)
        self.pw2 = QLineEdit()
        self.pw2.setEchoMode(QLineEdit.Password)
        self.restrict = QCheckBox("Also block editing and copying (printing stays allowed)")
        form.addRow("Password:", self.pw1)
        form.addRow("Confirm:", self.pw2)
        form.addRow(self.restrict)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        form.addRow(bb)

    def _ok(self):
        if not self.pw1.text():
            QMessageBox.information(self, "Password", "Enter a password.")
            return
        if self.pw1.text() != self.pw2.text():
            QMessageBox.warning(self, "Password", "Passwords don't match.")
            return
        self.accept()


class OptimizeDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Reduce File Size")
        form = QFormLayout(self)
        self.images = QCheckBox("Downsample images")
        self.images.setChecked(True)
        self.dpi = QSpinBox()
        self.dpi.setRange(50, 600)
        self.dpi.setValue(150)
        self.dpi.setSuffix(" dpi")
        self.quality = QSpinBox()
        self.quality.setRange(10, 100)
        self.quality.setValue(75)
        form.addRow(self.images)
        form.addRow("Target resolution:", self.dpi)
        form.addRow("JPEG quality:", self.quality)
        form.addRow(QLabel("Fonts are subset and unused objects removed.\nThe result is saved as a new file."))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        form.addRow(bb)


# ----------------------------------------------------------------------- updates
class UpdateDialog(QDialog):
    """'A new version is available' with release notes. Sets self.choice to
    'install', 'page', 'skip' or 'later'."""

    def __init__(self, info, current, can_install=True, parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QTextBrowser
        self.setWindowTitle("Update available")
        self.resize(560, 420)
        self.choice = "later"
        lay = QVBoxLayout(self)
        head = QLabel(f"<b style='font-size:15px'>Folio {info.version} is available</b>"
                      f"<br><span style='color:{theme.current['subtext']}'>You have version {current}.</span>")
        lay.addWidget(head)
        notes = QTextBrowser()
        notes.setOpenExternalLinks(True)
        notes.setMarkdown(info.notes.strip() or "_No release notes._")
        lay.addWidget(QLabel("What's new:"))
        lay.addWidget(notes, 1)
        if not can_install:
            hint = QLabel("This copy of Folio isn't running from an installation, so the update can't be "
                          "installed automatically. Open the download page to get it.")
            hint.setWordWrap(True)
            hint.setStyleSheet(f"color:{theme.current['muted']}")
            lay.addWidget(hint)
        row = QHBoxLayout()
        skip = QPushButton("Skip This Version")
        later = QPushButton("Remind Me Later")
        main = QPushButton("Download and Install" if can_install else "Open Download Page")
        main.setDefault(True)
        row.addWidget(skip)
        row.addStretch()
        row.addWidget(later)
        row.addWidget(main)
        lay.addLayout(row)
        skip.clicked.connect(lambda: self._done("skip"))
        later.clicked.connect(lambda: self._done("later"))
        main.clicked.connect(lambda: self._done("install" if can_install else "page"))

    def _done(self, choice):
        self.choice = choice
        self.accept()


# --------------------------------------------------------------------------- OCR
class OcrDialog(QDialog):
    """Choose pages + language for text recognition."""

    LANG_NAMES = {"eng": "English", "deu": "German", "fra": "French", "spa": "Spanish", "ita": "Italian",
                  "por": "Portuguese", "nld": "Dutch", "pol": "Polish", "rus": "Russian", "jpn": "Japanese",
                  "chi_sim": "Chinese (Simplified)", "chi_tra": "Chinese (Traditional)", "kor": "Korean"}

    def __init__(self, count, current, languages, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Recognize Text (OCR)")
        self.count = count
        lay = QVBoxLayout(self)
        intro = QLabel("Folio reads the text in scanned pages and adds it as an invisible layer, so you can "
                       "search, select and copy it. The pages look exactly the same.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        box = QGroupBox("Pages")
        bl = QVBoxLayout(box)
        self.r_all = QRadioButton(f"All pages ({count})")
        self.r_cur = QRadioButton(f"Current page ({current + 1})")
        self.r_rng = QRadioButton("Pages:")
        self.rng = QLineEdit(f"1-{count}")
        self.rng.textEdited.connect(lambda: self.r_rng.setChecked(True))
        self.r_all.setChecked(True)
        self.current = current
        row = QHBoxLayout()
        row.addWidget(self.r_rng)
        row.addWidget(self.rng)
        for w in (self.r_all, self.r_cur):
            bl.addWidget(w)
        bl.addLayout(row)
        lay.addWidget(box)
        form = QFormLayout()
        self.lang = QComboBox()
        for code in languages:
            self.lang.addItem(self.LANG_NAMES.get(code, code), code)
        form.addRow("Language:", self.lang)
        lay.addLayout(form)
        self.skip = QCheckBox("Skip pages that already contain text")
        self.skip.setChecked(True)
        lay.addWidget(self.skip)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Recognize Text")
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.pages = []

    @property
    def language(self):
        return self.lang.currentData()

    def _ok(self):
        if self.r_all.isChecked():
            self.pages = list(range(self.count))
        elif self.r_cur.isChecked():
            self.pages = [self.current]
        else:
            try:
                self.pages = [p for g in parse_ranges(self.rng.text(), self.count) for p in g]
            except ValueError as e:
                QMessageBox.warning(self, self.windowTitle(), str(e))
                return
        self.accept()


# ---------------------------------------------------------------------- recovery
class RecoveryDialog(QDialog):
    """Offer documents that had unsaved changes when Folio last stopped."""

    def __init__(self, items, crashed=True, parent=None):
        super().__init__(parent)
        import time as _t
        self.setWindowTitle("Recover unsaved work")
        self.resize(560, 320)
        self.restore_keys = set()
        lay = QVBoxLayout(self)
        head = QLabel("<b>Folio closed unexpectedly.</b>" if crashed else "<b>Unsaved work was found.</b>")
        lay.addWidget(head)
        lay.addWidget(QLabel("These documents had unsaved changes. Choose which to restore; the rest are discarded."))
        self.list = QListWidget()
        for it in items:
            when = _t.strftime("%d %b %H:%M", _t.localtime(it.get("time", 0)))
            where = it.get("path") or "not saved yet"
            li = QListWidgetItem(f"{it.get('title', 'Untitled')}    —    {where}    (saved {when})")
            li.setFlags(li.flags() | Qt.ItemIsUserCheckable)
            li.setCheckState(Qt.Checked)
            li.setData(Qt.UserRole, it["key"])
            self.list.addItem(li)
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        discard = QPushButton("Discard All")
        restore = QPushButton("Restore Selected")
        restore.setDefault(True)
        row.addWidget(discard)
        row.addStretch()
        row.addWidget(restore)
        lay.addLayout(row)
        discard.clicked.connect(self._discard)
        restore.clicked.connect(self._restore)

    def _restore(self):
        self.restore_keys = {self.list.item(k).data(Qt.UserRole) for k in range(self.list.count())
                             if self.list.item(k).checkState() == Qt.Checked}
        self.accept()

    def _discard(self):
        if QMessageBox.question(self, self.windowTitle(), "Discard all recovered changes? This can't be undone.") \
                == QMessageBox.Yes:
            self.restore_keys = set()
            self.accept()

    def reject(self):  # closing the window = keep everything checked (safer than losing work)
        self._restore()


# -------------------------------------------------------------------------- crop
class CropDialog(QDialog):
    """Which pages a drawn crop box applies to."""

    def __init__(self, count, current, selected, size_pt, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Crop Pages")
        lay = QVBoxLayout(self)
        w_mm, h_mm = size_pt[0] * 25.4 / 72, size_pt[1] * 25.4 / 72
        lay.addWidget(QLabel(f"Keep the area you drew ({w_mm:.0f} × {h_mm:.0f} mm). Apply it to:"))
        self.count, self.current, self.selected = count, current, selected
        self.r_cur = QRadioButton(f"This page ({current + 1})")
        self.r_sel = QRadioButton(f"Selected pages ({len(selected)})")
        self.r_all = QRadioButton(f"All pages ({count})")
        self.r_odd = QRadioButton("Odd pages (1, 3, 5, …)")
        self.r_even = QRadioButton("Even pages (2, 4, 6, …)")
        self.r_sel.setVisible(len(selected) > 1)
        self.r_cur.setChecked(True)
        for r in (self.r_cur, self.r_sel, self.r_all, self.r_odd, self.r_even):
            lay.addWidget(r)
        lay.addWidget(QLabel("Cropping hides the rest of the page; Remove Crop brings it back."))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Crop")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def pages(self):
        if self.r_sel.isChecked() and self.r_sel.isVisible():
            return list(self.selected)
        if self.r_all.isChecked():
            return list(range(self.count))
        if self.r_odd.isChecked():
            return list(range(0, self.count, 2))
        if self.r_even.isChecked():
            return list(range(1, self.count, 2))
        return [self.current]


# ------------------------------------------------------------------------ export
class ExportImagesDialog(QDialog):
    def __init__(self, count, current, base_name, folder, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Export Pages as Images")
        self.count, self.current = count, current
        form = QFormLayout(self)
        self.pages_box = QComboBox()
        self.pages_box.addItems([f"All pages ({count})", f"Current page ({current + 1})", "Pages:"])
        self.range = QLineEdit(f"1-{count}")
        self.range.textEdited.connect(lambda: self.pages_box.setCurrentIndex(2))
        self.fmt = QComboBox()
        self.fmt.addItems(["PNG (best quality)", "JPEG (smaller files)"])
        self.dpi = QSpinBox()
        self.dpi.setRange(36, 600)
        self.dpi.setValue(150)
        self.dpi.setSuffix(" dpi")
        self.folder = QLineEdit(folder)
        b = QPushButton("Browse...")
        b.clicked.connect(self._browse)
        row = QHBoxLayout()
        row.addWidget(self.folder)
        row.addWidget(b)
        self.prefix = QLineEdit(base_name)
        form.addRow("Pages:", self.pages_box)
        form.addRow("", self.range)
        form.addRow("Format:", self.fmt)
        form.addRow("Resolution:", self.dpi)
        form.addRow("Save to:", row)
        form.addRow("File names:", self.prefix)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Export")
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        form.addRow(bb)
        self.selected_pages = []

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "Save images to", self.folder.text())
        if d:
            self.folder.setText(d)

    @property
    def ext(self):
        return "jpg" if self.fmt.currentIndex() == 1 else "png"

    def _ok(self):
        if not os.path.isdir(self.folder.text()):
            QMessageBox.information(self, self.windowTitle(), "Choose a folder to save the images in.")
            return
        idx = self.pages_box.currentIndex()
        try:
            if idx == 0:
                self.selected_pages = list(range(self.count))
            elif idx == 1:
                self.selected_pages = [self.current]
            else:
                self.selected_pages = [p for g in parse_ranges(self.range.text(), self.count) for p in g]
        except ValueError as e:
            QMessageBox.warning(self, self.windowTitle(), str(e))
            return
        self.accept()
