"""The Win32 bits Qt doesn't expose: taskbar geometry, title-bar colors, hotkeys, the foreground window."""
import ctypes
import os
import threading
import winreg
from ctypes import wintypes as wt

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")
shell32 = ctypes.WinDLL("shell32")
ENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)


def _sig(fn, args, res):
    fn.argtypes, fn.restype = args, res


_sig(user32.FindWindowW, [wt.LPCWSTR, wt.LPCWSTR], wt.HWND)
_sig(user32.FindWindowExW, [wt.HWND, wt.HWND, wt.LPCWSTR, wt.LPCWSTR], wt.HWND)
_sig(user32.GetWindowRect, [wt.HWND, ctypes.POINTER(wt.RECT)], wt.BOOL)
_sig(user32.IsWindowVisible, [wt.HWND], wt.BOOL)
_sig(user32.EnumChildWindows, [wt.HWND, ENUMPROC, wt.LPARAM], wt.BOOL)
_sig(user32.SetWindowPos, [wt.HWND, wt.HWND] + [ctypes.c_int] * 4 + [wt.UINT], wt.BOOL)
_sig(user32.GetForegroundWindow, [], wt.HWND)
_sig(user32.GetWindowTextW, [wt.HWND, wt.LPWSTR, ctypes.c_int], ctypes.c_int)
_sig(user32.GetWindowThreadProcessId, [wt.HWND, ctypes.POINTER(wt.DWORD)], wt.DWORD)
_sig(user32.ShowWindow, [wt.HWND, ctypes.c_int], wt.BOOL)
_sig(user32.RegisterHotKey, [wt.HWND, ctypes.c_int, wt.UINT, wt.UINT], wt.BOOL)
_sig(user32.UnregisterHotKey, [wt.HWND, ctypes.c_int], wt.BOOL)
_sig(kernel32.OpenProcess, [wt.DWORD, wt.BOOL, wt.DWORD], wt.HANDLE)
_sig(kernel32.QueryFullProcessImageNameW, [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)], wt.BOOL)
_sig(kernel32.CloseHandle, [wt.HANDLE], wt.BOOL)
_sig(dwmapi.DwmSetWindowAttribute, [wt.HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD], ctypes.c_long)
_sig(shell32.SHQueryUserNotificationState, [ctypes.POINTER(ctypes.c_int)], ctypes.c_long)
_sig(shell32.SetCurrentProcessExplicitAppUserModelID, [wt.LPCWSTR], ctypes.c_long)


def set_app_id(app_id):
    """Group our windows under our own taskbar identity instead of python.exe's."""
    try:
        shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
    except Exception:
        pass


def _colorref(hex_color):
    h = hex_color.lstrip("#")
    return int(h[0:2], 16) | int(h[2:4], 16) << 8 | int(h[4:6], 16) << 16


def _dwm(hwnd, attr, value):
    v = ctypes.c_int(value)
    return dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), ctypes.sizeof(v))


def style_titlebar(hwnd, caption, text, border, dark=True):
    """Paint the native title bar to match the app instead of the system accent color."""
    _dwm(hwnd, 20, 1 if dark else 0)  # light-on-dark or dark-on-light caption buttons
    _dwm(hwnd, 35, _colorref(caption))
    _dwm(hwnd, 36, _colorref(text))
    _dwm(hwnd, 34, _colorref(border))


def round_corners(hwnd, small=False):
    _dwm(hwnd, 33, 3 if small else 2)


def window_rect(hwnd):
    r = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def taskbar_info():
    """((l, t, r, b) of the taskbar in physical px, x where the free space next to the tray ends,
    [(l, r)] of other apps' widgets docked in it), or None."""
    tb = user32.FindWindowW("Shell_TrayWnd", None)
    if not tb:
        return None
    box = window_rect(tb)
    tray = user32.FindWindowExW(tb, None, "TrayNotifyWnd", None)
    edge = window_rect(tray)[0] if tray else box[2] - 300
    kids = []
    shell = wt.DWORD()
    user32.GetWindowThreadProcessId(tb, ctypes.byref(shell))

    def grab(h, _):
        if user32.IsWindowVisible(h):
            pid = wt.DWORD()
            user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
            kids.append((*window_rect(h), pid.value != shell.value))
        return True

    user32.EnumChildWindows(tb, ENUMPROC(grab), 0)
    moved = True
    while moved:  # hop over other widgets docked right beside the tray (clocks, prayer times...)
        moved = False
        for l, _t, r, _b, foreign in kids:
            # other apps' widgets may sit a little off the tray, or lag behind it when it resizes
            if abs(r - edge) <= (80 if foreign else 4) and 8 < edge - l < 400:
                edge, moved = l, True
    return box, edge, [(k[0], k[2]) for k in kids if k[4] and k[2] > k[0]]


