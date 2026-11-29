"""Resolve YouTube Music sentinels into temporary, playable stream URLs."""
from __future__ import annotations

import logging
import threading
import time
import uuid
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import httpx

from src.core.cache import cache
from src.core.models import MusicItem
from src.core.yt import provider

logger = logging.getLogger(__name__)

_PREFIX = 'ytmusic:'
_NS = 'music_stream'
_TTL = 25 * 60
_MAX_TTL = 6 * 60 * 60
_MARGIN = 10 * 60
_CHUNK = 512 * 1024
_KEEP = 4
_ATTEMPTS = 5

_lock = threading.Lock()
_tools_lock = threading.Lock()
_memory: dict[str, dict] = {}
_resolving: dict[str, threading.Lock] = {}
_tracks: OrderedDict[str, _Track] = OrderedDict()
_server = None
_http = httpx.Client(timeout=httpx.Timeout(10, connect=5), follow_redirects=True,
                     limits=httpx.Limits(max_connections=16, max_keepalive_connections=8))


def is_sentinel(url) -> bool:
    return isinstance(url, str) and url.startswith(_PREFIX)


def video_id(song: MusicItem) -> str:
    url = str(getattr(song, 'download_url', '') or '')
    if url.startswith(_PREFIX):
        return url[len(_PREFIX):]
    raw = getattr(song, 'raw', None) or {}
    return str(raw.get('videoId') or song.id or '')


def _watch_url(vid: str) -> str:
    return f'https://music.youtube.com/watch?v={vid}'


def _apply(song: MusicItem, audio: dict) -> None:
    ext = audio.get('ext')
    if ext:
        song.ext = ext
    codec = provider._codec(audio.get('acodec') or '')
    if codec:
        song.codec = codec
    rate = audio.get('abr') or audio.get('vbr') or audio.get('tbr')
    if rate:
        song.bitrate = int(rate)


def ensure_tools() -> None:
    if provider.has_yt_tools():
        return
    with _tools_lock:
        if not provider.has_yt_tools():
            provider.download_yt_tools(lambda *_: None)


def _valid(result) -> bool:
    if not result or not result.get('url'):
        return False
    now = time.time()
    try:
        expire = int(parse_qs(urlparse(result['url']).query)['expire'][0])
    except (KeyError, IndexError, ValueError):
        return now - result.get('at', 0) < _TTL
    return expire - now > _MARGIN


def resolve(song: MusicItem, fresh: bool = False) -> dict:
    url = str(getattr(song, 'download_url', '') or '')
    if url and not is_sentinel(url):
        if url.startswith('soulseek:'):
            raise RuntimeError('Soulseek tracks must be downloaded before playback')
        return {'url': url, 'headers': dict(getattr(song, 'download_headers', None) or {}), 'ext': song.ext or ''}

    vid = video_id(song)
    if not vid:
        raise RuntimeError('This track has no YouTube Music id')

    with _lock:
        guard = _resolving.setdefault(vid, threading.Lock())
    with guard:
        if not fresh:
            with _lock:
                hit = _memory.get(vid)
            if _valid(hit):
                return hit
            cached = cache.load(_NS, vid, ttl_seconds=_MAX_TTL)
            if _valid(cached):
                with _lock:
                    _memory[vid] = cached
                return cached

        ensure_tools()
        info = provider.fetch_info(_watch_url(vid), use_cache=not fresh)
        audio = provider.best_audio(info)
        expired = audio and 'expire=' in str(audio.get('url')) and not _valid({'url': audio['url']})
        if expired and not fresh:
            audio = provider.best_audio(provider.fetch_info(_watch_url(vid), use_cache=False))
        if not audio or not audio.get('url'):
            raise RuntimeError('No audio stream available for this track')
        _apply(song, audio)
        result = {'url': audio['url'], 'headers': dict(audio.get('http_headers') or {}),
                  'ext': audio.get('ext') or song.ext or 'm4a', 'at': time.time()}
        with _lock:
            _memory[vid] = result
        cache.save(_NS, vid, result)
        return result


