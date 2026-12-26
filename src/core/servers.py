from __future__ import annotations

import hashlib
import logging
import secrets
from urllib.parse import quote, urlencode

import httpx

from src.core.models import MediaItem, MusicItem

logger = logging.getLogger(__name__)


def _settings():
    from src.core.config import settings
    return settings


def configured() -> list[tuple[str, tuple]]:
    s = _settings()
    servers: list[tuple[str, tuple]] = []
    url = str(getattr(s, 'navidrome_url', '') or '').strip()
    user = str(getattr(s, 'navidrome_user', '') or '').strip()
    password = str(getattr(s, 'navidrome_password', '') or '')
    if url.startswith(('http://', 'https://')) and user and password:
        servers.append(('navidrome', (url, user, password)))
    url = str(getattr(s, 'jellyfin_url', '') or '').strip()
    api_key = str(getattr(s, 'jellyfin_api_key', '') or '').strip()
    user = str(getattr(s, 'jellyfin_user', '') or '').strip()
    if url.startswith(('http://', 'https://')) and api_key:
        servers.append(('jellyfin', (url, user, api_key)))
    return servers


def _client() -> httpx.Client:
    return httpx.Client(timeout=httpx.Timeout(6.0, connect=3.0), follow_redirects=True,
                        headers={'User-Agent': 'PiraChest'})


def _subsonic_auth(url: str, user: str, password: str) -> tuple[str, dict]:
    base = url.rstrip('/')
    salt = secrets.token_hex(6)
    token = hashlib.md5((password + salt).encode('utf-8')).hexdigest()
    return base, {'u': user, 't': token, 's': salt, 'v': '1.16.1', 'c': 'PiraChest', 'f': 'json'}


def subsonic_songs(payload: dict, base: str, auth: dict) -> list[MusicItem]:
    response = payload.get('subsonic-response') if isinstance(payload, dict) else None
    if not isinstance(response, dict) or response.get('status') != 'ok':
        return []
    result = response.get('searchResult3') or response.get('searchResult2') or {}
    songs = []
    for item in result.get('song') or []:
        if not isinstance(item, dict):
            continue
        item_id = str(item.get('id') or '')
        if not item_id:
            continue
        stream_url = f'{base}/rest/stream.view?' + urlencode({'id': item_id, **auth})
        cover = str(item.get('coverArt') or item_id)
        artwork = f'{base}/rest/getCoverArt.view?' + urlencode({'id': cover, **auth, 'size': 512})
        ext = str(item.get('suffix') or '').lstrip('.').lower() or None
        songs.append(MusicItem(
            provider='navidrome', id=item_id, title=str(item.get('title') or 'Unknown'),
            artist=str(item.get('artist') or ''), album=str(item.get('album') or ''),
            duration_s=int(item.get('duration') or 0) or None,
            ext=ext, bitrate=int(item.get('bitRate') or 0) or None,
            file_size_bytes=int(item.get('size') or 0) or None,
            download_url=stream_url, source='Navidrome', artwork_url=artwork,
            raw={'server': base, 'song_id': item_id},
        ))
    return songs


def jellyfin_songs(payload: dict, base: str, api_key: str) -> list[MusicItem]:
    items = payload.get('Items') if isinstance(payload, dict) else None
    songs = []
    for item in items if isinstance(items, list) else ():
        if not isinstance(item, dict):
            continue
        item_id = str(item.get('Id') or '')
        if not item_id:
            continue
        artists = item.get('Artists')
        artist = ', '.join(str(a) for a in artists if a) if isinstance(artists, list) else ''
        artist = artist or str(item.get('AlbumArtist') or '')
        ticks = item.get('RunTimeTicks')
        duration = int(ticks / 10_000_000) if isinstance(ticks, (int, float)) and ticks > 0 else None
        sources = item.get('MediaSources') if isinstance(item.get('MediaSources'), list) else []
        size = sources[0].get('Size') if sources and isinstance(sources[0], dict) else None
        ext = str(item.get('Container') or '').split(',')[0].lstrip('.').lower() or None
        bitrate = item.get('BitRate')
        if isinstance(bitrate, (int, float)) and bitrate > 10_000:
            bitrate = int(bitrate / 1000)
        stream_url = f'{base}/Audio/{quote(item_id)}/stream?static=true&api_key={quote(api_key)}'
        artwork = f'{base}/Items/{quote(item_id)}/Images/Primary?maxHeight=512&api_key={quote(api_key)}'
        songs.append(MusicItem(
            provider='jellyfin', id=item_id, title=str(item.get('Name') or 'Unknown'),
            artist=artist, album=str(item.get('Album') or ''), duration_s=duration,
            ext=ext, bitrate=int(bitrate) if isinstance(bitrate, (int, float)) and bitrate > 0 else None,
            file_size_bytes=int(size) if isinstance(size, (int, float)) and size > 0 else None,
            download_url=stream_url, source='Jellyfin', artwork_url=artwork,
            download_headers={'X-Emby-Token': api_key},
            raw={'server': base, 'song_id': item_id},
        ))
    return songs


