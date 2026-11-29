"""Keyless YouTube Music catalogue access built on ytmusicapi."""
from __future__ import annotations

import logging
import re
import threading
from typing import Any

from rapidfuzz import fuzz, process

from src.core.cache import cache
from src.core.models import MusicItem

logger = logging.getLogger(__name__)

SOURCE = 'YouTube Music'
_NS = 'music_yt'
_TTL = 6 * 60 * 60

_client_lock = threading.Lock()
_client = None


def client():
    global _client
    if _client is not None:
        return _client
    with _client_lock:
        if _client is None:
            from ytmusicapi import YTMusic
            _client = YTMusic()
        return _client


def _thumbnails(item: dict) -> str | None:
    thumbs = item.get('thumbnails') or item.get('thumbnail') or []
    if isinstance(thumbs, dict):
        thumbs = [thumbs]
    urls = [t.get('url') for t in thumbs if isinstance(t, dict) and t.get('url')]
    return urls[-1] if urls else None


def _artists(item: dict) -> str:
    artists = item.get('artists') or item.get('artist') or []
    if isinstance(artists, dict):
        artists = [artists]
    names = [a.get('name') for a in artists if isinstance(a, dict) and a.get('name')]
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
        raw={'videoId': str(video_id), 'resultType': item.get('resultType') or item.get('category') or ''},
    )


def _cached(key: str):
    return cache.load(_NS, key, ttl_seconds=_TTL)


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
    songs = [s for s in (to_song(item) for item in raw) if s is not None]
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
    tracks = ((data.get('songs') or {}).get('results') or [])[:limit]
    songs = [s for s in (to_song(t, name, '', cover) for t in tracks) if s is not None]
    _store(key, [s.to_dict() for s in songs])
    return songs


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
        if process.extractOne(name, names, scorer=fuzz.ratio, score_cutoff=90) is None:
            kept.append(song)
            names.append(name)
    return kept


def discover(country: str = 'ZZ') -> dict[str, list]:
    key = f'discover:{country}'
    cached = _cached(key)
    if cached is not None:
        return {**cached, 'songs': [MusicItem.from_dict(d) for d in cached['songs']]}
    yt = client()
    explore, chart = _safe(yt.get_explore), _safe(yt.get_charts, country)
    top = next((v.get('playlistId') for v in chart.get('videos') or [] if v.get('playlistId')), None)
    tracks = (_safe(yt.get_playlist, top, limit=30).get('tracks') if top else None) \
        or (explore.get('trending') or {}).get('items') or []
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


def search_all(query: str, limit: int = 50) -> dict[str, Any]:
    return {
        'songs': search_songs(query, limit),
        'albums': search_albums(query),
        'artists': search_artists(query),
        'playlists': search_playlists(query),
    }
