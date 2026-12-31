import json
import re
import shutil
import subprocess
import threading
import time

MPRIS_PREFIX = "org.mpris.MediaPlayer2."
PLAYER_IFACE = "org.mpris.MediaPlayer2.Player"
PROPS_IFACE = "org.freedesktop.DBus.Properties"
MPRIS_PATH = "/org/mpris/MediaPlayer2"

_PCT_RE = re.compile(r"(\d+)%")


def _norm(text):
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def _parse_pactl_vol(vol_dict):
    vals = []
    if isinstance(vol_dict, dict):
        for ch in vol_dict.values():
            if isinstance(ch, dict):
                m = _PCT_RE.search(str(ch.get("value_percent", "")))
                if m:
                    vals.append(int(m.group(1)) / 100.0)
    return (sum(vals) / len(vals)) if vals else None


_PLAYER_ALIASES = {
    "chromium": ("chromium", "googlechrome", "chrome", "brave", "vivaldi"),
    "chrome": ("googlechrome", "chrome", "chromium"),
}


def _find_sink_inputs(player_label):
    if not shutil.which("pactl"):
        return [], None
    try:
        out = subprocess.run(
            ["pactl", "-f", "json", "list", "sink-inputs"],
            capture_output=True, text=True, timeout=1.0,
        )
        if out.returncode != 0 or not out.stdout.strip():
            return [], None
        items = json.loads(out.stdout)
    except Exception:
        return [], None

    needle = _norm(player_label)
    needles = _PLAYER_ALIASES.get(needle, (needle,) if needle else ())
    exact, fallback = [], []
    for item in items:
        idx = item.get("index")
        if idx is None:
            continue
        props = item.get("properties") or {}
        vol = _parse_pactl_vol(item.get("volume"))
        fields = [
            str(props.get("application.name") or ""),
            str(props.get("application.process.binary") or ""),
            str(props.get("node.name") or ""),
            str(props.get("media.name") or ""),
        ]
        norm_fields = [_norm(f) for f in fields if f]
        if needles and any(
            n in nf or (len(nf) >= 3 and nf in n)
            for n in needles
            for nf in norm_fields
        ):
            exact.append((idx, vol))
        elif needle and ("youtube" in needle or "music" in needle):
            if any(("peardesktop" in nf or "electron" in nf or "youtubemusic" in nf) for nf in norm_fields):
                fallback.append((idx, vol))

    chosen = exact or fallback
    if not chosen:
        return [], None
    vols = [v for _, v in chosen if v is not None]
    return [idx for idx, _ in chosen], (vols[0] if vols else None)


def _get_audio_volume(player_label):
    ids, vol = _find_sink_inputs(player_label)
    if ids and vol is not None:
        return max(0.0, min(1.0, vol))
    if shutil.which("pactl"):
        try:
            out = subprocess.run(
                ["pactl", "get-sink-volume", "@DEFAULT_SINK@"],
                capture_output=True, text=True, timeout=1.0,
            )
            if out.returncode == 0:
                pcts = [int(x) for x in _PCT_RE.findall(out.stdout)]
                if pcts:
                    return max(0.0, min(1.0, (sum(pcts) / len(pcts)) / 100.0))
        except Exception:
            pass
    if shutil.which("wpctl"):
        try:
            out = subprocess.run(
                ["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"],
                capture_output=True, text=True, timeout=1.0,
            )
            m = re.search(r"Volume:\s*([\d.]+)", out.stdout or "")
            if m:
                return max(0.0, min(1.0, float(m.group(1))))
        except Exception:
            pass
    return None


def _set_audio_volume(player_label, value):
    value = max(0.0, min(1.0, float(value)))
    pct = f"{int(round(value * 100))}%"
    ids, _ = _find_sink_inputs(player_label)
    if ids and shutil.which("pactl"):
        for idx in ids:
            try:
                subprocess.run(
                    ["pactl", "set-sink-input-volume", str(idx), pct],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1.0,
                )
            except Exception:
                pass
        return
    if shutil.which("pactl"):
        try:
            subprocess.run(
                ["pactl", "set-sink-volume", "@DEFAULT_SINK@", pct],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1.0,
            )
            return
        except Exception:
            pass
    if shutil.which("wpctl"):
        try:
            subprocess.run(
                ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{value:.2f}"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1.0,
            )
        except Exception:
            pass


