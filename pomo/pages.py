"""The four pages: Timer, Tasks, Stats, Settings."""
import datetime as dt
import math
import os
import time

from PySide6.QtCore import QPoint, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QFontMetrics, QKeySequence, QPen
from PySide6.QtWidgets import (QAbstractItemView, QFileDialog, QHBoxLayout, QKeySequenceEdit, QLineEdit,
                               QListWidget, QListWidgetItem, QMenu, QMessageBox, QPlainTextEdit, QPushButton,
                               QScrollArea, QSlider, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget,
                               QWidgetAction)

from .audio import AMBIENT, TONES
from .core import APPDIR
from .theme import MODES, PHASE_NAMES, G, P, alpha, fmt_minutes, font, icon_font, ink_on, phase_color, phase_name
from .widgets import (BarChart, Button, Card, Chip, Dots, Dropdown, Heatmap, IconButton, PlayButton, Ring,
                      RowBars, Stepper, Swatches, Toggle, label, painter)


def clock_text(secs):
    secs = max(0, int(math.ceil(secs)))
    h, rem = divmod(secs, 3600)
    return f"{h}:{rem // 60:02d}:{rem % 60:02d}" if h else f"{rem // 60:02d}:{rem % 60:02d}"


def hhmm(ts):
    return dt.datetime.fromtimestamp(ts).strftime("%H:%M")


def scroller(content):
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QScrollArea.NoFrame)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    area.setWidget(content)
    return area


# =============================================================================
# Timer
# =============================================================================
class PhaseLabel(Button):
    """Colored dot + phase name; click to jump to another phase."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.text_, self.color = "FOCUS", P.c("focus")
        self.setFixedHeight(28)
        self.setToolTip("Switch phase")

    @staticmethod
    def _font():
        f = font(8.5, 600)
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.2)
        return f

    def set(self, text, color):
        self.text_, self.color = text.upper(), QColor(color)
        self.setFixedWidth(QFontMetrics(self._font()).horizontalAdvance(self.text_) + 58)
        self.update()

    def paintEvent(self, _e):
        p = painter(self)
        r = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        p.setPen(Qt.NoPen)
        p.setBrush(alpha(self.color, .2 if self.underMouse() else .13))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        p.setBrush(self.color)
        p.drawEllipse(QRectF(r.x() + 13, r.center().y() - 3.5, 7, 7))
        p.setFont(self._font())
        p.setPen(self.color)
        p.drawText(r.adjusted(27, 0, -20, 0), Qt.AlignVCenter | Qt.AlignLeft, self.text_)
        p.setFont(icon_font(8))
        p.drawText(r.adjusted(0, 0, -11, 0), Qt.AlignVCenter | Qt.AlignRight, G.DOWN)


class TodayBar(QWidget):
    """Footer: today's pomodoros against the daily goal."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.done, self.goal, self.secs = 0, 8, 0
        self.setFixedHeight(54)

    def set(self, done, goal, secs):
        self.done, self.goal, self.secs = done, goal, secs
        self.setToolTip(f"{done} of {goal} pomodoros today  ·  {fmt_minutes(secs)} focused")
        self.update()

    def paintEvent(self, _e):
        p = painter(self)
        r = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        p.setPen(Qt.NoPen if P.dark else QPen(P.c("border"), 1))
        p.setBrush(P.c("surface"))
        p.drawRoundedRect(r, 12, 12)
        p.setFont(font(9, 600))
        p.setPen(P.c("text"))
        p.drawText(QRectF(16, 8, 200, 18), Qt.AlignVCenter | Qt.AlignLeft, "Today")
        p.setFont(font(9))
        p.setPen(P.c("muted"))
        reached = self.done >= self.goal
        right = f"{self.done} / {self.goal}  ·  {fmt_minutes(self.secs)}" + ("  ·  goal reached 🎉" if reached else "")
        p.drawText(QRectF(16, 8, r.width() - 32, 18), Qt.AlignVCenter | Qt.AlignRight, right)
        n = max(1, self.goal)
        gap = 4
        seg = (r.width() - 32 - gap * (n - 1)) / n
        p.setPen(Qt.NoPen)
        for i in range(n):
            p.setBrush(P.c("focus") if i < self.done else P.overlay(.08))
            p.drawRoundedRect(QRectF(16 + i * (seg + gap), 34, seg, 6), 3, 3)


