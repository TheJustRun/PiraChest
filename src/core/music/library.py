from __future__ import annotations
from PySide6.QtCore import QObject, QRunnable, Signal
from src.core.models import MusicItem as Song
from concurrent.futures import ThreadPoolExecutor
from src.core.config import paths as app_paths, settings as app_settings
import base64
import hashlib
import json
from src.core.music import metadata, soulseek as sls, stream, ytmusic
import os
import pickle
from src.core.yt import provider
import re
import shutil
from src.core.worker import spawn
import subprocess
from contextlib import suppress
import threading
import time
from src.core.translations import tr
from .lyrics import _WORD_RE, _fetch_lrc_text, _local_sidecar, _parse_lrc, _ts
from .player import _first_artist, _http, _playable, logger


def _unique_path(directory: str, base: str, ext: str) -> str:
    path, n = (os.path.join(directory, base + ext), 1)
    while os.path.exists(path):
        path = os.path.join(directory, f'{base} ({n}){ext}')
        n += 1
    return path

_CONVERT_EXT = {'.m4a', '.mp4', '.aac', '.webm', '.opus', '.ogg'}


def _ffmpeg() -> str:
    with suppress(Exception):
        from src.core.yt import provider
        path = provider._tool('ffmpeg')
        if os.path.isfile(path):
            return path
    for name in ('ffmpeg_path', 'ffmpeg_exe', 'ffmpeg'):
        with suppress(Exception):
            attr = getattr(stream, name, None)
            path = attr() if callable(attr) else attr
            if isinstance(path, str) and os.path.isfile(path):
                return path
    return shutil.which('ffmpeg') or ''


def _to_mp3(path: str) -> str:
    if os.path.splitext(path)[1].lower() not in _CONVERT_EXT:
        return path
    exe = _ffmpeg()
    if not exe:
        logger.warning('ffmpeg not found, keeping %s', path)
        return path
    base = os.path.splitext(os.path.basename(path))[0]
    out = _unique_path(os.path.dirname(path), base, '.mp3')
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    try:
        subprocess.run([exe, '-y', '-v', 'error', '-i', path, '-vn', '-map_metadata', '-1', '-codec:a', 'libmp3lame', '-q:a', '2', out], check=True, capture_output=True, timeout=300, creationflags=flags)
        if not os.path.getsize(out):
            raise OSError('empty output')
    except Exception as exc:
        logger.warning('MP3 conversion failed for %s: %s', path, getattr(exc, 'stderr', None) or exc)
        with suppress(OSError):
            os.remove(out)
        return path
    with suppress(OSError):
        os.remove(path)
    return out


def _fetch_cover(song) -> tuple[bytes | None, str]:
    if not getattr(song, 'cover_url', None):
        return (None, '')
    try:
        r = _http.get(song.cover_url, timeout=10)
        r.raise_for_status()
        return (r.content, 'image/png' if r.content[:8] == b'\x89PNG\r\n\x1a\n' else 'image/jpeg')
    except Exception:
        return (None, '')


