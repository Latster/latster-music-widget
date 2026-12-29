import colorsys


def hex_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def rgba(h, alpha):
    r, g, b = hex_rgb(h)
    return f"rgba({r}, {g}, {b}, {alpha:.3f})"


def hexcol(r, g, b):
    return "#%02x%02x%02x" % (int(r * 255), int(g * 255), int(b * 255))


def _luminance(h):
    def lin(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(c) for c in hex_rgb(h))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def icon_color_on(a, b):
    return "#0b0f14" if (_luminance(a) + _luminance(b)) / 2 > 0.179 else "#ffffff"


def _extract_rgb(img):
    """Extract average (r, g, b) bytes from a PIL Image, QImage, QPixmap, or file path."""
    if img is None:
        return None
    if isinstance(img, str):
        from PIL import Image
        with Image.open(img) as opened:
            return opened.convert("RGB").resize((1, 1)).getpixel((0, 0))[:3]
    if hasattr(img, "convert") and hasattr(img, "resize"):
        return img.convert("RGB").resize((1, 1)).getpixel((0, 0))[:3]
    if hasattr(img, "toImage"):
        img = img.toImage()
    if hasattr(img, "scaled") and hasattr(img, "pixelColor"):
        from PySide6.QtCore import Qt
        tiny = img.scaled(1, 1, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        col = tiny.pixelColor(0, 0)
        return col.red(), col.green(), col.blue()
    return None


def accent_from_image(img):
    """Compute a vibrant (accent_start, accent_end) hex pair from an image or QImage."""
    rgb = _extract_rgb(img)
    if rgb is None:
        return None
    h, s, v = colorsys.rgb_to_hsv(rgb[0] / 255.0, rgb[1] / 255.0, rgb[2] / 255.0)
    if s < 0.15:
        return None
    a = colorsys.hsv_to_rgb(h, max(s, 0.55), max(v, 0.92))
    b = colorsys.hsv_to_rgb((h + 0.05) % 1.0, max(s * 0.55, 0.30), 1.0)
    return hexcol(*a), hexcol(*b)


def build_card_css(c, accent, ctrl_scale=1.0):
    """Build Qt Style Sheet (QSS) styling for the frameless card controls and typography."""
    a, b = accent
    t = c["text_color"]
    on_accent = icon_color_on(a, b)
    font = f'font-family: "{c["font_family"]}";' if c["font_family"] else ""
    s = max(0.85, min(1.5, float(ctrl_scale)))
    title_px = c["title_size"]
    artist_px = c["artist_size"]
    time_px = max(10, int(round(10 * s)))
    trough_h = max(4, int(round(4 * s)))
    knob = max(12, int(round(12 * s)))
    knob_margin = -max(4, (knob - trough_h) // 2 + 1)
    knob_rad = knob // 2
    btn_pad_v = max(3, int(round(4 * s)))
    btn_pad_h = max(6, int(round(8 * s)))
    btn_rad = max(12, int(round(14 * s)))
    play_size = max(38, int(round(40 * s)))
    play_rad = play_size // 2

    return f"""
QWidget#latsterRoot {{
    background: transparent;
}}

QWidget#card {{
    background: transparent;
    border: none;
}}

QLabel#title {{
    color: {t};
    font-weight: 800;
    font-size: {title_px}px;
    background: transparent;
    {font}
}}

QLabel#artist {{
    color: {rgba(t, 0.74)};
    font-size: {artist_px}px;
    background: transparent;
    {font}
}}

QLabel#time {{
    color: {rgba(t, 0.60)};
    font-size: {time_px}px;
    font-family: monospace;
    background: transparent;
}}

QSlider {{
    background: transparent;
    min-height: {max(16, knob + 4)}px;
}}

QSlider::groove:horizontal {{
    height: {trough_h}px;
    border: none;
    border-radius: {trough_h // 2}px;
    background: {rgba(t, 0.18)};
}}

QSlider::sub-page:horizontal {{
    height: {trough_h}px;
    border: none;
    border-radius: {trough_h // 2}px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {a}, stop:1 {b});
}}

QSlider::add-page:horizontal {{
    height: {trough_h}px;
    border: none;
    border-radius: {trough_h // 2}px;
    background: {rgba(t, 0.18)};
}}

QSlider::handle:horizontal {{
    width: {knob}px;
    height: {knob}px;
    margin: {knob_margin}px 0;
    border: none;
    border-radius: {knob_rad}px;
    background: transparent;
}}

QSlider:hover::handle:horizontal {{
    background: {t};
}}

QPushButton {{
    background: transparent;
    border: none;
    color: {rgba(t, 0.92)};
    padding: {btn_pad_v}px {btn_pad_h}px;
    border-radius: {btn_rad}px;
}}

QPushButton:hover {{
    background: {rgba(t, 0.12)};
    color: {a};
}}

QPushButton:pressed {{
    background: {rgba(t, 0.20)};
}}

QPushButton[activeToggle="true"] {{
    color: {a};
    background: {rgba(a, 0.14)};
}}

QPushButton#play {{
    min-width: {play_size}px;
    max-width: {play_size}px;
    min-height: {play_size}px;
    max-height: {play_size}px;
    padding: 0;
    border-radius: {play_rad}px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {a}, stop:1 {b});
    color: {on_accent};
}}

QPushButton#play:hover {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {b}, stop:1 {a});
    color: {on_accent};
}}

QPushButton#close, QPushButton#gear, QPushButton#lock {{
    min-width: 22px;
    max-width: 22px;
    min-height: 22px;
    max-height: 22px;
    padding: 0;
    border-radius: 11px;
    background: {rgba(t, 0.12)};
    color: {rgba(t, 0.85)};
}}

QPushButton#close:hover {{
    background: rgba(255, 95, 95, 0.85);
    color: #ffffff;
}}

QPushButton#gear:hover, QPushButton#lock:hover {{
    background: {rgba(t, 0.22)};
}}

QPushButton#lock[locked="true"] {{
    color: {a};
}}
"""
