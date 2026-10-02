"""The Day tab: where your time went today (or any day), from the automatic tracker."""
import datetime as dt
import math
import time

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QFontMetrics, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QMenu, QToolTip, QVBoxLayout, QWidget

from .pages import Segmented, StatCard, scroller
from .theme import G, P, cat_color, fmt_minutes, font
from .tracker import CATEGORIES, category, day_bounds, day_spans, totals
from .widgets import Card, Chip, IconButton, label, painter

CAT_NAMES = {"productive": "Productive", "neutral": "Neutral", "distracting": "Distracting"}


def hm(ts):
    return dt.datetime.fromtimestamp(ts).strftime("%H:%M")


def floor_hour(ts):
    """Start of the local hour (works for half-hour time zones like IST)."""
    return dt.datetime.fromtimestamp(ts).replace(minute=0, second=0, microsecond=0).timestamp()


def ceil_hour(ts):
    f = floor_hour(ts)
    return f if f == ts else floor_hour(f + 3700)


def hour_label(h):
    h %= 24
    return "12a" if h == 0 else "12p" if h == 12 else f"{h}a" if h < 12 else f"{h - 12}p"


class Timeline(QWidget):
    """The day as one strip, colored by category, with focus sessions underneath."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(84)
        self.setMouseTracking(True)
        self.spans, self.sessions, self.t0, self.t1, self.now = [], [], 0.0, 1.0, None

    def set_data(self, spans, sessions, t0, t1, now=None):
        self.spans, self.sessions, self.t0, self.t1, self.now = spans, sessions, t0, t1, now
        self.update()

    def _x(self, t):
        return (t - self.t0) / (self.t1 - self.t0) * self.width()

    def paintEvent(self, _e):
        p = painter(self)
        bar = QRectF(0, 8, self.width(), 30)
        clip = QPainterPath()
        clip.addRoundedRect(bar, 7, 7)
        p.setPen(Qt.NoPen)
        p.setBrush(P.overlay(.05))
        p.drawPath(clip)
        p.save()
        p.setClipPath(clip)
        for sp in self.spans:
            x0, x1 = self._x(sp["start"]), self._x(sp["end"])
            p.setBrush(cat_color(sp["cat"]))
            p.drawRect(QRectF(x0, bar.top(), max(1.0, x1 - x0), bar.height()))
        p.restore()
        row = QRectF(0, 44, self.width(), 6)
        p.setBrush(P.overlay(.04))
        p.drawRoundedRect(row, 3, 3)
        p.setBrush(P.c("focus"))
        for s in self.sessions:
            x0, x1 = self._x(s["start"]), self._x(s["end"])
            p.drawRoundedRect(QRectF(x0, row.top(), max(3.0, x1 - x0), row.height()), 3, 3)
        if self.now and self.t0 < self.now < self.t1:
            x = self._x(self.now)
            p.setPen(QPen(P.c("text"), 1.5))
            p.drawLine(QPointF(x, 4), QPointF(x, 54))
        hours = (self.t1 - self.t0) / 3600
        step = 1 if hours <= 7 else 2 if hours <= 14 else 3
        p.setFont(font(7.5))
        p.setPen(P.c("faint"))
        ts = ceil_hour(self.t0)
        while ts <= self.t1:
            hour = dt.datetime.fromtimestamp(ts).hour
            if hour % step == 0:
                x = min(max(self._x(ts), 12), self.width() - 12)
                p.drawText(QRectF(x - 20, 58, 40, 14), Qt.AlignCenter, hour_label(hour))
            ts = floor_hour(ts + 3700)

    def mouseMoveEvent(self, e):
        t = self.t0 + e.position().x() / max(1, self.width()) * (self.t1 - self.t0)
        y = e.position().y()
        pool = self.sessions if 40 <= y <= 54 else self.spans
        for sp in pool:
            if sp["start"] <= t <= sp["end"]:
                if pool is self.sessions:
                    what = f"Focus session{' · ' + sp['task'] if sp.get('task') else ''}"
                    tip = f"{hm(sp['start'])}–{hm(sp['end'])}  ·  {what}"
                else:
                    where = sp["site"] or sp["app"]
                    tip = f"{hm(sp['start'])}–{hm(sp['end'])}  ·  {where}"
                    if sp["title"] and sp["title"] != where:
                        tip += f"\n{sp['title']}"
                QToolTip.showText(e.globalPosition().toPoint(), tip, self)
                return
        QToolTip.hideText()


class Legend(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(18)

    def paintEvent(self, _e):
        p = painter(self)
        x = 0.0
        p.setFont(font(8))
        fm = QFontMetrics(font(8))
        for name, color in [(CAT_NAMES[c], cat_color(c)) for c in CATEGORIES] + [("Focus session", P.c("focus"))]:
            p.setPen(Qt.NoPen)
            p.setBrush(color)
            p.drawRoundedRect(QRectF(x, 5, 9, 9), 2.5, 2.5)
            p.setPen(P.c("muted"))
            p.drawText(QRectF(x + 13, 0, 200, 18), Qt.AlignVCenter | Qt.AlignLeft, name)
            x += 13 + fm.horizontalAdvance(name) + 14


class CatRows(QWidget):
    """Top apps / sites / windows with category-colored bars. Right-click a row to recategorize it."""
    recategorize = Signal(str, object)  # rule key, global position

    ROW = 42

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows, self.total = [], 1.0
        self.setMouseTracking(True)

    def set_data(self, rows, total):
        self.rows, self.total = rows, max(1.0, total)
        self.setFixedHeight(max(1, len(rows)) * self.ROW)
        self.update()

    def paintEvent(self, _e):
        p = painter(self)
        if not self.rows:
            p.setPen(P.c("faint"))
            p.setFont(font(9.5))
            p.drawText(self.rect(), Qt.AlignCenter, "Nothing tracked yet")
            return
        vmax = self.rows[0][1] or 1
        for i, (lab, secs, cat, detail, _rule) in enumerate(self.rows):
            y = i * self.ROW
            color = cat_color(cat)
            p.setPen(Qt.NoPen)
            p.setBrush(color)
            p.drawEllipse(QRectF(0, y + 6, 8, 8))
            right = f"{fmt_minutes(secs)}  ·  {secs / self.total:.0%}"
            rw = QFontMetrics(font(9)).horizontalAdvance(right)
            p.setFont(font(9))
            p.setPen(P.c("muted"))
            p.drawText(QRectF(0, y, self.width(), 20), Qt.AlignVCenter | Qt.AlignRight, right)
            avail = self.width() - rw - 30
            p.setFont(font(9.5))
            fm = QFontMetrics(font(9.5))
            main = fm.elidedText(lab, Qt.ElideRight, int(avail * (.72 if detail else 1)))
            p.setPen(P.c("text"))
            p.drawText(QRectF(16, y, avail, 20), Qt.AlignVCenter | Qt.AlignLeft, main)
            if detail:
                x = 16 + fm.horizontalAdvance(main) + 8
                p.setFont(font(8.5))
                p.setPen(P.c("faint"))
                p.drawText(QRectF(x, y, avail - x + 16, 20), Qt.AlignVCenter | Qt.AlignLeft,
                           QFontMetrics(font(8.5)).elidedText(detail, Qt.ElideRight, int(avail - x + 16)))
            p.setPen(Qt.NoPen)
            p.setBrush(P.overlay(.06))
            p.drawRoundedRect(QRectF(16, y + 25, self.width() - 16, 5), 2.5, 2.5)
            p.setBrush(color)
            p.drawRoundedRect(QRectF(16, y + 25, max(5.0, (self.width() - 16) * secs / vmax), 5), 2.5, 2.5)

    def _row_at(self, y):
        i = int(y // self.ROW)
        return i if 0 <= i < len(self.rows) else -1

    def mouseMoveEvent(self, e):
        i = self._row_at(e.position().y())
        if i >= 0:
            lab, secs, cat, detail, _ = self.rows[i]
            QToolTip.showText(e.globalPosition().toPoint(),
                              f"{lab}{chr(10) + detail if detail else ''}\n{CAT_NAMES[cat]}  ·  right-click to change", self)

    def contextMenuEvent(self, e):
        i = self._row_at(e.pos().y())
        if i >= 0:
            self.recategorize.emit(self.rows[i][4], e.globalPos())


class WeekBars(QWidget):
    """Last 7 days, each bar stacked by category."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(130)
        self.setMouseTracking(True)
        self.days = []

    def set_data(self, days):
        """days: [(date, {category: seconds}, is_selected)]"""
        self.days = days
        self.update()

    def paintEvent(self, _e):
        p = painter(self)
        if not self.days:
            return
        top, base = 6, self.height() - 20
        vmax = max([sum(c.values()) for _, c, _ in self.days] + [3600])
        slot = self.width() / len(self.days)
        bw = min(30.0, slot * .55)
        for i, (day, cats, sel) in enumerate(self.days):
            x = i * slot + (slot - bw) / 2
            y = base
            p.setPen(Qt.NoPen)
            for cat in CATEGORIES:
                h = (base - top) * cats.get(cat, 0) / vmax
                if h > 0:
                    c = cat_color(cat)
                    if not sel:
                        c.setAlphaF(.7)
                    p.setBrush(c)
                    p.drawRect(QRectF(x, y - h, bw, h))
                    y -= h
            if y == base:
                p.setBrush(P.overlay(.08))
                p.drawRect(QRectF(x, base - 2, bw, 2))
            p.setFont(font(8, 600 if sel else 400))
            p.setPen(P.c("text") if sel else P.c("faint"))
            p.drawText(QRectF(i * slot, base + 4, slot, 14), Qt.AlignCenter,
                       "Today" if day == dt.date.today() else day.strftime("%a"))

    def mouseMoveEvent(self, e):
        if not self.days:
            return
        i = int(e.position().x() / (self.width() / len(self.days)))
        if 0 <= i < len(self.days):
            day, cats, _ = self.days[i]
            total = sum(cats.values())
            parts = [f"{CAT_NAMES[c]} {fmt_minutes(cats[c])}" for c in CATEGORIES if cats.get(c)]
            QToolTip.showText(e.globalPosition().toPoint(),
                              f"{day.strftime('%a %b %d')}  ·  {fmt_minutes(total)} active\n" + "  ·  ".join(parts), self)


