#!/usr/bin/env bash
set -euo pipefail

SHORTCUT='<Control><Alt>s'
SHORTCUT_LABEL='Ctrl+Alt+S'

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
WIDGET="$ROOT/latster-music-widget.py"
VENV_PY="$ROOT/.venv/bin/python3"
PYTHON_BIN="python3"
if [ -x "$VENV_PY" ] && ! python3 -c 'import PySide6.QtWidgets, PIL' 2>/dev/null; then
  PYTHON_BIN="$VENV_PY"
fi

DO_DEPS=1
DO_SHORTCUT=1
for arg in "$@"; do
  case "$arg" in
    --no-deps)     DO_DEPS=0 ;;
    --no-shortcut) DO_SHORTCUT=0 ;;
    -h|--help)
      printf 'Usage: %s [--no-deps] [--no-shortcut] [-h|--help]\n' "${0##*/}"
      printf '  --no-deps      Skip system package installation\n'
      printf '  --no-shortcut  Skip shortcut setup and auto-launch\n'
      exit 0
      ;;
    *)             echo "Unknown option: $arg" >&2; exit 1 ;;
  esac
done

if [ -t 1 ] && [ -z "${NO_COLOR:-}" ]; then
  BOLD=$'\033[1m'; DIM=$'\033[2m'; GREEN=$'\033[1;32m'; YELLOW=$'\033[1;33m'; CYAN=$'\033[1;36m'; RESET=$'\033[0m'
  KEYCAP=$'\033[1;30;42m'
else
  BOLD=''; DIM=''; GREEN=''; YELLOW=''; CYAN=''; RESET=''; KEYCAP=''
fi

