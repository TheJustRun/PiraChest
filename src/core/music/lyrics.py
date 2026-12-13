from __future__ import annotations
import xml.etree.ElementTree as ET
from PySide6.QtCore import QObject, QRunnable, Signal
from src.core.models import MusicItem as Song
from concurrent.futures import wait as _futures_wait
from src.core.config import paths as app_paths
from src.core.cache import cache
from rapidfuzz import fuzz
import json
from src.core.music import metadata, stream
from src.core.worker import NET, Priority, spawn
import os
import re
from contextlib import suppress
from .player import _BL_URL, _LRC_RE, _first_artist, _http, logger, music_settings


_RECENT_LIMIT = 100

_RECENT_FILE = os.path.join(app_paths.config_dir, 'pirachest_music_recent.json')


def _load_recent() -> list:
    try:
        with open(_RECENT_FILE, 'r', encoding='utf-8') as fh:
            raw = json.load(fh)
    except (OSError, ValueError):
        return []
    if not isinstance(raw, list):
        return []
    songs = []
    for item in raw[:_RECENT_LIMIT]:
        if not isinstance(item, dict):
            continue
        try:
            songs.append(Song.from_dict(item))
        except Exception:
            continue
    return songs


def _save_recent(songs: list) -> None:
    payload = []
    for song in songs[:_RECENT_LIMIT]:
        try:
            data = song.to_dict()
        except Exception:
            continue
        for key in ('raw', 'download_headers', 'download_cookies'):
            data.pop(key, None)
        payload.append(data)
    try:
        os.makedirs(app_paths.config_dir, exist_ok=True)
        tmp = _RECENT_FILE + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump(payload, fh, ensure_ascii=False)
        os.replace(tmp, _RECENT_FILE)
    except OSError as exc:
        logger.debug('Failed to save recent music: %s', exc)

_WORD_RE = re.compile('<(\\d+):(\\d+(?:\\.\\d+)?)>([^<]*)')


def _parse_lrc(text: str | None, words: bool=False) -> list[tuple]:
    text = text or ''
    off = 0
    tag = re.search('\\[offset:\\s*([+-]?\\d+)\\]', text, re.I)
    if tag:
        off = int(tag.group(1))
    out = []
    for line in text.splitlines():
        ms = list(_LRC_RE.finditer(line))
        if not ms:
            continue
        raw = _LRC_RE.sub('', line)
        toks = [(max(0, int((int(m[1]) * 60 + float(m[2])) * 1000) + off), m[3]) for m in _WORD_RE.finditer(raw)]
        body = (''.join((w for _, w in toks)) if toks else raw).strip()
        spans, pos = (None, 0)
        if words and len(toks) > 1 and (len(ms) == 1):
            spans = []
            for (s, w), (e, _) in zip(toks, toks[1:]):
                spans.append((s, e, pos, pos + len(w.rstrip())))
                pos += len(w)
        for m in ms:
            t0 = max(0, int((int(m[1]) * 60 + float(m[2])) * 1000) + off)
            out.append((t0, body, spans) if words else (t0, body))
    out.sort(key=lambda x: x[0])
    return out

_LRC_NOISE = re.compile('[\\(\\[\\uff08\\u3010][^\\)\\]\\uff09\\u3011]*[\\)\\]\\uff09\\u3011]|feat\\.?.*$|ft\\.?.*$|karaoke|instrumental|tribute version|originally performed by.*|\\u4f34\\u594f|\\u9ad8\\u97f3\\u8d28|\\u5e26\\u526f\\u6b4c|\\u5e26\\u7537\\u58f0|remix|version', re.I)


def _lrc_clean(text: str) -> str:
    return re.sub('\\s+', ' ', _LRC_NOISE.sub(' ', text or '')).strip(' -_.')


def _lrc_candidates(song) -> list[tuple[str, str]]:
    title, artist = ((song.song_name or '').strip(), _first_artist(song))
    out: list[tuple[str, str]] = []

    def add(t: str, a: str) -> None:
        t, a = (t.strip(), a.strip())
        if t and (t, a) not in out:
            out.append((t, a))
    add(title, artist)
    if ' - ' in title:
        left, right = (x.strip() for x in title.split(' - ', 1))
        add(_lrc_clean(right), left)
        add(_lrc_clean(right), artist)
        add(_lrc_clean(left), artist)
    add(_lrc_clean(title), artist)
    add(_lrc_clean(title), '')
    return out[:5]