class DayPage(QWidget):
    def __init__(self, ctl):
        super().__init__()
        self.ctl = ctl
        self.day = dt.date.today()
        self.mode = "app"
        self.setObjectName("page")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        body = QWidget()
        body.setObjectName("page")
        v = QVBoxLayout(body)
        v.setContentsMargins(4, 8, 10, 14)
        v.setSpacing(10)
        outer.addWidget(scroller(body))

        head = QHBoxLayout()
        head.addWidget(label("Day", "h1"))
        head.addStretch()
        self.prev = IconButton(G.LEFT, 30, 12, "Previous day")
        self.prev.clicked.connect(lambda: self.go(-1))
        self.date = label("", "muted")
        self.date.setFixedWidth(108)
        self.date.setAlignment(Qt.AlignCenter)
        self.next = IconButton(G.RIGHT, 30, 12, "Next day")
        self.next.clicked.connect(lambda: self.go(1))
        for w in (self.prev, self.date, self.next):
            head.addWidget(w)
        v.addLayout(head)

        status = QHBoxLayout()
        self.status = label("", "faint")
        self.pause = Chip("Pause tracking", G.PAUSE)
        self.pause.clicked.connect(lambda: ctl.set_setting("track", not ctl.s["track"]))
        status.addWidget(self.status, 1)
        status.addWidget(self.pause)
        v.addLayout(status)

        cards = QHBoxLayout()
        cards.setSpacing(8)
        self.c_active, self.c_prod, self.c_focus = StatCard("Active"), StatCard("Productive"), StatCard("Focused")
        for c in (self.c_active, self.c_prod, self.c_focus):
            cards.addWidget(c, 1)
        v.addLayout(cards)

        card, cv = self._card("Timeline")
        self.timeline = Timeline()
        cv.addWidget(self.timeline)
        cv.addWidget(Legend())
        v.addWidget(card)

        card, cv = self._card("Where it went")
        self.seg = Segmented(["Apps", "Sites", "Windows"])
        self.seg.changed.connect(self._set_mode)
        cv.itemAt(0).layout().addWidget(self.seg)
        self.rows = CatRows()
        self.rows.recategorize.connect(self._recategorize)
        cv.addWidget(self.rows)
        cv.addWidget(label("Right-click a row to mark it productive, neutral or distracting.", "faint"))
        v.addWidget(card)

        card, cv = self._card("Last 7 days")
        self.week = WeekBars()
        cv.addWidget(self.week)
        v.addWidget(card)
        v.addStretch()

        self.live = QTimer(self, interval=2000)
        self.live.timeout.connect(self._status)
        ctl.tracker.flushed.connect(lambda: self.refresh() if self.isVisible() and self.day == dt.date.today() else None)

    def _card(self, title):
        card = Card()
        cv = QVBoxLayout(card)
        cv.setContentsMargins(16, 12, 16, 14)
        cv.setSpacing(10)
        head = QHBoxLayout()
        head.addWidget(label(title.upper(), "h2"))
        head.addStretch()
        cv.addLayout(head)
        return card, cv

    def showEvent(self, e):
        super().showEvent(e)
        self.live.start()

    def hideEvent(self, e):
        self.live.stop()
        super().hideEvent(e)

    def go(self, delta):
        self.day = min(dt.date.today(), self.day + dt.timedelta(days=delta))
        self.refresh()

    def _set_mode(self, i):
        self.mode = ("app", "site", "title")[i]
        self.refresh()

    def _recategorize(self, rule, pos):
        m = QMenu(self)
        kind, name = rule.split(":", 1)
        current = category(self.ctl.s, "", name) if kind == "site" else category(self.ctl.s, name, None)
        m.addAction(f"     {name}").setEnabled(False)
        for cat in CATEGORIES:
            a = m.addAction(("✓  " if cat == current else "     ") + CAT_NAMES[cat])
            a.triggered.connect(lambda _=False, c=cat: self.ctl.set_category(rule, c))
        if rule in self.ctl.s["track_categories"]:
            m.addSeparator()
            m.addAction("     Back to default").triggered.connect(lambda: self.ctl.set_category(rule, None))
        m.exec(pos)

    def _status(self):
        s, tr = self.ctl.s, self.ctl.tracker
        if not s["track"]:
            text = "Tracking is paused. Nothing is being recorded."
        elif tr.away:
            text = "Tracking  ·  you're away"
        elif tr.cur:
            text = f"Tracking  ·  now: {tr.cur['site'] or tr.cur['app']}"
        else:
            text = "Tracking"
        self.status.setText(text)
        self.pause.set("Resume tracking" if not s["track"] else "Pause tracking", G.PLAY if not s["track"] else G.PAUSE,
                       "focus" if not s["track"] else "muted")

    def refresh(self):
        today = dt.date.today()
        self.day = min(self.day, today)
        is_today = self.day == today
        self.date.setText("Today" if is_today else "Yesterday" if self.day == today - dt.timedelta(days=1)
                          else self.day.strftime("%a, %b %d"))
        self.next.setEnabled(not is_today)
        self._status()

        spans = day_spans(self.ctl, self.day)
        t0, t1 = day_bounds(self.day)
        sessions = self.ctl.store.sessions_between(t0, t1)
        total = sum(sp["end"] - sp["start"] for sp in spans)
        by_cat = {c: 0.0 for c in CATEGORIES}
        for sp in spans:
            by_cat[sp["cat"]] += sp["end"] - sp["start"]
        focused = sum(s["focused"] for s in sessions)
        t = self.ctl.timer
        if is_today and t.phase == "focus" and (t.running or not t.fresh):
            focused += t.elapsed()
        self.c_active.set(fmt_minutes(total), "at the computer")
        self.c_prod.set(f"{by_cat['productive'] / total:.0%}" if total else "—",
                        f"{fmt_minutes(by_cat['distracting'])} distracted" if total else "of your time")
        self.c_focus.set(fmt_minutes(focused), f"{len([s for s in sessions if s['completed']])} pomodoros")

        # timeline range: first to last activity (whole hours, at least 6 h), stretched to "now" today
        now = time.time() if is_today else None
        if spans:
            lo, hi = spans[0]["start"], max(sp["end"] for sp in spans)
        else:
            lo = t0 + 9 * 3600
            hi = lo + 8 * 3600
        if now:
            hi = max(hi, now)
        lo, hi = floor_hour(lo), ceil_hour(hi)
        if hi - lo < 6 * 3600:
            lo = max(t0, hi - 6 * 3600)
            hi = max(hi, lo + 6 * 3600)
        self.timeline.set_data(spans, sessions, lo, hi, now)

        rows = totals(spans, self.mode, self.ctl.s)[:12]
        self.rows.set_data(rows, total)

        week = []
        for back in range(6, -1, -1):
            d = self.day - dt.timedelta(days=back)
            cats = {c: 0.0 for c in CATEGORIES}
            for sp in (spans if d == self.day else day_spans(self.ctl, d)):
                cats[sp["cat"]] += sp["end"] - sp["start"]
            week.append((d, cats, d == self.day))
        self.week.set_data(week)
