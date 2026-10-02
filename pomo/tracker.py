"""Automatic time tracking: which app / site / window is in front, all day, stored locally.

Samples the foreground window once a second and merges samples into spans. Time while
you're away (no input for a while, locked, asleep) isn't counted. Private browser windows
and excluded apps never have their titles stored.
"""
import datetime as dt
import os
import re
import time

from PySide6.QtCore import QObject, QTimer, Signal

from . import win32

BROWSERS = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "opera_gx.exe", "vivaldi.exe",
            "arc.exe", "waterfox.exe", "librewolf.exe", "zen.exe", "floorp.exe", "chromium.exe", "iexplore.exe"}
_BROWSER_SUFFIX = re.compile(r"(?:\s+[-—–]\s+(?:Personal|Work|Default|Guest|Profile \d+))?"  # Edge adds the profile
                             r"\s+[-—–]\s+(?:Google Chrome|Mozilla Firefox|Microsoft\W*Edge|Brave"
                             r"|Opera|Vivaldi|Arc|Zen Browser|Chromium|Waterfox|LibreWolf|Floorp)\s*$")
_MORE_PAGES = re.compile(r"\s+and \d+ more pages?$")
_PRIVATE = ("inprivate", "incognito", "private browsing")
_IGNORED = {"lockapp.exe", "logonui.exe", "screensaver.scr"}

# keyword in a browser tab title -> site name (checked in order)
SITES = [("youtube", "YouTube"), ("github", "GitHub"), ("stack overflow", "Stack Overflow"), ("gmail", "Gmail"),
         ("outlook", "Outlook"), ("google docs", "Google Docs"), ("google sheets", "Google Sheets"),
         ("google slides", "Google Slides"), ("google drive", "Google Drive"), ("google calendar", "Google Calendar"),
         ("google search", "Google Search"), ("notion", "Notion"), ("figma", "Figma"), ("claude", "Claude"),
         ("chatgpt", "ChatGPT"), ("gemini", "Gemini"), ("linkedin", "LinkedIn"), ("reddit", "Reddit"),
         ("instagram", "Instagram"), ("facebook", "Facebook"), ("whatsapp", "WhatsApp"), ("netflix", "Netflix"),
         ("prime video", "Prime Video"), ("hotstar", "Hotstar"), ("twitch", "Twitch"), ("tiktok", "TikTok"),
         ("/ x", "X"), ("twitter", "X"), ("coursera", "Coursera"), ("udemy", "Udemy"), ("wikipedia", "Wikipedia"),
         ("amazon", "Amazon"), ("jira", "Jira"), ("confluence", "Confluence"), ("linear", "Linear"),
         ("slack", "Slack"), ("discord", "Discord"), ("spotify", "Spotify"), ("medium", "Medium"),
         ("overleaf", "Overleaf"), ("gitlab", "GitLab"), ("vercel", "Vercel"), ("canva", "Canva")]

CATEGORIES = ("productive", "neutral", "distracting")
PRODUCTIVE_APPS = {"code.exe", "cursor.exe", "windsurf.exe", "devenv.exe", "pycharm64.exe", "idea64.exe",
                   "webstorm64.exe", "rider64.exe", "clion64.exe", "sublime_text.exe", "notepad++.exe",
                   "winword.exe", "excel.exe", "powerpnt.exe", "onenote.exe", "msaccess.exe", "acrobat.exe",
                   "windowsterminal.exe", "wt.exe", "powershell.exe", "pwsh.exe", "cmd.exe", "figma.exe",
                   "notion.exe", "obsidian.exe", "claude.exe", "zotero.exe", "matlab.exe", "rstudio.exe",
                   "blender.exe", "photoshop.exe", "illustrator.exe", "afterfx.exe", "premiere pro.exe"}
DISTRACTING_APPS = {"steam.exe", "steamwebhelper.exe", "discord.exe", "epicgameslauncher.exe", "netflix.exe",
                    "tiktok.exe", "instagram.exe", "riotclientservices.exe", "battle.net.exe"}
PRODUCTIVE_SITES = {"GitHub", "Stack Overflow", "Google Docs", "Google Sheets", "Google Slides", "Notion", "Figma",
                    "Claude", "ChatGPT", "Gemini", "Coursera", "Udemy", "Jira", "Confluence", "Linear", "Overleaf",
                    "GitLab", "Vercel", "Wikipedia"}
DISTRACTING_SITES = {"YouTube", "Reddit", "Instagram", "Facebook", "Netflix", "Prime Video", "Hotstar", "Twitch",
                     "TikTok", "X"}


def clean_title(exe, title):
    if exe in BROWSERS:
        title = _MORE_PAGES.sub("", _BROWSER_SUFFIX.sub("", title)).strip()
    return title


def detect_site(exe, title, extra_sites=()):
    if exe not in BROWSERS:
        return None
    t = title.lower()
    for word in extra_sites:
        if len(word.strip()) >= 3 and word.strip().lower() in t:
            return word.strip()
    for key, name in SITES:
        if key in t:
            return name
    return "Other sites"


def category(settings, exe, site):
    """'productive' / 'neutral' / 'distracting', with your own overrides winning."""
    over = settings["track_categories"]
    if site and f"site:{site}" in over:
        return over[f"site:{site}"]
    if f"app:{exe}" in over:
        return over[f"app:{exe}"]
    guard_sites = {s.strip().lower() for s in settings["guard_sites"]}
    guard_apps = {a.strip().lower().removesuffix(".exe") for a in settings["guard_apps"]}
    if site:
        if site in DISTRACTING_SITES or site.lower() in guard_sites:
            return "distracting"
        if site in PRODUCTIVE_SITES:
            return "productive"
        return "neutral"
    if exe in DISTRACTING_APPS or exe.removesuffix(".exe") in guard_apps:
        return "distracting"
    return "productive" if exe in PRODUCTIVE_APPS else "neutral"


