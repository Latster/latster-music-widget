import math
import os
import sys
import webbrowser

from PySide6.QtCore import QRectF, QSize, Qt, QUrl, Signal
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QFont,
    QGuiApplication,
    QIcon,
    QLinearGradient,
    QPainter,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFontDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from platform_api import autostart
from platform_api.paths import asset_path
from platform_api.windowing import (
    display_accelerator,
    format_accelerator,
    is_wayland_session,
)
from widget_core.config import PACK_PRESET_KEYS, RANGES, THEME_PRESETS, latest_config_backup
from widget_core.pack import (
    PackError,
    export_latster_pack,
    import_latster_pack,
    pack_slug,
    revert_last_pack,
)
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
    "Wayland: the built-in shortcut cannot register globally without X11. "
    "Bind `latster-music-widget toggle` in your desktop keyboard settings to use it everywhere."
)

_QT_MOD_KEYS = {
    Qt.Key_Shift,
    Qt.Key_Control,
    Qt.Key_Alt,
    Qt.Key_AltGr,
    Qt.Key_Meta,
    Qt.Key_Super_L,
    Qt.Key_Super_R,
    Qt.Key_CapsLock,
    Qt.Key_NumLock,
}

_QT_SPECIAL_KEYS = {
    Qt.Key_Delete: "Delete",
    Qt.Key_Insert: "Insert",
    Qt.Key_Home: "Home",
    Qt.Key_End: "End",
    Qt.Key_Return: "Return",
    Qt.Key_Enter: "Return",
    Qt.Key_Tab: "Tab",
    Qt.Key_Left: "Left",
    Qt.Key_Right: "Right",
    Qt.Key_Up: "Up",
    Qt.Key_Down: "Down",
    Qt.Key_Space: "space",
}

_ROOT_DIR = os.path.dirname(os.path.realpath(__file__))


def logo_path():
    return asset_path("latster_logo.png", _ROOT_DIR)


def load_logo_pixmap(size=24):
    path = logo_path()
    if not path:
        return None
    pm = QPixmap(path)
    if pm.isNull():
        return None
    if pm.width() == size and pm.height() == size:
        return pm
    return pm.scaled(size, size, Qt.KeepAspectRatio, Qt.FastTransformation)


