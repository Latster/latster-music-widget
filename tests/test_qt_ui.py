import importlib.util
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))

HAS_PYSIDE6 = importlib.util.find_spec("PySide6") is not None
HAS_PIL = importlib.util.find_spec("PIL") is not None

from widget_core.config import DEFAULTS
from widget_core.style import accent_from_image, build_card_css


class StyleHelperTests(unittest.TestCase):
    def test_build_card_css_contains_qt_selectors(self):
        qss = build_card_css(DEFAULTS, ("#2ec27e", "#5fe0a4"), 1.0)
        self.assertIn("QWidget#latsterRoot", qss)
        self.assertIn("QPushButton#play", qss)
        self.assertIn("QSlider::groove:horizontal", qss)

    @unittest.skipUnless(HAS_PIL, "Pillow not installed")
    def test_accent_from_image_extracts_saturated_pair(self):
        from PIL import Image
        img = Image.new("RGB", (8, 8), (220, 40, 40))
        res = accent_from_image(img)
        self.assertIsNotNone(res)
        self.assertTrue(res[0].startswith("#") and len(res[0]) == 7)
        self.assertTrue(res[1].startswith("#") and len(res[1]) == 7)

        gray = Image.new("RGB", (8, 8), (128, 128, 128))
        self.assertIsNone(accent_from_image(gray))


@unittest.skipUnless(HAS_PYSIDE6 and HAS_PIL, "PySide6 or Pillow not installed")
class QtUiSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication([])

    def test_base_glass_widget_and_resize_grip(self):
        from widget_core.window import BaseGlassWidget, ResizeGrip
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(
                os.environ,
                {
                    "XDG_CONFIG_HOME": tmp,
                    "XDG_DATA_HOME": tmp,
                    "APPDATA": tmp,
                    "LOCALAPPDATA": tmp,
                },
            ):
                win = BaseGlassWidget(app_name="latster-music-widget")
                grip = ResizeGrip(win)
                self.assertEqual(grip.width(), 14)
                win.update_config({"width": 500, "height": 200})
                self.assertEqual(win.cfg["width"], 500)
                win._save_timer.stop()
                win.close()

    def test_widget_and_settings_instantiate_offscreen(self):
        import latster_settings
        from platform_api.media_backend import NullMediaBackend

        app_file = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "latster-music-widget.py")
        spec = importlib.util.spec_from_file_location("latster_music_widget_app", app_file)
        mod = importlib.util.module_from_spec(spec)
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(
                os.environ,
                {
                    "XDG_CONFIG_HOME": tmp,
                    "XDG_DATA_HOME": tmp,
                    "XDG_CACHE_HOME": tmp,
                    "XDG_RUNTIME_DIR": tmp,
                    "APPDATA": tmp,
                    "LOCALAPPDATA": tmp,
                },
            ):
                spec.loader.exec_module(mod)
                with patch.object(mod, "create_media_backend", return_value=NullMediaBackend()):
                    w = mod.LatsterMusicWidget(force_visible=False, open_settings=False)
                    settings = latster_settings.SettingsWindow(w)
                    settings.sync_from_config()
                    settings.refresh_style()
                    settings.close()
                    w._poll_timer.stop()
                    w._term_timer.stop()
                    w._art_reload_timer.stop()
                    w.cleanup()
                    w.close()


if __name__ == "__main__":
    unittest.main()
