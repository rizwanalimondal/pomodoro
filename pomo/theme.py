"""Themes, colors, fonts, icon glyphs, the stylesheet and the painted tomato.

`P` is the live palette. `apply()` rewrites it in place, so everything that paints reads the
current theme at paint time and a theme switch only needs a repaint and a new stylesheet.
"""
import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPalette, QPen, QPixmap, QRadialGradient

THEMES = {
    "Dark": dict(dark=True, bg="#18181a", surface="#212124", surface2="#2a2a2e", hover="#333338",
                 border="#2f2f34", text="#f2f2f5", muted="#9b9ba3", faint="#5f5f66"),
    "Light": dict(dark=False, bg="#f3f3f6", surface="#ffffff", surface2="#ebebf0", hover="#e0e0e7",
                  border="#dedee5", text="#1c1c1f", muted="#6b6b74", faint="#a6a6ae"),
    "Midnight": dict(dark=True, bg="#000000", surface="#0f0f11", surface2="#1a1a1d", hover="#242428",
                     border="#1f1f23", text="#f2f2f5", muted="#8e8e96", faint="#4c4c53"),
    "Nord": dict(dark=True, bg="#2e3440", surface="#353c4a", surface2="#3d4556", hover="#465062",
                 border="#3f4758", text="#eceff4", muted="#a5adbd", faint="#6c768a"),
    "Paper": dict(dark=False, bg="#f4efe6", surface="#fbf8f2", surface2="#ece5d8", hover="#e2d9c9",
                  border="#e0d7c6", text="#3a3127", muted="#7c7163", faint="#b0a594"),
}
MODES = ["Match Windows", *THEMES]

# accent -> (focus, short break, long break, over-estimate); the first three always stay distinguishable
ACCENTS = {
    "Tomato": ("#ff6b5b", "#4cd388", "#5aa9ff", "#ffb340"),
    "Ocean": ("#4f9dff", "#4cd388", "#b08cff", "#ffb340"),
    "Violet": ("#a47cff", "#4cd388", "#5aa9ff", "#ffb340"),
    "Mint": ("#34cf8f", "#5aa9ff", "#b08cff", "#ffb340"),
    "Amber": ("#ffad33", "#4cd388", "#5aa9ff", "#ff6b5b"),
    "Rose": ("#ff5c8d", "#4cd388", "#5aa9ff", "#ffb340"),
}
PHASE_NAMES = {"focus": "Focus", "short": "Short break", "long": "Long break"}


def mix(a, b, t):
    a, b = QColor(a), QColor(b)
    return QColor.fromRgbF(*(x + (y - x) * t for x, y in zip(a.getRgbF()[:3], b.getRgbF()[:3]))).name()


def deepen(hex_color, amount=.1):
    """A darker shade of an accent so it keeps its contrast on light backgrounds."""
    h, s, l, a = QColor(hex_color).getHslF()
    return QColor.fromHslF(max(0.0, h), s, max(.3, l - amount), a).name()


def _luminance(c):
    def lin(v):
        return v / 12.92 if v <= .03928 else ((v + .055) / 1.055) ** 2.4
    r, g, b = (lin(v) for v in QColor(c).getRgbF()[:3])
    return .2126 * r + .7152 * g + .0722 * b


def ink_on(color):
    """Black or white, whichever reads better on `color`."""
    lum = _luminance(color)
    return QColor("#18181a") if (lum + .05) / .05 >= 1.05 / (lum + .05) else QColor("#ffffff")


class Palette:
    def __init__(self):
        self.set("Dark", "Tomato")

    def set(self, name, accent):
        t = THEMES[name]
        self.name, self.dark, self.accent_name = name, t["dark"], accent if accent in ACCENTS else "Tomato"
        for k, v in t.items():
            setattr(self, k, v)
        self.raised = mix(self.surface, self.surface2, .55)
        colors = ACCENTS[self.accent_name]
        self.focus, self.short, self.long, self.over = colors if self.dark else map(deepen, colors)

    @property
    def accent(self):
        return self.focus

    def c(self, role, a=None):
        """QColor for a palette role ('text', 'focus', ...) or any color string."""
        col = QColor(getattr(self, role) if isinstance(role, str) and hasattr(self, role) else role)
        if a is not None:
            col.setAlphaF(a)
        return col

    def overlay(self, a):
        """A see-through tint that lightens a dark theme / darkens a light one."""
        return QColor(255, 255, 255, int(a * 255)) if self.dark else QColor(0, 0, 0, int(a * 200))


