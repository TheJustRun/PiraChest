from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Optional

import httpx

from ..config import paths, settings
from ..system import clean_env

logger = logging.getLogger(__name__)

_LOCK = threading.Lock()
_SUB_LIMIT = 40
_SUB_MAX_BYTES = 5 << 20
_SUB_ROOT = os.path.join(paths.cache_dir, "external_subs")
_ORDER = ("vlc", "mpv", "potplayer", "mpc", "iina")
LABELS = {"mpv": "mpv", "vlc": "VLC", "potplayer": "PotPlayer", "mpc": "MPC-HC / BE", "iina": "IINA"}
_NAMES = {
    "mpv": ("mpv",),
    "vlc": ("vlc",),
    "potplayer": ("PotPlayerMini64", "PotPlayerMini"),
    "mpc": ("mpc-hc64", "mpc-hc", "mpc-be64", "mpc-be"),
    "iina": ("iina-cli", "iina"),
}
_WINDOWS_PATHS = {
    "mpv": (r"mpv\mpv.exe",),
    "vlc": (r"VideoLAN\VLC\vlc.exe",),
    "potplayer": (r"DAUM\PotPlayer\PotPlayerMini64.exe", r"DAUM\PotPlayer\PotPlayerMini.exe"),
    "mpc": (r"MPC-HC\mpc-hc64.exe", r"K-Lite Codec Pack\MPC-HC64\mpc-hc64.exe", r"MPC-BE x64\mpc-be64.exe",
            r"MPC-BE\mpc-be64.exe"),
}
_MAC_PATHS = {
    "mpv": ("/Applications/mpv.app/Contents/MacOS/mpv",),
    "vlc": ("/Applications/VLC.app/Contents/MacOS/VLC",),
    "iina": ("/Applications/IINA.app/Contents/MacOS/iina-cli",),
}


class ExternalPlayerError(RuntimeError):
    pass


def is_enabled() -> bool:
    return bool(settings.tv_player)


