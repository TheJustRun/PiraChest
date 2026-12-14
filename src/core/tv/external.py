from __future__ import annotations

import asyncio
import atexit
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from typing import Any, Optional

from .. import net
from ..config import paths, settings
from .streams import StreamSource, quality_of

logger = logging.getLogger(__name__)

def _tr(key: str, **kw) -> str:
    from src.core.translations import tr
    return tr(key, **kw)


_TIMEOUT_FLOOR = 8
_ROOT = os.path.join(paths.app_data_dir, "vyla")
_SDK_DIR = os.path.join(_ROOT, "vyla-sdk")
_VYLA_BRIDGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "node", "vyla_bridge.mjs")
_LEGACY_DIRS = (
    os.path.join(paths.app_data_dir, "integrations"),
    os.path.join(paths.app_data_dir, "runtime", "node"),
    os.path.join(paths.app_data_dir, "cache", "npm"),
)

_provision_lock = threading.Lock()
_provision_thread: Optional[threading.Thread] = None
_provision_error = ""
_startup_started = False

_cache: dict[str, tuple[float, Any]] = {}
_cache_lock = threading.Lock()

_bridges: dict[str, "_Bridge"] = {}
_bridges_lock = threading.Lock()


def _creationflags() -> int:
    return 0x08000000 if os.name == "nt" else 0


def find_node() -> Optional[str]:
    name = "node.exe" if sys.platform == "win32" else "node"
    path = os.path.join(_ROOT, f"node-{net.NODE_VERSION}", name)
    return path if os.path.isfile(path) else None


def vyla_sdk_version() -> str:
    return net.installed_version(net.Path(_SDK_DIR))


def _ready() -> bool:
    return bool(find_node() and vyla_sdk_version())


def runtime_status() -> dict:
    node = find_node()
    return {
        "node": bool(node),
        "node_path": node or "",
        "deps": bool(vyla_sdk_version()),
        "ready": _ready(),
        "provisioning": bool(_provision_thread and _provision_thread.is_alive()),
        "error": _provision_error,
    }


def shutdown_external() -> None:
    with _bridges_lock:
        bridges = list(_bridges.values())
        _bridges.clear()
    for bridge in bridges:
        try:
            bridge.stop()
        except Exception:
            logger.debug("Could not stop Vyla bridge", exc_info=True)


def update_vyla_sdk(only_if_newer: bool = False) -> str:
    current = vyla_sdk_version()
    if only_if_newer and current and not net.check_vyla(_ROOT):
        net.ensure_node(_ROOT)
        return current
    version = net.install_vyla(_ROOT)
    if version != current:
        shutdown_external()
        with _cache_lock:
            _cache.clear()
    return version


def _provision_worker() -> None:
    global _provision_error
    try:
        if vyla_sdk_version():
            net.ensure_node(_ROOT)
        else:
            update_vyla_sdk()
        _provision_error = ""
    except Exception as exc:
        _provision_error = str(exc) or type(exc).__name__
        logger.warning("Vyla setup failed: %s", _provision_error)


def ensure_runtime(wait: bool = False, force: bool = False) -> bool:
    global _provision_thread
    if _ready() and not force:
        return True
    with _provision_lock:
        if not (_provision_thread and _provision_thread.is_alive()):
            _provision_thread = threading.Thread(target=_provision_worker, daemon=True, name="vyla-setup")
            _provision_thread.start()
        thread = _provision_thread
    if wait:
        thread.join(180)
    return _ready()


def _startup_worker() -> None:
    for path in _LEGACY_DIRS:
        shutil.rmtree(path, ignore_errors=True)


def start_background_setup() -> None:
    global _startup_started
    with _provision_lock:
        if _startup_started:
            return
        _startup_started = True
    threading.Thread(target=_startup_worker, daemon=True, name="vyla-cleanup").start()


def _ensure_ready_for_request() -> None:
    if _ready():
        return
    allowed = vyla_sdk_version() or getattr(settings, "tv_vyla_auto_update", False)
    if not (allowed and getattr(settings, "tv_external_auto_setup", True)):
        raise _BridgeUnavailable(_tr("vyla.err.not_installed"))
    if not ensure_runtime(wait=True):
        raise _BridgeUnavailable(_provision_error or _tr("vyla.err.preparing"))


def _network_env() -> dict:
    net.guard()
    proxy = net.proxy_url()
    if net.source_ip() or (proxy and not proxy.startswith("http://")):
        raise _BridgeUnavailable(_tr("vyla.err.no_socks"))
    if not proxy:
        return {}
    return {"NODE_USE_ENV_PROXY": "1", "HTTP_PROXY": proxy, "HTTPS_PROXY": proxy}


