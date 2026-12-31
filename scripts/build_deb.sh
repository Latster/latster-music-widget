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
BUNDLE_DIR="${2:-${BUNDLE_DIR:-$ROOT/dist/$APP_NAME}}"
ARCH="$(dpkg --print-architecture 2>/dev/null || echo amd64)"
OUT_DEB="${OUT_DIR}/${APP_NAME}_${VERSION}_${ARCH}.deb"

if [ ! -f "$BUNDLE_DIR/$APP_NAME" ]; then
  echo "PyInstaller bundle not found at $BUNDLE_DIR/$APP_NAME" >&2
  echo "Run: pyinstaller --noconfirm packaging/latster.spec" >&2
  exit 1
fi

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT

APP_DIR="$STAGE/opt/latster/$APP_NAME"
install -d -m 0755 \
  "$STAGE/DEBIAN" \
  "$APP_DIR" \
  "$STAGE/usr/bin" \
  "$STAGE/usr/share/applications" \
  "$STAGE/usr/share/icons/hicolor/256x256/apps" \
  "$STAGE/usr/share/mime/packages"

cp -a "$BUNDLE_DIR/." "$APP_DIR/"
chmod 0755 "$APP_DIR/$APP_NAME"

cat > "$STAGE/usr/bin/$APP_NAME" <<'EOF'
#!/bin/sh
exec /opt/latster/latster-music-widget/latster-music-widget "$@"
EOF
chmod 0755 "$STAGE/usr/bin/$APP_NAME"

install -m 0644 "$ROOT/packaging/$APP_NAME.desktop" "$STAGE/usr/share/applications/$APP_NAME.desktop"
install -m 0644 "$ROOT/packaging/application-x-latster.xml" "$STAGE/usr/share/mime/packages/application-x-latster.xml"

ICON_SRC="$ROOT/assets/latster_logo.png"
ICON_DST="$STAGE/usr/share/icons/hicolor/256x256/apps/$APP_NAME.png"
if python3 - "$ICON_SRC" "$ICON_DST" <<'PY' 2>/dev/null; then
import sys
from PIL import Image
with Image.open(sys.argv[1]) as im:
    im.convert("RGBA").resize((256, 256), Image.Resampling.NEAREST).save(sys.argv[2], format="PNG")
PY
  chmod 0644 "$ICON_DST"
else
  install -m 0644 "$ICON_SRC" "$ICON_DST"
fi

INSTALLED_SIZE="$(du -sk "$STAGE/opt" "$STAGE/usr" | awk '{s += $1} END {print s}')"
sed -e "s/^Version: @VERSION@$/Version: ${VERSION}/" \
    -e "s/^Architecture: .*$/Architecture: ${ARCH}/" \
    -e "s/^Installed-Size: @INSTALLED_SIZE@$/Installed-Size: ${INSTALLED_SIZE}/" \
    "$ROOT/debian/control" > "$STAGE/DEBIAN/control"

install -m 0755 "$ROOT/debian/postinst" "$STAGE/DEBIAN/postinst"
install -m 0755 "$ROOT/debian/prerm" "$STAGE/DEBIAN/prerm"
install -m 0755 "$ROOT/debian/postrm" "$STAGE/DEBIAN/postrm"

mkdir -p "$OUT_DIR"
dpkg-deb --build --root-owner-group "$STAGE" "$OUT_DEB"
echo "Built $OUT_DEB"
