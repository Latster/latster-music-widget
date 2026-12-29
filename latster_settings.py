import math
import os
import sys
import webbrowser

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango

from platform_api.paths import asset_path
from platform_api.windowing import is_wayland_session
from widget_core.config import PACK_PRESET_KEYS, RANGES, THEME_PRESETS, latest_config_backup
from widget_core.pack import PackError, export_latster_pack, import_latster_pack, revert_last_pack
from widget_core.style import hex_rgb, icon_color_on, rgba

POSITION_OPTIONS = [
    ("fixed", "Fixed coordinates (X / Y)"),
    ("top-left", "Top left"),
    ("top-right", "Top right"),
    ("bottom-left", "Bottom left"),
    ("bottom-right", "Bottom right"),
    ("center", "Center"),
]
LAYER_OPTIONS = [
    ("normal", "Normal"),
    ("above", "Always on top"),
    ("below", "Below other windows (Desktop)"),
]
LAYOUT_OPTIONS = [
    ("auto", "Auto (horizontal when wide, vertical when tall)"),
    ("horizontal", "Horizontal"),
    ("vertical", "Vertical"),
]
SIZE_PRESETS = [
    ("Compact", 420, 140),
    ("Square", 460, 460),
    ("Large", 640, 640),
]

WAYLAND = is_wayland_session()
WAYLAND_NOTE = (
    "Wayland: the built-in shortcut only fires while an X11 window has focus. "
    "Bind `latster-music-widget.py toggle` in your desktop keyboard settings to use it everywhere."
)
MODIFIER_KEYS = {
    "Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R", "Super_L", "Super_R",
    "Meta_L", "Meta_R", "Hyper_L", "Hyper_R", "ISO_Level3_Shift", "Caps_Lock", "Num_Lock",
}

_ROOT_DIR = os.path.dirname(os.path.realpath(__file__))


def logo_path():
    return asset_path("latster_logo.png", _ROOT_DIR)


def load_logo_pixbuf(size=24):
    path = logo_path()
    if not path:
        return None
    try:
        pb = GdkPixbuf.Pixbuf.new_from_file(path)
        if pb.get_width() == size and pb.get_height() == size:
            return pb
        return pb.scale_simple(size, size, GdkPixbuf.InterpType.NEAREST)
    except Exception:
        return None


def rgba_to_hex(col):
    return "#%02x%02x%02x" % (round(col.red * 255), round(col.green * 255), round(col.blue * 255))


def system_font_family():
    name = Gtk.Settings.get_default().get_property("gtk-font-name") or "Sans"
    return Pango.FontDescription.from_string(name).get_family() or "Sans"


