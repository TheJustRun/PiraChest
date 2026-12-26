from __future__ import annotations

import ast
import logging
import socketserver
import threading
import time
import uuid
from collections import OrderedDict
from contextlib import suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import httpx

from src.core.cache import cache
from src.core.models import MusicItem
from src.core.worker import IO, NET, Priority, submit
from src.core.yt import provider

logger = logging.getLogger(__name__)

_PREFIX = 'ytmusic:'
_NS = 'music_stream'
_TTL = 25 * 60
_MAX_TTL = 6 * 60 * 60
_MARGIN = 10 * 60
_CHUNK = 256 * 1024
_KEEP = 6
_ATTEMPTS = 8

_lock = threading.Lock()
_tools_lock = threading.Lock()
_memory: dict[str, dict] = {}
_resolving: dict[str, threading.Lock] = {}
_tracks: OrderedDict[str, _Track] = OrderedDict()
_server = None
_inflight: set[str] = set()
_bad: set[str] = set()
_ytdlp = threading.BoundedSemaphore(2)
_http = None
_preconnected = False
_hot: tuple = ()


def _client():
    global _http
    if _http is None:
        from src.core.net import http_client
        _http = http_client(15.0)
    return _http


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


_YTDLP_SRC = 'https://raw.githubusercontent.com/yt-dlp/yt-dlp/master/yt_dlp/extractor/youtube/'
_BUILTIN = {'at': 0, 'visitor': '21.02.35', 'clients': [
    ['101', {'clientName': 'VISIONOS', 'clientVersion': '1.02', 'deviceMake': 'Apple', 'deviceModel': 'RealityDevice17,1',
             'userAgent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 15_7_3) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.0 Safari/605.1.15',
             'osName': 'visionOS', 'osVersion': '26.5.23O471', 'hl': 'en'}],
    ['28', {'clientName': 'ANDROID_VR', 'clientVersion': '1.65.10', 'deviceMake': 'Oculus', 'deviceModel': 'Quest 3',
            'userAgent': 'com.google.android.apps.youtube.vr.oculus/1.65.10 (Linux; U; Android 12L; eureka-user Build/SQ3A.220605.009.A1) gzip',
            'osName': 'Android', 'osVersion': '12L', 'androidSdkVersion': 32, 'hl': 'en'}],
]}
_rules = _BUILTIN
_rules_loaded = False
_rules_fetched = 0.0


def _assigned(source: str, name: str):
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Assign) and any(getattr(t, 'id', '') == name for t in node.targets):
            return node.value
    raise ValueError(f'{name} not found')


def _parse_rules(base: str, video: str) -> dict:
    table = _assigned(base, 'INNERTUBE_CLIENTS')
    entries = {ast.literal_eval(k): {ast.literal_eval(f): v for f, v in zip(e.keys, e.values) if f is not None}
               for k, e in zip(table.keys, table.values) if k is not None and isinstance(e, ast.Dict)}
    clients = []
    for name in dict.fromkeys([*ast.literal_eval(_assigned(video, '_DEFAULT_JSLESS_CLIENTS')), 'android_vr']):
        entry = entries.get(name)
        if not entry or 'REQUIRE_JS_PLAYER' not in entry or ast.literal_eval(entry['REQUIRE_JS_PLAYER']):
            continue
        context = {**ast.literal_eval(entry['INNERTUBE_CONTEXT'])['client'], 'hl': 'en'}
        if not all(isinstance(v, int) or isinstance(v, str) and v.isprintable() for v in context.values()):
            continue
        if {'clientName', 'clientVersion', 'userAgent'} <= context.keys():
            clients.append([str(ast.literal_eval(entry['INNERTUBE_CONTEXT_CLIENT_NAME'])), context])
    if not clients:
        raise ValueError('no usable client')
    android = ast.literal_eval(entries['android']['INNERTUBE_CONTEXT'])['client']
    return {'at': time.time(), 'visitor': str(android['clientVersion']), 'clients': clients}


