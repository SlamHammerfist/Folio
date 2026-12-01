"""Formatting-preserving paragraph editing.

A paragraph is held as styled runs (text + font/size/colour/bold/italic). The editor shows them with
their formatting, and on commit they are laid out again with PyMuPDF's HTML engine, re-using the
fonts embedded in the PDF wherever they contain every character needed.
"""
import html
import re

import pymupdf as fitz
from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QColor, QFont, QTextBlockFormat, QTextCharFormat, QTextCursor, QTextFormat
from PySide6.QtWidgets import QTextEdit

STYLE_PROP = QTextFormat.UserProperty + 1

_SUBSET = re.compile(r"^[A-Z]{6}\+")
_STYLE_SUFFIX = re.compile(r"(bold|italic|oblique|regular|roman|semibold|demibold|medium|light|black|heavy|book|mt|ps)$")
_ALIGN_CSS = {fitz.TEXT_ALIGN_LEFT: "left", fitz.TEXT_ALIGN_CENTER: "center",
              fitz.TEXT_ALIGN_RIGHT: "right", fitz.TEXT_ALIGN_JUSTIFY: "justify"}
_ALIGN_QT = {fitz.TEXT_ALIGN_LEFT: Qt.AlignLeft, fitz.TEXT_ALIGN_CENTER: Qt.AlignHCenter,
             fitz.TEXT_ALIGN_RIGHT: Qt.AlignRight, fitz.TEXT_ALIGN_JUSTIFY: Qt.AlignJustify}
_KIND_DISPLAY = {"sans-serif": "Arial", "serif": "Times New Roman", "monospace": "Courier New"}


def norm_font(name):
    n = _SUBSET.sub("", name or "").lower()
    return re.sub(r"[\s\-,_]", "", n)


def family_base(name):
    n = norm_font(name)
    prev = None
    while prev != n:
        prev = n
        n = _STYLE_SUFFIX.sub("", n)
    return n or norm_font(name)


def name_bold_italic(name):
    low = (name or "").lower()
    bold = any(w in low for w in ("bold", "black", "heavy", "semibold", "demibold"))
    italic = "italic" in low or "oblique" in low
    return bold, italic


def span_style(s):
    """Style record for one text span from page.get_text('dict')."""
    name = s["font"]
    low = name.lower()
    flags = s["flags"]
    nb, ni = name_bold_italic(name)
    bold = bool(flags & 16) or nb
    italic = bool(flags & 2) or ni
    mono = bool(flags & 8) or any(w in low for w in ("courier", "mono", "consol"))
    serif = (not mono and "sans" not in low and
             (bool(flags & 4) or any(w in low for w in ("times", "serif", "georgia", "garamond", "cambria",
                                                        "antiqua", "palatino", "bookman", "minion"))))
    kind = "monospace" if mono else ("serif" if serif else "sans-serif")
    return {"font": name, "size": round(s["size"], 2), "color": s["color"], "bold": bold, "italic": italic,
            "kind": kind, "family": family_base(name)}


def display_family(name):
    """Best guess at an installed Windows family name for a PDF font name (for the editor only)."""
    n = _SUBSET.sub("", name or "")
    n = re.split(r"[-,]", n)[0]
    n = re.sub(r"(PSMT|MT|PS)$", "", n)
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", n).strip()  # TimesNewRoman -> Times New Roman


_GENERIC = {"sans-serif": "Helvetica", "serif": "Times", "monospace": "Courier"}  # metric-compatible built-ins
_SYSTEM = None


