"""App shell: main window, tray icon, global hotkeys, single instance, and the controller wiring it together."""
import datetime as dt
import getpass
import os
import sys
import time
import traceback
from ctypes import wintypes as wt

from PySide6.QtCore import QByteArray, QEvent, QObject, QPropertyAnimation, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QKeySequence, QPalette, QShortcut
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QApplication, QGraphicsOpacityEffect, QHBoxLayout, QMenu, QStackedWidget,
                               QSystemTrayIcon, QVBoxLayout, QWidget)

from . import theme, win32
from .audio import Sounds
from .core import APPDIR, Settings, Timer
from .guard import FocusGuard, Nudge
from .daypage import DayPage
from .pages import SettingsPage, StatsPage, TasksPage, TimerPage, clock_text
from .pill import Pill
from .store import Store
from .tracker import Tracker
from .theme import G, P, app_icon, phase_color, phase_name, pie_icon
from .widgets import IconButton, NavBar

HOTKEYS = {1: "hk_toggle", 2: "hk_skip", 3: "hk_show"}


class MainWindow(QWidget):
    hotkey = Signal(int)

    def __init__(self, ctl):
        super().__init__()
        self.ctl = ctl
        self.setObjectName("window")
        self.setWindowTitle("Pomodoro")
        self.setWindowIcon(ctl.icon)
        self.setMinimumSize(380, 640)
        self.resize(404, 712)
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 0)
        v.setSpacing(12)
        top = QHBoxLayout()
        top.setSpacing(6)
        self.nav = NavBar([(G.TIMER, "Timer"), (G.TASKS, "Tasks"), (G.DAY, "Day"), (G.STATS, "Stats")])
        self.nav.changed.connect(self.show_page)
        self.back = IconButton(G.LEFT, 40, 15, "Back to the timer", shape="rounded")
        self.back.clicked.connect(lambda: self.go(self.last_page))
        self.back.hide()
        self.gear = IconButton(G.SETTINGS, 40, 15, "Settings  (Ctrl+,)", shape="rounded")
        self.gear.clicked.connect(lambda: self.go(self.last_page if self.stack.currentIndex() == 4 else 4))
        self.pin = IconButton(G.PIN, 40, 15, "Keep on top", shape="rounded")
        self.pin.clicked.connect(lambda: ctl.set_setting("on_top", not ctl.s["on_top"]))
        self.last_page = 0
        top.addWidget(self.back)
        top.addWidget(self.nav, 1)
        top.addStretch()  # takes the nav's place in simple mode
        top.addWidget(self.gear)
        top.addWidget(self.pin)
        v.addLayout(top)
        self.stack = QStackedWidget()
        self.timer_page, self.tasks_page, self.day_page = TimerPage(ctl), TasksPage(ctl), DayPage(ctl)
        self.stats_page, self.settings_page = StatsPage(ctl), SettingsPage(ctl)
        self.pages = [self.timer_page, self.tasks_page, self.day_page, self.stats_page, self.settings_page]
        for p in self.pages:
            self.stack.addWidget(p)
        v.addWidget(self.stack, 1)
        for keys, fn in (("Space", ctl.timer.toggle), ("R", ctl.timer.reset), ("S", ctl.timer.skip),
                         ("Escape", ctl.minimize), ("Ctrl+1", lambda: self.go(0)), ("Ctrl+2", lambda: self.go(1)),
                         ("Ctrl+3", lambda: self.go(2)), ("Ctrl+4", lambda: self.go(3)), ("Ctrl+5", lambda: self.go(4)),
                         ("Ctrl+,", lambda: self.go(4)), ("Ctrl+N", self._new_task)):
            QShortcut(QKeySequence(keys), self, fn)

    def go(self, i):
        if not self.ctl.advanced and i in (1, 2, 3):  # those tabs only exist in advanced mode
            return
        self.nav.set_index(i if i < 4 else -1)
        self.show_page(i)

    def apply_mode(self, advanced):
        self.nav.setVisible(advanced)
        self.timer_page.apply_mode(advanced)
        self.settings_page.apply_mode(advanced)
        self.setMinimumSize(*((380, 640) if advanced else (340, 540)))
        if not advanced and self.stack.currentIndex() in (1, 2, 3):
            self.go(0)
        if not advanced and self.last_page in (1, 2, 3):
            self.last_page = 0
        self.back.setVisible(not advanced and self.stack.currentIndex() == 4)

    def _new_task(self):
        self.go(1)
        self.tasks_page.input.setFocus()

    def show_page(self, i):
        if i == self.stack.currentIndex():
            return
        self.stack.setCurrentIndex(i)
        if i != 4:
            self.last_page = i
        self.gear.tint = "text" if i == 4 else None
        self.gear.update()
        self.back.setVisible(not self.ctl.advanced and i == 4)
        page = self.pages[i]
        if hasattr(page, "refresh"):
            page.refresh()
        effect = QGraphicsOpacityEffect(page)
        page.setGraphicsEffect(effect)
        anim = QPropertyAnimation(effect, b"opacity", page)
        anim.setDuration(160)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.finished.connect(lambda: page.setGraphicsEffect(None))
        anim.start(QPropertyAnimation.DeleteWhenStopped)
        self.ctl.s["page"] = i

    def showEvent(self, e):
        super().showEvent(e)
        self.style_titlebar()

    def style_titlebar(self):
        win32.style_titlebar(int(self.winId()), P.bg, P.muted, P.border, P.dark)

    def changeEvent(self, e):
        if e.type() == QEvent.WindowStateChange and self.isMinimized() and self.ctl.s["pill"]:
            QTimer.singleShot(0, self.ctl.minimize)
        super().changeEvent(e)

    def closeEvent(self, e):
        if self.ctl.quitting:
            e.accept()
            return
        e.ignore()
        if self.ctl.s["close_to_pill"]:
            self.ctl.minimize()
        else:
            self.ctl.quit()

    def nativeEvent(self, event_type, message):
        if bytes(event_type) == b"windows_generic_MSG":
            msg = wt.MSG.from_address(int(message))
            if msg.message == 0x0312:  # WM_HOTKEY
                self.hotkey.emit(int(msg.wParam))
                return True, 0
        return super().nativeEvent(event_type, message)