class TimerPage(QWidget):
    def __init__(self, ctl):
        super().__init__()
        self.ctl = ctl
        self.setObjectName("page")
        v = QVBoxLayout(self)
        v.setContentsMargins(4, 4, 4, 14)
        v.setSpacing(0)

        self.phase = PhaseLabel()
        self.phase.clicked.connect(self._phase_menu)
        v.addWidget(self.phase, 0, Qt.AlignHCenter)
        v.addSpacing(6)

        self.ring = Ring()
        self.ring.setToolTip("Click to start or pause")
        self.ring.clicked.connect(ctl.timer.toggle)
        v.addWidget(self.ring, 1)
        v.addSpacing(10)  # keeps the ring clear of the cycle dots when the window is small

        self.dots = Dots()
        v.addWidget(self.dots)
        v.addSpacing(14)

        self.task_box = QWidget()  # task picker (advanced mode)
        tb = QVBoxLayout(self.task_box)
        tb.setContentsMargins(0, 0, 0, 14)
        self.task = Chip("No task selected", G.TASKS, max_width=320)
        self.task.clicked.connect(self._task_menu)
        tb.addWidget(self.task, 0, Qt.AlignHCenter)
        v.addWidget(self.task_box)

        row = QHBoxLayout()
        row.setSpacing(22)
        row.addStretch()
        self.reset_btn = IconButton(G.RESET, 46, 18, "Restart this phase  (R)")
        self.reset_btn.clicked.connect(ctl.timer.reset)
        self.play = PlayButton()
        self.play.clicked.connect(ctl.timer.toggle)
        self.skip_btn = IconButton(G.SKIP, 46, 18, "Skip to the next phase  (S)")
        self.skip_btn.clicked.connect(ctl.timer.skip)
        for w in (self.reset_btn, self.play, self.skip_btn):
            row.addWidget(w, 0, Qt.AlignVCenter)
        row.addStretch()
        v.addLayout(row)
        v.addSpacing(12)

        self.extras = QWidget()  # +5 min and background sound (advanced mode)
        row2 = QHBoxLayout(self.extras)
        row2.setContentsMargins(0, 0, 0, 0)
        row2.setSpacing(8)
        row2.addStretch()
        self.plus = Chip("+5 min", G.ADD)
        self.plus.setToolTip("Add 5 minutes to this phase")
        self.plus.clicked.connect(lambda: ctl.timer.extend(5))
        self.amb = Chip("Sound off", G.MUSIC)
        self.amb.setToolTip("Background sound while you focus")
        self.amb.clicked.connect(self._ambient_menu)
        row2.addWidget(self.plus)
        row2.addWidget(self.amb)
        row2.addStretch()
        v.addWidget(self.extras)
        v.addSpacing(16)

        self.today = TodayBar()
        v.addWidget(self.today)

    def apply_mode(self, advanced):
        for w in (self.task_box, self.extras, self.today):
            w.setVisible(advanced)

    # -- updates --------------------------------------------------------
    def refresh(self):
        t, s = self.ctl.timer, self.ctl.s
        color = phase_color(t.phase)
        self.phase.set(phase_name(t.phase), color)
        self.play.set_color(color)
        self.play.set_playing(t.running)
        n = s["long_every"]
        self.dots.set(n, n if t.phase == "long" else min(t.cycle, n), color)
        task = self.ctl.active_task()
        if task:
            self.task.set(task["title"], G.TASKS, "focus", f"{task['pomos']}/{task['estimate']} 🍅")
        else:
            self.task.set("No task selected", G.TASKS, "muted", None)
        name = s["ambient"]
        if name == "Off":
            self.amb.set("Sound off", G.MUTE, "muted", None)
        else:
            playing = self.ctl.ambient_playing()
            busy = not self.ctl.sounds.is_ready(name)
            self.amb.set(name, G.MUSIC, "focus" if playing else "muted", "preparing…" if busy and playing else None)
        today = self.ctl.store.daily(1)
        secs, pomos = next(iter(today.values()))
        self.today.set(pomos, s["goal"], secs + (t.elapsed() if t.phase == "focus" else 0))
        self.tick()

    def tick(self):
        t = self.ctl.timer
        if t.running:
            sub = f"ends at {hhmm(t.end)}"
        elif t.fresh:
            sub = f"{t.duration // 60} min  ·  press space to start"
        else:
            sub = f"Paused  ·  {int(t.progress() * 100)}% done"
        self.ring.set_state(t.progress(), phase_color(t.phase), clock_text(t.remaining), sub, t.running)

    # -- menus ----------------------------------------------------------
    def _popup(self, menu, anchor):
        menu.exec(anchor.mapToGlobal(QPoint(0, anchor.height() + 4)))

    def _phase_menu(self):
        m = QMenu(self)
        for key in PHASE_NAMES:
            a = m.addAction(("✓  " if key == self.ctl.timer.phase else "     ") + phase_name(key))
            a.triggered.connect(lambda _=False, k=key: self.ctl.timer.set_phase(k))
        self._popup(m, self.phase)

    def _task_menu(self):
        m = QMenu(self)
        tasks = self.ctl.store.tasks(done=False)
        active = self.ctl.s["active_task"]
        for t in tasks[:15]:
            a = m.addAction(("✓  " if t["id"] == active else "     ") + f"{t['title']}    {t['pomos']}/{t['estimate']}")
            a.triggered.connect(lambda _=False, i=t["id"]: self.ctl.set_active_task(i))
        if not tasks:
            m.addAction("     No tasks yet").setEnabled(False)
        m.addSeparator()
        m.addAction("     No task").triggered.connect(lambda: self.ctl.set_active_task(None))
        m.addAction("     Manage tasks…").triggered.connect(lambda: self.ctl.go_page(1))
        self._popup(m, self.task)

    def _ambient_menu(self):
        s = self.ctl.s
        m = QMenu(self)
        for name in ["Off"] + list(AMBIENT):
            a = m.addAction(("✓  " if name == s["ambient"] else "     ") + name)
            a.triggered.connect(lambda _=False, n=name: self.ctl.set_setting("ambient", n))
        m.addSeparator()
        box = QWidget()
        h = QHBoxLayout(box)
        h.setContentsMargins(14, 6, 14, 6)
        h.addWidget(label("Volume", "muted"))
        slider = QSlider(Qt.Horizontal)
        slider.setRange(0, 100)
        slider.setValue(s["ambient_volume"])
        slider.setFixedWidth(150)
        slider.valueChanged.connect(lambda v: self.ctl.set_setting("ambient_volume", v))
        h.addWidget(slider)
        act = QWidgetAction(m)
        act.setDefaultWidget(box)
        m.addAction(act)
        b = m.addAction(("✓  " if s["ambient_in_breaks"] else "     ") + "Keep playing during breaks")
        b.triggered.connect(lambda: self.ctl.set_setting("ambient_in_breaks", not s["ambient_in_breaks"]))
        self._popup(m, self.amb)


