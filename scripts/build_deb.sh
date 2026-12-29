#!/usr/bin/env bash
set -euo pipefail

APP_NAME="latster-music-widget"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT_DIR="${OUT_DIR:-$ROOT}"

resolve_version() {
  local raw="${1:-}"
  if [ -z "$raw" ]; then
    raw="$(git -C "$ROOT" describe --tags --exact-match 2>/dev/null || git -C "$ROOT" describe --tags --abbrev=0 2>/dev/null || echo "0.1.0")"
  fi
  raw="${raw#v}"
  if [[ ! "$raw" =~ ^[0-9][0-9A-Za-z.+~-]*$ ]]; then
    echo "Invalid Debian package version: $raw" >&2
    exit 1
  fi
  printf '%s' "$raw"
}

VERSION="$(resolve_version "${1:-}")"
OUT_DEB="${OUT_DIR}/${APP_NAME}_${VERSION}_all.deb"

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT

APP_DIR="$STAGE/opt/latster/$APP_NAME"
install -d -m 0755 \
  "$STAGE/DEBIAN" \
  "$APP_DIR/widget_core" \
  "$APP_DIR/platform_api" \
  "$APP_DIR/assets" \
  "$STAGE/usr/bin" \
  "$STAGE/usr/share/applications" \
  "$STAGE/usr/share/icons/hicolor/256x256/apps" \
  "$STAGE/usr/share/mime/packages"

install -m 0755 "$ROOT/latster-music-widget.py" "$APP_DIR/latster-music-widget.py"
install -m 0644 "$ROOT/latster_settings.py" "$APP_DIR/latster_settings.py"
install -m 0644 "$ROOT/latster_mpris.py" "$APP_DIR/latster_mpris.py"
for py in "$ROOT"/widget_core/*.py; do
  install -m 0644 "$py" "$APP_DIR/widget_core/$(basename "$py")"
done
for py in "$ROOT"/platform_api/*.py; do
  install -m 0644 "$py" "$APP_DIR/platform_api/$(basename "$py")"
done
for asset in "$ROOT"/assets/*; do
  [ -f "$asset" ] && install -m 0644 "$asset" "$APP_DIR/assets/$(basename "$asset")"
done

cat > "$STAGE/usr/bin/$APP_NAME" <<'EOF'
#!/bin/sh
export PYTHONDONTWRITEBYTECODE=1
exec python3 -B /opt/latster/latster-music-widget/latster-music-widget.py "$@"
EOF
chmod 0755 "$STAGE/usr/bin/$APP_NAME"

install -m 0644 "$ROOT/packaging/$APP_NAME.desktop" "$STAGE/usr/share/applications/$APP_NAME.desktop"
install -m 0644 "$ROOT/packaging/application-x-latster.xml" "$STAGE/usr/share/mime/packages/application-x-latster.xml"

ICON_SRC="$ROOT/assets/latster_logo.png"
ICON_DST="$STAGE/usr/share/icons/hicolor/256x256/apps/$APP_NAME.png"
if python3 - "$ICON_SRC" "$ICON_DST" <<'PY' 2>/dev/null; then
import sys
import gi
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf
pb = GdkPixbuf.Pixbuf.new_from_file(sys.argv[1])
scaled = pb.scale_simple(256, 256, GdkPixbuf.InterpType.NEAREST)
scaled.savev(sys.argv[2], "png", [], [])
PY
  chmod 0644 "$ICON_DST"
else
  install -m 0644 "$ICON_SRC" "$ICON_DST"
fi

INSTALLED_SIZE="$(du -sk "$STAGE/opt" "$STAGE/usr" | awk '{s += $1} END {print s}')"
sed -e "s/^Version: @VERSION@$/Version: ${VERSION}/" \
    -e "s/^Installed-Size: @INSTALLED_SIZE@$/Installed-Size: ${INSTALLED_SIZE}/" \
    "$ROOT/debian/control" > "$STAGE/DEBIAN/control"

install -m 0755 "$ROOT/debian/postinst" "$STAGE/DEBIAN/postinst"
install -m 0755 "$ROOT/debian/postrm" "$STAGE/DEBIAN/postrm"

mkdir -p "$OUT_DIR"
dpkg-deb --build --root-owner-group "$STAGE" "$OUT_DEB"
echo "Built $OUT_DEB"
