from __future__ import annotations

import functools
from contextlib import suppress
import logging
import re
import threading

from rapidfuzz import fuzz, process

from src.core.cache import cache
from src.core.models import MusicItem
from src.core.worker import spawn

logger = logging.getLogger(__name__)

SOURCE = 'YouTube Music'
_NS = 'music_yt4'
_EXPLICIT: set[str] = set()
COMPOUND: set[str] = set()
_SEPARATED = re.compile(r'[,;&]|\s(?:x|with)\s', re.I)
_TTL = 6 * 60 * 60

_client_lock = threading.Lock()
_client = None


def client():
    global _client
    if _client is not None:
        return _client
    with _client_lock:
        if _client is None:
            import requests
            from src.core.net import ensure_requests_guard
            ensure_requests_guard()
            from ytmusicapi import YTMusic
            from requests.adapters import HTTPAdapter
            session = requests.Session()
            session.mount('https://', HTTPAdapter(pool_connections=4, pool_maxsize=32))
            session.request = functools.partial(session.request, timeout=(4, 10))
            try:
                _client = YTMusic(requests_session=session)
            except OSError:
                import gettext
                gettext.translation = functools.partial(gettext.translation, fallback=True)
                _client = YTMusic(requests_session=session)
        return _client


def warmup() -> None:
    with suppress(Exception):
        client().base_headers


_SZ = re.compile(r'=w(\d+)-h(\d+)')


def sized(url, px: int = 360):
    m = _SZ.search(url or '')
    if not m or 'googleusercontent' not in url:
        return url
    if not px:
        return f'{url[:m.start()]}=s0'
    k = px / max(int(m[1]), int(m[2]))
    return f'{url[:m.start()]}=w{round(int(m[1]) * k)}-h{round(int(m[2]) * k)}{url[m.end():]}'


_ATTR = re.compile(r'\s*From Wikipedia.*$', re.S)


def _bio(text) -> str:
    return _ATTR.sub('', (text or '').strip()).strip()


def _thumbnails(item: dict) -> str | None:
    thumbs = item.get('thumbnails') or item.get('thumbnail') or []
    if isinstance(thumbs, dict):
        thumbs = [thumbs]
    urls = [t.get('url') for t in thumbs if isinstance(t, dict) and t.get('url')]
    return sized(urls[-1]) if urls else None


def _artists(item: dict) -> str:
    artists = item.get('artists') or item.get('artist') or []
    if isinstance(artists, dict):
        artists = [artists]
    names = [a.get('name') for a in artists if isinstance(a, dict) and a.get('name')]
    COMPOUND.update(n for n in names if _SEPARATED.search(n))
    return ', '.join(names)


def _album(item: dict) -> str:
    album = item.get('album')
    if isinstance(album, dict):
        return album.get('name') or ''
    return str(album or '')


def _duration(item: dict) -> int | None:
    value = item.get('duration_seconds') or item.get('duration')
    try:
        return int(value) if value else None
    except (TypeError, ValueError):
        return None


def to_song(item: dict, fallback_artist: str = '', fallback_album: str = '', fallback_cover: str | None = None) -> MusicItem | None:
    video_id = item.get('videoId') or item.get('video_id')
    if not video_id:
        return None
    if item.get('isExplicit'):
        _EXPLICIT.add(str(video_id))
    title = item.get('title') or 'Unknown'
    secs = _duration(item)
    artist = _artists(item) or fallback_artist
    album = _album(item) or fallback_album
    return MusicItem(
        provider=SOURCE,
        id=str(video_id),
        title=title,
        artist=artist,
        album=album,
        duration_s=secs,
        duration=f'{secs // 60}:{secs % 60:02d}' if secs else None,
        ext='m4a',
        codec='AAC',
        bitrate=128,
        artwork_url=_thumbnails(item) or fallback_cover,
        source=SOURCE,
        download_url=f'ytmusic:{video_id}',
        raw={'videoId': str(video_id), 'resultType': item.get('resultType') or item.get('category') or '',
             'explicit': bool(item.get('isExplicit'))},
    )