def _embed_metadata(path: str, song, lrc: str) -> None:
    lrc = _WORD_RE.sub(lambda m: m[3], lrc or '')
    ext = os.path.splitext(path)[1].lower()
    title, artist, album = (song.song_name or '', song.singers or '', song.album or '')
    cover, mime = _fetch_cover(song)
    try:
        if ext == '.mp3':
            from mutagen.id3 import APIC, ID3, ID3NoHeaderError, SYLT, TALB, TIT2, TPE1, USLT
            try:
                tags = ID3(path)
            except ID3NoHeaderError:
                tags = ID3()
            for cls, v in ((TIT2, title), (TPE1, artist), (TALB, album)):
                if v:
                    tags.setall(cls.__name__, [cls(encoding=3, text=v)])
            if lrc:
                tags.delall('USLT')
                tags.add(USLT(encoding=3, lang='eng', desc='', text=lrc))
                synced = [(line, ms) for ms, line in _parse_lrc(lrc)]
                tags.delall('SYLT')
                if synced:
                    tags.add(SYLT(encoding=3, lang='eng', format=2, type=1, desc='', text=synced))
            if cover:
                tags.delall('APIC')
                tags.add(APIC(encoding=3, mime=mime, type=3, desc='Cover', data=cover))
            tags.save(path)
        elif ext in ('.flac', '.ogg'):
            from mutagen.flac import FLAC, Picture
            from mutagen.oggvorbis import OggVorbis
            audio = FLAC(path) if ext == '.flac' else OggVorbis(path)
            for k, v in (('title', title), ('artist', artist), ('album', album), ('LYRICS', lrc)):
                if v:
                    audio[k] = v
            if cover:
                pic = Picture()
                pic.data, pic.type, pic.mime, pic.desc = (cover, 3, mime, 'Cover')
                if ext == '.flac':
                    audio.clear_pictures()
                    audio.add_picture(pic)
                else:
                    audio['metadata_block_picture'] = [base64.b64encode(pic.write()).decode('ascii')]
            audio.save()
        elif ext in ('.m4a', '.mp4', '.aac'):
            from mutagen.mp4 import MP4, MP4Cover
            audio = MP4(path)
            for k, v in (('©nam', title), ('©ART', artist), ('©alb', album), ('©lyr', lrc)):
                if v:
                    audio[k] = [v]
            if cover:
                fmt = MP4Cover.FORMAT_PNG if mime == 'image/png' else MP4Cover.FORMAT_JPEG
                audio['covr'] = [MP4Cover(cover, imageformat=fmt)]
            audio.save()
    except Exception:
        logger.exception('Failed to embed metadata into %s', path)


def _match_key(song) -> tuple[str, str]:
    norm = lambda s: re.sub('\\s+', ' ', s.strip().lower())
    return (norm(song.song_name or ''), norm(_first_artist(song)))


class _DlSignals(QObject):
    progress = Signal(int, int)
    finished = Signal(bool, str, str)


def _is_legacy(song) -> bool:
    url = song.download_url
    return not (stream.is_sentinel(url) or sls.is_sentinel(url)) and song.source not in (ytmusic.SOURCE, sls.SOURCE)


def _rematch(song) -> None:
    name = song.song_name or ''
    hit = next((r for r in ytmusic.search_songs(f'{name} {_first_artist(song)}'.strip(), 5) if name.lower() in r.title.lower() or r.title.lower() in name.lower()), None)
    if hit is None:
        raise RuntimeError('No YouTube Music match for this track')
    song.download_url, song.raw = (hit.download_url, hit.raw)


def _refresh_url(song) -> str:
    if _is_legacy(song):
        _rematch(song)
    stream.discard(song)
    return song.download_url


class _DownloadTask(QRunnable):
    def __init__(self, songs: list, dest: str):
        super().__init__()
        self.songs, self.dest, self.signals, self._cancelled = (songs, dest, _DlSignals(), False)

    def cancel(self) -> None:
        self._cancelled = True

    def _fetch(self, song) -> str:

        def progress(done, total, *_):
            self.signals.progress.emit(int(done), int(total or 0))
        if sls.is_sentinel(song.download_url):
            return sls.soulseek.download_song(song, self.dest, progress, lambda: self._cancelled)
        if _is_legacy(song):
            _rematch(song)
        return stream.download(song, self.dest, progress, lambda: self._cancelled)

    def run(self) -> None:
        cands = [s for s in self.songs if _playable(s)]
        if not cands:
            self.signals.finished.emit(False, '', 'No download URL available for this track.')
            return
        err = ''
        for song in cands:
            if self._cancelled:
                break
            try:
                final = self._fetch(song)
            except Exception as exc:
                if self._cancelled:
                    break
                err = str(exc)[:300]
                logger.warning('Download failed for %r via %s (%s)', song.song_name, song.source, err)
                continue
            if not sls.is_sentinel(song.download_url):
                final = _to_mp3(final)
                if not song.cover_url or not song.album:
                    metadata.enrich(song)
                _embed_metadata(final, song, _fetch_lrc_text(song))
            self.signals.finished.emit(True, final, '')
            return
        self.signals.finished.emit(False, '', 'Cancelled' if self._cancelled else err or 'All sources failed.')


