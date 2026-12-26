from __future__ import annotations

import hashlib
import json
import logging
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import threading
import time
import zipfile
from contextlib import suppress
from typing import Callable, Optional
from urllib.parse import parse_qs, urlsplit

from ..cache import cache
from ..config import paths
from ..downloader import NET, Cancelled, SegmentedDownload, new_session

logger = logging.getLogger(__name__)

_NS = "yt-v2"
_TTL = 1800
_STALE_AFTER = 1500
_WINDOW = 10 * 1024 * 1024
_CONNECTIONS = 8
_URL_RE = re.compile(r"^https?://", re.IGNORECASE)
_BAD_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
_PROGRESS_TEMPLATE = "YT_PROGRESS %(progress.downloaded_bytes)s %(progress.total_bytes)s %(progress.total_bytes_estimate)s %(progress.speed)s"
_FORMAT_KEYS = ("format_id", "ext", "height", "fps", "vcodec", "acodec", "abr", "vbr", "tbr", "filesize", "filesize_approx", "protocol", "url", "http_headers", "language", "language_preference")
_ERROR_HINTS = (
    ("not available in your country", "Video is not available in your region"),
    ("private video", "Private video"),
    ("members-only", "Members-only video"),
    ("confirm your age", "Age-restricted video"),
    ("not a bot", "YouTube requires verification; try again later"),
    ("video unavailable", "Video unavailable"),
)
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
_EXE = ".exe" if os.name == "nt" else ""
_LOW = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
_MACHINE = platform.machine().lower()
_ARM = _MACHINE in ("arm64", "aarch64")
_ASSET_BASE = "https://github.com/yt-dlp/yt-dlp-nightly-builds/releases/latest/download/"
if sys.platform == "win32":
    _YTDLP_ZIP = "yt-dlp_win_arm64.zip" if _ARM else "yt-dlp_win.zip"
    _YTDLP_EXE = "yt-dlp_arm64.exe" if _ARM else "yt-dlp.exe"
else:
    _YTDLP_EXE = "yt-dlp_macos" if sys.platform == "darwin" else "yt-dlp_linux_aarch64" if _ARM else "yt-dlp_linux"
    _YTDLP_ZIP = _YTDLP_EXE + ".zip"
_ytdlp_install_lock = threading.Lock()
if sys.platform == "win32":
    _FFMPEG_ASSET = "win32"
elif sys.platform == "darwin":
    _FFMPEG_ASSET = "darwin_arm64" if _ARM else "darwin"
else:
    _FFMPEG_ASSET = "linux_arm64" if _ARM else "linux"
_FFMPEG_ZIP = f"https://github.com/zackees/ffmpeg_bins/raw/main/v8.0/{_FFMPEG_ASSET}.zip"


class YtError(Exception):
    pass


def _dir() -> str:
    return paths.yt_dir


def _tool(name: str) -> str:
    if name == "yt-dlp":
        return _ytdlp_path()
    return os.path.join(_dir(), name + _EXE)


def _ytdlp_installs() -> list[str]:
    try:
        names = os.listdir(_dir())
    except OSError:
        return []
    found = sorted((n for n in names if re.fullmatch(r"ytdlp-\d+", n)), key=lambda n: int(n[6:]))
    return [os.path.join(_dir(), n) for n in found]


def _legacy_ytdlp() -> str:
    return os.path.join(_dir(), "yt-dlp" + _EXE)


def _ytdlp_path() -> str:
    for folder in reversed(_ytdlp_installs()):
        exe = os.path.join(folder, _YTDLP_EXE)
        if os.path.isfile(exe):
            return exe
    return _legacy_ytdlp()


def has_ytdlp() -> bool:
    return os.path.isfile(_tool("yt-dlp"))


def has_ffmpeg() -> bool:
    return os.path.isfile(_tool("ffmpeg")) and os.path.isfile(_tool("ffprobe"))


def has_runtime() -> bool:
    return os.path.isfile(_tool("qjs"))


def has_yt_tools() -> bool:
    return has_ytdlp() and has_ffmpeg() and has_runtime()


def is_valid_url(url: str) -> bool:
    return bool(url and _URL_RE.match(url.strip()))


def safe_filename(name: str) -> str:
    return _BAD_CHARS_RE.sub("_", name).strip().strip(".")[:150] or "video"