# =============================================================================
# Tasks
# =============================================================================
class TaskList(QListWidget):
    reordered = Signal()

    def __init__(self, draggable):
        super().__init__()
        self.setMouseTracking(True)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setSelectionMode(QAbstractItemView.NoSelection)
        self.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        self.setFocusPolicy(Qt.NoFocus)
        self.setSpacing(0)
        if draggable:
            self.setDragDropMode(QAbstractItemView.InternalMove)
            self.setDefaultDropAction(Qt.MoveAction)

    def dropEvent(self, e):
        super().dropEvent(e)
        self.reordered.emit()

    def ids(self):
        return [self.item(i).data(Qt.UserRole)["id"] for i in range(self.count())]


class TaskDelegate(QStyledItemDelegate):
    ROW = 52

    def __init__(self, page):
        super().__init__(page)
        self.page = page

    def sizeHint(self, opt, idx):
        return QSize(opt.rect.width(), self.ROW)

    def _rects(self, rect):
        r = QRectF(rect).adjusted(0, 3, 0, -3)
        check = QRectF(r.x() + 14, r.center().y() - 9, 18, 18)
        delete = QRectF(r.right() - 34, r.center().y() - 13, 26, 26)
        return r, check, delete

    def paint(self, p, opt, idx):
        t = idx.data(Qt.UserRole)
        p.save()
        p.setRenderHint(p.RenderHint.Antialiasing)
        r, check, delete = self._rects(opt.rect)
        active = t["id"] == self.page.ctl.s["active_task"] and not t["done"]
        hover = bool(opt.state & QStyle.State_MouseOver)
        p.setPen(Qt.NoPen if P.dark else QPen(P.c("border"), 1))
        p.setBrush(P.c("surface2") if active else P.c("raised") if hover else P.c("surface"))
        p.drawRoundedRect(r.adjusted(.5, .5, -.5, -.5), 10, 10)
        p.setPen(Qt.NoPen)
        if active:
            p.setBrush(P.c("focus"))
            p.drawRoundedRect(QRectF(r.x(), r.y() + 12, 3, r.height() - 24), 1.5, 1.5)
        if t["done"]:
            p.setBrush(P.c("short"))
            p.drawEllipse(check)
            p.setPen(ink_on(P.short))
            p.setFont(icon_font(10))
            p.drawText(check, Qt.AlignCenter, G.CHECK)
        else:
            p.setPen(QPen(P.c("text" if hover else "muted"), 1.5))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(check.adjusted(1, 1, -1, -1))
        # pomodoro dots and count on the right
        est, done = max(1, t["estimate"]), t["pomos"]
        shown = min(10, max(est, done))
        count = f"{done}/{est}"
        cw = QFontMetrics(font(8.5)).horizontalAdvance(count)
        right = (delete.left() - 6) if hover else (r.right() - 14)
        p.setFont(font(8.5))
        p.setPen(P.c("muted"))
        p.drawText(QRectF(right - cw, r.y(), cw, r.height()), Qt.AlignVCenter | Qt.AlignRight, count)
        x = right - cw - 10 - shown * 11
        dots_left = x
        for i in range(shown):
            c = QRectF(x + i * 11, r.center().y() - 3.5, 7, 7)
            if i < done:
                p.setPen(Qt.NoPen)
                p.setBrush(P.c("over") if i >= est else P.c("focus"))
            else:
                p.setPen(QPen(P.c("faint"), 1.3))
                p.setBrush(Qt.NoBrush)
            p.drawEllipse(c)
        f = font(10, 500 if active else 400)
        f.setStrikeOut(bool(t["done"]))
        p.setFont(f)
        p.setPen(P.c("muted" if t["done"] else "text"))
        title_r = QRectF(check.right() + 12, r.y(), dots_left - check.right() - 22, r.height())
        p.drawText(title_r, Qt.AlignVCenter | Qt.AlignLeft,
                   QFontMetrics(f).elidedText(t["title"], Qt.ElideRight, int(title_r.width())))
        if hover:
            p.setPen(P.c("muted"))
            p.setFont(icon_font(12))
            p.drawText(delete, Qt.AlignCenter, G.DELETE)
        p.restore()

    def editorEvent(self, event, model, opt, idx):
        if event.type() == event.Type.MouseButtonRelease and event.button() == Qt.LeftButton:
            t = idx.data(Qt.UserRole)
            _r, check, delete = self._rects(opt.rect)
            pos = event.position()
            if check.adjusted(-6, -6, 6, 6).contains(pos):
                self.page.toggle_done(t)
                return True
            if delete.contains(pos):
                self.page.remove(t)
                return True
            if not t["done"]:
                self.page.ctl.set_active_task(t["id"])
        return False

    def createEditor(self, parent, opt, idx):
        e = QLineEdit(parent)
        e.setFrame(False)
        return e

    def setEditorData(self, editor, idx):
        editor.setText(idx.data(Qt.UserRole)["title"])
        editor.selectAll()

    def setModelData(self, editor, model, idx):
        title = editor.text().strip()
        if title:
            self.page.rename(idx.data(Qt.UserRole), title)

    def updateEditorGeometry(self, editor, opt, idx):
        r, check, _ = self._rects(opt.rect)
        editor.setGeometry(int(check.right() + 6), int(r.center().y() - 16), int(r.width() - check.right() - 70), 32)