def _music_dir() -> str:
    return getattr(app_settings, 'download_dir_music', None) or os.path.join(app_settings.download_dir, 'music')

_LOCAL_FILE = os.path.join(app_paths.config_dir, 'pirachest_music_local.json')

_LOCAL_EXTS = ('.mp3', '.m4a', '.m4b', '.aac', '.flac', '.opus', '.ogg', '.oga', '.wav', '.webm', '.mp4', '.mkv', '.mka', '.aiff', '.aif', '.ape', '.wv', '.tta', '.dsf', '.dff')

_LOCAL_FILTER = 'Audio (' + ' '.join(('*' + e for e in _LOCAL_EXTS)) + ')'


def _local_sort(songs: list) -> list:

    def key(song):
        raw = song.raw if isinstance(song.raw, dict) else {}
        return ((song.album or '').casefold(), int(raw.get('disc') or 0), int(raw.get('track') or 0), (song.song_name or '').casefold())
    return sorted(songs, key=key)


def _local_load() -> list:
    try:
        with open(_LOCAL_FILE, 'r', encoding='utf-8') as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return []
    songs = []
    for item in data if isinstance(data, list) else ():
        if not isinstance(item, dict):
            continue
        try:
            song = Song.from_dict(item)
        except Exception:
            continue
        if isinstance(song.download_url, str) and os.path.isfile(song.download_url):
            songs.append(song)
    return _local_sort(songs)


def _local_save(songs: list) -> None:
    try:
        os.makedirs(os.path.dirname(_LOCAL_FILE), exist_ok=True)
        tmp = _LOCAL_FILE + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump([s.to_dict() for s in songs], fh, ensure_ascii=False)
        os.replace(tmp, _LOCAL_FILE)
    except OSError:
        logger.debug('Could not save the local music library', exc_info=True)

_COVER_NAMES = ('cover', 'folder', 'front', 'albumart', 'album', 'artwork', 'thumb')

_COVER_EXTS = ('.jpg', '.jpeg', '.png', '.webp')

_dir_cover_cache: dict = {}

_dir_cover_lock = threading.Lock()


def _frame_text(value) -> str:
    if isinstance(value, (list, tuple)):
        return '\n'.join((_frame_text(v) for v in value if v))
    if isinstance(value, bytes):
        return value.decode('utf-8', 'replace')
    return str(value or '')


def _sylt_to_lrc(frame) -> str:
    out = []
    try:
        for text, stamp in frame.text:
            if getattr(frame, 'format', 2) == 2:
                out.append(f'[{_ts(int(stamp))}]{str(text).strip()}')
    except Exception:
        return ''
    return '\n'.join(out)