def refresh_rules(force: bool = False) -> None:
    global _rules, _rules_loaded, _rules_fetched
    if not _rules_loaded:
        _rules_loaded = True
        saved = cache.load(_NS, '_rules', ttl_seconds=30 * 86400)
        if saved:
            _rules = saved
    if not force and time.time() - _rules['at'] < 86400:
        return
    if _rules_fetched and time.monotonic() - _rules_fetched < 3600:
        return
    _rules_fetched = time.monotonic()
    try:
        texts = []
        for name in ('_base.py', '_video.py'):
            r = _client().get(_YTDLP_SRC + name, timeout=8.0)
            r.raise_for_status()
            texts.append(r.text)
        _rules = _parse_rules(*texts)
        cache.save(_NS, '_rules', _rules)
    except Exception as exc:
        logger.warning('Could not update YouTube client settings: %s', exc)


_visitor = ''


def _visitor_data() -> str:
    global _visitor
    if not _visitor:
        try:
            r = _client().post('https://youtubei.googleapis.com/youtubei/v1/visitor_id', timeout=4.0,
                               json={'context': {'client': {'clientName': 'ANDROID', 'clientVersion': _rules['visitor'], 'androidSdkVersion': 30}}})
            _visitor = r.json()['responseContext']['visitorData']
        except Exception as exc:
            logger.warning('Could not get a YouTube visitor id: %s', exc)
    return _visitor


def _direct(vid: str) -> dict | None:
    global _visitor
    for client_id, context in _rules['clients']:
        ua = context['userAgent']
        for attempt in (0, 1):
            visitor = _visitor_data()
            try:
                data = _client().post('https://www.youtube.com/youtubei/v1/player?prettyPrint=false', timeout=5.0,
                                      headers={'User-Agent': ua, 'X-YouTube-Client-Name': client_id,
                                               'X-YouTube-Client-Version': context['clientVersion'], 'X-Goog-Visitor-Id': visitor},
                                      json={'videoId': vid, 'context': {'client': {**context, 'visitorData': visitor}},
                                            'contentCheckOk': True, 'racyCheckOk': True}).json()
                status = data.get('playabilityStatus') or {}
                if status.get('status') == 'LOGIN_REQUIRED':
                    _visitor = ''
                if 'streamingData' in data:
                    return _pick(data, ua)
                logger.warning('%s refused: %s', context['clientName'], status.get('reason') or status.get('status'))
            except httpx.TransportError as exc:
                logger.debug('Direct resolve transport error (attempt %d): %s', attempt + 1, exc)
                continue
            except Exception as exc:
                logger.debug('%s resolve failed: %s', context['clientName'], exc)
            break
        else:
            return None
    threading.Thread(target=refresh_rules, args=(True,), daemon=True).start()
    return None


def _pick(data: dict, ua: str) -> dict:
    fmts = [f for f in data['streamingData']['adaptiveFormats']
            if f.get('url') and f.get('mimeType', '').startswith('audio/')]
    fmts = [f for f in fmts if f.get('audioTrack', {}).get('audioIsDefault', True) and 'drmFamilies' not in f] or fmts
    best = max(fmts, key=lambda f: ('mp4a.40.2' in f['mimeType'], 'mp4' in f['mimeType'], f.get('bitrate', 0)))
    return {'url': best['url'], 'headers': {'User-Agent': ua}, 'ext': 'm4a' if 'mp4' in best['mimeType'] else 'webm',
            'at': time.time(), 'direct': True}


def ensure_tools() -> None:
    if provider.has_ytdlp():
        return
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


def _save(vid: str, value: dict) -> None:
    if submit(cache.save, args=(_NS, vid, value), priority=Priority.PREFETCH, pool=IO) is None:
        cache.save(_NS, vid, value)


