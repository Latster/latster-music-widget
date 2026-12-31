from datetime import datetime, timezone
import os
import plistlib
import sys
import tempfile
import types
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))

from platform_api import autostart, media_backend, paths, single_instance, windowing


class PlatformPathsTests(unittest.TestCase):
    def test_linux_xdg_paths(self):
        with patch.dict(
            os.environ,
            {
                "XDG_CONFIG_HOME": "/tmp/xdg_cfg",
                "XDG_DATA_HOME": "/tmp/xdg_data",
                "XDG_CACHE_HOME": "/tmp/xdg_cache",
                "XDG_RUNTIME_DIR": "/tmp/xdg_run",
            },
        ):
            self.assertEqual(
                paths.config_file("latster-music-widget", platform_name="linux"),
                os.path.join("/tmp/xdg_cfg", "latster-music-widget", "config.json"),
            )
            self.assertEqual(
                paths.data_dir("latster-music-widget", platform_name="linux"),
                os.path.join("/tmp/xdg_data", "latster", "latster-music-widget"),
            )
            self.assertEqual(
                paths.cache_dir("latster-music-widget", platform_name="linux"),
                os.path.join("/tmp/xdg_cache", "latster-music-widget"),
            )
            self.assertEqual(
                paths.lock_file("latster-music-widget", platform_name="linux"),
                os.path.join("/tmp/xdg_run", "latster-music-widget.ipc.json"),
            )

    def test_windows_paths(self):
        with patch.dict(
            os.environ,
            {"APPDATA": r"C:\Users\Alice\AppData\Roaming", "LOCALAPPDATA": r"C:\Users\Alice\AppData\Local"},
        ):
            cfg = paths.config_file("latster-music-widget", platform_name="win32")
            cache = paths.cache_dir("latster-music-widget", platform_name="win32")
            lock = paths.lock_file("latster-music-widget", platform_name="win32")
            self.assertTrue("Latster" in cfg and "config.json" in cfg)
            self.assertTrue("Latster" in cache and "Cache" in cache)
            self.assertTrue("Latster" in lock and lock.endswith(".ipc.json"))

    def test_macos_paths(self):
        with patch("os.path.expanduser", return_value="/Users/alice"):
            cfg = paths.config_file("latster-music-widget", platform_name="darwin")
            cache = paths.cache_dir("latster-music-widget", platform_name="darwin")
            self.assertEqual(
                cfg,
                os.path.join("/Users/alice", "Library", "Application Support", "Latster", "latster-music-widget", "config.json"),
            )
            self.assertEqual(
                cache,
                os.path.join("/Users/alice", "Library", "Caches", "Latster", "latster-music-widget"),
            )

    def test_frozen_asset_resolution(self):
        with tempfile.TemporaryDirectory() as tmp:
            meipass = os.path.join(tmp, "_internal")
            os.makedirs(os.path.join(meipass, "assets"), exist_ok=True)
            logo = os.path.join(meipass, "assets", "latster_logo.png")
            with open(logo, "wb") as f:
                f.write(b"\x89PNG")
            with patch.object(sys, "frozen", True, create=True), \
                 patch.object(sys, "_MEIPASS", meipass, create=True), \
                 patch.object(sys, "executable", os.path.join(tmp, "latster-music-widget.exe")):
                self.assertEqual(paths.asset_path("latster_logo.png"), logo)
                self.assertEqual(paths.assets_dir(), os.path.join(meipass, "assets"))


class SingleInstanceTests(unittest.TestCase):
    def test_round_trip_commands_and_stale_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            ep = os.path.join(tmp, "app.ipc.json")
            received = []
            srv = single_instance.SingleInstanceServer(
                on_command=received.append,
                endpoint_path=ep,
            )
            srv.start()
            try:
                for cmd in ("toggle", "settings", "new", "reload", "quit"):
                    self.assertTrue(single_instance.send_command(cmd, endpoint_path=ep))
                self.assertEqual(received, ["toggle", "settings", "new", "reload", "quit"])
            finally:
                srv.stop()

            self.assertFalse(os.path.exists(ep))

            with open(ep, "w", encoding="utf-8") as f:
                f.write('{"pid": 999999, "host": "127.0.0.1", "port": 1, "token": "abc"}\n')
            self.assertFalse(single_instance.send_command("toggle", timeout=0.3, endpoint_path=ep))
            self.assertFalse(os.path.exists(ep))


