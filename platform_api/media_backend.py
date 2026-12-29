from abc import ABC, abstractmethod
import asyncio
import hashlib
import os
import subprocess
import threading
import time

from .paths import cache_dir as platform_cache_dir, is_linux, is_macos, is_windows


class MediaBackend(ABC):
    """Cross-platform interface for media playback inspection and control."""

    @abstractmethod
    def get_state(self, target_player="auto"):
        """Return a dict describing the active player state, or None if idle."""

    @abstractmethod
    def play_pause(self):
        """Toggle play/pause on the active player."""

    @abstractmethod
    def next(self):
        """Skip to the next track."""

    @abstractmethod
    def previous(self):
        """Return to the previous track."""

    @abstractmethod
    def seek(self, track_id, pos_us):
        """Seek to pos_us microseconds within track_id."""

    def set_volume(self, value, player_label=""):
        """Set playback volume in [0.0, 1.0]."""

    def set_shuffle(self, enabled):
        """Enable or disable shuffle playback."""

    def set_loop(self, status):
        """Set repeat mode ('None', 'Playlist', 'Track')."""

    def list_players(self):
        """Return available player identifiers."""
        return []


class NullMediaBackend(MediaBackend):
    """Safe no-op MediaBackend used on platforms without a native backend."""

    def __init__(self, _on_update=None):
        pass

    def get_state(self, target_player="auto"):
        return None

    def play_pause(self):
        pass

    def next(self):
        pass

    def previous(self):
        pass

    def seek(self, track_id, pos_us):
        pass

    def list_players(self):
        return []


class MprisMediaBackend(MediaBackend):
    """Linux MPRIS2 backend adapter wrapping latster_mpris.MprisClient."""

    def __init__(self, on_update=None, client=None):
        if client is None:
            from latster_mpris import MprisClient
            client = MprisClient(on_update or (lambda: None))
        self._client = client

    def get_state(self, target_player="auto"):
        return self._client.snapshot(target_player)

    def play_pause(self):
        self._client.play_pause()

    def next(self):
        self._client.next()

    def previous(self):
        self._client.previous()

    def seek(self, track_id, pos_us):
        self._client.set_position(track_id, pos_us)

    def set_volume(self, value, player_label=""):
        self._client.set_volume(value, player_label)

    def set_shuffle(self, enabled):
        self._client.set_shuffle(enabled)

    def set_loop(self, status):
        self._client.set_loop(status)

    def list_players(self):
        return self._client.list_players()