P = Palette()


def resolve(mode, system_dark):
    if mode == "Match Windows":
        return "Dark" if system_dark else "Light"
    return mode if mode in THEMES else "Dark"


def apply(mode, accent, system_dark):
    P.set(resolve(mode, system_dark), accent)


def phase_name(phase):
    return PHASE_NAMES[phase]


def phase_color(phase, dark=None):
    """Phase color for the current theme, or for a dark/light surface (the pill follows the taskbar)."""
    if dark is None or dark == P.dark:
        return QColor(getattr(P, phase))
    c = dict(zip(("focus", "short", "long"), ACCENTS[P.accent_name]))[phase]
    return QColor(c if dark else deepen(c))


CATEGORY_COLORS = {"productive": "#4cd388", "neutral": "#8e8e99", "distracting": "#ff8f5a"}


def cat_color(cat):
    """Time-tracking category colors: fixed meanings, independent of the accent."""
    c = CATEGORY_COLORS.get(cat, CATEGORY_COLORS["neutral"])
    return QColor(c if P.dark else deepen(c))


def accent_swatch(name):
    c = ACCENTS[name][0]
    return QColor(c if P.dark else deepen(c))


def alpha(color, a):
    c = QColor(color)
    c.setAlphaF(a)
    return c


class G:
    """Segoe Fluent Icons code points."""
    PLAY, PAUSE, RESET, SKIP = "", "", "", ""
    SETTINGS, PIN, PINNED = "", "", ""
    ADD, MINUS, LEFT, RIGHT, DOWN = "", "", "", "", ""
    TIMER, CLOCK, TASKS, STATS = "", "", "", ""
    VOLUME, MUTE, DELETE, EDIT = "", "", "", ""
    CHECK, CLOSE, MORE, SHIELD = "", "", "", ""
    EXPORT, KEYBOARD, MUSIC, TARGET = "", "", "", ""
    BELL, FOLDER, POWER, CIRCLE = "", "", "", ""
    OPEN = ""
    DAY = ""


def font(size, weight=400, display=False):
    f = QFont()
    f.setFamilies(["Segoe UI Variable Display" if display else "Segoe UI Variable Text", "Segoe UI"])
    f.setPointSizeF(size)
    f.setWeight(QFont.Weight(weight))
    return f


def icon_font(px):
    f = QFont()
    f.setFamilies(["Segoe Fluent Icons", "Segoe MDL2 Assets"])
    f.setPixelSize(px)
    return f


def fmt_minutes(secs):
    m = int(round(secs / 60))
    if m < 60:
        return f"{m}m"
    return f"{m // 60}h {m % 60:02d}m"


def stylesheet():
    input_bg = P.surface2 if P.dark else P.surface
    card_border = "none" if P.dark else f"1px solid {P.border}"
    handle = P.text if P.dark else "#ffffff"
    handle_border = "none" if P.dark else f"1px solid {P.faint}"
    on_accent = ink_on(P.focus).name()
    return f"""
* {{ outline: none; }}
QWidget {{ color: {P.text}; font-family: "Segoe UI Variable Text", "Segoe UI"; font-size: 10pt; }}
QWidget#window, QWidget#page, QScrollArea, QScrollArea > QWidget > QWidget {{ background: {P.bg}; }}
QFrame#card {{ background: {P.surface}; border-radius: 12px; border: {card_border}; }}
QLabel {{ background: transparent; border: none; }}
QLabel#h1 {{ font-family: "Segoe UI Variable Display", "Segoe UI"; font-size: 17pt; font-weight: 600; }}
QLabel#h2 {{ color: {P.muted}; font-size: 8.5pt; font-weight: 600; letter-spacing: 1px; }}
QLabel#muted {{ color: {P.muted}; }}
QLabel#faint {{ color: {P.faint}; font-size: 9pt; }}
QLineEdit, QPlainTextEdit, QKeySequenceEdit QLineEdit {{
    background: {input_bg}; border: 1px solid {P.border}; border-radius: 8px; padding: 6px 10px;
    selection-background-color: {P.focus}; selection-color: {on_accent};
}}
QLineEdit:focus, QPlainTextEdit:focus {{ border: 1px solid {P.faint}; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {P.hover}; border-radius: 3px; min-height: 30px; margin: 0 2px; }}
QScrollBar::handle:vertical:hover {{ background: {P.faint}; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ height: 0; background: none; }}
QScrollBar:horizontal {{ height: 0; }}
QMenu {{ background: {P.surface}; border: 1px solid {P.border}; border-radius: 10px; padding: 6px; }}
QMenu::item {{ padding: 7px 26px 7px 12px; border-radius: 6px; }}
QMenu::item:selected {{ background: {P.surface2}; }}
QMenu::item:disabled {{ color: {P.faint}; }}
QMenu::separator {{ height: 1px; background: {P.border}; margin: 5px 8px; }}
QMenu::indicator {{ width: 0; }}
QToolTip {{ background: {P.surface2}; color: {P.text}; border: 1px solid {P.border}; padding: 5px 8px; border-radius: 6px; }}
QSlider::groove:horizontal {{ height: 4px; background: {P.surface2 if P.dark else P.hover}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {P.focus}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {handle}; border: {handle_border}; width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; }}
QListWidget {{ background: transparent; border: none; }}
QListWidget::item {{ border: none; }}
QMessageBox {{ background: {P.surface}; }}
QPushButton {{ background: {P.surface2}; border: none; border-radius: 8px; padding: 7px 14px; }}
QPushButton:hover {{ background: {P.hover}; }}
QPushButton#danger {{ color: {"#ff8a80" if P.dark else "#c8372a"}; }}
QPushButton#primary {{ background: {P.focus}; color: {on_accent}; font-weight: 600; }}
QPushButton#primary:hover {{ background: {QColor(P.focus).lighter(110).name()}; }}
"""