class MediaBackendTests(unittest.TestCase):
    def test_mpris_adapter_delegates_cleanly(self):
        fake = MagicMock()
        fake.snapshot.return_value = {"status": "Playing", "title": "Song"}
        fake.list_players.return_value = ["org.mpris.MediaPlayer2.spotify"]
        backend = media_backend.MprisMediaBackend(client=fake)

        self.assertEqual(backend.get_state("spotify"), {"status": "Playing", "title": "Song"})
        fake.snapshot.assert_called_once_with("spotify")

        backend.play_pause()
        fake.play_pause.assert_called_once_with()

        backend.next()
        fake.next.assert_called_once_with()

        backend.previous()
        fake.previous.assert_called_once_with()

        backend.seek("/track/1", 123456)
        fake.set_position.assert_called_once_with("/track/1", 123456)

        self.assertEqual(backend.list_players(), ["org.mpris.MediaPlayer2.spotify"])

    def test_fallback_when_winrt_missing(self):
        backend = media_backend.create_media_backend(platform_name="other")
        self.assertIsInstance(backend, media_backend.NullMediaBackend)
        self.assertIsNone(backend.get_state())

    def test_winrt_timeline_times_handles_epoch_and_start_offset(self):
        from datetime import timedelta
        tl = types.SimpleNamespace(
            start_time=timedelta(seconds=10),
            position=timedelta(seconds=25),
            end_time=timedelta(seconds=70),
            last_updated_time=datetime(1601, 1, 1, tzinfo=timezone.utc),
        )
        start_us, rel_pos_us, length_us = media_backend._winrt_timeline_times("Playing", tl)
        self.assertEqual(start_us, 10_000_000)
        self.assertEqual(length_us, 60_000_000)
        self.assertEqual(rel_pos_us, 15_000_000)
        self.assertTrue(media_backend.MprisMediaBackend.supports_volume)
        self.assertFalse(media_backend.WindowsMediaBackend.supports_volume)