class Tray(QSystemTrayIcon):
    def __init__(self, ctl):
        super().__init__(ctl.icon, ctl)
        self.ctl, self.key = ctl, None
        self.menu_ = QMenu()
        self.menu_.aboutToShow.connect(lambda: (self.menu_.clear(), ctl.fill_menu(self.menu_)))
        self.setContextMenu(self.menu_)
        self.activated.connect(lambda reason: ctl.toggle_window() if reason == QSystemTrayIcon.Trigger else None)

    def refresh(self):
        t = self.ctl.timer
        key = (t.phase, t.running, t.fresh, round(t.progress() * 40))
        if key != self.key:
            self.key = key
            self.setIcon(self.ctl.icon if t.fresh and not t.running
                         else pie_icon(t.progress(), phase_color(t.phase, dark=not win32.light_taskbar()), t.running))
        task = self.ctl.active_task()
        tip = f"{phase_name(t.phase)}  ·  {clock_text(t.remaining)}" + ("" if t.running or t.fresh else "  (paused)")
        self.setToolTip(tip + (f"\n{task['title']}" if task else ""))

    def notify(self, title, body):
        shown = self.isVisible()
        if not shown:  # notifications ride on the tray icon, so show it briefly
            self.show()
            QTimer.singleShot(12000, lambda: self.setVisible(self.ctl.s["tray"]))
        self.showMessage(title, body, self.ctl.icon, 8000)