def _cached(key: str):
    data = cache.load(_NS, key, ttl_seconds=_TTL)
    rows = data.get('songs') if isinstance(data, dict) else data
    for d in rows if isinstance(rows, list) else ():
        if isinstance(d, dict) and (d.get('raw') or {}).get('explicit') and d.get('id'):
            _EXPLICIT.add(str(d['id']))
    return data


def _store(key: str, value):
    cache.save(_NS, key, value)
    return value


def search_songs(query: str, limit: int = 50) -> list[MusicItem]:
    query = (query or '').strip()
    if not query:
        return []
    key = f'songs:{query.casefold()}:{limit}'
    cached = _cached(key)
    if cached is not None:
        return [s for s in (MusicItem.from_dict(d) for d in cached) if s.download_url]
    try:
        raw = client().search(query, filter='songs', limit=limit) or []
    except Exception as exc:
        logger.warning('YouTube Music search failed for %r: %s', query, exc)
        return []
    songs = _with_explicit([s for s in (to_song(item) for item in raw) if s is not None])
    _store(key, [s.to_dict() for s in songs])
    return songs


def search_albums(query: str, limit: int = 20) -> list[dict]:
    query = (query or '').strip()
    if not query:
        return []
    key = f'albums:{query.casefold()}:{limit}'
    cached = _cached(key)
    if cached is not None:
        return cached
    try:
        raw = client().search(query, filter='albums', limit=limit) or []
    except Exception as exc:
        logger.warning('YouTube Music album search failed: %s', exc)
        return []
    out = [{'id': a.get('browseId'), 'title': a.get('title') or 'Unknown', 'artist': _artists(a),
            'year': a.get('year'), 'cover_url': _thumbnails(a)} for a in raw if a.get('browseId')]
    return _store(key, out)


def search_artists(query: str, limit: int = 20) -> list[dict]:
    query = (query or '').strip()
    if not query:
        return []
    key = f'artists:{query.casefold()}:{limit}'
    cached = _cached(key)
    if cached is not None:
        return cached
    try:
        raw = client().search(query, filter='artists', limit=limit) or []
    except Exception as exc:
        logger.warning('YouTube Music artist search failed: %s', exc)
        return []
    out = [{'id': a.get('browseId'), 'name': a.get('artist') or a.get('title') or 'Unknown',
            'cover_url': _thumbnails(a)} for a in raw if a.get('browseId')]
    COMPOUND.update(a['name'] for a in out if _SEPARATED.search(a['name']))
    return _store(key, out)


def search_playlists(query: str, limit: int = 20) -> list[dict]:
    query = (query or '').strip()
    if not query:
        return []
    key = f'playlists:{query.casefold()}:{limit}'
    cached = _cached(key)
    if cached is not None:
        return cached
    try:
        raw = client().search(query, filter='playlists', limit=limit) or []
    except Exception as exc:
        logger.warning('YouTube Music playlist search failed: %s', exc)
        return []
    out = [{'id': p.get('browseId'), 'title': p.get('title') or 'Unknown', 'artist': _artists(p),
            'cover_url': _thumbnails(p)} for p in raw if p.get('browseId')]
    return _store(key, out)


def album_songs(album_id: str) -> list[MusicItem]:
    if not album_id:
        return []
    key = f'album:{album_id}'
    cached = _cached(key)
    if cached is not None:
        return [MusicItem.from_dict(d) for d in cached]
    try:
        album = client().get_album(album_id) or {}
    except Exception as exc:
        logger.warning('YouTube Music album fetch failed: %s', exc)
        return []
    artist = _artists(album)
    name = album.get('title') or ''
    cover = _thumbnails(album)
    songs = [s for s in (to_song(t, artist, name, cover) for t in album.get('tracks') or []) if s is not None]
    _store(key, [s.to_dict() for s in songs])
    return songs


