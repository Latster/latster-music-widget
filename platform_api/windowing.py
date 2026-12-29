import os
import signal

from .paths import is_linux


def configure_display_backend(platform_name=None):
    """Force X11 GDK backend on Linux so RGBA windowing and Keybinder work reliably."""
    if is_linux(platform_name):
        os.environ["GDK_BACKEND"] = "x11"


def is_wayland_session(platform_name=None):
    return is_linux(platform_name) and os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland"


def apply_widget_window_chrome(window, platform_name=None):
    """Apply frameless desktop-widget window hints cleanly across platforms."""
    window.set_skip_taskbar_hint(True)
    window.set_skip_pager_hint(True)
    if is_linux(platform_name):
        window.stick()


def apply_widget_layer(window, layer, platform_name=None):
    """Apply always-on-top / desktop-layer and non-focusable hints safely."""
    window.set_keep_above(layer == "above")
    if hasattr(window, "set_keep_below"):
        window.set_keep_below(layer == "below")
    window.set_accept_focus(False)
    if hasattr(window, "set_focus_on_map"):
        window.set_focus_on_map(False)


class HotkeyManager:
    """Lazy OS-guarded global hotkey manager (X11 Keybinder on Linux)."""

    def __init__(self, platform_name=None):
        self._linux = is_linux(platform_name)
        self._keybinder = None
        self.bound_key = None
        if self._linux:
            try:
                import gi
                gi.require_version("Keybinder", "3.0")
                from gi.repository import Keybinder
                Keybinder.init()
                self._keybinder = Keybinder
            except Exception:
                self._keybinder = None

    def unbind(self):
        if self.bound_key and self._keybinder is not None:
            try:
                self._keybinder.unbind(self.bound_key)
            except Exception:
                pass
        self.bound_key = None

    def bind(self, key, callback):
        self.unbind()
        if not key:
            return "off"
        if not self._linux:
            return "unsupported"
        if self._keybinder is None:
            return "missing"
        try:
            ok = bool(self._keybinder.bind(key, callback))
        except Exception:
            ok = False
        if ok:
            self.bound_key = key
        return "ok" if ok else "failed"


def install_termination_handlers(on_quit, glib_module=None, platform_name=None):
    """Register SIGINT/SIGTERM cleanup handlers using GLibUnix on POSIX when available."""
    if is_linux(platform_name) and glib_module is not None:
        glib_unix = None
        try:
            from gi.repository import GLibUnix
            glib_unix = GLibUnix
        except ImportError:
            glib_unix = None

        def add_sig(signum):
            if glib_unix is not None:
                try:
                    glib_unix.signal_add(glib_module.PRIORITY_DEFAULT, signum, lambda *_: (on_quit(), False)[1], None)
                    return
                except TypeError:
                    try:
                        glib_unix.signal_add(glib_module.PRIORITY_DEFAULT, signum, lambda *_: (on_quit(), False)[1])
                        return
                    except TypeError:
                        pass
            glib_module.unix_signal_add(glib_module.PRIORITY_DEFAULT, signum, lambda *_: (on_quit(), False)[1])

        for sig_name in ("SIGTERM", "SIGINT"):
            sig = getattr(signal, sig_name, None)
            if sig is not None:
                try:
                    add_sig(sig)
                except Exception:
                    pass
        return

    for sig_name in ("SIGTERM", "SIGINT"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            try:
                signal.signal(sig, lambda *_args: on_quit())
            except Exception:
                pass