class Controller(QObject):
    tasks_changed = Signal()
    ambient_ready = Signal(str)

    def __init__(self, start_hidden=False):
        super().__init__()
        self.quitting, self._previewing, self._task, self._last_sec = False, False, None, None
        self.hotkey_errors = []
        self.icon = app_icon()
        self.s = Settings(APPDIR)
        self.win = None
        self.apply_theme()  # before any widget exists, so everything is built in the right colors
        self.store = Store(os.path.join(APPDIR, "pomodoro.db"))
        self.store.prune_activity(self.s["track_days"])
        self.tracker = Tracker(self)
        self.sounds = Sounds(os.path.join(APPDIR, "sounds"))
        self.sounds.on_ready = self.ambient_ready.emit
        self.timer = Timer(self.s, self.store)
        self.timer.task_id = lambda: self.s["active_task"] if self.advanced else None
        if self.s["active_task"] is not None and not self.store.task(self.s["active_task"]):
            self.s["active_task"] = None

        self.win = MainWindow(self)
        self.pill = Pill(self)
        self.tray = Tray(self)
        self.nudge = Nudge(self)
        self.guard = FocusGuard(self)
        self.preview_timer = QTimer(self, singleShot=True)
        self.preview_timer.timeout.connect(self._end_preview)

        self.timer.changed.connect(self.on_changed)
        self.timer.ticked.connect(self.on_tick)
        self.timer.finished.connect(self.on_finished)
        self.timer.logged.connect(self.on_data)
        self.tasks_changed.connect(self.on_data)
        self.ambient_ready.connect(self._ambient_ready)
        self.win.hotkey.connect(self.on_hotkey)

        self.timer.restore(self.s["state"])
        self._place_window()
        self.tray.setVisible(self.s["tray"])
        self.autosave = QTimer(self, interval=30000)
        self.autosave.timeout.connect(self.save_state)
        self.autosave.start()
        # "Match Windows" switches live: Qt's signal when it fires, plus a cheap registry check as backup
        self.theme_watch = QTimer(self, interval=3000)
        self.theme_watch.timeout.connect(self._check_system_theme)
        self.theme_watch.start()
        QGuiApplication.styleHints().colorSchemeChanged.connect(lambda _: self._check_system_theme())
        self.sounds.prefetch([self.s["tone_focus_end"], self.s["tone_break_end"], self.s["ambient"]])
        self.win.apply_mode(self.advanced)
        page = self.s["page"] if self.s["page"] in range(5) else 0
        self.win.go(page if self.advanced or page in (0, 4) else 0)
        if start_hidden:
            self.minimize(initial=True)
        else:
            self.show_window()
        self.register_hotkeys()
        self.on_changed()

    # -- mode -----------------------------------------------------------
    @property
    def advanced(self):
        return self.s["mode"] == "advanced"

    def apply_mode(self):
        """Switch between simple and advanced. Saved settings aren't touched, so switching back restores everything."""
        adv = self.advanced
        self._task = None
        if not adv:
            self.tracker.close(time.time())
            self.nudge.hide()
        self.win.apply_mode(adv)
        self.update_ambient()
        self.on_changed()

    # -- data -----------------------------------------------------------
    def active_task(self):
        if not self.advanced:
            return None
        if self._task is None or self._task.get("id") != self.s["active_task"]:
            self._task = self.store.task(self.s["active_task"]) or {}
        return self._task or None

    def set_active_task(self, task_id):
        self.s["active_task"] = task_id
        self.s.save()
        self.tasks_changed.emit()

    def on_data(self):
        self._task = None
        for page in self.win.pages[:4]:
            if page is self.win.timer_page or page.isVisible():
                page.refresh()
        self.pill.refresh()
        self.tray.refresh()

    def go_page(self, i):
        self.show_window()
        self.win.go(i)

    # -- timer events ---------------------------------------------------
    def on_changed(self):
        self.win.timer_page.refresh()
        self.pill.refresh()
        self.tray.refresh()
        if self._previewing:  # starting/pausing the timer takes over from a sound preview
            self.preview_timer.stop()
            self._previewing = False
        self.update_ambient()
        self._title()
        self.save_state()

    def on_tick(self):
        self.win.timer_page.tick()
        self.pill.refresh()
        sec = int(self.timer.remaining)
        if sec != self._last_sec:
            self._last_sec = sec
            self.tray.refresh()
            self._title()

    def _title(self):
        t = self.timer
        self.win.setWindowTitle(f"{clock_text(t.remaining)}  ·  {phase_name(t.phase)}" if t.running or not t.fresh
                                else "Pomodoro")

    def on_finished(self, ended, nxt):
        s, t = self.s, self.timer
        self.sounds.tone(s["tone_focus_end"] if ended == "focus" else s["tone_break_end"], s["alert_volume"])
        task = self.active_task()
        on = f" on {task['title']}" if task else ""
        mins, kind = t.duration // 60, "long break" if nxt == "long" else "break"
        if ended == "focus":
            pomos = next(iter(self.store.daily(1).values()))[1]
            if pomos == s["goal"] and self.advanced:
                title, body = "Daily goal reached 🎉", f"That's {pomos} pomodoros today. Enjoy a {mins}-minute {kind}."
            else:
                title, body = "Focus session done 🍅", f"Nice work{on}. Time for a {mins}-minute {kind}."
            if not t.running:
                body += " Start it when you're ready."
        else:
            title, body = "Break's over", f"Ready for {mins} minutes of focus{on}?"
            if not t.running:
                body += " Press start when you are."
        if s["notify"]:
            self.tray.notify(title, body)
        if self.pill.active:
            self.pill.alert()
        elif self.win.isVisible() and s["bring_front"]:
            self.show_window()

    def on_hotkey(self, i):
        {1: self.timer.toggle, 2: self.timer.skip, 3: self.toggle_window}.get(i, lambda: None)()

    # -- sound ----------------------------------------------------------
    def ambient_playing(self):
        t, name = self.timer, self.s["ambient"]
        return (self.advanced and name != "Off" and t.running
                and (t.phase == "focus" or self.s["ambient_in_breaks"]))

    def update_ambient(self):
        if not self._previewing:
            self.sounds.ambient(self.s["ambient"] if self.ambient_playing() else None, self.s["ambient_volume"])

    def preview_ambient(self):
        """Picking a sound while the timer is stopped plays a few seconds of it."""
        if self.ambient_playing() or self.s["ambient"] == "Off":
            return
        self._previewing = True
        self.sounds.ambient(self.s["ambient"], self.s["ambient_volume"])
        self.preview_timer.start(6000)

    def _ambient_ready(self, _name):
        if self._previewing:
            self.preview_timer.start(5000)
        self.win.timer_page.refresh()

    def _end_preview(self):
        self._previewing = False
        self.update_ambient()

    # -- appearance -----------------------------------------------------
    def apply_theme(self):
        self._system_dark = win32.apps_dark()
        theme.apply(self.s["theme"], self.s["accent"], self._system_dark)
        app = QApplication.instance()
        app.setPalette(theme.qpalette())
        app.setStyleSheet(theme.stylesheet())
        if self.win is None:
            return
        self.win.style_titlebar()
        for page in self.win.pages[:4]:
            page.refresh()
        self.win.settings_page.sync()
        self.apply_on_top()
        self.tray.key = None
        self.tray.refresh()
        for w in QApplication.allWidgets():
            w.update()

    def _check_system_theme(self):
        if self.s["theme"] == "Match Windows" and win32.apps_dark() != self._system_dark:
            self.apply_theme()

    # -- settings -------------------------------------------------------
    def set_setting(self, key, value):
        self.s[key] = value
        self.s.save()
        if key == "mode":
            self.apply_mode()
        elif key in ("theme", "accent"):
            self.apply_theme()
        elif key in ("focus", "short", "long"):
            self.timer.apply_settings()
        elif key in ("long_every", "goal"):
            self.on_changed()
        elif key in ("ambient", "ambient_volume", "ambient_in_breaks"):
            self._previewing = False
            self.update_ambient()
            if key != "ambient_in_breaks":
                self.preview_ambient()
            self.win.timer_page.refresh()
            self.win.settings_page.sync()
        elif key == "on_top":
            self.apply_on_top()
        elif key == "tray":
            self.tray.setVisible(value)
        elif key == "pill" and not value and self.pill.active:
            self.show_window()
        elif key == "autostart":
            self.apply_autostart()
        elif key in ("hotkeys", *HOTKEYS.values()):
            self.register_hotkeys()
        elif key == "track":
            if not value:
                self.tracker.close(time.time())
            self.win.day_page.refresh()
        elif key == "track_days":
            self.store.prune_activity(value)

    def set_category(self, rule, cat):
        """Mark an app ('app:code.exe') or site ('site:YouTube') productive / neutral / distracting (None = default)."""
        cats = dict(self.s["track_categories"])
        if cat is None:
            cats.pop(rule, None)
        else:
            cats[rule] = cat
        self.set_setting("track_categories", cats)
        self.win.day_page.refresh()

    def delete_tracking(self):
        self.tracker.close(time.time())
        self.store.delete_activity()
        self.win.day_page.refresh()

    def apply_on_top(self):
        on = self.s["on_top"]
        win32.set_topmost(int(self.win.winId()), on)
        self.win.pin.set_glyph(G.PINNED if on else G.PIN, "Keep on top: on" if on else "Keep on top")
        self.win.pin.tint = "focus" if on else None
        self.win.pin.update()

    def apply_autostart(self):
        pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        script = os.path.abspath(sys.argv[0])
        try:
            win32.set_autostart(self.s["autostart"], f'"{pyw}" "{script}" --tray')
        except OSError:
            pass

    def register_hotkeys(self):
        hwnd = int(self.win.winId())
        for i in HOTKEYS:
            win32.unregister_hotkey(hwnd, i)
        self.hotkey_errors = []
        if self.s["hotkeys"]:
            self.hotkey_errors = [k for i, k in HOTKEYS.items() if not win32.register_hotkey(hwnd, i, self.s[k])]
        self.win.settings_page.show_hotkey_status()

    # -- windows --------------------------------------------------------
    def _place_window(self):
        geo = self.s["win_geo"]
        if geo and self.win.restoreGeometry(QByteArray.fromBase64(geo.encode())):
            return
        g = QGuiApplication.primaryScreen().availableGeometry()
        self.win.move(g.right() - self.win.width() - 32, max(g.top(), g.bottom() - self.win.height() - 64))

    def show_window(self):
        self.pill.stop()
        if self.win.isMinimized():
            self.win.showNormal()
        else:
            self.win.show()
        self.win.raise_()
        self.win.activateWindow()
        self.apply_on_top()

    def minimize(self, initial=False):
        if self.s["pill"]:
            if self.win.isVisible():
                self.s["win_geo"] = bytes(self.win.saveGeometry().toBase64()).decode()
            self.win.hide()
            self.pill.start()
        elif initial and self.s["tray"]:
            self.win.hide()
        else:
            self.win.showMinimized()

    def toggle_window(self):
        if self.win.isVisible() and not self.win.isMinimized():
            self.minimize()
        else:
            self.show_window()

    def fill_menu(self, m, pill=False):
        t = self.timer
        nxt = "focus" if t.phase != "focus" else ("long" if t.cycle >= self.s["long_every"] else "short")
        m.addAction("Pause" if t.running else "Start" if t.fresh else "Resume").triggered.connect(t.toggle)
        m.addAction("Restart phase").triggered.connect(t.reset)
        m.addAction(f"Skip to {phase_name(nxt).lower()}").triggered.connect(t.skip)
        m.addAction("Add 5 minutes").triggered.connect(lambda: t.extend(5))
        m.addSeparator()
        if pill or self.pill.active:
            m.addAction("Open Pomodoro").triggered.connect(self.show_window)
            m.addAction("Reset pill position").triggered.connect(self.pill.reset_position)
        else:
            shown = self.win.isVisible() and not self.win.isMinimized()
            m.addAction("Hide window" if shown else "Show window").triggered.connect(self.toggle_window)
        m.addSeparator()
        m.addAction("Quit Pomodoro").triggered.connect(self.quit)

    def menu(self, parent, pill=False):
        m = QMenu(parent)
        self.fill_menu(m, pill)
        return m

    # -- lifecycle ------------------------------------------------------
    def save_state(self):
        self.s["state"] = self.timer.snapshot()
        if self.win.isVisible() and not self.win.isMinimized():
            self.s["win_geo"] = bytes(self.win.saveGeometry().toBase64()).decode()
        self.s.save()

    def quit(self):
        self.quitting = True
        self.tracker.close(time.time())
        self.save_state()
        hwnd = int(self.win.winId())
        for i in HOTKEYS:
            win32.unregister_hotkey(hwnd, i)
        self.sounds.mixer.ambient(None, 0)
        self.tray.hide()
        self.pill.stop()
        self.nudge.hide()
        QApplication.quit()