class _Track:
    def __init__(self, song: MusicItem, source: dict):
        self.song, self.source = song, source
        self.token = uuid.uuid4().hex
        self.size = 0
        self.kind = 'audio/mp4'
        self.chunks: dict[int, bytes] = {}
        self.locks: dict[int, threading.Lock] = {}
        self.guard = threading.Lock()
        self.closed = threading.Event()

    def chunk(self, index: int) -> bytes:
        with self.guard:
            lock = self.locks.setdefault(index, threading.Lock())
        with lock:
            data = self.chunks.get(index)
            if data is None:
                data = self._fetch(index)
            return data

    def _fetch(self, index: int) -> bytes:
        start = index * _CHUNK
        error = None
        for attempt in range(_ATTEMPTS):
            if self.closed.is_set():
                break
            source = self.source
            try:
                headers = {**source['headers'], 'Range': f'bytes={start}-{start + _CHUNK - 1}',
                           'Accept-Encoding': 'identity'}
                response = _http.get(source['url'], headers=headers)
                response.raise_for_status()
                body = response.content
                if response.status_code == 206:
                    total = int(response.headers['Content-Range'].rsplit('/', 1)[1])
                elif index == 0:
                    total = len(body)
                else:
                    raise RuntimeError('Server ignored the range request')
                if self.size and total != self.size:
                    raise RuntimeError('Stream changed during playback')
                if response.status_code == 206 and len(body) != min(_CHUNK, total - start):
                    raise RuntimeError('Incomplete chunk')
                if not body:
                    raise RuntimeError('Empty response')
                self.size = total
                self.kind = response.headers.get('Content-Type') or self.kind
                if response.status_code == 200:
                    for offset in range(0, total, _CHUNK):
                        self.chunks[offset // _CHUNK] = body[offset:offset + _CHUNK]
                    return self.chunks[0]
                self.chunks[index] = body
                return body
            except Exception as exc:
                error = exc
                logger.debug('Chunk %d attempt %d failed: %s', index, attempt + 1, exc)
                status = getattr(getattr(exc, 'response', None), 'status_code', 0)
                if status in (403, 404, 410) or attempt >= 2:
                    self._renew(source)
                self.closed.wait(0.25 * (attempt + 1))
        raise RuntimeError(f'Stream unavailable: {error}')

    def _renew(self, stale: dict) -> None:
        with self.guard:
            if self.source is not stale or not is_sentinel(self.song.download_url):
                return
            try:
                self.source = resolve(self.song, fresh=True)
            except Exception as exc:
                logger.warning('Could not renew stream: %s', exc)

    def fill(self) -> None:
        index = failures = 0
        while not self.closed.is_set() and index * _CHUNK < self.size:
            try:
                self.chunk(index)
                index, failures = index + 1, 0
            except Exception as exc:
                failures += 1
                if failures >= 3:
                    logger.warning('Buffering stopped: %s', exc)
                    return
                self.closed.wait(2)


class _Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    timeout = 120

    def log_message(self, *_):
        pass

    def do_HEAD(self):
        self._serve(False)

    def do_GET(self):
        self._serve(True)

    def _serve(self, send_body: bool) -> None:
        self.close_connection = True
        with _lock:
            track = _tracks.get(self.path.strip('/'))
        if track is None:
            self.send_error(404)
            return
        start, end = 0, track.size - 1
        ranged = self.headers.get('Range', '')
        if ranged.startswith('bytes='):
            first, _, last = ranged[6:].split(',')[0].partition('-')
            try:
                if first:
                    start = int(first)
                    end = min(int(last), end) if last else end
                else:
                    start = max(0, track.size - int(last))
            except ValueError:
                ranged = ''
        if start > end:
            self.send_response(416)
            self.send_header('Content-Range', f'bytes */{track.size}')
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        try:
            self.send_response(206 if ranged else 200)
            self.send_header('Content-Type', track.kind)
            self.send_header('Accept-Ranges', 'bytes')
            self.send_header('Content-Length', str(end - start + 1))
            if ranged:
                self.send_header('Content-Range', f'bytes {start}-{end}/{track.size}')
            self.send_header('Connection', 'close')
            self.end_headers()
            while send_body and start <= end:
                index, offset = divmod(start, _CHUNK)
                data = track.chunk(index)[offset:offset + end - start + 1]
                if not data:
                    return
                self.wfile.write(data)
                start += len(data)
        except OSError:
            pass
        except Exception as exc:
            logger.warning('Stream proxy failed: %s', exc)


def _local_url(track: _Track) -> str:
    global _server
    with _lock:
        if _server is None:
            _server = ThreadingHTTPServer(('127.0.0.1', 0), _Handler)
            _server.daemon_threads = True
            threading.Thread(target=_server.serve_forever, daemon=True).start()
        return f'http://127.0.0.1:{_server.server_address[1]}/{track.token}'


def discard(song: MusicItem) -> None:
    vid = video_id(song)
    with _lock:
        _memory.pop(vid, None)
        stale = [k for k, t in _tracks.items() if video_id(t.song) == vid]
        for key in stale:
            _tracks.pop(key).closed.set()
    cache.save(_NS, vid, {})


def shutdown() -> None:
    with _lock:
        tracks = list(_tracks.values())
        _tracks.clear()
    for track in tracks:
        track.closed.set()
    _http.close()
    if _server is not None:
        threading.Thread(target=_server.shutdown, daemon=True).start()


def prepare(song: MusicItem) -> str:
    vid = video_id(song)
    with _lock:
        for key, track in _tracks.items():
            if video_id(track.song) == vid:
                _tracks.move_to_end(key)
                break
        else:
            track = None
    if track is None:
        source = resolve(song)
        if '.m3u8' in source['url'] or '/manifest/' in source['url']:
            return source['url']
        track = _Track(song, source)
        track.chunk(0)
        with _lock:
            _tracks[track.token] = track
            while len(_tracks) > _KEEP:
                _tracks.popitem(last=False)[1].closed.set()
    threading.Thread(target=track.fill, daemon=True).start()
    return _local_url(track)


def warm(songs: list) -> None:
    for song in songs:
        if is_sentinel(song.download_url):
            try:
                resolve(song)
            except Exception as exc:
                logger.debug('Warm-up failed: %s', exc)


def download(song: MusicItem, dest_dir: str, on_progress, is_cancelled=None) -> str:
    vid = video_id(song)
    if not vid:
        raise RuntimeError('This track has no YouTube Music id')
    ensure_tools()
    info = provider.fetch_info(_watch_url(vid), use_cache=False, is_cancelled=is_cancelled)
    artist = (getattr(song, 'artist', '') or '').split(',')[0].strip()
    title = getattr(song, 'title', '') or 'Unknown'
    base = provider.safe_filename(f'{artist} - {title}' if artist else title)
    return provider.download_audio(info, dest_dir, base, on_progress, is_cancelled)
