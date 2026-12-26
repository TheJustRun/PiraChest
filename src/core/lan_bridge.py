from __future__ import annotations

import hashlib
import json
import logging
import os
import secrets
import socket
import threading
import time
from contextlib import suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Optional
from urllib.parse import unquote, urlsplit

from src.core.config import APP_NAME, VERSION_LABEL, paths, settings

logger = logging.getLogger(__name__)

DEFAULT_PORT = 47321
DISCOVERY_PORT = 47322
DISCOVERY_PAYLOAD = b"PIRACHEST_DISCOVER"
_MAX_BODY = 512 * 1024

_KIND_LABELS = {
    "minerva": "Minerva ROM",
    "repacks": "PC Game",
    "music": "Music",
    "youtube": "YouTube",
    "anime": "Anime",
    "tv": "TV",
    "direct": "Download",
    "books": "Books",
    "manga": "Manga",
    "tbhb": "TBHB",
}
_ACTIONS = {
    "pause": lambda m, i: m.pause(i),
    "resume": lambda m, i: m.resume(i),
    "retry": lambda m, i: m.retry(i),
    "cancel": lambda m, i: m.cancel(i),
    "remove": lambda m, i: m.remove(i),
}


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class _LinkState:
    def __init__(self, config_dir: str, version: str):
        self.path = os.path.join(config_dir, "pirachest_phone_link.json")
        self.lock = threading.RLock()
        self.desktop_id = secrets.token_hex(8)
        self.name = f"{APP_NAME} ({socket.gethostname()})" if socket.gethostname() else APP_NAME
        self.version = version
        self.code = self._new_code()
        self.pairings = 0
        self._bad_codes = 0
        self.devices: dict[str, dict[str, Any]] = {}
        self._load()

    @staticmethod
    def _new_code() -> str:
        return secrets.token_hex(3).upper()

    def _load(self) -> None:
        try:
            with open(self.path, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        with self.lock:
            stored_id = data.get("id")
            if isinstance(stored_id, str) and stored_id:
                self.desktop_id = stored_id
            devices = data.get("devices")
            if isinstance(devices, dict):
                self.devices = {
                    str(k): v for k, v in devices.items()
                    if isinstance(v, dict) and isinstance(v.get("hash"), str)
                }

    def _save(self) -> None:
        with self.lock:
            payload = {"id": self.desktop_id, "devices": self.devices}
            try:
                os.makedirs(os.path.dirname(self.path), exist_ok=True)
                tmp = self.path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as fh:
                    json.dump(payload, fh, indent=2)
                os.replace(tmp, self.path)
            except OSError:
                logger.exception("Failed to persist phone link pairings")

    def rotate_code(self) -> str:
        with self.lock:
            self.code = self._new_code()
            return self.code

    def current_code(self) -> str:
        with self.lock:
            return self.code

    def pair(self, code: str, device_id: str, device_name: str, version: str = "") -> Optional[str]:
        candidate = "".join(str(code or "").split()).upper()
        with self.lock:
            if not candidate or not secrets.compare_digest(candidate, self.code):
                self._bad_codes += 1
                if self._bad_codes >= 5:  # stop brute force of the 6-hex code
                    self._bad_codes, self.code = 0, self._new_code()
                return None
            self._bad_codes = 0
        token = secrets.token_urlsafe(24)
        key = device_id.strip()[:80] or secrets.token_hex(8)
        now = int(time.time())
        with self.lock:
            self.devices[key] = {
                "name": (device_name.strip() or "Android phone")[:64],
                "hash": _hash_token(token),
                "paired_at": now,
                "last_seen": now,
                "version": str(version or "").strip()[:40],
            }
            self.pairings += 1
        self._save()
        return token

    def valid(self, token: str) -> bool:
        if not token:
            return False
        digest = _hash_token(token)
        with self.lock:
            return any(secrets.compare_digest(str(entry.get("hash", "")), digest) for entry in self.devices.values())

    def touch(self, token: str, version: str = "") -> None:
        """Record the last time a paired device made a request (throttled saves)."""
        if not token:
            return
        digest = _hash_token(token)
        now = int(time.time())
        dirty = False
        with self.lock:
            for entry in self.devices.values():
                if not secrets.compare_digest(str(entry.get("hash", "")), digest):
                    continue
                last = int(entry.get("last_seen") or 0)
                ver = str(version or "").strip()[:40]
                if now - last >= 30:
                    entry["last_seen"] = now
                    dirty = True
                if ver and entry.get("version") != ver:
                    entry["version"] = ver
                    dirty = True
                break
        if dirty:
            self._save()

    def list_devices(self) -> list[dict[str, Any]]:
        now = int(time.time())
        with self.lock:
            out = []
            for did, entry in self.devices.items():
                seen = int(entry.get("last_seen") or entry.get("paired_at") or 0)
                out.append({
                    "id": did,
                    "name": str(entry.get("name") or "Device"),
                    "paired_at": int(entry.get("paired_at") or 0),
                    "last_seen": seen,
                    "version": str(entry.get("version") or ""),
                    "online": bool(seen and now - seen <= 90),
                })
            return out

    def revoke(self, device_id: str) -> bool:
        with self.lock:
            if self.devices.pop(device_id, None) is None:
                return False
        self._save()
        return True


    def forget_all(self) -> None:
        with self.lock:
            self.devices.clear()
        self._save()


def local_addresses() -> list[str]:
    found: list[str] = []
    with suppress(OSError):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.connect(("8.8.8.8", 80))
            ip = sock.getsockname()[0]
            if ip and not ip.startswith("127."):
                found.append(ip)
        finally:
            sock.close()
    with suppress(OSError):
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip not in found and not ip.startswith("127."):
                found.append(ip)
    return found


class LanBridge:
    def __init__(
        self,
        manager: Any,
        dispatch: Optional[Callable[..., Any]] = None,
        get_theme: Optional[Callable[[], dict[str, Any]]] = None,
        set_theme: Optional[Callable[[Optional[str], Optional[str]], bool]] = None,
        notify: Optional[Callable[[str, str], None]] = None,
        host: str = "0.0.0.0",
        port: int = DEFAULT_PORT,
        discovery_port: int = DISCOVERY_PORT,
        config_dir: Optional[str] = None,
    ):
        self.manager = manager
        self.dispatch = dispatch
        self.get_theme = get_theme
        self.set_theme = set_theme
        self.notify = notify
        self.host = host
        self.port = int(port)
        self.discovery_port = int(discovery_port)
        self.state = _LinkState(config_dir or paths.config_dir, VERSION_LABEL)
        self._stop = threading.Event()
        self._server: Optional[ThreadingHTTPServer] = None
        self._threads: list[threading.Thread] = []
        self.running = False

    def _call(self, fn: Callable[[], Any], wait: bool = True, timeout: float = 6.0) -> Any:
        if self.dispatch is None:
            return fn()
        return self.dispatch(fn, wait, timeout)

    @staticmethod
    def _item_dict(item: Any) -> dict[str, Any]:
        category = str(getattr(item, "category", "") or "")
        state = getattr(item, "state", "")
        return {
            "id": item.id,
            "title": item.game_name or item.file_name or "Download",
            "source": item.source or "",
            "kind": _KIND_LABELS.get(category, category.replace("_", " ").title() or "Download"),
            "category": category,
            "file_name": getattr(item, "file_name", "") or "",
            "download_path": getattr(item, "download_path", "") or "",
            "state": state.value if hasattr(state, "value") else str(state),
            "progress": round(float(item.progress or 0.0), 2),
            "total_bytes": int(item.total_bytes or 0),
            "downloaded_bytes": int(item.downloaded_bytes or 0),
            "speed_down_kbps": round(float(item.speed_down_kbps or 0.0), 1),
            "speed_up_kbps": round(float(item.speed_up_kbps or 0.0), 1),
            "eta_secs": int(getattr(item, "eta", -1) if getattr(item, "eta", -1) is not None else -1),
            "peers": int(getattr(item, "peers", 0) or 0),
            "seeds": int(getattr(item, "seeds", 0) or 0),
            "detail": item.error or item.note or "",
        }

    def _enqueue(self, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        title = str(body.get("title") or "").strip()[:200] or "Download"
        source = str(body.get("source") or "").strip()[:80]
        category = str(body.get("category") or "").strip().lower()[:40]
        url = str(body.get("url") or "").strip()
        torrent_file = str(body.get("torrent_file") or "").strip()
        console = str(body.get("console") or "").strip()[:80]
        file_name = str(body.get("file_name") or "").strip()[:200]
        checksum = str(body.get("checksum") or "").strip()[:200]
        save_dir = str(body.get("save_dir") or "").strip()
        try:
            file_id = int(body.get("file_id") or 1)
        except (TypeError, ValueError):
            file_id = 1
        file_ids: list[int] = []
        for raw in body.get("file_ids") or ():
            try:
                value = int(raw)
            except (TypeError, ValueError):
                continue
            if value > 0 and value not in file_ids:
                file_ids.append(value)
        file_ids.sort()

        def run() -> Optional[str]:
            if torrent_file:
                magnet = torrent_file.lower().startswith("magnet:")
                return self.manager.add(
                    torrent_file, file_id, title, console,
                    source=source or ("Magnet" if magnet else "Torrent"),
                    file_ids=file_ids or None,
                    category=category or ("minerva" if not magnet and "minerva" in source.lower() else "repacks"),
                    save_dir=save_dir,
                )
            if url:
                return self.manager.add_http(
                    url, title=title, file_name=file_name, source=source or "Direct",
                    category=category or "direct", checksum=checksum, save_dir=save_dir,
                )
            return None

        try:
            item_id = self._call(run)
        except Exception as exc:
            logger.exception("Phone download request failed")
            return 400, {"ok": False, "error": str(exc)}
        if not item_id:
            return 400, {"ok": False, "error": "Nothing to download"}
        if self.notify is not None:
            with suppress(Exception):
                self._call(lambda: self.notify(f"Phone download: {title}", "Added to PiraChest downloads"), wait=False, timeout=0.5)
        return 200, {"ok": True, "id": item_id}

    def _bulk(self, action: str) -> tuple[int, dict[str, Any]]:
        if action == "pause_all":
            def run() -> None:
                self.manager.pause_all()
        elif action == "resume_all":
            def run() -> None:
                self.manager.resume_all()
        elif action == "retry_failed":
            def run() -> None:
                for item in list(self.manager.items_in_order()):
                    state = getattr(item, "state", "")
                    value = str(state.value if hasattr(state, "value") else state).lower()
                    if value in ("error", "cancelled"):
                        self.manager.retry(item.id)
        else:
            return 400, {"ok": False, "error": "Unknown bulk action"}
        try:
            self._call(run)
        except Exception as exc:
            logger.exception("Phone bulk download control failed")
            return 400, {"ok": False, "error": str(exc)}
        return 200, {"ok": True}

    def _control(self, item_id: str, action: str) -> tuple[int, dict[str, Any]]:
        fn = _ACTIONS.get(action.lower())
        if fn is None:
            return 400, {"ok": False, "error": "Unknown action"}

        def run() -> bool:
            if self.manager.get(item_id) is None:
                return False
            fn(self.manager, item_id)
            return True

        try:
            ok = bool(self._call(run))
        except Exception as exc:
            logger.exception("Phone download control failed")
            return 400, {"ok": False, "error": str(exc)}
        if not ok:
            return 404, {"ok": False, "error": "Download not found"}
        return 200, {"ok": True}

    def _theme_info(self) -> dict[str, Any]:
        data = self._call(self.get_theme) if self.get_theme is not None else {}
        return data if isinstance(data, dict) else {}

    def handle(self, method: str, parts: list[str], body: dict[str, Any], token: str) -> tuple[int, dict[str, Any]]:
        if parts == ["api", "ping"] and method == "GET":
            return 200, {"ok": True, "id": self.state.desktop_id, "name": self.state.name, "version": self.state.version}
        if parts == ["api", "pair"] and method == "POST":
            new_token = self.state.pair(
                str(body.get("code") or ""),
                str(body.get("device_id") or ""),
                str(body.get("device_name") or ""),
                str(body.get("app_version") or body.get("version") or ""),
            )
            if not new_token:
                return 403, {"ok": False, "error": "Invalid pairing code"}
            return 200, {
                "ok": True, "token": new_token, "id": self.state.desktop_id,
                "name": self.state.name, "version": self.state.version,
            }
        if not self.state.valid(token):
            return 401, {"ok": False, "error": "Unauthorized"}
        self.state.touch(token)
        if parts == ["api", "torrent-files"] and method == "POST":
            link = str(body.get("torrent_file") or body.get("url") or "").strip()
            if not link:
                return 400, {"ok": False, "error": "No torrent link"}
            category = str(body.get("category") or "repacks").strip().lower()[:40] or "repacks"
            box: dict[str, Any] = {}

            def work() -> None:
                try:
                    box["files"] = self.manager.fetch_file_list(link, timeout_secs=25.0, category=category)
                except Exception as exc:  # noqa: BLE001
                    box["error"] = str(exc) or "Could not read the torrent file list"

            worker = threading.Thread(target=work, name="pira-lan-files", daemon=True)
            worker.start()
            worker.join(30.0)
            if worker.is_alive():
                return 504, {"ok": False, "error": "Timed out fetching torrent metadata on desktop"}
            if "error" in box:
                return 400, {"ok": False, "error": box["error"]}
            files = [{"path": str(path), "size": int(size or 0)} for path, size in (box.get("files") or ())]
            return 200, {"ok": True, "files": files}
        if parts == ["api", "downloads"]:
            if method == "GET":
                items = self._call(lambda: [self._item_dict(i) for i in self.manager.items_in_order()]) or []
                summary: dict[str, Any] = {}
                try:
                    summary = self._call(lambda: self.manager.summary()) or {}
                except Exception:
                    summary = {}
                return 200, {"ok": True, "items": items, "summary": summary, "now": int(time.time())}
            if method == "POST":
                return self._enqueue(body)
        if len(parts) == 4 and parts[:3] == ["api", "downloads", "bulk"] and method == "POST":
            return self._bulk(parts[3].lower())
        if len(parts) == 4 and parts[:2] == ["api", "downloads"] and method == "POST":
            return self._control(parts[2], parts[3])
        if parts == ["api", "settings"] and method == "GET":
            info = self._theme_info()
            return 200, {
                "ok": True,
                "theme_preset": info.get("theme_preset"),
                "theme_mode": info.get("theme_mode"),
                "version": self.state.version,
            }
        if parts == ["api", "settings", "theme"] and method == "POST":
            if self.set_theme is None:
                return 503, {"ok": False, "error": "Theme sync unavailable"}
            preset = body.get("theme_preset") if "theme_preset" in body else None
            mode = body.get("theme_mode") if "theme_mode" in body else None
            if preset is not None:
                preset = str(preset).strip() or None
            if mode is not None:
                mode = str(mode).strip() or None
            if preset is None and mode is None:
                return 400, {"ok": False, "error": "Missing theme"}
            ok = bool(self._call(lambda: self.set_theme(preset, mode)))
            if not ok:
                return 400, {"ok": False, "error": "Unknown theme"}
            return 200, {"ok": True}
        if parts == ["api", "devices"] and method == "GET":
            return 200, {"ok": True, "devices": self.state.list_devices()}
        if len(parts) == 4 and parts[:2] == ["api", "devices"] and parts[3] == "revoke" and method == "POST":
            if not self.state.revoke(unquote(parts[2])):
                return 404, {"ok": False, "error": "Device not found"}
            return 200, {"ok": True}
        return 404, {"ok": False, "error": "Not found"}

    def _make_server(self) -> ThreadingHTTPServer:
        bridge = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            server_version = "PiraChestLink/1.0"
            timeout = 12

            def log_message(self, fmt: str, *args: Any) -> None:
                pass

            def _read_json(self) -> dict[str, Any]:
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    length = 0
                if length <= 0:
                    return {}
                if length > _MAX_BODY:
                    raise ValueError("body too large")
                raw = self.rfile.read(length)
                if not raw.strip():
                    return {}
                data = json.loads(raw.decode("utf-8"))
                if not isinstance(data, dict):
                    raise ValueError("body must be an object")
                return data

            def _send(self, status: int, payload: dict[str, Any]) -> None:
                body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "close")
                self.end_headers()
                with suppress(OSError):
                    self.wfile.write(body)
                self.close_connection = True

            def _dispatch(self, method: str) -> None:
                path = ""
                try:
                    path = urlsplit(self.path).path.rstrip("/") or "/"
                    parts = [unquote(p) for p in path.split("/") if p]
                    body = self._read_json() if method == "POST" else {}
                except (ValueError, OSError, UnicodeDecodeError):
                    self._send(400, {"ok": False, "error": "Invalid request"})
                    return
                try:
                    status, payload = bridge.handle(method, parts, body, self.headers.get("X-Pira-Token", ""))
                except Exception:
                    logger.exception("Phone link request failed: %s %s", method, path)
                    status, payload = 500, {"ok": False, "error": "Internal error"}
                self._send(status, payload)

            def do_GET(self) -> None:
                self._dispatch("GET")

            def do_POST(self) -> None:
                self._dispatch("POST")

        class Server(ThreadingHTTPServer):
            allow_reuse_address = os.name != "nt"
            daemon_threads = True
            request_queue_size = 32

        return Server((self.host, self.port), Handler)

    def _discovery_loop(self) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            with suppress(OSError):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            sock.bind(("", self.discovery_port))
            sock.settimeout(0.5)
        except OSError as exc:
            logger.warning("Phone link discovery unavailable on port %s: %s", self.discovery_port, exc)
            with suppress(OSError):
                sock.close()
            return
        reply = json.dumps(
            {"name": self.state.name, "port": self.port, "version": self.state.version},
            separators=(",", ":"),
        ).encode("utf-8")
        with sock:
            while not self._stop.is_set():
                try:
                    data, addr = sock.recvfrom(512)
                except socket.timeout:
                    continue
                except OSError:
                    if self._stop.is_set():
                        break
                    time.sleep(0.1)
                    continue
                if data.strip() == DISCOVERY_PAYLOAD:
                    with suppress(OSError):
                        sock.sendto(reply, addr)

    def start(self) -> bool:
        if not settings.phone_link_enabled:
            return False
        if self.running:
            return True
        try:
            self._server = self._make_server()
        except OSError as exc:
            logger.warning("Phone link server could not bind to port %s: %s", self.port, exc)
            self._server = None
            return False
        self._stop.clear()
        server_thread = threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.2}, name="pira-lan-server", daemon=True)
        discovery_thread = threading.Thread(target=self._discovery_loop, name="pira-lan-discovery", daemon=True)
        self._threads = [server_thread, discovery_thread]
        server_thread.start()
        discovery_thread.start()
        self.running = True
        logger.info("Phone link server listening on port %s", self.port)
        return True

    def shutdown(self) -> None:
        if not self.running and self._server is None:
            self._stop.set()
            return
        self._stop.set()
        server, self._server = self._server, None
        if server is not None:
            with suppress(Exception):
                server.shutdown()
            with suppress(Exception):
                server.server_close()
        for thread in self._threads:
            if thread is not threading.current_thread():
                with suppress(Exception):
                    thread.join(timeout=1.5)
        self._threads = []
        self.running = False