def qpalette():
    pal = QPalette()
    for role, color in ((QPalette.Window, P.bg), (QPalette.Base, P.surface2), (QPalette.AlternateBase, P.surface),
                        (QPalette.Button, P.surface2), (QPalette.Text, P.text), (QPalette.WindowText, P.text),
                        (QPalette.ButtonText, P.text), (QPalette.ToolTipBase, P.surface2), (QPalette.ToolTipText, P.text),
                        (QPalette.PlaceholderText, P.faint), (QPalette.Highlight, P.focus),
                        (QPalette.HighlightedText, ink_on(P.focus).name())):
        pal.setColor(role, QColor(color))
    return pal


# -- the tomato ------------------------------------------------------------
def paint_tomato(p, r):
    s = r.width()
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    body = QRectF(r.x() + s * .06, r.y() + s * .2, s * .88, s * .76)
    g = QRadialGradient(body.center() + QPointF(-s * .14, -s * .14), s * .6)
    g.setColorAt(0, QColor("#ff8d7e"))
    g.setColorAt(1, QColor("#e1443a"))
    p.setPen(Qt.NoPen)
    p.setBrush(g)
    p.drawEllipse(body)
    p.setBrush(QColor(255, 255, 255, 80))
    p.drawEllipse(QRectF(body.x() + s * .17, body.y() + s * .14, s * .17, s * .1))
    cx, cy = r.x() + s * .5, r.y() + s * .25
    leaf = QPainterPath()
    for i in range(10):  # five-pointed leafy star, squashed flat
        a = -math.pi / 2 + i * math.pi / 5
        rad = s * (.27 if i % 2 == 0 else .08)
        pt = QPointF(cx + rad * math.cos(a), cy + rad * math.sin(a) * .5)
        leaf.moveTo(pt) if i == 0 else leaf.lineTo(pt)
    leaf.closeSubpath()
    p.setBrush(QColor("#43c072"))
    p.drawPath(leaf)
    p.setPen(QPen(QColor("#2f9d58"), max(1.0, s * .06), Qt.SolidLine, Qt.RoundCap))
    p.drawLine(QPointF(cx, cy), QPointF(cx + s * .04, r.y() + s * .05))
    p.restore()


def app_icon():
    icon = QIcon()
    for size in (16, 20, 24, 32, 40, 48, 64, 128, 256):
        pm = QPixmap(size, size)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        paint_tomato(p, QRectF(0, 0, size, size))
        p.end()
        icon.addPixmap(pm)
    return icon


def pie_icon(progress, color, running):
    """Tray icon: a shrinking wedge of time left, like a kitchen timer."""
    icon = QIcon()
    for size in (16, 20, 24, 32, 48):
        pm = QPixmap(size, size)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(1, 1, size - 2, size - 2)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 50))
        p.drawEllipse(r)
        c = QColor(color)
        if not running:
            c.setAlphaF(.55)
        p.setBrush(c)
        p.drawPie(r, 90 * 16, int(-(1 - progress) * 360 * 16))
        p.end()
        icon.addPixmap(pm)
    return icon
