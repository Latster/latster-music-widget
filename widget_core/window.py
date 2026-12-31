import sys

from PySide6.QtCore import QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QWidget

from platform_api.windowing import (
    HotkeyManager,
    apply_widget_layer,
    apply_widget_window_chrome,
    is_qt_wayland,
    start_system_move,
    start_system_resize,
)
from .config import DEFAULTS, load_config, sanitize, save_config


class ResizeGrip(QWidget):
    """Subtle bottom-right corner resize grip drawn with QPainter."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("resize-grip")
        self.setFixedSize(14, 14)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._color = QColor(244, 246, 251, 140)

    def set_grip_color(self, color):
        self._color = QColor(color)
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        pen = QPen(self._color, 1.5, Qt.SolidLine, Qt.RoundCap)
        painter.setPen(pen)
        for offset in (4, 9):
            painter.drawLine(13 - offset, 13, 13, 13 - offset)


class BaseGlassWidget(QWidget):
    """Frameless translucent base window with drag-to-move, edge resize, and placement."""

    APP_NAME = "latster-widget"

    _EDGE_CURSORS = {
        "nw": Qt.SizeFDiagCursor,
        "se": Qt.SizeFDiagCursor,
        "ne": Qt.SizeBDiagCursor,
        "sw": Qt.SizeBDiagCursor,
        "w": Qt.SizeHorCursor,
        "e": Qt.SizeHorCursor,
        "n": Qt.SizeVerCursor,
        "s": Qt.SizeVerCursor,
    }

    def __init__(
        self,
        title="Latster Widget",
        app_name="latster-widget",
        min_width=240,
        min_height=110,
        force_visible=False,
    ):
        super().__init__(None)
        self.APP_NAME = app_name
        self.cfg = load_config(app_name)
        self.wanted = force_visible or self.cfg["start_visible"]
        self.auto_hidden = False
        self.shown = False
        self.hovering = False
        self.dragging = False
        self._drag_moved = False
        self.resizing = False
        self._resize_edge = None
        self._press_global = QPoint()
        self._press_geom = QRect()
        self._drag_offset = QPoint()
        self._applying_interactive = False
        self._cur_w = self.cfg["width"]
        self._cur_h = self.cfg["height"]
        self.bound_hotkey = None
        self.hotkey_status = "off"
        self._hotkey_mgr = HotkeyManager()

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.timeout.connect(self.flush_save)

        self._drag_timer = QTimer(self)
        self._drag_timer.setSingleShot(True)
        self._drag_timer.timeout.connect(lambda: self.save_dragged_pos(finish=False))

        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.timeout.connect(lambda: self.save_resized_dims(finish=False))

        self.setObjectName("latsterRoot")
        self.setWindowTitle(title)
        self.setMinimumSize(min_width, min_height)
        self.setMouseTracking(True)
        apply_widget_window_chrome(self, self.cfg["layer"])

    def resize_edge(self, x, y):
        if self.cfg.get("locked"):
            return None
        w, h = self.width(), self.height()
        m = 14
        left, right = x < m, x >= w - m
        top, bottom = y < m, y >= h - m
        if top and left:
            return "nw"
        if top and right:
            return "ne"
        if bottom and left:
            return "sw"
        if bottom and right:
            return "se"
        if left:
            return "w"
        if right:
            return "e"
        if top:
            return "n"
        if bottom:
            return "s"
        return None

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            if self.cfg.get("locked"):
                event.ignore()
                return
            pos = event.position()
            edge = self.resize_edge(pos.x(), pos.y())
            if edge is not None:
                if is_qt_wayland() and start_system_resize(self, edge):
                    event.accept()
                    return
                self.resizing = True
                self._resize_edge = edge
                self._press_global = event.globalPosition().toPoint()
                self._press_geom = QRect(self.geometry())
                self.on_resize_start()
                self.grabMouse()
                event.accept()
                return
            if is_qt_wayland() and start_system_move(self):
                event.accept()
                return
            self.dragging = True
            self._drag_moved = False
            self._press_global = event.globalPosition().toPoint()
            self._drag_offset = self._press_global - self.frameGeometry().topLeft()
            self.grabMouse()
            event.accept()
            return
        if event.button() == Qt.RightButton:
            self.show_menu(event)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        gpos = event.globalPosition().toPoint()
        if self.resizing and self._resize_edge:
            dx = gpos.x() - self._press_global.x()
            dy = gpos.y() - self._press_global.y()
            geom = QRect(self._press_geom)
            min_w, min_h = self.minimumWidth(), self.minimumHeight()
            edge = self._resize_edge

            if "w" in edge:
                new_left = min(geom.left() + dx, geom.right() - min_w + 1)
                geom.setLeft(new_left)
            if "e" in edge:
                new_right = max(geom.right() + dx, geom.left() + min_w - 1)
                geom.setRight(new_right)
            if "n" in edge:
                new_top = min(geom.top() + dy, geom.bottom() - min_h + 1)
                geom.setTop(new_top)
            if "s" in edge:
                new_bottom = max(geom.bottom() + dy, geom.top() + min_h - 1)
                geom.setBottom(new_bottom)

            self.setGeometry(geom)
            self._resize_timer.start(350)
            event.accept()
            return

        if self.dragging:
            delta = gpos - self._press_global
            if abs(delta.x()) + abs(delta.y()) > 3:
                self._drag_moved = True
            if self._drag_moved:
                self.move(gpos - self._drag_offset)
                if self.shown:
                    self._drag_timer.start(400)
            event.accept()
            return

        pos = event.position()
        edge = self.resize_edge(pos.x(), pos.y())
        if edge is not None:
            self.setCursor(self._EDGE_CURSORS[edge])
        else:
            self.unsetCursor()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            if self.resizing:
                self._resize_timer.stop()
                self._release_mouse_safely()
                self.save_resized_dims()
                event.accept()
                return
            if self.dragging:
                self._drag_timer.stop()
                self._release_mouse_safely()
                if self.shown and self._drag_moved:
                    self.save_dragged_pos(finish=True)
                else:
                    self.dragging = False
                    self._drag_moved = False
                event.accept()
                return
        super().mouseReleaseEvent(event)

    def _release_mouse_safely(self):
        try:
            if QWidget.mouseGrabber() is self:
                self.releaseMouse()
        except Exception:
            pass

    def _cancel_interactive_gesture(self):
        self._drag_timer.stop()
        self._resize_timer.stop()
        self._release_mouse_safely()
        self.dragging = False
        self._drag_moved = False
        self.resizing = False
        self._resize_edge = None

    def hideEvent(self, event):
        self._cancel_interactive_gesture()
        super().hideEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        w, h = event.size().width(), event.size().height()
        if self.shown and (w != self._cur_w or h != self._cur_h):
            self._cur_w, self._cur_h = w, h
            self.on_window_resized(w, h, from_resize=True)

    def enterEvent(self, event):
        self.hovering = True
        self.on_hover_changed(True)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.hovering = False
        self.unsetCursor()
        self.on_hover_changed(False)
        super().leaveEvent(event)

    def on_hover_changed(self, _hovering):
        pass

    def on_resize_start(self):
        pass

    def on_window_resized(self, width, height, from_resize=True):
        pass

    def on_resize_settled(self, width, height):
        pass

    def on_config_updated(self, changed):
        pass

    def apply_config(self, changed):
        pass

    def show_menu(self, event):
        pass

    def save_resized_dims(self, finish=True):
        if finish:
            self.resizing = False
            self._resize_edge = None
        w, h = self.width(), self.height()
        self._cur_w, self._cur_h = w, h
        if finish:
            self.on_resize_settled(w, h)
        changes = {"width": w, "height": h}
        if self.cfg["position_mode"] == "fixed":
            changes["pos_x"] = self.x()
            changes["pos_y"] = self.y()
        self._applying_interactive = True
        try:
            self.update_config(changes)
        finally:
            self._applying_interactive = False

    def save_dragged_pos(self, finish=True):
        moved = self._drag_moved
        if finish:
            self.dragging = False
            self._drag_moved = False
        if not moved:
            return
        changes = {"pos_x": self.x(), "pos_y": self.y()}
        if self.cfg["position_mode"] != "fixed":
            changes["position_mode"] = "fixed"
        self._applying_interactive = True
        try:
            self.update_config(changes)
        finally:
            self._applying_interactive = False

    def apply_window_hints(self):
        if apply_widget_layer(self, self.cfg["layer"]) and self.shown:
            self.place()

    def monitor_workarea(self):
        screens = QGuiApplication.screens()
        if not screens:
            return QRect(0, 0, 1920, 1080)
        idx = self.cfg["monitor"]
        if 0 <= idx < len(screens):
            screen = screens[idx]
        else:
            screen = QGuiApplication.primaryScreen() or screens[0]
        return screen.availableGeometry()

    @staticmethod
    def point_on_a_monitor(x, y):
        for screen in QGuiApplication.screens():
            if screen.geometry().contains(int(x), int(y)):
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
        eff_m = min(m, max(0, (wa.width() - w) // 2), max(0, (wa.height() - h) // 2))
        left = wa.x() + eff_m
        right = max(wa.x(), wa.x() + wa.width() - w - eff_m)
        top = wa.y() + eff_m
        bottom = max(wa.y(), wa.y() + wa.height() - h - eff_m)
        if mode == "center":
            return (
                max(wa.x(), wa.x() + (wa.width() - w) // 2),
                max(wa.y(), wa.y() + (wa.height() - h) // 2),
            )
        x = left if mode.endswith("left") else right
        y = top if mode.startswith("top") else bottom
        return x, y

    def place(self):
        x, y = self.target_pos()
        self.move(x, y)

    def current_position(self):
        return self.x(), self.y()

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
        self._save_timer.start(400)

    def flush_save(self):
        self._save_timer.stop()
        if not save_config(self.cfg, self.APP_NAME):
            print(f"{self.APP_NAME}: could not write settings file", file=sys.stderr)

    def suspend_hotkey(self):
        self._hotkey_mgr.unbind()
        self.bound_hotkey = None

    def apply_hotkey(self):
        self.hotkey_status = self._hotkey_mgr.bind(self.cfg["hotkey"], self.on_hotkey)
        self.bound_hotkey = self._hotkey_mgr.bound_key

    def on_hotkey(self, *_):
        self.set_wanted((not self.wanted) or self.auto_hidden)
