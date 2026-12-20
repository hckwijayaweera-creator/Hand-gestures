"""Everything that actually does something on the PC (mouse, keyboard, windows)."""
import os
import sys
import time
import webbrowser

IS_WIN = sys.platform == "win32"

# (id, label, kind, parameter hint or None, repeat interval in seconds)
#   once   : runs one time when the gesture is recognised
#   hold   : runs continuously for as long as the gesture is held
#   repeat : runs once immediately, then again every interval while held
ACTIONS = [
    ("move_cursor", "Move the mouse cursor (follows your index fingertip)", "hold", None, 0),
    ("drag", "Hold left mouse button and drag (while held)", "hold", None, 0),
    ("left_click", "Left click", "once", None, 0),
    ("double_click", "Double click", "once", None, 0),
    ("right_click", "Right click", "once", None, 0),
    ("scroll_up", "Scroll up (while held)", "repeat", None, 0.05),
    ("scroll_down", "Scroll down (while held)", "repeat", None, 0.05),
    ("minimize_window", "Minimize the current window", "once", None, 0),
    ("maximize_window", "Maximize / restore the current window", "once", None, 0),
    ("close_window", "Close the current window", "once", None, 0),
    ("show_desktop", "Show desktop (Win+D)", "once", None, 0),
    ("switch_window", "Switch to previous window (Alt+Tab)", "once", None, 0),
    ("task_view", "Task view (Win+Tab)", "once", None, 0),
    ("volume_up", "Volume up (while held)", "repeat", None, 0.2),
    ("volume_down", "Volume down (while held)", "repeat", None, 0.2),
    ("volume_mute", "Mute / unmute", "once", None, 0),
    ("play_pause", "Play / pause media", "once", None, 0),
    ("next_track", "Next track", "once", None, 0),
    ("prev_track", "Previous track", "once", None, 0),
    ("screenshot", "Screenshot tool (Win+Shift+S)", "once", None, 0),
    ("custom_hotkey", "Press a keyboard shortcut...", "once", "Shortcut, e.g. ctrl+shift+s", 0),
    ("run_program", "Open a program, file or website...", "once", "Full path or https:// link", 0),
    ("toggle_pause", "Pause / resume gesture control", "once", None, 0),
]

ACTION_BY_ID = {a[0]: a for a in ACTIONS}
ACTION_LABEL = {a[0]: a[1] for a in ACTIONS}
LABEL_TO_ID = {a[1]: a[0] for a in ACTIONS}


def action_kind(action_id):
    a = ACTION_BY_ID.get(action_id)
    return a[2] if a else "once"


def action_hint(action_id):
    a = ACTION_BY_ID.get(action_id)
    return a[3] if a else None


def repeat_interval(action_id):
    a = ACTION_BY_ID.get(action_id)
    return a[4] if a else 0


# ---------------------------------------------------------------- keyboard map
VK = {
    "ctrl": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B,
    "tab": 0x09, "enter": 0x0D, "esc": 0x1B, "space": 0x20, "backspace": 0x08,
    "delete": 0x2E, "insert": 0x2D, "home": 0x24, "end": 0x23,
    "pageup": 0x21, "pagedown": 0x22,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "volumeup": 0xAF, "volumedown": 0xAE, "volumemute": 0xAD,
    "playpause": 0xB3, "nexttrack": 0xB0, "prevtrack": 0xB1,
    "printscreen": 0x2C,
}
ALIASES = {
    "control": "ctrl", "windows": "win", "cmd": "win", "super": "win",
    "escape": "esc", "return": "enter", "del": "delete", "ins": "insert",
    "pgup": "pageup", "pgdn": "pagedown", "prtsc": "printscreen",
}
EXTENDED = {0x2E, 0x2D, 0x24, 0x23, 0x21, 0x22, 0x25, 0x26, 0x27, 0x28}