class TasksPage(QWidget):
    def __init__(self, ctl):
        super().__init__()
        self.ctl = ctl
        self.setObjectName("page")
        v = QVBoxLayout(self)
        v.setContentsMargins(4, 8, 4, 14)
        v.setSpacing(10)
        v.addWidget(label("Tasks", "h1"))
        v.addWidget(label("Click a task to focus on it. Finished sessions are logged against it. "
                          "Drag to reorder, double-click to rename.", "faint", wrap=True))

        add = QHBoxLayout()
        add.setSpacing(6)
        self.input = QLineEdit()
        self.input.setPlaceholderText("Add a task…")
        self.input.setFixedHeight(36)
        self.input.returnPressed.connect(self.add)
        self.est = Stepper(1, 1, 12, " 🍅", width=46)
        self.est.setToolTip("How many pomodoros you think it'll take")
        add_btn = IconButton(G.ADD, 36, 15, "Add task", color="text", shape="rounded")
        add_btn.clicked.connect(self.add)
        add.addWidget(self.input, 1)
        add.addWidget(self.est)
        add.addWidget(add_btn)
        v.addLayout(add)

        self.delegate = TaskDelegate(self)
        self.open = TaskList(draggable=True)
        self.open.setItemDelegate(self.delegate)
        self.open.reordered.connect(lambda: ctl.store.reorder(self.open.ids()))
        self.open.setContextMenuPolicy(Qt.CustomContextMenu)
        self.open.customContextMenuRequested.connect(lambda pos: self._menu(self.open, pos))
        v.addWidget(self.open, 1)
        self.empty = label("No tasks yet.\nAdd what you're working on above.", "muted")
        self.empty.setAlignment(Qt.AlignCenter)
        v.addWidget(self.empty, 1)

        head = QHBoxLayout()
        self.done_toggle = Chip("Completed", G.DOWN)
        self.done_toggle.clicked.connect(self._toggle_done_list)
        self.clear_btn = Chip("Clear", G.DELETE)
        self.clear_btn.setToolTip("Hide completed tasks (their stats are kept)")
        self.clear_btn.clicked.connect(self.clear_completed)
        head.addWidget(self.done_toggle)
        head.addStretch()
        head.addWidget(self.clear_btn)
        v.addLayout(head)
        self.done = TaskList(draggable=False)
        self.done.setItemDelegate(self.delegate)
        self.done.setContextMenuPolicy(Qt.CustomContextMenu)
        self.done.customContextMenuRequested.connect(lambda pos: self._menu(self.done, pos))
        self.done.setVisible(False)
        v.addWidget(self.done)

    def refresh(self):
        tasks = self.ctl.store.tasks()
        open_, done = [t for t in tasks if not t["done"]], [t for t in tasks if t["done"]]
        for lst, rows in ((self.open, open_), (self.done, done)):
            lst.clear()
            for t in rows:
                it = QListWidgetItem()
                it.setData(Qt.UserRole, t)
                it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsEditable | (Qt.ItemIsDragEnabled if not t["done"] else Qt.NoItemFlags))
                lst.addItem(it)
        self.open.setVisible(bool(open_))
        self.empty.setVisible(not open_)
        self.done_toggle.set(f"Completed ({len(done)})", G.DOWN if self.done.isVisible() else G.RIGHT)
        self.done_toggle.setVisible(bool(done))
        self.clear_btn.setVisible(bool(done))
        self.done.setFixedHeight(min(4, len(done)) * TaskDelegate.ROW + 4)
        if not done:
            self.done.setVisible(False)

    def _toggle_done_list(self):
        self.done.setVisible(not self.done.isVisible())
        self.refresh()

    def add(self):
        title = self.input.text().strip()
        if not title:
            return
        tid = self.ctl.store.add_task(title, self.est.value)
        self.input.clear()
        self.est.set_value(1)
        if self.ctl.s["active_task"] is None:
            self.ctl.set_active_task(tid)
        else:
            self.ctl.tasks_changed.emit()

    def toggle_done(self, t):
        self.ctl.store.set_done(t["id"], not t["done"])
        if not t["done"] and self.ctl.s["active_task"] == t["id"]:
            nxt = [x for x in self.ctl.store.tasks(done=False)]
            self.ctl.set_active_task(nxt[0]["id"] if nxt else None)
        else:
            self.ctl.tasks_changed.emit()

    def remove(self, t):
        self.ctl.store.archive_task(t["id"])
        if self.ctl.s["active_task"] == t["id"]:
            self.ctl.set_active_task(None)
        else:
            self.ctl.tasks_changed.emit()

    def rename(self, t, title):
        self.ctl.store.update_task(t["id"], title=title)
        QTimer.singleShot(0, self.ctl.tasks_changed.emit)

    def set_estimate(self, t, n):
        self.ctl.store.update_task(t["id"], estimate=n)
        self.ctl.tasks_changed.emit()

    def clear_completed(self):
        self.ctl.store.clear_completed()
        self.ctl.tasks_changed.emit()

    def _menu(self, lst, pos):
        it = lst.itemAt(pos)
        if not it:
            return
        t = it.data(Qt.UserRole)
        m = QMenu(self)
        if not t["done"]:
            m.addAction("Focus on this").triggered.connect(lambda: self.ctl.set_active_task(t["id"]))
        m.addAction("Rename").triggered.connect(lambda: lst.editItem(it))
        est = m.addMenu("Estimate")
        for n in range(1, 11):
            est.addAction(("✓  " if n == t["estimate"] else "     ") + f"{n} 🍅").triggered.connect(
                lambda _=False, n=n: self.set_estimate(t, n))
        m.addAction("Mark not done" if t["done"] else "Mark done").triggered.connect(lambda: self.toggle_done(t))
        m.addSeparator()
        m.addAction("Delete").triggered.connect(lambda: self.remove(t))
        m.exec(lst.viewport().mapToGlobal(pos))


