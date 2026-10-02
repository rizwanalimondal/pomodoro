"""Custom painted widgets: buttons, the progress ring, toggles, steppers, nav and charts.

Colors are read from the live palette `P` at paint time, so a theme switch is just a repaint.
"""
import datetime as dt
import math

from PySide6.QtCore import QEasingCurve, QPoint, QPointF, QRectF, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QBrush, QColor, QConicalGradient, QFontMetrics, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QAbstractButton, QFrame, QHBoxLayout, QLabel, QMenu, QToolTip, QWidget

from .theme import ACCENTS, G, P, accent_swatch, alpha, fmt_minutes, font, icon_font, ink_on


def lerp_color(a, b, t):
    a, b = QColor(a), QColor(b)
    return QColor.fromRgbF(a.redF() + (b.redF() - a.redF()) * t, a.greenF() + (b.greenF() - a.greenF()) * t,
                           a.blueF() + (b.blueF() - a.blueF()) * t, a.alphaF() + (b.alphaF() - a.alphaF()) * t)


def painter(widget):
    p = QPainter(widget)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.TextAntialiasing)
    return p


class Anim(QVariantAnimation):
    def __init__(self, parent, on_value, ms=250, curve=QEasingCurve.OutCubic):
        super().__init__(parent)
        self.setDuration(ms)
        self.setEasingCurve(curve)
        self.valueChanged.connect(on_value)

    def go(self, start, end):
        self.stop()
        self.setStartValue(start)
        self.setEndValue(end)
        self.start()


class Button(QAbstractButton):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_Hover)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)


class IconButton(Button):
    """Round (or rounded) icon button. Colors are palette roles like 'muted' or any color string."""

    def __init__(self, glyph, size=34, px=16, tip="", color="muted", hover="text", shape="circle", parent=None):
        super().__init__(parent)
        self.glyph, self.px, self.shape = glyph, px, shape
        self.color, self.hover_color, self.tint = color, hover, None
        self.setFixedSize(size, size)
        self.setToolTip(tip)

    def set_glyph(self, glyph, tip=None):
        self.glyph = glyph
        if tip is not None:
            self.setToolTip(tip)
        self.update()

    def paintEvent(self, _e):
        p = painter(self)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        hover = self.underMouse()
        if hover or self.isDown():
            p.setPen(Qt.NoPen)
            p.setBrush(P.overlay(.13 if self.isDown() else .08))
            if self.shape == "circle":
                p.drawEllipse(r)
            else:
                p.drawRoundedRect(r, 8, 8)
        p.setPen(P.c(self.tint or (self.hover_color if hover else self.color)) if self.isEnabled() else P.c("faint"))
        p.setFont(icon_font(self.px))
        p.drawText(self.rect(), Qt.AlignCenter, self.glyph)