def _local_extras(path: str) -> tuple:
    ext = os.path.splitext(path)[1].lower()
    lyrics, cover = ('', b'')
    try:
        if ext in ('.mp3', '.wav', '.aiff', '.aif'):
            from mutagen.id3 import ID3
            tags = ID3(path)
            for frame in tags.getall('SYLT'):
                lyrics = _sylt_to_lrc(frame)
                if lyrics:
                    break
            if not lyrics:
                for frame in tags.getall('USLT'):
                    lyrics = _frame_text(getattr(frame, 'text', ''))
                    if lyrics.strip():
                        break
            if not lyrics.strip():
                for frame in tags.getall('TXXX'):
                    if str(getattr(frame, 'desc', '')).lower() in ('lyrics', 'unsyncedlyrics', 'syncedlyrics', 'lyric'):
                        lyrics = _frame_text(getattr(frame, 'text', ''))
                        if lyrics.strip():
                            break
            pics = tags.getall('APIC')
            if pics:
                front = [p for p in pics if getattr(p, 'type', 0) == 3] or pics
                cover = front[0].data
        elif ext in ('.m4a', '.m4b', '.mp4', '.aac'):
            from mutagen.mp4 import MP4
            tags = MP4(path).tags or {}
            lyrics = _frame_text(tags.get('©lyr'))
            covr = tags.get('covr')
            if covr:
                cover = bytes(covr[0])
        elif ext in ('.flac', '.ogg', '.oga', '.opus'):
            if ext == '.flac':
                from mutagen.flac import FLAC, Picture
                audio = FLAC(path)
                pics = list(audio.pictures)
            else:
                from mutagen import File as MFile
                from mutagen.flac import Picture
                audio = MFile(path)
                pics = []
                for b64 in (audio.tags or {}).get('metadata_block_picture', []) if audio else []:
                    with suppress(Exception):
                        pics.append(Picture(base64.b64decode(b64)))
            tags = audio.tags if audio is not None else None
            if tags:
                for key in ('syncedlyrics', 'lyrics', 'unsyncedlyrics', 'lyric', 'unsynced lyrics'):
                    value = tags.get(key)
                    if value:
                        lyrics = _frame_text(value)
                        if lyrics.strip():
                            break
            if pics:
                front = [p for p in pics if getattr(p, 'type', 0) == 3] or pics
                cover = front[0].data
    except Exception:
        pass
    return (lyrics.strip(), cover)


def _folder_cover(folder: str) -> str:
    with _dir_cover_lock:
        if folder in _dir_cover_cache:
            return _dir_cover_cache[folder]
    found = ''
    try:
        names = {n.lower(): n for n in os.listdir(folder)}
        for base in _COVER_NAMES:
            for ext in _COVER_EXTS:
                if base + ext in names:
                    found = os.path.join(folder, names[base + ext])
                    break
            if found:
                break
    except OSError:
        pass
    with _dir_cover_lock:
        _dir_cover_cache[folder] = found
    return found


from src.core.cache import looks_image, looks_image_bytes


def _local_cover_path(ident: str) -> str:
    return os.path.join(app_paths.cache_dir, 'music_covers', ident + '.img')


def _save_cover(data: bytes, ident: str) -> str:
    out = _local_cover_path(ident)
    tmp = f'{out}.{threading.get_ident()}.part'
    try:
        if not looks_image_bytes(data):
            return ''
        if os.path.isfile(out) and os.path.getsize(out) == len(data):
            return out
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(tmp, 'wb') as fh:
            fh.write(data)
        os.replace(tmp, out)
        return out
    except OSError:
        with suppress(OSError):
            os.remove(tmp)
        return ''


def _local_song(path: str, old: Song | None=None) -> Song:
    path = os.path.abspath(path)
    st = os.stat(path)
    sig = [int(st.st_mtime), st.st_size]
    ident = hashlib.blake2b(os.path.normcase(path).encode('utf-8', 'ignore'), digest_size=8).hexdigest()
    if old is not None and isinstance(old.raw, dict) and (old.raw.get('sig') == sig):
        if not old.lyric or not _parse_lrc(old.lyric):
            side = _local_sidecar(path, old.title or '', old.artist or '')
            if side and (not old.lyric or _parse_lrc(side)):
                old.lyric = side
        if not old.artwork_url or not os.path.isfile(str(old.artwork_url)):
            old.artwork_url = _folder_cover(os.path.dirname(path)) or None
        return old
    from tinytag import TinyTag
    tag = TinyTag.get(path, image=False)
    ext = os.path.splitext(path)[1].lstrip('.').lower()
    title = (tag.title or os.path.splitext(os.path.basename(path))[0] or '').strip()
    artist = (tag.artist or '').strip()
    lyric, cover = _local_extras(path)
    art = _local_cover_path(ident)
    if cover:
        art = _save_cover(cover, ident)
    elif not (os.path.isfile(art) and looks_image(art)):
        art = ''
        try:
            img = TinyTag.get(path, image=True).get_image()
            if img is not None and getattr(img, 'data', b''):
                art = _save_cover(img.data, ident)
        except Exception:
            art = ''
    if not art:
        art = _folder_cover(os.path.dirname(path))
    if not lyric or not _parse_lrc(lyric):
        side = _local_sidecar(path, title, artist)
        if side and (not lyric or _parse_lrc(side)):
            lyric = side
    raw = {'track': int(getattr(tag, 'track', 0) or 0), 'disc': int(getattr(tag, 'disc', 0) or 0), 'year': getattr(tag, 'year', None) or '', 'sig': sig}
    return Song(provider='local', id=ident, title=title, artist=artist, album=(tag.album or '').strip(), duration_s=int(tag.duration or 0) or None, ext=ext, bitrate=int(tag.bitrate or 0) or None, file_size_bytes=st.st_size, download_url=path, source='local', artwork_url=art or None, lyric=lyric or None, raw=raw)


