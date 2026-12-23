import json
import re
import shutil
import subprocess
import threading
import time
import urllib.parse
import urllib.request

from gi.repository import Gio, GLib

MPRIS_PREFIX = "org.mpris.MediaPlayer2."
PLAYER_IFACE = "org.mpris.MediaPlayer2.Player"
PROPS_IFACE = "org.freedesktop.DBus.Properties"
MPRIS_PATH = "/org/mpris/MediaPlayer2"

_LRC_LINE = re.compile(r"\[(\d+):(\d+(?:\.\d+)?)\](.*)")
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
        if needle and any(needle in nf or nf in needle for nf in norm_fields):
            exact.append((idx, vol))
        elif needle and ("youtube" in needle or "music" in needle):
            if any("chromium" in nf or "electron" in nf for nf in norm_fields):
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


def parse_lrc(lrc_text):
    entries = []
    if not lrc_text:
        return entries
    for raw in lrc_text.splitlines():
        matches = list(_LRC_LINE.finditer(raw))
        if not matches:
            continue
        text = matches[-1].group(3).strip()
        if not text:
            continue
        for m in matches:
            mins = int(m.group(1))
            secs = float(m.group(2))
            entries.append((mins * 60.0 + secs, text))
    entries.sort(key=lambda x: x[0])
    return entries


def current_lyric_pair(entries, pos_sec):
    if not entries:
        return "", ""
    idx = -1
    for i, (t, _line) in enumerate(entries):
        if t <= pos_sec + 0.15:
            idx = i
        else:
            break
    if idx < 0:
        return "", entries[0][1]
    cur = entries[idx][1]
    nxt = entries[idx + 1][1] if idx + 1 < len(entries) else ""
    return cur, nxt


class LyricsCache:
    def __init__(self):
        self._cache = {}
        self._inflight = set()
        self._lock = threading.Lock()

    def get(self, title, artist, duration_sec, callback):
        key = (title.strip(), artist.strip())
        if not key[0]:
            return
        with self._lock:
            if key in self._cache:
                callback(key, self._cache[key])
                return
            if key in self._inflight:
                return
            self._inflight.add(key)

        def worker():
            entries = []
            try:
                params = {
                    "track_name": key[0],
                    "artist_name": key[1],
                }
                if duration_sec and duration_sec > 0:
                    params["duration"] = str(int(round(duration_sec)))
                url = "https://lrclib.net/api/get?" + urllib.parse.urlencode(params)
                req = urllib.request.Request(
                    url, headers={"User-Agent": "latster-music-widget/1.0"}
                )
                with urllib.request.urlopen(req, timeout=4) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                entries = parse_lrc(data.get("syncedLyrics") or "")
            except Exception:
                entries = []
            with self._lock:
                if len(self._cache) > 60:
                    self._cache.clear()
                self._cache[key] = entries
                self._inflight.discard(key)
            GLib.idle_add(callback, key, entries)

        threading.Thread(target=worker, daemon=True).start()