def _ttml_ms(v: str) -> int:
    if v.endswith('s'):
        return int(float(v[:-1]) * 1000)
    return int(sum((float(x) * 60 ** i for i, x in enumerate(reversed(v.split(':'))))) * 1000)


def _ts(ms: int) -> str:
    return f'{ms // 60000}:{ms % 60000 / 1000:06.3f}'


def _syllables(el, out: list) -> None:
    for c in el:
        if any((k.endswith('role') and c.get(k) in ('x-translation', 'x-roman') for k in c.attrib)):
            continue
        if len(c):
            _syllables(c, out)
        elif c.text and c.get('begin'):
            out.append([_ttml_ms(c.get('begin')), c.text])
        if out and c.tail and c.tail.isspace() and ('\n' not in c.tail):
            out[-1][1] += ' '


def _ttml_lrc(ttml: str) -> str:
    out = []
    for p in (e for e in ET.fromstring(ttml).iter() if e.tag.endswith('p')):
        begin = p.get('begin')
        if not begin:
            continue
        toks: list = []
        _syllables(p, toks)
        if toks:
            toks[-1][1] = toks[-1][1].rstrip()
            end = _ttml_ms(p.get('end')) if p.get('end') else toks[-1][0] + 500
            out.append(f'[{_ts(_ttml_ms(begin))}]' + ''.join((f'<{_ts(s)}>{w}' for s, w in toks)) + f'<{_ts(end)}>')
        elif (text := ' '.join(''.join(p.itertext()).split())):
            out.append(f'[{_ts(_ttml_ms(begin))}]{text}')
    return '\n'.join(out)


def _qrc_lrc(xml: str) -> str:
    node = next((e for e in ET.fromstring(xml).iter() if e.tag.startswith('Lyric_')), None)
    out = []
    for line in (node.get('LyricContent') if node is not None else '').splitlines():
        m = re.match('\\[(\\d+),(\\d+)\\](.*)', line)
        toks = re.findall('(.*?)\\((\\d+),(\\d+)\\)', m[3]) if m else []
        if toks:
            out.append(f'[{_ts(int(m[1]))}]' + ''.join((f'<{_ts(int(s))}>{w}' for w, s, _ in toks)) + f'<{_ts(int(toks[-1][1]) + int(toks[-1][2]))}>')
    return '\n'.join(out)

_BL_SOURCES = (('getLyrics', 'ttml', _ttml_lrc), ('ttml/getLyrics', 'lyrics', _ttml_lrc), ('qq/getLyrics', 'lyrics', _qrc_lrc), ('kugou/getLyrics', 'lyrics', lambda text: text))


def _lrc_ok(text: str, dur: int) -> bool:
    lines = _parse_lrc(text)
    if len(lines) < 2:
        return bool(lines) and (not dur)
    return not dur or (lines[0][0] <= dur * 1000 and lines[-1][0] <= dur * 1000 + 15000)


def _bl_get(path: str, field: str, convert, params: dict, dur: int) -> str:
    try:
        r = _http.get(_BL_URL + path, params=params, timeout=6)
        if r.status_code == 200:
            data = r.json()
            for key in (field, 'lyrics', 'lrc', 'ttml'):
                raw = data.get(key) if isinstance(data, dict) else None
                if not isinstance(raw, str) or not raw:
                    continue
                try:
                    text = convert(raw)
                except Exception:
                    text = raw
                if _lrc_ok(text, dur):
                    return text
        logger.debug('BetterLyrics %s %r -> %s', path, params['s'], r.status_code)
    except Exception as exc:
        logger.debug('BetterLyrics %s %r failed: %s', path, params['s'], exc)
    return ''