class PlayButton(Button):
    """The big round start/pause button."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(84, 84)
        self.playing = False
        self.color = P.c("focus")
        self._anim = Anim(self, self._set_color, 400)

    def _set_color(self, c):
        self.color = QColor(c)
        self.update()

    def set_color(self, c):
        if QColor(c) != self.color:
            self._anim.go(self.color, QColor(c))

    def set_playing(self, playing):
        self.playing = playing
        self.setToolTip("Pause  (Space)" if playing else "Start  (Space)")
        self.update()

    def paintEvent(self, _e):
        p = painter(self)
        c = QPointF(self.width() / 2, self.height() / 2)
        hover = self.underMouse()
        if hover:  # soft glow
            g = QRadialGradient(c, 42)
            g.setColorAt(.6, alpha(self.color, .35))
            g.setColorAt(1, alpha(self.color, 0))
            p.setPen(Qt.NoPen)
            p.setBrush(g)
            p.drawEllipse(c, 42, 42)
        fill = self.color.darker(112) if self.isDown() else self.color.lighter(108) if hover else self.color
        p.setPen(Qt.NoPen)
        p.setBrush(fill)
        p.drawEllipse(c, 32, 32)
        p.setPen(ink_on(self.color))
        p.setFont(icon_font(24))
        r = QRectF(self.rect()).translated(0 if self.playing else 2, 0)  # play glyph sits optically left
        p.drawText(r, Qt.AlignCenter, G.PAUSE if self.playing else G.PLAY)


class Ring(QWidget):
    """Progress ring with the time in the middle. Big jumps (reset, skip) animate smoothly."""
    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(260, 260)
        self.shown, self.color = 0.0, P.c("focus")
        self.time_text, self.sub_text, self.running = "25:00", "", False
        self._anim = Anim(self, self._set_progress, 600)
        self._color_anim = Anim(self, self._set_color, 400)

    def _set_progress(self, v):
        self.shown = v
        self.update()

    def _set_color(self, c):
        self.color = QColor(c)
        self.update()

    def set_state(self, progress, color, time_text, sub_text, running):
        if abs(progress - self.shown) > .02:
            self._anim.go(self.shown, progress)
        elif self._anim.state() != QVariantAnimation.Running:
            self.shown = progress
        if QColor(color) != self.color and self._color_anim.state() != QVariantAnimation.Running:
            self._color_anim.go(self.color, QColor(color))
        self.time_text, self.sub_text, self.running = time_text, sub_text, running
        self.update()

    def paintEvent(self, _e):
        p = painter(self)
        side = min(self.width(), self.height()) - 28
        r = QRectF((self.width() - side) / 2, (self.height() - side) / 2, side, side)
        p.setPen(QPen(P.overlay(.065), 12))
        p.drawEllipse(r)
        if self.shown > .001:
            grad = QConicalGradient(r.center(), 90)
            grad.setColorAt(0, self.color)
            grad.setColorAt(max(0.0, 1 - self.shown), self.color)
            grad.setColorAt(1, self.color.darker(150) if P.dark else self.color.lighter(135))
            p.setPen(QPen(QBrush(grad), 12, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(r, 90 * 16, -int(self.shown * 360 * 16))
            a = math.radians(90 - self.shown * 360)
            head = QPointF(r.center().x() + side / 2 * math.cos(a), r.center().y() - side / 2 * math.sin(a))
            if self.running:
                g = QRadialGradient(head, 18)
                g.setColorAt(0, alpha(self.color, .55))
                g.setColorAt(1, alpha(self.color, 0))
                p.setPen(Qt.NoPen)
                p.setBrush(g)
                p.drawEllipse(head, 18, 18)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 235))
            p.drawEllipse(head, 3.2, 3.2)
        p.setPen(P.c("muted") if self.sub_text.startswith("Paused") else P.c("text"))
        p.setFont(font(44, 300, display=True))
        tr = QRectF(r.x(), r.center().y() - 40, r.width(), 64)
        p.drawText(tr, Qt.AlignCenter, self.time_text)
        p.setPen(P.c("muted"))
        p.setFont(font(9.5))
        p.drawText(QRectF(r.x(), tr.bottom() - 2, r.width(), 22), Qt.AlignCenter, self.sub_text)

    def mouseReleaseEvent(self, e):
        side = min(self.width(), self.height()) - 28
        if (QPointF(e.position()) - QPointF(self.width() / 2, self.height() / 2)).manhattanLength() < side / 2:
            self.clicked.emit()


class Toggle(Button):
    def __init__(self, checked=False, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setFixedSize(42, 24)
        self.pos_ = 1.0 if checked else 0.0
        self._anim = Anim(self, self._set_pos, 180)
        self.toggled.connect(lambda on: self._anim.go(self.pos_, 1.0 if on else 0.0))

    def _set_pos(self, v):
        self.pos_ = v
        self.update()

    def paintEvent(self, _e):
        p = painter(self)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        on = P.c("focus")
        p.setPen(QPen(lerp_color(P.faint, on, self.pos_), 1))
        p.setBrush(lerp_color(P.surface2, on, self.pos_))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        d = r.height() - 8
        x = r.x() + 4 + self.pos_ * (r.width() - d - 8)
        p.setPen(Qt.NoPen)
        p.setBrush(lerp_color(P.muted, P.bg if P.dark else "#ffffff", self.pos_))
        p.drawEllipse(QRectF(x, r.y() + 4, d, d))


class Stepper(QWidget):
    changed = Signal(int)

    def __init__(self, value, lo, hi, suffix="", width=64, parent=None):
        super().__init__(parent)
        self.value, self.lo, self.hi, self.suffix = value, lo, hi, suffix
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.minus = IconButton(G.MINUS, 28, 11)
        self.plus = IconButton(G.ADD, 28, 11)
        self.label = QLabel()
        self.label.setAlignment(Qt.AlignCenter)
        self.label.setFixedWidth(width)
        for b, d in ((self.minus, -1), (self.plus, 1)):
            b.setAutoRepeat(True)
            b.setAutoRepeatDelay(350)
            b.setAutoRepeatInterval(60)
            b.clicked.connect(lambda _=False, d=d: self.step(d))
        lay.addWidget(self.minus)
        lay.addWidget(self.label)
        lay.addWidget(self.plus)
        self._show()

    def _show(self):
        self.label.setText(f"{self.value}{self.suffix}")
        self.minus.setEnabled(self.value > self.lo)
        self.plus.setEnabled(self.value < self.hi)

    def step(self, d):
        self.set_value(self.value + d, emit=True)

    def set_value(self, v, emit=False):
        v = max(self.lo, min(self.hi, v))
        if v != self.value:
            self.value = v
            self._show()
            if emit:
                self.changed.emit(v)

    def wheelEvent(self, e):
        self.step(1 if e.angleDelta().y() > 0 else -1)


class Dropdown(Button):
    changed = Signal(str)

    def __init__(self, options, value, width=150, parent=None):
        super().__init__(parent)
        self.options, self.value = list(options), value
        self.setFixedSize(width, 32)
        self.clicked.connect(self._open)

    def set_value(self, v):
        self.value = v
        self.update()

    def _open(self):
        m = QMenu(self)
        for o in self.options:
            a = m.addAction(("✓  " if o == self.value else "     ") + o)
            a.triggered.connect(lambda _=False, o=o: self._pick(o))
        m.exec(self.mapToGlobal(QPoint(0, self.height() + 4)))

    def _pick(self, o):
        if o != self.value:
            self.set_value(o)
            self.changed.emit(o)

    def paintEvent(self, _e):
        p = painter(self)
        r = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        p.setPen(QPen(P.c("border"), 1))
        p.setBrush(P.c("hover") if self.underMouse() else P.c("surface2"))
        p.drawRoundedRect(r, 8, 8)
        p.setPen(P.c("text"))
        p.setFont(font(10))
        p.drawText(r.adjusted(12, 0, -28, 0), Qt.AlignVCenter | Qt.AlignLeft, self.value)
        p.setPen(P.c("muted"))
        p.setFont(icon_font(10))
        p.drawText(r.adjusted(0, 0, -12, 0), Qt.AlignVCenter | Qt.AlignRight, G.DOWN)


class Swatches(QWidget):
    """A row of accent color dots to pick from."""
    changed = Signal(str)

    def __init__(self, value, parent=None):
        super().__init__(parent)
        self.names, self.value, self.hover = list(ACCENTS), value, -1
        self.setFixedSize(len(self.names) * 30 + 2, 30)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)

    def set_value(self, v):
        self.value = v
        self.update()

    def _index(self, x):
        i = int(x // 30)
        return i if 0 <= i < len(self.names) else -1

    def paintEvent(self, _e):
        p = painter(self)
        for i, name in enumerate(self.names):
            c = QPointF(16 + i * 30, 15)
            if name == self.value or i == self.hover:
                p.setPen(QPen(P.c("text") if name == self.value else P.c("faint"), 2))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(c, 12.5, 12.5)
            p.setPen(Qt.NoPen)
            p.setBrush(accent_swatch(name))
            p.drawEllipse(c, 9, 9)

    def mouseMoveEvent(self, e):
        i = self._index(e.position().x())
        if i != self.hover:
            self.hover = i
            self.setToolTip(self.names[i] if i >= 0 else "")
            self.update()

    def leaveEvent(self, _e):
        self.hover = -1
        self.update()

    def mousePressEvent(self, e):
        i = self._index(e.position().x())
        if i >= 0 and self.names[i] != self.value:
            self.set_value(self.names[i])
            self.changed.emit(self.value)


class Chip(Button):
    """Rounded pill with an optional icon glyph, used for the task picker, sound picker and +5."""

    def __init__(self, text="", glyph=None, max_width=260, parent=None):
        super().__init__(parent)
        self.text_, self.glyph, self.glyph_color, self.max_w = text, glyph, "muted", max_width
        self.trailing = None
        self.selected = None  # None = plain chip; True/False = segment in a Segmented control
        self.setFixedHeight(32)

    def set(self, text=None, glyph=None, glyph_color=None, trailing=None):
        if text is not None:
            self.text_ = text
        if glyph is not None:
            self.glyph = glyph
        if glyph_color is not None:
            self.glyph_color = glyph_color
        self.trailing = trailing
        self.updateGeometry()
        self.update()

    def sizeHint(self):
        fm = QFontMetrics(font(9.5))
        w = 36 + fm.horizontalAdvance(self.text_) + (22 if self.glyph else 0)  # 14px padding each side + slack
        if self.trailing:
            w += 12 + QFontMetrics(font(9)).horizontalAdvance(self.trailing)
        return QSize(min(self.max_w, w), 32)

    def paintEvent(self, _e):
        p = painter(self)
        r = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        p.setPen(Qt.NoPen)
        p.setBrush(P.c("surface2") if self.underMouse() or self.selected else P.c("surface"))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        x = r.x() + 14
        if self.glyph:
            p.setPen(P.c(self.glyph_color))
            p.setFont(icon_font(12))
            p.drawText(QRectF(x, r.y(), 16, r.height()), Qt.AlignCenter, self.glyph)
            x += 22
        right = r.right() - 14
        if self.trailing:
            p.setFont(font(9))
            tw = QFontMetrics(font(9)).horizontalAdvance(self.trailing)
            p.setPen(P.c("muted"))
            p.drawText(QRectF(right - tw, r.y(), tw, r.height()), Qt.AlignVCenter | Qt.AlignRight, self.trailing)
            right -= tw + 10
        p.setFont(font(9.5))
        p.setPen(P.c("muted") if self.selected is False else P.c("text"))
        text = QFontMetrics(font(9.5)).elidedText(self.text_, Qt.ElideRight, int(right - x))
        p.drawText(QRectF(x, r.y(), right - x, r.height()), Qt.AlignVCenter | Qt.AlignLeft, text)


class NavBar(QWidget):
    changed = Signal(int)

    def __init__(self, items, parent=None):
        super().__init__(parent)
        self.items, self.index, self.pos_ = items, 0, 0.0
        self.setFixedHeight(40)
        self.setCursor(Qt.PointingHandCursor)
        self._anim = Anim(self, self._set_pos, 220)

    def _set_pos(self, v):
        self.pos_ = v
        self.update()

    def set_index(self, i, animate=True):
        self.index = i
        if i < 0:
            self._anim.stop()
            self.pos_ = -1.0
            self.update()
        elif animate and self.pos_ >= 0:
            self._anim.go(self.pos_, float(i))
        else:
            self.pos_ = float(i)
            self.update()

    def mousePressEvent(self, e):
        i = max(0, min(len(self.items) - 1, int(e.position().x() / (self.width() / len(self.items)))))
        if i != self.index:
            self.set_index(i)
            self.changed.emit(i)

    def paintEvent(self, _e):
        p = painter(self)
        r = QRectF(self.rect())
        p.setPen(Qt.NoPen if P.dark else QPen(P.c("border"), 1))
        p.setBrush(P.c("surface"))
        p.drawRoundedRect(r.adjusted(.5, .5, -.5, -.5), 10, 10)
        seg = r.width() / len(self.items)
        p.setPen(Qt.NoPen)
        if self.index >= 0 or self.pos_ >= 0:  # -1 = nothing selected (a page outside the bar is open)
            p.setBrush(P.c("surface2"))
            p.drawRoundedRect(QRectF(self.pos_ * seg + 3, 3, seg - 6, r.height() - 6), 8, 8)
        for i, (glyph, label) in enumerate(self.items):
            sel = abs(self.pos_ - i) < .5
            fm = QFontMetrics(font(9.5, 600 if sel else 400))
            w = 18 + fm.horizontalAdvance(label)
            x = i * seg + (seg - w) / 2
            p.setPen(P.c("text") if sel else P.c("muted"))
            p.setFont(icon_font(13))
            p.drawText(QRectF(x, 0, 14, r.height()), Qt.AlignCenter, glyph)
            p.setFont(font(9.5, 600 if sel else 400))
            p.drawText(QRectF(x + 18, 0, w, r.height()), Qt.AlignVCenter | Qt.AlignLeft, label)


class Dots(QWidget):
    """Where you are in the cycle before the long break."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.total, self.filled, self.color = 4, 0, P.c("focus")
        self.setFixedHeight(14)

    def set(self, total, filled, color):
        self.total, self.filled, self.color = total, filled, QColor(color)
        self.setToolTip(f"{filled} of {total} focus sessions until the long break")
        self.update()

    def paintEvent(self, _e):
        p = painter(self)
        gap = 14
        x0 = (self.width() - (self.total - 1) * gap) / 2
        for i in range(self.total):
            c = QPointF(x0 + i * gap, self.height() / 2)
            if i < self.filled:
                p.setPen(Qt.NoPen)
                p.setBrush(self.color)
            else:
                p.setPen(QPen(P.c("faint"), 1.4))
                p.setBrush(Qt.NoBrush)
            p.drawEllipse(c, 3.6, 3.6)


