"""Window chrome for the modern look: floating panels with soft shadows, grouped tool buttons for the
floating palette, and the icon rail used by the sidebar."""
import os
import tempfile

from PySide6.QtCore import QPoint, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPolygon
from PySide6.QtWidgets import QFrame, QHBoxLayout, QMenu, QTabBar, QTabWidget, QToolButton, QVBoxLayout

from . import theme
from .icons import glyph_pixmap, GLYPHS

SHADOW = 10   # room around a floating panel for its shadow
RADIUS = 12


def paint_shadow(p, rect, radius, strength):
    """Soft drop shadow around `rect` (QRectF), drawn as stacked translucent rounded rects."""
    p.setPen(Qt.NoPen)
    steps = SHADOW
    for k in range(steps, 0, -1):
        a = int(strength * (1 - k / (steps + 1)) ** 2 / 3)
        if a <= 0:
            continue
        p.setBrush(QColor(0, 0, 0, a))
        r = rect.adjusted(-k * 0.8, -k * 0.8 + 2, k * 0.8, k * 0.8 + 2)
        p.drawRoundedRect(r, radius + k * 0.8, radius + k * 0.8)


class FloatPanel(QFrame):
    """A rounded panel that floats over the document, with a soft shadow."""

    def __init__(self, parent=None, vertical=False, radius=RADIUS, name="floatPanel"):
        super().__init__(parent)
        self.setObjectName(name)
        self.radius = radius
        self.lay = QVBoxLayout(self) if vertical else QHBoxLayout(self)
        pad = 5
        self.lay.setContentsMargins(SHADOW + pad, SHADOW + pad - 2, SHADOW + pad, SHADOW + pad + 2)
        self.lay.setSpacing(2)

    def panel_rect(self):
        return QRectF(self.rect()).adjusted(SHADOW, SHADOW - 2, -SHADOW, -SHADOW + 2)

    def paintEvent(self, e):
        t = theme.current
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = self.panel_rect()
        paint_shadow(p, r, self.radius, t["shadow"])
        p.setPen(QColor(t["float_border"]))
        p.setBrush(QColor(t["float_bg"]))
        p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), self.radius, self.radius)
        p.end()

    def add_separator(self):
        line = QFrame()
        line.setObjectName("floatSep")
        vertical = isinstance(self.lay, QVBoxLayout)
        if vertical:
            line.setFixedHeight(1)
        else:
            line.setFixedWidth(1)
        self.lay.addWidget(line)
        return line

    def restyle(self):
        t = theme.current
        self.setStyleSheet(
            f"#floatSep {{ background:{t['float_border']}; margin:4px 3px; }}"
            f"QToolButton {{ border:none; border-radius:8px; padding:5px; color:{t['text']}; background:transparent; }}"
            f"QToolButton:hover {{ background:{t['hover']}; }}"
            f"QToolButton:checked {{ background:{t['checked_bg']}; }}"
            "QToolButton::menu-indicator { image:none; width:0; }"
            f"QLabel {{ color:{t['subtext']}; background:transparent; }}"
        )
        self.update()


class ToolGroupButton(QToolButton):
    """One palette button for a group of related tools. It shows the group's last-used tool; click to use
    it, click again (or hold) to choose another tool from the group."""

    def __init__(self, actions, menu=None):
        super().__init__()
        self.group_actions = actions
        self.setDefaultAction(actions[0])
        self.setIconSize(QSize(22, 22))
        self.setToolButtonStyle(Qt.ToolButtonIconOnly)
        if menu is None and len(actions) > 1:
            menu = QMenu(self)
            menu.addActions(actions)
        if menu is not None:
            self.setMenu(menu)
            self.setPopupMode(QToolButton.DelayedPopup)
        for a in actions:
            a.toggled.connect(lambda on, a=a: on and self._show(a))

    def _show(self, a):
        if self.defaultAction() is not a:
            menu = self.menu()
            self.setDefaultAction(a)
            if menu is not None:
                self.setMenu(menu)
                self.setPopupMode(QToolButton.DelayedPopup)

    def mousePressEvent(self, e):
        a = self.defaultAction()
        if e.button() == Qt.LeftButton and self.menu() is not None and a is not None and a.isChecked():
            self.setDown(False)
            self.showMenu()
            return
        super().mousePressEvent(e)

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.menu() is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.current["icon_soft"]))
        r = self.rect()
        x, y = r.right() - 3, r.bottom() - 3
        p.drawPolygon(QPolygon([QPoint(x, y - 5), QPoint(x, y), QPoint(x - 5, y)]))
        p.end()


class RailTabBar(QTabBar):
    """Vertical icon-only tabs. The tab text stays as the tooltip and accessible name."""
    SIZE = 44

    def tabSizeHint(self, index):
        return QSize(self.SIZE, self.SIZE + 4)

    def minimumTabSizeHint(self, index):
        return self.tabSizeHint(index)

    def paintEvent(self, e):
        t = theme.current
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(t["chrome"]))
        for i in range(self.count()):
            r = QRectF(self.tabRect(i)).adjusted(5, 3, -5, -3)
            sel = i == self.currentIndex()
            if sel:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(t["checked_bg"]))
                p.drawRoundedRect(r, 8, 8)
                p.setBrush(QColor(t["accent"]))
                p.drawRoundedRect(QRectF(r.left() - 4, r.center().y() - 8, 3, 16), 1.5, 1.5)
            elif self.tabRect(i).contains(self.mapFromGlobal(self.cursor().pos())) and self.underMouse():
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(t["hover"]))
                p.drawRoundedRect(r, 8, 8)
            name = self.tabData(i)
            if name in GLYPHS:
                pm = glyph_pixmap(chr(GLYPHS[name]), 40, t["checked_fg"] if sel else t["icon_soft"])
                pm.setDevicePixelRatio(2.0)
                p.drawPixmap(int(r.center().x() - 10), int(r.center().y() - 10), pm)
        p.end()

    def enterEvent(self, e):
        self.setMouseTracking(True)
        super().enterEvent(e)

    def mouseMoveEvent(self, e):
        self.update()
        super().mouseMoveEvent(e)

    def leaveEvent(self, e):
        self.update()
        super().leaveEvent(e)


class SideTabs(QTabWidget):
    """The sidebar: an icon rail on the left, the chosen panel beside it."""

    def __init__(self):
        super().__init__()
        self.setTabBar(RailTabBar())
        self.setTabPosition(QTabWidget.West)
        self.setDocumentMode(True)

    def add_panel(self, widget, text, icon_name):
        i = self.addTab(widget, text)
        self.tabBar().setTabData(i, icon_name)
        self.setTabToolTip(i, text)
        return i

    def restyle(self):
        t = theme.current
        self.setStyleSheet(f"QTabWidget::pane {{ border:none; border-left:1px solid {t['border']}; }}"
                           f"QTabWidget {{ background:{t['panel']}; }}")
        self.tabBar().update()


def icon_file(name, color, size=32):
    """A theme-coloured glyph saved as a PNG, for style sheets that need an image URL."""
    folder = os.path.join(tempfile.gettempdir(), "folio-ui")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"{name}-{color.lstrip('#')}-{size}.png")
    if not os.path.exists(path):
        glyph_pixmap(chr(GLYPHS[name]), size, color).save(path)
    return path.replace("\\", "/")
