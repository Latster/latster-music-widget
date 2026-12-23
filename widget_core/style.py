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


def accent_from_pixbuf(pb):
    from gi.repository import GdkPixbuf
    px = pb.scale_simple(1, 1, GdkPixbuf.InterpType.HYPER).get_pixels()
    h, s, v = colorsys.rgb_to_hsv(px[0] / 255, px[1] / 255, px[2] / 255)
    if s < 0.15:
        return None
    a = colorsys.hsv_to_rgb(h, max(s, 0.55), max(v, 0.92))
    b = colorsys.hsv_to_rgb((h + 0.05) % 1.0, max(s * 0.55, 0.30), 1.0)
    return hexcol(*a), hexcol(*b)


def build_card_css(c, accent, ctrl_scale=1.0):
    a, b = accent
    t = c["text_color"]
    on_accent = icon_color_on(a, b)
    font = f'font-family: "{c["font_family"]}";' if c["font_family"] else ""
    s = max(0.85, min(1.5, float(ctrl_scale)))
    pad = max(12, int(round(16 * s)))
    title_px = c["title_size"]
    artist_px = c["artist_size"]
    time_px = max(10, int(round(10 * s)))
    lyric_px = max(12, int(round(13 * s)))
    lyric_sub_px = max(10, int(round(11 * s)))
    trough_h = max(4, int(round(4 * s)))
    knob = max(12, int(round(12 * s)))
    knob_margin = -max(4, (knob - trough_h) // 2 + 1)
    btn_pad_v = max(3, int(round(4 * s)))
    btn_pad_h = max(6, int(round(8 * s)))
    btn_rad = max(12, int(round(14 * s)))
    play_size = max(38, int(round(40 * s)))
    play_rad = play_size // 2

    has_backdrop = c.get("backdrop_opacity", 0.0) > 0.005
    card_bg = (
        "background-color: transparent; background-image: none;"
        if has_backdrop
        else f"background-color: {rgba(c['card_color'], c['card_opacity'])};\n"
             "    background-image: linear-gradient(135deg, rgba(255,255,255,0.10), rgba(255,255,255,0.01) 60%);"
    )
    return f"""
.latster-root, .latster-root.background {{ background: transparent; background-image: none; }}

.latster-root #card {{
    {card_bg}
    border-radius: {c["card_radius"]}px;
    border: {c["border_width"]}px solid {rgba(c["border_color"], c["border_opacity"])};
    padding: {pad}px;
}}

.latster-root #title  {{ color: {t}; font-weight: 800; font-size: {title_px}px; {font} }}
.latster-root #artist {{ color: {rgba(t, 0.74)}; font-size: {artist_px}px; {font} }}
.latster-root #time   {{ color: {rgba(t, 0.60)}; font-size: {time_px}px; font-family: monospace; }}
.latster-root #lyrics-current {{ color: {t}; font-weight: 700; font-size: {lyric_px}px; {font} }}
.latster-root #lyrics-next    {{ color: {rgba(t, 0.55)}; font-size: {lyric_sub_px}px; {font} }}
.latster-root #title, .latster-root #artist, .latster-root #time,
.latster-root #lyrics-current, .latster-root #lyrics-next {{
    text-shadow: 0 1px 8px rgba(0, 0, 0, 0.60);
}}

.latster-root scale trough {{
    min-height: {trough_h}px; border: none; border-radius: {trough_h}px;
    background: {rgba(t, 0.18)};
}}
.latster-root scale highlight {{
    min-height: {trough_h}px; border: none; border-radius: {trough_h}px;
    background-image: linear-gradient(to right, {a}, {b});
}}
.latster-root scale slider {{
    min-width: {knob}px; min-height: {knob}px; margin: {knob_margin}px;
    border: none; border-radius: 50%;
    background: {t}; box-shadow: 0 1px 8px rgba(0, 0, 0, 0.45);
    opacity: 0; transition: opacity 150ms ease;
}}
.latster-root scale:hover slider {{ opacity: 1; }}

.latster-root button {{
    background: none; border: none; box-shadow: none; outline: none;
    color: {rgba(t, 0.92)}; padding: {btn_pad_v}px {btn_pad_h}px; border-radius: {btn_rad}px;
    transition: all 150ms ease;
}}
.latster-root button:hover  {{ background: {rgba(t, 0.12)}; color: {a}; }}
.latster-root button:active {{ background: {rgba(t, 0.20)}; }}
.latster-root button.active-toggle {{ color: {a}; background: {rgba(a, 0.14)}; }}

.latster-root #play {{
    min-width: {play_size}px; min-height: {play_size}px; padding: 0; border-radius: {play_rad}px;
    background-image: linear-gradient(135deg, {a}, {b});
    color: {on_accent}; box-shadow: 0 2px 12px rgba(0, 0, 0, 0.35);
}}
.latster-root #play:hover {{ color: {on_accent}; background-color: transparent; }}
.latster-root #play:active {{ opacity: 0.85; }}

.latster-root #volicon {{ color: {rgba(t, 0.75)}; }}

.latster-root #close, .latster-root #gear, .latster-root #lock {{
    min-width: 22px; min-height: 22px; padding: 0; border-radius: 11px;
    background: {rgba(t, 0.10)}; color: {rgba(t, 0.85)};
    opacity: 0; transition: opacity 180ms ease, background 150ms ease;
}}
.latster-root.hovering #close, .latster-root.hovering #gear, .latster-root.hovering #lock {{ opacity: 1; }}
.latster-root #close:hover {{ background: rgba(255, 95, 95, 0.85); color: #ffffff; }}
.latster-root #gear:hover, .latster-root #lock:hover {{ background: {rgba(t, 0.22)}; }}
.latster-root #lock.locked {{ color: {a}; opacity: 0.75; }}

.latster-root #resize-grip {{
    color: {rgba(t, 0.55)};
    opacity: 0; transition: opacity 180ms ease;
}}
.latster-root.hovering #resize-grip {{ opacity: 1; }}
"""
