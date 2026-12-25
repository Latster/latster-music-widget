import sys
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk

try:
    gi.require_version("Keybinder", "3.0")
    from gi.repository import Keybinder
    Keybinder.init()
except Exception:
    Keybinder = None

from .config import DEFAULTS, load_config, sanitize, save_config


class ResizeGrip(Gtk.DrawingArea):
    def __init__(self):
        super().__init__()
        self.set_name("resize-grip")
        self.set_size_request(14, 14)
        self.set_halign(Gtk.Align.END)
        self.set_valign(Gtk.Align.END)
        self.set_margin_end(8)
        self.set_margin_bottom(8)
        self.connect("draw", self.on_draw)

    def on_draw(self, _w, cr):
        ctx = self.get_style_context()
        col = ctx.get_color(Gtk.StateFlags.NORMAL)
        cr.set_source_rgba(col.red, col.green, col.blue, col.alpha)
        cr.set_line_width(1.5)
        cr.set_line_cap(1)
        for offset in (4, 9):
            cr.move_to(13 - offset, 13)
            cr.line_to(13, 13 - offset)
            cr.stroke()


class BaseGlassWidget(Gtk.Window):
    APP_NAME = "latster-widget"

    _EDGE_CURSORS = {
        Gdk.WindowEdge.NORTH_WEST: "nwse-resize",
        Gdk.WindowEdge.SOUTH_EAST: "nwse-resize",
        Gdk.WindowEdge.NORTH_EAST: "nesw-resize",
        Gdk.WindowEdge.SOUTH_WEST: "nesw-resize",
        Gdk.WindowEdge.WEST: "ew-resize",
        Gdk.WindowEdge.EAST: "ew-resize",
        Gdk.WindowEdge.NORTH: "ns-resize",
        Gdk.WindowEdge.SOUTH: "ns-resize",
    }

    def __init__(self, title="Latster Widget", app_name="latster-widget",
                 min_width=240, min_height=110, force_visible=False):
        super().__init__()
        self.APP_NAME = app_name
        self.cfg = load_config(app_name)
        self.wanted = force_visible or self.cfg["start_visible"]
        self.auto_hidden = False
        self.shown = False
        self.save_source = 0
        self.dragging = False
        self.drag_save = 0
        self.resizing = False
        self.resize_save = 0
        self._resize_noop_timer = 0
        self._applying_interactive = False
        self._cur_w = self.cfg["width"]
        self._cur_h = self.cfg["height"]
        self.bound_hotkey = None
        self.hotkey_status = "off"

        self.set_title(title)
        self.set_decorated(False)
        self.set_resizable(True)
        geom = Gdk.Geometry()
        geom.min_width = min_width
        geom.min_height = min_height
        self.set_geometry_hints(None, geom, Gdk.WindowHints.MIN_SIZE)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_app_paintable(True)
        self.stick()
        self.get_style_context().add_class("latster-root")

        self.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
            | Gdk.EventMask.SCROLL_MASK
            | Gdk.EventMask.ENTER_NOTIFY_MASK
            | Gdk.EventMask.LEAVE_NOTIFY_MASK
        )
        self.connect("button-press-event", self.on_press)
        self.connect("button-release-event", self.on_release)
        self.connect("motion-notify-event", self.on_motion)
        self.connect("enter-notify-event", self.on_enter)
        self.connect("leave-notify-event", self.on_leave)
        self.connect("configure-event", self.on_configure)

        visual = self.get_screen().get_rgba_visual()
        if visual:
            self.set_visual(visual)

        self.css = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_screen(
            self.get_screen(), self.css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

    def resize_edge(self, x, y):
        if self.cfg.get("locked"):
            return None
        w, h = self.get_size()
        m = 12
        left, right = x < m, x >= w - m
        top, bottom = y < m, y >= h - m
        if top and left:
            return Gdk.WindowEdge.NORTH_WEST
        if top and right:
            return Gdk.WindowEdge.NORTH_EAST
        if bottom and left:
            return Gdk.WindowEdge.SOUTH_WEST
        if bottom and right:
            return Gdk.WindowEdge.SOUTH_EAST
        if left:
            return Gdk.WindowEdge.WEST
        if right:
            return Gdk.WindowEdge.EAST
        if top:
            return Gdk.WindowEdge.NORTH
        if bottom:
            return Gdk.WindowEdge.SOUTH
        return None

    def on_motion(self, _w, event):
        win = self.get_window()
        if win is None:
            return False
        edge = self.resize_edge(event.x, event.y)
        if edge is not None:
            win.set_cursor(Gdk.Cursor.new_from_name(self.get_display(), self._EDGE_CURSORS[edge]))
        else:
            win.set_cursor(None)
        return False

    def on_press(self, _w, event):
        if event.button == 1:
            if self.cfg.get("locked"):
                return False
            edge = self.resize_edge(event.x, event.y)
            if edge is not None:
                self.resizing = True
                if self._resize_noop_timer:
                    GLib.source_remove(self._resize_noop_timer)
                self._resize_noop_timer = GLib.timeout_add(450, self._finish_resize_noop)
                self.on_resize_start()
                self.begin_resize_drag(edge, event.button, int(event.x_root), int(event.y_root), event.time)
                return True
            self.dragging = True
            self.begin_move_drag(event.button, int(event.x_root), int(event.y_root), event.time)
        elif event.button == 3:
            self.show_menu(event)
        return False

    def on_release(self, _w, event):
        if event.button == 1 and self.resizing and not self.resize_save:
            self._finish_resize_noop()
        return False

    def _finish_resize_noop(self):
        self._resize_noop_timer = 0
        if self.resizing and not self.resize_save:
            self.resizing = False
            w, h = self.get_size()
            self.on_resize_settled(w, h)
        return False

    def on_resize_start(self):
        pass

    def on_window_resized(self, width, height, from_resize=True):
        pass

    def on_resize_settled(self, width, height):
        pass

    def on_config_updated(self, changed):
        pass

    def on_configure(self, _w, event):
        if self.shown and (event.width != self._cur_w or event.height != self._cur_h):
            if self._resize_noop_timer:
                GLib.source_remove(self._resize_noop_timer)
                self._resize_noop_timer = 0
            self._cur_w, self._cur_h = event.width, event.height
            self.on_window_resized(event.width, event.height, from_resize=True)
            if self.resizing:
                if self.resize_save:
                    GLib.source_remove(self.resize_save)
                self.resize_save = GLib.timeout_add(350, self.save_resized_dims)
        if self.dragging and self.shown and self.cfg["position_mode"] == "fixed":
            if self.drag_save:
                GLib.source_remove(self.drag_save)
            self.drag_save = GLib.timeout_add(400, self.save_dragged_pos)
        return False

    def save_resized_dims(self):
        self.resize_save = 0
        self.resizing = False
        w, h = self.get_size()
        self.on_resize_settled(w, h)
        changes = {"width": w, "height": h}
        if self.cfg["position_mode"] == "fixed":
            x, y = self.get_position()
            changes["pos_x"] = x
            changes["pos_y"] = y
        self._applying_interactive = True
        try:
            self.update_config(changes)
        finally:
            self._applying_interactive = False
        return False

    def save_dragged_pos(self):
        self.drag_save = 0
        self.dragging = False
        x, y = self.get_position()
        self._applying_interactive = True
        try:
            self.update_config({"pos_x": x, "pos_y": y})
        finally:
            self._applying_interactive = False
        return False

    def on_enter(self, _w, _event):
        self.get_style_context().add_class("hovering")
        return False

    def on_leave(self, _w, event):
        if event.detail != Gdk.NotifyType.INFERIOR:
            self.get_style_context().remove_class("hovering")
        return False

    def apply_window_hints(self):
        layer = self.cfg["layer"]
        self.set_keep_above(layer == "above")
        self.set_keep_below(layer == "below")
        self.set_accept_focus(False)
        self.set_focus_on_map(False)

    def monitor_workarea(self):
        display = Gdk.Display.get_default()
        idx = self.cfg["monitor"]
        mon = display.get_monitor(idx) if 0 <= idx < display.get_n_monitors() else None
        if mon is None:
            mon = display.get_primary_monitor() or display.get_monitor(0)
        return mon.get_workarea()

    @staticmethod
    def point_on_a_monitor(x, y):
        display = Gdk.Display.get_default()
        for i in range(display.get_n_monitors()):
            g = display.get_monitor(i).get_geometry()
            if g.x <= x < g.x + g.width and g.y <= y < g.y + g.height:
                return True
        return False

    def target_pos(self):
        c = self.cfg
        w, h, m = c["width"], c["height"], c["margin"]
        mode = c["position_mode"]
        if mode == "fixed":
            if self.point_on_a_monitor(c["pos_x"] + w // 2, c["pos_y"] + h // 2):
                return c["pos_x"], c["pos_y"]
            mode = "center"
        wa = self.monitor_workarea()
        left, right = wa.x + m, wa.x + wa.width - w - m
        top, bottom = wa.y + m, wa.y + wa.height - h - m
        if mode == "center":
            return wa.x + (wa.width - w) // 2, wa.y + (wa.height - h) // 2
        x = left if mode.endswith("left") else right
        y = top if mode.startswith("top") else bottom
        return x, y

    def place(self):
        self.move(*self.target_pos())

    def current_position(self):
        return self.get_position()

    def update_config(self, changes):
        new = sanitize({**self.cfg, **changes})
        changed = [k for k in new if new[k] != self.cfg.get(k)]
        if not changed:
            return
        self.cfg = new
        self.apply_config(changed)
        self.on_config_updated(changed)
        self.schedule_save()

    def reset_config(self):
        self.cfg = dict(DEFAULTS)
        self.apply_config(None)
        self.on_config_updated(None)
        self.schedule_save()

    def schedule_save(self):
        if self.save_source:
            GLib.source_remove(self.save_source)
        self.save_source = GLib.timeout_add(400, self.flush_save)

    def flush_save(self):
        self.save_source = 0
        if not save_config(self.cfg, self.APP_NAME):
            print(f"{self.APP_NAME}: could not write settings file", file=sys.stderr)
        return False

    def suspend_hotkey(self):
        if self.bound_hotkey and Keybinder is not None:
            try:
                Keybinder.unbind(self.bound_hotkey)
            except Exception:
                pass
        self.bound_hotkey = None

    def apply_hotkey(self):
        self.suspend_hotkey()
        key = self.cfg["hotkey"]
        if not key:
            self.hotkey_status = "off"
        elif Keybinder is None:
            self.hotkey_status = "missing"
        else:
            try:
                ok = bool(Keybinder.bind(key, self.on_hotkey))
            except Exception:
                ok = False
            if ok:
                self.bound_hotkey = key
            self.hotkey_status = "ok" if ok else "failed"

    def on_hotkey(self, *_):
        self.set_wanted((not self.wanted) or self.auto_hidden)