def _log_errors():
    """pythonw has no console, so uncaught errors go to a log file instead of vanishing."""
    path = os.path.join(APPDIR, "error.log")

    def hook(kind, value, tb):
        try:
            os.makedirs(APPDIR, exist_ok=True)
            with open(path, "a", encoding="utf-8") as f:
                f.write(f"\n--- {dt.datetime.now():%Y-%m-%d %H:%M:%S}\n")
                f.write("".join(traceback.format_exception(kind, value, tb)))
        except Exception:
            pass
        sys.__excepthook__(kind, value, tb)

    sys.excepthook = hook


def main():
    _log_errors()
    win32.set_app_id("Pomodoro.FocusTimer")
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName("Pomodoro")
    app.setQuitOnLastWindowClosed(False)
    app.setStyle("Fusion")  # the theme's palette and stylesheet are applied by the Controller
    app.setWindowIcon(app_icon())

    name = f"pomodoro-timer-{getpass.getuser()}"
    sock = QLocalSocket()
    sock.connectToServer(name)
    if sock.waitForConnected(300):  # already running: bring that one up instead
        sock.write(b"show")
        sock.waitForBytesWritten(300)
        sock.disconnectFromServer()
        return 0
    server = QLocalServer()
    QLocalServer.removeServer(name)
    server.listen(name)

    ctl = Controller(start_hidden="--tray" in sys.argv)
    server.newConnection.connect(lambda: (server.nextPendingConnection(), ctl.show_window()))
    return app.exec()