# =============================================================================
# Stats
# =============================================================================
class StatCard(Card):
    def __init__(self, caption):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(2)
        v.addWidget(label(caption.upper(), "h2"))
        self.value = label("—")
        self.value.setFont(font(15, 600, display=True))
        self.sub = label("", "faint")
        v.addWidget(self.value)
        v.addWidget(self.sub)

    def set(self, value, sub):
        self.value.setText(value)
        self.sub.setText(sub)


class Segmented(QWidget):
    changed = Signal(int)

    def __init__(self, options):
        super().__init__()
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(4)
        self.chips = []
        for i, o in enumerate(options):
            c = Chip(o)
            c.setFixedHeight(26)
            c.clicked.connect(lambda _=False, i=i: self.select(i, True))
            h.addWidget(c)
            self.chips.append(c)
        self.select(0)

    def select(self, i, emit=False):
        self.index = i
        for j, c in enumerate(self.chips):
            c.selected = j == i
            c.update()
        if emit:
            self.changed.emit(i)


class StatsPage(QWidget):
    def __init__(self, ctl):
        super().__init__()
        self.ctl = ctl
        self.setObjectName("page")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        body = QWidget()
        body.setObjectName("page")
        v = QVBoxLayout(body)
        v.setContentsMargins(4, 8, 10, 14)
        v.setSpacing(10)
        outer.addWidget(scroller(body))

        v.addWidget(label("Stats", "h1"))
        cards = QHBoxLayout()
        cards.setSpacing(8)
        self.c_today, self.c_streak, self.c_week = StatCard("Today"), StatCard("Streak"), StatCard("This week")
        for c in (self.c_today, self.c_streak, self.c_week):
            cards.addWidget(c, 1)
        v.addLayout(cards)

        self.range_days = 7
        card, cv = self._card("Focus time")
        self.range = Segmented(["7 days", "30 days"])
        self.range.changed.connect(self._set_range)
        cv.itemAt(0).layout().addWidget(self.range)
        self.bars = BarChart(160)
        cv.addWidget(self.bars)
        v.addWidget(card)

        card, cv = self._card("Last 6 months")
        self.heat = Heatmap(26)
        cv.addWidget(self.heat)
        v.addWidget(card)

        card, cv = self._card("When you focus  ·  30 days")
        self.hours = BarChart(110)
        cv.addWidget(self.hours)
        v.addWidget(card)

        card, cv = self._card("Top tasks  ·  7 days")
        self.tasks = RowBars()
        cv.addWidget(self.tasks)
        v.addWidget(card)

        card, cv = self._card("All time")
        self.all_time = label("", "muted", wrap=True)
        cv.addWidget(self.all_time)
        row = QHBoxLayout()
        exp = QPushButton("Export CSV")
        exp.clicked.connect(self._export)
        row.addWidget(exp)
        row.addStretch()
        cv.addLayout(row)
        v.addWidget(card)
        v.addStretch()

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

    def _set_range(self, i):
        self.range_days = (7, 30)[i]
        self.refresh()

    def refresh(self):
        st, s = self.ctl.store, self.ctl.s
        goal_secs = s["goal"] * s["focus"] * 60
        days = st.daily(max(14, self.range_days))
        today = dt.date.today()
        t_secs, t_pomos = days[today]
        self.c_today.set(fmt_minutes(t_secs), f"{t_pomos} pomodoro{'s' * (t_pomos != 1)}")
        streak = st.streak()
        self.c_streak.set(f"🔥 {streak}" if streak else "0", "days in a row" if streak != 1 else "day")
        monday = today - dt.timedelta(days=today.weekday())
        this_week = sum(v[0] for d, v in days.items() if d >= monday)
        last_start = monday - dt.timedelta(days=7)
        last_week = sum(v[0] for d, v in days.items() if last_start <= d < last_start + (today - monday) + dt.timedelta(days=1))
        if last_week:
            change = (this_week - last_week) / last_week * 100
            sub = f"{'+' if change >= 0 else ''}{change:.0f}% vs last week"
        else:
            sub = "first week tracked" if not any(v[0] for d, v in days.items() if d < monday) else "nothing last week"
        self.c_week.set(fmt_minutes(this_week), sub)

        rng = list(days.items())[-self.range_days:]
        items = []
        for i, (d, (secs, pomos)) in enumerate(rng):
            if self.range_days == 7:
                lab = "Today" if d == today else d.strftime("%a")
            else:
                lab = d.strftime("%d").lstrip("0") if (len(rng) - 1 - i) % 5 == 0 else ""
            tip = f"{d.strftime('%a %b %d')}  ·  {fmt_minutes(secs)}  ·  {pomos} 🍅"
            items.append((lab, secs, tip, d == today))
        self.bars.set_data(items, P.focus, goal_secs)

        self.heat.set_data({d: v[0] for d, v in st.daily(26 * 7 + 7).items()}, P.focus)

        hours = st.hourly(30)
        names = {0: "12a", 6: "6a", 12: "12p", 18: "6p"}
        now_h = dt.datetime.now().hour
        self.hours.set_data([(names.get(h, ""), v, f"{h:02d}:00  ·  {fmt_minutes(v)}", h == now_h)
                             for h, v in enumerate(hours)], P.long)

        self.tasks.set_data([(r["title"], r["secs"], f"{fmt_minutes(r['secs'])}  ·  {r['pomos']} 🍅")
                             for r in st.task_totals(7)], P.focus)

        tot = st.totals()
        best = f"best day {fmt_minutes(tot['best'][1])} on {tot['best'][0].strftime('%b %d')}" if tot["best"] else ""
        parts = [f"{fmt_minutes(tot['secs'])} focused", f"{tot['pomos']} pomodoros",
                 f"{tot['days']} active day{'s' * (tot['days'] != 1)}", best,
                 f"{tot['distractions']} distraction{'s' * (tot['distractions'] != 1)} caught"]
        self.all_time.setText("  ·  ".join(p for p in parts if p))

    def _export(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export sessions",
                                              os.path.join(os.path.expanduser("~"), "Documents",
                                                           f"pomodoro-{dt.date.today()}.csv"), "CSV (*.csv)")
        if path:
            self.ctl.store.export_csv(path)