def artist_songs(artist_id: str, limit: int = 50) -> list[MusicItem]:
    if not artist_id:
        return []
    key = f'artist:{artist_id}:{limit}'
    cached = _cached(key)
    if cached is not None:
        return [MusicItem.from_dict(d) for d in cached]
    try:
        data = client().get_artist(artist_id) or {}
    except Exception as exc:
        logger.warning('YouTube Music artist fetch failed: %s', exc)
        return []
    name = data.get('name') or ''
    cover = _thumbnails(data)
    _store(f'artistinfo:{artist_id}', {'name': name, 'cover_url': cover, 'description': _bio(data.get('description')),
                                       'subscribers': data.get('subscribers') or ''})
    tracks = ((data.get('songs') or {}).get('results') or [])[:limit]
    songs = [s for s in (to_song(t, name, '', cover) for t in tracks) if s is not None]
    _store(key, [s.to_dict() for s in songs])
    return songs


def _dedupe(items: list[dict]) -> list[dict]:
    out = {}
    for a in items:
        key = ' '.join(re.sub(r'\s*[\(\[][^)\]]*[\)\]]|\s+-\s+(?:single|ep)$', '', a['title'], flags=re.I).casefold().split())
        if key not in out or (a.get('type') == 'Album' and out[key].get('type') != 'Album'):
            out[key] = a
    return list(out.values())


def artist_releases(artist_id: str) -> list[dict]:
    if not artist_id:
        return []
    key = f'releases:{artist_id}'
    cached = _cached(key)
    if cached is not None:
        return _dedupe(cached)
    data = _safe(client().get_artist, artist_id)
    name = data.get('name') or ''
    out = [{'id': a['browseId'], 'title': a.get('title') or 'Unknown', 'artist': name, 'year': a.get('year'),
            'type': kind, 'cover_url': _thumbnails(a)}
           for group, kind in (('singles', 'Single'), ('albums', 'Album'))
           for a in (data.get(group) or {}).get('results') or [] if a.get('browseId')]
    out = _dedupe(sorted(out, key=lambda a: str(a['year'] or ''), reverse=True))
    return _store(key, out) if out else out


def artist_info(artist_id: str) -> dict:
    if not artist_id:
        return {}
    key = f'artistinfo:{artist_id}'
    cached = _cached(key)
    if cached is not None:
        return cached
    data = _safe(client().get_artist, artist_id)
    out = {'name': data.get('name') or '', 'cover_url': _thumbnails(data), 'description': _bio(data.get('description')),
           'subscribers': data.get('subscribers') or ''}
    return _store(key, out) if out['name'] else out


def playlist_songs(playlist_id: str) -> list[MusicItem]:
    if not playlist_id:
        return []
    key = f'playlist:{playlist_id}'
    cached = _cached(key)
    if cached is not None:
        return [MusicItem.from_dict(d) for d in cached]
    try:
        data = client().get_playlist(playlist_id, limit=200) or {}
    except Exception as exc:
        logger.warning('YouTube Music playlist fetch failed: %s', exc)
        return []
    artist = _artists(data)
    name = data.get('title') or ''
    cover = _thumbnails(data)
    songs = [s for s in (to_song(t, artist, name, cover) for t in data.get('tracks') or []) if s is not None]
    _store(key, [s.to_dict() for s in songs])
    return songs


_VARIANT = re.compile(r'[(\[].*?[)\]]|\s-\s.*$')


def is_explicit(song) -> bool:
    url = str(getattr(song, 'download_url', '') or '')
    vid = url[8:] if url.startswith('ytmusic:') else str(getattr(song, 'id', ''))
    return vid in _EXPLICIT or bool((getattr(song, 'raw', None) or {}).get('explicit'))


def _norm(song) -> str:
    return f'{_VARIANT.sub("", song.title).strip()} {song.artist}'.casefold()


@functools.lru_cache(maxsize=256)
def _twin_search(query: str) -> tuple:
    return tuple(client().search(query, filter='songs', limit=6) or ())


def _explicit_twin(song) -> MusicItem | None:
    try:
        raw = _twin_search(f'{_VARIANT.sub("", song.title).strip()} {song.artist}'.strip())
    except Exception:
        return None
    want = _norm(song)
    for item in raw:
        if item.get('isExplicit'):
            hit = to_song(item)
            if hit is not None and fuzz.ratio(_norm(hit), want) >= 90:
                return hit
    return None