class WindowsMediaBackend(MediaBackend):
    """Windows SMTC backend via WinRT GlobalSystemMediaTransportControlsSessionManager."""

    def __init__(self, on_update=None):
        import winrt.windows.media.control as wmc
        from winrt.windows.media import MediaPlaybackAutoRepeatMode
        from winrt.windows.storage.streams import DataReader

        self._wmc = wmc
        self._repeat_enum = MediaPlaybackAutoRepeatMode
        self._DataReader = DataReader
        self._on_update = on_update or (lambda: None)
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()
        self._manager = None
        self._active_session = None
        self._art_cache_dir = os.path.join(platform_cache_dir("latster-music-widget", "win32"), "winrt_art")
        os.makedirs(self._art_cache_dir, exist_ok=True)
        self._art_cache = {}
        self._run(self._init_manager(), timeout=3.0)

    def _run_loop(self):
        asyncio.set_event_loop(self._loop)
        self._loop.run_forever()

    def _run(self, coro, timeout=2.0):
        fut = asyncio.run_coroutine_threadsafe(coro, self._loop)
        return fut.result(timeout=timeout)

    def _fire(self, coro):
        asyncio.run_coroutine_threadsafe(coro, self._loop)

    async def _init_manager(self):
        self._manager = await self._wmc.GlobalSystemMediaTransportControlsSessionManager.request_async()
        try:
            self._manager.add_current_session_changed(lambda *_a: self._on_update())
            self._manager.add_sessions_changed(lambda *_a: self._on_update())
        except Exception:
            pass

    @staticmethod
    def _short_label(aumid):
        base = (aumid or "Media").split("!")[0]
        return re_clean_app(base)

    def _pick_session_sync(self, target_player="auto"):
        if self._manager is None:
            return None
        want = (target_player or "auto").strip().lower()
        sessions = list(self._manager.get_sessions() or [])
        if want != "auto":
            for sess in sessions:
                aumid = str(getattr(sess, "source_app_user_model_id", "") or "").lower()
                if want in aumid:
                    return sess
            return None
        cur = self._manager.get_current_session()
        if cur is not None:
            return cur
        return sessions[0] if sessions else None

    async def _read_thumbnail_uri(self, thumb_ref, track_key):
        if thumb_ref is None:
            return ""
        if track_key in self._art_cache and os.path.isfile(self._art_cache[track_key]):
            return "file:///" + self._art_cache[track_key].replace("\\", "/")
        try:
            stream = await thumb_ref.open_read_async()
            size = int(stream.size)
            if size <= 0 or size > 8 * 1024 * 1024:
                return ""
            reader = self._DataReader(stream.get_input_stream_at(0))
            loaded = await reader.load_async(size)
            raw = bytes(reader.read_buffer(loaded))
            digest = hashlib.sha256(raw).hexdigest()
            dest = os.path.join(self._art_cache_dir, f"{digest}.img")
            if not os.path.exists(dest):
                with open(dest, "wb") as f:
                    f.write(raw)
            self._art_cache[track_key] = dest
            return "file:///" + dest.replace("\\", "/")
        except Exception:
            return ""

    async def _snapshot_async(self, target_player="auto"):
        sess = self._pick_session_sync(target_player)
        self._active_session = sess
        if sess is None:
            return None

        props = await sess.try_get_media_properties_async()
        info = sess.get_playback_info()
        timeline = sess.get_timeline_properties()

        pb_enum = self._wmc.GlobalSystemMediaTransportControlsSessionPlaybackStatus
        status_val = info.playback_status if info else None
        status = (
            "Playing" if status_val == pb_enum.PLAYING else
            "Paused" if status_val == pb_enum.PAUSED else
            "Stopped"
        )

        title = str(getattr(props, "title", "") or "")
        artist = str(getattr(props, "artist", "") or getattr(props, "album_artist", "") or "")
        aumid = str(getattr(sess, "source_app_user_model_id", "") or "")
        track_key = f"{aumid}|{title}|{artist}"
        art_url = await self._read_thumbnail_uri(getattr(props, "thumbnail", None), track_key)

        def td_to_us(td):
            if td is None:
                return 0
            if hasattr(td, "total_seconds"):
                return max(0, int(td.total_seconds() * 1_000_000))
            dur = getattr(td, "duration", 0)
            return max(0, int(dur // 10))

        pos_us = td_to_us(getattr(timeline, "position", None))
        end_us = td_to_us(getattr(timeline, "end_time", None))
        start_us = td_to_us(getattr(timeline, "start_time", None))
        length_us = max(0, end_us - start_us)
        if status == "Playing" and timeline is not None:
            last_upd = getattr(timeline, "last_updated_time", None)
            if last_upd is not None and hasattr(last_upd, "timestamp"):
                elapsed = max(0.0, time.time() - last_upd.timestamp())
                if elapsed < 120.0:
                    pos_us = min(length_us, pos_us + int(elapsed * 1_000_000)) if length_us else pos_us

        shuffle = getattr(info, "is_shuffle_active", None)
        rep = getattr(info, "auto_repeat_mode", None)
        loop_str = (
            "Track" if rep == self._repeat_enum.TRACK else
            "Playlist" if rep == self._repeat_enum.LIST else
            "None"
        )

        return {
            "bus_name": aumid,
            "player_label": self._short_label(aumid),
            "status": status,
            "title": title,
            "artist": artist,
            "art_url": art_url,
            "pos_us": max(0, pos_us - start_us),
            "length_us": length_us,
            "volume": None,
            "shuffle": bool(shuffle) if shuffle is not None else None,
            "loop": loop_str,
            "track_id": track_key,
        }

    def get_state(self, target_player="auto"):
        try:
            return self._run(self._snapshot_async(target_player), timeout=1.5)
        except Exception:
            return None

    def play_pause(self):
        sess = self._active_session
        if sess is not None:
            self._fire(sess.try_toggle_play_pause_async())

    def next(self):
        sess = self._active_session
        if sess is not None:
            self._fire(sess.try_skip_next_async())

    def previous(self):
        sess = self._active_session
        if sess is not None:
            self._fire(sess.try_skip_previous_async())

    def seek(self, _track_id, pos_us):
        sess = self._active_session
        if sess is not None:
            self._fire(sess.try_change_playback_position_async(max(0, int(pos_us)) * 10))

    def set_shuffle(self, enabled):
        sess = self._active_session
        if sess is not None:
            self._fire(sess.try_change_shuffle_active_async(bool(enabled)))

    def set_loop(self, status):
        sess = self._active_session
        if sess is None:
            return
        mode = (
            self._repeat_enum.TRACK if status == "Track" else
            self._repeat_enum.LIST if status == "Playlist" else
            self._repeat_enum.NONE
        )
        self._fire(sess.try_change_auto_repeat_mode_async(mode))

    def list_players(self):
        if self._manager is None:
            return []
        try:
            return sorted({
                str(getattr(s, "source_app_user_model_id", "") or "")
                for s in (self._manager.get_sessions() or [])
                if getattr(s, "source_app_user_model_id", "")
            })
        except Exception:
            return []


class MacOSMediaBackend(MediaBackend):
    """Best-effort macOS AppleScript backend for Spotify and Apple Music."""

    _APPS = ("Spotify", "Music")

    def __init__(self, _on_update=None):
        self._active_app = None

    @staticmethod
    def _osascript(script):
        try:
            res = subprocess.run(
                ["osascript", "-e", script],
                capture_output=True, text=True, timeout=1.0,
            )
            return res.stdout.strip() if res.returncode == 0 else ""
        except Exception:
            return ""

    def list_players(self):
        found = []
        for app in self._APPS:
            out = self._osascript(f'application "{app}" is running')
            if out.lower() == "true":
                found.append(app)
        return found

    def get_state(self, target_player="auto"):
        running = self.list_players()
        if not running:
            self._active_app = None
            return None

        want = (target_player or "auto").strip().lower()
        candidates = [a for a in running if want == "auto" or want in a.lower()]
        for app in candidates:
            script = (
                f'tell application "{app}"\n'
                'set st to (player state as string)\n'
                'if st is "stopped" then return "stopped"\n'
                'set tname to name of current track\n'
                'set tartist to artist of current track\n'
                'set dur to duration of current track\n'
                'set pos to player position\n'
                'return st & "\\n" & tname & "\\n" & tartist & "\\n" & (dur as string) & "\\n" & (pos as string)\n'
                'end tell'
            )
            raw = self._osascript(script)
            if not raw or raw == "stopped":
                continue
            lines = raw.splitlines()
            if len(lines) < 5:
                continue
            st = lines[0].lower()
            status = "Playing" if "playing" in st else "Paused" if "paused" in st else "Stopped"
            try:
                dur_s = float(lines[3].replace(",", "."))
                length_us = int(dur_s * 1_000_000 if dur_s < 100_000 else dur_s * 1_000)
                pos_us = int(float(lines[4].replace(",", ".")) * 1_000_000)
            except ValueError:
                length_us, pos_us = 0, 0
            self._active_app = app
            return {
                "bus_name": app,
                "player_label": app,
                "status": status,
                "title": lines[1],
                "artist": lines[2],
                "art_url": "",
                "pos_us": max(0, pos_us),
                "length_us": max(0, length_us),
                "volume": None,
                "shuffle": None,
                "loop": "None",
                "track_id": f"{app}:{lines[1]}",
            }
        return None

    def _tell_async(self, body):
        app = self._active_app
        if not app:
            return
        threading.Thread(
            target=self._osascript,
            args=(f'tell application "{app}" to {body}',),
            daemon=True,
        ).start()

    def play_pause(self):
        self._tell_async("playpause")

    def next(self):
        self._tell_async("next track")

    def previous(self):
        self._tell_async("previous track")

    def seek(self, _track_id, pos_us):
        secs = max(0.0, pos_us / 1_000_000.0)
        self._tell_async(f"set player position to {secs:.2f}")


def re_clean_app(name):
    base = os.path.splitext(os.path.basename(name))[0]
    return base.split(".")[0] or "Media"


def create_media_backend(on_update=None, platform_name=None):
    """Instantiate the appropriate MediaBackend for the host operating system."""
    if is_linux(platform_name):
        try:
            return MprisMediaBackend(on_update=on_update)
        except Exception:
            return NullMediaBackend(on_update)
    if is_windows(platform_name):
        try:
            return WindowsMediaBackend(on_update=on_update)
        except Exception:
            return NullMediaBackend(on_update)
    if is_macos(platform_name):
        return MacOSMediaBackend(on_update)
    return NullMediaBackend(on_update)