say()  { printf '\n%s==>%s %s%s%s\n' "$CYAN" "$RESET" "$BOLD" "$*" "$RESET"; }
ok()   { printf '  %s✓%s %s\n' "$GREEN" "$RESET" "$*"; }
warn() { printf '  %s!%s %s\n' "$YELLOW" "$RESET" "$*" >&2; }
line() { printf '      %s\n' "$*"; }
box() {
  local width=46 bar text="$1" gap
  bar="$(printf '─%.0s' $(seq 1 "$width"))"
  gap=$(( width - 6 - ${#text} ))
  printf '\n  %s╭%s╮%s\n' "$GREEN" "$bar" "$RESET"
  printf '  %s│%s%*s%s│%s\n' "$GREEN" "$RESET" "$width" '' "$GREEN" "$RESET"
  printf '  %s│%s   %s✓%s  %s%s%s%*s%s│%s\n' "$GREEN" "$RESET" "$GREEN" "$RESET" "$BOLD" "$text" "$RESET" "$gap" '' "$GREEN" "$RESET"
  printf '  %s│%s%*s%s│%s\n' "$GREEN" "$RESET" "$width" '' "$GREEN" "$RESET"
  printf '  %s╰%s╯%s\n' "$GREEN" "$bar" "$RESET"
}
keycaps() {
  local IFS='+' key out='' first=1
  for key in $1; do
    [ "$first" -eq 1 ] || out+=" ${DIM}+${RESET} "
    first=0
    if [ -n "$KEYCAP" ]; then out+="${KEYCAP} ${key} ${RESET}"; else out+="[${key}]"; fi
  done
  printf '%s' "$out"
}
lower() { printf '%s' "$1" | tr '[:upper:]' '[:lower:]'; }

[ -f "$WIDGET" ] || { echo "Can't find $WIDGET (run this from the repo)." >&2; exit 1; }
chmod +x "$WIDGET"

install_deps() {
  local sudo=""
  if [ "$(id -u)" -ne 0 ]; then
    if command -v sudo >/dev/null 2>&1; then sudo="sudo"; else
      warn "Not root and sudo is missing, skipping dependency install."; return 0
    fi
  fi

  if command -v apt-get >/dev/null 2>&1; then
    $sudo apt-get update
    if apt-cache show python3-pyside6.qtwidgets >/dev/null 2>&1; then
      $sudo apt-get install -y python3-pyside6.qtcore python3-pyside6.qtgui python3-pyside6.qtwidgets python3-pil python3-gi gir1.2-glib-2.0
    else
      $sudo apt-get install -y python3-venv python3-pil python3-gi gir1.2-glib-2.0 \
        libgl1 libegl1 libxkbcommon0 libxkbcommon-x11-0 libdbus-1-3 libxcb-cursor0
      if [ ! -x "$VENV_PY" ]; then
        python3 -m venv --system-site-packages "$ROOT/.venv"
      fi
      "$VENV_PY" -m pip install -r "$ROOT/requirements.txt"
      PYTHON_BIN="$VENV_PY"
    fi
  elif command -v dnf >/dev/null 2>&1; then
    $sudo dnf install -y python3-pyside6 python3-pillow python3-gobject
  elif command -v pacman >/dev/null 2>&1; then
    $sudo pacman -S --needed --noconfirm pyside6 python-pillow python-gobject
  else
    warn "Unsupported package manager. Install these yourself: PySide6, Pillow, PyGObject (optional for MPRIS)."
  fi
}

set_app_hotkey() {
  "$PYTHON_BIN" "$WIDGET" quit >/dev/null 2>&1 || true
  sleep 1
  "$PYTHON_BIN" - "$SHORTCUT" <<'PY'
import json, os, sys
base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
path = os.path.join(base, "latster-music-widget", "config.json")
try:
    with open(path, encoding="utf-8") as f:
        cfg = json.load(f)
    if not isinstance(cfg, dict):
        cfg = {}
except (OSError, ValueError):
    cfg = {}
cfg["hotkey"] = sys.argv[1]
os.makedirs(os.path.dirname(path), exist_ok=True)
tmp = path + ".tmp"
with open(tmp, "w", encoding="utf-8") as f:
    json.dump(cfg, f, indent=2, sort_keys=True)
    f.write("\n")
os.replace(tmp, path)
PY
}

set_gnome_shortcut() {
  local schema=org.gnome.settings-daemon.plugins.media-keys
  local path=/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/latster-music-widget/
  local key="$schema.custom-keybinding:$path"

  "$PYTHON_BIN" - "$schema" "$path" <<'PY'
import ast, subprocess, sys
schema, path = sys.argv[1:3]
cur = subprocess.check_output(["gsettings", "get", schema, "custom-keybindings"], text=True).strip()
cur = ast.literal_eval(cur.replace("@as ", ""))
if path not in cur:
    cur.append(path)
subprocess.run(["gsettings", "set", schema, "custom-keybindings", str(cur)], check=True)
PY

  gsettings set "$key" name 'Latster Music Widget'
  gsettings set "$key" command "'$PYTHON_BIN' '$WIDGET' toggle"
  gsettings set "$key" binding "$SHORTCUT"
}

has_latster_launcher() {
  local apps_dir="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
  for p in \
    "$apps_dir/latster.desktop" \
    "$apps_dir/latster-launcher.desktop" \
    /usr/share/applications/latster.desktop \
    /usr/share/applications/latster-launcher.desktop \
    /usr/local/share/applications/latster.desktop \
    /usr/local/share/applications/latster-launcher.desktop \
    /opt/latster/latster-launcher \
    /usr/bin/latster-launcher \
    /usr/bin/latster; do
    [ -e "$p" ] && return 0
  done
  command -v latster-launcher >/dev/null 2>&1 && return 0
  command -v latster >/dev/null 2>&1 && return 0
  return 1
}

install_desktop_entry() {
  local apps_dir icon_path icons_dir no_display=""
  apps_dir="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
  icons_dir="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/256x256/apps"
  icon_path="$ROOT/assets/latster_logo.png"
  mkdir -p "$apps_dir" "$icons_dir"
  if "$PYTHON_BIN" - "$icon_path" "$icons_dir/latster-music-widget.png" <<'PY' 2>/dev/null; then
import sys
from PIL import Image
with Image.open(sys.argv[1]) as im:
    im.convert("RGBA").resize((256, 256), Image.Resampling.NEAREST).save(sys.argv[2], format="PNG")
PY
    :
  else
    cp -f "$icon_path" "$icons_dir/latster-music-widget.png"
  fi
  if has_latster_launcher; then
    no_display="NoDisplay=true"
  fi
  cat > "$apps_dir/latster-music-widget.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Latster Music Widget
Comment=Latster desktop music widget settings
Exec="$PYTHON_BIN" "$WIDGET" settings %f
Icon=latster-music-widget
Terminal=false
Categories=AudioVideo;Utility;
MimeType=application/x-latster;
StartupNotify=true
StartupWMClass=latster-music-widget
EOF
  [ -n "$no_display" ] && printf '%s\n' "$no_display" >> "$apps_dir/latster-music-widget.desktop"
  command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$apps_dir" >/dev/null 2>&1 || true
}

setup_shortcut() {
  local desktop
  desktop="$(lower "${XDG_CURRENT_DESKTOP:-}")"

  set_app_hotkey
  ok "Widget setting saved: Global shortcut = $SHORTCUT_LABEL"

  if [[ "$desktop" == *gnome* ]] && command -v gsettings >/dev/null 2>&1; then
    set_gnome_shortcut
    ok "Desktop shortcut set, so $SHORTCUT_LABEL works from any app"
  else
    warn "Linux desktop shortcut requires a compositor/WM binding for global use."
    warn "Add a custom shortcut in your desktop's keyboard settings:"
    line "key:      $SHORTCUT_LABEL"
    line "command:  '$PYTHON_BIN' '$WIDGET' toggle"
  fi

  if [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then
    nohup "$PYTHON_BIN" "$WIDGET" >/dev/null 2>&1 &
    disown
  fi
}

if [ "$DO_DEPS" -eq 1 ]; then
  say "Installing dependencies"
  install_deps
fi

say "Checking"
if "$PYTHON_BIN" -c 'import PySide6.QtWidgets, PIL' 2>/dev/null; then
  ok "PySide6 + Pillow"
else
  warn "PySide6 / Pillow not importable. The widget won't start until that's installed."
fi

if [ "$DO_SHORTCUT" -eq 1 ]; then
  say "Setting the shortcut"
  setup_shortcut
fi

install_desktop_entry
ok "Desktop icon registered"

box "Latster Music Widget is ready"
echo
if [ "$DO_SHORTCUT" -eq 1 ]; then
  printf '   %sShow / hide%s   %s\n' "$DIM" "$RESET" "$(keycaps "$SHORTCUT_LABEL")"
else
  printf '   %sShow / hide%s   %s %s toggle\n' "$DIM" "$RESET" "$PYTHON_BIN" "$WIDGET"
fi
printf '\n   %sSettings%s      %s %s settings\n\n' "$DIM" "$RESET" "$PYTHON_BIN" "$WIDGET"
