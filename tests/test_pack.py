import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))

from widget_core.config import (
    DEFAULTS,
    PACK_PRESERVED_KEYS,
    PACK_PRESET_KEYS,
    config_path,
    list_config_backups,
    load_config,
    save_config,
)
from widget_core.pack import (
    MAX_CONFIG_BYTES,
    MAX_MANIFEST_BYTES,
    PackError,
    export_latster_pack,
    import_latster_pack,
    revert_last_pack,
)


class LatsterPackTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = self._tmp.name
        self._env_patch = patch.dict(
            os.environ,
            {
                "XDG_CONFIG_HOME": self.tmp_dir,
                "XDG_DATA_HOME": self.tmp_dir,
                "APPDATA": self.tmp_dir,
                "LOCALAPPDATA": self.tmp_dir,
            },
        )
        self._env_patch.start()
        self.app_name = "latster-music-widget"

    def tearDown(self):
        self._env_patch.stop()
        self._tmp.cleanup()

    def _write_zip(self, filename, entries):
        path = os.path.join(self.tmp_dir, filename)
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for member, payload in entries.items():
                if isinstance(payload, (dict, list)):
                    data = json.dumps(payload).encode("utf-8")
                elif isinstance(payload, str):
                    data = payload.encode("utf-8")
                else:
                    data = payload
                zi = zipfile.ZipInfo(member)
                zi.filename = member
                zf.writestr(zi, data)
        return path

    def test_export_import_round_trip(self):
        src_cfg = {
            **DEFAULTS,
            "width": 560,
            "height": 340,
            "art_scale": 88,
            "card_color": "#1a2233",
            "card_opacity": 0.65,
            "accent_start": "#ff3366",
            "accent_end": "#ff9933",
            "layout_mode": "vertical",
            "position_mode": "top-right",
            "pos_x": 320,
            "pos_y": 140,
            "layer": "above",
            "font_family": "Monospace",
            "hotkey": "<Control><Alt>s",
            "player": "spotify",
            "locked": True,
        }
        pack_path = os.path.join(self.tmp_dir, "cyber.latster")
        export_latster_pack(pack_path, src_cfg, pack_name="Cyber Red", author="Latster")

        with zipfile.ZipFile(pack_path, "r") as zf:
            names = set(zf.namelist())
            self.assertEqual(names, {"manifest.json", "music_widget/config.json"})
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
            self.assertEqual(manifest["format_version"], 1)
            self.assertEqual(manifest["pack_name"], "Cyber Red")
            self.assertEqual(manifest["author"], "Latster")
            self.assertEqual(manifest["apps"], ["music_widget"])

            raw_preset = zf.read("music_widget/config.json").decode("utf-8")
            self.assertNotIn("/home/", raw_preset)
            preset = json.loads(raw_preset)
            self.assertEqual(set(preset.keys()), set(PACK_PRESET_KEYS))
            for key in PACK_PRESERVED_KEYS:
                self.assertNotIn(key, preset)

        save_config(dict(DEFAULTS), self.app_name)
        res = import_latster_pack(pack_path, app_name=self.app_name)
        loaded = load_config(self.app_name)
        self.assertEqual(res["config"], loaded)
        for key in PACK_PRESET_KEYS:
            self.assertEqual(loaded[key], src_cfg[key])

    def test_import_preserves_behavioral_preferences(self):
        user_cfg = {
            **DEFAULTS,
            "hotkey": "<Control><Alt>m",
            "player": "YoutubeMusic",
            "start_visible": True,
            "auto_hide_idle": True,
            "locked": True,
            "monitor": 2,
            "card_color": "#000000",
        }
        save_config(user_cfg, self.app_name)

        pack_path = self._write_zip(
            "override_attempt.latster",
            {
                "manifest.json": {
                    "format_version": 1,
                    "pack_name": "Neon",
                    "author": "Tester",
                    "apps": ["music_widget"],
                },
                "music_widget/config.json": {
                    "card_color": "#223344",
                    "accent_start": "#11aa88",
                    "hotkey": "<Alt>x",
                    "player": "vlc",
                    "start_visible": False,
                    "auto_hide_idle": False,
                    "locked": False,
                    "monitor": 0,
                },
            },
        )

        res = import_latster_pack(pack_path, app_name=self.app_name)
        merged = res["config"]
        self.assertEqual(merged["card_color"], "#223344")
        self.assertEqual(merged["accent_start"], "#11aa88")
        for key in PACK_PRESERVED_KEYS:
            self.assertEqual(merged[key], user_cfg[key])

    def test_import_tolerates_sibling_folders(self):
        save_config(dict(DEFAULTS), self.app_name)
        pack_path = self._write_zip(
            "multi_app.latster",
            {
                "manifest.json": {
                    "format_version": 1,
                    "pack_name": "Unified Pack",
                    "author": "Latster",
                    "apps": ["music_widget", "media_displayer"],
                },
                "music_widget/config.json": {
                    "width": 500,
                    "card_color": "#2b1b2d",
                },
                "media_displayer/config.json": {"media": "assets/loop.gif"},
                "media_displayer/assets/loop.gif": b"GIF89a",
                "wallpaper/background.png": b"\x89PNG",
            },
        )

        res = import_latster_pack(pack_path, app_name=self.app_name)
        self.assertEqual(res["config"]["width"], 500)
        self.assertEqual(res["config"]["card_color"], "#2b1b2d")

    def test_import_rejects_zip_slip(self):
        initial = {**DEFAULTS, "width": 444}
        save_config(initial, self.app_name)

        for bad_member in ("../../evil.txt", "media_displayer/../../evil.txt", "/etc/passwd", "a\\b.txt"):
            pack_path = self._write_zip(
                "zipslip.latster",
                {
                    "manifest.json": {
                        "format_version": 1,
                        "pack_name": "Bad",
                        "author": "Mallory",
                        "apps": ["music_widget"],
                    },
                    "music_widget/config.json": {"width": 600},
                    bad_member: "pwn",
                },
            )
            with self.assertRaises(PackError):
                import_latster_pack(pack_path, app_name=self.app_name)
            self.assertEqual(load_config(self.app_name)["width"], 444)
            self.assertEqual(list_config_backups(self.app_name), [])

    def test_import_rejects_invalid_manifest_and_oversized_entries(self):
        initial = {**DEFAULTS, "card_color": "#111111"}
        save_config(initial, self.app_name)

        bad_cases = [
            {"music_widget/config.json": {"card_color": "#222222"}},
            {
                "manifest.json": {"format_version": 99, "pack_name": "V99", "author": "A", "apps": ["music_widget"]},
                "music_widget/config.json": {"card_color": "#222222"},
            },
            {
                "manifest.json": {"format_version": True, "pack_name": "BoolVer", "author": "A", "apps": ["music_widget"]},
                "music_widget/config.json": {"card_color": "#222222"},
            },
            {
                "manifest.json": {"format_version": 1, "pack_name": "   ", "author": "A", "apps": ["music_widget"]},
                "music_widget/config.json": {"card_color": "#222222"},
            },
            {
                "manifest.json": {"format_version": 1, "pack_name": "OtherApp", "author": "A", "apps": ["media_displayer"]},
                "music_widget/config.json": {"card_color": "#222222"},
            },
            {
                "manifest.json": "{not valid json",
                "music_widget/config.json": {"card_color": "#222222"},
            },
            {
                "manifest.json": b"{" + (b" " * (MAX_MANIFEST_BYTES + 10)) + b"}",
                "music_widget/config.json": {"card_color": "#222222"},
            },
            {
                "manifest.json": {"format_version": 1, "pack_name": "BigCfg", "author": "A", "apps": ["music_widget"]},
                "music_widget/config.json": b"{" + (b" " * (MAX_CONFIG_BYTES + 10)) + b"}",
            },
        ]
        for idx, entries in enumerate(bad_cases):
            path = self._write_zip(f"invalid_{idx}.latster", entries)
            with self.assertRaises(PackError):
                import_latster_pack(path, app_name=self.app_name)
            self.assertEqual(load_config(self.app_name)["card_color"], "#111111")

        not_zip = os.path.join(self.tmp_dir, "corrupt.latster")
        with open(not_zip, "wb") as f:
            f.write(b"not a zip file")
        with self.assertRaises(PackError):
            import_latster_pack(not_zip, app_name=self.app_name)

    def test_import_rejects_missing_music_widget_config(self):
        pack_path = self._write_zip(
            "no_music_cfg.latster",
            {
                "manifest.json": {
                    "format_version": 1,
                    "pack_name": "Empty Music",
                    "author": "A",
                    "apps": ["music_widget"],
                },
                "media_displayer/config.json": {"width": 300},
            },
        )
        with self.assertRaises(PackError):
            import_latster_pack(pack_path, app_name=self.app_name)

    def test_import_sanitizes_values(self):
        save_config(dict(DEFAULTS), self.app_name)
        pack_path = self._write_zip(
            "unsanitized.latster",
            {
                "manifest.json": {
                    "format_version": 1,
                    "pack_name": "Wild",
                    "author": "Tester",
                    "apps": ["music_widget"],
                },
                "music_widget/config.json": {
                    "width": 99999,
                    "card_opacity": 4.2,
                    "card_color": "not-hex",
                    "font_family": 'Bad";{font}',
                },
            },
        )
        res = import_latster_pack(pack_path, app_name=self.app_name)
        cfg = res["config"]
        self.assertEqual(cfg["width"], 2400)
        self.assertEqual(cfg["card_opacity"], 1.0)
        self.assertEqual(cfg["card_color"], DEFAULTS["card_color"])
        self.assertNotIn(";", cfg["font_family"])
        self.assertNotIn('"', cfg["font_family"])

    def test_backup_and_revert(self):
        original = {**DEFAULTS, "card_color": "#101010", "width": 430, "hotkey": "<Control><Alt>z"}
        save_config(original, self.app_name)

        pack_a = self._write_zip(
            "pack_a.latster",
            {
                "manifest.json": {"format_version": 1, "pack_name": "A", "author": "U", "apps": ["music_widget"]},
                "music_widget/config.json": {"card_color": "#aaaaaa", "width": 500},
            },
        )
        pack_b = self._write_zip(
            "pack_b.latster",
            {
                "manifest.json": {"format_version": 1, "pack_name": "B", "author": "U", "apps": ["music_widget"]},
                "music_widget/config.json": {"card_color": "#bbbbbb", "width": 600},
            },
        )

        res_a = import_latster_pack(pack_a, app_name=self.app_name)
        self.assertTrue(os.path.isfile(res_a["backup_path"]))
        self.assertEqual(load_config(self.app_name)["card_color"], "#aaaaaa")

        res_b = import_latster_pack(pack_b, app_name=self.app_name)
        self.assertTrue(os.path.isfile(res_b["backup_path"]))
        self.assertEqual(len(list_config_backups(self.app_name)), 2)
        self.assertEqual(load_config(self.app_name)["card_color"], "#bbbbbb")

        reverted_1 = revert_last_pack(app_name=self.app_name)
        self.assertEqual(reverted_1["card_color"], "#aaaaaa")
        self.assertEqual(load_config(self.app_name)["width"], 500)
        self.assertEqual(reverted_1["hotkey"], "<Control><Alt>z")

        reverted_2 = revert_last_pack(app_name=self.app_name)
        self.assertEqual(reverted_2["card_color"], "#101010")
        self.assertEqual(load_config(self.app_name)["width"], 430)
        self.assertEqual(reverted_2["hotkey"], "<Control><Alt>z")
        self.assertTrue(os.path.isfile(config_path(self.app_name)))

        with self.assertRaises(PackError):
            revert_last_pack(app_name=self.app_name)

    def test_export_rejects_empty_name_or_local_path(self):
        dest = os.path.join(self.tmp_dir, "bad.latster")
        with self.assertRaises(PackError):
            export_latster_pack(dest, DEFAULTS, pack_name="   ", author="Tester")
        with self.assertRaises(PackError):
            export_latster_pack(dest, {**DEFAULTS, "font_family": "/home/alice/font.ttf"}, pack_name="X", author="A")


if __name__ == "__main__":
    unittest.main()
