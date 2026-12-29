import json
import os
from pathlib import PurePosixPath
import re
import zipfile

from .config import (
    PACK_PRESET_KEYS,
    backup_config,
    latest_config_backup,
    load_config,
    load_config_backup,
    sanitize,
    save_config,
)

PACK_FORMAT_VERSION = 1
PACK_APP_ID = "music_widget"
PACK_MANIFEST_MEMBER = "manifest.json"
PACK_CONFIG_MEMBER = "music_widget/config.json"

MAX_MANIFEST_BYTES = 256 * 1024
MAX_CONFIG_BYTES = 1024 * 1024

_WIN_DRIVE_RE = re.compile(r"^[A-Za-z]:[/\\]?")


class PackError(ValueError):
    """Raised when a .latster theme pack fails validation or processing."""


def pack_slug(name):
    """Convert a pack name into a clean lowercase filename slug."""
    slug = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return slug or "latster-pack"


def _validate_zip_member(name):
    """Reject empty, absolute, backslash, or parent-traversing ZIP member paths."""
    if not name or "\x00" in name or "\\" in name or name.startswith("/"):
        raise PackError(f"Unsafe path in pack archive: {name!r}")
    parts = PurePosixPath(name).parts
    if not parts or ".." in parts or _WIN_DRIVE_RE.match(parts[0]):
        raise PackError(f"Unsafe path in pack archive: {name!r}")


def _is_hardcoded_local_path(value):
    """Return True if a string looks like a local filesystem path."""
    if not isinstance(value, str):
        return False
    text = value.strip()
    if not text:
        return False
    if text.startswith(("/", "~/", "~\\")):
        return True
    return bool(_WIN_DRIVE_RE.match(text))


def _read_zip_json(zf, member_name, max_bytes):
    """Read and parse a size-bounded UTF-8 JSON object from a ZIP member."""
    try:
        info = zf.getinfo(member_name)
    except KeyError as exc:
        raise PackError(f"Pack is missing required file: {member_name}") from exc

    if info.is_dir():
        raise PackError(f"Expected file but found directory: {member_name}")
    if info.file_size > max_bytes:
        raise PackError(f"{member_name} exceeds maximum allowed size ({max_bytes} bytes)")

    with zf.open(info, "r") as handle:
        raw = handle.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise PackError(f"{member_name} exceeds maximum allowed size ({max_bytes} bytes)")

    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PackError(f"Invalid JSON in {member_name}: {exc}") from exc

    if not isinstance(data, dict):
        raise PackError(f"{member_name} must contain a JSON object")
    return data


def validate_manifest(manifest, required_app=PACK_APP_ID):
    """Validate root manifest.json structure and app compatibility."""
    if not isinstance(manifest, dict):
        raise PackError("manifest.json must be a JSON object")

    fmt_ver = manifest.get("format_version")
    if isinstance(fmt_ver, bool) or not isinstance(fmt_ver, int) or fmt_ver != PACK_FORMAT_VERSION:
        raise PackError(f"Unsupported format_version in manifest.json: {fmt_ver!r}")

    pack_name = manifest.get("pack_name")
    if not isinstance(pack_name, str) or not pack_name.strip():
        raise PackError("manifest.json requires a non-empty pack_name")

    author = manifest.get("author")
    if not isinstance(author, str):
        raise PackError("manifest.json requires an author string")

    apps = manifest.get("apps")
    if not isinstance(apps, list) or not apps or not all(isinstance(a, str) and a.strip() for a in apps):
        raise PackError("manifest.json requires a non-empty list of app names")
    if required_app and required_app not in apps:
        raise PackError(f"Pack targets {', '.join(apps)}, not {required_app}")

    return {
        "format_version": fmt_ver,
        "pack_name": pack_name.strip(),
        "author": author.strip() or "Anonymous",
        "apps": list(apps),
    }


def export_latster_pack(dest_path, cfg, pack_name, author="", apps=None):
    """Export portable visual/layout settings into a unified .latster ZIP pack."""
    title = (pack_name or "").strip()
    if not title:
        raise PackError("Pack name cannot be empty")
    creator = (author or "").strip() or "Anonymous"

    if apps is None:
        app_list = [PACK_APP_ID]
    else:
        if not isinstance(apps, (list, tuple)) or not apps or not all(isinstance(a, str) and a.strip() for a in apps):
            raise PackError("apps must be a non-empty list of app identifiers")
        app_list = list(apps)
        if PACK_APP_ID not in app_list:
            app_list.insert(0, PACK_APP_ID)

    clean = sanitize(cfg)
    preset = {k: clean[k] for k in PACK_PRESET_KEYS}
    for key, val in preset.items():
        if _is_hardcoded_local_path(val):
            raise PackError(f"Refusing to export local path in {key}: {val}")

    manifest = {
        "format_version": PACK_FORMAT_VERSION,
        "pack_name": title,
        "author": creator,
        "apps": app_list,
    }

    parent = os.path.dirname(os.path.abspath(dest_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp_path = f"{dest_path}.tmp"
    try:
        with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(PACK_MANIFEST_MEMBER, json.dumps(manifest, indent=2) + "\n")
            zf.writestr(PACK_CONFIG_MEMBER, json.dumps(preset, indent=2, sort_keys=True) + "\n")
        os.replace(tmp_path, dest_path)
    except Exception:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass
        raise

    return {"path": dest_path, "manifest": manifest, "config": preset}


def import_latster_pack(pack_path, current_cfg=None, app_name="latster-music-widget", backup=True, save=True):
    """Validate and apply a .latster pack while preserving behavioral preferences."""
    if not os.path.isfile(pack_path):
        raise PackError(f"Pack file not found: {pack_path}")

    try:
        with zipfile.ZipFile(pack_path, "r") as zf:
            infos = zf.infolist()
            for info in infos:
                _validate_zip_member(getattr(info, "orig_filename", info.filename))
                _validate_zip_member(info.filename)

            manifest = validate_manifest(_read_zip_json(zf, PACK_MANIFEST_MEMBER, MAX_MANIFEST_BYTES))
            raw_preset = _read_zip_json(zf, PACK_CONFIG_MEMBER, MAX_CONFIG_BYTES)
    except zipfile.BadZipFile as exc:
        raise PackError(f"Invalid .latster archive: {exc}") from exc

    base = sanitize(current_cfg if current_cfg is not None else load_config(app_name))
    incoming = {k: raw_preset[k] for k in PACK_PRESET_KEYS if k in raw_preset}
    merged = sanitize({**base, **incoming})

    backup_path = backup_config(base, app_name) if backup else None
    if save and not save_config(merged, app_name):
        raise PackError("Could not write updated configuration file")

    changed = [k for k in PACK_PRESET_KEYS if merged[k] != base[k]]
    return {
        "manifest": manifest,
        "config": merged,
        "backup_path": backup_path,
        "changed": changed,
    }


def revert_last_pack(app_name="latster-music-widget", save=True):
    """Restore the most recent timestamped config backup saved before pack import."""
    backup_file = latest_config_backup(app_name)
    if not backup_file:
        raise PackError("No config backup available to revert")

    try:
        restored = load_config_backup(backup_file)
    except (OSError, ValueError) as exc:
        raise PackError(f"Could not read backup file: {exc}") from exc

    if save:
        if not save_config(restored, app_name):
            raise PackError("Could not write restored configuration file")
        try:
            os.remove(backup_file)
        except OSError:
            pass
    return restored
