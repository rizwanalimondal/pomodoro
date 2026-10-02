# Pomodoro

A focus timer for Windows that lives in your taskbar. It has tasks, stats, automatic time tracking, ambient sounds, a gentle focus guard and themes. Everything stays on your PC.

<p align="center">
  <img src="docs/timer-dark.png" width="300" alt="Timer, dark theme">
  <img src="docs/timer-light.png" width="300" alt="Timer, light theme">
</p>

## Two modes

- **Simple:** just the timer. A ring, start / restart / skip, and the taskbar pill. No setup, nothing tracked.
- **Advanced:** everything below. Switch anytime in Settings → Appearance; your settings are kept either way.

## Features

- **Timer:** focus, short break and long break, with a long break after every N sessions. It has an animated progress ring, a daily goal, auto-start options and +5 minutes. If you close the app mid-session, it picks up where you left off.
- **Taskbar pill:** minimize the window and it becomes a live mini timer docked beside the clock. Click to start or pause, double-click to open, drag to move. Hover it for a quick-controls card. It flashes when time's up and hides during fullscreen video or games.
- **Tasks:** estimate pomodoros per task, then pick the one you're working on. Finished sessions are logged against it. Drag to reorder, double-click to rename.
- **Stats:**
  - today, your streak, and this week compared with last
  - 7 and 30-day charts with a goal line, and a six-month heatmap
  - which hours you focus, top tasks, and CSV export
- **Day (automatic time tracking):** see where your time actually went: which apps, sites and windows, on a timeline next to your focus sessions.
  - Mark any app or site as productive, neutral or distracting with a right-click.
  - Step away and it stops counting: time with no input is skipped, while videos still count.
  - Private/incognito windows and apps you exclude never have their titles stored, and history is kept for 90 days by default.
- **Ambient sounds:** rain, ocean, wind, fireplace, café, brown or pink noise, and a ticking clock. They're synthesized in code, so no audio files ship with the app, and they mix live with the alert tones at separate volumes.
- **Focus guard:** name distracting apps or sites. If one stays in front during focus, you get a nudge to go back, allow it for this session, or pause. Nothing is ever blocked.
- **Themes:** Match Windows, Dark, Light, Midnight (OLED black), Nord and Paper, plus six accent colors. Switching is instant.
- **Everywhere else:** Windows notifications, a tray icon that counts down, global hotkeys, start with Windows, and a single-instance lock.

<p align="center">
  <img src="docs/taskbar.png" width="620" alt="Taskbar pill, hover card and focus guard nudge">
</p>

<p align="center">
  <img src="docs/tasks.png" width="260" alt="Tasks">
  <img src="docs/day.png" width="260" alt="Day: automatic time tracking">
  <img src="docs/stats.png" width="240" alt="Stats">
</p>

<p align="center">
  <img src="docs/themes.png" width="820" alt="Themes and accent colors">
</p>

## Install

You need Windows 10 or 11 and [Python 3.10+](https://www.python.org/downloads/).

```powershell
git clone https://github.com/rizwanalimondal/pomodoro.git
cd pomodoro
pip install -r requirements.txt
```

Then double-click `Pomodoro.pyw`. To start it quietly as the taskbar pill, run:

```powershell
pythonw Pomodoro.pyw --tray
```

You can also turn on **Settings → Start with Windows**.

## Shortcuts

| Where | Keys | Action |
|---|---|---|
| Anywhere | `Ctrl+Alt+P` | Start / pause |
| Anywhere | `Ctrl+Alt+S` | Skip phase |
| Anywhere | `Ctrl+Alt+O` | Show / hide window |
| In the app | `Space` / `R` / `S` | Start-pause / restart / skip |
| In the app | `Esc` | Shrink to the taskbar pill |
| In the app | `Ctrl+1`–`4`, `Ctrl+,` | Timer / Tasks / Day / Stats, Settings |
| In the app | `Ctrl+N` | New task |

You can change the global hotkeys in Settings.

## Your data

Settings, history and time tracking (SQLite) and cached sounds live in `%APPDATA%\Pomodoro`. Nothing is sent anywhere. Any errors are written to `error.log` in the same folder.

## Project layout

```
Pomodoro.pyw     entry point
pomo/
  app.py         main window, tray, hotkeys, single instance, controller
  core.py        settings and the timer engine
  pages.py       Timer, Tasks, Stats and Settings pages
  daypage.py     the Day tab: timeline, breakdown, last 7 days
  tracker.py     automatic time tracking (foreground window sampling)
  pill.py        taskbar pill and its hover card
  guard.py       focus guard and nudge
  audio.py       tone and ambient synthesis, live winmm mixer
  store.py       SQLite sessions, tasks and stats queries
  theme.py       themes, accents, stylesheet, icons
  widgets.py     custom-painted widgets and charts
  win32.py       taskbar geometry, title bar colors, hotkeys and more
```

## License

[MIT](LICENSE)
