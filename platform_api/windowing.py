import os
import re
import shutil
import signal
import subprocess

from .paths import is_linux, is_windows

_WIN_MOD_ALT = 0x0001
_WIN_MOD_CONTROL = 0x0002
_WIN_MOD_SHIFT = 0x0004
_WIN_MOD_WIN = 0x0008
_WIN_MOD_NOREPEAT = 0x4000
_WM_HOTKEY = 0x0312

_GWL_EXSTYLE = -20
_WS_EX_TOOLWINDOW = 0x00000080
_WS_EX_NOACTIVATE = 0x08000000
_HWND_BOTTOM = 1
_HWND_TOPMOST = -1
_HWND_NOTOPMOST = -2
_SWP_NOSIZE = 0x0001
_SWP_NOMOVE = 0x0002
_SWP_NOACTIVATE = 0x0010

_ACCEL_TOKEN_RE = re.compile(r"<([^>]+)>")
_SPECIAL_VK = {
    "SPACE": 0x20,
    "RETURN": 0x0D,
    "ENTER": 0x0D,
    "TAB": 0x09,
    "ESCAPE": 0x1B,
    "ESC": 0x1B,
    "BACKSPACE": 0x08,
    "INSERT": 0x2D,
    "DELETE": 0x2E,
    "HOME": 0x24,
    "END": 0x23,
    "LEFT": 0x25,
    "UP": 0x26,
    "RIGHT": 0x27,
    "DOWN": 0x28,
}


def is_wayland_session(platform_name=None):
    return is_linux(platform_name) and os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland"


def is_qt_wayland():
    try:
        from PySide6.QtGui import QGuiApplication
        return QGuiApplication.platformName().lower().startswith("wayland")
    except Exception:
        return False


def start_system_move(widget):
    handle = widget.windowHandle()
    if handle is not None:
        try:
            return bool(handle.startSystemMove())
        except Exception:
            pass
    return False


def start_system_resize(widget, edge):
    from PySide6.QtCore import Qt

    handle = widget.windowHandle()
    if handle is None:
        return False
    qt_edges = Qt.Edges()
    if "n" in edge:
        qt_edges |= Qt.TopEdge
    if "s" in edge:
        qt_edges |= Qt.BottomEdge
    if "w" in edge:
        qt_edges |= Qt.LeftEdge
    if "e" in edge:
        qt_edges |= Qt.RightEdge
    if not qt_edges:
        return False
    try:
        return bool(handle.startSystemResize(qt_edges))
    except Exception:
        return False


def parse_accelerator(accel):
    """Parse '<Control><Alt>s' or 'Ctrl+Alt+S' into (mods_set, key_name)."""
    text = (accel or "").strip()
    if not text:
        return set(), ""
    mods = set()
    if "<" in text and ">" in text:
        for tok in _ACCEL_TOKEN_RE.findall(text):
            t = tok.strip().lower()
            if t in ("control", "ctrl", "primary"):
                mods.add("ctrl")
            elif t in ("alt", "mod1"):
                mods.add("alt")
            elif t == "shift":
                mods.add("shift")
            elif t in ("super", "meta", "win"):
                mods.add("meta")
        key = _ACCEL_TOKEN_RE.sub("", text).strip()
        return mods, key

    parts = [p.strip() for p in text.split("+") if p.strip()]
    if not parts:
        return set(), ""
    for p in parts[:-1]:
        t = p.lower()
        if t in ("ctrl", "control", "primary"):
            mods.add("ctrl")
        elif t == "alt":
            mods.add("alt")
        elif t == "shift":
            mods.add("shift")
        elif t in ("meta", "super", "win"):
            mods.add("meta")
    return mods, parts[-1]


def format_accelerator(mods, key):
    """Normalize modifiers + key name into portable GTK/config accelerator syntax."""
    if not key:
        return ""
    tokens = []
    if "ctrl" in mods:
        tokens.append("<Control>")
    if "alt" in mods:
        tokens.append("<Alt>")
    if "shift" in mods:
        tokens.append("<Shift>")
    if "meta" in mods:
        tokens.append("<Super>")
    k = key.lower() if len(key) == 1 and key.isalpha() else key
    return "".join(tokens) + k


def display_accelerator(accel):
    """Format '<Control><Alt>s' as human-readable 'Ctrl+Alt+S'."""
    mods, key = parse_accelerator(accel)
    if not key:
        return ""
    labels = []
    if "ctrl" in mods:
        labels.append("Ctrl")
    if "alt" in mods:
        labels.append("Alt")
    if "shift" in mods:
        labels.append("Shift")
    if "meta" in mods:
        labels.append("Super")
    labels.append(key.upper() if len(key) == 1 else key)
    return "+".join(labels)


def _win32_vk(key):
    if not key:
        return 0
    up = key.upper()
    if len(up) == 1 and ("A" <= up <= "Z" or "0" <= up <= "9"):
        return ord(up)
    if up.startswith("F") and up[1:].isdigit():
        num = int(up[1:])
        if 1 <= num <= 24:
            return 0x6F + num
    return _SPECIAL_VK.get(up, 0)


def _apply_win32_exstyle(hwnd):
    import ctypes
    user32 = ctypes.windll.user32
    style = user32.GetWindowLongW(hwnd, _GWL_EXSTYLE)
    user32.SetWindowLongW(hwnd, _GWL_EXSTYLE, style | _WS_EX_TOOLWINDOW | _WS_EX_NOACTIVATE)


def _apply_win32_layer(hwnd, layer):
    import ctypes
    user32 = ctypes.windll.user32
    insert_after = (
        _HWND_TOPMOST if layer == "above" else
        _HWND_BOTTOM if layer == "below" else
        _HWND_NOTOPMOST
    )
    user32.SetWindowPos(hwnd, insert_after, 0, 0, 0, 0, _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE)


