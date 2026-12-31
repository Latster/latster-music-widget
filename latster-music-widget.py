#!/usr/bin/env python3
import argparse
import atexit
import base64
import hashlib
import io
import math
import os
import shutil
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))


def _ensure_stdio():
    """Ensure stdout/stderr are writable when frozen GUI builds run without a console."""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


_ensure_stdio()

from platform_api.autostart import sync_linux_desktop_entry
from platform_api.media_backend import create_media_backend
from platform_api.paths import cache_dir as platform_cache_dir
from platform_api.single_instance import (
    SingleInstanceServer,
    make_qt_dispatcher,
    send_command,
)
from platform_api.windowing import install_termination_handlers
from widget_core.pack import PackError, import_latster_pack

SCRIPT_NAME = os.path.basename(sys.argv[0]) or "latster-music-widget.py"
APP_NAME = "latster-music-widget"


def _run_cli_import(pack_path):
    try:
        res = import_latster_pack(pack_path, app_name=APP_NAME)
    except PackError as exc:
        print(f"{SCRIPT_NAME}: {exc}", file=sys.stderr)
        sys.exit(1)
    send_command("reload", app_name=APP_NAME)
    m = res["manifest"]
    print(f'Imported "{m["pack_name"]}" by {m["author"]}')


if len(sys.argv) >= 2 and sys.argv[1] == "import":
    _imp_parser = argparse.ArgumentParser(prog=f"{SCRIPT_NAME} import")
    _imp_parser.add_argument("pack_path", help="Path to a .latster pack")
    _run_cli_import(_imp_parser.parse_args(sys.argv[2:]).pack_path)
    sys.exit(0)

if sys.platform.startswith("linux") and "QT_QPA_PLATFORM" not in os.environ and os.environ.get("DISPLAY"):
    os.environ["QT_QPA_PLATFORM"] = "xcb"

from PIL import Image, ImageFilter
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QIcon,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSlider,
    QStyle,
    QStyleOptionSlider,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from latster_settings import SettingsWindow, load_logo_icon