class Card(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("card")


def label(text, kind=None, wrap=False):
    lab = QLabel(text)
    if kind:
        lab.setObjectName(kind)
    lab.setWordWrap(wrap)
    return lab


# -- charts ----------------------------------------------------------------
class BarChart(QWidget):
    def __init__(self, height=150, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(height)
        self.setMouseTracking(True)
        self.items, self.goal, self.color, self.hover = [], None, P.c("focus"), -1

    def set_data(self, items, color, goal=None):
        """items: [(x label, value, hover text, emphasised)]"""
        self.items, self.color, self.goal = items, QColor(color), goal
        self.update()

    def _geom(self):
        top, bottom = 24, 20
        n = max(1, len(self.items))
        slot = self.width() / n
        return top, self.height() - bottom, slot

    def paintEvent(self, _e):
        p = painter(self)
        if not self.items:
            return
        top, base, slot = self._geom()
        vmax = max([v for _, v, _, _ in self.items] + [self.goal or 0, 1])
        bw = max(2.0, min(26.0, slot * .62))
        p.setPen(QPen(P.overlay(.06), 1))
        p.drawLine(QPointF(0, base + .5), QPointF(self.width(), base + .5))
        for i, (lab, v, _tip, emph) in enumerate(self.items):
            x = i * slot + (slot - bw) / 2
            h = (base - top) * v / vmax
            p.setPen(Qt.NoPen)
            if v <= 0:
                p.setBrush(P.overlay(.08))
                p.drawRoundedRect(QRectF(x, base - 2, bw, 2), 1, 1)
            else:
                c = QColor(self.color)
                if not emph and i != self.hover:
                    c.setAlphaF(.62)
                p.setBrush(c)
                p.drawRoundedRect(QRectF(x, base - h, bw, h), min(4, bw / 2), min(4, bw / 2))
            if lab:
                p.setPen(P.c("text") if emph else P.c("faint"))
                p.setFont(font(8))
                p.drawText(QRectF(i * slot - 20, base + 3, slot + 40, 16), Qt.AlignHCenter | Qt.AlignTop, lab)
        if self.goal:
            y = base - (base - top) * self.goal / vmax
            p.setPen(QPen(P.overlay(.25), 1, Qt.DashLine))
            p.drawLine(QPointF(0, y), QPointF(self.width(), y))
            p.setPen(P.c("muted"))
            p.setFont(font(7.5))
            p.drawText(QRectF(0, y - 15, self.width() - 2, 14), Qt.AlignRight | Qt.AlignBottom, "goal")
        if 0 <= self.hover < len(self.items):
            tip = self.items[self.hover][2]
            p.setFont(font(8.5, 600))
            fm = QFontMetrics(font(8.5, 600))
            w = fm.horizontalAdvance(tip) + 16
            cx = self.hover * slot + slot / 2
            v = self.items[self.hover][1]
            y = max(0, base - (base - top) * v / vmax - 26)
            box = QRectF(max(0, min(self.width() - w, cx - w / 2)), y, w, 20)
            p.setPen(Qt.NoPen)
            p.setBrush(P.c("hover"))
            p.drawRoundedRect(box, 6, 6)
            p.setPen(P.c("text"))
            p.drawText(box, Qt.AlignCenter, tip)

    def mouseMoveEvent(self, e):
        _top, _base, slot = self._geom()
        i = int(e.position().x() / slot) if self.items else -1
        if i != self.hover:
            self.hover = i
            self.update()

    def leaveEvent(self, _e):
        self.hover = -1
        self.update()


class Heatmap(QWidget):
    """GitHub-style calendar of focus time per day."""

    def __init__(self, weeks=26, parent=None):
        super().__init__(parent)
        self.weeks, self.days, self.color = weeks, {}, P.c("focus")
        self.setMouseTracking(True)

    def set_data(self, days, color):
        self.days, self.color = days, QColor(color)
        self.update()

    def _layout(self):
        left, top = 26, 18
        cell = min(15.0, (self.width() - left) / self.weeks)
        today = dt.date.today()
        start = today - dt.timedelta(days=today.weekday() + 7 * (self.weeks - 1))
        return left, top, cell, start, today

    def _level(self, secs):
        m = secs / 60
        return 0 if m < 1 else 1 if m < 30 else 2 if m < 90 else 3 if m < 180 else 4

    def _fill(self, level):
        if level == 0:
            return P.overlay(.06)
        return alpha(self.color, (.28, .5, .75, 1.0)[level - 1])

    def paintEvent(self, _e):
        p = painter(self)
        left, top, cell, start, today = self._layout()
        gap = max(2.0, cell * .18)
        p.setFont(font(7.5))
        p.setPen(P.c("faint"))
        for row, name in ((0, "Mon"), (2, "Wed"), (4, "Fri")):
            p.drawText(QRectF(0, top + row * cell, left - 4, cell), Qt.AlignVCenter | Qt.AlignLeft, name)
        last_month = None
        for w in range(self.weeks):
            monday = start + dt.timedelta(days=7 * w)
            if monday.month != last_month and monday.day <= 7:
                p.setPen(P.c("faint"))
                p.drawText(QRectF(left + w * cell, 0, 40, top - 4), Qt.AlignLeft | Qt.AlignBottom, monday.strftime("%b"))
            last_month = monday.month
            for d in range(7):
                day = monday + dt.timedelta(days=d)
                if day > today:
                    continue
                p.setPen(Qt.NoPen)
                p.setBrush(self._fill(self._level(self.days.get(day, 0))))
                p.drawRoundedRect(QRectF(left + w * cell, top + d * cell, cell - gap, cell - gap), 2.5, 2.5)
        y = top + 7 * cell + 6
        x = self.width() - 5 * (cell - gap + 3) - 34
        p.setPen(P.c("faint"))
        p.drawText(QRectF(x - 34, y, 30, cell), Qt.AlignVCenter | Qt.AlignRight, "Less")
        for lvl in range(5):
            p.setPen(Qt.NoPen)
            p.setBrush(self._fill(lvl))
            p.drawRoundedRect(QRectF(x + lvl * (cell - gap + 3), y, cell - gap, cell - gap), 2.5, 2.5)
        p.setPen(P.c("faint"))
        p.drawText(QRectF(x + 5 * (cell - gap + 3) + 2, y, 34, cell), Qt.AlignVCenter | Qt.AlignLeft, "More")

    def sizeHint(self):
        return QSize(360, int(18 + 7 * 15 + 30))

    def resizeEvent(self, e):
        cell = min(15.0, (self.width() - 26) / self.weeks)  # height follows the cell size the width allows
        self.setFixedHeight(int(18 + 8 * cell + 10))
        super().resizeEvent(e)

    def mouseMoveEvent(self, e):
        left, top, cell, start, today = self._layout()
        w, d = int((e.position().x() - left) // cell), int((e.position().y() - top) // cell)
        if 0 <= w < self.weeks and 0 <= d < 7:
            day = start + dt.timedelta(days=7 * w + d)
            if day <= today:
                secs = self.days.get(day, 0)
                QToolTip.showText(e.globalPosition().toPoint(),
                                  f"{day.strftime('%a, %b %d')}  ·  {fmt_minutes(secs) if secs else 'no focus'}", self)
                return
        QToolTip.hideText()


class RowBars(QWidget):
    """Labelled horizontal bars (top tasks)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows, self.color = [], P.c("focus")

    def set_data(self, rows, color):
        """rows: [(label, value, value text)]"""
        self.rows, self.color = rows, QColor(color)
        self.setFixedHeight(max(1, len(self.rows)) * 38)
        self.update()

    def paintEvent(self, _e):
        p = painter(self)
        if not self.rows:
            p.setPen(P.c("faint"))
            p.setFont(font(9.5))
            p.drawText(self.rect(), Qt.AlignCenter, "Nothing logged this week yet")
            return
        vmax = max(v for _, v, _ in self.rows) or 1
        fm = QFontMetrics(font(9.5))
        for i, (lab, v, txt) in enumerate(self.rows):
            y = i * 38
            p.setPen(P.c("text"))
            p.setFont(font(9.5))
            tw = QFontMetrics(font(9)).horizontalAdvance(txt)
            p.drawText(QRectF(0, y, self.width() - tw - 12, 20), Qt.AlignVCenter | Qt.AlignLeft,
                       fm.elidedText(lab, Qt.ElideRight, self.width() - tw - 16))
            p.setPen(P.c("muted"))
            p.setFont(font(9))
            p.drawText(QRectF(0, y, self.width(), 20), Qt.AlignVCenter | Qt.AlignRight, txt)
            p.setPen(Qt.NoPen)
            p.setBrush(P.overlay(.06))
            p.drawRoundedRect(QRectF(0, y + 24, self.width(), 5), 2.5, 2.5)
            p.setBrush(self.color)
            p.drawRoundedRect(QRectF(0, y + 24, max(5.0, self.width() * v / vmax), 5), 2.5, 2.5)