# =============================================================================
# Settings
# =============================================================================
class SettingsPage(QWidget):
    def __init__(self, ctl):
        super().__init__()
        self.ctl = ctl
        self.setObjectName("page")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        body = QWidget()
        body.setObjectName("page")
        self.v = QVBoxLayout(body)
        self.v.setContentsMargins(4, 8, 10, 20)
        self.v.setSpacing(8)
        outer.addWidget(scroller(body))
        self.v.addWidget(label("Settings", "h1"))
        s = ctl.s
        tones = list(TONES)
        self.advanced_only = []

        c = self._section("Appearance")
        self.mode = Segmented(["Simple", "Advanced"])
        self.mode.changed.connect(lambda i: ctl.set_setting("mode", ("simple", "advanced")[i]))
        self._row(c, "Mode", "Advanced adds tasks, Day, stats, sounds and more", self.mode)
        self.theme = Dropdown(MODES, s["theme"], 150)
        self.theme.changed.connect(lambda v: ctl.set_setting("theme", v))
        self.theme_sub = self._row(c, "Theme", " ", self.theme)
        self.swatches = Swatches(s["accent"])
        self.swatches.changed.connect(lambda v: ctl.set_setting("accent", v))
        self._row(c, "Accent color", "Ring, buttons and charts", self.swatches)

        c = self._section("Timer")
        self._row(c, "Focus", None, self._stepper("focus", 1, 180, " min"))
        self._row(c, "Short break", None, self._stepper("short", 1, 60, " min"))
        self._row(c, "Long break", None, self._stepper("long", 1, 90, " min"))
        self._row(c, "Long break after", "Focus sessions before a long break",
                  self._stepper("long_every", 2, 8, "", width=40))
        self._row(c, "Daily goal", "Pomodoros you want to finish each day", self._stepper("goal", 1, 24, " 🍅", width=50),
                  advanced=True)
        self._row(c, "Auto-start breaks", None, self._toggle("auto_breaks"))
        self._row(c, "Auto-start focus", "After a break, start the next session on its own", self._toggle("auto_focus"))

        c = self._section("Sound")
        self._row(c, "Focus finished", None, self._tone("tone_focus_end", tones))
        self._row(c, "Break finished", None, self._tone("tone_break_end", tones))
        self._row(c, "Alert volume", None, self._slider("alert_volume", preview=True))
        amb = Dropdown(["Off"] + list(AMBIENT), s["ambient"], 150)
        amb.changed.connect(lambda v: ctl.set_setting("ambient", v))
        self.amb_dropdown = amb
        self._row(c, "Background sound", "Plays while you focus", amb, advanced=True)
        self._row(c, "Background volume", None, self._slider("ambient_volume"), advanced=True)
        self._row(c, "Keep playing during breaks", None, self._toggle("ambient_in_breaks"), advanced=True)

        c = self._section("Notifications & window")
        self._row(c, "Windows notification", "When a focus session or break ends", self._toggle("notify"))
        self._row(c, "Bring window to front", "When time's up and the window is open", self._toggle("bring_front"))
        self._row(c, "Minimize to taskbar pill", "A live mini timer beside the clock", self._toggle("pill"))
        self._row(c, "Tray icon", "A live countdown icon by the clock", self._toggle("tray"))
        self._row(c, "Always on top", None, self._toggle("on_top"))
        self._row(c, "Close button keeps it running", "Closing shrinks it to the taskbar instead of quitting",
                  self._toggle("close_to_pill"), advanced=True)
        self._row(c, "Start with Windows", "Opens quietly as the taskbar pill", self._toggle("autostart"))

        c = self._section("Global hotkeys", advanced=True)
        self._row(c, "Enable", "Work from any app, even when this window is hidden", self._toggle("hotkeys"))
        self._row(c, "Start / pause", None, self._hotkey("hk_toggle"))
        self._row(c, "Skip", None, self._hotkey("hk_skip"))
        self._row(c, "Show / hide window", None, self._hotkey("hk_show"))
        self.hk_status = label("", "faint", wrap=True)
        c.layout().addWidget(self.hk_status)

        c = self._section("Focus guard", advanced=True)
        c.layout().addWidget(label("During focus, if a distracting app or site stays in front, you get a gentle "
                                   "nudge. Nothing is blocked or changed on your PC.", "faint", wrap=True))
        self._row(c, "Enable", None, self._toggle("guard"))
        self._row(c, "Nudge after", "Seconds of distraction before the nudge", self._stepper("guard_grace", 3, 120, " s"))
        c.layout().addWidget(label("Apps  (one per line, e.g. Discord or steam.exe)", "muted"))
        c.layout().addWidget(self._lines("guard_apps"))
        c.layout().addWidget(label("Sites  (matched against the browser's tab title)", "muted"))
        c.layout().addWidget(self._lines("guard_sites"))

        c = self._section("Time tracking", advanced=True)
        c.layout().addWidget(label("Records which app, site and window is in front, so the Day tab can show where your "
                                   "time went. Private/incognito windows are never recorded by title. Everything stays "
                                   "on this PC.", "faint", wrap=True))
        self._row(c, "Track my time", None, self._toggle("track"))
        self._row(c, "Count me away after", "No mouse or keyboard input for this long (videos still count)",
                  self._stepper("track_idle", 1, 30, " min"))
        keep = {30: "30 days", 90: "90 days", 365: "1 year", 0: "Forever"}
        d = Dropdown(list(keep.values()), keep.get(self.ctl.s["track_days"], "90 days"), 130)
        d.changed.connect(lambda v: self.ctl.set_setting("track_days", {n: k for k, n in keep.items()}[v]))
        self._row(c, "Keep history for", None, d)
        c.layout().addWidget(label("Never record window titles for  (one app per line)", "muted"))
        c.layout().addWidget(self._lines("track_exclude"))
        row = QHBoxLayout()
        wipe = QPushButton("Delete tracking history…")
        wipe.setObjectName("danger")
        wipe.clicked.connect(self._delete_tracking)
        row.addWidget(wipe)
        row.addStretch()
        c.layout().addLayout(row)

        c = self._section("Data", advanced=True)
        row = QHBoxLayout()
        b = QPushButton("Open data folder")
        b.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(APPDIR)))
        r = QPushButton("Reset stats…")
        r.setObjectName("danger")
        r.clicked.connect(self._reset_stats)
        row.addWidget(b)
        row.addWidget(r)
        row.addStretch()
        c.layout().addLayout(row)
        self.v.addWidget(label("Pomodoro  ·  everything stays on your PC", "faint"))
        self.v.addStretch()
        self.show_hotkey_status()
        self.sync()
        self.apply_mode(s["mode"] == "advanced")

    # -- builders -------------------------------------------------------
    def _section(self, title, advanced=False):
        box = QWidget()
        outer = QVBoxLayout(box)
        outer.setContentsMargins(0, 8, 0, 0)
        outer.setSpacing(8)
        outer.addWidget(label(title.upper(), "h2"))
        card = Card()
        lay = QVBoxLayout(card)
        lay.setContentsMargins(16, 10, 12, 12)
        lay.setSpacing(6)
        outer.addWidget(card)
        self.v.addWidget(box)
        if advanced:
            self.advanced_only.append(box)
        return card

    def _row(self, card, title, sub, control, advanced=False):
        box = QWidget()
        row = QHBoxLayout(box)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)
        text = QVBoxLayout()
        text.setSpacing(0)
        text.addWidget(label(title))
        sub_label = None
        if sub:
            sub_label = label(sub, "faint", wrap=True)
            text.addWidget(sub_label)
        row.addLayout(text, 1)
        row.addWidget(control, 0, Qt.AlignVCenter | Qt.AlignRight)
        card.layout().addWidget(box)
        if advanced:
            self.advanced_only.append(box)
        return sub_label

    def apply_mode(self, advanced):
        for w in self.advanced_only:
            w.setVisible(advanced)
        self.mode.select(1 if advanced else 0)

    def _stepper(self, key, lo, hi, suffix, width=64):
        st = Stepper(self.ctl.s[key], lo, hi, suffix, width)
        st.changed.connect(lambda v: self.ctl.set_setting(key, v))
        return st

    def _toggle(self, key):
        t = Toggle(bool(self.ctl.s[key]))
        t.toggled.connect(lambda on: self.ctl.set_setting(key, on))
        return t

    def _slider(self, key, preview=False):
        sl = QSlider(Qt.Horizontal)
        sl.setRange(0, 100)
        sl.setValue(self.ctl.s[key])
        sl.setFixedWidth(150)
        sl.valueChanged.connect(lambda v: self.ctl.set_setting(key, v))
        if preview:
            sl.sliderReleased.connect(lambda: self.ctl.sounds.tone(self.ctl.s["tone_focus_end"], sl.value()))
        return sl

    def _tone(self, key, tones):
        box = QWidget()
        h = QHBoxLayout(box)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(4)
        d = Dropdown(tones, self.ctl.s[key], 130)
        d.changed.connect(lambda v: (self.ctl.set_setting(key, v), self.ctl.sounds.tone(v, self.ctl.s["alert_volume"])))
        play = IconButton(G.PLAY, 32, 13, "Preview")
        play.clicked.connect(lambda: self.ctl.sounds.tone(self.ctl.s[key], self.ctl.s["alert_volume"]))
        h.addWidget(d)
        h.addWidget(play)
        return box

    def _hotkey(self, key):
        e = QKeySequenceEdit(QKeySequence(self.ctl.s[key]))
        e.setMaximumSequenceLength(1)
        e.setFixedWidth(150)
        e.editingFinished.connect(lambda: self._set_hotkey(key, e))
        return e

    def _set_hotkey(self, key, edit):
        text = edit.keySequence().toString(QKeySequence.PortableText).split(",")[0].strip()
        self.ctl.set_setting(key, text)
        self.show_hotkey_status()

    def show_hotkey_status(self):
        errs = self.ctl.hotkey_errors
        names = {"hk_toggle": "Start / pause", "hk_skip": "Skip", "hk_show": "Show / hide"}
        if not self.ctl.s["hotkeys"]:
            self.hk_status.setText("")
        elif errs:
            self.hk_status.setText("⚠  Couldn't register: " + ", ".join(names[k] for k in errs)
                                   + ". Another app may be using that combination, or it needs Ctrl/Alt/Shift/Win.")
        else:
            self.hk_status.setText("✓  All hotkeys active.")

    def _lines(self, key):
        e = QPlainTextEdit("\n".join(self.ctl.s[key]))
        e.setFixedHeight(84)
        timer = QTimer(e)
        timer.setSingleShot(True)
        timer.setInterval(500)
        timer.timeout.connect(lambda: self.ctl.set_setting(
            key, [ln.strip() for ln in e.toPlainText().splitlines() if ln.strip()]))
        e.textChanged.connect(timer.start)
        return e

    def _reset_stats(self):
        box = QMessageBox(QMessageBox.Warning, "Reset stats",
                          "Delete every logged focus session? Tasks are kept. This can't be undone.",
                          QMessageBox.Cancel | QMessageBox.Yes, self)
        box.button(QMessageBox.Yes).setText("Delete history")
        if box.exec() == QMessageBox.Yes:
            self.ctl.store.reset_stats()
            self.ctl.timer.logged.emit()

    THEME_NOTES = {"Dark": "Easy on the eyes", "Light": "Bright and clean", "Midnight": "Pure black, made for OLED screens",
                   "Nord": "Cool arctic blues", "Paper": "Warm, low-glare light"}

    def _delete_tracking(self):
        box = QMessageBox(QMessageBox.Warning, "Delete tracking history",
                          "Delete everything the time tracker has recorded? Pomodoro sessions and tasks are kept. "
                          "This can't be undone.", QMessageBox.Cancel | QMessageBox.Yes, self)
        box.button(QMessageBox.Yes).setText("Delete")
        if box.exec() == QMessageBox.Yes:
            self.ctl.delete_tracking()

    def sync(self):
        s = self.ctl.s
        self.amb_dropdown.set_value(s["ambient"])
        self.theme.set_value(s["theme"])
        self.swatches.set_value(s["accent"])
        if s["theme"] == "Match Windows":
            self.theme_sub.setText(f"Follows your Windows setting ({P.name.lower()} right now)")
        else:
            self.theme_sub.setText(self.THEME_NOTES.get(s["theme"], ""))
