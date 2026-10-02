"""Focus guard: notices when a distracting app or site stays in front during focus, and nudges you."""
import os
import time

from PySide6.QtCore import QObject, QPropertyAnimation, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QPen
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from . import win32
from .pages import clock_text
from .pill import FLAGS, floating
from .theme import P, font
from .widgets import label, painter

BROWSERS = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "opera_gx.exe", "vivaldi.exe",
            "arc.exe", "waterfox.exe", "librewolf.exe", "zen.exe", "floorp.exe", "iexplore.exe", "chromium.exe"}
RENUDGE = 90  # seconds before nudging again about the same thing


def classify(exe, title, apps, sites):
    """The name of the distraction in front, or None."""
    stem = exe[:-4] if exe.endswith(".exe") else exe
    for app in apps:
        a = app.strip().lower()
        if a and (a == exe or a == stem or a.removesuffix(".exe") == stem):
            return app.strip()
    if exe in BROWSERS:
        t = title.lower()
        for site in sites:
            s = site.strip().lower()
            if len(s) >= 3 and s in t:
                return site.strip()
    return None


class FocusGuard(QObject):
    def __init__(self, ctl):
        super().__init__()
        self.ctl = ctl
        self.match, self.since, self.hwnd, self.last_nudge = None, 0.0, None, -RENUDGE
        self.allowed, self.session = set(), None
        self._t = QTimer(self, interval=1000)
        self._t.timeout.connect(self.check)
        self._t.start()

    def check(self):
        s, t = self.ctl.s, self.ctl.timer
        if (t.phase, t.started) != self.session:  # a new focus session forgets earlier "allow"s
            self.session = (t.phase, t.started)
            self.allowed.clear()
        if not (s["guard"] and s["mode"] == "advanced" and t.running and t.phase == "focus"):
            self.match = None
            return
        info = win32.foreground()
        if not info or info[3] == os.getpid():
            self.match = None
            return
        hwnd, exe, title = info[:3]
        what = classify(exe, title, s["guard_apps"], s["guard_sites"])
        if not what or what in self.allowed:
            self.match = None
            return
        now = time.monotonic()
        if what != self.match:
            self.match, self.since, self.hwnd = what, now, hwnd
            return
        if now - self.since >= s["guard_grace"] and now - self.last_nudge >= RENUDGE:
            self.last_nudge = now
            t.distractions += 1
            self.ctl.nudge.show_nudge(what, hwnd)

    def allow(self, what):
        self.allowed.add(what)


class Nudge(QWidget):
    def __init__(self, ctl):
        super().__init__(None, FLAGS)
        floating(self)
        self.ctl, self.what, self.hwnd = ctl, None, None
        self.setFixedWidth(384)
        self.auto_hide = QTimer(self, singleShot=True, interval=15000)
        self.auto_hide.timeout.connect(self.hide)
        self.fade = QPropertyAnimation(self, b"windowOpacity", self)
        self.fade.setDuration(220)
        v = QVBoxLayout(self)
        v.setContentsMargins(20, 16, 16, 14)
        v.setSpacing(4)
        head = QHBoxLayout()
        icon = label("🍅")
        icon.setFont(font(16))
        self.title = label("Still focusing?")
        self.title.setFont(font(11, 600))
        head.addWidget(icon)
        head.addWidget(self.title, 1)
        v.addLayout(head)
        self.body = label("", "muted", wrap=True)
        v.addWidget(self.body)
        v.addSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(6)
        back = QPushButton("Back to focus")
        back.setObjectName("primary")
        back.setToolTip("Minimize the distracting window")
        back.clicked.connect(self._back)
        allow = QPushButton("Allow this session")
        allow.clicked.connect(self._allow)
        pause = QPushButton("Pause")
        pause.clicked.connect(self._pause)
        for b in (back, allow, pause):
            b.setCursor(Qt.PointingHandCursor)
            row.addWidget(b)
        v.addLayout(row)

    def show_nudge(self, what, hwnd):
        self.what, self.hwnd = what, hwnd
        t = self.ctl.timer
        task = self.ctl.active_task()
        on = f" on {task['title']}" if task else ""
        self.body.setText(f"{what} isn't part of this session. {clock_text(t.remaining)} of focus left{on}.")
        self.adjustSize()
        pill = self.ctl.pill
        if pill.isVisible():
            x, y = pill.x() + pill.width() - self.width(), pill.y() - self.height() - 10
        else:
            g = QGuiApplication.primaryScreen().availableGeometry()
            x, y = g.right() - self.width() - 16, g.bottom() - self.height() - 16
        g = QGuiApplication.primaryScreen().availableGeometry()
        self.move(max(g.left() + 8, x), y)
        self.setWindowOpacity(0)
        self.show()
        win32.set_topmost(int(self.winId()))
        self.fade.stop()
        self.fade.setStartValue(0.0)
        self.fade.setEndValue(1.0)
        self.fade.start()
        self.auto_hide.start()

    def _back(self):
        if self.hwnd:
            win32.minimize(self.hwnd)
        self.hide()

    def _allow(self):
        self.ctl.guard.allow(self.what)
        self.hide()

    def _pause(self):
        self.ctl.timer.pause()
        self.hide()

    def paintEvent(self, _e):
        p = painter(self)
        r = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        p.setPen(QPen(P.c("border"), 1))
        p.setBrush(P.c("surface"))
        p.drawRoundedRect(r, 12, 12)
        p.setPen(Qt.NoPen)
        p.setBrush(P.c("focus"))
        p.drawRoundedRect(QRectF(r.x() + 7, r.y() + 18, 3, r.height() - 36), 1.5, 1.5)