def jellyfin_videos(payload: dict, base: str, api_key: str) -> list[MediaItem]:
    items = payload.get('Items') if isinstance(payload, dict) else None
    found = []
    for item in items if isinstance(items, list) else ():
        if not isinstance(item, dict):
            continue
        item_id = str(item.get('Id') or '')
        if not item_id:
            continue
        stream_url = f'{base}/Videos/{quote(item_id)}/stream?static=true&api_key={quote(api_key)}'
        artwork = f'{base}/Items/{quote(item_id)}/Images/Primary?maxHeight=512&api_key={quote(api_key)}'
        found.append(MediaItem(
            provider='jellyfin', id=item_id, title=str(item.get('Name') or 'Unknown'),
            artwork_url=artwork,
            metadata={
                'kind': str(item.get('Type') or 'Movie').lower(), 'server': base,
                'stream_url': stream_url, 'headers': {'X-Emby-Token': api_key},
                'overview': str(item.get('Overview') or ''),
                'year': item.get('ProductionYear'), 'rating': item.get('CommunityRating'),
            },
        ))
    return found


def _jellyfin_params(query: str, item_type: str, limit: int, api_key: str) -> dict:
    return {'searchTerm': query, 'IncludeItemTypes': item_type, 'Recursive': 'true',
            'Limit': limit, 'Fields': 'Path,MediaSources,Artists', 'api_key': api_key}


def search_music(query: str, limit: int = 25) -> list[MusicItem]:
    query = str(query or '').strip()
    servers = configured() if query else []
    if not servers:
        return []
    songs: list[MusicItem] = []
    with _client() as client:
        for kind, values in servers:
            try:
                if kind == 'navidrome':
                    url, user, password = values
                    base, auth = _subsonic_auth(url, user, password)
                    params = {'query': query, 'songCount': limit, 'albumCount': 0, 'artistCount': 0, **auth}
                    response = client.get(f'{base}/rest/search3.view', params=params)
                    response.raise_for_status()
                    songs.extend(subsonic_songs(response.json(), base, auth))
                else:
                    url, user, api_key = values
                    base = url.rstrip('/')
                    path = f'/Users/{quote(user)}/Items' if user else '/Items'
                    response = client.get(base + path, params=_jellyfin_params(query, 'Audio', limit, api_key),
                                          headers={'X-Emby-Token': api_key})
                    response.raise_for_status()
                    songs.extend(jellyfin_songs(response.json(), base, api_key))
            except Exception as exc:
                logger.debug('%s music search failed: %s', kind, exc)
    return songs


def search_videos(query: str, limit: int = 25) -> list[MediaItem]:
    query = str(query or '').strip()
    servers = [values for kind, values in configured() if kind == 'jellyfin']
    if not query or not servers:
        return []
    found: list[MediaItem] = []
    with _client() as client:
        for url, user, api_key in servers:
            try:
                base = url.rstrip('/')
                path = f'/Users/{quote(user)}/Items' if user else '/Items'
                response = client.get(
                    base + path, params=_jellyfin_params(query, 'Movie', limit, api_key),
                    headers={'X-Emby-Token': api_key})
                response.raise_for_status()
                found.extend(jellyfin_videos(response.json(), base, api_key))
            except Exception as exc:
                logger.debug('jellyfin video search failed: %s', exc)
    return found


def test_connection(kind: str, values: tuple) -> str:
    with _client() as client:
        if kind == 'navidrome':
            base, auth = _subsonic_auth(*values)
            response = client.get(f'{base}/rest/ping.view', params=auth)
        else:
            base = values[0].rstrip('/')
            response = client.get(f'{base}/System/Info', params={'api_key': values[2]})
        response.raise_for_status()
        payload = response.json()
        if kind == 'navidrome' and (payload.get('subsonic-response') or {}).get('status') != 'ok':
            raise RuntimeError('Server rejected the credentials')
    return 'Connected'
