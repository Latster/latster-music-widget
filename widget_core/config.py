from datetime import datetime
import json
import os
import re

from platform_api.paths import backup_dir as _platform_backup_dir, config_file as _platform_config_file

POSITIONS = ("fixed", "top-left", "top-right", "bottom-left", "bottom-right", "center")
LAYERS = ("normal", "above", "below")
LAYOUT_MODES = ("auto", "horizontal", "vertical")

PACK_PRESET_KEYS = (
    "width",
    "height",
    "art_scale",
    "art_radius",
    "card_radius",
    "show_art",
    "show_time",
    "show_volume",
    "show_extra_controls",
    "layout_mode",
    "position_mode",
    "pos_x",
    "pos_y",
    "margin",
    "layer",
    "card_color",
    "card_opacity",
    "border_color",
    "border_opacity",
    "border_width",
    "text_color",
    "accent_start",
    "accent_end",
    "adapt_to_art",
    "backdrop_opacity",
    "font_family",
    "title_size",
    "artist_size",
)
PACK_PRESERVED_KEYS = (
    "hotkey",
    "player",
    "start_visible",
    "auto_hide_idle",
    "locked",
    "monitor",
)

THEME_PRESETS = {
    "green": {
        "label": "Green",
        "card_color": "#10141c",
        "card_opacity": 0.35,
        "border_color": "#ffffff",
        "border_opacity": 0.14,
        "text_color": "#f4f6fb",
        "accent_start": "#2ec27e",
        "accent_end": "#5fe0a4",
        "adapt_to_art": False,
        "backdrop_opacity": 0.35,
    },
    "red": {
        "label": "Red",
        "card_color": "#0b090c",
        "card_opacity": 0.40,
        "border_color": "#ff5555",
        "border_opacity": 0.18,
        "text_color": "#ffffff",
        "accent_start": "#f66151",
        "accent_end": "#a51d2d",
        "adapt_to_art": False,
        "backdrop_opacity": 0.35,
    },
    "blue": {
        "label": "Blue",
        "card_color": "#0c1220",
        "card_opacity": 0.38,
        "border_color": "#60a5fa",
        "border_opacity": 0.18,
        "text_color": "#f4f6fb",
        "accent_start": "#3b82f6",
        "accent_end": "#38bdf8",
        "adapt_to_art": False,
        "backdrop_opacity": 0.35,
    },
    "album": {
        "label": "Album",
        "card_color": "#0c0e14",
        "card_opacity": 0.45,
        "border_color": "#ffffff",
        "border_opacity": 0.12,
        "text_color": "#ffffff",
        "accent_start": "#2ec27e",
        "accent_end": "#5fe0a4",
        "adapt_to_art": True,
        "backdrop_opacity": 0.42,
    },
    "minimal": {
        "label": "Minimal",
        "card_color": "#000000",
        "card_opacity": 0.18,
        "border_color": "#ffffff",
        "border_opacity": 0.08,
        "text_color": "#ffffff",
        "accent_start": "#ffffff",
        "accent_end": "#cbd5e1",
        "adapt_to_art": False,
        "backdrop_opacity": 0.0,
    },
    "light": {
        "label": "Light",
        "card_color": "#f5f6fa",
        "card_opacity": 0.80,
        "border_color": "#000000",
        "border_opacity": 0.10,
        "text_color": "#16181d",
        "accent_start": "#2563eb",
        "accent_end": "#60a5fa",
        "adapt_to_art": False,
        "backdrop_opacity": 0.0,
    },
}

DEFAULTS = {
    "width": 420,
    "height": 140,
    "art_scale": 78,
    "art_radius": 18,
    "card_radius": 24,
    "show_art": True,
    "show_time": True,
    "show_volume": True,
    "show_extra_controls": True,
    "layout_mode": "auto",
    "position_mode": "center",
    "pos_x": 100,
    "pos_y": 100,
    "margin": 24,
    "locked": False,
    "monitor": -1,
    "card_color": "#10141c",
    "card_opacity": 0.35,
    "border_color": "#ffffff",
    "border_opacity": 0.14,
    "border_width": 1,
    "text_color": "#f4f6fb",
    "accent_start": "#2ec27e",
    "accent_end": "#5fe0a4",
    "adapt_to_art": False,
    "backdrop_opacity": 0.35,
    "font_family": "",
    "title_size": 16,
    "artist_size": 13,
    "player": "auto",
    "layer": "normal",
    "start_visible": False,
    "auto_hide_idle": False,
    "hotkey": "",
}

