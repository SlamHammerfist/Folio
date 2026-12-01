"""Toolbar icons drawn from the Windows icon font (Segoe Fluent Icons / MDL2 Assets)."""
from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPainter, QPixmap, QTransform

from . import theme

GLYPHS = {
    "open": 0xE8E5,
    "save": 0xE74E,
    "saveas": 0xE792,
    "print": 0xE749,
    "undo": 0xE7A7,
    "redo": 0xE7A6,
    "zoom_in": 0xE8A3,
    "zoom_out": 0xE71F,
    "fit": 0xE9A6,
    "search": 0xE721,
    "prev": 0xE70E,
    "next": 0xE70D,
    "select": 0xE8B0,
    "hand": 0xE7C9,
    "text": 0xE8D2,
    "edit_text": 0xE70F,
    "highlight": 0xE7E6,
    "underline": 0xE8DC,
    "strike": 0xEDE0,
    "ink": 0xEDC6,
    "rect": 0xE739,
    "ellipse": 0xEA3A,
    "line": 0xE738,
    "arrow": 0xE72A,
    "note": 0xE8BD,
    "image": 0xEB9F,
    "signature": 0xE929,
    "whiteout": 0xE75C,
    "redact": 0xE73B,
    "field_text": 0xE8AC,
    "field_check": 0xE73A,
    "rotate_right": 0xE7AD,
    "rotate_left": 0xE7AD,
    "delete": 0xE74D,
    "add": 0xE710,
    "page": 0xE7C3,
    "merge": 0xF5ED,
    "split": 0xE8C6,
    "extract": 0xEDE1,
    "copy": 0xE8C8,
    "pages": 0xE8A9,
    "info": 0xE946,
    "lock": 0xE72E,
    "compress": 0xE73F,
    "numbers": 0xF000,
    "watermark": 0xEB42,
    "flatten": 0xE81E,
    "moon": 0xE708,
    "options": 0xE713,
    "crop": 0xE7A8,
    "stamp": 0xEB95,
    "mark": 0xE73E,
    "fullscreen": 0xE740,
    "sun": 0xE706,
    "menu": 0xE700,
    "close": 0xE711,
    "bookmark": 0xE8A4,
    "comment": 0xE90A,
}

_family = None
_cache = {}


def _font_family():
    global _family
    if _family is None:
        fams = set(QFontDatabase.families())
        _family = next((f for f in ("Segoe Fluent Icons", "Segoe MDL2 Assets") if f in fams), "")
    return _family


def glyph_pixmap(ch, size, color=None, mirror=False):
    color = color or theme.current["icon"]
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.TextAntialiasing)
    if mirror:
        p.setTransform(QTransform(-1, 0, 0, 1, size, 0))
    f = QFont(_font_family())
    f.setPixelSize(int(size * 0.78))
    p.setFont(f)
    p.setPen(QColor(color))
    p.drawText(QRectF(0, 0, size, size), Qt.AlignCenter, ch)
    p.end()
    return pm


def icon(name, color=None):
    """Icon in the current theme's colour (or an explicit colour)."""
    color = color or theme.current["icon"]
    disabled = theme.current["icon_disabled"]
    key = (name, color, disabled)
    if key in _cache:
        return _cache[key]
    ic = QIcon()
    cp = GLYPHS.get(name)
    ch = chr(cp) if cp else None
    if ch and _font_family():
        for s in (16, 20, 24, 32, 40, 48):
            ic.addPixmap(glyph_pixmap(ch, s, color, mirror=(name == "rotate_left")))
            ic.addPixmap(glyph_pixmap(ch, s, disabled, mirror=(name == "rotate_left")), QIcon.Disabled)
    _cache[key] = ic
    return ic


def app_icon():
    """A simple document-with-fold app icon."""
    from PySide6.QtGui import QPainterPath, QBrush, QPen
    ic = QIcon()
    for s in (16, 24, 32, 48, 64, 128, 256):
        pm = QPixmap(s, s)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        m = s * 0.12
        w, h = s - 2 * m, s - 1.2 * m
        fold = w * 0.32
        path = QPainterPath()
        path.moveTo(m, m * 0.6)
        path.lineTo(m + w - fold, m * 0.6)
        path.lineTo(m + w, m * 0.6 + fold)
        path.lineTo(m + w, m * 0.6 + h)
        path.lineTo(m, m * 0.6 + h)
        path.closeSubpath()
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(QColor("#2563eb")))
        p.drawPath(path)
        tri = QPainterPath()
        tri.moveTo(m + w - fold, m * 0.6)
        tri.lineTo(m + w - fold, m * 0.6 + fold)
        tri.lineTo(m + w, m * 0.6 + fold)
        tri.closeSubpath()
        p.setBrush(QBrush(QColor("#93c5fd")))
        p.drawPath(tri)
        if s >= 24:
            p.setPen(QPen(QColor("white"), max(1.0, s * 0.06), Qt.SolidLine, Qt.RoundCap))
            for k in range(3):
                y = m * 0.6 + h * (0.5 + k * 0.15)
                x1 = m + w * 0.2
                x2 = m + w * (0.8 if k < 2 else 0.55)
                p.drawLine(int(x1), int(y), int(x2), int(y))
        p.end()
        ic.addPixmap(pm)
    return ic
