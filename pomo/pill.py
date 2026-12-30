"""The taskbar pill: a live mini timer docked in the taskbar, and the card that appears when you hover it."""
import math
import re
import time

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFontMetrics, QGuiApplication, QPen
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from . import win32
from .pages import clock_text, hhmm
from .theme import G, P, alpha, font, icon_font, phase_color, phase_name
from .widgets import Chip, Dots, IconButton, label, painter

FLAGS = Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus
SHORT = {"focus": "FOCUS", "short": "BREAK", "long": "LONG BREAK"}


def floating(widget):
    widget.setAttribute(Qt.WA_TranslucentBackground)
    widget.setAttribute(Qt.WA_ShowWithoutActivating)


class Pill(QWidget):
    def __init__(self, ctl):
        super().__init__(None, FLAGS)
        floating(self)
        self.setAttribute(Qt.WA_Hover)
        self.setCursor(Qt.PointingHandCursor)
        self.ctl = ctl
        self.active = False  # pill mode is on (it may still be hidden behind a fullscreen app)
        self.hover = self.alerting = self.dragging = False
        self.press = None
        self.taskbar = None
        self.edge = 0  # physical x where the tray (and any widgets docked beside it) begins
        self.light = win32.light_taskbar()
        self._n = 0
        self.click_timer = QTimer(self, singleShot=True, interval=250)
        self.click_timer.timeout.connect(ctl.timer.toggle)
        self.maint = QTimer(self, interval=1000)
        self.maint.timeout.connect(self.maintain)
        self.pulse = QTimer(self, interval=40)
        self.pulse.timeout.connect(self.update)
        self.hover_timer = QTimer(self, singleShot=True, interval=450)
        self.hover_timer.timeout.connect(self._show_flyout)
        self.flyout = Flyout(ctl, self)
        self.buttons = win32.TaskbarButtons()
        self.stacking = win32.StackingWatch(self._stay_above)

    # -- mode -----------------------------------------------------------
    def start(self):
        self.active = True
        self.light = win32.light_taskbar()
        self.buttons.start()
        self.stacking.start()
        self.place()
        self.show()
        self.maint.start()
        self.maintain()

    def stop(self):
        self.active = False
        self._clear_alert()
        self.maint.stop()
        self.stacking.stop()
        self.buttons.stop()
        self.flyout.hide()
        self.hide()

    def alert(self):
        self.alerting = True
        self.pulse.start()

    def _clear_alert(self):
        self.alerting = False
        self.pulse.stop()
        self.update()

    def refresh(self):
        if self.active and not self.dragging:
            w = self._content_width()
            if w != self.width():
                self.place()
        self.update()
        if self.flyout.isVisible():
            self.flyout.refresh()

    # -- geometry -------------------------------------------------------
    @staticmethod
    def _dpr():
        return QGuiApplication.primaryScreen().devicePixelRatio()

    def _content_width(self):
        t = self.ctl.timer
        widest = re.sub(r"\d", "0", clock_text(t.remaining))  # digits vary; keep the width steady
        w = max(QFontMetrics(font(7.5, 600)).horizontalAdvance(SHORT[t.phase]),
                QFontMetrics(font(11, 600, display=True)).horizontalAdvance(widest))
        return int(10 + 20 + 9 + w + 14)

    def place(self):
        dpr = self._dpr()
        info = win32.taskbar_info()
        if info:
            (l, t, r, b), edge, widgets = info
        else:  # no taskbar found: sit in the bottom-right corner
            g = QGuiApplication.primaryScreen().geometry()
            l, r, b = 0, int(g.right() * dpr), int(g.bottom() * dpr)
            t, edge, widgets = b - int(48 * dpr), r - int(300 * dpr), []
        self.taskbar, self.edge = (l, t, r, b), edge
        w, h = self._content_width(), int(max(28, (b - t) / dpr - 8))
        # Measured from the tray and its widgets, not the screen edge: they move whenever the tray resizes.
        gap = self.ctl.s["pill_gap"]
        right = edge - (gap if gap is not None else 8 * dpr)
        x = max(l, right - w * dpr)
        # Never cover an icon or another app's widget: take the closest gap that fits.
        spot = win32.nearest_free(x, w * dpr, l, edge, self.buttons.spans + widgets)
        x = x if spot is None else spot
        self.setFixedSize(w, h)
        self.move(int(x / dpr), int((t + ((b - t) - h * dpr) / 2) / dpr))

    def maintain(self):
        """Once a second: hide for fullscreen apps, follow the taskbar, stay above it."""
        if not self.active:
            return
        self._n += 1
        if self._n % 10 == 0:
            self.light = win32.light_taskbar()
        if win32.fullscreen_app_running():
            if self.isVisible():
                self.hide()
                self.flyout.hide()
            return
        if not self.isVisible():
            self.show()
        if not self.dragging:
            self.place()
        win32.set_topmost(int(self.winId()))

    def _stay_above(self):
        """Clicking the taskbar raises it over the pill; come straight back up instead of blinking out."""
        if self.active and self.isVisible() and win32.behind_taskbar(int(self.winId())):
            win32.set_topmost(int(self.winId()))

    # -- painting -------------------------------------------------------
    def paintEvent(self, _e):
        p = painter(self)
        t = self.ctl.timer
        r = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        color = phase_color(t.phase, dark=not self.light)  # follows the taskbar, not the app theme
        ink = QColor("#1a1a1a") if self.light else QColor("#ffffff")
        if self.alerting:
            k = (math.sin(time.monotonic() * 5) + 1) / 2
            bg = alpha(color, .45 + .4 * k)
        elif self.light:
            bg = QColor(0, 0, 0, 30 if self.hover else 16)
        else:
            bg = QColor(255, 255, 255, 44 if self.hover else 28)
        p.setPen(Qt.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(r, 6, 6)

        d = 20
        ring = QRectF(10, (r.height() - d) / 2 + .5, d, d)
        p.setPen(QPen(alpha(ink, .22), 2.4))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(ring)
        prog = t.progress()
        if prog > 0:
            p.setPen(QPen(ink if self.alerting else color, 2.4, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(ring, 90 * 16, -int(prog * 360 * 16))
        p.setPen(alpha(ink, .9 if t.running else .65))
        p.setFont(icon_font(8))
        p.drawText(ring.translated(0 if t.running else .5, 0), Qt.AlignCenter, G.PAUSE if t.running else G.PLAY)

        x = ring.right() + 9
        p.setFont(font(7.5, 600))
        p.setPen(ink if self.alerting else color)
        p.drawText(QRectF(x, 0, r.width() - x, r.height() * .47), Qt.AlignLeft | Qt.AlignBottom, SHORT[t.phase])
        p.setFont(font(11, 600, display=True))
        p.setPen(ink if t.running or self.alerting else alpha(ink, .62))
        p.drawText(QRectF(x, r.height() * .45, r.width() - x, r.height() * .5), Qt.AlignLeft | Qt.AlignTop,
                   clock_text(t.remaining))

    # -- mouse ----------------------------------------------------------
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.press = (e.globalPosition().x(), self.x())
            self.buttons.refresh()  # know where the icons are by the time a drag is dropped
            self.dragging = False

    def mouseMoveEvent(self, e):
        if not self.press or not e.buttons() & Qt.LeftButton:
            return
        dx = e.globalPosition().x() - self.press[0]
        if not self.dragging and abs(dx) <= 4:
            return
        self.dragging = True
        self.flyout.hide()
        dpr, (l, _t, r, _b) = self._dpr(), self.taskbar
        self.move(int(max(l / dpr, min(self.press[1] + dx, r / dpr - self.width()))), self.y())

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        self.press = None
        if self.dragging:
            self.dragging = False
            for _ in range(2):  # dropped on an icon, a widget or the tray: slide beside it, and remember that spot
                self.ctl.s["pill_gap"] = max(0, int(self.edge - (self.x() + self.width()) * self._dpr()))
                self.place()
            self.ctl.s.save()
            return
        self._clear_alert()
        if self.click_timer.isActive():  # second click of a double-click
            self.click_timer.stop()
            self.ctl.show_window()
        else:
            self.click_timer.start()

    def contextMenuEvent(self, e):
        self.flyout.hide()
        self.ctl.menu(self, pill=True).exec(e.globalPos())

    def enterEvent(self, _e):
        self.hover = True
        self._clear_alert()
        self.hover_timer.start()
        self.flyout.hide_timer.stop()

    def leaveEvent(self, _e):
        self.hover = False
        self.hover_timer.stop()
        self.flyout.schedule_hide()
        self.update()

    def _show_flyout(self):
        if self.isVisible() and not self.dragging and self.press is None:
            self.flyout.show_for(self)

    def reset_position(self):
        self.ctl.s["pill_gap"] = None
        self.ctl.s.save()
        self.place()


class Flyout(QWidget):
    """Hover card above the pill: what you're on, how long is left, and quick controls."""

    def __init__(self, ctl, pill):
        super().__init__(None, FLAGS)
        floating(self)
        self.ctl, self.pill = ctl, pill
        self.hide_timer = QTimer(self, singleShot=True, interval=350)
        self.hide_timer.timeout.connect(self.hide)
        self.live = QTimer(self, interval=500)
        self.live.timeout.connect(self.refresh)
        self.setFixedWidth(272)
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 14, 14, 12)
        v.setSpacing(4)
        self.title = label("")
        self.title.setFont(font(10.5, 600))
        self.sub = label("", "muted")
        self.sub.setFont(font(9))
        v.addWidget(self.title)
        v.addWidget(self.sub)
        v.addSpacing(4)
        self.dots = Dots()
        self.dots.setFixedWidth(80)
        v.addWidget(self.dots, 0, Qt.AlignLeft)
        v.addSpacing(4)
        row = QHBoxLayout()
        row.setSpacing(2)
        self.play = IconButton(G.PLAY, 36, 15, "Start / pause", color="text")
        self.play.clicked.connect(ctl.timer.toggle)
        reset = IconButton(G.RESET, 36, 15, "Restart this phase")
        reset.clicked.connect(ctl.timer.reset)
        skip = IconButton(G.SKIP, 36, 15, "Skip")
        skip.clicked.connect(ctl.timer.skip)
        plus = Chip("5 min", G.ADD)
        plus.setToolTip("Add 5 minutes")
        plus.clicked.connect(lambda: ctl.timer.extend(5))
        opener = IconButton(G.OPEN, 36, 15, "Open Pomodoro")
        opener.clicked.connect(ctl.show_window)
        for w in (self.play, reset, skip, plus):
            row.addWidget(w)
        row.addStretch()
        row.addWidget(opener)
        v.addLayout(row)

    def refresh(self):
        t = self.ctl.timer
        task = self.ctl.active_task()
        simple = self.ctl.s["mode"] != "advanced"
        self.title.setText(task["title"] if task else phase_name(t.phase) if simple else "No task selected")
        bits = ([] if simple else [phase_name(t.phase)]) + [f"{clock_text(t.remaining)} left"]
        if t.running:
            bits.append(f"ends {hhmm(t.end)}")
        elif not t.fresh:
            bits.append("paused")
        self.sub.setText("  ·  ".join(bits))
        n = self.ctl.s["long_every"]
        self.dots.set(n, n if t.phase == "long" else min(t.cycle, n), phase_color(t.phase))
        self.play.set_glyph(G.PAUSE if t.running else G.PLAY)

    def show_for(self, pill):
        self.refresh()
        self.adjustSize()
        screen = QGuiApplication.primaryScreen().availableGeometry()
        x = max(screen.left() + 8, min(pill.x() + pill.width() - self.width(), screen.right() - self.width() - 8))
        self.move(x, pill.y() - self.height() - 10)
        self.show()
        win32.set_topmost(int(self.winId()))
        self.live.start()

    def schedule_hide(self):
        self.hide_timer.start()

    def hideEvent(self, e):
        self.live.stop()
        super().hideEvent(e)

    def enterEvent(self, _e):
        self.hide_timer.stop()

    def leaveEvent(self, _e):
        self.schedule_hide()

    def paintEvent(self, _e):
        p = painter(self)
        r = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        p.setPen(QPen(P.c("border"), 1))
        p.setBrush(P.c("surface"))
        p.drawRoundedRect(r, 12, 12)
        p.setPen(Qt.NoPen)
        p.setBrush(phase_color(self.ctl.timer.phase))
        p.drawRoundedRect(QRectF(r.x() + 7, r.y() + 16, 3, 34), 1.5, 1.5)
