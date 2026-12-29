from abc import ABC, abstractmethod

from .paths import is_linux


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


def create_media_backend(on_update=None, platform_name=None):
    """Instantiate the appropriate MediaBackend for the host operating system."""
    if is_linux(platform_name):
        try:
            return MprisMediaBackend(on_update=on_update)
        except Exception:
            return NullMediaBackend(on_update)
    return NullMediaBackend(on_update)