atexit.register(shutdown_external)


class _BridgeError(RuntimeError):
    pass


class _BridgeUnavailable(_BridgeError):
    pass


class _Bridge:
    _IDLE_STOP_SECONDS = 180

    def __init__(self, script: str, name: str) -> None:
        self.script = script
        self.name = name
        self._proc: Optional[subprocess.Popen] = None
        self._pending: dict[str, dict] = {}
        self._pending_lock = threading.Lock()
        self._write_lock = threading.RLock()
        self._idle_lock = threading.Lock()
        self._idle_timer: Optional[threading.Timer] = None
        self._seq = 0
        self._network: dict = {}

    def _start(self, network: dict) -> None:
        _ensure_ready_for_request()
        argv, env = net.node_command(find_node(), _VYLA_BRIDGE, _SDK_DIR)
        for name in ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY"):
            env.pop(name, None)
        env.update(network)
        env["NODE_NO_WARNINGS"] = "1"
        proc = subprocess.Popen(
            argv,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
            cwd=_ROOT, env=env, creationflags=_creationflags(),
        )
        self._network = network
        self._proc = proc
        threading.Thread(target=self._read_stdout, args=(proc,), daemon=True,
                         name=f"{self.name}-stdout").start()
        threading.Thread(target=self._read_stderr, args=(proc,), daemon=True,
                         name=f"{self.name}-stderr").start()

    def _read_stdout(self, proc: subprocess.Popen) -> None:
        try:
            for line in proc.stdout or []:
                text = line.strip()
                if not text:
                    continue
                try:
                    message = json.loads(text)
                except ValueError:
                    logger.debug("%s bridge output: %s", self.name, text[:300])
                    continue
                request_id = str(message.get("id") or "")
                with self._pending_lock:
                    waiter = self._pending.pop(request_id, None)
                if waiter is not None:
                    waiter["message"] = message
                    waiter["event"].set()
        finally:
            self._fail_all(_tr("vyla.err.bridge_exited", name=self.name), proc)
            if self._proc is proc:
                self._proc = None

    def _read_stderr(self, proc: subprocess.Popen) -> None:
        try:
            for line in proc.stderr or []:
                text = line.strip()
                if text:
                    logger.debug("%s bridge: %s", self.name, text[:500])
        except (OSError, ValueError):
            pass

    def _fail_all(self, reason: str, proc: Optional[subprocess.Popen] = None) -> None:
        with self._pending_lock:
            if proc is None:
                waiters = list(self._pending.values())
                self._pending.clear()
            else:
                ids = [rid for rid, waiter in self._pending.items() if waiter.get("proc") is proc]
                waiters = [self._pending.pop(rid) for rid in ids]
        for waiter in waiters:
            waiter["error"] = reason
            waiter["event"].set()

    def request(self, method: str, params: Optional[dict] = None, timeout: Optional[float] = None) -> Any:
        timeout = max(_TIMEOUT_FLOOR, float(timeout or getattr(settings, "tv_external_timeout", 30)))
        with self._write_lock:
            try:
                network = _network_env()
            except Exception:
                self.stop()
                raise
            if network != self._network:
                self.stop()
            if self._proc is None or self._proc.poll() is not None:
                self._start(network)
            with self._pending_lock:
                self._seq += 1
                request_id = str(self._seq)
                waiter = {"event": threading.Event(), "message": None, "error": None,
                          "proc": self._proc}
                self._pending[request_id] = waiter
            payload = json.dumps({"id": request_id, "method": method, "params": params or {}},
                                 ensure_ascii=False)
            try:
                assert self._proc is not None and self._proc.stdin is not None
                self._proc.stdin.write(payload + "\n")
                self._proc.stdin.flush()
            except (OSError, ValueError) as exc:
                self._fail_all(_tr("vyla.err.bridge_unavailable", name=self.name, error=exc))
                raise _BridgeUnavailable(str(exc)) from exc
        if not waiter["event"].wait(timeout):
            with self._pending_lock:
                self._pending.pop(request_id, None)
            raise _BridgeError(_tr("vyla.err.timeout", name=self.name, seconds=f"{timeout:.0f}"))
        if waiter["error"]:
            raise _BridgeError(waiter["error"])
        message = waiter["message"] or {}
        if not message.get("ok"):
            raise _BridgeError(str(message.get("error") or _tr("vyla.err.failed", name=self.name)))
        self._schedule_idle_stop()
        return message.get("result")

    def _schedule_idle_stop(self) -> None:
        with self._idle_lock:
            if self._idle_timer is not None:
                self._idle_timer.cancel()
            timer = threading.Timer(self._IDLE_STOP_SECONDS, self._idle_stop)
            timer.daemon = True
            self._idle_timer = timer
            timer.start()

    def _idle_stop(self) -> None:
        with self._write_lock:
            with self._pending_lock:
                busy = bool(self._pending)
            if busy:
                self._schedule_idle_stop()
                return
            self.stop()

    def stop(self) -> None:
        with self._write_lock:
            with self._idle_lock:
                if self._idle_timer is not None:
                    self._idle_timer.cancel()
                    self._idle_timer = None
            proc, self._proc = self._proc, None
            if proc is None or proc.poll() is not None:
                return
            try:
                if proc.stdin:
                    proc.stdin.write('{"id":"shutdown","method":"shutdown"}\n')
                    proc.stdin.flush()
                proc.wait(timeout=2)
            except (OSError, ValueError, subprocess.TimeoutExpired):
                try:
                    proc.kill()
                except OSError:
                    pass