from widget_core import (
    BaseGlassWidget,
    ResizeGrip,
    accent_from_image,
    build_card_css,
    hex_rgb,
    icon_color_on,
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


def _pil_to_qimage(im):
    rgba_im = im.convert("RGBA")
    data = rgba_im.tobytes("raw", "RGBA")
    qimg = QImage(data, rgba_im.width, rgba_im.height, 4 * rgba_im.width, QImage.Format_RGBA8888)
    return qimg.copy()


def _vector_icon(kind, size, color_hex):
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    col = QColor(color_hex)
    s = float(size)

    if kind == "play":
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        poly = QPolygonF([
            QPointF(s * 0.30, s * 0.20),
            QPointF(s * 0.80, s * 0.50),
            QPointF(s * 0.30, s * 0.80),
        ])
        p.drawPolygon(poly)
    elif kind == "pause":
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        w = max(2.0, s * 0.16)
        p.drawRoundedRect(QRectF(s * 0.26, s * 0.22, w, s * 0.56), 1.0, 1.0)
        p.drawRoundedRect(QRectF(s * 0.74 - w, s * 0.22, w, s * 0.56), 1.0, 1.0)
    elif kind == "prev":
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        bar_w = max(2.0, s * 0.11)
        p.drawRoundedRect(QRectF(s * 0.20, s * 0.24, bar_w, s * 0.52), 1.0, 1.0)
        p.drawPolygon(QPolygonF([
            QPointF(s * 0.78, s * 0.22),
            QPointF(s * 0.34, s * 0.50),
            QPointF(s * 0.78, s * 0.78),
        ]))
    elif kind == "next":
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        bar_w = max(2.0, s * 0.11)
        p.drawRoundedRect(QRectF(s * 0.80 - bar_w, s * 0.24, bar_w, s * 0.52), 1.0, 1.0)
        p.drawPolygon(QPolygonF([
            QPointF(s * 0.22, s * 0.22),
            QPointF(s * 0.66, s * 0.50),
            QPointF(s * 0.22, s * 0.78),
        ]))
    elif kind == "shuffle":
        pen = QPen(col, max(1.4, s * 0.10), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.drawLine(QPointF(s * 0.18, s * 0.32), QPointF(s * 0.38, s * 0.32))
        p.drawLine(QPointF(s * 0.38, s * 0.32), QPointF(s * 0.62, s * 0.68))
        p.drawLine(QPointF(s * 0.62, s * 0.68), QPointF(s * 0.82, s * 0.68))
        p.drawLine(QPointF(s * 0.18, s * 0.68), QPointF(s * 0.38, s * 0.68))
        p.drawLine(QPointF(s * 0.38, s * 0.68), QPointF(s * 0.62, s * 0.32))
        p.drawLine(QPointF(s * 0.62, s * 0.32), QPointF(s * 0.82, s * 0.32))
        p.drawLine(QPointF(s * 0.74, s * 0.23), QPointF(s * 0.84, s * 0.32))
        p.drawLine(QPointF(s * 0.74, s * 0.41), QPointF(s * 0.84, s * 0.32))
        p.drawLine(QPointF(s * 0.74, s * 0.59), QPointF(s * 0.84, s * 0.68))
        p.drawLine(QPointF(s * 0.74, s * 0.77), QPointF(s * 0.84, s * 0.68))
    elif kind in ("repeat", "repeat_one"):
        pen = QPen(col, max(1.4, s * 0.10), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.drawRoundedRect(QRectF(s * 0.20, s * 0.28, s * 0.60, s * 0.44), s * 0.16, s * 0.16)
        p.drawLine(QPointF(s * 0.66, s * 0.20), QPointF(s * 0.76, s * 0.28))
        p.drawLine(QPointF(s * 0.66, s * 0.36), QPointF(s * 0.76, s * 0.28))
        if kind == "repeat_one":
            p.setBrush(col)
            p.setPen(Qt.NoPen)
            p.drawEllipse(QPointF(s * 0.50, s * 0.50), s * 0.10, s * 0.10)
    elif kind.startswith("vol_"):
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        p.drawPolygon(QPolygonF([
            QPointF(s * 0.16, s * 0.38),
            QPointF(s * 0.32, s * 0.38),
            QPointF(s * 0.52, s * 0.22),
            QPointF(s * 0.52, s * 0.78),
            QPointF(s * 0.32, s * 0.62),
            QPointF(s * 0.16, s * 0.62),
        ]))
        pen = QPen(col, max(1.3, s * 0.09), Qt.SolidLine, Qt.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        if kind == "vol_muted":
            p.drawLine(QPointF(s * 0.64, s * 0.38), QPointF(s * 0.84, s * 0.62))
            p.drawLine(QPointF(s * 0.84, s * 0.38), QPointF(s * 0.64, s * 0.62))
        else:
            arcs = 1 if kind == "vol_low" else 2 if kind == "vol_med" else 3
            for i in range(arcs):
                r = s * (0.14 + i * 0.10)
                p.drawArc(QRectF(s * 0.52 - r, s * 0.50 - r, 2 * r, 2 * r), -40 * 16, 80 * 16)
    elif kind == "close":
        pen = QPen(col, max(1.5, s * 0.11), Qt.SolidLine, Qt.RoundCap)
        p.setPen(pen)
        p.drawLine(QPointF(s * 0.28, s * 0.28), QPointF(s * 0.72, s * 0.72))
        p.drawLine(QPointF(s * 0.72, s * 0.28), QPointF(s * 0.28, s * 0.72))
    elif kind == "gear":
        pen = QPen(col, max(1.4, s * 0.10), Qt.SolidLine, Qt.RoundCap)
        p.setPen(pen)
        cx, cy = s * 0.50, s * 0.50
        p.drawEllipse(QPointF(cx, cy), s * 0.18, s * 0.18)
        for i in range(8):
            ang = i * math.pi / 4.0
            p.drawLine(
                QPointF(cx + math.cos(ang) * s * 0.24, cy + math.sin(ang) * s * 0.24),
                QPointF(cx + math.cos(ang) * s * 0.34, cy + math.sin(ang) * s * 0.34),
            )
    elif kind in ("lock", "unlock"):
        pen = QPen(col, max(1.4, s * 0.10), Qt.SolidLine, Qt.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        if kind == "lock":
            p.drawArc(QRectF(s * 0.33, s * 0.20, s * 0.34, s * 0.30), 0, 180 * 16)
            p.drawLine(QPointF(s * 0.33, s * 0.35), QPointF(s * 0.33, s * 0.46))
            p.drawLine(QPointF(s * 0.67, s * 0.35), QPointF(s * 0.67, s * 0.46))
        else:
            p.drawArc(QRectF(s * 0.42, s * 0.18, s * 0.34, s * 0.28), 0, 180 * 16)
            p.drawLine(QPointF(s * 0.42, s * 0.32), QPointF(s * 0.42, s * 0.46))
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        p.drawRoundedRect(QRectF(s * 0.26, s * 0.46, s * 0.48, s * 0.34), 2.0, 2.0)

    p.end()
    return QIcon(pm)


class _ElidedLabel(QLabel):
    def __init__(self, obj_name, parent=None):
        super().__init__(parent)
        self.setObjectName(obj_name)
        self._full_text = ""
        self._align = Qt.AlignLeft | Qt.AlignVCenter
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)

    def sizeHint(self):
        return QSize(40, self.fontMetrics().height() + 4)

    def minimumSizeHint(self):
        return QSize(40, self.fontMetrics().height() + 4)

    def setText(self, text):
        new_text = text or ""
        if new_text == self._full_text:
            return
        self._full_text = new_text
        super().setText(self._full_text)
        self.updateGeometry()
        self.update()

    def text(self):
        return self._full_text

    def setAlignment(self, align):
        self._align = align
        super().setAlignment(align)
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setFont(self.font())
        p.setPen(self.palette().color(self.foregroundRole()))
        cr = self.contentsRect()
        elided = self.fontMetrics().elidedText(self._full_text, Qt.ElideRight, max(10, cr.width()))
        p.drawText(cr, self._align, elided)


class ClickableSlider(QSlider):
    ratio_changed = Signal(float)

    def __init__(self, parent=None):
        super().__init__(Qt.Horizontal, parent)
        self.setRange(0, 1000)
        self.setFocusPolicy(Qt.NoFocus)
        self._groove_drag = False
        self.sliderMoved.connect(lambda val: self.ratio_changed.emit(val / 1000.0))

    def set_ratio(self, ratio):
        r = max(0.0, min(1.0, float(ratio)))
        self.blockSignals(True)
        self.setValue(int(round(r * 1000)))
        self.blockSignals(False)

    def ratio(self):
        return self.value() / 1000.0

    def _pos_to_value(self, x_pos):
        opt = QStyleOptionSlider()
        self.initStyleOption(opt)
        groove = self.style().subControlRect(QStyle.CC_Slider, opt, QStyle.SC_SliderGroove, self)
        handle = self.style().subControlRect(QStyle.CC_Slider, opt, QStyle.SC_SliderHandle, self)
        span = max(1, groove.width() - handle.width())
        return QStyle.sliderValueFromPosition(
            self.minimum(),
            self.maximum(),
            x_pos - groove.x() - handle.width() // 2,
            span,
            opt.upsideDown,
        )

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            opt = QStyleOptionSlider()
            self.initStyleOption(opt)
            handle = self.style().subControlRect(QStyle.CC_Slider, opt, QStyle.SC_SliderHandle, self)
            pos = event.position().toPoint()
            if not handle.contains(pos):
                self._groove_drag = True
                val = self._pos_to_value(pos.x())
                self.setValue(val)
                self.ratio_changed.emit(val / 1000.0)
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._groove_drag and (event.buttons() & Qt.LeftButton):
            val = self._pos_to_value(event.position().toPoint().x())
            if val != self.value():
                self.setValue(val)
                self.ratio_changed.emit(val / 1000.0)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._groove_drag and event.button() == Qt.LeftButton:
            self._groove_drag = False
            event.accept()
            return
        super().mouseReleaseEvent(event)


class Art(QWidget):
    def __init__(self, size, radius, parent=None):
        super().__init__(parent)
        self.pixmap = None
        self.size = size
        self.radius = radius
        self.configure(size, radius)

    def configure(self, size, radius, keep_pb=True, pin_size=True):
        self.size, self.radius = size, radius
        if not keep_pb:
            self.pixmap = None
        if pin_size:
            self.setFixedSize(size, size)
        else:
            self.setMinimumSize(48, 48)
            self.setMaximumSize(size, size)
        self.update()

    def set_pixmap(self, pm):
        self.pixmap = pm
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        avail = min(self.width(), self.height())
        s = float(min(self.size, avail) if avail > 1 else self.size)
        ox = max(0.0, (self.width() - s) / 2.0)
        oy = max(0.0, (self.height() - s) / 2.0)
        r = max(0.0, min(float(self.radius), s / 2.0))

        path = QPainterPath()
        path.addRoundedRect(QRectF(ox, oy, s, s), r, r)
        p.setClipPath(path)

        if self.pixmap is not None and not self.pixmap.isNull():
            p.drawPixmap(QRectF(ox, oy, s, s), self.pixmap, QRectF(self.pixmap.rect()))
        else:
            p.fillRect(QRectF(ox, oy, s, s), QColor(255, 255, 255, 20))


class _CardFrame(QWidget):
    resized = Signal()

    def __init__(self, owner):
        super().__init__(owner)
        self._owner = owner
        self.setObjectName("card")
        self.setMouseTracking(True)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.resized.emit()

    def paintEvent(self, _event):
        w, h = self.width(), self.height()
        if w <= 0 or h <= 0:
            return
        cfg = self._owner.cfg
        bw = max(0, int(cfg["border_width"]))
        inset = bw / 2.0 if bw > 0 else 0.0
        rect = QRectF(inset, inset, max(1.0, w - bw), max(1.0, h - bw))
        rad = max(0.0, min(float(cfg["card_radius"]), rect.width() / 2.0, rect.height() / 2.0))

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)

        path = QPainterPath()
        path.addRoundedRect(rect, rad, rad)
        p.save()
        p.setClipPath(path)

        cr, cg, cb = hex_rgb(cfg["card_color"])
        p.fillRect(rect, QColor(cr, cg, cb, int(round(cfg["card_opacity"] * 255))))

        bd = self._owner.backdrop_pm
        bd_op = cfg.get("backdrop_opacity", 0.0)
        if bd is not None and not bd.isNull() and bd_op > 0.005:
            pw, ph = bd.width(), bd.height()
            scale = max(w / pw, h / ph)
            dw, dh = pw * scale, ph * scale
            dx, dy = (w - dw) / 2.0, (h - dh) / 2.0
            p.setOpacity(bd_op)
            p.drawPixmap(QRectF(dx, dy, dw, dh), bd, QRectF(bd.rect()))
            p.setOpacity(1.0)

        sheen = QLinearGradient(0, 0, w, h)
        sheen.setColorAt(0.0, QColor(255, 255, 255, 26))
        sheen.setColorAt(0.6, QColor(255, 255, 255, 3))
        sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.fillRect(rect, sheen)
        p.restore()

        if bw > 0 and cfg["border_opacity"] > 0.005:
            br, bg, bb = hex_rgb(cfg["border_color"])
            p.setPen(QPen(QColor(br, bg, bb, int(round(cfg["border_opacity"] * 255))), bw))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)


class LatsterMusicWidget(BaseGlassWidget):
    _art_ready = Signal(int, object, object, object, int)
    _art_failed = Signal(str, int)
    _media_updated = Signal()

    def __init__(self, force_visible=False, open_settings=False):
        super().__init__(
            title="Latster Music",
            app_name=APP_NAME,
            min_width=240,
            min_height=110,
            force_visible=force_visible,
        )
        logo_icon = load_logo_icon()
        if logo_icon is not None:
            self.setWindowIcon(logo_icon)
            app = QApplication.instance()
            if app is not None:
                app.setWindowIcon(logo_icon)

        self.settings_win = None
        self._quitting = False
        self.tray = None
        self._ctrl_scale = 1.0
        self._last_vol_icon = "vol_high"

        root_lay = QVBoxLayout(self)
        root_lay.setContentsMargins(0, 0, 0, 0)

        self.card = _CardFrame(self)
        self.card.resized.connect(self._position_overlays)
        root_lay.addWidget(self.card)

        self.inner = QBoxLayout(QBoxLayout.LeftToRight, self.card)
        self.inner.setContentsMargins(16, 16, 16, 16)
        self.inner.setSpacing(16)

        self.art = Art(100, self.cfg["art_radius"], self.card)
        self.art.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.inner.addWidget(self.art, 0, Qt.AlignCenter)

        self.col_w = QWidget(self.card)
        self.col_w.setMouseTracking(True)
        self.col = QVBoxLayout(self.col_w)
        self.col.setContentsMargins(0, 0, 0, 0)
        self.col.setSpacing(2)
        self.inner.addWidget(self.col_w, 1)

        self.title_lbl = _ElidedLabel("title", self.col_w)
        self.title_lbl.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.artist_lbl = _ElidedLabel("artist", self.col_w)
        self.artist_lbl.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.col.addWidget(self.title_lbl)
        self.col.addWidget(self.artist_lbl)

        prog_w = QWidget(self.col_w)
        prog_w.setMouseTracking(True)
        prog = QHBoxLayout(prog_w)
        prog.setContentsMargins(0, 8, 0, 0)
        prog.setSpacing(8)
        self.elapsed = QLabel("0:00", prog_w)
        self.elapsed.setObjectName("time")
        self.elapsed.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.total = QLabel("0:00", prog_w)
        self.total.setObjectName("time")
        self.total.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.seek = ClickableSlider(prog_w)
        self.seek.ratio_changed.connect(self.on_seek)
        prog.addWidget(self.elapsed)
        prog.addWidget(self.seek, 1)
        prog.addWidget(self.total)
        self.col.addWidget(prog_w)

        bottom_w = QWidget(self.col_w)
        bottom_w.setMouseTracking(True)
        bottom = QHBoxLayout(bottom_w)
        bottom.setContentsMargins(0, 4, 0, 0)
        bottom.setSpacing(2)

        self.shuffle_btn = self._button(self.on_toggle_shuffle, tip="Shuffle")
        self.prev_btn = self._button(lambda: self.media.previous())
        self.play_btn = self._button(lambda: self.media.play_pause(), obj_name="play")
        self.playing = None
        self.next_btn = self._button(lambda: self.media.next())
        self.loop_btn = self._button(self.on_cycle_loop, tip="Repeat")

        for b in (self.shuffle_btn, self.prev_btn, self.play_btn, self.next_btn, self.loop_btn):
            bottom.addWidget(b)
        bottom.addStretch(1)

        self.vol_box = QWidget(bottom_w)
        self.vol_box.setMouseTracking(True)
        vol_lay = QHBoxLayout(self.vol_box)
        vol_lay.setContentsMargins(0, 0, 0, 0)
        vol_lay.setSpacing(6)
        self.vol_icon = QLabel(self.vol_box)
        self.vol_icon.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.vol = ClickableSlider(self.vol_box)
        self.vol.setFixedWidth(86)
        self.vol.ratio_changed.connect(self.on_vol)
        vol_lay.addWidget(self.vol_icon)
        vol_lay.addWidget(self.vol)
        bottom.addWidget(self.vol_box)
        self.col.addWidget(bottom_w)

        self.close_btn = self._overlay_button("close", "Hide", self.on_close)
        self.gear_btn = self._overlay_button("gear", "Settings", self.open_settings)
        self.lock_btn = self._overlay_button("lock", "Lock position & size", self.toggle_lock)
        self.resize_grip = ResizeGrip(self.card)

        self.art_url = None
        self._art_loading = None
        self._loaded_req = None
        self.art_gen = 0
        self.art_accent = None
        self.backdrop_pm = None
        self.art_fail_url = None
        self.art_fail_until = 0.0
        self._last_loaded_art_size = 0
        try:
            cache_base = platform_cache_dir(self.APP_NAME)
            os.makedirs(cache_base, exist_ok=True)
            self.cache_dir = tempfile.mkdtemp(prefix="art-", dir=cache_base)
        except OSError:
            self.cache_dir = tempfile.mkdtemp(prefix="latster-music-")
        self.length_us = 0
        self.track_id = ""
        self.active_player_label = ""
        self.shuffle_state = None
        self.loop_state = "None"
        self.seek_hold = 0.0
        self.seek_value = 0.0
        self.vol_hold = 0.0
        self.vol_pending = 0.0
        self.last_active_mono = time.monotonic()
        self.auto_hidden = False

        self._seek_timer = QTimer(self)
        self._seek_timer.setSingleShot(True)
        self._seek_timer.timeout.connect(self.flush_seek)

        self._vol_timer = QTimer(self)
        self._vol_timer.setSingleShot(True)
        self._vol_timer.timeout.connect(self.flush_vol)

        self._art_reload_timer = QTimer(self)
        self._art_reload_timer.setSingleShot(True)
        self._art_reload_timer.timeout.connect(self.reload_art_for_size)

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(POLL_MS)
        self._poll_timer.timeout.connect(self.on_tick)

        self._art_ready.connect(self.on_art)
        self._art_failed.connect(self.on_art_failed)
        self._media_updated.connect(self._handle_mpris_signal)

        self.media = create_media_backend(self.on_mpris_signal)
        atexit.register(self.cleanup)

        self.apply_config(None)
        self.on_hover_changed(False)
        self._position_overlays()
        self._init_tray(logo_icon)

        self._ipc_bridge, dispatcher = make_qt_dispatcher(self.on_ipc_command)
        self._ipc = SingleInstanceServer(
            app_name=self.APP_NAME,
            on_command=self.on_ipc_command,
            dispatcher=dispatcher,
        )
        self._ipc.start()
        self._term_timer = install_termination_handlers(self.quit)

        self._poll_timer.start()
        if open_settings:
            self.open_settings()
        if self.wanted:
            self.refresh_player_state()

    def _button(self, cb, tip=None, obj_name=None):
        b = QPushButton(self.card)
        if obj_name:
            b.setObjectName(obj_name)
        b.setFocusPolicy(Qt.NoFocus)
        if tip:
            b.setToolTip(tip)
        b.clicked.connect(lambda _c=False: cb())
        return b

    def _overlay_button(self, obj_name, tip, cb):
        b = QPushButton(self.card)
        b.setObjectName(obj_name)
        b.setFixedSize(22, 22)
        b.setFocusPolicy(Qt.NoFocus)
        b.setToolTip(tip)
        b.clicked.connect(lambda _c=False: cb())
        b.raise_()
        return b

    def _init_tray(self, logo_icon):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        tray = QSystemTrayIcon(self)
        if logo_icon is not None:
            tray.setIcon(logo_icon)
        else:
            tray.setIcon(self.windowIcon())
        tray.setToolTip("Latster Music Widget")
        menu = QMenu()
        self._tray_toggle_act = menu.addAction("Show Widget", self.on_sig_toggle)
        menu.addAction("Settings…", self.open_settings)
        self._tray_lock_act = menu.addAction("Lock Position & Size", self.toggle_lock)
        menu.addSeparator()
        menu.addAction("Quit", self.quit)
        menu.aboutToShow.connect(self._sync_tray_menu)
        tray.setContextMenu(menu)
        tray.activated.connect(self._on_tray_activated)
        tray.show()
        self._tray_menu = menu
        self.tray = tray

    def _sync_tray_menu(self):
        if hasattr(self, "_tray_toggle_act"):
            self._tray_toggle_act.setText("Hide Widget" if self.shown else "Show Widget")
        if hasattr(self, "_tray_lock_act"):
            locked = bool(self.cfg.get("locked"))
            self._tray_lock_act.setText("Unlock Position & Size" if locked else "Lock Position & Size")

    def _on_tray_activated(self, reason):
        if reason == QSystemTrayIcon.Trigger:
            self.on_sig_toggle()

    def _position_overlays(self):
        w, h = self.card.width(), self.card.height()
        self.close_btn.move(max(0, w - 14 - 22), 12)
        self.gear_btn.move(max(0, w - 42 - 22), 12)
        self.lock_btn.move(max(0, w - 70 - 22), 12)
        self.resize_grip.move(max(0, w - 16), max(0, h - 16))
        for overlay in (self.close_btn, self.gear_btn, self.lock_btn, self.resize_grip):
            overlay.raise_()

    def on_hover_changed(self, hovering):
        self.close_btn.setVisible(hovering)
        self.gear_btn.setVisible(hovering)
        self.lock_btn.setVisible(hovering or bool(self.cfg.get("locked")))
        self.resize_grip.setVisible(hovering and not bool(self.cfg.get("locked")))

    def set_play_icon(self, playing):
        if playing == self.playing:
            return
        self.playing = playing
        self._update_icons()

    def set_vol_icon(self, v):
        name = (
            "vol_muted" if v <= 0.01 else
            "vol_low" if v < 0.34 else
            "vol_med" if v < 0.67 else
            "vol_high"
        )
        if name != self._last_vol_icon:
            self._last_vol_icon = name
            self._update_icons()

    def _update_icons(self):
        a, b = self.current_accent()
        t = self.cfg["text_color"]
        on_accent = icon_color_on(a, b)
        s = self._ctrl_scale
        icon_px = max(18, int(round(20 * s)))
        sub_px = max(14, int(round(15 * s)))
        vol_px = max(14, int(round(16 * s)))

        self.prev_btn.setIcon(_vector_icon("prev", icon_px, t))
        self.next_btn.setIcon(_vector_icon("next", icon_px, t))
        self.play_btn.setIcon(_vector_icon("pause" if self.playing else "play", icon_px, on_accent))
        self.shuffle_btn.setIcon(_vector_icon("shuffle", sub_px, a if self.shuffle_state else t))
        loop_kind = "repeat_one" if self.loop_state == "Track" else "repeat"
        loop_col = a if self.loop_state in ("Track", "Playlist") else t
        self.loop_btn.setIcon(_vector_icon(loop_kind, sub_px, loop_col))
        self.vol_icon.setPixmap(_vector_icon(self._last_vol_icon, vol_px, t).pixmap(vol_px, vol_px))

        self.close_btn.setIcon(_vector_icon("close", 12, t))
        self.gear_btn.setIcon(_vector_icon("gear", 12, t))
        locked = bool(self.cfg.get("locked"))
        self.lock_btn.setIcon(_vector_icon("lock" if locked else "unlock", 12, a if locked else t))

    def on_config_updated(self, _changed):
        if self.settings_win is not None:
            self.settings_win.sync_from_config()

    def apply_config(self, changed):
        c = self.cfg
        keys = set(changed or ())

        def touched(*names):
            return changed is None or any(n in keys for n in names)

        if touched("show_art", "show_time", "show_volume"):
            self.art.setVisible(c["show_art"])
            self.elapsed.setVisible(c["show_time"])
            self.total.setVisible(c["show_time"])
            self.vol_box.setVisible(
                bool(c["show_volume"]) and getattr(self.media, "supports_volume", True)
            )

        if touched("locked"):
            locked = c["locked"]
            self.lock_btn.setProperty("locked", locked)
            self.lock_btn.setToolTip("Unlock position & size" if locked else "Lock position & size")
            self.on_hover_changed(self.hovering)

        if touched("width", "height", "art_scale", "art_radius", "show_art",
                   "show_extra_controls", "title_size", "artist_size", "layout_mode"):
            if not self._applying_interactive:
                self._cur_w, self._cur_h = c["width"], c["height"]
                self.resize(c["width"], c["height"])
                self.apply_dimensions(c["width"], c["height"], from_resize=False)
        else:
            self.refresh_style()

        if touched("title_size", "artist_size", "font_family"):
            self.title_lbl.updateGeometry()
            self.artist_lbl.updateGeometry()

        if touched("adapt_to_art") and not c["adapt_to_art"]:
            self.set_art_accent(None)

        need_backdrop_reload = (
            touched("backdrop_opacity")
            and c["backdrop_opacity"] > 0.005
            and self.backdrop_pm is None
        )
        need_adapt_reload = touched("adapt_to_art") and bool(c["adapt_to_art"])
        if need_adapt_reload or need_backdrop_reload or (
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
        self.setStyleSheet(build_card_css(self.cfg, self.current_accent(), self._ctrl_scale))
        tr, tg, tb = hex_rgb(self.cfg["text_color"])
        self.resize_grip.set_grip_color(QColor(tr, tg, tb, 140))
        self._update_icons()
        self.card.update()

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
        pad = max(12, int(round(16 * s)))

        is_vert = layout == "vertical"
        self.inner.setDirection(QBoxLayout.TopToBottom if is_vert else QBoxLayout.LeftToRight)
        self.inner.setContentsMargins(pad, pad, pad, pad)
        self.inner.setSpacing(max(12, int(round(14 * s))))

        if is_vert:
            self.inner.setAlignment(self.col_w, Qt.Alignment())
            self.col.setAlignment(Qt.AlignTop)
            self.title_lbl.setAlignment(Qt.AlignHCenter | Qt.AlignVCenter)
            self.artist_lbl.setAlignment(Qt.AlignHCenter | Qt.AlignVCenter)
            self.title_lbl.setContentsMargins(0, 0, 0, 0)
        else:
            self.inner.setAlignment(self.col_w, Qt.Alignment())
            self.col.setAlignment(Qt.AlignVCenter)
            self.title_lbl.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            self.artist_lbl.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            self.title_lbl.setContentsMargins(0, 0, 96, 0)

        show_extra = bool(c["show_extra_controls"] and (is_vert or w >= 480))
        self.shuffle_btn.setVisible(show_extra)
        self.loop_btn.setVisible(show_extra)

        self.art.configure(art_size, art_radius, keep_pb=True, pin_size=not from_resize)
        self.vol.setFixedWidth(max(72, int(round(86 * s))))
        self._position_overlays()
        self.refresh_style()

    def on_resize_start(self):
        self.art.setMinimumSize(48, 48)
        self.art.setMaximumSize(16777215, 16777215)

    def on_window_resized(self, width, height, from_resize=True):
        self.apply_dimensions(width, height, from_resize=from_resize)
        self._art_reload_timer.start(200)

    def on_resize_settled(self, _width, _height):
        self.art.setFixedSize(self.art.size, self.art.size)

    def reload_art_for_size(self):
        if self.art_url and self.cfg["show_art"]:
            url = self.art_url
            self.art_url = None
            self.set_art(url)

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
        self.show()
        self.place()
        self.apply_window_hints()
        self.shown = True

    def hide_card(self):
        if self.shown:
            self.hide()
            self.hovering = False
            self.on_hover_changed(False)
            self.shown = False

    def on_close(self):
        self.set_wanted(False)

    def toggle_lock(self):
        self.update_config({"locked": not self.cfg["locked"]})

    def on_ipc_command(self, cmd):
        if cmd == "toggle":
            self.on_sig_toggle()
        elif cmd == "settings":
            self.on_sig_settings()
        elif cmd == "reload":
            self.on_sig_reload()
        elif cmd == "quit":
            self.quit()

    def open_settings(self):
        if not self.wanted or self.auto_hidden:
            self.set_wanted(True)
        if self.settings_win is None:
            self.settings_win = SettingsWindow(self)
            self.settings_win.setAttribute(Qt.WA_DeleteOnClose, True)
            self.settings_win.destroyed.connect(self.on_settings_closed)
        else:
            self.settings_win.show()
            self.settings_win.raise_()
            self.settings_win.activateWindow()

    def on_settings_closed(self):
        self.settings_win = None

    def show_menu(self, event):
        menu = QMenu(self)
        lock_label = "Unlock Position & Size" if self.cfg["locked"] else "Lock Position & Size"
        menu.addAction("Settings…", self.open_settings)
        menu.addAction(lock_label, self.toggle_lock)
        menu.addAction("Hide", lambda: self.set_wanted(False))
        menu.addAction("Quit", self.quit)
        menu.exec(event.globalPosition().toPoint())

    def on_sig_toggle(self):
        self.set_wanted((not self.wanted) or self.auto_hidden)

    def on_sig_settings(self):
        self.open_settings()

    def on_sig_reload(self):
        self._save_timer.stop()
        self.cfg = load_config(self.APP_NAME)
        self.apply_config(None)
        self.on_config_updated(None)

    def closeEvent(self, event):
        if not self._quitting:
            event.ignore()
            self.set_wanted(False)
            return
        super().closeEvent(event)

    def quit(self):
        self._quitting = True
        for attr in ("_poll_timer", "_term_timer", "_art_reload_timer", "_seek_timer", "_vol_timer"):
            t = getattr(self, attr, None)
            if t is not None:
                t.stop()
        if self._save_timer.isActive():
            self._save_timer.stop()
            save_config(self.cfg, self.APP_NAME)
        if self.tray is not None:
            self.tray.hide()
        self.cleanup()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def cleanup(self):
        ipc = getattr(self, "_ipc", None)
        if ipc is not None:
            ipc.stop()
        media = getattr(self, "media", None)
        if media is not None:
            shutdown = getattr(media, "shutdown", None)
            if callable(shutdown):
                shutdown()
        shutil.rmtree(self.cache_dir, ignore_errors=True)

    def on_seek(self, value):
        value = max(0.0, min(1.0, float(value)))
        self.seek_hold = time.monotonic() + 1.2
        self.seek_value = value
        self.elapsed.setText(fmt_time(value * self.length_us))
        self._seek_timer.start(180)

    def flush_seek(self):
        if self.length_us > 0:
            self.media.seek(self.track_id, int(self.seek_value * self.length_us))
            self.seek_hold = time.monotonic() + 1.0

    def on_vol(self, value):
        value = max(0.0, min(1.0, float(value)))
        self.vol_hold = time.monotonic() + 2.0
        self.vol_pending = value
        self.set_vol_icon(value)
        if not self._vol_timer.isActive():
            self._vol_timer.start(80)

    def wheelEvent(self, event):
        if not self.cfg["show_volume"] or not getattr(self.media, "supports_volume", True):
            super().wheelEvent(event)
            return
        dy = event.angleDelta().y()
        if dy == 0:
            super().wheelEvent(event)
            return
        delta = 0.05 if dy > 0 else -0.05
        nxt = max(0.0, min(1.0, self.vol.ratio() + delta))
        self.vol.set_ratio(nxt)
        self.on_vol(nxt)
        event.accept()

    def flush_vol(self):
        self.vol_hold = time.monotonic() + 2.0
        self.media.set_volume(self.vol_pending, self.active_player_label)

    def on_toggle_shuffle(self):
        if self.shuffle_state is None:
            return
        self.media.set_shuffle(not self.shuffle_state)

    def on_cycle_loop(self):
        order = ("None", "Playlist", "Track")
        cur = self.loop_state if self.loop_state in order else "None"
        nxt = order[(order.index(cur) + 1) % len(order)]
        self.media.set_loop(nxt)

    def set_art(self, url):
        if url and url == self.art_fail_url and time.monotonic() < self.art_fail_until:
            return
        if not url or not url.startswith(("http://", "https://", "file://", "data:image/")):
            if url == self.art_url and self.art.pixmap is None and self._art_loading is None:
                return
            self.art_url = url
            self.art_gen += 1
            self._art_loading = None
            self._loaded_req = None
            self.art.set_pixmap(None)
            self.backdrop_pm = None
            self._last_loaded_art_size = 0
            self.set_art_accent(None)
            self.card.update()
            return
        make_backdrop = self.cfg.get("backdrop_opacity", 0.0) > 0.005
        req_size = self.art.size
        req = (url, req_size, self.cfg["adapt_to_art"], make_backdrop)
        if url == self.art_url and (self._loaded_req == req or self._art_loading == req):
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
            with Image.open(path) as opened:
                im = opened.convert("RGBA")
            rw, rh = im.size
            if rw != rh:
                side = min(rw, rh)
                left = (rw - side) // 2
                top = (rh - side) // 2
                im = im.crop((left, top, left + side, top + side))
            scaled = im.resize((size, size), Image.Resampling.BILINEAR)
            accent = accent_from_image(scaled) if adapt else None
            backdrop_qimg = None
            if make_backdrop:
                bd = scaled.resize((24, 24), Image.Resampling.BICUBIC).filter(ImageFilter.GaussianBlur(radius=2.5))
                backdrop_qimg = _pil_to_qimage(bd)
            qimg = _pil_to_qimage(scaled)
        except Exception:
            if path and path.startswith(self.cache_dir):
                try:
                    os.remove(path)
                except OSError:
                    pass
            self._art_failed.emit(url, gen)
            return
        self._art_ready.emit(gen, qimg, accent, backdrop_qimg, size)

    def fetch_art(self, url):
        if url.startswith("file://"):
            parsed = urllib.parse.urlparse(url)
            raw_path = urllib.parse.unquote(parsed.path)
            if os.name == "nt" and len(raw_path) >= 3 and raw_path[0] == "/" and raw_path[2] == ":":
                raw_path = raw_path[1:]
            return raw_path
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

    def on_art(self, gen, qimg, accent, backdrop_qimg, size):
        if gen == self.art_gen:
            self._loaded_req = self._art_loading
            self._art_loading = None
            self._last_loaded_art_size = size
            self.art.set_pixmap(QPixmap.fromImage(qimg))
            self.backdrop_pm = QPixmap.fromImage(backdrop_qimg) if backdrop_qimg is not None else None
            self.set_art_accent(accent)
            self.card.update()

    def on_art_failed(self, url, gen):
        if gen == self.art_gen:
            self._art_loading = None
            self._loaded_req = None
            self.art.set_pixmap(None)
            self.backdrop_pm = None
            self.set_art_accent(None)
            self.card.update()
            self.art_fail_url = url
            cooldown = 1.0 if url.startswith("file://") else ART_RETRY_SECONDS
            self.art_fail_until = time.monotonic() + cooldown
            self.art_url = None

    def set_art_accent(self, accent):
        if accent != self.art_accent:
            self.art_accent = accent
            self.refresh_style()

    def on_tick(self):
        if self.wanted:
            self.refresh_player_state()

    def on_mpris_signal(self):
        self._media_updated.emit()

    def _handle_mpris_signal(self):
        if self.wanted:
            self.refresh_player_state()

    def show_idle(self, message):
        self.title_lbl.setText(message)
        self.artist_lbl.setText("")
        self.set_art(None)
        self.length_us = 0
        self.track_id = ""
        self.active_player_label = ""
        self.shuffle_state = None
        self.loop_state = "None"
        if self.shuffle_btn.property("activeToggle") or self.loop_btn.property("activeToggle"):
            self.shuffle_btn.setProperty("activeToggle", False)
            self.loop_btn.setProperty("activeToggle", False)
            for btn in (self.shuffle_btn, self.loop_btn):
                btn.style().unpolish(btn)
                btn.style().polish(btn)
            self._update_icons()
        self.elapsed.setText("0:00")
        self.total.setText("0:00")
        if time.monotonic() > self.seek_hold:
            self.seek.set_ratio(0.0)
        self.set_play_icon(False)

    def refresh_player_state(self):
        snap = self.media.get_state(self.cfg["player"])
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
        self.title_lbl.setText(title_line)
        self.artist_lbl.setText(artist_line)

        self.track_id = snap["track_id"]
        self.active_player_label = snap["player_label"]
        self.set_art(snap["art_url"])
        self.set_play_icon(is_playing)

        self.length_us = snap["length_us"]
        self.total.setText(fmt_time(self.length_us))
        if now > self.seek_hold:
            pos_us = snap["pos_us"]
            self.seek.set_ratio(min(1.0, pos_us / self.length_us) if self.length_us > 0 else 0.0)
            self.elapsed.setText(fmt_time(pos_us))

        if snap["volume"] is not None and now > self.vol_hold:
            v = max(0.0, min(1.0, snap["volume"]))
            if abs(self.vol.ratio() - v) > 0.005:
                self.vol.set_ratio(v)
            self.set_vol_icon(v)

        new_shuffle = snap["shuffle"]
        new_loop = snap["loop"] or "None"
        toggles_changed = (new_shuffle != self.shuffle_state) or (new_loop != self.loop_state)
        self.shuffle_state = new_shuffle
        self.loop_state = new_loop
        self.shuffle_btn.setProperty("activeToggle", bool(self.shuffle_state))
        self.loop_btn.setProperty("activeToggle", self.loop_state in ("Track", "Playlist"))
        if toggles_changed:
            for btn in (self.shuffle_btn, self.loop_btn):
                btn.style().unpolish(btn)
                btn.style().polish(btn)
            self._update_icons()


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
    if cmd == "quit":
        send_command("quit", app_name=APP_NAME)
        return
    sync_linux_desktop_entry(APP_NAME)

    app = QApplication([APP_NAME, *sys.argv[1:]])
    app.setApplicationName("Latster Music Widget")
    app.setDesktopFileName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)

    if cmd == "settings" and args.pack_path:
        try:
            res = import_latster_pack(args.pack_path, app_name=APP_NAME)
        except PackError as exc:
            QMessageBox.critical(None, "Theme Pack Import Failed", str(exc))
            sys.exit(1)
        m = res["manifest"]
        by_txt = f" by {m['author']}" if m.get("author") else ""
        if send_command("reload", app_name=APP_NAME):
            send_command("settings", app_name=APP_NAME)
            QMessageBox.information(
                None,
                "Theme Pack Imported",
                f"Applied '{m['pack_name']}'{by_txt}.",
            )
            return
    elif send_command(cmd or "new", app_name=APP_NAME):
        return

    widget = LatsterMusicWidget(
        force_visible=cmd in ("toggle", "settings"),
        open_settings=(cmd == "settings"),
    )
    if cmd == "settings" and args.pack_path:
        QMessageBox.information(
            widget.settings_win,
            "Theme Pack Imported",
            f"Applied '{m['pack_name']}'{by_txt}.",
        )
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