def system_fonts():
    """{(family, bold, italic): path} for fonts installed in Windows (machine + per-user)."""
    global _SYSTEM
    if _SYSTEM is not None:
        return _SYSTEM
    _SYSTEM = {}
    try:
        import os
        import winreg
    except ImportError:
        return _SYSTEM
    win_dir = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    user_dir = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "Fonts")
    for root, base in ((winreg.HKEY_LOCAL_MACHINE, win_dir), (winreg.HKEY_CURRENT_USER, user_dir)):
        try:
            key = winreg.OpenKey(root, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts")
        except OSError:
            continue
        k = 0
        while True:
            try:
                name, val, _ = winreg.EnumValue(key, k)
            except OSError:
                break
            k += 1
            if not isinstance(val, str) or not val.lower().endswith((".ttf", ".otf")) or "&" in name:
                continue
            path = val if os.path.isabs(val) else os.path.join(base, val)
            label = re.sub(r"\s*\((TrueType|OpenType)\)\s*$", "", name)
            b, it = name_bold_italic(label)
            _SYSTEM.setdefault((family_base(label), b, it), path)
    return _SYSTEM


class FontCatalog:
    """The fonts used on a page, which can be re-used for edited text."""

    def __init__(self, doc, page):
        self.doc = doc
        self.entries = []
        for f in page.get_fonts(full=True):
            xref, ext, basefont = f[0], f[1], f[3]
            b, it = name_bold_italic(basefont)
            self.entries.append({"xref": xref, "ext": ext, "norm": norm_font(basefont),
                                 "family": family_base(basefont), "bold": b, "italic": it})
        self._loaded = {}

    def exact(self, fontname):
        n = norm_font(fontname)
        for e in self.entries:
            if e["norm"] == n:
                return e
        return None

    def by_family(self, family, bold, italic):
        for e in self.entries:
            if e["family"] == family and e["bold"] == bold and e["italic"] == italic:
                return e
        return None

    def load(self, xref):
        if xref not in self._loaded:
            entry = None
            try:
                _name, ext, _typ, buf = self.doc.extract_font(xref)
                if buf and ext and ext != "n/a":
                    entry = (buf, ext, fitz.Font(fontbuffer=buf))
            except Exception:
                entry = None
            self._loaded[xref] = entry
        return self._loaded[xref]

    def covers(self, xref, text):
        got = self.load(xref)
        return bool(got) and _covers(got[2], text)

    def system(self, family, bold, italic, text):
        """An installed Windows font of this family/style that has every character, else None."""
        path = system_fonts().get((family, bold, italic))
        if not path:
            return None
        key = ("sys", path)
        if key not in self._loaded:
            try:
                with open(path, "rb") as fh:
                    buf = fh.read()
                self._loaded[key] = (buf, path.rsplit(".", 1)[-1].lower(), fitz.Font(fontbuffer=buf))
            except Exception:
                self._loaded[key] = None
        got = self._loaded[key]
        return got if got and _covers(got[2], text) else None


def _covers(font, text):
    try:
        return all(font.has_glyph(ord(c)) for c in text if not c.isspace())
    except Exception:
        return False


# ---------------------------------------------------------------------------------- model
def build_runs(lines, joins):
    """Styled runs for a paragraph. joins[k] says how line k joins line k+1: 'soft', 'hyph', 'hard'.
    Returns (styles, blocks) where blocks is a list of [(text, style_index), ...]."""
    styles, index = [], {}
    blocks = [[]]

    def add(text, st):
        key = (st["font"], st["size"], st["color"], st["bold"], st["italic"])
        if key not in index:
            index[key] = len(styles)
            styles.append(st)
        k = index[key]
        cur = blocks[-1]
        if cur and cur[-1][1] == k:
            cur[-1] = (cur[-1][0] + text, k)
        else:
            cur.append((text, k))

    for li, ln in enumerate(lines):
        spans = [s for s in ln["spans"] if s["text"]]
        for si, s in enumerate(spans):
            t = s["text"].replace(" ", " ")
            if si == 0:
                t = t.lstrip()
            if si == len(spans) - 1:
                t = t.rstrip()
            if t:
                add(t, span_style(s))
        if li < len(lines) - 1:
            j = joins[li]
            if j == "hard":
                blocks.append([])
            elif j == "hyph":
                cur = blocks[-1]
                if cur and cur[-1][0].endswith("-"):
                    cur[-1] = (cur[-1][0][:-1], cur[-1][1])
            else:
                cur = blocks[-1]
                if cur:
                    cur[-1] = (cur[-1][0] + " ", cur[-1][1])
    return styles, blocks


def plain_text(blocks):
    return "\n".join("".join(t for t, _ in b) for b in blocks)


# --------------------------------------------------------------------------------- editor
class RichParagraphEditor(QTextEdit):
    """In-place rich text box showing a paragraph with its formatting."""

    def __init__(self, parent, pos, model, zoom, wrap_width, min_height, on_commit):
        super().__init__(parent)
        self.on_commit = on_commit
        self._done = False
        self.model = model
        self.zoom = zoom
        self.wrap_width = wrap_width
        self.min_height = min_height
        self.setAcceptRichText(False)  # pasted text takes the formatting where it's pasted
        self.setFrameStyle(0)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setLineWrapMode(QTextEdit.FixedPixelWidth)
        self.setLineWrapColumnOrWidth(int(wrap_width))
        self.document().setDocumentMargin(2)
        self.setStyleSheet("QTextEdit { background: rgb(255,255,255); border: 1px dashed #2563eb; }")
        self._populate()
        self.document().setModified(False)
        self.move(pos)
        self.document().contentsChanged.connect(self._fit)
        self._fit()
        self.show()
        self.setFocus()
        self.moveCursor(QTextCursor.End)

    def char_format(self, style):
        st = self.model["styles"][style]
        f = QFont()
        f.setFamilies([display_family(st["font"]), _KIND_DISPLAY[st["kind"]]])
        f.setPixelSize(max(4, int(round(st["size"] * self.zoom))))
        f.setBold(st["bold"])
        f.setItalic(st["italic"])
        fmt = QTextCharFormat()
        fmt.setFont(f)
        fmt.setForeground(QColor.fromRgbF(*fitz.sRGB_to_pdf(st["color"])))
        fmt.setProperty(STYLE_PROP, style)
        return fmt

    def _populate(self):
        cur = self.textCursor()
        bf = QTextBlockFormat()
        bf.setAlignment(_ALIGN_QT.get(self.model["align"], Qt.AlignLeft))
        first_style = self.model["blocks"][0][0][1] if self.model["blocks"] and self.model["blocks"][0] else 0
        last = first_style
        for bi, block in enumerate(self.model["blocks"]):
            if bi:
                cur.insertBlock(bf, self.char_format(last))
            else:
                cur.setBlockFormat(bf)
            for text, style in block:
                cur.insertText(text, self.char_format(style))
                last = style
        self.setCurrentCharFormat(self.char_format(last))

    def _fit(self):
        self.document().setTextWidth(self.wrap_width)
        h = self.document().size().height() + 8
        self.resize(int(self.wrap_width + 8), int(max(h, self.min_height)))

    def keyPressEvent(self, e):
        mods = e.modifiers()
        if e.key() == Qt.Key_Escape:
            self.finish(False)
            return
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and mods & Qt.ControlModifier:
            self.finish(True)
            return
        if mods & Qt.ControlModifier and e.key() in (Qt.Key_B, Qt.Key_I, Qt.Key_U):
            fmt = QTextCharFormat()
            cf = self.currentCharFormat()
            if e.key() == Qt.Key_B:
                fmt.setFontWeight(QFont.Normal if cf.font().bold() else QFont.Bold)
            elif e.key() == Qt.Key_I:
                fmt.setFontItalic(not cf.font().italic())
            else:
                fmt.setFontUnderline(not cf.font().underline())
            self.mergeCurrentCharFormat(fmt)
            return
        super().keyPressEvent(e)

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        QTimer.singleShot(0, lambda: (not self.hasFocus()) and self.finish(True))

    def finish(self, accept):
        if self._done:
            return
        self._done = True
        self.hide()
        self.deleteLater()
        self.on_commit(self.fragments() if accept and self.document().isModified() else None)

    def fragments(self):
        """[[(text, style_index, bold, italic, underline), ...], ...] one list per paragraph block."""
        out = []
        blk = self.document().begin()
        default = 0
        while blk.isValid():
            text = blk.text()
            frags = []
            for fr in blk.textFormats():
                t = text[fr.start:fr.start + fr.length]
                if not t:
                    continue
                fmt = fr.format
                st = fmt.property(STYLE_PROP)
                st = default if st is None else int(st)
                default = st
                f = fmt.font()
                frags.append((t, st, f.bold(), f.italic(), f.underline()))
            out.append(frags)
            blk = blk.next()
        return out


# ------------------------------------------------------------------------------- layout
def build_html(model, frags, catalog):
    """HTML + CSS + font archive for the edited paragraph."""
    styles = model["styles"]
    archive = fitz.Archive()
    faces, used = [], set()
    align = _ALIGN_CSS.get(model["align"], "left")
    paras = []
    for block in frags:
        spans = []
        for text, si, bold, italic, underline in block:
            st = styles[si]
            css = [f"font-size:{st['size']}pt", f"color:#{st['color']:06x}"]
            entry = None
            if bold == st["bold"] and italic == st["italic"]:
                entry = catalog.exact(st["font"]) or catalog.by_family(st["family"], bold, italic)
            else:
                entry = catalog.by_family(st["family"], bold, italic)
            face = None  # (css family, font bytes, extension)
            if entry and catalog.covers(entry["xref"], text):
                buf, ext, _ = catalog.load(entry["xref"])
                face = (f"F{entry['xref']}", buf, ext)  # the font embedded in this PDF
            else:
                sysf = catalog.system(st["family"], bold, italic, text)
                if sysf:
                    face = (f"S{abs(hash(sysf[0][:4096]))}", sysf[0], sysf[1])  # same font installed in Windows
            if face:
                fam, buf, ext = face
                if fam not in used:
                    archive.add(buf, f"{fam}.{ext}")
                    faces.append(f"@font-face {{font-family: {fam}; src: url({fam}.{ext});}}")
                    used.add(fam)
                css += [f"font-family:{fam}", "font-weight:normal", "font-style:normal"]
            else:
                css += [f"font-family:{_GENERIC[st['kind']]}", f"font-weight:{'bold' if bold else 'normal'}",
                        f"font-style:{'italic' if italic else 'normal'}"]
            if underline:
                css.append("text-decoration:underline")
            spans.append(f'<span style="{";".join(css)}">{html.escape(text)}</span>')
        inner = "".join(spans) or "&#160;"
        paras.append(f'<p style="margin:0;padding:0;white-space:pre-wrap;text-align:{align};'
                     f'line-height:{model["lineheight"]:.4f}">{inner}</p>')
    return "".join(paras), "\n".join(faces), archive


def place_html(page_rect, rect, first_baseline, html_text, css, archive):
    """Find where to put the box so its first baseline matches the original. None if it can't fit."""
    rect = fitz.Rect(rect.x0 - 1, rect.y0, rect.x1 + 1, rect.y1)  # the HTML engine insets text by 1pt per side
    tmp = fitz.open()
    tp = tmp.new_page(width=page_rect.width, height=page_rect.height)
    probe = fitz.Rect(rect.x0, 0, rect.x1, page_rect.height)
    spare, _scale = tp.insert_htmlbox(probe, html_text, css=css, archive=archive, scale_low=1)
    if spare < 0:
        tmp.close()
        return None
    used = page_rect.height - spare
    baselines = [s["origin"][1] for b in tp.get_text("dict")["blocks"] for ln in b.get("lines", [])
                 for s in ln["spans"] if s["text"].strip()]
    tmp.close()
    b0 = min(baselines) if baselines else 0
    y0 = first_baseline - b0
    if y0 + used > rect.y1 + 0.5:
        return None
    return fitz.Rect(rect.x0, y0, rect.x1, min(rect.y1, page_rect.height))