# -- taskbar buttons -------------------------------------------------------
# Windows 11 draws the taskbar's buttons without windows of their own, and the leftover legacy ones report the
# wrong size, so UI Automation is the only way to learn where the icons are. Called through raw COM vtables to
# avoid another dependency.
class _GUID(ctypes.Structure):
    _fields_ = [("a", wt.DWORD), ("b", wt.WORD), ("c", wt.WORD), ("d", ctypes.c_ubyte * 8)]


class _VARIANT(ctypes.Structure):
    _fields_ = [("vt", wt.WORD), ("r1", wt.WORD), ("r2", wt.WORD), ("r3", wt.WORD),
                ("val", ctypes.c_longlong), ("pad", ctypes.c_longlong)]


_ole32 = ctypes.WinDLL("ole32")
_sig(_ole32.CoInitializeEx, [ctypes.c_void_p, wt.DWORD], ctypes.c_long)
_sig(_ole32.CoCreateInstance, [ctypes.POINTER(_GUID), ctypes.c_void_p, wt.DWORD, ctypes.POINTER(_GUID),
                               ctypes.POINTER(ctypes.c_void_p)], ctypes.c_long)
_sig(_ole32.CLSIDFromString, [wt.LPCWSTR, ctypes.POINTER(_GUID)], ctypes.c_long)


def _guid(text):
    g = _GUID()
    _ole32.CLSIDFromString(text, ctypes.byref(g))
    return g


def _com(obj, index, *args, types=()):
    """Call method `index` of a COM object's vtable; raises OSError on failure."""
    vtable = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *types)(vtable[index])(obj, *args)


def _release(obj):
    if obj:
        vtable = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        ctypes.WINFUNCTYPE(wt.ULONG, ctypes.c_void_p)(vtable[2])(obj)


class TaskbarButtons:
    """Keeps `spans`, the [(l, r)] of the taskbar's buttons in physical px, up to date from its own thread:
    UI Automation waits on Explorer, and that must never freeze the timer."""

    def __init__(self, interval=10):
        self.spans, self.interval = [], interval
        self._run, self._wake = threading.Event(), threading.Event()
        self._started = False

    def start(self):
        self._run.set()
        if not self._started:
            self._started = True
            threading.Thread(target=self._loop, daemon=True).start()

    def stop(self):
        self._run.clear()

    def refresh(self):
        """Look again now (each look costs Explorer ~80 ms, so routine ones are spaced out)."""
        self._wake.set()

    def _loop(self):
        _ole32.CoInitializeEx(None, 0)
        uia = ctypes.c_void_p()
        try:
            clsid, iid = (_guid("{FF48DBA4-60EF-4201-AA87-54103EEF594E}"),
                          _guid("{30CBE57D-D9D0-452A-AB13-7AC5AC4825EE}"))
            if _ole32.CoCreateInstance(ctypes.byref(clsid), None, 1, ctypes.byref(iid), ctypes.byref(uia)) < 0:
                return
        except OSError:
            return
        while True:
            self._run.wait()
            self._wake.clear()
            try:
                self.spans = self.scan(uia)
            except (OSError, ValueError):
                pass  # Explorer is busy or restarting: keep what we knew
            self._wake.wait(self.interval)

    @staticmethod
    def scan(uia):
        tb = user32.FindWindowW("Shell_TrayWnd", None)
        if not tb:
            return []
        out = ctypes.POINTER(ctypes.c_void_p)
        root, cond, cache, found = (ctypes.c_void_p() for _ in range(4))
        spans, n = [], ctypes.c_int()
        try:
            _com(uia, 6, tb, ctypes.byref(root), types=(wt.HWND, out))  # ElementFromHandle
            # CreatePropertyCondition(ControlType == Button)
            _com(uia, 23, 30003, _VARIANT(vt=3, val=50000), ctypes.byref(cond), types=(ctypes.c_int, _VARIANT, out))
            # Fetch every rectangle in one round trip to Explorer: CreateCacheRequest, AddProperty, FindAllBuildCache
            _com(uia, 20, ctypes.byref(cache), types=(out,))
            _com(cache, 3, 30001, types=(ctypes.c_int,))
            _com(root, 8, 4, cond, cache, ctypes.byref(found),
                 types=(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, out))
            _com(found, 3, ctypes.byref(n), types=(ctypes.POINTER(ctypes.c_int),))
            for i in range(n.value):
                el, r = ctypes.c_void_p(), wt.RECT()
                try:
                    _com(found, 4, i, ctypes.byref(el), types=(ctypes.c_int, out))
                    _com(el, 75, ctypes.byref(r), types=(ctypes.POINTER(wt.RECT),))  # CachedBoundingRectangle
                except OSError:
                    continue
                finally:
                    _release(el)
                if r.right > r.left:
                    spans.append((r.left, r.right))
        finally:
            for obj in (found, cache, cond, root):
                _release(obj)
        return spans