def _bridge(name: str) -> _Bridge:
    with _bridges_lock:
        bridge = _bridges.get(name)
        if bridge is None:
            bridge = _Bridge(_VYLA_BRIDGE, name)
            _bridges[name] = bridge
        return bridge


def _cache_get(key: str) -> Any:
    with _cache_lock:
        entry = _cache.get(key)
        if entry is None:
            return None
        expires, value = entry
        if expires and expires < time.monotonic():
            _cache.pop(key, None)
            return None
        return value


def _cache_set(key: str, value: Any, ttl: float) -> None:
    with _cache_lock:
        if len(_cache) > 128:
            _cache.clear()
        _cache[key] = (time.monotonic() + ttl if ttl else 0.0, value)


def _subtitle_tracks(raw: Any) -> list[dict]:
    tracks: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        url = str(item.get("file") or item.get("url") or "").strip()
        if not url.startswith(("http://", "https://")):
            continue
        label = str(item.get("label") or item.get("language") or _tr("anime.subtitle")).strip()
        key = (url, label)
        if key in seen:
            continue
        seen.add(key)
        tracks.append({
            "url": url,
            "label": label,
            "srclang": str(item.get("language") or item.get("srclang") or "").strip(),
        })
        if len(tracks) >= 60:
            break
    return tracks


def _vyla_subtitles_sync(imdb_id: str = "", tmdb_id: Optional[int] = None,
                         season: Optional[int] = None, episode: Optional[int] = None) -> list[dict]:
    key = f"vyla:subs:{imdb_id or tmdb_id}:{season}:{episode}"
    cached = _cache_get(key)
    if cached is not None:
        return cached
    target = imdb_id or (str(tmdb_id) if tmdb_id else "")
    if not target:
        return []
    try:
        raw = _bridge("vyla").request("subtitles", {
            "id": target, "imdbId": imdb_id, "season": season, "episode": episode, "timeoutMs": 16000,
        }, timeout=20)
    except Exception as exc:
        logger.info("Vyla subtitles failed: %s", exc)
        raw = []
    tracks = _subtitle_tracks(raw)
    _cache_set(key, tracks, 6 * 3600)
    return tracks


_VYLA_LANGS = {
    "en": ("english", "eng"), "de": ("german", "deutsch"), "es": ("spanish", "espanol", "español", "latino"),
    "fr": ("french", "francais", "français"), "it": ("italian", "italiano"), "pt": ("portuguese", "portugues", "português"),
    "ru": ("russian", "russkiy"), "ar": ("arabic", "العربية"), "hi": ("hindi",), "ta": ("tamil",),
    "te": ("telugu",), "ja": ("japanese",), "ko": ("korean",), "zh": ("chinese", "mandarin", "cantonese"),
    "tr": ("turkish",), "nl": ("dutch",), "pl": ("polish",), "uk": ("ukrainian",), "id": ("indonesian",),
    "th": ("thai",), "vi": ("vietnamese",), "he": ("hebrew",), "sv": ("swedish",), "da": ("danish",),
    "no": ("norwegian",), "fi": ("finnish",), "el": ("greek",), "cs": ("czech",), "hu": ("hungarian",),
    "ro": ("romanian",),
}