def _lrclib(cands: list, dur: int) -> tuple[str, str]:
    best, pick = (0, None)
    for title, artist in cands[:2]:
        try:
            params = {'track_name': title, 'artist_name': artist}
            if dur:
                params['duration'] = dur
            r = _http.get('https://lrclib.net/api/search', params=params, timeout=8)
            items = r.json() if r.status_code == 200 else []
        except Exception as exc:
            logger.debug('LRCLIB %r failed: %s', title, exc)
            continue
        q = f'{artist} {title}'.casefold()
        for it in items[:10]:
            if it.get('instrumental') or (dur and it.get('duration') and (abs(it['duration'] - dur) > 4)):
                continue
            score = fuzz.token_set_ratio(q, f'{it.get('artistName', '')} {it.get('trackName', '')}'.casefold())
            score += 5 * bool(it.get('syncedLyrics'))
            if score > best:
                best, pick = (score, it)
        if best >= 90:
            break
    return (pick.get('syncedLyrics') or '', pick.get('plainLyrics') or '') if pick and best >= 80 else ('', '')


def _local_lrc(song) -> str:
    dur = int(getattr(song, 'duration_s', 0) or 0)
    lyric = getattr(song, 'lyric', None) or ''
    if lyric and _parse_lrc(lyric):
        return lyric
    path = str(getattr(song, 'download_url', '') or '')
    if path and '://' not in path and os.path.isfile(path):
        side = _local_sidecar(path, getattr(song, 'title', '') or '', getattr(song, 'artist', '') or '')
        if side and _parse_lrc(side):
            return side
    text = _plain_lrc(lyric, dur)
    if text:
        return text
    if '://' in path or not path:
        return ''
    try:
        if not os.path.isfile(path):
            return ''
        return _plain_lrc(_local_sidecar(path, getattr(song, 'title', '') or '', getattr(song, 'artist', '') or ''), dur)
    except OSError:
        return ''


def _prefer_online(song=None) -> bool:
    on = bool(getattr(music_settings, 'prefer_online_lyrics', False))
    return on and (song is None or getattr(song, 'provider', '') == 'local')


def _fetch_lrc_text(song) -> str:
    if _prefer_online(song):
        try:
            text = _fetch_lrc_online(song, 'music_lrc_o', False)
        except Exception:
            logger.debug('Online lyrics failed for a local track', exc_info=True)
            text = ''
        return text or _local_lrc(song)
    return _fetch_lrc_online(song, 'music_lrc', True)


def _fetch_lrc_online(song, ns: str, use_local: bool) -> str:
    name = f'{song.song_name}|{_first_artist(song)}|{int(song.duration_s or 0)}'.casefold()
    if use_local and getattr(song, 'provider', '') == 'local':
        local = _local_lrc(song)
        if local:
            return local
    hit = cache.load(ns, name, ttl_seconds=30 * 86400)
    if hit is not None:
        return hit['t']
    if use_local:
        local = _local_lrc(song)
        if local:
            return local
    if cache.load('music_lrc_miss', name, ttl_seconds=86400) is not None:
        return ''
    cands = [c for c in _lrc_candidates(song) if c[1]][:3]
    if cands:
        cands += [(cands[0][0], a) for a in dict.fromkeys((x.strip() for x in (song.singers or '').split(',')[1:3])) if a]
    seen: set = set()
    cands = [c for c in cands if not (c[0].casefold(), c[1].casefold()) in seen and (not seen.add((c[0].casefold(), c[1].casefold())))][:4]
    ref = None if str(song.download_url or '').startswith('ytmusic:') else metadata.canonical(song.song_name, _first_artist(song))
    if ref and (ref.title, ref.artist.split(',')[0].strip()) not in cands:
        cands.insert(0, (ref.title, ref.artist.split(',')[0].strip()))
        cands = cands[:4]
    ref = ref or song
    dur = int(ref.duration_s or song.duration_s or 0)
    full = {k: v for k, v in (('al', ref.album or song.album or ''), ('d', dur), ('videoId', stream.video_id(song) if ref is song else '')) if v}
    variants = [(c, {}) for c in cands]
    if full and cands:
        variants.insert(0, (cands[0], full))
    jobs = [(path, field, conv, {'s': t, 'a': a, **extra}) for rank, (path, field, conv) in enumerate(_BL_SOURCES) for (t, a), extra in variants[:2 if rank == 0 else 1]]
    text = ''
    futs = []
    try:
        lib = spawn(_lrclib, cands, dur, priority=Priority.LOW, pool=NET)
        futs = [spawn(_bl_get, *j, dur, priority=Priority.LOW, pool=NET) for j in jobs]
        done, _ = _futures_wait(futs, timeout=8)
        for fut in futs:
            if fut in done:
                try:
                    text = fut.result() or text
                except Exception:
                    pass
                if text:
                    break
        if not text:
            try:
                synced, plain = lib.result(timeout=2)
            except Exception:
                synced, plain = ('', '')
            text = synced if _lrc_ok(synced, dur) else _plain_lrc(plain, dur) if plain else ''
    finally:
        for fut in futs:
            fut.cancel()
    cache.save(ns if text else 'music_lrc_miss', name, {'t': text})
    return text