def _build_widget_flags(layer="normal"):
    from PySide6.QtCore import Qt

    flags = Qt.FramelessWindowHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus
    if layer == "above":
        flags |= Qt.WindowStaysOnTopHint
    elif layer == "below":
        flags |= Qt.WindowStaysOnBottomHint
    return flags


def apply_widget_window_chrome(widget, layer="normal", platform_name=None):
    """Apply frameless translucent widget flags across Qt6 platforms."""
    from PySide6.QtCore import Qt

    flags = _build_widget_flags(layer)
    widget.setWindowFlags(flags)
    widget.setAttribute(Qt.WA_TranslucentBackground, True)
    widget.setAttribute(Qt.WA_ShowWithoutActivating, True)

    if is_windows(platform_name):
        try:
            hwnd = int(widget.winId())
            _apply_win32_exstyle(hwnd)
        except Exception:
            pass


def _apply_linux_sticky_desktop(widget):
    from PySide6.QtGui import QGuiApplication

    if QGuiApplication.platformName().lower() != "xcb":
        return
    if not shutil.which("xprop"):
        return
    handle = widget.windowHandle()
    xid = int(handle.winId()) if handle is not None else int(widget.internalWinId() or 0)
    if not xid:
        return
    try:
        subprocess.run(
            ["xprop", "-id", str(xid), "-f", "_NET_WM_DESKTOP", "32c", "-set", "_NET_WM_DESKTOP", "4294967295"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=0.3,
        )
    except (OSError, subprocess.SubprocessError):
        pass


def apply_widget_layer(widget, layer, platform_name=None):
    """Update always-on-top / bottom / normal window layering safely for Qt6."""
    from PySide6.QtCore import Qt

    was_visible = widget.isVisible()
    flags = _build_widget_flags(layer)
    recreated = widget.windowFlags() != flags

    if recreated:
        widget.setWindowFlags(flags)
        widget.setAttribute(Qt.WA_TranslucentBackground, True)
        widget.setAttribute(Qt.WA_ShowWithoutActivating, True)
        if was_visible:
            widget.show()

    if is_windows(platform_name):
        try:
            hwnd = int(widget.winId())
            _apply_win32_exstyle(hwnd)
            _apply_win32_layer(hwnd, layer)
        except Exception:
            pass
    elif is_linux(platform_name) and widget.isVisible():
        _apply_linux_sticky_desktop(widget)
    return recreated


class HotkeyManager:
    """Cross-platform global hotkey manager (Win32 RegisterHotKey; graceful fallback elsewhere)."""

    def __init__(self, platform_name=None):
        self._platform = platform_name
        self._win = is_windows(platform_name)
        self.bound_key = None
        self._hotkey_id = 0x4C54
        self._callback = None
        self._filter = None
        self._app = None

    def unbind(self):
        if self._win and self.bound_key:
            try:
                import ctypes
                ctypes.windll.user32.UnregisterHotKey(None, self._hotkey_id)
            except Exception:
                pass
        if self._filter is not None and self._app is not None:
            try:
                self._app.removeNativeEventFilter(self._filter)
            except Exception:
                pass
        self._filter = None
        self._app = None
        self._callback = None
        self.bound_key = None

    def bind(self, key, callback):
        self.unbind()
        if not key:
            return "off"
        if not self._win:
            return "unsupported"

        mods_set, key_name = parse_accelerator(key)
        vk = _win32_vk(key_name)
        if not vk:
            return "failed"

        win_mods = _WIN_MOD_NOREPEAT
        if "ctrl" in mods_set:
            win_mods |= _WIN_MOD_CONTROL
        if "alt" in mods_set:
            win_mods |= _WIN_MOD_ALT
        if "shift" in mods_set:
            win_mods |= _WIN_MOD_SHIFT
        if "meta" in mods_set:
            win_mods |= _WIN_MOD_WIN

        try:
            import ctypes
            from ctypes import wintypes
            from PySide6.QtCore import QAbstractNativeEventFilter
            from PySide6.QtWidgets import QApplication

            app = QApplication.instance()
            if app is None:
                return "failed"

            if not ctypes.windll.user32.RegisterHotKey(None, self._hotkey_id, win_mods, vk):
                return "failed"

            hotkey_id = self._hotkey_id

            class _WinHotkeyFilter(QAbstractNativeEventFilter):
                def nativeEventFilter(self, event_type, message):
                    if event_type in (b"windows_generic_MSG", "windows_generic_MSG"):
                        msg = wintypes.MSG.from_address(int(message))
                        if msg.message == _WM_HOTKEY and msg.wParam == hotkey_id:
                            callback()
                            return True, 0
                    return False, 0

            self._filter = _WinHotkeyFilter()
            self._app = app
            self._callback = callback
            app.installNativeEventFilter(self._filter)
            self.bound_key = key
            return "ok"
        except Exception:
            self.unbind()
            return "failed"


def install_termination_handlers(on_quit):
    """Install SIGINT/SIGTERM handlers that quit cleanly on the Qt main loop."""
    from PySide6.QtCore import QTimer

    pending = {"quit": False}

    def _on_signal(_signum, _frame):
        pending["quit"] = True

    for sig_name in ("SIGTERM", "SIGINT"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            try:
                signal.signal(sig, _on_signal)
            except Exception:
                pass

    timer = QTimer()
    timer.setInterval(200)

    def _poll():
        if pending["quit"]:
            pending["quit"] = False
            timer.stop()
            on_quit()

    timer.timeout.connect(_poll)
    timer.start()
    return timer