class MprisClient:
    def __init__(self, on_update):
        self._on_update = on_update
        self._bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self._active_bus_name = None
        self._subs = []
        self._mpris_vol_supported = {}
        self._initial_mpris_vol = {}
        self._latest_vol_target = {}
        self._vol_verify_timer = 0
        self._stream_vol_cache = {}
        self._stream_vol_inflight = set()
        self._last_stream_poll = {}
        self._watch_dbus()

    def _watch_dbus(self):
        self._bus.signal_subscribe(
            "org.freedesktop.DBus",
            "org.freedesktop.DBus",
            "NameOwnerChanged",
            "/org/freedesktop/DBus",
            None,
            Gio.DBusSignalFlags.NONE,
            self._on_name_owner_changed,
        )
        self._bus.signal_subscribe(
            None,
            PROPS_IFACE,
            "PropertiesChanged",
            MPRIS_PATH,
            PLAYER_IFACE,
            Gio.DBusSignalFlags.NONE,
            self._on_props_changed,
        )

    def _on_name_owner_changed(self, _conn, _sender, _path, _iface, _sig, params):
        name = params.unpack()[0]
        if name.startswith(MPRIS_PREFIX):
            self._on_update()

    def _on_props_changed(self, _conn, _sender, _path, _iface, _sig, _params):
        self._on_update()

    def list_players(self):
        res = self._bus.call_sync(
            "org.freedesktop.DBus",
            "/org/freedesktop/DBus",
            "org.freedesktop.DBus",
            "ListNames",
            None,
            GLib.VariantType("(as)"),
            Gio.DBusCallFlags.NONE,
            1000,
            None,
        )
        names = [n for n in res.unpack()[0] if n.startswith(MPRIS_PREFIX)]
        return sorted(names)

    def _get_all_props(self, bus_name):
        res = self._bus.call_sync(
            bus_name,
            MPRIS_PATH,
            PROPS_IFACE,
            "GetAll",
            GLib.Variant("(s)", (PLAYER_IFACE,)),
            GLib.VariantType("(a{sv})"),
            Gio.DBusCallFlags.NONE,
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
            GLib.Variant("(ss)", (PLAYER_IFACE, prop)),
            GLib.VariantType("(v)"),
            Gio.DBusCallFlags.NONE,
            500,
            None,
        )
        return res.unpack()[0]

    def _pick_player(self, target):
        players = self.list_players()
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
        bus_name, props = self._pick_player(target_player)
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
        album = str(meta.get("xesam:album") or "")
        art_url = str(meta.get("mpris:artUrl") or "")
        length_us = int(meta.get("mpris:length") or 0)
        try:
            pos_us = int(self._get_prop(bus_name, "Position"))
        except Exception:
            pos_us = int(props.get("Position") or 0)

        player_label = self._short_label(bus_name)
        vol = props.get("Volume")
        if vol is not None and bus_name not in self._initial_mpris_vol:
            self._initial_mpris_vol[bus_name] = float(vol)
        if self._mpris_vol_supported.get(bus_name) is False:
            self._refresh_stream_vol_async(player_label)
            volume = self._stream_vol_cache.get(
                player_label, float(vol) if vol is not None else None
            )
        else:
            volume = float(vol) if vol is not None else None
        shuffle = props.get("Shuffle")
        loop_status = str(props.get("LoopStatus") or "")

        return {
            "bus_name": bus_name,
            "player_label": player_label,
            "status": str(props.get("PlaybackStatus") or "Stopped"),
            "title": title,
            "artist": artist,
            "album": album,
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
        if player_label in self._stream_vol_inflight:
            return
        if now - self._last_stream_poll.get(player_label, 0.0) < 0.8:
            return
        self._stream_vol_inflight.add(player_label)

        def worker():
            vol = _get_audio_volume(player_label)

            def finish():
                self._stream_vol_inflight.discard(player_label)
                self._last_stream_poll[player_label] = time.monotonic()
                if vol is not None:
                    self._stream_vol_cache[player_label] = vol
                return False

            GLib.idle_add(finish)

        threading.Thread(target=worker, daemon=True).start()

    def _apply_stream_vol_async(self, player_label, value):
        self._stream_vol_cache[player_label] = value
        self._last_stream_poll[player_label] = time.monotonic()
        threading.Thread(
            target=_set_audio_volume, args=(player_label, value), daemon=True
        ).start()

    def _call_async(self, method, variant=None):
        bus_name = self._active_bus_name
        if not bus_name:
            return
        self._bus.call(
            bus_name,
            MPRIS_PATH,
            PLAYER_IFACE,
            method,
            variant,
            None,
            Gio.DBusCallFlags.NONE,
            1500,
            None,
            None,
        )

    def _set_prop_async(self, prop, value_variant):
        bus_name = self._active_bus_name
        if not bus_name:
            return
        self._bus.call(
            bus_name,
            MPRIS_PATH,
            PROPS_IFACE,
            "Set",
            GLib.Variant("(ssv)", (PLAYER_IFACE, prop, value_variant)),
            None,
            Gio.DBusCallFlags.NONE,
            1500,
            None,
            None,
        )

    def play_pause(self):
        self._call_async("PlayPause")

    def next(self):
        self._call_async("Next")

    def previous(self):
        self._call_async("Previous")

    def set_volume(self, value, player_label=""):
        value = max(0.0, min(1.0, float(value)))
        bus_name = self._active_bus_name
        label = player_label or (self._short_label(bus_name) if bus_name else "")
        if not bus_name or self._mpris_vol_supported.get(bus_name) is False:
            self._apply_stream_vol_async(label, value)
            return

        self._latest_vol_target[bus_name] = value

        def on_set_done(conn, res):
            try:
                conn.call_finish(res)
            except Exception:
                self._mpris_vol_supported[bus_name] = False
                self._apply_stream_vol_async(label, self._latest_vol_target.get(bus_name, value))
                return
            if self._mpris_vol_supported.get(bus_name) is None:
                if self._vol_verify_timer:
                    GLib.source_remove(self._vol_verify_timer)
                self._vol_verify_timer = GLib.timeout_add(
                    250, self._verify_mpris_vol, bus_name, label
                )

        self._bus.call(
            bus_name,
            MPRIS_PATH,
            PROPS_IFACE,
            "Set",
            GLib.Variant("(ssv)", (PLAYER_IFACE, "Volume", GLib.Variant("d", value))),
            None,
            Gio.DBusCallFlags.NONE,
            1500,
            None,
            on_set_done,
        )

    def _verify_mpris_vol(self, bus_name, label):
        self._vol_verify_timer = 0
        target = self._latest_vol_target.get(bus_name)
        if target is None:
            return False
        try:
            actual = float(self._get_prop(bus_name, "Volume"))
        except Exception:
            actual = None
        if actual is None or abs(actual - target) > 0.04:
            self._mpris_vol_supported[bus_name] = False
            self._apply_stream_vol_async(label, target)
        else:
            init_v = self._initial_mpris_vol.get(bus_name)
            if init_v is None or abs(actual - init_v) > 0.04:
                self._mpris_vol_supported[bus_name] = True
        return False

    def set_position(self, track_id, pos_us):
        path = track_id if (track_id and track_id.startswith("/")) else "/org/mpris/MediaPlayer2/TrackList/NoTrack"
        self._call_async("SetPosition", GLib.Variant("(ox)", (path, max(0, int(pos_us)))))

    def set_shuffle(self, enabled):
        self._set_prop_async("Shuffle", GLib.Variant("b", bool(enabled)))

    def set_loop(self, status):
        self._set_prop_async("LoopStatus", GLib.Variant("s", str(status)))
