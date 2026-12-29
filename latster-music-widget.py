#!/usr/bin/env python3
import os
os.environ["GDK_BACKEND"] = "x11"

import argparse
import atexit
import base64
import hashlib
import math
import shutil
import signal
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

from widget_core.pack import PackError, import_latster_pack

SCRIPT_NAME = os.path.basename(sys.argv[0]) or "latster-music-widget.py"
PID_FILE = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "latster-music-widget.pid")


def running_pid():
    try:
        with open(PID_FILE) as f:
            pid = int(f.read().strip())
        if pid != os.getpid():
            os.kill(pid, 0)
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                if b"latster-music-widget" in f.read():
                    return pid
        return None
    except (OSError, ValueError):
        return None


def _run_cli_import(pack_path):
    try:
        res = import_latster_pack(pack_path, app_name="latster-music-widget")
    except PackError as exc:
        print(f"{SCRIPT_NAME}: {exc}", file=sys.stderr)
        sys.exit(1)
    pid = running_pid()
    if pid:
        os.kill(pid, signal.SIGHUP)
    m = res["manifest"]
    print(f'Imported "{m["pack_name"]}" by {m["author"]}')


if len(sys.argv) >= 2 and sys.argv[1] == "import":
    _imp_parser = argparse.ArgumentParser(prog=f"{SCRIPT_NAME} import")
    _imp_parser.add_argument("pack_path", help="Path to a .latster pack")
    _run_cli_import(_imp_parser.parse_args(sys.argv[2:]).pack_path)
    sys.exit(0)

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango

try:
    from gi.repository import GLibUnix
except ImportError:
    GLibUnix = None

from latster_mpris import MprisClient
from latster_settings import SettingsWindow, load_logo_pixbuf
from widget_core import (
    BaseGlassWidget,
    ResizeGrip,
    accent_from_pixbuf,
    build_card_css,
    hex_rgb,
    load_config,
)
from widget_core.config import save_config

MAX_ART_BYTES = 8 * 1024 * 1024
ART_RETRY_SECONDS = 10
POLL_MS = 500
IDLE_HIDE_SEC = 12


def fmt_time(us):
    s = max(0, int(us / 1_000_000))
    return f"{s // 60}:{s % 60:02d}"


def rounded_rect_path(cr, x, y, w, h, r):
    r = max(0.0, min(r, w / 2.0, h / 2.0))
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


class Art(Gtk.DrawingArea):
    def __init__(self, size, radius):
        super().__init__()
        self.pb = None
        self.size = size
        self.radius = radius
        self.set_halign(Gtk.Align.CENTER)
        self.set_valign(Gtk.Align.CENTER)
        self.configure(size, radius)
        self.connect("draw", self.on_draw)

    def configure(self, size, radius, keep_pb=True):
        self.size, self.radius = size, radius
        if not keep_pb:
            self.pb = None
        self.set_size_request(size, size)
        self.queue_draw()

    def set_pixbuf(self, pb):
        self.pb = pb
        self.queue_draw()

    def on_draw(self, _w, cr):
        alloc = self.get_allocation()
        avail = min(alloc.width, alloc.height)
        s = min(self.size, avail) if avail > 1 else self.size
        ox = max(0.0, (alloc.width - s) / 2.0)
        oy = max(0.0, (alloc.height - s) / 2.0)
        cr.save()
        cr.translate(ox, oy)
        rounded_rect_path(cr, 0, 0, s, s, self.radius)
        if self.pb:
            cr.clip()
            pw, ph = self.pb.get_width(), self.pb.get_height()
            if pw != s or ph != s:
                cr.scale(s / pw, s / ph)
            Gdk.cairo_set_source_pixbuf(cr, self.pb, 0, 0)
            cr.paint()
        else:
            cr.set_source_rgba(1, 1, 1, 0.08)
            cr.fill()
        cr.restore()