RANGES = {
    "width": (240, 2400),
    "height": (110, 1800),
    "art_scale": (35, 95),
    "art_radius": (0, 160),
    "card_radius": (0, 80),
    "border_width": (0, 6),
    "title_size": (10, 64),
    "artist_size": (9, 48),
    "margin": (0, 400),
    "pos_x": (-10000, 20000),
    "pos_y": (-10000, 20000),
    "monitor": (-1, 15),
}
FLOATS = {
    "card_opacity": (0.0, 1.0),
    "border_opacity": (0.0, 1.0),
    "backdrop_opacity": (0.0, 0.80),
}
COLORS = ("card_color", "border_color", "text_color", "accent_start", "accent_end")
BOOLS = (
    "show_art",
    "show_time",
    "show_volume",
    "show_extra_controls",
    "locked",
    "adapt_to_art",
    "start_visible",
    "auto_hide_idle",
)

_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
_HOTKEY = re.compile(r"^(<[A-Za-z0-9_]+>)*[A-Za-z0-9_]+$")


def config_path(app_name="latster-music-widget"):
    return _platform_config_file(app_name)


def sanitize(raw):
    out = dict(DEFAULTS)
    if not isinstance(raw, dict):
        return out
    for key in DEFAULTS:
        if key not in raw:
            continue
        val = raw[key]
        try:
            if key in RANGES:
                lo, hi = RANGES[key]
                out[key] = max(lo, min(hi, int(round(float(val)))))
            elif key in FLOATS:
                lo, hi = FLOATS[key]
                out[key] = max(lo, min(hi, float(val)))
            elif key in COLORS:
                text = str(val).strip()
                if _HEX.match(text):
                    out[key] = text.lower()
            elif key in BOOLS:
                if isinstance(val, bool):
                    out[key] = val
            elif key == "position_mode":
                if val in POSITIONS:
                    out[key] = val
            elif key == "layer":
                if val in LAYERS:
                    out[key] = val
            elif key == "layout_mode":
                if val in LAYOUT_MODES:
                    out[key] = val
            elif key == "player":
                text = str(val).strip().lstrip("-")[:80]
                if text:
                    out[key] = text
            elif key == "hotkey":
                text = str(val).strip()
                if text == "" or (len(text) <= 60 and _HOTKEY.match(text)):
                    out[key] = text
            elif key == "font_family":
                out[key] = re.sub(r'["\\;{}\r\n]', "", str(val)).strip()[:80]
        except (TypeError, ValueError):
            pass
    return out


def load_config(app_name="latster-music-widget"):
    try:
        with open(config_path(app_name), "r", encoding="utf-8") as f:
            return sanitize(json.load(f))
    except (OSError, ValueError):
        return dict(DEFAULTS)


def save_config(cfg, app_name="latster-music-widget"):
    path = config_path(app_name)
    tmp = path + ".tmp"
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, sort_keys=True)
            f.write("\n")
        os.replace(tmp, path)
        return True
    except OSError:
        return False


def backup_dir(app_name="latster-music-widget"):
    return _platform_backup_dir(app_name)


def backup_config(cfg, app_name="latster-music-widget", keep=20):
    folder = backup_dir(app_name)
    os.makedirs(folder, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    idx = 0
    dest = os.path.join(folder, f"config-{stamp}-{idx:02d}.json")
    while os.path.exists(dest):
        idx += 1
        dest = os.path.join(folder, f"config-{stamp}-{idx:02d}.json")
    tmp = dest + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(sanitize(cfg), f, indent=2, sort_keys=True)
        f.write("\n")
    os.replace(tmp, dest)
    if keep > 0:
        backups = list_config_backups(app_name)
        for old in backups[keep:]:
            try:
                os.remove(old)
            except OSError:
                pass
    return dest


def list_config_backups(app_name="latster-music-widget"):
    folder = backup_dir(app_name)
    try:
        names = [
            n for n in os.listdir(folder)
            if n.startswith("config-") and n.endswith(".json")
        ]
    except OSError:
        return []
    names.sort(reverse=True)
    return [os.path.join(folder, n) for n in names]


def latest_config_backup(app_name="latster-music-widget"):
    backups = list_config_backups(app_name)
    return backups[0] if backups else None


def load_config_backup(path):
    with open(path, "r", encoding="utf-8") as f:
        return sanitize(json.load(f))