def _local_scan(paths: list, known: dict | None=None) -> list:
    known = known or {}
    files, seen = ([], set())

    def add(p: str) -> None:
        p = os.path.abspath(p)
        if p not in seen:
            seen.add(p)
            files.append(p)
    stack = [p for p in paths if os.path.isdir(p)]
    for path in paths:
        if not os.path.isdir(path) and os.path.splitext(path)[1].lower() in _LOCAL_EXTS:
            add(path)
    while stack:
        top = stack.pop()
        try:
            with os.scandir(top) as it:
                for entry in it:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            if not entry.name.startswith('.'):
                                stack.append(entry.path)
                        elif os.path.splitext(entry.name)[1].lower() in _LOCAL_EXTS:
                            add(entry.path)
                    except OSError:
                        continue
        except OSError:
            continue
    _dir_cover_cache.clear()

    def one(path: str):
        try:
            return _local_song(path, known.get(path))
        except Exception:
            logger.debug('Could not read local track %s', path, exc_info=True)
            return None
    workers = max(4, min(16, (os.cpu_count() or 4) * 2))
    with ThreadPoolExecutor(workers, thread_name_prefix='pirachest-scan') as pool:
        songs = [s for s in pool.map(one, files, chunksize=8) if s is not None]
    return _local_sort(songs)


def _tools_job() -> None:
    stream.ensure_tools()
    provider.update_ytdlp_if_stale()

_DISCOVER_CACHE = os.path.join(app_paths.cache_dir, 'pirachest_music_discover.pkl')

_WISH_FILE = os.path.join(app_paths.config_dir, 'pirachest_soulseek_wishlist.json')

_SUB_BAD = re.compile('[<>:"/\\\\|?*\\x00-\\x1f]')

_TASTE_FILE = os.path.join(app_paths.config_dir, 'pirachest_music_taste.json')

_TASTE_SONGS = 150

_MIN_ARTIST_SONGS = 2

_ARTIST_KEYS = 12

_TASTE_HALF_LIFE = 30 * 86400.0

_ARTIST_SPLIT = re.compile('\\s*(?:,|;|&|\\bfeat\\.?|\\bft\\.?|\\bwith\\b|(?<=\\s)x(?=\\s))\\s*', re.I)

_COMPOUND = ('Tyler, The Creator', 'Earth, Wind & Fire', 'Crosby, Stills, Nash & Young', 'Simon & Garfunkel', 'Mumford & Sons', 'Hall & Oates', 'Macklemore & Ryan Lewis', 'Kool & The Gang', 'Above & Beyond', 'Years & Years')

_DISC_FLAGS = (('because', True), ('mix', True), ('library', True), ('albums', True), ('artists', True), ('new_from', True), ('new_albums', False), ('popular', False), ('popular_artists', False))

_artist_hits: dict = {}


def _disc_flags() -> dict:
    return {k: bool(getattr(app_settings, f'music_disc_{k}', d)) for k, d in _DISC_FLAGS}


