import os
import sys

ROOT = os.path.dirname(SPECPATH)
ICO_PATH = os.path.join(ROOT, "build", "latster_logo.ico")
PNG_ICON_PATH = os.path.join(ROOT, "assets", "latster_logo.png")
ICON_PATH = ICO_PATH if (sys.platform.startswith("win") and os.path.isfile(ICO_PATH)) else PNG_ICON_PATH

hidden_imports = [
    "platform_api",
    "platform_api.paths",
    "platform_api.autostart",
    "platform_api.single_instance",
    "platform_api.media_backend",
    "platform_api.windowing",
    "widget_core",
    "widget_core.config",
    "widget_core.pack",
    "widget_core.style",
    "widget_core.window",
    "latster_settings",
]

excludes = [
    "PySide6.QtWebEngine",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQml",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtSql",
    "PySide6.QtPdf",
    "PySide6.QtBluetooth",
    "PySide6.QtNfc",
    "PySide6.QtPositioning",
    "PySide6.QtSensors",
    "PySide6.QtSerialPort",
    "PySide6.QtTest",
    "PySide6.QtDesigner",
    "PySide6.QtHelp",
    "PySide6.QtOpenGLWidgets",
    "tkinter",
]

if sys.platform.startswith("linux"):
    hidden_imports += [
        "latster_mpris",
        "gi",
        "gi.repository.Gio",
        "gi.repository.GLib",
    ]
elif sys.platform.startswith("win"):
    hidden_imports += [
        "winrt",
        "winrt.runtime",
        "winrt.windows.foundation",
        "winrt.windows.media",
        "winrt.windows.media.control",
        "winrt.windows.storage.streams",
    ]
    excludes += ["gi", "latster_mpris"]
else:
    excludes += ["gi", "latster_mpris"]

a = Analysis(
    [os.path.join(ROOT, "latster-music-widget.py")],
    pathex=[ROOT],
    binaries=[],
    datas=[(os.path.join(ROOT, "assets"), "assets")],
    hiddenimports=hidden_imports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="latster-music-widget",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=ICON_PATH if os.path.isfile(ICON_PATH) else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="latster-music-widget",
)