def _locate(kind: str) -> str:
    for name in _NAMES[kind]:
        if found := shutil.which(name):
            return found
    if os.name == "nt":
        roots = (os.environ.get(key) for key in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"))
        candidates = [os.path.join(root, rel) for root in roots if root for rel in _WINDOWS_PATHS.get(kind, ())]
    elif sys.platform == "darwin":
        candidates = list(_MAC_PATHS.get(kind, ()))
    else:
        candidates = []
    return next((path for path in candidates if os.path.isfile(path)), "")


def installed_players() -> dict[str, str]:
    return {kind: label for kind, label in LABELS.items() if _locate(kind)}


def resolve_player() -> tuple[str, str]:
    choice = settings.tv_player
    for kind in dict.fromkeys((choice, *_ORDER)):
        if kind in _NAMES and (found := _locate(kind)):
            return kind, found
    raise ExternalPlayerError("No supported video player is installed.")


def _is_http(url: str) -> bool:
    return url.lower().startswith(("http://", "https://"))


def _is_local(url: str) -> bool:
    return urllib.parse.urlsplit(url).hostname in ("127.0.0.1", "localhost")


def _fetch_subtitle(client: httpx.Client, folder: str, index: int, track: dict) -> Optional[tuple[str, str]]:
    url = str(track.get("url") or "")
    lang = str(track.get("srclang") or "")
    if os.path.isfile(url):
        return url, lang
    if not _is_http(url):
        return None
    try:
        data = bytearray()
        with client.stream("GET", url) as response:
            response.raise_for_status()
            for chunk in response.iter_bytes():
                data += chunk
                if len(data) > _SUB_MAX_BYTES:
                    return None
    except httpx.HTTPError as exc:
        logger.info("Subtitle download failed: %s", exc)
        return None
    head = bytes(data[:64]).lstrip(b"\xef\xbb\xbf \r\n")
    if head.startswith(b"#EXTM3U"):
        return None
    ext = "vtt" if head.startswith(b"WEBVTT") else "ass" if head.startswith(b"[Script Info]") else "srt"
    label = re.sub(r"[^\w -]+", "", str(track.get("label") or "Subtitle")).strip()[:40] or "Subtitle"
    code = re.sub(r"[^A-Za-z-]+", "", lang)[:8]
    path = os.path.join(folder, ".".join(filter(None, (f"{index + 1:02d} {label}", code, ext))))
    with open(path, "wb") as fh:
        fh.write(data)
    return path, lang


def _prepare_subtitles(tracks: list, headers: dict) -> list[str]:
    shutil.rmtree(_SUB_ROOT, ignore_errors=True)
    if not tracks:
        return []
    language = settings.language.split("_")[0].split("-")[0].lower()
    ordered = sorted(tracks, key=lambda t: not str(t.get("srclang") or "").lower().startswith(language))
    os.makedirs(_SUB_ROOT, exist_ok=True)
    folder = tempfile.mkdtemp(dir=_SUB_ROOT)
    with httpx.Client(headers=headers, timeout=8, follow_redirects=True) as client, \
            ThreadPoolExecutor(max_workers=8) as pool:
        results = pool.map(lambda item: _fetch_subtitle(client, folder, *item),
                           enumerate(ordered[:_SUB_LIMIT]))
        return [result[0] for result in results if result]


def _arguments(kind: str, url: str, subs: list[str], title: str, headers: dict, start: int) -> list[str]:
    referer = headers.get("Referer", "")
    agent = headers.get("User-Agent", "")
    if kind in ("mpv", "iina"):
        prefix = "--mpv-" if kind == "iina" else "--"
        options = [f"sub-file={path}" for path in subs]
        options += [f"http-header-fields-append={key}: {value}" for key, value in headers.items()
                    if key not in ("Referer", "User-Agent")]
        if referer:
            options.append(f"referrer={referer}")
        if agent:
            options.append(f"user-agent={agent}")
        if title:
            options.append(f"force-media-title={title}")
        if start:
            options.append(f"start={start}")
        return [prefix + option for option in options] + [url]
    if kind == "vlc":
        args = [url, "--play-and-exit"]
        if sys.platform != "darwin":
            args.append("--no-one-instance")
        if subs:
            args.append(f"--sub-file={subs[0]}")
        if len(subs) > 1:
            args.append("--input-slave=" + "#".join(Path(path).as_uri() for path in subs[1:]))
        if referer:
            args.append(f"--http-referrer={referer}")
        if agent:
            args.append(f"--http-user-agent={agent}")
        if title:
            args.append(f"--meta-title={title}")
        if start:
            args.append(f"--start-time={start}")
        return args
    if kind == "mpc":
        args = [url, "/play"]
        for path in subs:
            args += ["/sub", path]
        if start:
            args += ["/start", str(start * 1000)]
        return args
    args = [url] + [f"/sub={path}" for path in subs[:1]]
    if title:
        args.append(f"/title={title}")
    if start:
        args.append(f"/seek={start // 3600:02d}:{start // 60 % 60:02d}:{start % 60:02d}")
    return args


def _needs_relay(kind: str, headers: dict) -> bool:
    if not headers or kind in ("mpv", "iina"):
        return False
    return kind != "vlc" or bool(set(headers) - {"Referer", "User-Agent"})


def stop(process: Optional[subprocess.Popen]) -> None:
    if process is not None and process.poll() is None:
        process.terminate()


def _launch(url: str, *, title: str = "", subtitles: Optional[list] = None, headers: Optional[dict] = None,
            referer: str = "", start_ms: int = 0, live: bool = False) -> subprocess.Popen:
    if not _is_http(url) and not os.path.isfile(url):
        raise ExternalPlayerError("This source cannot be opened in an external player.")
    kind, executable = resolve_player()
    clean = {}
    for key, value in (headers or {}).items():
        name = {"referer": "Referer", "user-agent": "User-Agent"}.get(key.lower(), key)
        clean[name] = " ".join(str(value).splitlines())
    if referer:
        clean["Referer"] = " ".join(referer.splitlines())
    subs = _prepare_subtitles(list(subtitles or []), clean)
    if _is_local(url):
        clean = {}
    elif _needs_relay(kind, clean):
        from .relay import get_relay

        extra = {key: value for key, value in clean.items() if key != "Referer"}
        url = get_relay().set_stream(url, clean.get("Referer"), extra, live)
        clean = {}
    start = 0 if live else max(0, start_ms) // 1000
    command = [executable, *_arguments(kind, url, subs, " ".join(title.split()), clean, start)]
    try:
        return subprocess.Popen(command, env=clean_env(), stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as exc:
        raise ExternalPlayerError(f"Could not start the player: {exc}") from exc


def play(url: str, **options) -> subprocess.Popen:
    with _LOCK:
        return _launch(url, **options)