def settings_css(_c=None):
    a, b = "#e03131", "#991b1b"
    on = icon_color_on(a, b)
    bg = "#11141c"
    sidebar_bg = "#0c0f15"
    surface = "rgba(255, 255, 255, 0.05)"
    t = "#eef2f7"
    return f"""
.latster-settings {{ background: {bg}; color: {t}; }}
.latster-settings headerbar {{
    background: {sidebar_bg};
    border-bottom: 1px solid {rgba(t, 0.08)};
    box-shadow: none;
    color: {t};
}}
.latster-settings .sidebar-pane {{
    background: {sidebar_bg};
    border-right: 1px solid {rgba(t, 0.08)};
    min-width: 155px;
}}
.latster-settings stacksidebar {{ background: transparent; border: none; }}
.latster-settings stacksidebar list {{ background: transparent; padding: 10px 8px; }}
.latster-settings stacksidebar row {{
    border-radius: 10px;
    padding: 10px 12px;
    margin: 2px 0;
    color: {rgba(t, 0.65)};
    font-weight: 600;
}}
.latster-settings stacksidebar row:selected {{
    background-image: linear-gradient(135deg, {rgba(a, 0.22)}, {rgba(b, 0.14)});
    color: {t};
}}
.latster-settings label.dim-label {{ color: {rgba(t, 0.52)}; font-size: 11px; }}
.latster-settings label.about-body {{ color: {rgba(t, 0.76)}; font-size: 13px; }}
.latster-settings label.group-title {{
    color: {a};
    font-weight: 700;
    font-size: 11px;
    letter-spacing: 0.6px;
    margin-top: 6px;
}}
.latster-settings label.wayland-note {{
    background: rgba(255, 196, 70, 0.10);
    border: 1px solid rgba(255, 196, 70, 0.28);
    border-radius: 10px;
    padding: 8px 12px;
    color: #ffe08a;
    font-size: 12px;
}}
.latster-settings button {{
    background: {surface};
    border: 1px solid {rgba(t, 0.12)};
    border-radius: 10px;
    padding: 6px 12px;
    min-height: 0;
    color: {t};
    transition: all 150ms ease;
}}
.latster-settings button:hover {{ background: {rgba(t, 0.11)}; border-color: {rgba(a, 0.50)}; }}
.latster-settings button.preset-btn {{ padding: 6px 10px; font-size: 12px; font-weight: 600; }}
.latster-settings button.suggested-action {{
    background-image: linear-gradient(135deg, {a}, {b});
    border: none;
    color: {on};
    font-weight: 700;
}}
.latster-settings entry, .latster-settings spinbutton {{
    background: {surface};
    border: 1px solid {rgba(t, 0.12)};
    border-radius: 10px;
    box-shadow: none;
    color: {t};
    min-height: 28px;
}}
.latster-settings entry:focus, .latster-settings spinbutton:focus {{ border-color: {a}; }}
.latster-settings scale trough {{ min-height: 4px; border: none; border-radius: 4px; background: {rgba(t, 0.18)}; }}
.latster-settings scale highlight {{
    min-height: 4px;
    border: none;
    border-radius: 4px;
    background-image: linear-gradient(to right, {a}, {b});
}}
.latster-settings scale slider {{
    min-width: 14px;
    min-height: 14px;
    margin: -6px;
    border: none;
    border-radius: 50%;
    background: {t};
    box-shadow: 0 1px 4px rgba(0, 0, 0, 0.45);
}}
.latster-settings switch {{
    background: {rgba(t, 0.16)};
    border: none;
    border-radius: 14px;
    box-shadow: none;
    min-height: 26px;
    min-width: 48px;
}}
.latster-settings switch:checked {{ background-image: linear-gradient(135deg, {a}, {b}); }}
.latster-settings switch slider {{
    background: #ffffff;
    border: none;
    border-radius: 50%;
    min-width: 22px;
    min-height: 22px;
    margin: 2px;
    box-shadow: 0 1px 4px rgba(0, 0, 0, 0.4);
}}
"""


def _preset_dot(key, preset):
    dot = Gtk.DrawingArea()
    dot.set_size_request(12, 12)

    def draw(_w, cr):
        cx, cy, rad = 6.0, 6.0, 5.0
        if key == "album":
            slices = (
                (0.0, math.pi / 2, (0.96, 0.62, 0.04)),
                (math.pi / 2, math.pi, (0.93, 0.28, 0.60)),
                (math.pi, 3 * math.pi / 2, (0.23, 0.51, 0.96)),
                (3 * math.pi / 2, 2 * math.pi, (0.18, 0.76, 0.49)),
            )
            for a1, a2, (r, g, b) in slices:
                cr.move_to(cx, cy)
                cr.arc(cx, cy, rad, a1, a2)
                cr.close_path()
                cr.set_source_rgb(r, g, b)
                cr.fill()
        elif key == "light":
            cr.arc(cx, cy, rad, 0, 2 * math.pi)
            cr.set_source_rgb(0.96, 0.96, 0.98)
            cr.fill_preserve()
            cr.set_line_width(1.2)
            cr.set_source_rgb(0.35, 0.40, 0.48)
            cr.stroke()
        elif key == "minimal":
            cr.arc(cx, cy, rad - 0.5, 0, 2 * math.pi)
            cr.set_source_rgba(0.75, 0.80, 0.86, 0.35)
            cr.fill_preserve()
            cr.set_line_width(1.2)
            cr.set_source_rgb(0.75, 0.80, 0.86)
            cr.stroke()
        else:
            r, g, b = hex_rgb(preset["accent_start"])
            cr.arc(cx, cy, rad, 0, 2 * math.pi)
            cr.set_source_rgb(r / 255.0, g / 255.0, b / 255.0)
            cr.fill()

    dot.connect("draw", draw)
    return dot