def parse_hotkey(text):
    """'ctrl+shift+s' -> [0x11, 0x10, 0x53]; None if it cannot be understood."""
    keys = []
    for part in (text or "").lower().replace(" ", "").split("+"):
        if not part:
            continue
        part = ALIASES.get(part, part)
        if part in VK:
            keys.append(VK[part])
        elif len(part) == 1 and part.isalnum():
            keys.append(ord(part.upper()))
        elif part.startswith("f") and part[1:].isdigit() and 1 <= int(part[1:]) <= 24:
            keys.append(0x70 + int(part[1:]) - 1)
        else:
            return None
    return keys or None


# ---------------------------------------------------------------- back-ends
class NullBackend:
    """Used off Windows (and in tests): records what would have been done."""

    def __init__(self):
        self.calls = []
        self._pos = (0, 0)

    def screen_size(self):
        return 1920, 1080

    def cursor_pos(self):
        return self._pos

    def set_cursor(self, x, y):
        self._pos = (x, y)
        self.calls.append(("move", x, y))

    def mouse(self, button, down):
        self.calls.append(("mouse", button, down))

    def click(self, button, count=1):
        self.calls.append(("click", button, count))

    def wheel(self, delta):
        self.calls.append(("wheel", delta))

    def hotkey(self, keys):
        self.calls.append(("hotkey", tuple(keys)))

    def window(self, op):
        self.calls.append(("window", op))

    def open(self, target):
        self.calls.append(("open", target))


class WinBackend:
    SHELL_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}

    def __init__(self):
        import ctypes
        from ctypes import wintypes as wt

        self.ct = ctypes
        self.wt = wt
        u = ctypes.windll.user32
        self.u = u
        u.GetForegroundWindow.restype = wt.HWND
        u.GetForegroundWindow.argtypes = []
        u.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
        u.IsZoomed.argtypes = [wt.HWND]
        u.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
        u.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
        u.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
        u.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
        u.mouse_event.argtypes = [wt.DWORD, wt.DWORD, wt.DWORD, wt.DWORD, ctypes.c_size_t]
        u.keybd_event.argtypes = [wt.BYTE, wt.BYTE, wt.DWORD, ctypes.c_size_t]

    def screen_size(self):
        return self.u.GetSystemMetrics(0), self.u.GetSystemMetrics(1)

    def cursor_pos(self):
        pt = self.wt.POINT()
        self.u.GetCursorPos(self.ct.byref(pt))
        return pt.x, pt.y

    def set_cursor(self, x, y):
        self.u.SetCursorPos(int(x), int(y))

    _FLAGS = {
        "left": (0x0002, 0x0004),
        "right": (0x0008, 0x0010),
        "middle": (0x0020, 0x0040),
    }

    def mouse(self, button, down):
        d, up = self._FLAGS[button]
        self.u.mouse_event(d if down else up, 0, 0, 0, 0)

    def click(self, button, count=1):
        for _ in range(count):
            self.mouse(button, True)
            self.mouse(button, False)
            if count > 1:
                time.sleep(0.04)

    def wheel(self, delta):
        self.u.mouse_event(0x0800, 0, 0, delta & 0xFFFFFFFF, 0)

    def hotkey(self, keys):
        for vk in keys:
            self.u.keybd_event(vk, 0, 0x1 if vk in EXTENDED else 0, 0)
        time.sleep(0.01)
        for vk in reversed(keys):
            self.u.keybd_event(vk, 0, (0x1 if vk in EXTENDED else 0) | 0x2, 0)

    def _foreground(self):
        hwnd = self.u.GetForegroundWindow()
        if not hwnd:
            return None
        buf = self.ct.create_unicode_buffer(256)
        self.u.GetClassNameW(hwnd, buf, 256)
        if buf.value in self.SHELL_CLASSES:
            return None
        return hwnd

    def window(self, op):
        hwnd = self._foreground()
        if not hwnd:
            return
        if op == "minimize":
            self.u.ShowWindow(hwnd, 6)  # SW_MINIMIZE
        elif op == "maximize":
            self.u.ShowWindow(hwnd, 9 if self.u.IsZoomed(hwnd) else 3)  # RESTORE / MAXIMIZE
        elif op == "close":
            self.u.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE

    def open(self, target):
        if target.lower().startswith(("http://", "https://")):
            webbrowser.open(target)
        else:
            os.startfile(os.path.expandvars(target))  # noqa: S606 - user-chosen target