def is_playlist_url(url: str) -> bool:
    parts = urlsplit((url or "").strip())
    query = parse_qs(parts.query)
    lst = (query.get("list") or [""])[0]
    if not lst or lst.startswith(("RD", "UL", "TLGG")):
        return False
    return parts.path.rstrip("/") == "/playlist" or "v" not in query and "youtu.be" not in parts.netloc


def parse_time(text: str) -> float:
    try:
        parts = [float(p) for p in text.strip().split(":")]
        if not 1 <= len(parts) <= 3 or any(p < 0 for p in parts):
            raise ValueError
    except ValueError:
        raise YtError(f"Invalid time: {text.strip()}") from None
    total = 0.0
    for p in parts:
        total = total * 60 + p
    return total


def _run(cmd: list[str], is_cancelled: Optional[Callable[[], bool]] = None, on_line: Optional[Callable[[str], None]] = None) -> tuple[int, str, str]:
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", creationflags=_NO_WINDOW | _LOW)
    err: list[str] = []
    out: list[str] = []
    finished = threading.Event()
    reader = threading.Thread(target=lambda: err.extend(proc.stderr), daemon=True)
    reader.start()

    def watch() -> None:
        while not finished.wait(0.25):
            if is_cancelled and is_cancelled():
                proc.kill()
                return

    if is_cancelled:
        threading.Thread(target=watch, daemon=True).start()
    try:
        for line in proc.stdout:
            if on_line:
                on_line(line.rstrip("\r\n"))
            else:
                out.append(line)
        proc.wait()
    finally:
        finished.set()
        reader.join(timeout=2)
    if is_cancelled and is_cancelled():
        raise YtError("Cancelled")
    return proc.returncode, "".join(out), "".join(err)


def _fail(stderr: str, fallback: str) -> YtError:
    text = stderr.strip()
    lowered = text.lower()
    for needle, message in _ERROR_HINTS:
        if needle in lowered:
            return YtError(message)
    lines = [l for l in text.splitlines() if l.strip()]
    return YtError(lines[-1] if lines else fallback)


def _permanent(stderr: str) -> bool:
    lowered = stderr.lower()
    return any(needle in lowered for needle, _ in _ERROR_HINTS)


def _rm(*paths: str) -> None:
    for path in paths:
        for leftover in (path, path + ".ghd", path + ".ghd.tmp"):
            try:
                os.remove(leftover)
            except OSError:
                pass


def _ytdlp_args(*extra: str, js: bool = True) -> list[str]:
    args = [_tool("yt-dlp"), "--no-warnings", "--no-playlist", "--ffmpeg-location", _dir()]
    if NET.has_proxy:
        args += ["--proxy", NET.proxy_url()]
    if NET.bind_ip():
        args += ["--source-address", NET.bind_ip()]
    if js and has_runtime():
        args += ["--js-runtimes", f"quickjs:{_tool('qjs')}", "--remote-components", "ejs:github"]
    return args + list(extra)


def _fmt_size(n: Optional[float]) -> str:
    if not n:
        return ""
    v = float(n)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if v < 1024:
            return f"{v:.1f} {unit}"
        v /= 1024
    return f"{v:.1f} TiB"