class _LrcSignals(QObject):
    finished = Signal(str, str)


class _LrcTask(QRunnable):
    def __init__(self, song, signals):
        super().__init__()
        self.song, self.signals = (song, signals)

    def run(self) -> None:
        try:
            text = _fetch_lrc_text(self.song)
        except Exception:
            logger.warning('Lyrics task failed', exc_info=True)
            text = ''
        self.signals.finished.emit(self.song.key + ('\x00o' if _prefer_online(self.song) else ''), text)

_PLAIN_TAG = re.compile('^\\[[^\\]]*\\]$')

_ENCODINGS = ('utf-8-sig', 'utf-16', 'cp1252')


def _read_text(path: str) -> str:
    try:
        with open(path, 'rb') as fh:
            data = fh.read(2000000)
    except OSError:
        return ''
    if data[:2] in (b'\xff\xfe', b'\xfe\xff'):
        with suppress(Exception):
            return data.decode('utf-16')
    for enc in _ENCODINGS:
        try:
            return data.decode(enc)
        except (UnicodeDecodeError, UnicodeError):
            continue
    return data.decode('utf-8', 'replace')

_CUE_TIME = re.compile('(?:(\\d+):)?(\\d{1,2}):(\\d{2})[.,](\\d{1,3})\\s*-->')


def _cues_to_lrc(text: str) -> str:
    out, lines, start = ([], text.splitlines(), None)
    for line in lines + ['']:
        m = _CUE_TIME.search(line)
        if m:
            start = (int(m[1] or 0) * 3600 + int(m[2]) * 60 + int(m[3])) * 1000 + int(m[4].ljust(3, '0'))
            body = []
        elif start is not None and line.strip():
            body.append(re.sub('<[^>]+>', '', line).strip())
        elif start is not None and (not line.strip()) and body:
            out.append(f'[{_ts(start)}]{' '.join(body)}')
            start = None
    return '\n'.join(out)


def _sidecar_text(side: str) -> str:
    text = _read_text(side)
    ext = os.path.splitext(side)[1].lower()
    if ext in ('.srt', '.vtt'):
        return _cues_to_lrc(text)
    if ext in ('.ttml', '.xml', '.dfxp'):
        with suppress(Exception):
            return _ttml_lrc(text)
        return ''
    return text


def _local_sidecar(path: str, title: str='', artist: str='') -> str:
    base = os.path.splitext(path)[0]
    folder = os.path.dirname(path)
    stem = os.path.basename(base)
    names = [stem] + ([f'{artist} - {title}', title] if title else [])
    dirs = [folder, os.path.join(folder, 'lyrics'), os.path.join(folder, 'Lyrics')]
    timed_exts = ('.lrc', '.LRC', '.srt', '.vtt', '.ttml')
    plain = ''
    for d in dirs:
        for n in names:
            for ext in timed_exts + ('.txt',):
                side = os.path.join(d, n + ext)
                if os.path.isfile(side):
                    text = _sidecar_text(side)
                    if not text.strip():
                        continue
                    if ext != '.txt' or _parse_lrc(text):
                        return text
                    plain = plain or text
    return plain


def _plain_lrc(text: str | None, dur: int=0) -> str:
    if _parse_lrc(text):
        return text or ''
    lines = [line.strip() for line in (text or '').splitlines()]
    lines = [line for line in lines if line and (not _PLAIN_TAG.match(line))]
    if len(lines) < 2:
        return ''
    step = (dur * 1000 if dur else len(lines) * 4000) / len(lines)
    return '\n'.join((f'[{_ts(int(i * step))}]{line}' for i, line in enumerate(lines)))
