import os
import plistlib
import sys

from .paths import is_linux, is_macos, is_windows

WIN_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_LEGACY_LINUX_DESKTOP = "music-widget.desktop"


def _linux_autostart_dir():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "autostart")


def _macos_plist_path(app_name):
    return os.path.join(os.path.expanduser("~"), "Library", "LaunchAgents", f"com.latster.{app_name}.plist")


def _default_exec_parts():
    if getattr(sys, "frozen", False):
        return [sys.executable]
    return [sys.executable, os.path.realpath(sys.argv[0])]


def _default_exec_cmd():
    return " ".join(f'"{part}"' for part in _default_exec_parts())


def autostart_entry_path(app_name="latster-music-widget", platform_name=None):
    if is_windows(platform_name):
        return f"HKCU\\{WIN_RUN_KEY}\\{app_name}"
    if is_macos(platform_name):
        return _macos_plist_path(app_name)
    return os.path.join(_linux_autostart_dir(), f"{app_name}.desktop")


def _win_reg_mod():
    import winreg
    return winreg


def is_enabled(app_name="latster-music-widget", platform_name=None):
    if is_windows(platform_name):
        try:
            winreg = _win_reg_mod()
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, WIN_RUN_KEY, 0, winreg.KEY_READ) as key:
                winreg.QueryValueEx(key, app_name)
                return True
        except OSError:
            return False
    if is_macos(platform_name):
        return os.path.isfile(_macos_plist_path(app_name))
    if is_linux(platform_name):
        folder = _linux_autostart_dir()
        for name in (f"{app_name}.desktop", _LEGACY_LINUX_DESKTOP):
            if os.path.isfile(os.path.join(folder, name)):
                return True
        return False
    return False


def enable(
    app_name="latster-music-widget",
    exec_cmd=None,
    icon_path=None,
    display_name="Latster Music Widget",
    comment="Latster desktop music widget",
    platform_name=None,
):
    if is_windows(platform_name):
        cmd = exec_cmd if isinstance(exec_cmd, str) else _default_exec_cmd()
        try:
            winreg = _win_reg_mod()
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, WIN_RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, app_name, 0, winreg.REG_SZ, cmd)
            return True
        except OSError:
            return False

    if is_macos(platform_name):
        plist_path = _macos_plist_path(app_name)
        os.makedirs(os.path.dirname(plist_path), exist_ok=True)
        if isinstance(exec_cmd, (list, tuple)):
            prog_args = list(exec_cmd)
        elif isinstance(exec_cmd, str) and exec_cmd.strip():
            prog_args = ["/bin/sh", "-c", exec_cmd]
        else:
            prog_args = _default_exec_parts()
        payload = {
            "Label": f"com.latster.{app_name}",
            "ProgramArguments": prog_args,
            "RunAtLoad": True,
            "KeepAlive": False,
        }
        tmp = plist_path + ".tmp"
        try:
            with open(tmp, "wb") as f:
                plistlib.dump(payload, f)
            os.replace(tmp, plist_path)
            return True
        except OSError:
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except OSError:
                pass
            return False

    if is_linux(platform_name):
        cmd = exec_cmd if isinstance(exec_cmd, str) else _default_exec_cmd()
        path = os.path.join(_linux_autostart_dir(), f"{app_name}.desktop")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        lines = [
            "[Desktop Entry]",
            "Type=Application",
            f"Name={display_name}",
            f"Comment={comment}",
            f"Exec={cmd}",
        ]
        if icon_path:
            lines.append(f"Icon={icon_path}")
        lines.extend([
            "Terminal=false",
            f"StartupWMClass={app_name}",
            "X-GNOME-Autostart-enabled=true",
        ])
        tmp = path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
            os.replace(tmp, path)
            return True
        except OSError:
            return False

    return False


def disable(app_name="latster-music-widget", platform_name=None):
    if is_windows(platform_name):
        try:
            winreg = _win_reg_mod()
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, WIN_RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, app_name)
            return True
        except OSError:
            return False

    if is_macos(platform_name):
        path = _macos_plist_path(app_name)
        try:
            if os.path.exists(path):
                os.remove(path)
            return True
        except OSError:
            return False

    if is_linux(platform_name):
        removed = False
        folder = _linux_autostart_dir()
        for name in (f"{app_name}.desktop", _LEGACY_LINUX_DESKTOP):
            path = os.path.join(folder, name)
            try:
                if os.path.exists(path):
                    os.remove(path)
                    removed = True
            except OSError:
                pass
        return removed

    return False