def _split_artists(text: str) -> list[str]:
    text = text or ''
    kept = []
    for name in sorted({*_COMPOUND, *ytmusic.COMPOUND}, key=len, reverse=True):
        if name.casefold() in text.casefold():
            text, found = re.subn(re.escape(name), f'\x00{len(kept)}\x00', text, flags=re.I)
            if found:
                kept.append(name)
    parts = (a.strip() for a in _ARTIST_SPLIT.split(text))
    return [re.sub('\x00(\\d+)\x00', lambda m: kept[int(m[1])], a) for a in parts if a]


def _heal_taste(taste: dict) -> None:
    ytmusic.COMPOUND.update(taste.get('compound') or [])
    artists, order = (taste['artists'], taste.get('order') or [])
    for name in {*_COMPOUND, *ytmusic.COMPOUND}:
        parts = [a.strip().casefold() for a in _ARTIST_SPLIT.split(name) if a.strip()]
        if len(parts) < 2:
            continue
        if all(p in artists for p in parts):
            best = max((artists.pop(p) for p in parts), key=lambda e: e.get('s', 0.0))
            artists[name.casefold()] = {**best, 'name': name}
        folded = [n.casefold() for n in order]
        if all(p in folded for p in parts):
            at = min(folded.index(p) for p in parts)
            order = [n for n in order if n.casefold() not in parts]
            order.insert(at, name)
            taste['order'] = order


def _decayed(entry: dict, now: float) -> float:
    return entry.get('s', 0.0) * 0.5 ** ((now - entry.get('t', now)) / _TASTE_HALF_LIFE)


def _load_taste() -> dict:
    try:
        with open(_TASTE_FILE, 'r', encoding='utf-8') as fh:
            data = json.load(fh)
        if isinstance(data, dict) and isinstance(data.get('artists'), dict) and isinstance(data.get('songs'), dict):
            _heal_taste(data)
            return data
    except (OSError, ValueError):
        pass
    return {'artists': {}, 'songs': {}}


def _save_taste(payload: str) -> None:
    try:
        os.makedirs(app_paths.config_dir, exist_ok=True)
        tmp = _TASTE_FILE + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as fh:
            fh.write(payload)
        os.replace(tmp, _TASTE_FILE)
    except OSError as exc:
        logger.debug('Failed to save music taste: %s', exc)


def _taste_note(taste: dict, song) -> None:
    now = time.time()
    taste['compound'] = sorted({*(taste.get('compound') or []), *ytmusic.COMPOUND})[-500:]
    gain = 1.0
    for bucket, name, extra in (('songs', song.key, None), *(('artists', a.casefold(), a) for a in _split_artists(song.singers))):
        entry = taste[bucket].get(name) or {'s': 0.0, 'n': 0}
        if bucket == 'songs' and now - entry.get('t', 0) < 600:
            gain = 0.25
        entry['s'] = _decayed(entry, now) + gain
        entry['t'] = now
        entry['n'] = entry.get('n', 0) + 1
        if bucket == 'songs':
            try:
                data = song.to_dict()
                for key in ('raw', 'download_headers', 'download_cookies'):
                    data.pop(key, None)
                entry['song'] = data
            except Exception:
                return
        else:
            entry['name'] = extra
            entry['keys'] = list(dict.fromkeys([*(entry.get('keys') or []), song.key]))[-_ARTIST_KEYS:]
        taste[bucket][name] = entry
    songs = taste['songs']
    if len(songs) > _TASTE_SONGS:
        for key, _ in sorted(songs.items(), key=lambda kv: _decayed(kv[1], now))[:len(songs) - _TASTE_SONGS]:
            del songs[key]
    artists = taste['artists']
    if len(artists) > 300:
        for key, _ in sorted(artists.items(), key=lambda kv: _decayed(kv[1], now))[:len(artists) - 300]:
            del artists[key]


def _heard_songs(taste: dict) -> dict:
    heard: dict = {}
    for key, entry in list(taste['songs'].items()):
        for name in _split_artists((entry.get('song') or {}).get('artist') or ''):
            heard.setdefault(name.casefold(), set()).add(key)
    return heard


