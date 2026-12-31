import hmac
import json
import os
import secrets
import socket
import threading

from .paths import lock_file

VALID_COMMANDS = ("toggle", "settings", "quit", "new", "reload")


def make_qt_dispatcher(callback):
    """Create a thread-safe Qt Signal dispatcher invoking callback(cmd) on the Qt main thread."""
    from PySide6.QtCore import QObject, Signal

    class _Bridge(QObject):
        command_received = Signal(str)

        def __init__(self):
            super().__init__()
            self.command_received.connect(callback)

    bridge = _Bridge()
    return bridge, bridge.command_received.emit


def _read_endpoint(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return None
        host = str(data.get("host") or "127.0.0.1")
        port = int(data["port"])
        token = str(data["token"])
        pid = int(data.get("pid") or 0)
        if not (1 <= port <= 65535) or not token:
            return None
        return {"host": host, "port": port, "token": token, "pid": pid}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _remove_if_matching(path, expected):
    cur = _read_endpoint(path)
    if cur is None or (cur["port"] == expected["port"] and cur["token"] == expected["token"]):
        try:
            os.remove(path)
        except OSError:
            pass


def send_command(command, app_name="latster-music-widget", timeout=1.0, endpoint_path=None):
    """Send an IPC command to a running instance; returns False if none is reachable."""
    if command not in VALID_COMMANDS:
        raise ValueError(f"Unsupported IPC command: {command!r}")
    path = endpoint_path or lock_file(app_name)
    ep = _read_endpoint(path)
    if not ep:
        return False

    try:
        with socket.create_connection((ep["host"], ep["port"]), timeout=timeout) as sock:
            sock.settimeout(timeout)
            msg = json.dumps({"token": ep["token"], "command": command}) + "\n"
            sock.sendall(msg.encode("utf-8"))
            resp = sock.recv(1024).decode("utf-8", errors="replace").strip()
        parsed = json.loads(resp) if resp else {}
        return bool(parsed.get("ok"))
    except (OSError, ValueError):
        _remove_if_matching(path, ep)
        return False


class SingleInstanceServer:
    """Cross-platform localhost TCP single-instance IPC server with zero GLib dependency."""

    def __init__(self, app_name="latster-music-widget", on_command=None, dispatcher=None, endpoint_path=None):
        self.app_name = app_name
        self._on_command = on_command
        self._dispatcher = dispatcher
        self.endpoint_path = endpoint_path or lock_file(app_name)
        self._sock = None
        self._port = 0
        self._token = secrets.token_hex(16)
        self._stop_event = threading.Event()
        self._thread = None

    def start(self):
        if self._sock is not None:
            return True
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(("127.0.0.1", 0))
        sock.listen(8)
        sock.settimeout(0.5)
        self._sock = sock
        self._port = sock.getsockname()[1]
        self._stop_event.clear()

        parent = os.path.dirname(os.path.abspath(self.endpoint_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        tmp = f"{self.endpoint_path}.{os.getpid()}.tmp"
        payload = {
            "pid": os.getpid(),
            "host": "127.0.0.1",
            "port": self._port,
            "token": self._token,
        }
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(payload, f)
                f.write("\n")
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
            os.replace(tmp, self.endpoint_path)
        except Exception:
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except OSError:
                pass
            raise

        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()
        return True

    def _serve(self):
        while not self._stop_event.is_set() and self._sock is not None:
            try:
                conn, _addr = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            self._handle_client(conn)

    def _handle_client(self, conn):
        try:
            with conn:
                conn.settimeout(1.0)
                buf = b""
                while b"\n" not in buf and len(buf) < 4096:
                    chunk = conn.recv(4096 - len(buf))
                    if not chunk:
                        break
                    buf += chunk
                req = json.loads(buf.decode("utf-8").strip())
                token = str(req.get("token") or "")
                cmd = str(req.get("command") or "")
                if not hmac.compare_digest(token, self._token) or cmd not in VALID_COMMANDS:
                    conn.sendall(b'{"ok":false}\n')
                    return
                if self._dispatcher is not None:
                    self._dispatcher(cmd)
                elif self._on_command is not None:
                    self._on_command(cmd)
                conn.sendall(b'{"ok":true}\n')
        except (OSError, ValueError, TypeError):
            return

    def stop(self):
        self._stop_event.set()
        sock = self._sock
        self._sock = None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        if self._port:
            _remove_if_matching(self.endpoint_path, {"port": self._port, "token": self._token})
            self._port = 0