class LatsterMusicWidget(BaseGlassWidget):
    def __init__(self, force_visible=False, open_settings=False):
        GLib.set_prgname("latster-music-widget")
        GLib.set_application_name("Latster Music Widget")
        super().__init__(
            title="Latster Music",
            app_name="latster-music-widget",
            min_width=240,
            min_height=110,
            force_visible=force_visible,
        )
        logo_icon = load_logo_pixbuf(48)
        if logo_icon is not None:
            self.set_icon(logo_icon)
            Gtk.Window.set_default_icon(logo_icon)

        self.settings_win = None
        self._ctrl_scale = 1.0

        self.card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self.card.set_name("card")
        self.card.set_app_paintable(True)
        self.card.connect("draw", self.on_card_draw)

        self.inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
        self.inner.set_hexpand(True)
        self.inner.set_vexpand(True)
        self.inner.set_valign(Gtk.Align.CENTER)
        self.card.pack_start(self.inner, True, True, 0)

        self.close_btn = self._overlay_button("window-close-symbolic", "close", 14, "Hide", self.on_close)
        self.gear_btn = self._overlay_button("preferences-system-symbolic", "gear", 42, "Settings",
                                             self.open_settings)
        self.lock_btn = self._overlay_button("changes-allow-symbolic", "lock", 70, "Lock position & size",
                                             self.toggle_lock)
        self.resize_grip = ResizeGrip()
        self.resize_grip.set_no_show_all(True)

        overlay = Gtk.Overlay()
        overlay.add(self.card)
        overlay.add_overlay(self.close_btn)
        overlay.add_overlay(self.gear_btn)
        overlay.add_overlay(self.lock_btn)
        overlay.add_overlay(self.resize_grip)
        overlay.set_overlay_pass_through(self.resize_grip, True)
        self.add(overlay)

        self.art = Art(100, self.cfg["art_radius"])
        self.art.set_no_show_all(True)
        self.inner.pack_start(self.art, False, False, 0)

        self.col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.col.set_hexpand(True)
        self.col.set_valign(Gtk.Align.CENTER)
        self.inner.pack_start(self.col, True, True, 0)

        self.title_lbl = self._label("title")
        self.title_lbl.set_margin_end(96)
        self.artist_lbl = self._label("artist")
        self.col.pack_start(self.title_lbl, False, False, 0)
        self.col.pack_start(self.artist_lbl, False, False, 0)

        prog = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        prog.set_margin_top(8)
        self.elapsed = Gtk.Label(label="0:00")
        self.elapsed.set_name("time")
        self.elapsed.set_no_show_all(True)
        self.total = Gtk.Label(label="0:00")
        self.total.set_name("time")
        self.total.set_no_show_all(True)
        self.seek = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 1, 0.01)
        self.seek.set_draw_value(False)
        self.seek.set_hexpand(True)
        self.seek.set_can_focus(False)
        self.seek.connect("change-value", self.on_seek)
        prog.pack_start(self.elapsed, False, False, 0)
        prog.pack_start(self.seek, True, True, 0)
        prog.pack_start(self.total, False, False, 0)
        self.col.pack_start(prog, False, False, 0)

        bottom = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        bottom.set_margin_top(4)

        self.shuffle_img = Gtk.Image.new_from_icon_name("media-playlist-shuffle-symbolic", Gtk.IconSize.MENU)
        self.shuffle_btn = self._button(None, self.on_toggle_shuffle)
        self.shuffle_btn.set_image(self.shuffle_img)
        self.shuffle_btn.set_always_show_image(True)
        self.shuffle_btn.set_tooltip_text("Shuffle")
        self.shuffle_btn.set_no_show_all(True)

        self.prev_img = Gtk.Image.new_from_icon_name("media-skip-backward-symbolic", Gtk.IconSize.LARGE_TOOLBAR)
        self.prev_btn = self._button(None, lambda *_: self.mpris.previous())
        self.prev_btn.set_image(self.prev_img)
        self.prev_btn.set_always_show_image(True)

        self.play_img = Gtk.Image.new_from_icon_name("media-playback-pause-symbolic", Gtk.IconSize.LARGE_TOOLBAR)
        self.play_btn = self._button(None, lambda *_: self.mpris.play_pause())
        self.play_btn.set_image(self.play_img)
        self.play_btn.set_always_show_image(True)
        self.play_btn.set_name("play")
        self.playing = None

        self.next_img = Gtk.Image.new_from_icon_name("media-skip-forward-symbolic", Gtk.IconSize.LARGE_TOOLBAR)
        self.next_btn = self._button(None, lambda *_: self.mpris.next())
        self.next_btn.set_image(self.next_img)
        self.next_btn.set_always_show_image(True)

        self.loop_img = Gtk.Image.new_from_icon_name("media-playlist-repeat-symbolic", Gtk.IconSize.MENU)
        self.loop_btn = self._button(None, self.on_cycle_loop)
        self.loop_btn.set_image(self.loop_img)
        self.loop_btn.set_always_show_image(True)
        self.loop_btn.set_tooltip_text("Repeat")
        self.loop_btn.set_no_show_all(True)

        for b in (self.shuffle_btn, self.prev_btn, self.play_btn, self.next_btn, self.loop_btn):
            bottom.pack_start(b, False, False, 2)
        bottom.pack_start(Gtk.Box(), True, True, 0)

        self.vol_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.vol_icon = Gtk.Image.new_from_icon_name("audio-volume-high-symbolic", Gtk.IconSize.MENU)
        self.vol_icon.set_name("volicon")
        self.vol = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 1, 0.01)
        self.vol.set_draw_value(False)
        self.vol.set_size_request(86, -1)
        self.vol.set_valign(Gtk.Align.CENTER)
        self.vol.set_can_focus(False)
        self.vol.set_increments(0.05, 0.1)
        self.vol.connect("change-value", self.on_vol)
        self.vol_box.pack_start(self.vol_icon, False, False, 0)
        self.vol_box.pack_start(self.vol, False, False, 0)
        self.vol_box.show_all()
        self.vol_box.set_no_show_all(True)
        bottom.pack_start(self.vol_box, False, False, 0)
        self.col.pack_start(bottom, False, False, 0)

        self.art_url = None
        self._art_loading = None
        self.art_gen = 0
        self.art_accent = None
        self.backdrop_pb = None
        self.art_fail_url = None
        self.art_fail_until = 0.0
        self.art_reload_timer = 0
        self._last_loaded_art_size = 0
        self.cache_dir = tempfile.mkdtemp(prefix="latster-music-")
        self.length_us = 0
        self.track_id = ""
        self.active_player_label = ""
        self.shuffle_state = None
        self.loop_state = "None"
        self.seek_hold = 0.0
        self.seek_value = 0.0
        self.seek_timer = 0
        self.vol_hold = 0.0
        self.vol_pending = 0.0
        self.vol_timer = 0
        self.poll_source = 0
        self.last_active_mono = time.monotonic()
        self.auto_hidden = False

        self.mpris = MprisClient(self.on_mpris_signal)
        self.connect("scroll-event", self.on_scroll_volume)
        atexit.register(self.cleanup)

        self.apply_config(None)

        for sig, cb in (
            (signal.SIGUSR1, self.on_sig_toggle),
            (signal.SIGUSR2, self.on_sig_settings),
            (signal.SIGHUP, self.on_sig_reload),
            (signal.SIGTERM, self.on_sig_quit),
            (signal.SIGINT, self.on_sig_quit),
        ):
            self._add_unix_signal(sig, cb)

        self.restart_poll_timer()
        if open_settings:
            self.open_settings()
        if self.wanted:
            self.refresh_player_state()

    def _label(self, name):
        lbl = Gtk.Label()
        lbl.set_name(name)
        lbl.set_xalign(0)
        lbl.set_single_line_mode(True)
        lbl.set_ellipsize(Pango.EllipsizeMode.END)
        return lbl

    def _button(self, icon, cb):
        b = Gtk.Button() if icon is None else Gtk.Button.new_from_icon_name(icon, Gtk.IconSize.LARGE_TOOLBAR)
        b.set_relief(Gtk.ReliefStyle.NONE)
        b.set_can_focus(False)
        b.connect("clicked", cb)
        return b

    def _overlay_button(self, icon, name, margin_end, tip, cb):
        b = Gtk.Button.new_from_icon_name(icon, Gtk.IconSize.MENU)
        b.set_name(name)
        b.set_relief(Gtk.ReliefStyle.NONE)
        b.set_can_focus(False)
        b.set_halign(Gtk.Align.END)
        b.set_valign(Gtk.Align.START)
        b.set_margin_top(12)
        b.set_margin_end(margin_end)
        b.set_tooltip_text(tip)
        b.connect("clicked", cb)
        return b

    @staticmethod
    def _set_text(label, text):
        if label.get_text() != text:
            label.set_text(text)

    def set_play_icon(self, playing):
        if playing == self.playing:
            return
        self.playing = playing
        self.play_img.set_from_icon_name(
            "media-playback-pause-symbolic" if playing else "media-playback-start-symbolic",
            Gtk.IconSize.LARGE_TOOLBAR,
        )

    def set_vol_icon(self, v):
        name = (
            "audio-volume-muted-symbolic" if v <= 0.01 else
            "audio-volume-low-symbolic" if v < 0.34 else
            "audio-volume-medium-symbolic" if v < 0.67 else
            "audio-volume-high-symbolic"
        )
        self.vol_icon.set_from_icon_name(name, Gtk.IconSize.MENU)

    def on_card_draw(self, widget, cr):
        if self.cfg.get("backdrop_opacity", 0.0) <= 0.005:
            return False
        alloc = widget.get_allocation()
        w, h = alloc.width, alloc.height
        if w <= 0 or h <= 0:
            return False
        cr.save()
        rounded_rect_path(cr, 0, 0, w, h, self.cfg["card_radius"])
        cr.clip()

        r, g, b = hex_rgb(self.cfg["card_color"])
        cr.set_source_rgba(r / 255.0, g / 255.0, b / 255.0, self.cfg["card_opacity"])
        cr.paint()

        if self.backdrop_pb is not None:
            pw, ph = self.backdrop_pb.get_width(), self.backdrop_pb.get_height()
            scale = max(w / pw, h / ph)
            dx = (w - pw * scale) / 2.0
            dy = (h - ph * scale) / 2.0
            cr.save()
            cr.translate(dx, dy)
            cr.scale(scale, scale)
            Gdk.cairo_set_source_pixbuf(cr, self.backdrop_pb, 0, 0)
            cr.paint_with_alpha(self.cfg["backdrop_opacity"])
            cr.restore()

        try:
            import cairo
            pat = cairo.LinearGradient(0, 0, w, h)
            pat.add_color_stop_rgba(0.0, 1, 1, 1, 0.10)
            pat.add_color_stop_rgba(0.6, 1, 1, 1, 0.01)
            cr.set_source(pat)
            cr.paint()
        except Exception:
            pass
        cr.restore()
        return False

    def on_config_updated(self, _changed):
        if self.settings_win is not None:
            self.settings_win.sync_from_config()
            self.settings_win.refresh_style()

    def apply_config(self, changed):
        c = self.cfg
        keys = set(changed or ())

        def touched(*names):
            return changed is None or any(n in keys for n in names)

        if touched("show_art", "show_time", "show_volume"):
            self.art.set_visible(c["show_art"])
            self.elapsed.set_visible(c["show_time"])
            self.total.set_visible(c["show_time"])
            self.vol_box.set_visible(c["show_volume"])

        if touched("locked"):
            locked = c["locked"]
            self.resize_grip.set_visible(not locked)
            ctx = self.lock_btn.get_style_context()
            if locked:
                ctx.add_class("locked")
                self.lock_btn.set_image(Gtk.Image.new_from_icon_name("changes-prevent-symbolic", Gtk.IconSize.MENU))
                self.lock_btn.set_tooltip_text("Unlock position & size")
            else:
                ctx.remove_class("locked")
                self.lock_btn.set_image(Gtk.Image.new_from_icon_name("changes-allow-symbolic", Gtk.IconSize.MENU))
                self.lock_btn.set_tooltip_text("Lock position & size")

        if touched("width", "height", "art_scale", "art_radius", "show_art",
                   "show_extra_controls", "title_size", "artist_size", "layout_mode"):
            if not self._applying_interactive:
                self._cur_w, self._cur_h = c["width"], c["height"]
                self.apply_dimensions(c["width"], c["height"], from_resize=False)
                self.resize(c["width"], c["height"])
        else:
            self.refresh_style()

        need_backdrop_reload = (
            touched("backdrop_opacity")
            and c["backdrop_opacity"] > 0.005
            and self.backdrop_pb is None
        )
        if touched("adapt_to_art") or need_backdrop_reload or (
            self.art.size != self._last_loaded_art_size and self.art_url
        ):
            if self.wanted and self.art_url:
                url = self.art_url
                self.art_url = None
                self.set_art(url)

        if touched("layer"):
            self.apply_window_hints()
        if touched("hotkey"):
            self.apply_hotkey()
        if touched("auto_hide_idle") and not c["auto_hide_idle"] and self.auto_hidden and self.wanted:
            self.auto_hidden = False
            self.show_card()
        if (
            not self._applying_interactive
            and touched("position_mode", "pos_x", "pos_y", "margin", "monitor", "width", "height")
            and self.shown
        ):
            self.place()

    def current_accent(self):
        c = self.cfg
        if c["adapt_to_art"] and self.art_accent:
            return self.art_accent
        return c["accent_start"], c["accent_end"]

    def refresh_style(self):
        try:
            self.css.load_from_data(build_card_css(self.cfg, self.current_accent(), self._ctrl_scale).encode())
            self.card.queue_draw()
        except GLib.Error as e:
            print(f"{self.APP_NAME}: CSS error: {e.message}", file=sys.stderr)

    def effective_layout(self, w, h):
        mode = self.cfg["layout_mode"]
        if mode == "auto":
            return "vertical" if (h >= 240 and h >= w * 0.72) else "horizontal"
        return mode

    def _compute_ctrl_scale(self, w, h, layout):
        if layout == "vertical":
            return max(0.9, min(1.35, min(w / 360.0, h / 380.0)))
        return max(0.9, min(1.25, min(w / 420.0, h / 140.0)))

    def effective_art_size(self, w, h, layout, ctrl_scale):
        pad = max(12, int(round(16 * ctrl_scale)))
        if layout == "vertical":
            ctrl_h = int(round(115 * ctrl_scale))
            max_art = max(48, min(w - 2 * pad, h - 2 * pad - ctrl_h))
        else:
            max_art = max(48, min(h - 2 * pad, int(w * 0.45)))
        return max(48, int(round(max_art * (self.cfg["art_scale"] / 100.0))))

    def apply_dimensions(self, w, h, from_resize=False):
        c = self.cfg
        layout = self.effective_layout(w, h)
        s = self._compute_ctrl_scale(w, h, layout)
        self._ctrl_scale = s
        art_size = self.effective_art_size(w, h, layout, s)
        art_radius = c["art_radius"]

        self.inner.set_orientation(
            Gtk.Orientation.VERTICAL if layout == "vertical" else Gtk.Orientation.HORIZONTAL
        )
        self.inner.set_spacing(max(12, int(round(14 * s))))

        is_vert = layout == "vertical"
        self.inner.set_child_packing(self.col, not is_vert, not is_vert, 0, Gtk.PackType.START)
        if is_vert:
            self.title_lbl.set_xalign(0.5)
            self.artist_lbl.set_xalign(0.5)
            self.title_lbl.set_margin_end(0)
            self.col.set_valign(Gtk.Align.START)
        else:
            self.title_lbl.set_xalign(0.0)
            self.artist_lbl.set_xalign(0.0)
            self.title_lbl.set_margin_end(96)
            self.col.set_valign(Gtk.Align.CENTER)

        show_extra = bool(c["show_extra_controls"] and (is_vert or w >= 480))
        self.shuffle_btn.set_visible(show_extra)
        self.loop_btn.set_visible(show_extra)

        self.art.configure(art_size, art_radius, keep_pb=True)

        icon_px = max(18, int(round(20 * s)))
        sub_icon_px = max(14, int(round(15 * s)))
        vol_px = max(14, int(round(16 * s)))
        for img in (self.prev_img, self.play_img, self.next_img):
            img.set_pixel_size(icon_px)
        self.shuffle_img.set_pixel_size(sub_icon_px)
        self.loop_img.set_pixel_size(sub_icon_px)
        self.vol_icon.set_pixel_size(vol_px)
        self.vol.set_size_request(max(72, int(round(86 * s))), -1)

        self.update_text_limits(w, layout, s, art_size)
        self.refresh_style()

    def update_text_limits(self, w=None, layout=None, ctrl_scale=None, art_size=None):
        c = self.cfg
        w = w if w is not None else self._cur_w
        s = ctrl_scale if ctrl_scale is not None else self._ctrl_scale
        layout = layout if layout is not None else self.effective_layout(w, self._cur_h)
        art_size = art_size if art_size is not None else self.art.size
        pad = max(12, int(round(16 * s)))
        avail = w - 2 * pad
        if c["show_art"] and layout == "horizontal":
            avail -= art_size + max(12, int(round(16 * s)))
        title_avail = avail if layout == "vertical" else avail - 96
        self.title_lbl.set_max_width_chars(max(8, int(title_avail / (c["title_size"] * 0.58))))
        self.artist_lbl.set_max_width_chars(max(8, int(avail / (c["artist_size"] * 0.58))))

    def on_resize_start(self):
        self.art.set_size_request(48, 48)

    def on_window_resized(self, width, height, from_resize=True):
        self.apply_dimensions(width, height, from_resize=from_resize)
        if self.art_reload_timer:
            GLib.source_remove(self.art_reload_timer)
        self.art_reload_timer = GLib.timeout_add(200, self.reload_art_for_size)

    def on_resize_settled(self, _width, _height):
        self.art.set_size_request(self.art.size, self.art.size)

    def reload_art_for_size(self):
        self.art_reload_timer = 0
        if self.art_url and self.cfg["show_art"]:
            url = self.art_url
            self.art_url = None
            self.set_art(url)
        return False

    def set_wanted(self, value):
        self.wanted = value
        self.auto_hidden = False
        if value:
            self.last_active_mono = time.monotonic()
            self.refresh_player_state()
        else:
            self.hide_card()

    def show_card(self):
        self.place()
        self.show_all()
        self.place()
        self.apply_window_hints()
        self.shown = True

    def hide_card(self):
        if self.shown:
            self.hide()
            self.get_style_context().remove_class("hovering")
            self.shown = False

    def on_close(self, *_):
        self.set_wanted(False)

    def toggle_lock(self, *_):
        self.update_config({"locked": not self.cfg["locked"]})

    @staticmethod
    def _add_unix_signal(signum, callback):
        if GLibUnix is not None:
            try:
                GLibUnix.signal_add(GLib.PRIORITY_DEFAULT, signum, callback, None)
                return
            except TypeError:
                try:
                    GLibUnix.signal_add(GLib.PRIORITY_DEFAULT, signum, callback)
                    return
                except TypeError:
                    pass
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signum, callback)

    def open_settings(self, *_):
        if not self.wanted or self.auto_hidden:
            self.set_wanted(True)
        if self.settings_win is None:
            self.settings_win = SettingsWindow(self)
            self.settings_win.connect("destroy", self.on_settings_closed)
        else:
            self.settings_win.present()

    def on_settings_closed(self, *_):
        self.settings_win = None

    def show_menu(self, event):
        menu = Gtk.Menu()
        lock_label = "Unlock Position & Size" if self.cfg["locked"] else "Lock Position & Size"
        for label, cb in (
            ("Settings…", self.open_settings),
            (lock_label, self.toggle_lock),
            ("Hide", lambda *_: self.set_wanted(False)),
            ("Quit", lambda *_: self.quit()),
        ):
            item = Gtk.MenuItem(label=label)
            item.connect("activate", cb)
            menu.append(item)
        menu.show_all()
        menu.popup_at_pointer(event)

    def on_sig_toggle(self, *_):
        self.set_wanted((not self.wanted) or self.auto_hidden)
        return True

    def on_sig_settings(self, *_):
        self.open_settings()
        return True

    def on_sig_reload(self, *_):
        if self.save_source:
            GLib.source_remove(self.save_source)
            self.save_source = 0
        self.cfg = load_config(self.APP_NAME)
        self.apply_config(None)
        self.on_config_updated(None)
        return True

    def on_sig_quit(self, *_):
        self.quit()
        return False

    def quit(self, *_):
        if self.save_source:
            GLib.source_remove(self.save_source)
            self.save_source = 0
            save_config(self.cfg, self.APP_NAME)
        Gtk.main_quit()

    def cleanup(self):
        shutil.rmtree(self.cache_dir, ignore_errors=True)
        try:
            with open(PID_FILE) as f:
                if int(f.read().strip()) == os.getpid():
                    os.remove(PID_FILE)
        except (OSError, ValueError):
            pass

    def on_seek(self, _s, _scroll, value):
        value = max(0.0, min(1.0, value))
        self.seek_hold = time.monotonic() + 1.2
        self.seek_value = value
        self.elapsed.set_text(fmt_time(value * self.length_us))
        if self.seek_timer:
            GLib.source_remove(self.seek_timer)
        self.seek_timer = GLib.timeout_add(180, self.flush_seek)
        return False

    def flush_seek(self):
        self.seek_timer = 0
        if self.length_us > 0:
            self.mpris.set_position(self.track_id, int(self.seek_value * self.length_us))
            self.seek_hold = time.monotonic() + 1.0
        return False

    def on_vol(self, _s, _scroll, value):
        value = max(0.0, min(1.0, value))
        self.vol_hold = time.monotonic() + 2.0
        self.vol_pending = value
        self.set_vol_icon(value)
        if not self.vol_timer:
            self.vol_timer = GLib.timeout_add(80, self.flush_vol)
        return False

    def on_scroll_volume(self, _w, event):
        if not self.cfg["show_volume"]:
            return False
        delta = 0.0
        if event.direction == Gdk.ScrollDirection.UP:
            delta = 0.05
        elif event.direction == Gdk.ScrollDirection.DOWN:
            delta = -0.05
        elif event.direction == Gdk.ScrollDirection.SMOOTH:
            ok, _dx, dy = event.get_scroll_deltas()
            if ok and dy != 0.0:
                delta = -dy * 0.05
        if delta == 0.0:
            return False
        cur = self.vol.get_value()
        nxt = max(0.0, min(1.0, cur + delta))
        self.vol.set_value(nxt)
        self.on_vol(self.vol, None, nxt)
        return True

    def flush_vol(self):
        self.vol_timer = 0
        self.vol_hold = time.monotonic() + 2.0
        self.mpris.set_volume(self.vol_pending, self.active_player_label)
        return False

    def on_toggle_shuffle(self, *_):
        if self.shuffle_state is None:
            return
        self.mpris.set_shuffle(not self.shuffle_state)

    def on_cycle_loop(self, *_):
        order = ("None", "Playlist", "Track")
        cur = self.loop_state if self.loop_state in order else "None"
        nxt = order[(order.index(cur) + 1) % len(order)]
        self.mpris.set_loop(nxt)

    def set_art(self, url):
        if url and url == self.art_fail_url and time.monotonic() < self.art_fail_until:
            return
        if not url or not url.startswith(("http://", "https://", "file://", "data:image/")):
            if url == self.art_url and self.art.pb is None and self._art_loading is None:
                return
            self.art_url = url
            self.art_gen += 1
            self._art_loading = None
            self.art.set_pixbuf(None)
            self.backdrop_pb = None
            self._last_loaded_art_size = 0
            self.set_art_accent(None)
            self.card.queue_draw()
            return
        make_backdrop = self.cfg.get("backdrop_opacity", 0.0) > 0.005
        req_size = self.art.size
        req = (url, req_size, self.cfg["adapt_to_art"], make_backdrop)
        if url == self.art_url and (self.art.pb is not None or self._art_loading == req):
            return
        self.art_url = url
        self.art_gen += 1
        self._art_loading = req
        threading.Thread(
            target=self.art_worker,
            daemon=True,
            args=(url, self.art_gen, req_size, self.cfg["adapt_to_art"], make_backdrop),
        ).start()

    def art_worker(self, url, gen, size, adapt, make_backdrop):
        path = None
        try:
            path = self.fetch_art(url)
            raw_pb = GdkPixbuf.Pixbuf.new_from_file(path)
            rw, rh = raw_pb.get_width(), raw_pb.get_height()
            if rw != rh:
                side = min(rw, rh)
                raw_pb = raw_pb.new_subpixbuf((rw - side) // 2, (rh - side) // 2, side, side)
            pb = raw_pb.scale_simple(size, size, GdkPixbuf.InterpType.BILINEAR)
            accent = accent_from_pixbuf(pb) if adapt else None
            backdrop = pb.scale_simple(18, 18, GdkPixbuf.InterpType.HYPER) if make_backdrop else None
        except Exception:
            if path and path.startswith(self.cache_dir):
                try:
                    os.remove(path)
                except OSError:
                    pass
            GLib.idle_add(self.on_art_failed, url, gen)
            return
        GLib.idle_add(self.on_art, gen, pb, accent, backdrop, size)

    def fetch_art(self, url):
        if url.startswith("file://"):
            return urllib.parse.unquote(urllib.parse.urlparse(url).path)
        path = os.path.join(self.cache_dir, hashlib.sha256(url.encode()).hexdigest())
        if not os.path.exists(path):
            if url.startswith("data:image/"):
                header, payload = url.split(",", 1)
                data = base64.b64decode(payload) if ";base64" in header else urllib.parse.unquote_to_bytes(payload)
            else:
                req = urllib.request.Request(url, headers={"User-Agent": "latster-music-widget"})
                with urllib.request.urlopen(req, timeout=8) as resp:
                    data = resp.read(MAX_ART_BYTES + 1)
            if len(data) > MAX_ART_BYTES:
                raise ValueError("cover too large")
            fd, tmp = tempfile.mkstemp(dir=self.cache_dir, prefix="art-", suffix=".part")
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(data)
                os.replace(tmp, path)
            except Exception:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
                raise
            self.prune_cache()
        return path

    def prune_cache(self, keep=40):
        try:
            files = [
                os.path.join(self.cache_dir, n)
                for n in os.listdir(self.cache_dir)
                if not n.endswith(".part")
            ]
            files.sort(key=os.path.getmtime)
            for old in files[:-keep]:
                os.remove(old)
        except OSError:
            pass

    def on_art(self, gen, pb, accent, backdrop, size):
        if gen == self.art_gen:
            self._art_loading = None
            self._last_loaded_art_size = size
            self.art.set_pixbuf(pb)
            self.backdrop_pb = backdrop
            self.set_art_accent(accent)
            self.card.queue_draw()
        return False

    def on_art_failed(self, url, gen):
        if gen == self.art_gen:
            self._art_loading = None
            self.art.set_pixbuf(None)
            self.backdrop_pb = None
            self.set_art_accent(None)
            self.card.queue_draw()
            self.art_fail_url = url
            self.art_fail_until = time.monotonic() + ART_RETRY_SECONDS
            self.art_url = None
        return False

    def set_art_accent(self, accent):
        if accent != self.art_accent:
            self.art_accent = accent
            self.refresh_style()

    def restart_poll_timer(self):
        if self.poll_source:
            GLib.source_remove(self.poll_source)
        self.poll_source = GLib.timeout_add(POLL_MS, self.on_tick)

    def on_tick(self):
        if self.wanted:
            self.refresh_player_state()
        return True

    def on_mpris_signal(self):
        GLib.idle_add(self._handle_mpris_signal)

    def _handle_mpris_signal(self):
        if self.wanted:
            self.refresh_player_state()
        return False

    def show_idle(self, message):
        self._set_text(self.title_lbl, message)
        self._set_text(self.artist_lbl, "")
        self.set_art(None)
        self.length_us = 0
        self._set_text(self.elapsed, "0:00")
        self._set_text(self.total, "0:00")
        if time.monotonic() > self.seek_hold:
            self.seek.set_value(0)
        self.set_play_icon(False)

    def refresh_player_state(self):
        snap = self.mpris.snapshot(self.cfg["player"])
        now = time.monotonic()

        if snap is None:
            if self.cfg["auto_hide_idle"] and (now - self.last_active_mono) >= IDLE_HIDE_SEC:
                self.auto_hidden = True
                self.hide_card()
                return
            if not self.shown and not self.auto_hidden:
                self.show_card()
            self.show_idle("Nothing playing")
            return

        is_playing = snap["status"] == "Playing"
        if is_playing:
            self.last_active_mono = now
            if self.auto_hidden:
                self.auto_hidden = False
                self.show_card()
        elif self.cfg["auto_hide_idle"] and (now - self.last_active_mono) >= IDLE_HIDE_SEC:
            self.auto_hidden = True
            self.hide_card()
            return

        if not self.shown and not self.auto_hidden:
            self.show_card()

        title_line = " ".join((snap["title"] or "Nothing playing").splitlines()).strip()
        artist_line = " ".join((snap["artist"] or "").splitlines()).strip()
        self._set_text(self.title_lbl, title_line)
        self._set_text(self.artist_lbl, artist_line)

        self.track_id = snap["track_id"]
        self.active_player_label = snap["player_label"]
        self.set_art(snap["art_url"])
        self.set_play_icon(is_playing)

        self.length_us = snap["length_us"]
        self._set_text(self.total, fmt_time(self.length_us))
        if now > self.seek_hold:
            pos_us = snap["pos_us"]
            self.seek.set_value(min(1.0, pos_us / self.length_us) if self.length_us > 0 else 0)
            self._set_text(self.elapsed, fmt_time(pos_us))

        if snap["volume"] is not None and now > self.vol_hold:
            v = max(0.0, min(1.0, snap["volume"]))
            if abs(self.vol.get_value() - v) > 0.005:
                self.vol.set_value(v)
            self.set_vol_icon(v)

        self.shuffle_state = snap["shuffle"]
        s_ctx = self.shuffle_btn.get_style_context()
        if self.shuffle_state:
            s_ctx.add_class("active-toggle")
        else:
            s_ctx.remove_class("active-toggle")

        self.loop_state = snap["loop"] or "None"
        l_ctx = self.loop_btn.get_style_context()
        if self.loop_state == "Track":
            self.loop_img.set_from_icon_name("media-playlist-repeat-song-symbolic", Gtk.IconSize.MENU)
            l_ctx.add_class("active-toggle")
        elif self.loop_state == "Playlist":
            self.loop_img.set_from_icon_name("media-playlist-repeat-symbolic", Gtk.IconSize.MENU)
            l_ctx.add_class("active-toggle")
        else:
            self.loop_img.set_from_icon_name("media-playlist-repeat-symbolic", Gtk.IconSize.MENU)
            l_ctx.remove_class("active-toggle")


def main():
    parser = argparse.ArgumentParser(description="Latster Music Widget")
    parser.add_argument(
        "command",
        nargs="?",
        choices=["toggle", "settings", "quit", "import"],
        help="toggle: show/hide; settings: open settings; quit: stop widget; import: apply a .latster pack",
    )
    parser.add_argument("pack_path", nargs="?", help="Path to a .latster pack (with import or settings)")
    args = parser.parse_args()
    cmd = args.command
    if cmd not in ("import", "settings") and args.pack_path is not None:
        parser.error(f"unexpected argument: {args.pack_path}")
    if cmd == "import":
        if not args.pack_path:
            parser.error("import requires a .latster pack path")
        _run_cli_import(args.pack_path)
        return
    if cmd == "settings" and args.pack_path:
        try:
            import_latster_pack(args.pack_path, app_name="latster-music-widget")
        except PackError as exc:
            print(f"{SCRIPT_NAME}: {exc}", file=sys.stderr)
            sys.exit(1)

    pid = running_pid()
    if pid:
        if cmd == "settings" and args.pack_path:
            os.kill(pid, signal.SIGHUP)
        sig = {"toggle": signal.SIGUSR1, "settings": signal.SIGUSR2, "quit": signal.SIGTERM}.get(cmd)
        if sig:
            os.kill(pid, sig)
        return
    if cmd == "quit":
        return

    try:
        with open(PID_FILE, "w") as f:
            f.write(str(os.getpid()))
    except OSError:
        pass
    LatsterMusicWidget(
        force_visible=cmd in ("toggle", "settings"),
        open_settings=(cmd == "settings"),
    )
    Gtk.main()


if __name__ == "__main__":
    main()