class MprisClient:
    def __init__(self, on_update):
        from gi.repository import Gio, GLib
        self._Gio = Gio
        self._GLib = GLib
        self._on_update = on_update
        self._lock = threading.Lock()
        self._bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self._active_bus_name = None
        self._mpris_vol_supported = {}
        self._initial_mpris_vol = {}
        self._latest_vol_target = {}
        self._vol_verify_timer = None
        self._stream_vol_cache = {}
        self._stream_vol_inflight = set()
        self._last_stream_poll = {}
        self._target_player = "auto"
        self._cached_snap = None
        self._cached_players = []
        self._closing = False
        self._poll_wake = threading.Event()
        self._watch_dbus()
        self._loop = GLib.MainLoop()
        threading.Thread(target=self._loop.run, daemon=True).start()
        self._poll_wake.set()
        threading.Thread(target=self._poll_loop, daemon=True).start()

    def close(self):
        self._closing = True
        self._poll_wake.set()
        with self._lock:
            if self._vol_verify_timer is not None:
                self._vol_verify_timer.cancel()
                self._vol_verify_timer = None
        try:
            if self._loop.is_running():
                self._GLib.idle_add(self._loop.quit)
        except Exception:
            pass

    def _poll_loop(self):
        while not self._closing:
            self._poll_wake.wait(timeout=0.45)
            if self._closing:
                break
            self._poll_wake.clear()
            with self._lock:
                target = self._target_player
            try:
                players = self._list_players_sync()
                snap = self._fetch_snapshot(target, players=players)
                with self._lock:
                    prev = self._cached_snap
                    self._cached_players = players
                    self._cached_snap = snap
                if snap != prev:
                    self._on_update()
            except Exception:
                pass

    def _watch_dbus(self):
        self._bus.signal_subscribe(
            "org.freedesktop.DBus",
            "org.freedesktop.DBus",
            "NameOwnerChanged",
            "/org/freedesktop/DBus",
            None,
            self._Gio.DBusSignalFlags.NONE,
            self._on_name_owner_changed,
        )
        self._bus.signal_subscribe(
            None,
            PROPS_IFACE,
            "PropertiesChanged",
            MPRIS_PATH,
            PLAYER_IFACE,
            self._Gio.DBusSignalFlags.NONE,
            self._on_props_changed,
        )

    def _on_name_owner_changed(self, _conn, _sender, _path, _iface, _sig, params):
        name = params.unpack()[0]
        if name.startswith(MPRIS_PREFIX):
            self._poll_wake.set()

    def _on_props_changed(self, _conn, _sender, _path, _iface, _sig, _params):
        self._poll_wake.set()

    def _list_players_sync(self):
        res = self._bus.call_sync(
            "org.freedesktop.DBus",
            "/org/freedesktop/DBus",
            "org.freedesktop.DBus",
            "ListNames",
            None,
            self._GLib.VariantType("(as)"),
            self._Gio.DBusCallFlags.NONE,
            1000,
            None,
        )
        names = [n for n in res.unpack()[0] if n.startswith(MPRIS_PREFIX)]
        return sorted(names)

    def list_players(self):
        with self._lock:
            cached = list(self._cached_players)
        if cached:
            return cached
        try:
            players = self._list_players_sync()
            with self._lock:
                self._cached_players = players
            return list(players)
        except Exception:
            return []

    def _get_all_props(self, bus_name):
        res = self._bus.call_sync(
            bus_name,
            MPRIS_PATH,
            PROPS_IFACE,
            "GetAll",
            self._GLib.Variant("(s)", (PLAYER_IFACE,)),
            self._GLib.VariantType("(a{sv})"),
            self._Gio.DBusCallFlags.NONE,
            800,
            None,
        )
        return res.unpack()[0]

    def _get_prop(self, bus_name, prop):
        res = self._bus.call_sync(
            bus_name,
            MPRIS_PATH,
            PROPS_IFACE,
            "Get",
            self._GLib.Variant("(ss)", (PLAYER_IFACE, prop)),
            self._GLib.VariantType("(v)"),
            self._Gio.DBusCallFlags.NONE,
            500,
            None,
        )
        return res.unpack()[0]

    def _pick_player(self, target, players=None):
        if players is None:
            players = self._list_players_sync()
        if not players:
            return None, None
        want = (target or "auto").strip().lower()
        if want != "auto":
            for bus_name in players:
                short = bus_name[len(MPRIS_PREFIX):].lower()
                if short == want or short.startswith(want + "."):
                    try:
                        return bus_name, self._get_all_props(bus_name)
                    except Exception:
                        return None, None
            return None, None

        best = (None, None)
        for bus_name in players:
            try:
                props = self._get_all_props(bus_name)
            except Exception:
                continue
            status = str(props.get("PlaybackStatus", ""))
            if status == "Playing":
                return bus_name, props
            if status == "Paused" and best[0] is None:
                best = (bus_name, props)
            elif best[0] is None:
                best = (bus_name, props)
        return best

    @staticmethod
    def _short_label(bus_name):
        short = bus_name[len(MPRIS_PREFIX):]
        return short.split(".")[0]

    def snapshot(self, target_player="auto"):
        with self._lock:
            changed = target_player != self._target_player
            self._target_player = target_player
            snap = self._cached_snap
        if changed:
            self._poll_wake.set()
        return snap

    def _fetch_snapshot(self, target_player="auto", players=None):
        bus_name, props = self._pick_player(target_player, players=players)
        with self._lock:
            self._active_bus_name = bus_name
        if not bus_name or props is None:
            return None

        meta = props.get("Metadata") or {}
        title = str(meta.get("xesam:title") or "")
        artist_raw = meta.get("xesam:artist") or []
        if isinstance(artist_raw, (list, tuple)):
            artist = ", ".join(str(a) for a in artist_raw if a)
        else:
            artist = str(artist_raw)
        art_url = str(meta.get("mpris:artUrl") or "")
        length_us = int(meta.get("mpris:length") or 0)
        try:
            pos_us = int(self._get_prop(bus_name, "Position"))
        except Exception:
            pos_us = int(props.get("Position") or 0)

        player_label = self._short_label(bus_name)
        vol = props.get("Volume")
        with self._lock:
            if vol is not None and bus_name not in self._initial_mpris_vol:
                self._initial_mpris_vol[bus_name] = float(vol)
            mpris_supported = self._mpris_vol_supported.get(bus_name)
            cached_vol = self._stream_vol_cache.get(
                player_label, float(vol) if vol is not None else None
            )
        if mpris_supported is False or vol is None:
            self._refresh_stream_vol_async(player_label)
            volume = cached_vol
        else:
            volume = float(vol)
        shuffle = props.get("Shuffle")
        loop_status = str(props.get("LoopStatus") or "")

        return {
            "bus_name": bus_name,
            "player_label": player_label,
            "status": str(props.get("PlaybackStatus") or "Stopped"),
            "title": title,
            "artist": artist,
            "art_url": art_url,
            "pos_us": pos_us,
            "length_us": length_us,
            "volume": volume,
            "shuffle": bool(shuffle) if shuffle is not None else None,
            "loop": loop_status,
            "track_id": str(meta.get("mpris:trackid") or ""),
        }

    def _refresh_stream_vol_async(self, player_label):
        now = time.monotonic()
        with self._lock:
            if player_label in self._stream_vol_inflight:
                return
            if now - self._last_stream_poll.get(player_label, 0.0) < 0.8:
                return
            self._stream_vol_inflight.add(player_label)

        def worker():
            vol = None
            try:
                vol = _get_audio_volume(player_label)
            finally:
                with self._lock:
                    self._stream_vol_inflight.discard(player_label)
                    self._last_stream_poll[player_label] = time.monotonic()
                    if vol is not None:
                        self._stream_vol_cache[player_label] = vol

        threading.Thread(target=worker, daemon=True).start()

    def _apply_stream_vol_async(self, player_label, value):
        with self._lock:
            self._stream_vol_cache[player_label] = value
            self._last_stream_poll[player_label] = time.monotonic()
        threading.Thread(
            target=_set_audio_volume, args=(player_label, value), daemon=True
        ).start()

    def _call_async(self, method, variant=None):
        with self._lock:
            bus_name = self._active_bus_name
        if not bus_name:
            return

        def worker():
            try:
                self._bus.call_sync(
                    bus_name,
                    MPRIS_PATH,
                    PLAYER_IFACE,
                    method,
                    variant,
                    None,
                    self._Gio.DBusCallFlags.NONE,
                    1500,
                    None,
                )
            except Exception:
                pass
            finally:
                self._poll_wake.set()

        threading.Thread(target=worker, daemon=True).start()

    def _set_prop_async(self, prop, value_variant):
        with self._lock:
            bus_name = self._active_bus_name
        if not bus_name:
            return

        def worker():
            try:
                self._bus.call_sync(
                    bus_name,
                    MPRIS_PATH,
                    PROPS_IFACE,
                    "Set",
                    self._GLib.Variant("(ssv)", (PLAYER_IFACE, prop, value_variant)),
                    None,
                    self._Gio.DBusCallFlags.NONE,
                    1500,
                    None,
                )
            except Exception:
                pass
            finally:
                self._poll_wake.set()

        threading.Thread(target=worker, daemon=True).start()

    def play_pause(self):
        self._call_async("PlayPause")

    def next(self):
        self._call_async("Next")

    def previous(self):
        self._call_async("Previous")

    def set_volume(self, value, player_label=""):
        value = max(0.0, min(1.0, float(value)))
        with self._lock:
            bus_name = self._active_bus_name
            supported = self._mpris_vol_supported.get(bus_name)
        label = player_label or (self._short_label(bus_name) if bus_name else "")
        if not bus_name or supported is False:
            self._apply_stream_vol_async(label, value)
            return

        with self._lock:
            self._latest_vol_target[bus_name] = value

        def worker():
            try:
                self._bus.call_sync(
                    bus_name,
                    MPRIS_PATH,
                    PROPS_IFACE,
                    "Set",
                    self._GLib.Variant("(ssv)", (PLAYER_IFACE, "Volume", self._GLib.Variant("d", value))),
                    None,
                    self._Gio.DBusCallFlags.NONE,
                    1500,
                    None,
                )
            except Exception:
                with self._lock:
                    self._mpris_vol_supported[bus_name] = False
                    target = self._latest_vol_target.get(bus_name, value)
                self._apply_stream_vol_async(label, target)
                return

            with self._lock:
                if self._mpris_vol_supported.get(bus_name) is None:
                    if self._vol_verify_timer is not None:
                        self._vol_verify_timer.cancel()
                    t = threading.Timer(0.25, self._verify_mpris_vol, args=(bus_name, label))
                    t.daemon = True
                    self._vol_verify_timer = t
                    t.start()

        threading.Thread(target=worker, daemon=True).start()

    def _verify_mpris_vol(self, bus_name, label):
        with self._lock:
            self._vol_verify_timer = None
            target = self._latest_vol_target.get(bus_name)
        if target is None:
            return
        try:
            actual = float(self._get_prop(bus_name, "Volume"))
        except Exception:
            actual = None
        if actual is None or abs(actual - target) > 0.04:
            with self._lock:
                self._mpris_vol_supported[bus_name] = False
            self._apply_stream_vol_async(label, target)
        else:
            with self._lock:
                init_v = self._initial_mpris_vol.get(bus_name)
                if init_v is None or abs(actual - init_v) > 0.04:
                    self._mpris_vol_supported[bus_name] = True

    def set_position(self, track_id, pos_us):
        path = track_id if (track_id and track_id.startswith("/")) else "/org/mpris/MediaPlayer2/TrackList/NoTrack"
        self._call_async("SetPosition", self._GLib.Variant("(ox)", (path, max(0, int(pos_us)))))

    def set_shuffle(self, enabled):
        self._set_prop_async("Shuffle", self._GLib.Variant("b", bool(enabled)))

    def set_loop(self, status):
        self._set_prop_async("LoopStatus", self._GLib.Variant("s", str(status)))
