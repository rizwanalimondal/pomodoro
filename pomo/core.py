"""Settings and the timer engine (phases, cycles, session logging, state that survives restarts)."""
import json
import os
import time

from PySide6.QtCore import QObject, QTimer, Signal

APPDIR = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "Pomodoro")

DEFAULTS = {
    # "simple" = just the timer; "advanced" = tasks, Day, stats, sounds, focus guard...
    "mode": "simple",
    # appearance
    "theme": "Match Windows", "accent": "Tomato",
    # timer
    "focus": 25, "short": 5, "long": 15, "long_every": 4, "goal": 8,
    "auto_breaks": False, "auto_focus": False,
    # sound
    "tone_focus_end": "Chime", "tone_break_end": "Ding-dong", "alert_volume": 80,
    "ambient": "Off", "ambient_volume": 45, "ambient_in_breaks": False,
    # notifications & windows
    "notify": True, "bring_front": False, "pill": True, "tray": True, "on_top": False,
    "autostart": False, "close_to_pill": False,
    # hotkeys
    "hotkeys": True, "hk_toggle": "Ctrl+Alt+P", "hk_skip": "Ctrl+Alt+S", "hk_show": "Ctrl+Alt+O",
    # focus guard
    "guard": True, "guard_grace": 10,
    "guard_apps": ["Discord", "Steam"],
    "guard_sites": ["YouTube", "Reddit", "Instagram", "Facebook", "Netflix", "TikTok", "Twitch"],
    # time tracking
    "track": True, "track_idle": 3, "track_days": 90, "track_categories": {},
    "track_exclude": ["KeePass", "KeePassXC", "1Password", "Bitwarden"],
    # remembered
    "win_geo": None, "pill_off": None, "page": 0, "active_task": None, "state": None,
}


class Settings(dict):
    def __init__(self, folder):
        super().__init__(DEFAULTS)
        self.path = os.path.join(folder, "settings.json")
        try:
            with open(self.path, encoding="utf-8") as f:
                saved = json.load(f)
            self.update({k: v for k, v in saved.items() if k in DEFAULTS})
            if "mode" not in saved:  # people already using the app keep everything they had
                self["mode"] = "advanced"
        except Exception:
            self._migrate(os.path.join(folder, "config.json"))

    def _migrate(self, old):
        """Carry settings over from the simple single-file version."""
        try:
            with open(old, encoding="utf-8") as f:
                c = json.load(f)
        except Exception:
            return
        for src, dst in (("work", "focus"), ("break", "short"), ("pill_off", "pill_off"), ("top", "on_top")):
            if c.get(src) is not None:
                self[dst] = c[src]
        if c.get("tone") in ("Chime", "Bell", "Ding-dong", "Digital", "Alarm", "Windows", "Silent"):
            self["tone_focus_end"] = c["tone"]

    def save(self):
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(dict(self), f, indent=1)
            os.replace(tmp, self.path)
        except Exception:
            pass


