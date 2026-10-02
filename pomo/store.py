"""SQLite storage for focus sessions and tasks, plus the stats queries."""
import csv
import datetime as dt
import os
import sqlite3
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY,
    start REAL NOT NULL,          -- unix time the session first started
    end REAL NOT NULL,            -- unix time it ended
    planned INTEGER NOT NULL,     -- planned length, seconds
    focused INTEGER NOT NULL,     -- seconds actually focused (pauses excluded)
    completed INTEGER NOT NULL,   -- 1 = ran to the end, 0 = cut short
    task_id INTEGER,
    distractions INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    estimate INTEGER NOT NULL DEFAULT 1,
    done INTEGER NOT NULL DEFAULT 0,
    archived INTEGER NOT NULL DEFAULT 0,
    created REAL NOT NULL,
    done_at REAL,
    sort REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS sessions_start ON sessions(start);
CREATE TABLE IF NOT EXISTS activity (
    id INTEGER PRIMARY KEY,
    start REAL NOT NULL,
    end REAL NOT NULL,
    exe TEXT NOT NULL,            -- e.g. code.exe
    app TEXT NOT NULL,            -- e.g. Visual Studio Code
    site TEXT,                    -- for browsers: YouTube, GitHub, ...
    title TEXT                    -- window title (NULL when not recorded)
);
CREATE INDEX IF NOT EXISTS activity_start ON activity(start);
CREATE INDEX IF NOT EXISTS activity_end ON activity(end);
"""


def day_of(ts):
    return dt.datetime.fromtimestamp(ts).date()


class Store:
    def __init__(self, path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    # -- sessions -------------------------------------------------------
    def add_session(self, start, end, planned, focused, completed, task_id, distractions):
        self.db.execute(
            "INSERT INTO sessions (start, end, planned, focused, completed, task_id, distractions)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (start, end, planned, focused, int(completed), task_id, distractions))
        self.db.commit()

    def sessions_since(self, ts):
        return self.db.execute("SELECT * FROM sessions WHERE start >= ? ORDER BY start", (ts,)).fetchall()

    def reset_stats(self):
        self.db.execute("DELETE FROM sessions")
        self.db.commit()

    # -- activity (time tracking) ---------------------------------------
    def add_activity(self, start, end, exe, app, site, title):
        cur = self.db.execute("INSERT INTO activity (start, end, exe, app, site, title) VALUES (?, ?, ?, ?, ?, ?)",
                              (start, end, exe, app, site, title))
        self.db.commit()
        return cur.lastrowid

    def extend_activity(self, row_id, end, title):
        self.db.execute("UPDATE activity SET end = ?, title = ? WHERE id = ?", (end, title, row_id))
        self.db.commit()

    def activity_between(self, t0, t1):
        """Spans overlapping [t0, t1), clipped to it."""
        rows = self.db.execute("SELECT * FROM activity WHERE end > ? AND start < ? ORDER BY start", (t0, t1))
        out = []
        for r in rows:
            d = dict(r)
            d["start"], d["end"] = max(d["start"], t0), min(d["end"], t1)
            if d["end"] > d["start"]:
                out.append(d)
        return out

    def sessions_between(self, t0, t1):
        return [dict(r) for r in self.db.execute(
            "SELECT s.*, t.title AS task FROM sessions s LEFT JOIN tasks t ON t.id = s.task_id"
            " WHERE s.end > ? AND s.start < ? ORDER BY s.start", (t0, t1))]

    def prune_activity(self, days):
        if days:
            self.db.execute("DELETE FROM activity WHERE end < ?", (time.time() - days * 86400,))
            self.db.commit()

    def delete_activity(self):
        self.db.execute("DELETE FROM activity")
        self.db.commit()
        self.db.execute("VACUUM")

    # -- tasks ----------------------------------------------------------
    def tasks(self, done=None):
        q = ("SELECT t.*, COALESCE(SUM(s.completed), 0) AS pomos, COALESCE(SUM(s.focused), 0) AS focused"
             " FROM tasks t LEFT JOIN sessions s ON s.task_id = t.id WHERE t.archived = 0")
        args = ()
        if done is not None:
            q += " AND t.done = ?"
            args = (int(done),)
        q += " GROUP BY t.id ORDER BY t.done, CASE WHEN t.done THEN -t.done_at ELSE t.sort END, t.id"
        return [dict(r) for r in self.db.execute(q, args)]

    def task(self, task_id):
        if task_id is None:
            return None
        rows = [t for t in self.tasks() if t["id"] == task_id]
        return rows[0] if rows else None

    def add_task(self, title, estimate):
        top = self.db.execute("SELECT COALESCE(MAX(sort), 0) FROM tasks").fetchone()[0]
        cur = self.db.execute("INSERT INTO tasks (title, estimate, created, sort) VALUES (?, ?, ?, ?)",
                              (title, estimate, time.time(), top + 1))
        self.db.commit()
        return cur.lastrowid

    def update_task(self, task_id, **fields):
        allowed = {k: v for k, v in fields.items() if k in ("title", "estimate", "done", "done_at", "sort", "archived")}
        if not allowed:
            return
        sets = ", ".join(f"{k} = ?" for k in allowed)
        self.db.execute(f"UPDATE tasks SET {sets} WHERE id = ?", (*allowed.values(), task_id))
        self.db.commit()

    def set_done(self, task_id, done):
        self.update_task(task_id, done=int(done), done_at=time.time() if done else None)

    def archive_task(self, task_id):
        """Tasks are archived rather than deleted so their history still shows up in stats."""
        self.update_task(task_id, archived=1)

    def clear_completed(self):
        self.db.execute("UPDATE tasks SET archived = 1 WHERE done = 1")
        self.db.commit()

    def reorder(self, ids):
        self.db.executemany("UPDATE tasks SET sort = ? WHERE id = ?", [(i, tid) for i, tid in enumerate(ids)])
        self.db.commit()

    # -- stats ----------------------------------------------------------
    def daily(self, days):
        """{date: [focus seconds, completed pomodoros]} for the last `days` days, oldest first."""
        today = dt.date.today()
        first = today - dt.timedelta(days=days - 1)
        out = {first + dt.timedelta(days=i): [0, 0] for i in range(days)}
        since = time.mktime(first.timetuple())
        for s in self.sessions_since(since):
            d = day_of(s["start"])
            if d in out:
                out[d][0] += s["focused"]
                out[d][1] += s["completed"]
        return out

    def hourly(self, days=30):
        """Focus seconds per hour of day (0-23), spreading each session over the hours it covered."""
        hours = [0.0] * 24
        since = time.time() - days * 86400
        for s in self.sessions_since(since):
            t, left = s["end"] - s["focused"], float(s["focused"])
            while left > 0:
                when = dt.datetime.fromtimestamp(t)
                room = 3600 - (when.minute * 60 + when.second)
                chunk = min(room, left)
                hours[when.hour] += chunk
                t += chunk
                left -= chunk
        return hours

    def streak(self):
        """Days in a row (ending today, or yesterday if today has nothing yet) with a finished pomodoro."""
        days = {day_of(r["start"]) for r in self.db.execute("SELECT start FROM sessions WHERE completed = 1")}
        d = dt.date.today()
        if d not in days:
            d -= dt.timedelta(days=1)
        n = 0
        while d in days:
            n += 1
            d -= dt.timedelta(days=1)
        return n

    def task_totals(self, days=7, limit=6):
        since = time.time() - days * 86400
        rows = self.db.execute(
            "SELECT COALESCE(t.title, 'No task') AS title, SUM(s.focused) AS secs, SUM(s.completed) AS pomos"
            " FROM sessions s LEFT JOIN tasks t ON t.id = s.task_id WHERE s.start >= ?"
            " GROUP BY s.task_id ORDER BY secs DESC LIMIT ?", (since, limit))
        return [dict(r) for r in rows]

    def totals(self):
        secs, pomos, sessions, distractions = self.db.execute(
            "SELECT COALESCE(SUM(focused), 0), COALESCE(SUM(completed), 0), COUNT(*), COALESCE(SUM(distractions), 0)"
            " FROM sessions").fetchone()
        per_day = {}
        for r in self.db.execute("SELECT start, focused FROM sessions"):
            d = day_of(r["start"])
            per_day[d] = per_day.get(d, 0) + r["focused"]
        best = max(per_day.items(), key=lambda kv: kv[1]) if per_day else None
        return {"secs": secs, "pomos": pomos, "sessions": sessions, "distractions": distractions,
                "best": best, "days": len(per_day)}

    def export_csv(self, path):
        rows = self.db.execute(
            "SELECT s.*, t.title FROM sessions s LEFT JOIN tasks t ON t.id = s.task_id ORDER BY s.start")
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["date", "start", "end", "planned_min", "focused_min", "completed", "task", "distractions"])
            for r in rows:
                start, end = dt.datetime.fromtimestamp(r["start"]), dt.datetime.fromtimestamp(r["end"])
                w.writerow([start.date().isoformat(), start.strftime("%H:%M"), end.strftime("%H:%M"),
                            round(r["planned"] / 60, 1), round(r["focused"] / 60, 1), r["completed"],
                            r["title"] or "", r["distractions"]])
