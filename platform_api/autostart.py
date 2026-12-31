import os
import plistlib
import shutil
import sys

from .paths import is_linux, is_macos, is_windows

WIN_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_LEGACY_LINUX_DESKTOP = "music-widget.desktop"
_LAUNCHER_DESKTOP_FILES = ("latster.desktop", "latster-launcher.desktop")
_LAUNCHER_BINS = ("latster-launcher", "latster")


def _linux_autostart_dir():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "autostart")


def _linux_applications_dirs():
    dirs = []
    data_home = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    dirs.append(os.path.join(data_home, "applications"))
    data_dirs = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    for entry in data_dirs.split(":"):
        entry = entry.strip()
        if entry:
            dirs.append(os.path.join(entry, "applications"))
    return dirs


def is_latster_launcher_installed(platform_name=None):
    """Return True if the unified Latster launcher app or .desktop entry is installed."""
    if not is_linux(platform_name):
        return False
    for app_dir in _linux_applications_dirs():
        for desktop_name in _LAUNCHER_DESKTOP_FILES:
            if os.path.isfile(os.path.join(app_dir, desktop_name)):
                return True
    for name in _LAUNCHER_BINS:
        if shutil.which(name):
            return True
    for fixed in ("/opt/latster/latster-launcher", "/usr/bin/latster-launcher", "/usr/bin/latster"):
        if os.path.exists(fixed):
            return True
    return False


def _has_themed_icon(app_name):
    data_home = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    data_dirs = [data_home] + [
        p.strip() for p in (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":") if p.strip()
    ]
    for base in data_dirs:
        if os.path.isfile(os.path.join(base, "icons", "hicolor", "256x256", "apps", f"{app_name}.png")):
            return True
    return False


def _sync_desktop_contents(content, hide, app_name=None):
    lines = content.splitlines()
    out = []
    found_nodisplay = False
    normalize_icon = bool(app_name and _has_themed_icon(app_name))
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("NoDisplay="):
            found_nodisplay = True
            if hide:
                out.append("NoDisplay=true")
            continue
        if normalize_icon and stripped.startswith("Icon=") and "/" in stripped:
            out.append(f"Icon={app_name}")
            continue
        out.append(line)
    if hide and not found_nodisplay:
        out.append("NoDisplay=true")
    return "\n".join(out) + "\n"


def sync_linux_desktop_entry(app_name="latster-music-widget", platform_name=None):
    """Sync NoDisplay=true on the desktop entry while keeping icon/WMClass matching active."""
    if not is_linux(platform_name):
        return False
    hide = is_latster_launcher_installed(platform_name=platform_name)
    app_dirs = _linux_applications_dirs()
    user_desktop = os.path.join(app_dirs[0], f"{app_name}.desktop")

    if os.path.isfile(user_desktop):
        try:
            with open(user_desktop, "r", encoding="utf-8") as f:
                orig = f.read()
        except OSError:
            return False
        updated = _sync_desktop_contents(orig, hide, app_name)
        if updated == orig:
            return True
        tmp = user_desktop + f".{os.getpid()}.tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(updated)
            os.replace(tmp, user_desktop)
            return True
        except OSError:
            return False

    for sys_dir in app_dirs[1:]:
        sys_desktop = os.path.join(sys_dir, f"{app_name}.desktop")
        if os.path.isfile(sys_desktop):
            try:
                with open(sys_desktop, "r", encoding="utf-8") as f:
                    orig = f.read()
            except OSError:
                return False
            updated = _sync_desktop_contents(orig, hide, app_name)
            if updated == orig:
                return True
            try:
                os.makedirs(app_dirs[0], exist_ok=True)
                tmp = user_desktop + f".{os.getpid()}.tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write(updated)
                os.replace(tmp, user_desktop)
                return True
            except OSError:
                return False
    return False


def _macos_plist_path(app_name):
    return os.path.join(os.path.expanduser("~"), "Library", "LaunchAgents", f"com.latster.{app_name}.plist")


def _default_exec_parts(app_name="latster-music-widget", platform_name=None):
    if getattr(sys, "frozen", False):
        if is_linux(platform_name):
            wrapper = f"/usr/bin/{app_name}"
            if os.path.isfile(wrapper):
                return [wrapper]
        return [sys.executable]
    return [sys.executable, os.path.realpath(sys.argv[0])]


def _default_exec_cmd(app_name="latster-music-widget", platform_name=None):
    return " ".join(f'"{part}"' for part in _default_exec_parts(app_name, platform_name))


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
        cmd = exec_cmd if isinstance(exec_cmd, str) else _default_exec_cmd(app_name, platform_name)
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
            prog_args = _default_exec_parts(app_name, platform_name)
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
        cmd = exec_cmd if isinstance(exec_cmd, str) else _default_exec_cmd(app_name, platform_name)
        icon = icon_path if icon_path is not None else app_name
        path = os.path.join(_linux_autostart_dir(), f"{app_name}.desktop")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        lines = [
            "[Desktop Entry]",
            "Type=Application",
            f"Name={display_name}",
            f"Comment={comment}",
            f"Exec={cmd}",
        ]
        if icon:
            lines.append(f"Icon={icon}")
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