class Tracker(QObject):
    flushed = Signal()  # the database got new data

    MERGE_SECS = 5      # title changes inside this window don't start a new span (busy titles, tickers)
    FLUSH_SECS = 30

    def __init__(self, ctl):
        super().__init__()
        self.ctl, self.cur, self.last_tick, self.away = ctl, None, time.time(), False
        self._tick_timer = QTimer(self, interval=1000)
        self._tick_timer.timeout.connect(self.tick)
        self._tick_timer.start()
        self._flush_timer = QTimer(self, interval=self.FLUSH_SECS * 1000)
        self._flush_timer.timeout.connect(self.flush)
        self._flush_timer.start()

    def _sample(self):
        """What's in front right now, or None if nothing worth counting (away, locked...)."""
        s = self.ctl.s
        idle = win32.idle_seconds()
        if idle >= s["track_idle"] * 60 and not win32.fullscreen_app_running():  # watching a video isn't away
            return None, idle
        info = win32.foreground()
        if not info or not info[1] or info[1] in _IGNORED:
            return None, 0
        _hwnd, exe, title, pid, path = info
        if pid == os.getpid():
            return ("pomodoro", "Pomodoro", None, "Pomodoro"), 0
        app = win32.app_name(path)
        if exe == "applicationframehost.exe" and title:  # Store apps (Settings, Calculator...) all share this host
            app, exe = title, f"uwp:{title.lower()}"
        title = clean_title(exe, title)
        site = detect_site(exe, title, s["guard_sites"])
        excluded = {a.strip().lower().removesuffix(".exe") for a in s["track_exclude"] if a.strip()}
        if any(p in title.lower() for p in _PRIVATE):
            title, site = "Private window", None if exe not in BROWSERS else "Private browsing"
        elif exe.removesuffix(".exe") in excluded or app.lower() in excluded:
            title = None
        return (exe, app, site, title or None), 0

    def tick(self):
        now = time.time()
        if now - self.last_tick > 15:  # the PC slept or the app was frozen: don't count the gap
            self.close(self.last_tick)
        self.last_tick = now
        if not self.ctl.s["track"] or self.ctl.s["mode"] != "advanced":
            self.close(now)
            return
        sample, idle = self._sample()
        self.away = sample is None and idle > 0
        if sample is None:
            self.close(now - idle if idle else now)
            return
        exe, app, site, title = sample
        c = self.cur
        if c and c["exe"] == exe and c["site"] == site and (c["title"] == title or now - c["start"] < self.MERGE_SECS):
            c["end"], c["title"] = now, title
            return
        self.close(now)
        self.cur = {"id": None, "start": now, "end": now, "exe": exe, "app": app, "site": site, "title": title}

    def _write(self):
        c = self.cur
        if c["id"] is None:
            if c["end"] - c["start"] >= 1:
                c["id"] = self.ctl.store.add_activity(c["start"], c["end"], c["exe"], c["app"], c["site"], c["title"])
        else:
            self.ctl.store.extend_activity(c["id"], c["end"], c["title"])

    def close(self, at):
        if self.cur:
            self.cur["end"] = max(self.cur["start"], min(self.cur["end"] + 1, at))
            self._write()
            self.cur = None

    def flush(self):
        if self.cur:
            self._write()
        self.flushed.emit()

    def live_span(self):
        return dict(self.cur) if self.cur else None


# -- aggregation for the Day tab -------------------------------------------
def day_bounds(day):
    t0 = dt.datetime.combine(day, dt.time()).timestamp()
    return t0, t0 + 86400


def day_spans(ctl, day):
    """All spans for a day (including the one in progress), each tagged with its category."""
    t0, t1 = day_bounds(day)
    spans = ctl.store.activity_between(t0, t1)
    live = ctl.tracker.live_span()
    if live and live["end"] > t0 and live["start"] < t1 and live["id"] is None:
        spans.append({**live, "start": max(live["start"], t0), "end": min(live["end"], t1)})
    elif live and live["id"] is not None:
        for sp in spans:
            if sp["id"] == live["id"]:
                sp["end"] = min(max(sp["end"], live["end"]), t1)
    for sp in spans:
        sp["cat"] = category(ctl.s, sp["exe"], sp["site"])
    return spans


def totals(spans, key, settings):
    """[(label, seconds, category, detail, rule key)] grouped by app / site / title, biggest first.
    Groups under 30 s are left out."""
    groups = {}
    for sp in spans:
        secs = sp["end"] - sp["start"]
        if key == "app":  # a browser is judged as an app here; its sites keep their own colors elsewhere
            k, lab, detail, rule = sp["exe"], sp["app"], None, f"app:{sp['exe']}"
            sp = {**sp, "cat": category(settings, sp["exe"], None)}
        elif key == "site":
            if not sp["site"]:
                continue
            k, lab, detail, rule = sp["site"], sp["site"], None, f"site:{sp['site']}"
        else:
            k = (sp["exe"], sp["title"])
            lab, detail = sp["title"] or "(title not recorded)", sp["app"]
            rule = f"site:{sp['site']}" if sp["site"] else f"app:{sp['exe']}"
        g = groups.setdefault(k, [lab, 0.0, sp["cat"], detail, rule])
        g[1] += secs
    return sorted((tuple(g) for g in groups.values() if g[1] >= 30), key=lambda g: -g[1])