class Timer(QObject):
    changed = Signal()            # phase / running state / durations changed
    ticked = Signal()             # time moved on
    finished = Signal(str, str)   # (phase that ended, phase that's next)
    logged = Signal()             # a focus session was written to the database

    def __init__(self, settings, store, clock=time.time):
        super().__init__()
        self.s, self.store, self.clock = settings, store, clock
        self.phase, self.cycle, self.running = "focus", 0, False
        self.duration = self.length("focus")
        self.remaining = float(self.duration)
        self.end = 0.0
        self.started = None   # when this focus session first started
        self.banked = 0.0     # seconds run before the current stretch
        self.run_from = None  # when the current stretch started
        self.distractions = 0
        self.task_id = lambda: self.s.get("active_task")  # which task a finished session counts toward
        self._t = QTimer(self)
        self._t.setInterval(200)
        self._t.timeout.connect(self._tick)
        self._t.start()

    # -- queries --------------------------------------------------------
    def length(self, phase):
        return int(round(self.s[phase] * 60))

    @property
    def fresh(self):
        """Not started yet (or reset)."""
        return not self.running and self.remaining >= self.duration

    def progress(self):
        return 0.0 if not self.duration else max(0.0, min(1.0, 1 - self.remaining / self.duration))

    def elapsed(self):
        return self.banked + (self.clock() - self.run_from if self.running and self.run_from else 0)

    def ends_at(self):
        return self.end if self.running else self.clock() + self.remaining

    # -- actions --------------------------------------------------------
    def start(self):
        if self.running:
            return
        now = self.clock()
        if self.started is None:
            self.started = now
        self.run_from, self.end, self.running = now, now + self.remaining, True
        self.changed.emit()

    def pause(self):
        if not self.running:
            return
        now = self.clock()
        self.remaining = max(0.0, self.end - now)
        self._bank(now)
        self.running = False
        self.changed.emit()

    def toggle(self):
        self.pause() if self.running else self.start()

    def reset(self):
        """Restart the current phase from the top."""
        self._abandon()
        self._enter(self.phase)

    def skip(self):
        self._abandon()
        if self.phase == "long":
            self.cycle = 0
        self._enter("focus" if self.phase != "focus" else self._break_kind())

    def set_phase(self, phase):
        if phase == self.phase and self.fresh:
            return
        self._abandon()
        if phase == "long":
            self.cycle = max(self.cycle, self.s["long_every"])
        self._enter(phase)

    def extend(self, minutes=5):
        self.duration += minutes * 60
        self.remaining += minutes * 60
        if self.running:
            self.end += minutes * 60
        self.changed.emit()

    def apply_settings(self):
        """New durations apply right away to a timer that hasn't started yet."""
        if self.fresh and self.duration != self.length(self.phase):
            self.duration = self.length(self.phase)
            self.remaining = float(self.duration)
            self.changed.emit()

    # -- internals ------------------------------------------------------
    def _break_kind(self):
        return "long" if self.cycle >= self.s["long_every"] else "short"

    def _bank(self, now):
        if self.run_from is not None:
            self.banked += max(0.0, now - self.run_from)
            self.run_from = None

    def _enter(self, phase, autostart=False):
        self.phase, self.running = phase, False
        self.duration = self.length(phase)
        self.remaining = float(self.duration)
        self.started, self.banked, self.run_from, self.distractions = None, 0.0, None, 0
        if autostart:
            self.start()
        else:
            self.changed.emit()

    def _abandon(self):
        """Leaving a focus session early still records the minutes actually focused."""
        now = self.clock()
        if self.running:
            self._bank(now)
        if self.phase == "focus" and self.banked >= 60:
            self._log(now, completed=False)

    def _log(self, end, completed):
        self.store.add_session(self.started or end - self.banked, end, self.duration, int(self.banked),
                               completed, self.task_id(), self.distractions)
        self.logged.emit()

    def _tick(self):
        if not self.running:
            return
        self.remaining = max(0.0, self.end - self.clock())
        if self.remaining <= 0:
            self._complete(self.end)
        else:
            self.ticked.emit()

    def _complete(self, at, quiet=False):
        ended = self.phase
        self.running = False
        self.remaining = 0.0
        self._bank(at)
        if ended == "focus":
            self.cycle += 1
            self._log(at, completed=True)
            nxt = self._break_kind()
        else:
            if ended == "long":
                self.cycle = 0
            nxt = "focus"
        auto = not quiet and (self.s["auto_breaks"] if nxt != "focus" else self.s["auto_focus"])
        self._enter(nxt, autostart=auto)
        if not quiet:
            self.finished.emit(ended, nxt)

    # -- persistence ----------------------------------------------------
    def snapshot(self):
        return {"phase": self.phase, "cycle": self.cycle, "running": self.running, "duration": self.duration,
                "remaining": self.remaining, "end": self.end, "started": self.started, "banked": self.banked,
                "run_from": self.run_from, "distractions": self.distractions}

    def restore(self, st):
        """Pick up where we left off. A session that ran out while the app was closed counts as done."""
        if not st or st.get("phase") not in ("focus", "short", "long"):
            return
        try:
            self.phase, self.cycle = st["phase"], int(st["cycle"])
            self.duration, self.remaining = int(st["duration"]), float(st["remaining"])
            self.end, self.started, self.banked = float(st["end"]), st["started"], float(st["banked"])
            self.run_from, self.distractions = st["run_from"], int(st["distractions"])
            self.running = bool(st["running"])
        except (KeyError, TypeError, ValueError):
            self._enter("focus")
            return
        if self.running and self.end <= self.clock():
            self._complete(self.end, quiet=True)
        elif self.running:
            self.remaining = self.end - self.clock()
        self.changed.emit()