def _artist_rank(taste: dict) -> list[dict]:
    now = time.time()
    heard = _heard_songs(taste)
    blocked = set(taste.get('blocked') or [])
    stats = {}
    for entry in list(taste['artists'].values()):
        name = entry.get('name')
        if name:
            songs = len(heard.get(name.casefold(), set()) | set(entry.get('keys') or ()))
            stats[name.casefold()] = {'name': name, 'plays': entry.get('n', 0), 'songs': songs, 'score': _decayed(entry, now) * (1 + 0.15 * min(songs, _ARTIST_KEYS)), 'pinned': False}
    out = []
    for name in taste.get('order') or []:
        row = stats.pop(name.casefold(), None) or {'name': name, 'plays': 0, 'songs': 0, 'score': 0.0}
        out.append({**row, 'pinned': True})
    out += sorted((r for r in stats.values() if r['songs'] >= _MIN_ARTIST_SONGS), key=lambda r: r['score'], reverse=True)
    return [r for r in out if r['name'].casefold() not in blocked]


def _taste_artists(taste: dict, n: int) -> list[str]:
    return [r['name'] for r in _artist_rank(taste)[:n]]


def _curious_artists(taste: dict, n: int) -> list[str]:
    skip = {r['name'].casefold() for r in _artist_rank(taste)} | set(taste.get('blocked') or [])
    ranked = sorted(list(taste['artists'].values()), key=lambda e: e.get('t', 0), reverse=True)
    return [e['name'] for e in ranked if e.get('name') and e['name'].casefold() not in skip][:n]


def _is_blocked(taste: dict, song) -> bool:
    blocked = set(taste.get('blocked') or [])
    return bool(blocked) and any(a.casefold() in blocked for a in _split_artists(song.singers))


def _taste_songs(taste: dict, n: int, minimum: int=1) -> list:
    now = time.time()
    ranked = sorted(taste['songs'].values(), key=lambda e: _decayed(e, now), reverse=True)
    out = []
    for entry in ranked:
        if entry.get('n', 0) < minimum or not isinstance(entry.get('song'), dict):
            continue
        try:
            out.append(Song.from_dict(entry['song']))
        except Exception:
            continue
        if len(out) >= n:
            break
    return out


def _safe(fn, *args, default=None):
    try:
        return fn(*args)
    except Exception:
        return default


def _wait(future, default=None, timeout=None):
    try:
        return future.result(timeout) or default
    except Exception:
        return default


def _artist_hit(name: str):
    key = name.casefold()
    if key not in _artist_hits:
        hits = _safe(ytmusic.search_artists, name, 1, default=[]) or []
        _artist_hits[key] = hits[0] if hits else None
    return _artist_hits[key]


def _mix_job(taste: dict, seed, known: set) -> list:
    seeds = [s for s in _taste_songs(taste, 8) if (seed is None or s.key != seed.key) and not _is_blocked(taste, s)][:2]
    jobs = [spawn(_safe, ytmusic.search_songs, n, 10, default=[]) for n in _taste_artists(taste, 3)]
    jobs += [spawn(_safe, ytmusic.radio, stream.video_id(s), default=[]) for s in seeds]
    lists = [_wait(f, []) for f in jobs]
    out, seen, per_artist = ([], set(known), {})
    for i in range(max((len(x) for x in lists), default=0)):
        for items in lists:
            if i >= len(items) or items[i].key in seen or _is_blocked(taste, items[i]):
                continue
            artist = next(iter(_split_artists(items[i].singers)), '').casefold()
            if per_artist.get(artist, 0) < 3:
                per_artist[artist] = per_artist.get(artist, 0) + 1
                seen.add(items[i].key)
                out.append(items[i])
    return out[:20]


def _releases(name: str) -> list:
    hit = _artist_hit(name)
    return ytmusic.artist_releases(hit['id']) if hit else []