class AutostartTests(unittest.TestCase):
    def test_linux_desktop_autostart(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"XDG_CONFIG_HOME": tmp}):
                self.assertFalse(autostart.is_enabled("latster-music-widget", platform_name="linux"))
                ok = autostart.enable(
                    "latster-music-widget",
                    exec_cmd="/usr/bin/latster-music-widget",
                    icon_path="latster-music-widget",
                    platform_name="linux",
                )
                self.assertTrue(ok)
                self.assertTrue(autostart.is_enabled("latster-music-widget", platform_name="linux"))
                self.assertTrue(autostart.disable("latster-music-widget", platform_name="linux"))
                self.assertFalse(autostart.is_enabled("latster-music-widget", platform_name="linux"))

    def test_macos_launch_agent_autostart(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch("os.path.expanduser", return_value=tmp):
                self.assertFalse(autostart.is_enabled("latster-music-widget", platform_name="darwin"))
                ok = autostart.enable(
                    "latster-music-widget",
                    exec_cmd=["/Applications/Latster.app/Contents/MacOS/Latster"],
                    platform_name="darwin",
                )
                self.assertTrue(ok)
                plist_file = autostart.autostart_entry_path("latster-music-widget", platform_name="darwin")
                with open(plist_file, "rb") as f:
                    data = plistlib.load(f)
                self.assertEqual(data["Label"], "com.latster.latster-music-widget")
                self.assertTrue(data["RunAtLoad"])
                self.assertTrue(autostart.disable("latster-music-widget", platform_name="darwin"))
                self.assertFalse(autostart.is_enabled("latster-music-widget", platform_name="darwin"))

    def test_windows_registry_autostart_interface(self):
        store = {}
        fake_key = MagicMock()
        fake_key.__enter__.return_value = fake_key
        fake_key.__exit__.return_value = False

        fake_winreg = types.SimpleNamespace(
            HKEY_CURRENT_USER=1,
            KEY_READ=1,
            KEY_SET_VALUE=2,
            REG_SZ=1,
            CreateKeyEx=lambda *a: fake_key,
            OpenKey=lambda *a: fake_key,
            SetValueEx=lambda _k, name, _r, _t, val: store.__setitem__(name, val),
            QueryValueEx=lambda _k, name: (store[name], 1) if name in store else (_ for _ in ()).throw(OSError()),
            DeleteValue=lambda _k, name: store.pop(name) if name in store else (_ for _ in ()).throw(OSError()),
        )
        with patch.object(autostart, "_win_reg_mod", return_value=fake_winreg):
            self.assertFalse(autostart.is_enabled("latster-music-widget", platform_name="win32"))
            self.assertTrue(autostart.enable("latster-music-widget", exec_cmd=r'"C:\Latster.exe"', platform_name="win32"))
            self.assertEqual(store["latster-music-widget"], r'"C:\Latster.exe"')
            self.assertTrue(autostart.is_enabled("latster-music-widget", platform_name="win32"))
            self.assertTrue(autostart.disable("latster-music-widget", platform_name="win32"))
            self.assertFalse(autostart.is_enabled("latster-music-widget", platform_name="win32"))

    def test_linux_desktop_nodisplay_sync_when_launcher_installed(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_home = os.path.join(tmp, "share")
            apps_dir = os.path.join(data_home, "applications")
            os.makedirs(apps_dir, exist_ok=True)
            desktop = os.path.join(apps_dir, "latster-music-widget.desktop")
            with open(desktop, "w", encoding="utf-8") as f:
                f.write("[Desktop Entry]\nType=Application\nName=Latster Music Widget\nIcon=latster-music-widget\n")

            with patch.dict(os.environ, {"XDG_DATA_HOME": data_home, "XDG_DATA_DIRS": tmp}), \
                 patch("platform_api.autostart.shutil.which", return_value=None), \
                 patch("platform_api.autostart.os.path.exists", return_value=False):
                self.assertFalse(autostart.is_latster_launcher_installed(platform_name="linux"))
                self.assertTrue(autostart.sync_linux_desktop_entry("latster-music-widget", platform_name="linux"))
                with open(desktop, "r", encoding="utf-8") as f:
                    self.assertNotIn("NoDisplay=true", f.read())

                launcher = os.path.join(apps_dir, "latster.desktop")
                with open(launcher, "w", encoding="utf-8") as f:
                    f.write("[Desktop Entry]\nName=Latster\n")
                self.assertTrue(autostart.is_latster_launcher_installed(platform_name="linux"))
                self.assertTrue(autostart.sync_linux_desktop_entry("latster-music-widget", platform_name="linux"))
                with open(desktop, "r", encoding="utf-8") as f:
                    content = f.read()
                self.assertIn("NoDisplay=true", content)
                self.assertIn("Icon=latster-music-widget", content)

                os.remove(launcher)
                self.assertTrue(autostart.sync_linux_desktop_entry("latster-music-widget", platform_name="linux"))
                with open(desktop, "r", encoding="utf-8") as f:
                    self.assertNotIn("NoDisplay=true", f.read())


class WindowingAcceleratorTests(unittest.TestCase):
    def test_accelerator_parse_and_display(self):
        mods, key = windowing.parse_accelerator("<Control><Alt>s")
        self.assertEqual(mods, {"ctrl", "alt"})
        self.assertEqual(key, "s")
        self.assertEqual(windowing.display_accelerator("<Control><Alt>s"), "Ctrl+Alt+S")
        self.assertEqual(windowing.format_accelerator({"ctrl", "shift"}, "M"), "<Control><Shift>m")


if __name__ == "__main__":
    unittest.main()