def _vyla_language(item: dict) -> str:
    parts = []
    for key in ("language", "lang", "audioLanguage", "audio_lang", "audio", "name", "server", "sourceLabel",
                "quality", "languages", "audioLanguages"):
        value = item.get(key)
        if isinstance(value, (list, tuple)):
            parts.extend(str(part) for part in value if part)
        elif value:
            parts.append(str(value))
    blob = " ".join(parts).lower()
    if re.search(r"\b(multi|dual)[- ]?audio\b", blob):
        return "multi"
    for code, words in _VYLA_LANGS.items():
        if any(re.search(rf"\b{re.escape(word)}\b", blob) for word in words):
            return code
    return ""


def _vyla_source(item: dict) -> Optional[StreamSource]:
    url = str(item.get("url") or "").strip()
    if not url.startswith(("http://", "https://")):
        return None
    headers = {
        str(key): str(value) for key, value in (item.get("headers") or {}).items()
        if isinstance(value, (str, int, float)) and not any(c in f"{key}{value}" for c in "\r\n\0")
    }
    referer = headers.pop("Referer", "") or headers.pop("referer", "")
    quality = str(item.get("quality") or "").strip()
    label = str(item.get("server") or item.get("sourceLabel") or item.get("sourceKey") or "Vyla").strip()
    if not quality:
        quality = quality_of(f"{label} {item.get('sourceType') or ''}") or "auto"
    return StreamSource(
        source="vyla", name=label, quality=quality, url=url, headers=headers,
        referer=str(referer or ""), indexer=str(item.get("sourceKey") or ""),
        filename="", language=_vyla_language(item),
    )


def _vyla_streams_sync(tmdb_id: int, media_type: str, season: Optional[int], episode: Optional[int],
                       quick: bool = False) -> list[StreamSource]:
    key = f"vyla:streams:{media_type}:{tmdb_id}:{season}:{episode}"
    if quick:
        key += ":quick"
    cached = _cache_get(key)
    if cached is not None:
        return list(cached)
    if quick:


        deadline_ms, concurrency, ttl = 2500, 16, 2 * 60
    else:
        timeout = max(_TIMEOUT_FLOOR, int(getattr(settings, "tv_external_timeout", 30)))
        deadline_ms = max(6000, min(8000, (timeout - 4) * 1000))
        concurrency, ttl = 10, 10 * 60
    payload = _bridge("vyla").request("streams", {
        "id": int(tmdb_id), "mediaType": media_type, "season": season, "episode": episode,
        "deadlineMs": deadline_ms, "concurrency": concurrency,
    }, deadline_ms / 1000 + 5)
    items = payload.get("urls") if isinstance(payload, dict) else []
    if not items:
        _cache_set(key, [], 90)
        return []


    sources = [source for item in items if (source := _vyla_source(item)) is not None]
    _cache_set(key, sources, ttl)
    logger.info("Vyla returned %s source(s) for %s %s", len(sources), media_type, tmdb_id)
    return sources


async def external_stream_sources(*, tmdb_id: Optional[int] = None, imdb_id: str = "",
                                  media_type: str = "movie", season: Optional[int] = None,
                                  episode: Optional[int] = None, title: str = "",
                                  year: str = "", anilist_id: Optional[int] = None,
                                  titles: Optional[list[str]] = None,
                                  episode_count: Optional[int] = None,
                                  quick: bool = False) -> list[StreamSource]:
    if not getattr(settings, "tv_external_enabled", True):
        return []
    jobs = []
    loop = asyncio.get_running_loop()
    if getattr(settings, "tv_vyla_enabled", True) and tmdb_id:
        jobs.append(loop.run_in_executor(
            None, _vyla_streams_sync, int(tmdb_id), media_type, season, episode, quick,
        ))
    if not jobs:
        if getattr(settings, "tv_external_auto_setup", True):
            ensure_runtime(wait=False)
        return []
    results = await asyncio.gather(*jobs, return_exceptions=True)
    sources: list[StreamSource] = []
    for result in results:
        if isinstance(result, BaseException):
            logger.info("External provider failed: %s: %s", type(result).__name__, result)
            continue
        sources.extend(result)
    return sources


def vyla_subtitles(imdb_id: str = "", tmdb_id: Optional[int] = None,
                   season: Optional[int] = None, episode: Optional[int] = None) -> list[dict]:
    if not (getattr(settings, "tv_external_enabled", True) and getattr(settings, "tv_vyla_enabled", True)):
        return []
    return _vyla_subtitles_sync(imdb_id, tmdb_id, season, episode)


def integration_status() -> dict:
    status = runtime_status()
    status["vyla_sdk"] = bool(status["deps"])
    status["vyla_version"] = vyla_sdk_version()
    return status