def _new_from_job(names: list[str]) -> list:
    lists = [_wait(f, []) for f in [spawn(_safe, _releases, n, default=[]) for n in names]]
    out, seen = ([], set())
    for i in range(max((len(x) for x in lists), default=0)):
        for items in lists:
            if i < len(items) and items[i]['id'] not in seen:
                seen.add(items[i]['id'])
                out.append(items[i])
    return out[:14]


def _new_music_job() -> list:
    names = _taste_artists(_load_taste(), 5)
    return _new_from_job(names) if names else []


def _discover_job(seed, taste: dict, flags: dict) -> dict:
    if seed is not None and _is_blocked(taste, seed):
        seed = None
    data = {'because': seed.song_name if seed is not None else '', 'radio': [], 'mix': [], 'library': [], 'songs': [], 'albums': [], 'artists': [], 'your_artists': [], 'new_from': [], 'flags': dict(flags)}
    top = _taste_artists(taste, 10) if flags['artists'] or flags['new_from'] else []
    end = time.monotonic() + 12
    late = []
    futures = []

    def start(fn, *args, **kwargs):
        futures.append(spawn(fn, *args, **kwargs))
        return futures[-1]

    def got(future, default):
        if future is None:
            return default
        try:
            return future.result(max(0.1, end - time.monotonic())) or default
        except Exception:
            late.append(1)
            return default
    try:
        generic = start(_safe, ytmusic.discover, default={}) if flags['popular'] or flags['new_albums'] or flags['popular_artists'] else None
        radio = start(_safe, ytmusic.radio, stream.video_id(seed), default=[]) if seed is not None and flags['because'] else None
        library = _taste_songs(taste, 20) if flags['library'] else []
        known = {s.key for s in _taste_songs(taste, _TASTE_SONGS, 1)}
        mix = start(_mix_job, taste, seed, known) if flags['mix'] else None
        hits = [start(_artist_hit, name) for name in top[:10]] if flags['artists'] else []
        new_from = start(_new_from_job, top[:5]) if flags['new_from'] and top else None
        base = got(generic, {})
        data['radio'] = got(radio, [])
        data['mix'] = got(mix, [])
        data['your_artists'] = list({h['id']: h for h in (got(f, None) for f in hits) if h}.values())
        data['new_from'] = got(new_from, [])
    finally:
        for future in futures:
            future.cancel()
    data['library'] = library
    data['songs'] = base.get('songs') or []
    data['albums'] = base.get('albums') or []
    data['artists'] = base.get('artists') or []
    for key in ('radio', 'mix', 'library', 'songs'):
        data[key] = [s for s in data[key] if not _is_blocked(taste, s)]
    if late:
        return data
    with suppress(Exception):
        os.makedirs(app_paths.cache_dir, exist_ok=True)
        with open(_DISCOVER_CACHE + '.tmp', 'wb') as fh:
            pickle.dump(data, fh)
        os.replace(_DISCOVER_CACHE + '.tmp', _DISCOVER_CACHE)
    return data


def _load_discover() -> dict | None:
    try:
        with open(_DISCOVER_CACHE, 'rb') as fh:
            data = pickle.load(fh)
    except Exception:
        return None
    if not isinstance(data, dict) or not isinstance(data.get('flags'), dict):
        return None
    return data


def _load_wishes() -> list:
    try:
        with open(_WISH_FILE, 'r', encoding='utf-8') as fh:
            raw = json.load(fh)
        return [w for w in raw if isinstance(w, dict) and w.get('q')]
    except (OSError, ValueError, TypeError):
        return []


def _save_wishes(wishes: list) -> None:
    with suppress(OSError):
        os.makedirs(app_paths.config_dir, exist_ok=True)
        with open(_WISH_FILE, 'w', encoding='utf-8') as fh:
            json.dump(wishes, fh, ensure_ascii=False)


def _n_songs(n: int) -> str:
    if n == 1:
        return tr('music.one_song').format(n=n)
    if n == 2:
        return tr('music.two_songs').format(n=n)
    if 3 <= n % 100 <= 10:
        return tr('music.few_songs').format(n=n)
    return tr('music.n_songs').format(n=n)