def nearest_free(x, w, lo, hi, taken):
    """The left edge closest to x where something w wide fits in lo..hi clear of the taken (l, r) spans.
    None if there's no room."""
    best, start = None, lo
    for l, r in sorted(taken) + [(hi, hi)]:
        end = min(l, hi)
        if end - start >= w:
            spot = max(start, min(x, end - w))
            if best is None or abs(spot - x) < abs(best - x):
                best = spot
        start = max(start, r)
    return best


def fullscreen_app_running():
    """True while a fullscreen video/game/presentation is up."""
    state = ctypes.c_int()
    try:
        shell32.SHQueryUserNotificationState(ctypes.byref(state))
    except Exception:
        return False
    return state.value in (2, 3, 4)


_WINEVENT = ctypes.WINFUNCTYPE(None, wt.HANDLE, wt.DWORD, wt.HWND, wt.LONG, wt.LONG, wt.DWORD, wt.DWORD)
_sig(user32.SetWinEventHook, [wt.DWORD, wt.DWORD, wt.HMODULE, _WINEVENT, wt.DWORD, wt.DWORD, wt.DWORD], wt.HANDLE)
_sig(user32.UnhookWinEvent, [wt.HANDLE], wt.BOOL)
_sig(user32.GetWindow, [wt.HWND, wt.UINT], wt.HWND)
_sig(user32.GetDesktopWindow, [], wt.HWND)


class StackingWatch:
    """Calls back on this thread's message loop when top-level windows change stacking order."""

    def __init__(self, callback):
        desktop = user32.GetDesktopWindow()

        def handler(_hook, event, hwnd, *_):
            if event == 3 or hwnd == desktop:
                callback()

        self._handler = _WINEVENT(handler)  # Windows holds only a raw pointer, so keep this alive
        self._hooks = []

    def start(self):
        if not self._hooks:  # EVENT_SYSTEM_FOREGROUND, EVENT_OBJECT_REORDER
            self._hooks = [user32.SetWinEventHook(e, e, None, self._handler, 0, 0, 0) for e in (3, 0x8004)]

    def stop(self):
        for h in self._hooks:
            user32.UnhookWinEvent(h)
        self._hooks = []


def behind_taskbar(hwnd):
    tb = user32.FindWindowW("Shell_TrayWnd", None)
    while tb and hwnd:
        hwnd = user32.GetWindow(hwnd, 3)  # GW_HWNDPREV: the next window up
        if hwnd == tb:
            return True
    return False


def set_topmost(hwnd, on=True):
    # HWND_TOPMOST / HWND_NOTOPMOST, without moving, resizing or activating
    user32.SetWindowPos(hwnd, wt.HWND(-1 if on else -2), 0, 0, 0, 0, 0x13)


def _personalize(name, default):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return default


def light_taskbar():
    return _personalize("SystemUsesLightTheme", 0) == 1


def apps_dark():
    """Windows' 'app mode' light/dark choice (what 'Match Windows' follows)."""
    return _personalize("AppsUseLightTheme", 1) == 0


def foreground():
    """(hwnd, exe name in lower case, window title, pid, exe path) of the window the user is looking at."""
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    title = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(hwnd, title, 512)
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    path = ""
    handle = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if handle:
        try:
            buf, size = ctypes.create_unicode_buffer(520), wt.DWORD(520)
            if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                path = buf.value
        finally:
            kernel32.CloseHandle(handle)
    return hwnd, os.path.basename(path).lower(), title.value, pid.value, path


class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.UINT), ("dwTime", wt.DWORD)]


_sig(user32.GetLastInputInfo, [ctypes.POINTER(_LASTINPUTINFO)], wt.BOOL)
_sig(kernel32.GetTickCount, [], wt.DWORD)


