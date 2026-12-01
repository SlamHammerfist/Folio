"""Light / dark themes. `current` holds the active colour set; UI code reads from it."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QGuiApplication, QPalette

LIGHT = {
    "name": "light",
    "window": "#f9fafb", "base": "#ffffff", "alt_base": "#f3f4f6", "input": "#ffffff",
    "text": "#111827", "subtext": "#4b5563", "muted": "#6b7280", "border": "#e5e7eb",
    "toolbar": "#ffffff", "hover": "#eef2ff", "checked_bg": "#dbeafe", "checked_fg": "#1d4ed8",
    "icon": "#1f2937", "icon_disabled": "#9ca3af", "icon_soft": "#6b7280",
    "canvas": "#d1d5db", "panel": "#f3f4f6", "status": "#f9fafb",
    "tab_bg": "#eef0f3", "tab_sel": "#ffffff", "tab_hover": "#e5e7eb",
    "thumb_sel": "#dbeafe", "thumb_hover": "#e5e7eb", "thumb_text": "#374151", "thumb_sel_text": "#1d4ed8",
    "thumb_frame": "#d1d5db", "accent": "#2563eb", "accent_text": "#ffffff", "swatch_ring": "#9ca3af",
    "tooltip_bg": "#111827", "tooltip_text": "#f9fafb",
    "banner_bg": "#eff6ff", "banner_border": "#bfdbfe", "banner_text": "#1e3a8a",
}

DARK = {
    "name": "dark",
    "window": "#1e1f22", "base": "#26272b", "alt_base": "#2b2d31", "input": "#2b2d31",
    "text": "#e6e7ea", "subtext": "#a3a7b0", "muted": "#8b909a", "border": "#383a40",
    "toolbar": "#25262a", "hover": "#32343a", "checked_bg": "#1f3b63", "checked_fg": "#9cc3ff",
    "icon": "#e3e5e8", "icon_disabled": "#5d6169", "icon_soft": "#a3a7b0",
    "canvas": "#131416", "panel": "#1b1c1f", "status": "#1b1c1f",
    "tab_bg": "#222326", "tab_sel": "#303237", "tab_hover": "#2a2c30",
    "thumb_sel": "#1f3b63", "thumb_hover": "#2a2c30", "thumb_text": "#c9ccd2", "thumb_sel_text": "#9cc3ff",
    "thumb_frame": "#3a3c42", "accent": "#3b82f6", "accent_text": "#ffffff", "swatch_ring": "#6b7079",
    "tooltip_bg": "#e6e7ea", "tooltip_text": "#111827",
    "banner_bg": "#1a2638", "banner_border": "#2c4468", "banner_text": "#cfe0ff",
}

MODES = ("system", "light", "dark")
current = LIGHT


def system_is_dark():
    app = QGuiApplication.instance()
    try:
        return app is not None and app.styleHints().colorScheme() == Qt.ColorScheme.Dark
    except AttributeError:
        return False


def resolve(mode):
    if mode == "dark":
        return DARK
    if mode == "light":
        return LIGHT
    return DARK if system_is_dark() else LIGHT


def palette(t):
    p = QPalette()
    c = lambda k: QColor(t[k])
    for group in (QPalette.Active, QPalette.Inactive):
        p.setColor(group, QPalette.Window, c("window"))
        p.setColor(group, QPalette.WindowText, c("text"))
        p.setColor(group, QPalette.Base, c("base"))
        p.setColor(group, QPalette.AlternateBase, c("alt_base"))
        p.setColor(group, QPalette.Text, c("text"))
        p.setColor(group, QPalette.Button, c("toolbar"))
        p.setColor(group, QPalette.ButtonText, c("text"))
        p.setColor(group, QPalette.BrightText, QColor("#ffffff"))
        p.setColor(group, QPalette.Highlight, c("accent"))
        p.setColor(group, QPalette.HighlightedText, c("accent_text"))
        p.setColor(group, QPalette.ToolTipBase, c("tooltip_bg"))
        p.setColor(group, QPalette.ToolTipText, c("tooltip_text"))
        p.setColor(group, QPalette.PlaceholderText, c("muted"))
        p.setColor(group, QPalette.Link, c("accent"))
        p.setColor(group, QPalette.Light, c("border") if t is DARK else QColor("#ffffff"))
        p.setColor(group, QPalette.Midlight, c("border"))
        p.setColor(group, QPalette.Mid, c("thumb_frame"))
        p.setColor(group, QPalette.Dark, c("canvas") if t is DARK else QColor("#9ca3af"))
        p.setColor(group, QPalette.Shadow, QColor("#000000"))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        p.setColor(QPalette.Disabled, role, c("icon_disabled"))
    p.setColor(QPalette.Disabled, QPalette.Base, c("window"))
    p.setColor(QPalette.Disabled, QPalette.Button, c("window"))
    p.setColor(QPalette.Disabled, QPalette.Window, c("window"))
    return p


def apply(app, mode):
    """Activate a theme ('system' | 'light' | 'dark'). Returns the colour set now in use."""
    global current
    try:  # Qt 6.8+: also makes Windows draw dark/light title bars to match.
        # Set first: in "system" mode this clears any override so we read Windows' own setting.
        app.styleHints().setColorScheme({"dark": Qt.ColorScheme.Dark, "light": Qt.ColorScheme.Light}.get(
            mode, Qt.ColorScheme.Unknown))
    except AttributeError:
        pass
    t = resolve(mode)
    current = t
    app.setPalette(palette(t))
    return t