def resolve(song: MusicItem, fresh: bool = False, cheap: bool = False) -> dict:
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

        if vid not in _bad:
            direct = _direct(vid)
            if direct:
                with _lock:
                    _memory[vid] = direct
                _save(vid, direct)
                return direct
        if cheap:
            raise RuntimeError('No direct stream')
        ensure_tools()
        url = _watch_url(vid)
        with _ytdlp:
            try:
                info = provider.fetch_audio(url, not fresh) if fresh or vid in _bad else provider.fetch_fast(url)
            except Exception as exc:
                logger.warning('Fast yt-dlp lookup failed, using full: %s', exc)
                try:
                    info = provider.fetch_info(url, use_cache=False)
                except Exception:
                    submit(provider.update_ytdlp_if_stale, args=(0,), priority=Priority.PREFETCH, pool=NET)
                    raise
            audio = provider.best_audio(info)
            if audio and 'expire=' in str(audio.get('url')) and not _valid({'url': audio['url']}) and not fresh:
                audio = provider.best_audio(provider.fetch_audio(url, False))
        if not audio or not audio.get('url'):
            raise RuntimeError('No audio stream available for this track')
        _apply(song, audio)
        result = {'url': audio['url'], 'headers': dict(audio.get('http_headers') or {}),
                  'ext': audio.get('ext') or song.ext or 'm4a', 'at': time.time()}
        with _lock:
            _memory[vid] = result
        _save(vid, result)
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
        self.renewing = threading.Lock()
        self.filling = False
        self.active = 0
        self.used = time.monotonic()

    def chunk(self, index: int) -> bytes:
        with self.guard:
            lock = self.locks.setdefault(index, threading.Lock())
        with lock:
            data = self.chunks.get(index)
            if data is None:
                data = self._fetch(index)
            return data

    def get(self, index: int) -> bytes:
        for n in range(4):
            try:
                return self.chunk(index)
            except Exception:
                if n == 3 or self.closed.is_set():
                    raise
                self.closed.wait(1)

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
                response = _client().get(source['url'], headers=headers, timeout=15.0)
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
                refused = status in (403, 404, 410)
                if refused or attempt >= 1:
                    self._renew(source, refused)
                self.closed.wait(min(0.25 * (attempt + 1), 1.5))
        raise RuntimeError(f'Stream unavailable: {error}')

    def _renew(self, stale: dict, refused: bool = False) -> None:
        with self.renewing:
            if self.source is not stale or not is_sentinel(self.song.download_url):
                return
            if refused and stale.get('direct') and time.time() - stale.get('at', 0) < 60:
                _bad.add(video_id(self.song))
            try:
                self.source = resolve(self.song, fresh=True)
            except Exception as exc:
                logger.warning('Could not renew stream: %s', exc)

    def fill(self) -> None:
        with self.guard:
            if self.filling:
                return
            self.filling = True
        index = failures = 0
        try:
            while not self.closed.is_set() and (index == 0 or index * _CHUNK < self.size):
                if index and self.token not in _hot:
                    return
                try:
                    self.chunk(index)
                    index, failures = index + 1, 0
                except Exception as exc:
                    failures += 1
                    if failures >= 3:
                        logger.warning('Buffering stopped: %s', exc)
                        return
                    self.closed.wait(2)
        finally:
            self.filling = False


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
            if track is not None:
                track.active += 1
                _tracks.move_to_end(track.token)
        if track is None:
            self.send_error(404)
            return
        try:
            self._respond(track, send_body)
        finally:
            with _lock:
                track.active -= 1
                track.used = time.monotonic()

    def _respond(self, track: _Track, send_body: bool) -> None:
        try:
            track.get(0)
        except Exception as exc:
            logger.warning('Stream proxy failed: %s', exc)
            self.send_error(502)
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
            track.get(start // _CHUNK)
        except Exception as exc:
            logger.warning('Stream proxy failed: %s', exc)
            self.send_error(502)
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
                data = track.get(index)[offset:offset + end - start + 1]
                if not data:
                    return
                self.wfile.write(data)
                start += len(data)
        except OSError:
            pass
        except Exception as exc:
            logger.warning('Stream proxy failed: %s', exc)


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def server_bind(self) -> None:
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = 'localhost', self.server_address[1]


def _ensure_server() -> int:
    global _server
    with _lock:
        if _server is None:
            _server = _Server(('127.0.0.1', 0), _Handler)
            threading.Thread(target=_server.serve_forever, daemon=True, name='yt-proxy').start()
        return _server.server_address[1]


def _local_url(track: _Track) -> str:
    return f'http://127.0.0.1:{_ensure_server()}/{track.token}'


def preconnect() -> None:
    global _preconnected
    if _preconnected:
        return
    _preconnected = True

    def go() -> None:
        _ensure_server()
        refresh_rules()
        _visitor_data()
        with suppress(Exception):
            _client().head('https://www.youtube.com/generate_204', timeout=4.0)

    threading.Thread(target=go, daemon=True, name='yt-preconnect').start()


def discard(song: MusicItem, bad: bool = False) -> None:
    vid = video_id(song)
    with _lock:
        if bad:
            _bad.add(vid)
        _memory.pop(vid, None)
        stale = [k for k, t in _tracks.items() if video_id(t.song) == vid]
        for key in stale:
            _tracks.pop(key).closed.set()
    cache.save(_NS, vid, {})


def clear() -> None:
    with _lock:
        tracks = list(_tracks.values())
        _tracks.clear()
        _memory.clear()
    for track in tracks:
        track.closed.set()


def shutdown() -> None:
    global _http
    with _lock:
        tracks = list(_tracks.values())
        _tracks.clear()
    for track in tracks:
        track.closed.set()
    _http = None
    if _server is not None:
        threading.Thread(target=_server.shutdown, daemon=True).start()


def _evict() -> None:
    for key, track in list(_tracks.items()):
        if len(_tracks) <= _KEEP:
            break
        if track.active == 0:
            t = _tracks.pop(key)
            t.closed.set()
            t.chunks.clear()


def _find(vid: str) -> _Track | None:
    for track in _tracks.values():
        if video_id(track.song) == vid:
            return track
    return None


def _register(track: _Track) -> _Track:
    vid = video_id(track.song)
    with _lock:
        known = _find(vid)
        if known is not None:
            _tracks.move_to_end(known.token)
            track.closed.set()
            return known
        _tracks[track.token] = track
        _evict()
        return track


def _is_manifest(url: str) -> bool:
    return '.m3u8' in url or '/manifest/' in url


def _touch(track: _Track) -> None:
    global _hot
    with _lock:
        _hot = tuple(t for t in _hot if t != track.token)[-1:] + (track.token,)


def prepare(song: MusicItem, cheap: bool = False) -> str:
    vid = video_id(song)
    with _lock:
        track = _find(vid)
        if track is not None:
            _tracks.move_to_end(track.token)
    if track is None:
        started = time.monotonic()
        source = resolve(song, cheap=cheap)
        logger.info('Resolved %s in %.2fs (%s)', vid, time.monotonic() - started,
                    'direct' if source.get('direct') else 'yt-dlp or file')
        if _is_manifest(source['url']):
            return source['url']
        track = _register(_Track(song, source))
    _touch(track)
    if not track.filling:
        threading.Thread(target=track.fill, daemon=True, name='yt-fill').start()
    return _local_url(track)


def _warm_one(song: MusicItem, vid: str, head: bool) -> None:
    try:
        source = resolve(song, cheap=True)
        if head and not _is_manifest(source['url']):
            with _lock:
                known = _find(vid) is not None
            if not known:
                _register(_Track(song, source)).chunk(0)
    except Exception as exc:
        logger.debug('Warm-up failed: %s', exc)
    finally:
        _inflight.discard(vid)


def warm(songs: list, limit: int = 6, heads: int = 0) -> None:
    preconnect()
    for n, song in enumerate(songs[:limit]):
        if not is_sentinel(song.download_url):
            continue
        vid = video_id(song)
        head = n < heads
        with _lock:
            if vid in _inflight or _find(vid) is not None or (not head and _valid(_memory.get(vid))):
                continue
            _inflight.add(vid)
        if submit(_warm_one, args=(song, vid, head), priority=Priority.PREFETCH, pool=NET) is None:
            _inflight.discard(vid)
            return


def download(song: MusicItem, dest_dir: str, on_progress, is_cancelled=None) -> str:
    vid = video_id(song)
    if not vid:
        raise RuntimeError('This track has no YouTube Music id')
    ensure_tools()
    url = _watch_url(vid)
    try:
        info = provider.fetch_fast(url, is_cancelled)
    except Exception:
        if is_cancelled and is_cancelled():
            raise
        info = provider.fetch_info(url, use_cache=False, is_cancelled=is_cancelled)
    artist = (getattr(song, 'artist', '') or '').split(',')[0].strip()
    title = getattr(song, 'title', '') or 'Unknown'
    base = provider.safe_filename(f'{artist} - {title}' if artist else title)
    return provider.download_audio(info, dest_dir, base, on_progress, is_cancelled)