def idle_seconds():
    """Seconds since the last keyboard or mouse input anywhere on the PC."""
    info = _LASTINPUTINFO(ctypes.sizeof(_LASTINPUTINFO), 0)
    if not user32.GetLastInputInfo(ctypes.byref(info)):
        return 0.0
    return ((kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF) / 1000


_version = ctypes.WinDLL("version")
_sig(_version.GetFileVersionInfoSizeW, [wt.LPCWSTR, ctypes.POINTER(wt.DWORD)], wt.DWORD)
_sig(_version.GetFileVersionInfoW, [wt.LPCWSTR, wt.DWORD, wt.DWORD, ctypes.c_void_p], wt.BOOL)
_sig(_version.VerQueryValueW, [ctypes.c_void_p, wt.LPCWSTR, ctypes.POINTER(ctypes.c_void_p),
                               ctypes.POINTER(wt.UINT)], wt.BOOL)
_descriptions = {}


def app_name(path):
    """A program's friendly name ('Visual Studio Code' for code.exe), falling back to the file name."""
    if path in _descriptions:
        return _descriptions[path]
    name = os.path.splitext(os.path.basename(path))[0] or "Unknown"
    try:
        size = _version.GetFileVersionInfoSizeW(path, None)
        if size:
            data = ctypes.create_string_buffer(size)
            if _version.GetFileVersionInfoW(path, 0, size, data):
                ptr, n = ctypes.c_void_p(), wt.UINT()
                langs = []
                if _version.VerQueryValueW(data, r"\VarFileInfo\Translation", ctypes.byref(ptr), ctypes.byref(n)):
                    pairs = (wt.WORD * (n.value // 2)).from_address(ptr.value)
                    langs = [f"{pairs[i]:04x}{pairs[i + 1]:04x}" for i in range(0, len(pairs) - 1, 2)]
                for lang in langs + ["040904b0", "040904e4"]:
                    if _version.VerQueryValueW(data, rf"\StringFileInfo\{lang}\FileDescription",
                                               ctypes.byref(ptr), ctypes.byref(n)) and n.value > 1:
                        desc = ctypes.wstring_at(ptr.value, n.value - 1).strip()
                        if desc:
                            name = desc
                            break
    except Exception:
        pass
    _descriptions[path] = name
    return name


def minimize(hwnd):
    user32.ShowWindow(hwnd, 6)  # SW_MINIMIZE


# -- global hotkeys --------------------------------------------------------
_MODS = {"ctrl": 0x2, "alt": 0x1, "shift": 0x4, "meta": 0x8, "win": 0x8}
_KEYS = {"SPACE": 0x20, "PGUP": 0x21, "PGDOWN": 0x22, "END": 0x23, "HOME": 0x24, "LEFT": 0x25, "UP": 0x26,
         "RIGHT": 0x27, "DOWN": 0x28, "INS": 0x2D, "DEL": 0x2E, ";": 0xBA, "=": 0xBB, ",": 0xBC, "-": 0xBD,
         ".": 0xBE, "/": 0xBF, "`": 0xC0, "[": 0xDB, "\\": 0xDC, "]": 0xDD, "'": 0xDE}


def parse_hotkey(text):
    """'Ctrl+Alt+P' -> (modifiers, virtual key), or None if it can't be a global hotkey."""
    parts = [p.strip() for p in (text or "").split("+") if p.strip()]
    if len(parts) < 2:
        return None
    mods = 0
    for p in parts[:-1]:
        if p.lower() not in _MODS:
            return None
        mods |= _MODS[p.lower()]
    key = parts[-1].upper()
    if len(key) == 1 and key.isalnum():
        vk = ord(key)
    elif key.startswith("F") and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        vk = 0x6F + int(key[1:])
    else:
        vk = _KEYS.get(key)
    return (mods, vk) if vk else None


def register_hotkey(hwnd, hotkey_id, text):
    parsed = parse_hotkey(text)
    if not parsed:
        return False
    mods, vk = parsed
    return bool(user32.RegisterHotKey(hwnd, hotkey_id, mods | 0x4000, vk))  # MOD_NOREPEAT


def unregister_hotkey(hwnd, hotkey_id):
    user32.UnregisterHotKey(hwnd, hotkey_id)


# -- start with Windows ----------------------------------------------------
_RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"


def set_autostart(enabled, command):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN, 0, winreg.KEY_SET_VALUE) as k:
        if enabled:
            winreg.SetValueEx(k, "Pomodoro", 0, winreg.REG_SZ, command)
        else:
            try:
                winreg.DeleteValue(k, "Pomodoro")
            except FileNotFoundError:
                pass