def load_logo_icon():
    path = logo_path()
    if not path:
        return None
    src = QPixmap(path)
    if src.isNull():
        return None
    icon = QIcon()
    for sz in (16, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(src.scaled(sz, sz, Qt.KeepAspectRatio, Qt.FastTransformation))
    return icon


def system_font_family():
    app = QApplication.instance()
    if app is not None:
        return app.font().family() or "Sans"
    return "Sans"


def settings_css(_c=None):
    a, b = "#e03131", "#991b1b"
    on = icon_color_on(a, b)
    bg = "#11141c"
    sidebar_bg = "#0c0f15"
    surface = "rgba(255, 255, 255, 0.05)"
    t = "#eef2f7"
    return f"""
QWidget#latsterSettings {{
    background: {bg};
    color: {t};
}}
QWidget#settingsHeader {{
    background: {sidebar_bg};
    border-bottom: 1px solid {rgba(t, 0.08)};
}}
QWidget#sidebarPane {{
    background: {sidebar_bg};
    border-right: 1px solid {rgba(t, 0.08)};
    min-width: 155px;
    max-width: 170px;
}}
QListWidget#sidebarList {{
    background: transparent;
    border: none;
    padding: 10px 8px;
    outline: 0;
}}
QListWidget#sidebarList::item {{
    border-radius: 10px;
    padding: 10px 12px;
    margin: 2px 0;
    color: {rgba(t, 0.65)};
    font-weight: 600;
}}
QListWidget#sidebarList::item:selected {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {rgba(a, 0.28)}, stop:1 {rgba(b, 0.18)});
    color: {t};
}}
QScrollArea, QScrollArea > QWidget > QWidget {{
    background: {bg};
    border: none;
}}
QLabel {{
    color: {t};
    background: transparent;
}}
QLabel#dimLabel {{
    color: {rgba(t, 0.52)};
    font-size: 11px;
}}
QLabel#aboutTitle {{
    font-size: 20px;
    font-weight: 800;
    color: {t};
}}
QLabel#aboutBody {{
    color: {rgba(t, 0.76)};
    font-size: 13px;
}}
QLabel#groupTitle {{
    color: {a};
    font-weight: 700;
    font-size: 11px;
    letter-spacing: 0.6px;
    padding-top: 6px;
}}
QLabel#waylandNote {{
    background: rgba(255, 196, 70, 0.10);
    border: 1px solid rgba(255, 196, 70, 0.28);
    border-radius: 10px;
    padding: 8px 12px;
    color: #ffe08a;
    font-size: 12px;
}}
QPushButton {{
    background: {surface};
    border: 1px solid {rgba(t, 0.12)};
    border-radius: 10px;
    padding: 6px 12px;
    color: {t};
}}
QPushButton:hover {{
    background: {rgba(t, 0.11)};
    border-color: {rgba(a, 0.50)};
}}
QPushButton:disabled {{
    color: {rgba(t, 0.35)};
    border-color: {rgba(t, 0.06)};
}}
QPushButton#presetBtn {{
    padding: 6px 10px;
    font-size: 12px;
    font-weight: 600;
}}
QPushButton[suggested="true"] {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {a}, stop:1 {b});
    border: none;
    color: {on};
    font-weight: 700;
}}
QPushButton[suggested="true"]:hover {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #f03e3e, stop:1 #b02121);
}}
QLineEdit, QSpinBox, QComboBox {{
    background: {surface};
    border: 1px solid {rgba(t, 0.12)};
    border-radius: 10px;
    color: {t};
    padding: 4px 8px;
    min-height: 24px;
}}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus {{
    border-color: {a};
}}
QComboBox QAbstractItemView {{
    background: {sidebar_bg};
    color: {t};
    selection-background-color: {rgba(a, 0.35)};
    border: 1px solid {rgba(t, 0.12)};
}}
QSlider::groove:horizontal {{
    height: 4px;
    border-radius: 2px;
    background: {rgba(t, 0.18)};
}}
QSlider::sub-page:horizontal {{
    height: 4px;
    border-radius: 2px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {a}, stop:1 {b});
}}
QSlider::handle:horizontal {{
    width: 14px;
    height: 14px;
    margin: -5px 0;
    border-radius: 7px;
    background: {t};
}}
"""


class ToggleSwitch(QAbstractButton):
    """Pill-shaped animated-style toggle switch matching the dark crimson Latster theme."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setFixedSize(48, 26)
        self.setCursor(Qt.PointingHandCursor)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        if self.isChecked():
            grad = QLinearGradient(0, 0, w, h)
            grad.setColorAt(0.0, QColor("#e03131"))
            grad.setColorAt(1.0, QColor("#991b1b"))
            p.setBrush(grad)
        else:
            p.setBrush(QColor(238, 242, 247, 41))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(QRectF(0, 0, w, h), h / 2.0, h / 2.0)

        knob_d = h - 4
        x = w - knob_d - 2 if self.isChecked() else 2
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(QRectF(x, 2, knob_d, knob_d))


class PresetDot(QWidget):
    """12x12 color dot indicator for built-in theme preset buttons."""

    def __init__(self, key, preset, parent=None):
        super().__init__(parent)
        self._key = key
        self._preset = preset
        self.setFixedSize(12, 12)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(1.0, 1.0, 10.0, 10.0)
        if self._key == "album":
            slices = (
                (0, 90 * 16, QColor(245, 158, 10)),
                (90 * 16, 90 * 16, QColor(237, 71, 153)),
                (180 * 16, 90 * 16, QColor(59, 130, 245)),
                (270 * 16, 90 * 16, QColor(46, 194, 125)),
            )
            p.setPen(Qt.NoPen)
            for start, span, col in slices:
                p.setBrush(col)
                p.drawPie(rect, start, span)
        elif self._key == "light":
            p.setBrush(QColor(245, 245, 250))
            p.setPen(QPen(QColor(89, 102, 122), 1.2))
            p.drawEllipse(rect)
        elif self._key == "minimal":
            p.setBrush(QColor(191, 204, 219, 89))
            p.setPen(QPen(QColor(191, 204, 219), 1.2))
            p.drawEllipse(rect)
        else:
            r, g, b = hex_rgb(self._preset["accent_start"])
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(r, g, b))
            p.drawEllipse(rect)


class HotkeyButton(QPushButton):
    """Button that captures keyboard shortcuts when armed."""

    captured = Signal(str)
    cleared = Signal()
    cancelled = Signal()

    def __init__(self, parent=None):
        super().__init__("Click to set…", parent)
        self.capturing = False

    def keyPressEvent(self, event):
        if not self.capturing:
            super().keyPressEvent(event)
            return
        key = event.key()
        if key in _QT_MOD_KEYS or key == Qt.Key_unknown:
            event.accept()
            return
        if key == Qt.Key_Escape:
            self.cancelled.emit()
            event.accept()
            return
        mods = event.modifiers()
        if key == Qt.Key_Backspace and mods == Qt.NoModifier:
            self.cleared.emit()
            event.accept()
            return

        mod_set = set()
        if mods & Qt.ControlModifier:
            mod_set.add("ctrl")
        if mods & Qt.AltModifier:
            mod_set.add("alt")
        if mods & Qt.ShiftModifier:
            mod_set.add("shift")
        if mods & Qt.MetaModifier:
            mod_set.add("meta")

        text = event.text()
        if key in _QT_SPECIAL_KEYS:
            key_name = _QT_SPECIAL_KEYS[key]
        elif key == Qt.Key_Backspace:
            key_name = "BackSpace"
        elif Qt.Key_F1 <= key <= Qt.Key_F24:
            key_name = f"F{key - Qt.Key_F1 + 1}"
        elif Qt.Key_A <= key <= Qt.Key_Z:
            key_name = chr(ord("a") + (key - Qt.Key_A))
        elif Qt.Key_0 <= key <= Qt.Key_9:
            key_name = chr(ord("0") + (key - Qt.Key_0))
        elif text and text.isalnum():
            key_name = text.lower()
        else:
            event.accept()
            return

        accel = format_accelerator(mod_set, key_name)
        if accel:
            self.captured.emit(accel)
        event.accept()

    def focusOutEvent(self, event):
        if self.capturing:
            self.cancelled.emit()
        super().focusOutEvent(event)


class SettingsWindow(QWidget):
    """Latster Music Widget configuration window ported to PySide6."""

    def __init__(self, app):
        super().__init__(None)
        self.app = app
        self._syncing = False
        self._syncers = []
        self._capturing_hotkey = False

        self.setObjectName("latsterSettings")
        self.setWindowTitle("Latster Music Widget")
        self.resize(680, 560)
        self.setMinimumSize(680, 500)

        win_icon = load_logo_icon()
        if win_icon is not None:
            self.setWindowIcon(win_icon)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        header = QWidget()
        header.setObjectName("settingsHeader")
        hb = QHBoxLayout(header)
        hb.setContentsMargins(14, 10, 14, 10)
        hb.setSpacing(8)
        hdr_pm = load_logo_pixmap(24)
        if hdr_pm is not None:
            logo_lbl = QLabel()
            logo_lbl.setPixmap(hdr_pm)
            hb.addWidget(logo_lbl)
        title_lbl = QLabel("Latster Music Widget")
        font = title_lbl.font()
        font.setBold(True)
        title_lbl.setFont(font)
        hb.addWidget(title_lbl)
        hb.addStretch(1)
        reset_btn = QPushButton("Reset defaults")
        reset_btn.clicked.connect(self.on_reset)
        hb.addWidget(reset_btn)
        outer.addWidget(header)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        side = QWidget()
        side.setObjectName("sidebarPane")
        side_lay = QVBoxLayout(side)
        side_lay.setContentsMargins(0, 0, 0, 0)
        side_lay.setSpacing(0)

        self.sidebar = QListWidget()
        self.sidebar.setObjectName("sidebarList")
        self.stack = QStackedWidget()
        for name, page in (
            ("Style", self._style_page()),
            ("Layout", self._layout_page()),
            ("Player", self._player_page()),
            ("Theme Packs", self._packs_page()),
            ("About Latster", self._about_page()),
        ):
            self.sidebar.addItem(QListWidgetItem(name))
            self.stack.addWidget(page)
        self.sidebar.setCurrentRow(0)
        self.sidebar.currentRowChanged.connect(self.stack.setCurrentIndex)
        side_lay.addWidget(self.sidebar, 1)

        tips = QLabel("Drag edges to resize\nScroll card for volume\nRight-click for menu")
        tips.setObjectName("dimLabel")
        tips.setContentsMargins(14, 6, 12, 14)
        side_lay.addWidget(tips)

        body.addWidget(side)
        body.addWidget(self.stack, 1)
        outer.addLayout(body, 1)

        self.refresh_style()
        self.sync_from_config()
        self.show()

    def showEvent(self, event):
        super().showEvent(event)
        if not self._syncing:
            self.sync_from_config()

    def _page(self, rows):
        container = QWidget()
        grid = QGridLayout(container)
        grid.setContentsMargins(20, 20, 20, 20)
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(11)

        for r, entry in enumerate(rows):
            if isinstance(entry, str):
                hdr = QLabel(entry.upper())
                hdr.setObjectName("groupTitle")
                grid.addWidget(hdr, r, 0, 1, 2)
                continue
            title, widget = entry[0], entry[1]
            note = entry[2] if len(entry) > 2 else None
            if title is None:
                grid.addWidget(widget, r, 0, 1, 2)
                continue

            box = QVBoxLayout()
            box.setSpacing(2)
            box.setContentsMargins(0, 0, 0, 0)
            lbl = QLabel(title)
            box.addWidget(lbl)
            if note:
                sub = QLabel(note)
                sub.setObjectName("dimLabel")
                sub.setWordWrap(True)
                box.addWidget(sub)
            left_w = QWidget()
            left_w.setLayout(box)
            grid.addWidget(left_w, r, 0, Qt.AlignVCenter)
            grid.addWidget(widget, r, 1, Qt.AlignVCenter | Qt.AlignRight)

        grid.setColumnStretch(0, 1)
        grid.setRowStretch(len(rows), 1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(container)
        return scroll

    def _presets_row(self):
        box = QWidget()
        grid = QGridLayout(box)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(6)
        for idx, (key, preset) in enumerate(THEME_PRESETS.items()):
            btn = QPushButton()
            btn.setObjectName("presetBtn")
            btn.setMinimumHeight(30)
            btn.setMinimumWidth(92)
            inner = QHBoxLayout(btn)
            inner.setContentsMargins(10, 4, 10, 4)
            inner.setSpacing(6)
            dot = PresetDot(key, preset)
            dot.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            lbl = QLabel(preset["label"])
            lbl.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            inner.addStretch(1)
            inner.addWidget(dot)
            inner.addWidget(lbl)
            inner.addStretch(1)
            btn.clicked.connect(lambda _c=False, k=key: self.apply_preset(k))
            grid.addWidget(btn, idx // 3, idx % 3)
        return box

    def _size_presets_row(self):
        box = QWidget()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        for label, w, h in SIZE_PRESETS:
            btn = QPushButton(label)
            btn.setObjectName("presetBtn")
            btn.clicked.connect(lambda _c=False, ww=w, hh=h: self.apply_size_preset(ww, hh))
            lay.addWidget(btn)
        return box

    def _theme_packs_row(self):
        pack_box = QWidget()
        pb_l = QHBoxLayout(pack_box)
        pb_l.setContentsMargins(0, 0, 0, 0)
        pb_l.setSpacing(8)

        export_btn = QPushButton("Export .latster Pack…", pack_box)
        export_btn.setProperty("suggested", True)
        export_btn.clicked.connect(self.on_export_pack)

        import_btn = QPushButton("Import .latster Pack…", pack_box)
        import_btn.clicked.connect(self.on_import_pack)

        self.revert_pack_btn = QPushButton("Revert Last Pack", pack_box)
        self.revert_pack_btn.clicked.connect(self.on_revert_pack)

        pb_l.addWidget(export_btn)
        pb_l.addWidget(import_btn)
        pb_l.addWidget(self.revert_pack_btn)
        pb_l.addStretch(1)
        return pack_box

    def refresh_pack_ui(self):
        self.revert_pack_btn.setEnabled(latest_config_backup(self.app.APP_NAME) is not None)

    def _show_pack_message(self, title, message, is_error=False):
        if is_error:
            QMessageBox.critical(self, title, message)
        else:
            QMessageBox.information(self, title, message)

    def on_export_pack(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Export .latster Pack")
        dlg.setModal(True)
        dlg.setStyleSheet(settings_css(self.app.cfg))
        layout = QVBoxLayout(dlg)
        form = QFormLayout()
        name_edit = QLineEdit("Latster Music Pack", dlg)
        author_edit = QLineEdit(os.environ.get("USER") or os.environ.get("USERNAME") or "", dlg)
        form.addRow("Pack name", name_edit)
        form.addRow("Author", author_edit)
        layout.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel, dlg)
        buttons.button(QDialogButtonBox.Save).setText("Choose Save File…")
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        layout.addWidget(buttons)

        if dlg.exec() != QDialog.Accepted:
            return

        pack_name = name_edit.text().strip()
        author = author_edit.text().strip()
        if not pack_name:
            self._show_pack_message("Export failed", "Pack name cannot be empty.", is_error=True)
            return

        default_name = f"{pack_slug(pack_name)}.latster"
        dest, _ = QFileDialog.getSaveFileName(
            self,
            "Save .latster Pack",
            default_name,
            "Latster Theme Packs (*.latster)",
        )
        if not dest:
            return
        if not dest.lower().endswith(".latster"):
            dest += ".latster"

        try:
            res = export_latster_pack(dest, self.app.cfg, pack_name=pack_name, author=author)
        except (PackError, OSError) as exc:
            self._show_pack_message("Export failed", str(exc), is_error=True)
            return
        self._show_pack_message("Pack exported", f"Saved pack to:\n{res['path']}")

    def on_import_pack(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Import .latster Pack",
            "",
            "Latster Theme Packs (*.latster *.zip);;All Files (*)",
        )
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
            self._show_pack_message("Import failed", str(exc), is_error=True)
            return

        preset_updates = {k: res["config"][k] for k in PACK_PRESET_KEYS}
        self.app.update_config(preset_updates)
        m = res["manifest"]
        by_txt = f" by {m['author']}" if m.get("author") else ""
        self._show_pack_message("Pack imported", f"Applied '{m['pack_name']}'{by_txt}.")

    def on_revert_pack(self):
        try:
            restored = revert_last_pack(app_name=self.app.APP_NAME, save=True)
        except (PackError, OSError) as exc:
            self._show_pack_message("Revert failed", str(exc), is_error=True)
            return
        self.app.update_config(restored)
        self._show_pack_message("Pack reverted", "Restored the previous widget configuration.")

    def apply_size_preset(self, w, h):
        self.app.update_config({"width": w, "height": h})

    def apply_preset(self, key):
        preset = dict(THEME_PRESETS[key])
        preset.pop("label", None)
        self.app.update_config(preset)

    def _packs_page(self):
        pack_intro = QLabel(
            "Export style and layout into a shareable pack, or import a .latster pack "
            "without overwriting your player or hotkeys."
        )
        pack_intro.setWordWrap(True)
        pack_intro.setObjectName("dimLabel")
        pack_box = self._theme_packs_row()
        self._syncers.append(self.refresh_pack_ui)
        return self._page([
            "Theme Packs",
            (None, pack_intro),
            (None, pack_box),
        ])

    def _style_page(self):
        return self._page([
            "Themes",
            ("Theme presets", self._presets_row()),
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
        screens = QGuiApplication.screens()
        count = max(1, len(screens))
        monitors = [("-1", "Primary monitor")] + [(str(i), f"Monitor {i + 1}") for i in range(count)]
        current = self.app.cfg["monitor"]
        if current >= count:
            monitors.append((str(current), f"Monitor {current + 1} (not connected)"))

        self.spin_x = self._spin("pos_x", 10)
        self.spin_y = self._spin("pos_y", 10)
        self.spin_margin = self._spin("margin", 2)
        use_now = QPushButton("Use current position")
        use_now.clicked.connect(self.on_use_current_position)

        self.monitor_combo = self._combo("monitor", monitors, int)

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
            ("Monitor", self.monitor_combo),
            ("Edge margin (px)", self.spin_margin, "Used by corner positions"),
            ("X position", self.spin_x),
            ("Y position", self.spin_y),
            (None, use_now),
        ])

    def _autostart_switch(self):
        w = ToggleSwitch()

        def on_toggle(checked):
            if self._syncing:
                return
            if checked:
                autostart.enable(self.app.APP_NAME)
            else:
                autostart.disable(self.app.APP_NAME)
            w.blockSignals(True)
            w.setChecked(autostart.is_enabled(self.app.APP_NAME))
            w.blockSignals(False)

        w.toggled.connect(on_toggle)
        self._syncers.append(lambda: w.setChecked(autostart.is_enabled(self.app.APP_NAME)))
        return w

    def _player_page(self):
        return self._page([
            "Playback Source",
            ("Player", self._player_picker(),
             '"auto" follows whichever media player is active'),
            "Window & Startup",
            ("Window layer", self._combo("layer", LAYER_OPTIONS)),
            ("Launch at login", self._autostart_switch(),
             "Start Latster Music Widget automatically when you sign in"),
            ("Start visible at login", self._switch("start_visible")),
            ("Auto-hide when idle", self._switch("auto_hide_idle"),
             "Hide after 12s when paused or no player is active"),
            "Shortcut",
            ("Global shortcut", self._hotkey_row(), "Show / hide the card from anywhere"),
            (None, self.hotkey_note),
            *([(None, self.wayland_note)] if WAYLAND else []),
        ])

    def _about_page(self):
        container = QWidget()
        outer = QVBoxLayout(container)
        outer.setContentsMargins(28, 28, 28, 28)
        outer.setSpacing(14)
        outer.setAlignment(Qt.AlignmentFlag.AlignCenter)

        about_pm = load_logo_pixmap(84)
        if about_pm is not None:
            logo = QLabel(container)
            logo.setPixmap(about_pm)
            logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
            outer.addWidget(logo)

        title = QLabel("Latster Desktop Series", container)
        title.setObjectName("aboutTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)

        body = QLabel(
            "The Latster Desktop Series is a collection of customization apps "
            "built by someone who got tired of trying to find good ones.",
            container,
        )
        body.setObjectName("aboutBody")
        body.setWordWrap(True)
        body.setAlignment(Qt.AlignmentFlag.AlignCenter)
        body.setFixedWidth(400)
        body.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.MinimumExpanding)

        more_lbl = QLabel("MORE FROM LATSTER", container)
        more_lbl.setObjectName("groupTitle")
        more_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)

        link_btn = QPushButton("Latster Media Displayer on GitHub →", container)
        link_btn.setToolTip("https://github.com/Latster/latster-media-displayer")
        link_btn.clicked.connect(
            lambda _c=False: self._open_url("https://github.com/Latster/latster-media-displayer")
        )

        outer.addWidget(title)
        outer.addWidget(body, 0, Qt.AlignHCenter)
        outer.addSpacing(8)
        outer.addWidget(more_lbl)
        outer.addWidget(link_btn, alignment=Qt.AlignmentFlag.AlignCenter)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(container)
        return scroll

    def _open_url(self, url):
        if not QDesktopServices.openUrl(QUrl(url)):
            webbrowser.open(url)

    def _push(self, key, value):
        if self._syncing:
            return
        self.app.update_config({key: value})
        self.update_sensitivity()
        if key in ("accent_start", "accent_end"):
            self.refresh_style()

    def _switch(self, key):
        w = ToggleSwitch()
        w.toggled.connect(lambda checked: self._push(key, checked))
        self._syncers.append(lambda: w.setChecked(bool(self.app.cfg[key])))
        return w

    def _spin(self, key, step=1):
        lo, hi = RANGES[key]
        w = QSpinBox()
        w.setRange(lo, hi)
        w.setSingleStep(step)
        w.setKeyboardTracking(False)
        w.valueChanged.connect(lambda val: self._push(key, int(val)))

        def sync():
            val = int(self.app.cfg[key])
            if not w.hasFocus() and w.value() != val:
                w.setValue(val)

        self._syncers.append(sync)
        return w

    def _opacity(self, key, max_pct=100):
        return self._pct_slider(key, 0, max_pct, scale_100=True)

    def _percent(self, key, lo, hi):
        return self._pct_slider(key, lo, hi, scale_100=False)

    def _pct_slider(self, key, lo, hi, scale_100):
        box = QWidget()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        slider = QSlider(Qt.Horizontal)
        slider.setRange(lo, hi)
        slider.setFixedWidth(150)
        val_lbl = QLabel()
        val_lbl.setFixedWidth(38)
        val_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

        def on_val(v):
            val_lbl.setText(f"{int(v)}%")
            self._push(key, v / 100.0 if scale_100 else int(v))

        slider.valueChanged.connect(on_val)

        def sync():
            v = int(round(self.app.cfg[key] * 100)) if scale_100 else int(self.app.cfg[key])
            val_lbl.setText(f"{v}%")
            if not slider.isSliderDown() and slider.value() != v:
                slider.setValue(v)

        self._syncers.append(sync)
        lay.addWidget(slider)
        lay.addWidget(val_lbl)
        return box

    def _color(self, key):
        btn = QPushButton()
        btn.setFixedSize(56, 28)

        def apply_swatch(hex_val):
            btn.setStyleSheet(
                f"background: {hex_val}; border: 1px solid rgba(255,255,255,0.22); border-radius: 8px;"
            )

        def on_pick():
            cur = QColor(self.app.cfg[key])
            chosen = QColorDialog.getColor(cur, self, f"Pick {key}")
            if chosen.isValid():
                hx = chosen.name().lower()
                apply_swatch(hx)
                self._push(key, hx)

        btn.clicked.connect(on_pick)
        self._syncers.append(lambda: apply_swatch(self.app.cfg[key]))
        return btn

    def _combo(self, key, options, cast=str):
        w = QComboBox()
        for ident, label in options:
            w.addItem(label, ident)

        def on_idx(idx):
            if idx >= 0:
                self._push(key, cast(w.itemData(idx)))

        def sync():
            idx = w.findData(str(self.app.cfg[key]))
            if idx >= 0:
                w.setCurrentIndex(idx)

        w.currentIndexChanged.connect(on_idx)
        self._syncers.append(sync)
        return w

    @staticmethod
    def _clean_player_item(raw):
        text = (raw or "").strip()
        if text.startswith("org.mpris.MediaPlayer2."):
            return text[len("org.mpris.MediaPlayer2."):].split(".")[0]
        base = os.path.splitext(os.path.basename(text.split("!")[0]))[0]
        parts = [p for p in base.split(".") if p and p.lower() not in ("com", "org", "net", "app", "exe")]
        return parts[0] if parts else base.split(".")[0]

    def _player_picker(self):
        w = QComboBox()
        w.setEditable(True)
        w.setMinimumWidth(160)

        def populate():
            seen = {"auto"}
            items = ["auto"]
            try:
                backend = getattr(self.app, "media", None) or getattr(self.app, "mpris", None)
                players = backend.list_players() if backend is not None else []
                for raw in players:
                    short = self._clean_player_item(raw)
                    if short and short not in seen:
                        seen.add(short)
                        items.append(short)
            except Exception:
                pass
            existing = [w.itemText(i) for i in range(w.count())]
            if existing != items:
                cur_txt = self.app.cfg["player"]
                w.blockSignals(True)
                w.clear()
                w.addItems(items)
                w.setCurrentText(cur_txt)
                w.blockSignals(False)

        populate()

        def commit():
            txt = w.currentText().strip()
            self._push("player", txt or "auto")
            if not txt:
                w.setCurrentText(self.app.cfg["player"])

        def sync():
            populate()
            cur = self.app.cfg["player"]
            if not w.lineEdit().hasFocus() and w.currentText() != cur:
                w.setCurrentText(cur)

        w.lineEdit().editingFinished.connect(commit)
        w.activated.connect(lambda _idx: commit())
        self._syncers.append(sync)
        return w

    def _font_row(self):
        box = QWidget()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        font_btn = QPushButton(system_font_family())

        def on_pick():
            cur = QFont(self.app.cfg["font_family"] or system_font_family())
            chosen, ok = QFontDialog.getFont(cur, self, "Choose a font")
            if ok:
                fam = chosen.family()
                font_btn.setText(fam or system_font_family())
                self._push("font_family", fam or "")

        def on_default():
            self.app.update_config({"font_family": ""})
            font_btn.setText(system_font_family())

        font_btn.clicked.connect(on_pick)
        default_btn = QPushButton("Default")
        default_btn.setToolTip("Use the system font")
        default_btn.clicked.connect(on_default)

        lay.addWidget(font_btn)
        lay.addWidget(default_btn)
        self._syncers.append(lambda: font_btn.setText(self.app.cfg["font_family"] or system_font_family()))
        return box

    def _hotkey_row(self):
        box = QWidget()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        self.hotkey_btn = HotkeyButton()
        self.hotkey_btn.setMinimumWidth(170)
        self.hotkey_btn.clicked.connect(self.begin_hotkey_capture)
        self.hotkey_btn.captured.connect(self.on_hotkey_captured)
        self.hotkey_btn.cleared.connect(self.on_clear_hotkey)
        self.hotkey_btn.cancelled.connect(lambda: self.end_hotkey_capture(True))

        clear = QPushButton("Clear")
        clear.clicked.connect(self.on_clear_hotkey)

        lay.addWidget(self.hotkey_btn)
        lay.addWidget(clear)

        self.hotkey_note = QLabel()
        self.hotkey_note.setObjectName("dimLabel")
        self.hotkey_note.setWordWrap(True)

        self.wayland_note = QLabel(WAYLAND_NOTE)
        self.wayland_note.setObjectName("waylandNote")
        self.wayland_note.setWordWrap(True)

        self._syncers.append(self.refresh_hotkey_ui)
        return box

    def begin_hotkey_capture(self):
        if self._capturing_hotkey:
            return
        self._capturing_hotkey = True
        self.hotkey_btn.capturing = True
        self.app.suspend_hotkey()
        self.hotkey_btn.setText("Press keys… (Esc cancels)")
        self.hotkey_btn.setProperty("suggested", True)
        self.hotkey_btn.style().unpolish(self.hotkey_btn)
        self.hotkey_btn.style().polish(self.hotkey_btn)
        self.hotkey_btn.setFocus()

    def end_hotkey_capture(self, restore_binding=True):
        if not self._capturing_hotkey:
            return
        self._capturing_hotkey = False
        self.hotkey_btn.capturing = False
        self.hotkey_btn.setProperty("suggested", False)
        self.hotkey_btn.style().unpolish(self.hotkey_btn)
        self.hotkey_btn.style().polish(self.hotkey_btn)
        if restore_binding:
            self.app.apply_hotkey()
        self.refresh_hotkey_ui()

    def on_hotkey_captured(self, accel):
        prev_hotkey = self.app.cfg["hotkey"]
        self._capturing_hotkey = False
        self.hotkey_btn.capturing = False
        self.hotkey_btn.setProperty("suggested", False)
        self.hotkey_btn.style().unpolish(self.hotkey_btn)
        self.hotkey_btn.style().polish(self.hotkey_btn)
        self.app.update_config({"hotkey": accel})
        if prev_hotkey and self.app.cfg["hotkey"] == prev_hotkey:
            self.app.apply_hotkey()
        self.refresh_hotkey_ui()

    def on_clear_hotkey(self):
        self._capturing_hotkey = False
        self.hotkey_btn.capturing = False
        self.hotkey_btn.setProperty("suggested", False)
        self.hotkey_btn.style().unpolish(self.hotkey_btn)
        self.hotkey_btn.style().polish(self.hotkey_btn)
        self.app.update_config({"hotkey": ""})
        self.refresh_hotkey_ui()

    def refresh_hotkey_ui(self):
        if self._capturing_hotkey:
            return
        key = self.app.cfg["hotkey"]
        self.hotkey_btn.setText(display_accelerator(key) if key else "Off (click to set)")
        notes = {
            "off": "Click and press a shortcut (for example Ctrl+Alt+S). Backspace clears it.",
            "ok": "Active — press this combination anytime to show or hide the card.",
            "failed": "Could not register that shortcut (another app probably uses it).",
            "missing": "Global shortcuts require Windows RegisterHotKey or a desktop shortcut binding.",
            "unsupported": "Bind `latster-music-widget toggle` in your desktop keyboard settings.",
        }
        self.hotkey_note.setText(notes.get(self.app.hotkey_status, ""))

    def sync_from_config(self):
        self._syncing = True
        try:
            for fn in self._syncers:
                fn()
        finally:
            self._syncing = False
        self.update_sensitivity()

    def update_sensitivity(self):
        mode = self.app.cfg["position_mode"]
        fixed = mode == "fixed"
        self.spin_x.setEnabled(fixed)
        self.spin_y.setEnabled(fixed)
        self.monitor_combo.setEnabled(not fixed)
        self.spin_margin.setEnabled(mode not in ("fixed", "center"))

    def refresh_style(self):
        self.setStyleSheet(settings_css(self.app.cfg))

    def on_use_current_position(self):
        x, y = self.app.current_position()
        self.app.update_config({"position_mode": "fixed", "pos_x": x, "pos_y": y})
        self.sync_from_config()

    def on_reset(self):
        self.app.reset_config()