def _fmt_duration(seconds: Optional[float]) -> str:
    if not seconds:
        return ""
    h, rem = divmod(int(seconds), 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _codec(code: str) -> str:
    c = (code or "").lower()
    for prefix, name in (("av01", "AV1"), ("vp09", "VP9"), ("vp9", "VP9"), ("avc", "H.264"), ("hev", "H.265"), ("hvc", "H.265"), ("opus", "Opus"), ("mp4a", "AAC")):
        if c.startswith(prefix):
            return name
    return ""


def _size(f: dict) -> int:
    return int(f.get("filesize") or f.get("filesize_approx") or 0)


def _rate(f: dict) -> float:
    return f.get("vbr") or f.get("abr") or f.get("tbr") or 0


def _has(f: dict, key: str) -> bool:
    return (f.get(key) or "none") != "none"


def _video_candidates(formats: list[dict]) -> list[dict]:
    video_only = [f for f in formats if _has(f, "vcodec") and not _has(f, "acodec") and f.get("height")]
    return video_only or [f for f in formats if _has(f, "vcodec") and f.get("height")]


def _audio_candidates(formats: list[dict]) -> list[dict]:
    return [f for f in formats if _has(f, "acodec") and not _has(f, "vcodec") and _rate(f)]


def _video_tiers(formats: list[dict]) -> list[dict]:
    best: dict[int, dict] = {}
    for f in _video_candidates(formats):
        key = (f.get("ext") == "mp4", _rate(f))
        cur = best.get(f["height"])
        if cur is None or key > (cur.get("ext") == "mp4", _rate(cur)):
            best[f["height"]] = f
    tiers = []
    for height in sorted(best, reverse=True):
        f = best[height]
        fps = "60" if (f.get("fps") or 0) > 30 else ""
        details = ", ".join(x for x in (_codec(f.get("vcodec")), _fmt_size(_size(f))) if x)
        tiers.append({"id": f["format_id"], "label": f"{height}p{fps}" + (f" ({details})" if details else "")})
    return tiers


def _audio_tiers(formats: list[dict]) -> list[dict]:
    best: dict[int, dict] = {}
    for f in _audio_candidates(formats):
        bucket = round(_rate(f) / 16) * 16
        cur = best.get(bucket)
        if cur is None or (f.get("ext") == "m4a", _rate(f)) > (cur.get("ext") == "m4a", _rate(cur)):
            best[bucket] = f
    tiers = []
    for bucket in sorted(best, reverse=True):
        f = best[bucket]
        codec = _codec(f.get("acodec"))
        tiers.append({"id": f["format_id"], "label": f"{int(_rate(f))} kbps" + (f" ({codec})" if codec else "")})
    return tiers


def _subtitle_map(raw: dict) -> dict[str, dict]:
    found: dict[str, dict] = {}
    for lang, variants in (raw.get("subtitles") or {}).items():
        if lang == "live_chat":
            continue
        usable = [v for v in variants if v.get("url") and v.get("ext") in ("srt", "vtt")]
        if usable:
            best = min(usable, key=lambda v: v["ext"] != "srt")
            found[lang] = {"url": best["url"], "ext": best["ext"], "name": best.get("name") or lang}
    return found


def manual_subtitles(info: dict) -> dict[str, dict]:
    return {lang: sub for lang, sub in (info.get("subtitles") or {}).items() if not sub.get("auto")}


def _build_info(raw: dict, url: str) -> dict:
    formats = [{k: f[k] for k in _FORMAT_KEYS if f.get(k) is not None} for f in raw.get("formats") or []]
    return {
        "url": url,
        "id": raw.get("id", ""),
        "title": raw.get("title") or "Unknown",
        "uploader": raw.get("uploader") or raw.get("channel") or "",
        "thumbnail": raw.get("thumbnail") or "",
        "duration_label": _fmt_duration(raw.get("duration")),
        "webpage_url": raw.get("webpage_url") or url,
        "formats": formats,
        "video_tiers": _video_tiers(formats),
        "audio_tiers": _audio_tiers(formats),
        "subtitles": _subtitle_map(raw),
        "fetched_at": time.time(),
    }


def fetch_info(url: str, use_cache: bool = True, is_cancelled: Optional[Callable[[], bool]] = None) -> dict:
    url = url.strip()
    if not is_valid_url(url):
        raise YtError("Invalid URL")
    if not has_ytdlp():
        raise YtError("yt-dlp not found")
    if use_cache:
        cached = cache.load(_NS, url, ttl_seconds=_TTL)
        if cached is not None:
            return cached
    for attempt in (0, 1):
        code, out, err = _run(_ytdlp_args("--dump-single-json", "--skip-download", "--no-check-formats", "--socket-timeout", "10",
                                         "--extractor-args", "youtube:skip=hls,translated_subs", url), is_cancelled)
        if code == 0 or attempt or _permanent(err):
            break
    if code != 0:
        raise _fail(err, "Failed to fetch video information")
    try:
        raw = json.loads(out)
    except json.JSONDecodeError as exc:
        raise YtError("Failed to parse video information") from exc
    if raw.get("_type") == "playlist":
        entries = raw.get("entries") or []
        if not entries:
            raise YtError("Playlist has no playable entries")
        raw = entries[0]
    info = _build_info(raw, url)
    cache.save(_NS, url, info)
    return info


def fetch_playlist(url: str, is_cancelled: Optional[Callable[[], bool]] = None) -> dict:
    url = url.strip()
    if not is_valid_url(url):
        raise YtError("Invalid URL")
    if not has_ytdlp():
        raise YtError("yt-dlp not found")
    cached = cache.load(_NS, url + "#playlist", ttl_seconds=_TTL)
    if cached is not None:
        return cached
    code, out, err = _run(_ytdlp_args("--yes-playlist", "--flat-playlist", "--dump-single-json", "--skip-download",
                                      "--socket-timeout", "10", url, js=False), is_cancelled)
    if code != 0:
        raise _fail(err, "Failed to fetch playlist")
    try:
        raw = json.loads(out)
    except json.JSONDecodeError as exc:
        raise YtError("Failed to parse playlist") from exc
    entries = []
    for e in raw.get("entries") or []:
        link = e.get("url") or e.get("webpage_url") or (f"https://www.youtube.com/watch?v={e['id']}" if e.get("id") else "")
        if link and not _URL_RE.match(link) and e.get("id"):
            link = f"https://www.youtube.com/watch?v={e['id']}"
        if link and e.get("title") not in ("[Private video]", "[Deleted video]"):
            entries.append({"url": link, "title": e.get("title") or "Unknown", "duration": _fmt_duration(e.get("duration")) if e.get("duration") else ""})
    if not entries:
        raise YtError("Playlist has no playable entries")
    playlist = {"title": raw.get("title") or "Playlist", "entries": entries}
    cache.save(_NS, url + "#playlist", playlist)
    return playlist


def _fetch_audio(url: str, key: str, args: list[str], js: bool, use_cache: bool, is_cancelled) -> dict:
    cached = cache.load(_NS, key, ttl_seconds=_TTL) if use_cache else None
    if cached is not None:
        return cached
    code, out, err = _run(_ytdlp_args("--dump-single-json", "--skip-download", "--no-check-formats", "--socket-timeout", "8",
                                      *args, url, js=js), is_cancelled)
    if code != 0:
        raise _fail(err, "Failed to fetch video information")
    try:
        info = _build_info(json.loads(out), url)
    except json.JSONDecodeError as exc:
        raise YtError("Failed to parse video information") from exc
    if not best_audio(info):
        raise YtError("No direct audio stream")
    cache.save(_NS, key, info)
    return info


_FAST_ARGS = ["--extractor-args", "youtube:player_client=default,-tv_samsung;skip=hls,dash,translated_subs;player_skip=configs",
              "--extractor-retries", "0"]


def fetch_fast(url: str, is_cancelled: Optional[Callable[[], bool]] = None) -> dict:
    return _fetch_audio(url, url + "#fast", _FAST_ARGS, False, True, is_cancelled)


def fetch_audio(url: str, use_cache: bool = True, is_cancelled: Optional[Callable[[], bool]] = None) -> dict:
    return _fetch_audio(url, url + "#audio", _FAST_ARGS, False, use_cache, is_cancelled)


def best_audio(info: dict) -> Optional[dict]:
    candidates = _audio_candidates(info.get("formats") or [])
    m4a = [f for f in candidates if f.get("ext") == "m4a"]
    return max(m4a or candidates, key=_rate, default=None)


_reserved: set[str] = set()
_reserved_lock = threading.Lock()


def _is_direct(f: dict) -> bool:
    return bool(f.get("url")) and (f.get("protocol") or "https") in ("https", "http")


def _taken(dest_dir: str, name: str) -> bool:
    with suppress(OSError):
        return any(os.path.splitext(e)[0] == name or e.startswith(name + ".") for e in os.listdir(dest_dir))
    return False


def _unique_base(dest_dir: str, base: str) -> str:
    with _reserved_lock:
        name, n = base, 1
        while name in _reserved or _taken(dest_dir, name):
            n += 1
            name = f"{base} ({n})"
        _reserved.add(name)
        return name


def _release_base(name: str) -> None:
    with _reserved_lock:
        _reserved.discard(name)


def _unique_path(dest_dir: str, base: str, ext: str) -> str:
    name, n = base, 1
    while os.path.exists(os.path.join(dest_dir, f"{name}.{ext}")):
        n += 1
        name = f"{base} ({n})"
    return os.path.join(dest_dir, f"{name}.{ext}")


def _pick_video(info: dict, format_id: str, max_height: int) -> Optional[dict]:
    formats = info.get("formats") or []
    if format_id:
        match = next((f for f in formats if f.get("format_id") == format_id), None)
        if match:
            return match
    candidates = _video_candidates(formats)
    if max_height:
        candidates = [f for f in candidates if f["height"] <= max_height] or candidates
    return max(candidates, key=lambda f: (f["height"], f.get("ext") == "mp4", _rate(f)), default=None)


def _pick_audio(info: dict, format_id: str, prefer_m4a: bool) -> Optional[dict]:
    formats = info.get("formats") or []
    if format_id:
        match = next((f for f in formats if f.get("format_id") == format_id and _has(f, "acodec")), None)
        if match:
            return match
    candidates = _audio_candidates(formats)
    if prefer_m4a:
        candidates = [f for f in candidates if f.get("ext") == "m4a"] or candidates
    return max(candidates, key=_rate, default=None)


def _download_direct(info: dict, video: Optional[dict], audio: Optional[dict], dest_dir: str, base: str,
                     on_progress: Callable[[int, int, float], None], is_cancelled: Optional[Callable[[], bool]]) -> str:
    streams = [f for f in (video, audio) if f]
    out_base = _unique_base(dest_dir, base)
    parts: list[str] = []
    grand = sum(_size(f) for f in streams)
    done = 0
    try:
        for f in streams:
            part = os.path.join(dest_dir, f"{out_base}.f{f['format_id']}.{f.get('ext') or 'mp4'}.part")
            parts.append(part)
            offset = done

            def report(n, t, speed, offset=offset):
                if is_cancelled and is_cancelled():
                    job.cancel()
                on_progress(offset + n, grand or offset + t, speed)

            job = SegmentedDownload(f["url"], part, headers=f.get("http_headers"), connections=_CONNECTIONS, window=_WINDOW, on_progress=report)
            try:
                job.run()
            except Exception as exc:
                if isinstance(exc, Cancelled) or (is_cancelled and is_cancelled()):
                    raise YtError("Cancelled") from None
                raise YtError(str(exc) or "Download failed") from exc
            done = offset + (os.path.getsize(part) if os.path.isfile(part) else 0)
        ffmpeg = _tool("ffmpeg")
        if video is None:
            out = os.path.join(dest_dir, out_base + ".mp3")
            cmd = [ffmpeg, "-y", "-i", parts[0], "-vn", "-codec:a", "libmp3lame", "-q:a", "2", out]
        elif len(parts) == 1:
            out = os.path.join(dest_dir, f"{out_base}.{video.get('ext') or 'mp4'}")
            os.replace(parts[0], out)
            return out
        else:
            mp4 = video.get("ext") == "mp4" and audio.get("ext") in ("m4a", "mp4")
            out = os.path.join(dest_dir, out_base + (".mp4" if mp4 else ".mkv"))
            cmd = [ffmpeg, "-y", "-i", parts[0], "-i", parts[1], "-map", "0:v:0", "-map", "1:a:0", "-c", "copy"] + (["-movflags", "+faststart"] if mp4 else []) + [out]
        code, _, err = _run(cmd, is_cancelled)
        if code != 0 or not os.path.isfile(out):
            _rm(out)
            raise _fail(err, "ffmpeg failed")
        return out
    finally:
        _rm(*parts)
        _release_base(out_base)


def download_audio(
    info: dict, dest_dir: str, base: str, on_progress: Callable[[int, int, float], None],
    is_cancelled: Optional[Callable[[], bool]] = None,
) -> str:
    if not has_yt_tools():
        raise YtError("yt-dlp/ffmpeg not found")
    os.makedirs(dest_dir, exist_ok=True)
    for attempt in range(3):
        if attempt or time.time() - info.get("fetched_at", 0) > _STALE_AFTER:
            info = fetch_info(info["url"], use_cache=False, is_cancelled=is_cancelled)
        audio = best_audio(info)
        if not audio or not _is_direct(audio):
            break
        out = _unique_path(dest_dir, base, audio.get("ext") or "m4a")
        job = SegmentedDownload(audio["url"], out, headers=audio.get("http_headers"), connections=_CONNECTIONS, window=_WINDOW, on_progress=on_progress)
        try:
            job.run()
            return out
        except Exception as exc:
            _rm(out)
            if isinstance(exc, Cancelled) or (is_cancelled and is_cancelled()):
                raise YtError("Cancelled") from None
            logger.debug("Direct audio attempt %d failed: %s", attempt + 1, exc)
    out_base = _unique_base(dest_dir, base)
    args = ["--newline", "--no-simulate", "-f", "bestaudio/best", "--progress-template", _PROGRESS_TEMPLATE,
            "--print", "after_move:filepath", "-o", os.path.join(dest_dir, out_base.replace("%", "%%") + ".%(ext)s")]
    final: list[str] = []

    def on_line(line: str) -> None:
        parsed = _parse_progress(line)
        if parsed:
            on_progress(*parsed)
        elif line.strip():
            final.append(line.strip())

    try:
        code, _, err = _run(_ytdlp_args(*args, info["webpage_url"]), is_cancelled, on_line)
        if code != 0:
            raise _fail(err, "yt-dlp failed")
        if not final or not os.path.isfile(final[-1]):
            raise YtError("Download finished but the output file was not found")
        return final[-1]
    finally:
        _release_base(out_base)


def _latest_ytdlp_hash() -> str:
    session = new_session(1)
    try:
        r = session.get(_ASSET_BASE + "SHA2-256SUMS", timeout=30)
        r.raise_for_status()
        for line in r.text.splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[1] == _YTDLP_ZIP:
                return parts[0].lower()
    finally:
        session.close()
    raise YtError(f"No checksum published for {_YTDLP_ZIP}")


def _install_ytdlp(on_progress: Callable[[int, int], None], is_cancelled: Optional[Callable[[], bool]], digest: str = "") -> None:
    archive = os.path.join(_dir(), "_ytdlp.zip")
    staging = os.path.join(_dir(), "_ytdlp_new")
    try:
        digest = digest or _latest_ytdlp_hash()
        _install(_ASSET_BASE + _YTDLP_ZIP, archive, on_progress, is_cancelled)
        sha = hashlib.sha256()
        with open(archive, "rb") as fh:
            for block in iter(lambda: fh.read(1 << 20), b""):
                sha.update(block)
        if sha.hexdigest() != digest:
            raise YtError("yt-dlp download failed its checksum")
        shutil.rmtree(staging, ignore_errors=True)
        with zipfile.ZipFile(archive) as zf:
            zf.extractall(staging)
        exe = os.path.join(staging, _YTDLP_EXE)
        if os.name != "nt":
            os.chmod(exe, 0o755)
        deadline = time.monotonic() + 180
        code, _, err = _run([exe, "--version"], lambda: time.monotonic() > deadline or bool(is_cancelled and is_cancelled()))
        if code != 0:
            raise _fail(err, "The new yt-dlp does not run")
        with open(os.path.join(staging, "sha256"), "w", encoding="ascii") as fh:
            fh.write(digest)
        final = os.path.join(_dir(), f"ytdlp-{time.time_ns()}")
        for attempt in range(5):
            try:
                os.rename(staging, final)
                break
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(1)
    except YtError:
        raise
    except Exception as exc:
        raise YtError(f"yt-dlp install failed: {exc}") from exc
    finally:
        shutil.rmtree(staging, ignore_errors=True)
        with suppress(OSError):
            os.remove(archive)
    for old in _ytdlp_installs()[:-2]:
        shutil.rmtree(old, ignore_errors=True)


def update_ytdlp_if_stale(days: int = 1) -> bool:
    if not has_ytdlp():
        return False
    stamp = os.path.join(_dir(), "ytdlp.checked")
    if _ytdlp_installs():
        with suppress(OSError):
            if time.time() - os.path.getmtime(stamp) < (days * 86400 if days else 3600):
                return False
    try:
        with _ytdlp_install_lock:
            digest = _latest_ytdlp_hash()
            installs = _ytdlp_installs()
            current = ""
            if installs:
                with suppress(OSError), open(os.path.join(installs[-1], "sha256"), encoding="ascii") as fh:
                    current = fh.read().strip()
            updated = digest != current
            if updated:
                _install_ytdlp(lambda _n, _t: None, None, digest)
            else:
                with suppress(OSError):
                    os.remove(_legacy_ytdlp())
            with open(stamp, "w", encoding="ascii"):
                pass
        return updated
    except Exception as exc:
        logger.warning("yt-dlp auto-update failed: %s", exc)
        return False


def _parse_progress(line: str) -> Optional[tuple[int, int, float]]:
    parts = line.split()
    if len(parts) != 5 or parts[0] != "YT_PROGRESS":
        return None
    try:
        done = int(float(parts[1]))
        total = int(float(parts[2])) if parts[2] != "NA" else int(float(parts[3])) if parts[3] != "NA" else 0
        speed = float(parts[4]) if parts[4] != "NA" else 0.0
    except ValueError:
        return None
    return done, total, speed


def _download_fallback(info: dict, dest_dir: str, base: str, mode: str, format_id: str, max_height: int, subtitle: str, clip: Optional[tuple[float, Optional[float]]], on_progress, is_cancelled) -> str:
    out_base = _unique_base(dest_dir, base)
    args = ["--newline", "--no-simulate", "-N", str(_CONNECTIONS), "--progress-template", _PROGRESS_TEMPLATE, "--print", "after_move:filepath", "-o", os.path.join(dest_dir, out_base.replace("%", "%%") + ".%(ext)s"), "--add-metadata"]
    cap = f"[height<={max_height}]" if max_height else ""
    if mode == "audio":
        args += ["-f", f"{format_id}/bestaudio/best" if format_id else "bestaudio/best", "-x", "--audio-format", "mp3", "--audio-quality", "2"]
    elif format_id:
        args += ["-f", f"{format_id}+ba/{format_id}/bv*+ba/b", "--merge-output-format", "mp4/mkv"]
    else:
        args += ["-f", f"bv*{cap}+ba/b{cap}/b", "--merge-output-format", "mp4/mkv"]
    if subtitle:
        args += ["--write-subs", "--sub-langs", subtitle, "--convert-subs", "srt"]
    if clip:
        end = "inf" if clip[1] is None else clip[1]
        args += ["--download-sections", f"*{clip[0]}-{end}", "--force-keyframes-at-cuts"]
    final: list[str] = []

    def on_line(line: str) -> None:
        parsed = _parse_progress(line)
        if parsed:
            on_progress(*parsed)
        elif line.strip():
            final.append(line.strip())

    try:
        code, _, err = _run(_ytdlp_args(*args, info["webpage_url"]), is_cancelled, on_line)
        if code != 0:
            raise _fail(err, "yt-dlp failed")
        if not final or not os.path.isfile(final[-1]):
            raise YtError("Download finished but the output file was not found")
        return final[-1]
    finally:
        _release_base(out_base)


def _fetch_subtitle(info: dict, lang: str, out_stem: str, is_cancelled: Optional[Callable[[], bool]]) -> None:
    entry = manual_subtitles(info).get(lang)
    if not entry:
        return
    session = new_session(1)
    try:
        r = session.get(entry["url"], timeout=30)
        r.raise_for_status()
        if not r.content:
            raise ValueError("empty subtitle response")
        raw = out_stem + f".{lang}.{entry['ext']}"
        with open(raw, "wb") as fh:
            fh.write(r.content)
    except Exception:
        logger.warning("Manual subtitle download failed for %s", lang)
        return
    finally:
        session.close()
    if entry["ext"] == "vtt":
        srt = out_stem + f".{lang}.srt"
        code, _, _ = _run([_tool("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error", "-i", raw, srt], is_cancelled)
        if code == 0:
            os.remove(raw)


def download(
    info: dict, dest_dir: str, mode: str, format_id: str, on_progress: Callable[[int, int, float], None], is_cancelled: Optional[Callable[[], bool]] = None,
    *, max_height: int = 0, subtitle: str = "", clip: Optional[tuple[float, Optional[float]]] = None,
) -> str:
    if not has_yt_tools():
        raise YtError("yt-dlp/ffmpeg not found")
    os.makedirs(dest_dir, exist_ok=True)
    base = safe_filename(info["title"]) + (" [clip]" if clip else "")
    for attempt in range(3):
        if attempt or time.time() - info.get("fetched_at", 0) > _STALE_AFTER:
            info = fetch_info(info["url"], use_cache=False, is_cancelled=is_cancelled)
        if mode == "audio":
            video, audio = None, _pick_audio(info, format_id, False)
        else:
            video = _pick_video(info, format_id, max_height)
            audio = None if video is None or _has(video, "acodec") else _pick_audio(info, "", video.get("ext") == "mp4")
        selected = [f for f in (video, audio) if f]
        if clip or not selected or not all(_is_direct(f) for f in selected):
            break
        try:
            out = _download_direct(info, video, audio, dest_dir, base, on_progress, is_cancelled)
        except YtError as exc:
            if is_cancelled and is_cancelled():
                raise
            logger.debug("Direct download attempt %d failed: %s", attempt + 1, exc)
            continue
        if subtitle:
            _fetch_subtitle(info, subtitle, os.path.splitext(out)[0], is_cancelled)
        return out
    return _download_fallback(info, dest_dir, base, mode, format_id, max_height, subtitle, clip, on_progress, is_cancelled)


def _install(url: str, dest: str, on_progress: Callable[[int, int], None], is_cancelled: Optional[Callable[[], bool]]) -> None:
    tmp = dest + ".download"
    job = SegmentedDownload(url, tmp, connections=4, on_progress=lambda n, t, _s: (on_progress(n, t), job.cancel() if is_cancelled and is_cancelled() else None))
    try:
        job.run()
    except Cancelled:
        with suppress(OSError):
            os.remove(tmp)
        raise YtError("Cancelled") from None
    except Exception as exc:
        with suppress(OSError):
            os.remove(tmp)
        raise YtError(str(exc)) from exc
    os.replace(tmp, dest)
    if os.name != "nt":
        os.chmod(dest, os.stat(dest).st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)


def _install_ffmpeg(on_progress: Callable[[int, int], None], is_cancelled: Optional[Callable[[], bool]]) -> None:
    archive = os.path.join(_dir(), "_ffmpeg.zip")
    extract = os.path.join(_dir(), "_extract")
    try:
        _install(_FFMPEG_ZIP, archive, on_progress, is_cancelled)
        shutil.rmtree(extract, ignore_errors=True)
        with zipfile.ZipFile(archive) as zf:
            zf.extractall(extract)
        wanted = {"ffmpeg" + _EXE: _tool("ffmpeg"), "ffprobe" + _EXE: _tool("ffprobe")}
        found = {}
        for root, _dirs, files in os.walk(extract):
            for name in files:
                if name.lower() in wanted and name.lower() not in found:
                    found[name.lower()] = os.path.join(root, name)
        if len(found) != len(wanted):
            raise YtError("Downloaded archive did not contain ffmpeg/ffprobe binaries")
        for name, src in found.items():
            shutil.move(src, wanted[name])
            if os.name != "nt":
                os.chmod(wanted[name], os.stat(wanted[name]).st_mode | stat.S_IEXEC)
    except zipfile.BadZipFile as exc:
        raise YtError(str(exc)) from exc
    finally:
        shutil.rmtree(extract, ignore_errors=True)
        try:
            os.remove(archive)
        except OSError:
            pass


def _purge_tools(name: str) -> None:
    if name == "yt-dlp":
        return
    files = ("ffmpeg", "ffprobe") if name == "ffmpeg" else (name,)
    for tool in files:
        for suffix in ("", ".download"):
            with suppress(OSError):
                os.remove(_tool(tool) + suffix)
    if name == "ffmpeg":
        with suppress(OSError):
            os.remove(os.path.join(_dir(), "_ffmpeg.zip"))
        shutil.rmtree(os.path.join(_dir(), "_extract"), ignore_errors=True)


def _retry_install(name: str, install: Callable[[], None], is_cancelled: Optional[Callable[[], bool]]) -> None:
    for attempt in (0, 1):
        try:
            install()
            return
        except YtError:
            _purge_tools(name)
            if (is_cancelled and is_cancelled()) or attempt:
                raise


def install_ffmpeg(on_progress: Callable[[int, int], None],
                   is_cancelled: Optional[Callable[[], bool]] = None) -> None:
    os.makedirs(_dir(), exist_ok=True)

    def run() -> None:
        _install_ffmpeg(on_progress, is_cancelled)
        if not has_ffmpeg():
            raise YtError("ffmpeg install incomplete")

    _retry_install("ffmpeg", run, is_cancelled)


def _qjs_asset() -> str:
    machine = platform.machine().lower()
    if sys.platform == "win32":
        return f"qjs-windows-{'x86' if machine in ('x86', 'i386', 'i686') else 'x86_64'}.exe"
    if sys.platform == "darwin":
        return f"qjs-darwin-{machine}"
    return f"qjs-linux-{'aarch64' if machine in ('arm64', 'aarch64') else 'x86_64'}"


def _install_ytdlp_locked(on_progress, is_cancelled) -> None:
    with _ytdlp_install_lock:
        if not has_ytdlp():
            _install_ytdlp(on_progress, is_cancelled)


def download_yt_tools(on_progress: Callable[[str, int, int], None], is_cancelled: Optional[Callable[[], bool]] = None) -> None:
    os.makedirs(_dir(), exist_ok=True)
    steps = (
        (has_ytdlp, "yt-dlp", lambda cb: _install_ytdlp_locked(cb, is_cancelled)),
        (has_runtime, "quickjs", lambda cb: _install("https://github.com/quickjs-ng/quickjs/releases/latest/download/" + _qjs_asset(), _tool("qjs"), cb, is_cancelled)),
        (has_ffmpeg, "ffmpeg", lambda cb: _install_ffmpeg(cb, is_cancelled)),
    )
    for present, name, install in steps:
        if present():
            continue
        _retry_install(name, lambda _install=install, _name=name: _install(
            lambda n, t, _label=_name: on_progress(_label, n, t)), is_cancelled)
        if not present():
            raise YtError(f"{name} install did not complete")