def make_backend():
    return WinBackend() if IS_WIN else NullBackend()


# ---------------------------------------------------------------- runner
class ActionRunner:
    """Executes actions. Reads smoothing and the cursor area live from the config."""

    def __init__(self, cfg, backend=None, log=None):
        self.cfg = cfg
        self.b = backend or make_backend()
        self.log = log or (lambda msg: None)
        self._pos = None
        self._dragging = False

    # -- helpers ---------------------------------------------------------
    def _move_cursor(self, tip):
        if tip is None:
            return
        x0, y0, x1, y1 = self.cfg.data["calibration"]["cursor_rect"]
        nx = min(1.0, max(0.0, (tip[0] - x0) / max(x1 - x0, 1e-3)))
        ny = min(1.0, max(0.0, (tip[1] - y0) / max(y1 - y0, 1e-3)))
        sw, sh = self.b.screen_size()
        tx, ty = nx * (sw - 1), ny * (sh - 1)
        if self._pos is None:
            self._pos = tuple(float(v) for v in self.b.cursor_pos())
        alpha = 1.0 - min(0.95, max(0.0, float(self.cfg.data["settings"]["smoothing"])))
        px, py = self._pos
        nxp, nyp = px + (tx - px) * alpha, py + (ty - py) * alpha
        self._pos = (nxp, nyp)
        if abs(nxp - px) + abs(nyp - py) >= 1.0:
            self.b.set_cursor(int(round(nxp)), int(round(nyp)))

    # -- hold actions ----------------------------------------------------
    def begin(self, action, param, tip):
        try:
            self._pos = None
            if action == "drag":
                self.b.mouse("left", True)
                self._dragging = True
            self.tick(action, param, tip)
        except Exception as exc:  # never let an action kill the tracker
            self.log(f"{action} failed: {exc}")

    def tick(self, action, param, tip):
        try:
            if action in ("move_cursor", "drag"):
                self._move_cursor(tip)
        except Exception as exc:
            self.log(f"{action} failed: {exc}")

    def end(self, action):
        try:
            if action == "drag" and self._dragging:
                self.b.mouse("left", False)
                self._dragging = False
        except Exception as exc:
            self.log(f"{action} failed: {exc}")

    def release_all(self):
        self.end("drag")
        self._pos = None

    # -- one-shot / repeating actions -------------------------------------
    def fire(self, action, param=""):
        b = self.b
        try:
            if action == "left_click":
                b.click("left")
            elif action == "double_click":
                b.click("left", 2)
            elif action == "right_click":
                b.click("right")
            elif action == "scroll_up":
                b.wheel(120)
            elif action == "scroll_down":
                b.wheel(-120)
            elif action == "minimize_window":
                b.window("minimize")
            elif action == "maximize_window":
                b.window("maximize")
            elif action == "close_window":
                b.window("close")
            elif action == "show_desktop":
                b.hotkey([0x5B, 0x44])
            elif action == "switch_window":
                b.hotkey([0x12, 0x09])
            elif action == "task_view":
                b.hotkey([0x5B, 0x09])
            elif action == "volume_up":
                b.hotkey([VK["volumeup"]])
            elif action == "volume_down":
                b.hotkey([VK["volumedown"]])
            elif action == "volume_mute":
                b.hotkey([VK["volumemute"]])
            elif action == "play_pause":
                b.hotkey([VK["playpause"]])
            elif action == "next_track":
                b.hotkey([VK["nexttrack"]])
            elif action == "prev_track":
                b.hotkey([VK["prevtrack"]])
            elif action == "screenshot":
                b.hotkey([0x5B, 0x10, 0x53])
            elif action == "custom_hotkey":
                keys = parse_hotkey(param)
                if keys:
                    b.hotkey(keys)
                else:
                    self.log(f"Unknown shortcut: {param!r}")
            elif action == "run_program":
                if param:
                    b.open(param)
        except Exception as exc:
            self.log(f"{action} failed: {exc}")
