from __future__ import annotations

import logging
import re
import threading
import time

import httpx
from rapidfuzz import fuzz

from src.core.cache import cache
from src.core.models import MusicItem

logger = logging.getLogger(__name__)

_NS = 'music_mb'
_TTL = 30 * 24 * 60 * 60
_UA = 'PiraChest/1.0 (https://github.com)'
_lock = threading.Lock()
_last = 0.0
def _http():
    from src.core.net import http_client
    return http_client(15.0)


def _throttle() -> None:
    global _last
    with _lock:
        wait = 1.0 - (time.monotonic() - _last)
        if wait > 0:
            time.sleep(wait)
        _last = time.monotonic()


def _lookup(title: str, artist: str) -> dict | None:
    query = f'recording:"{title}"'
    if artist:
        query += f' AND artist:"{artist}"'
    key = query.casefold()
    cached = cache.load(_NS, key, ttl_seconds=_TTL)
    if cached is not None:
        return cached
    _throttle()
    try:
        r = _http().get('https://musicbrainz.org/ws/2/recording', headers={'User-Agent': _UA},
                        params={'query': query, 'fmt': 'json', 'limit': 1})
        r.raise_for_status()
        data = r.json()
    except Exception as exc:
        logger.debug('MusicBrainz lookup failed: %s', exc)
        return None
    recordings = data.get('recordings') or []
    if not recordings:
        cache.save(_NS, key, {})
        return None
    rec = recordings[0]
    releases = rec.get('releases') or []
    album = releases[0].get('title') if releases else ''
    release_id = releases[0].get('id') if releases else ''
    cover = f'https://coverartarchive.org/release/{release_id}/front-250' if release_id else None
    result = {'album': album or '', 'cover_url': cover, 'mbid': rec.get('id') or ''}
    cache.save(_NS, key, result)
    return result


def enrich(song: MusicItem) -> MusicItem:
    if not song or (song.album and song.artwork_url):
        return song
    try:
        data = _lookup(song.title or '', (song.artist or '').split(',')[0].strip())
    except Exception:
        return song
    if not data:
        return song
    if not song.album and data.get('album'):
        song.album = data['album']
    if not song.artwork_url and data.get('cover_url'):
        song.artwork_url = data['cover_url']
    if data.get('mbid'):
        song.raw = dict(song.raw or {})
        song.raw.setdefault('mbid', data['mbid'])
    return song


_JUNK = re.compile(r'\([^)]*\)|\[[^\]]*\]|\{[^}]*\}|\b(?:19|20)\d\d\b|'
                   r'\b(?:flac|mp3|web|cd|vinyl|16bit|24bit|320|v0|remaster(?:ed)?|single|ep)\b', re.I)


def _tidy(text: str) -> str:
    text = _JUNK.sub(' ', (text or '').replace('_', ' '))
    return ' '.join(re.sub(r'[-.]+', ' ', text).split())


def find_art(artist: str, album: str, title: str) -> str:
    from src.core.music import ytmusic

    artist, album, title = _tidy(artist), _tidy(album), _tidy(title)
    if artist and album.casefold().startswith(artist.casefold()):
        album = album[len(artist):].strip()
    if album:
        query = f'{artist} {album}'.strip()
        for hit in ytmusic.search_albums(query, 5):
            name = f"{hit.get('artist', '')} {hit.get('title', '')}"
            if hit.get('cover_url') and fuzz.token_set_ratio(query.casefold(), name.casefold()) >= 75:
                return hit['cover_url']
    query = f'{artist} {title}'.strip()
    if query:
        for song in ytmusic.search_songs(query, 5):
            name = f'{song.artist} {song.title}'
            if song.artwork_url and fuzz.token_set_ratio(query.casefold(), name.casefold()) >= 75:
                return song.artwork_url
    return ''


def canonical(title: str, artist: str) -> MusicItem | None:
    from src.core.music import ytmusic

    query = f'{_tidy(artist)} {_tidy(title)}'.strip().casefold()
    if not query:
        return None
    score, best = max(((fuzz.token_set_ratio(query, f'{s.artist} {s.title}'.casefold()), s)
                       for s in ytmusic.search_songs(query, 5)), key=lambda x: x[0], default=(0, None))
    return best if score >= 80 else None