class SettingsWindow(Gtk.Window):
    def __init__(self, app):
        GLib.set_prgname("latster-music-widget")
        GLib.set_application_name("Latster Music Widget")
        super().__init__(title="Latster — Music Widget")
        self.app = app
        self._syncing = False
        self._syncers = []
        self._capturing_hotkey = False

        self.set_default_size(680, 560)
        self.set_position(Gtk.WindowPosition.CENTER)
        win_icon = load_logo_pixbuf(48)
        if win_icon is not None:
            self.set_icon(win_icon)
            Gtk.Window.set_default_icon(win_icon)
        self.get_style_context().add_class("latster-settings")

        hb = Gtk.HeaderBar(show_close_button=True)
        hb.set_custom_title(Gtk.Box())
        title_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        title_box.set_margin_start(6)
        hdr_logo = load_logo_pixbuf(24)
        if hdr_logo is not None:
            title_box.pack_start(Gtk.Image.new_from_pixbuf(hdr_logo), False, False, 0)
        title_lbl = Gtk.Label()
        title_lbl.set_markup("<span weight='bold'>Latster Music Widget</span>")
        title_box.pack_start(title_lbl, False, False, 0)
        hb.pack_start(title_box)

        reset = Gtk.Button(label="Reset defaults")
        reset.connect("clicked", self.on_reset)
        hb.pack_end(reset)
        self.set_titlebar(hb)

        self.css = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_screen(
            self.get_screen(), self.css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
        self.refresh_style()

        root = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        stack = Gtk.Stack()
        stack.set_transition_type(Gtk.StackTransitionType.SLIDE_UP_DOWN)
        stack.set_transition_duration(180)
        stack.add_titled(self._style_page(), "style", "Style")
        stack.add_titled(self._layout_page(), "layout", "Layout")
        stack.add_titled(self._player_page(), "player", "Player")
        stack.add_titled(self._about_page(), "about", "About Latster")

        side_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        side_box.get_style_context().add_class("sidebar-pane")
        sidebar = Gtk.StackSidebar()
        sidebar.set_stack(stack)
        side_box.pack_start(sidebar, True, True, 0)

        tips = Gtk.Label(
            label="Drag edges to resize\nScroll card for volume\nRight-click for menu",
            xalign=0,
        )
        tips.get_style_context().add_class("dim-label")
        tips.set_margin_start(14)
        tips.set_margin_end(12)
        tips.set_margin_bottom(14)
        side_box.pack_end(tips, False, False, 0)

        root.pack_start(side_box, False, False, 0)
        root.pack_start(stack, True, True, 0)
        self.add(root)

        self.sync_from_config()
        self.show_all()

    def _page(self, rows):
        grid = Gtk.Grid(column_spacing=16, row_spacing=11, border_width=20)
        for r, entry in enumerate(rows):
            if isinstance(entry, str):
                hdr = Gtk.Label(label=entry.upper(), xalign=0)
                hdr.get_style_context().add_class("group-title")
                grid.attach(hdr, 0, r, 2, 1)
                continue
            title, widget = entry[0], entry[1]
            note = entry[2] if len(entry) > 2 else None
            if title is None:
                grid.attach(widget, 0, r, 2, 1)
                continue
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            box.set_hexpand(True)
            box.set_valign(Gtk.Align.CENTER)
            lbl = Gtk.Label(label=title, xalign=0)
            box.pack_start(lbl, False, False, 0)
            if note:
                sub = Gtk.Label(label=note, xalign=0)
                sub.set_line_wrap(True)
                sub.get_style_context().add_class("dim-label")
                box.pack_start(sub, False, False, 0)
            widget.set_halign(Gtk.Align.END)
            widget.set_valign(Gtk.Align.CENTER)
            grid.attach(box, 0, r, 1, 1)
            grid.attach(widget, 1, r, 1, 1)
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.add(grid)
        return scroll

    def _presets_row(self):
        grid = Gtk.Grid(column_spacing=6, row_spacing=6)
        grid.set_column_homogeneous(True)
        for idx, (key, preset) in enumerate(THEME_PRESETS.items()):
            inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            inner.set_halign(Gtk.Align.CENTER)
            inner.pack_start(_preset_dot(key, preset), False, False, 0)
            inner.pack_start(Gtk.Label(label=preset["label"]), False, False, 0)
            btn = Gtk.Button()
            btn.add(inner)
            btn.get_style_context().add_class("preset-btn")
            btn.connect("clicked", lambda _b, k=key: self.apply_preset(k))
            grid.attach(btn, idx % 3, idx // 3, 1, 1)
        return grid

    def _size_presets_row(self):
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for label, w, h in SIZE_PRESETS:
            btn = Gtk.Button(label=label)
            btn.get_style_context().add_class("preset-btn")
            btn.connect("clicked", lambda _b, ww=w, hh=h: self.apply_size_preset(ww, hh))
            box.pack_start(btn, False, False, 0)
        return box

    def apply_size_preset(self, w, h):
        self.app.update_config({"width": w, "height": h})
        self.sync_from_config()

    def apply_preset(self, key):
        preset = dict(THEME_PRESETS[key])
        preset.pop("label", None)
        self.app.update_config(preset)
        self.sync_from_config()
        self.refresh_style()

    def _theme_packs_row(self):
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        top.set_halign(Gtk.Align.END)

        import_btn = Gtk.Button(label="Import .latster Pack")
        import_btn.get_style_context().add_class("preset-btn")
        import_btn.connect("clicked", self.on_import_pack)

        export_btn = Gtk.Button(label="Export .latster Pack")
        export_btn.get_style_context().add_class("preset-btn")
        export_btn.connect("clicked", self.on_export_pack)

        top.pack_start(import_btn, False, False, 0)
        top.pack_start(export_btn, False, False, 0)

        self.revert_pack_btn = Gtk.Button(label="Revert Last Pack")
        self.revert_pack_btn.get_style_context().add_class("preset-btn")
        self.revert_pack_btn.set_halign(Gtk.Align.END)
        self.revert_pack_btn.connect("clicked", self.on_revert_pack)

        outer.pack_start(top, False, False, 0)
        outer.pack_start(self.revert_pack_btn, False, False, 0)
        return outer

    def refresh_pack_ui(self):
        self.revert_pack_btn.set_sensitive(latest_config_backup(self.app.APP_NAME) is not None)

    def _show_pack_error(self, title, message):
        self.pack_note.set_text(message)
        dlg = Gtk.MessageDialog(
            transient_for=self,
            flags=Gtk.DialogFlags.MODAL,
            message_type=Gtk.MessageType.ERROR,
            buttons=Gtk.ButtonsType.OK,
            text=title,
        )
        dlg.format_secondary_text(message)
        try:
            dlg.run()
        finally:
            dlg.destroy()

    def on_export_pack(self, *_):
        dlg = Gtk.FileChooserDialog(
            title="Export .latster Pack",
            parent=self,
            action=Gtk.FileChooserAction.SAVE,
        )
        dlg.add_buttons(
            Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
            "Export", Gtk.ResponseType.OK,
        )
        dlg.set_do_overwrite_confirmation(True)
        dlg.set_current_name("my-theme.latster")

        flt = Gtk.FileFilter()
        flt.set_name("Latster theme packs (*.latster)")
        flt.add_pattern("*.latster")
        dlg.add_filter(flt)

        extra = Gtk.Grid(column_spacing=10, row_spacing=6, margin_top=6)
        name_entry = Gtk.Entry()
        name_entry.set_text("My Latster Theme")
        name_entry.set_hexpand(True)
        author_entry = Gtk.Entry()
        author_entry.set_text(os.environ.get("USER") or "Anonymous")
        author_entry.set_hexpand(True)
        extra.attach(Gtk.Label(label="Pack name:", xalign=0), 0, 0, 1, 1)
        extra.attach(name_entry, 1, 0, 1, 1)
        extra.attach(Gtk.Label(label="Author:", xalign=0), 0, 1, 1, 1)
        extra.attach(author_entry, 1, 1, 1, 1)
        extra.show_all()
        dlg.set_extra_widget(extra)

        try:
            if dlg.run() != Gtk.ResponseType.OK:
                return
            path = dlg.get_filename()
            if not path:
                return
            if not path.lower().endswith(".latster"):
                path += ".latster"
            stem = os.path.splitext(os.path.basename(path))[0]
            pack_name = name_entry.get_text().strip() or stem
            author = author_entry.get_text().strip() or "Anonymous"
        finally:
            dlg.destroy()

        try:
            res = export_latster_pack(path, self.app.cfg, pack_name=pack_name, author=author)
        except (PackError, OSError) as exc:
            self._show_pack_error("Could not export theme pack", str(exc))
            return
        m = res["manifest"]
        self.pack_note.set_text(f'Exported "{m["pack_name"]}" to {os.path.basename(path)}.')

    def on_import_pack(self, *_):
        dlg = Gtk.FileChooserDialog(
            title="Import .latster Pack",
            parent=self,
            action=Gtk.FileChooserAction.OPEN,
        )
        dlg.add_buttons(
            Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
            "Import", Gtk.ResponseType.OK,
        )
        flt = Gtk.FileFilter()
        flt.set_name("Latster theme packs (*.latster, *.zip)")
        flt.add_pattern("*.latster")
        flt.add_pattern("*.zip")
        dlg.add_filter(flt)
        all_flt = Gtk.FileFilter()
        all_flt.set_name("All files")
        all_flt.add_pattern("*")
        dlg.add_filter(all_flt)

        try:
            if dlg.run() != Gtk.ResponseType.OK:
                return
            path = dlg.get_filename()
        finally:
            dlg.destroy()
        if not path:
            return

        try:
            res = import_latster_pack(
                path,
                current_cfg=self.app.cfg,
                app_name=self.app.APP_NAME,
                backup=True,
                save=True,
            )
        except (PackError, OSError) as exc:
            self._show_pack_error("Could not import theme pack", str(exc))
            return

        preset_updates = {k: res["config"][k] for k in PACK_PRESET_KEYS}
        self.app.update_config(preset_updates)
        self.app.refresh_style()
        self.sync_from_config()
        self.refresh_style()
        m = res["manifest"]
        self.pack_note.set_text(f'Applied "{m["pack_name"]}" by {m["author"]}.')

    def on_revert_pack(self, *_):
        try:
            restored = revert_last_pack(app_name=self.app.APP_NAME, save=True)
        except (PackError, OSError) as exc:
            self._show_pack_error("Could not revert theme pack", str(exc))
            return
        self.app.update_config(restored)
        self.app.refresh_style()
        self.sync_from_config()
        self.refresh_style()
        self.pack_note.set_text("Reverted to previous configuration.")

    def _style_page(self):
        self.pack_note = Gtk.Label(xalign=0, hexpand=True)
        self.pack_note.set_line_wrap(True)
        self.pack_note.get_style_context().add_class("dim-label")
        self._syncers.append(self.refresh_pack_ui)
        return self._page([
            "Themes",
            ("Theme presets", self._presets_row()),
            ("Theme packs (.latster)", self._theme_packs_row(),
             "Export or import styles and layout without overwriting player or hotkeys"),
            (None, self.pack_note),
            ("Match accent to album art", self._switch("adapt_to_art"),
             "Tint controls with each cover's dominant color"),
            "Glass & Backdrop",
            ("Card color", self._color("card_color")),
            ("Card opacity", self._opacity("card_opacity"), "0% = clear glass, 100% = solid"),
            ("Blurred cover backdrop", self._opacity("backdrop_opacity", max_pct=80),
             "0% = off, higher = blend blurred album art behind card"),
            ("Card corner radius (px)", self._spin("card_radius")),
            ("Cover corner radius (px)", self._spin("art_radius")),
            "Border & Colors",
            ("Border color", self._color("border_color")),
            ("Border opacity", self._opacity("border_opacity")),
            ("Border width (px)", self._spin("border_width")),
            ("Text color", self._color("text_color")),
            ("Accent start", self._color("accent_start")),
            ("Accent end", self._color("accent_end")),
            "Typography",
            ("Font", self._font_row()),
            ("Title size (px)", self._spin("title_size")),
            ("Artist size (px)", self._spin("artist_size")),
        ])

    def _layout_page(self):
        display = Gdk.Display.get_default()
        count = display.get_n_monitors() if display else 1
        monitors = [("-1", "Primary monitor")] + [(str(i), f"Monitor {i + 1}") for i in range(count)]
        current = self.app.cfg["monitor"]
        if current >= count:
            monitors.append((str(current), f"Monitor {current + 1} (not connected)"))

        self.spin_x = self._spin("pos_x", 10)
        self.spin_y = self._spin("pos_y", 10)
        self.spin_margin = self._spin("margin", 2)
        use_now = Gtk.Button(label="Use current position")
        use_now.connect("clicked", self.on_use_current_position)

        return self._page([
            "Card Size & Cover",
            ("Quick size", self._size_presets_row()),
            ("Width (px)", self._spin("width", 10)),
            ("Height (px)", self._spin("height", 10)),
            ("Layout", self._combo("layout_mode", LAYOUT_OPTIONS)),
            ("Cover size", self._percent("art_scale", 35, 95),
             "Percentage of available card space"),
            "Visible Elements",
            ("Album cover", self._switch("show_art")),
            ("Time labels", self._switch("show_time")),
            ("Volume slider", self._switch("show_volume")),
            ("Shuffle & repeat", self._switch("show_extra_controls"),
             "Shown in vertical mode or wide cards (480px+)"),
            "Placement",
            ("Lock position & size", self._switch("locked"),
             "Prevent accidental dragging or resizing"),
            ("Position", self._combo("position_mode", POSITION_OPTIONS)),
            ("Monitor", self._combo("monitor", monitors, int)),
            ("Edge margin (px)", self.spin_margin, "Used by corner positions"),
            ("X position", self.spin_x),
            ("Y position", self.spin_y),
            (None, use_now),
        ])

    def _player_page(self):
        return self._page([
            "Playback Source",
            ("Player", self._player_picker(),
             '"auto" follows whichever media player is active'),
            "Window & Startup",
            ("Window layer", self._combo("layer", LAYER_OPTIONS)),
            ("Start visible at login", self._switch("start_visible")),
            ("Auto-hide when idle", self._switch("auto_hide_idle"),
             "Hide after 12s when paused or no player is active"),
            "Shortcut",
            ("Global shortcut", self._hotkey_row(), "Show / hide the card from anywhere"),
            (None, self.hotkey_note),
            *([(None, self.wayland_note)] if WAYLAND else []),
        ])

    def _about_page(self):
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, border_width=28)
        outer.set_valign(Gtk.Align.CENTER)
        outer.set_halign(Gtk.Align.CENTER)

        about_pb = load_logo_pixbuf(84)
        if about_pb is not None:
            logo = Gtk.Image.new_from_pixbuf(about_pb)
            logo.set_halign(Gtk.Align.CENTER)
            outer.pack_start(logo, False, False, 0)

        title = Gtk.Label()
        title.set_markup("<span size='x-large' weight='bold'>Latster Desktop Series</span>")
        title.set_halign(Gtk.Align.CENTER)

        body = Gtk.Label(
            label=(
                "The Latster Desktop Series is a collection of customization apps "
                "built by someone who got tired of trying to find good ones."
            )
        )
        body.set_justify(Gtk.Justification.CENTER)
        body.set_line_wrap(True)
        body.set_max_width_chars(44)
        body.get_style_context().add_class("about-body")

        outer.pack_start(title, False, False, 0)
        outer.pack_start(body, False, False, 0)

        more_lbl = Gtk.Label(label="MORE FROM LATSTER")
        more_lbl.get_style_context().add_class("group-title")
        more_lbl.set_halign(Gtk.Align.CENTER)
        more_lbl.set_margin_top(10)

        link_btn = Gtk.Button(label="Latster Media Displayer on GitHub →")
        link_btn.set_halign(Gtk.Align.CENTER)
        link_btn.set_tooltip_text("https://github.com/Latster/latster-media-displayer")
        link_btn.connect(
            "clicked",
            lambda *_: self._open_url("https://github.com/Latster/latster-media-displayer"),
        )

        outer.pack_start(more_lbl, False, False, 0)
        outer.pack_start(link_btn, False, False, 0)
        return outer

    def _open_url(self, url):
        try:
            Gtk.show_uri_on_window(self, url, Gdk.CURRENT_TIME)
        except Exception:
            webbrowser.open(url)

    def _push(self, key, value):
        if self._syncing:
            return
        self.app.update_config({key: value})
        self.update_sensitivity()
        if key in ("accent_start", "accent_end"):
            self.refresh_style()

    def _switch(self, key):
        w = Gtk.Switch()
        w.set_valign(Gtk.Align.CENTER)
        w.connect("notify::active", lambda sw, _p: self._push(key, sw.get_active()))
        self._syncers.append(lambda: w.set_active(self.app.cfg[key]))
        return w

    def _spin(self, key, step=1):
        lo, hi = RANGES[key]
        w = Gtk.SpinButton.new_with_range(lo, hi, step)
        w.set_numeric(True)
        w.connect("value-changed", lambda sp: self._push(key, sp.get_value_as_int()))
        self._syncers.append(lambda: w.set_value(self.app.cfg[key]))
        return w

    def _opacity(self, key, max_pct=100):
        w = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, max_pct, 1)
        w.set_draw_value(True)
        w.set_value_pos(Gtk.PositionType.RIGHT)
        w.set_size_request(180, -1)
        w.connect("format-value", lambda _s, v: f"{int(v)}%")
        w.connect("value-changed", lambda s: self._push(key, s.get_value() / 100))
        self._syncers.append(lambda: w.set_value(self.app.cfg[key] * 100))
        return w

    def _percent(self, key, lo, hi):
        w = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, lo, hi, 1)
        w.set_draw_value(True)
        w.set_value_pos(Gtk.PositionType.RIGHT)
        w.set_size_request(180, -1)
        w.connect("format-value", lambda _s, v: f"{int(v)}%")
        w.connect("value-changed", lambda s: self._push(key, int(round(s.get_value()))))
        self._syncers.append(lambda: w.set_value(self.app.cfg[key]))
        return w

    def _color(self, key):
        w = Gtk.ColorButton()
        w.set_use_alpha(False)
        w.connect("color-set", lambda b: self._push(key, rgba_to_hex(b.get_rgba())))

        def sync():
            col = Gdk.RGBA()
            col.parse(self.app.cfg[key])
            w.set_rgba(col)
        self._syncers.append(sync)
        return w

    def _combo(self, key, options, cast=str):
        w = Gtk.ComboBoxText()
        for ident, label in options:
            w.append(ident, label)

        def on_changed(combo):
            ident = combo.get_active_id()
            if ident is not None:
                self._push(key, cast(ident))
        w.connect("changed", on_changed)
        self._syncers.append(lambda: w.set_active_id(str(self.app.cfg[key])))
        return w

    def _player_picker(self):
        w = Gtk.ComboBoxText.new_with_entry()
        w.append_text("auto")
        try:
            backend = getattr(self.app, "media", None) or getattr(self.app, "mpris", None)
            players = backend.list_players() if backend is not None else []
            for bus_name in players:
                short = bus_name.replace("org.mpris.MediaPlayer2.", "").split(".")[0]
                if short and short != "auto":
                    w.append_text(short)
        except Exception:
            pass
        entry = w.get_child()
        entry.set_width_chars(16)

        def commit(*_):
            txt = entry.get_text().strip()
            self._push("player", txt or "auto")
            if not txt:
                entry.set_text(self.app.cfg["player"])

        def on_combo_changed(_combo):
            if w.get_active() >= 0:
                commit()

        w.connect("changed", on_combo_changed)
        entry.connect("activate", commit)
        entry.connect("focus-out-event", lambda *_: commit() or False)
        self._syncers.append(lambda: entry.set_text(self.app.cfg["player"]))
        return w

    def _font_row(self):
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        font_btn = Gtk.FontButton()
        font_btn.set_show_size(False)
        font_btn.set_show_style(False)
        font_btn.set_use_font(True)
        font_btn.set_title("Choose a font")

        def on_font_set(btn):
            family = Pango.FontDescription.from_string(btn.get_font()).get_family()
            self._push("font_family", family or "")

        def on_default(_b):
            self.app.update_config({"font_family": ""})
            font_btn.set_font(system_font_family())
        font_btn.connect("font-set", on_font_set)
        default_btn = Gtk.Button(label="Default")
        default_btn.set_tooltip_text("Use the system font")
        default_btn.connect("clicked", on_default)
        box.pack_start(font_btn, False, False, 0)
        box.pack_start(default_btn, False, False, 0)
        self._syncers.append(lambda: font_btn.set_font(self.app.cfg["font_family"] or system_font_family()))
        return box

    def _hotkey_row(self):
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.hotkey_btn = Gtk.Button(label="Click to set…")
        self.hotkey_btn.set_size_request(170, -1)
        self.hotkey_btn.connect("clicked", self.begin_hotkey_capture)
        self.hotkey_btn.connect("key-press-event", self.on_hotkey_key)
        self.hotkey_btn.connect("focus-out-event", lambda *_: self.end_hotkey_capture() or False)
        clear = Gtk.Button(label="Clear")
        clear.connect("clicked", self.on_clear_hotkey)
        box.pack_start(self.hotkey_btn, False, False, 0)
        box.pack_start(clear, False, False, 0)
        self.hotkey_note = Gtk.Label(xalign=0, hexpand=True)
        self.hotkey_note.set_line_wrap(True)
        self.hotkey_note.get_style_context().add_class("dim-label")
        self.wayland_note = Gtk.Label(xalign=0, hexpand=True)
        self.wayland_note.set_line_wrap(True)
        self.wayland_note.get_style_context().add_class("wayland-note")
        self.wayland_note.set_text(WAYLAND_NOTE)
        self._syncers.append(self.refresh_hotkey_ui)
        return box

    def begin_hotkey_capture(self, *_):
        if self._capturing_hotkey:
            return
        self._capturing_hotkey = True
        self.app.suspend_hotkey()
        self.hotkey_btn.set_label("Press keys… (Esc cancels)")
        self.hotkey_btn.get_style_context().add_class("suggested-action")
        self.hotkey_btn.grab_focus()

    def end_hotkey_capture(self, restore_binding=True):
        if not self._capturing_hotkey:
            return
        self._capturing_hotkey = False
        self.hotkey_btn.get_style_context().remove_class("suggested-action")
        if restore_binding:
            self.app.apply_hotkey()
        self.refresh_hotkey_ui()

    def on_hotkey_key(self, _w, event):
        if not self._capturing_hotkey:
            return False
        name = Gdk.keyval_name(event.keyval)
        if not name or name in MODIFIER_KEYS:
            return True
        if name == "Escape":
            self.end_hotkey_capture()
            return True
        if name == "BackSpace" and not (event.state & Gdk.ModifierType.MODIFIER_MASK):
            self.on_clear_hotkey()
            return True
        mods = event.state & Gtk.accelerator_get_default_mod_mask()
        accel = Gtk.accelerator_name(event.keyval, mods)
        prev_hotkey = self.app.cfg["hotkey"]
        self._capturing_hotkey = False
        self.hotkey_btn.get_style_context().remove_class("suggested-action")
        self.app.update_config({"hotkey": accel})
        if prev_hotkey and self.app.cfg["hotkey"] == prev_hotkey:
            self.app.apply_hotkey()
        self.refresh_hotkey_ui()
        return True

    def on_clear_hotkey(self, *_):
        self._capturing_hotkey = False
        self.hotkey_btn.get_style_context().remove_class("suggested-action")
        self.app.update_config({"hotkey": ""})
        self.refresh_hotkey_ui()

    def refresh_hotkey_ui(self):
        if self._capturing_hotkey:
            return
        key = self.app.cfg["hotkey"]
        if key:
            keyval, mods = Gtk.accelerator_parse(key)
            label = Gtk.accelerator_get_label(keyval, mods) if keyval else key
        else:
            label = "Off (click to set)"
        self.hotkey_btn.set_label(label)
        notes = {
            "off": "Click and press a shortcut (for example Ctrl+Alt+S). Backspace clears it.",
            "ok": "Active — press this combination anytime to show or hide the card.",
            "failed": "Could not register that shortcut (another app probably uses it).",
            "missing": "Install gir1.2-keybinder-3.0 for built-in shortcuts, then restart.",
            "unsupported": "Built-in global shortcuts are not supported on this platform.",
        }
        self.hotkey_note.set_text(notes.get(self.app.hotkey_status, ""))

    def sync_from_config(self):
        self._syncing = True
        for fn in self._syncers:
            fn()
        self._syncing = False
        self.update_sensitivity()

    def update_sensitivity(self):
        mode = self.app.cfg["position_mode"]
        fixed = mode == "fixed"
        self.spin_x.set_sensitive(fixed)
        self.spin_y.set_sensitive(fixed)
        self.spin_margin.set_sensitive(mode not in ("fixed", "center"))

    def refresh_style(self):
        try:
            self.css.load_from_data(settings_css(self.app.cfg).encode())
        except GLib.Error as e:
            print(f"latster-music-widget: settings CSS error: {e.message}", file=sys.stderr)

    def on_use_current_position(self, *_):
        x, y = self.app.current_position()
        self.app.update_config({"position_mode": "fixed", "pos_x": x, "pos_y": y})
        self.sync_from_config()

    def on_reset(self, *_):
        self.app.reset_config()
        self.sync_from_config()
        self.refresh_style()