def _with_explicit(songs: list[MusicItem], probe: int = 5) -> list[MusicItem]:
    names = [_norm(s) for s in songs if is_explicit(s)]
    todo = [s for s in songs[:probe] if not is_explicit(s)
            and (not names or process.extractOne(_norm(s), names, scorer=fuzz.ratio, score_cutoff=90) is None)]
    twins: dict[str, MusicItem] = {}
    if todo:
        jobs = [(s, spawn(_explicit_twin, s)) for s in todo]
        for s, job in jobs:
            try:
                hit = job.result(3)
            except Exception:
                hit = None
            if hit is not None:
                twins[s.id] = hit
    out: list[MusicItem] = []
    names: list[str] = []
    for song in songs:
        song = twins.get(song.id) or song
        name = _norm(song)
        hit = process.extractOne(name, names, scorer=fuzz.ratio, score_cutoff=90) if names else None
        if hit is not None:
            other = out[hit[2]]
            if is_explicit(song) != is_explicit(other):
                if is_explicit(song):
                    out[hit[2]] = song
                continue
        out.append(song)
        names.append(name)
    return out


def _safe(fn, *args, **kwargs) -> dict:
    try:
        return fn(*args, **kwargs) or {}
    except Exception as exc:
        logger.warning('YouTube Music %s failed: %s', fn.__name__, exc)
        return {}


def _unique(songs: list[MusicItem]) -> list[MusicItem]:
    kept, names = [], []
    for song in songs:
        name = f'{_VARIANT.sub("", song.title).strip()} {song.artist}'.casefold()
        hit = process.extractOne(name, names, scorer=fuzz.ratio, score_cutoff=90)
        if hit is None:
            kept.append(song)
            names.append(name)
        elif is_explicit(song) and not is_explicit(kept[hit[2]]):
            kept[hit[2]] = song
    return kept


def discover(country: str = 'ZZ') -> dict[str, list]:
    key = f'discover:{country}'
    cached = _cached(key)
    if cached is not None:
        return {**cached, 'songs': [MusicItem.from_dict(d) for d in cached['songs']]}
    yt = client()
    pending = spawn(_safe, yt.get_explore)
    chart = _safe(yt.get_charts, country)
    tracks = [v for v in chart.get('videos') or [] if v.get('videoId')]
    if not tracks:
        top = next((v.get('playlistId') for v in chart.get('videos') or [] if v.get('playlistId')), None)
        tracks = (_safe(yt.get_playlist, top, limit=30).get('tracks') if top else None) or []
    try:
        explore = pending.result(20)
    except Exception:
        explore = {}
    tracks = tracks or (explore.get('trending') or {}).get('items') or []
    songs = _unique([s for s in (to_song(t) for t in tracks if not t.get('podcast')) if s is not None])[:24]
    albums = [{'id': a['browseId'], 'title': a.get('title') or 'Unknown', 'artist': _artists(a), 'cover_url': _thumbnails(a)}
              for a in explore.get('new_releases') or [] if a.get('browseId')][:24]
    artists = [{'id': a['browseId'], 'name': a.get('title') or 'Unknown', 'cover_url': _thumbnails(a)}
               for a in chart.get('artists') or [] if a.get('browseId')][:24]
    if songs or albums or artists:
        _store(key, {'songs': [s.to_dict() for s in songs], 'albums': albums, 'artists': artists})
    return {'songs': songs, 'albums': albums, 'artists': artists}


def radio(video_id: str, limit: int = 30) -> list[MusicItem]:
    if not video_id:
        return []
    key = f'radio:{video_id}:{limit}'
    cached = _cached(key)
    if cached is not None:
        return [MusicItem.from_dict(d) for d in cached]
    tracks = _safe(client().get_watch_playlist, video_id, limit=limit, radio=True).get('tracks') or []
    songs = _unique([s for s in (to_song(t) for t in tracks[1:]) if s is not None])[:24]
    if songs:
        _store(key, [s.to_dict() for s in songs])
    return songs
