import os
import sys
import tempfile

_PACKAGE_ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def is_windows(platform_name=None):
    plat = (platform_name or sys.platform).lower()
    return plat.startswith("win")


def is_macos(platform_name=None):
    plat = (platform_name or sys.platform).lower()
    return plat == "darwin"


def is_linux(platform_name=None):
    plat = (platform_name or sys.platform).lower()
    return plat.startswith("linux")


def config_dir(app_name="latster-music-widget", platform_name=None):
    if is_windows(platform_name):
        base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Roaming")
        return os.path.join(base, "Latster", app_name)
    if is_macos(platform_name):
        return os.path.join(os.path.expanduser("~"), "Library", "Application Support", "Latster", app_name)
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, app_name)


def config_file(app_name="latster-music-widget", platform_name=None):
    return os.path.join(config_dir(app_name, platform_name), "config.json")


def backup_dir(app_name="latster-music-widget", platform_name=None):
    return os.path.join(config_dir(app_name, platform_name), "backups")


def data_dir(app_name="latster-music-widget", platform_name=None):
    if is_windows(platform_name):
        base = (
            os.environ.get("LOCALAPPDATA")
            or os.environ.get("APPDATA")
            or os.path.join(os.path.expanduser("~"), "AppData", "Local")
        )
        return os.path.join(base, "Latster", app_name)
    if is_macos(platform_name):
        return os.path.join(os.path.expanduser("~"), "Library", "Application Support", "Latster", app_name, "data")
    base = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, "latster", app_name)


def cache_dir(app_name="latster-music-widget", platform_name=None):
    if is_windows(platform_name):
        base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
        return os.path.join(base, "Latster", app_name, "Cache")
    if is_macos(platform_name):
        return os.path.join(os.path.expanduser("~"), "Library", "Caches", "Latster", app_name)
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(base, app_name)


def runtime_dir(app_name="latster-music-widget", platform_name=None):
    if is_windows(platform_name):
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or tempfile.gettempdir()
        return os.path.join(base, "Latster", app_name)
    if is_macos(platform_name):
        base = os.environ.get("TMPDIR") or tempfile.gettempdir()
        return os.path.join(base, "latster", app_name)
    return os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()


def lock_file(app_name="latster-music-widget", platform_name=None):
    return os.path.join(runtime_dir(app_name, platform_name), f"{app_name}.ipc.json")


def assets_dir(root_dir=None):
    return os.path.join(root_dir or _PACKAGE_ROOT, "assets")


def asset_path(filename, root_dir=None):
    base = root_dir or _PACKAGE_ROOT
    for candidate in (os.path.join(base, "assets", filename), os.path.join(base, filename)):
        if os.path.isfile(candidate):
            return candidate
    return None
