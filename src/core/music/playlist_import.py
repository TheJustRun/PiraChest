from __future__ import annotations

import csv
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from rapidfuzz import fuzz

from src.core.models import MusicItem
from src.core.music import ytmusic

logger = logging.getLogger(__name__)

ACCEPT = 68
_COLS = {
    'title': ('track name', 'track', 'title', 'song', 'song name', 'name', 'track title', 'song title', 'track_name'),
    'artist': ('artist name(s)', 'artist name', 'artist', 'artists', 'artist(s)', 'artist_name', 'album artist'),
    'album': ('album name', 'album', 'album_name', 'album title'),
    'dur': ('duration (ms)', 'duration_ms', 'duration ms', 'duration', 'duration (s)', 'length', 'time'),
    'explicit': ('explicit',),
}
_VERSION = re.compile(r'\b(live|remix|acoustic|instrumental|karaoke|cover|sped up|slowed|reverb|nightcore|'
                      r'demo|extended|8d|tribute|mashup|bootleg)\b', re.I)
_SEP = re.compile(r'\s*[;,&]\s*|\s+(?:feat\.?|ft\.?|x)\s+', re.I)
_FEAT = re.compile(r'[\s.]+(?:feat|ft)\b.*$')
_PUNCT = re.compile(r'[^\w\s]')
_VAR = re.compile(r'[(\[]([^)\]]*)[)\]]|\s-\s(.*)$')
_BENIGN = re.compile(r'\b(?:remaster(?:ed)?|\d{4}|mono|stereo|deluxe|single|radio|edit|version|original|explicit|bonus|track)\b|\b(?:feat|ft|with|from)\b.*')


@dataclass
class Row:
    idx: int
    title: str
    artist: str
    album: str = ''
    secs: int = 0
    explicit: bool | None = None
    status: str = 'pending'
    score: float = 0.0
    pick: MusicItem | None = None


def _secs(v: str) -> int:
    try:
        if ':' in v:
            m, s = v.rsplit(':', 1)
            return int(m) * 60 + int(float(s))
        n = float(v)
    except ValueError:
        return 0
    return int(n / 1000) if n > 10000 else int(n)


def parse(path: str) -> list[Row]:
    with open(path, newline='', encoding='utf-8-sig', errors='replace') as fh:
        rd = csv.DictReader(fh)
        cols: dict[str, str] = {}
        for h in rd.fieldnames or ():
            for name, aliases in _COLS.items():
                if h.strip().casefold() in aliases:
                    cols.setdefault(name, h)
        if 'title' not in cols:
            raise ValueError('No track name column found')
        get = lambda r, k: (r.get(cols[k]) or '').strip() if k in cols else ''
        rows = []
        for r in rd:
            title = get(r, 'title')
            if title:
                ex = get(r, 'explicit').casefold()
                rows.append(Row(len(rows), title, get(r, 'artist'), get(r, 'album'), _secs(get(r, 'dur')),
                                ex == 'true' if ex in ('true', 'false') else None))
    return rows


def _base(t: str) -> str:
    t = _FEAT.sub('', ytmusic._VARIANT.sub('', t.casefold()))
    return ' '.join(_PUNCT.sub(' ', t).split()) or t.strip()


def _artists(t: str) -> str:
    return ' '.join(_PUNCT.sub(' ', _SEP.sub(' ', t.casefold())).split())


def _tags(t: str) -> set[str]:
    return {m.casefold() for m in _VERSION.findall(t)}


def _var(t: str) -> frozenset:
    text = _BENIGN.sub(' ', ' '.join(a or b for a, b in _VAR.findall(t.casefold())))
    return frozenset(_PUNCT.sub(' ', text).split())


def _prep(row: Row) -> tuple:
    return _base(row.title), _artists(row.artist), _tags(row.title), _var(row.title)


def score(row: Row, s, pre: tuple | None = None) -> float:
    bt, ra, rt, rv = pre or _prep(row)
    bc = _base(s.title)
    t = fuzz.ratio(bt, bc)
    if t < 90:
        t = max(t, fuzz.token_sort_ratio(bt, bc))
    a = fuzz.token_set_ratio(ra, _artists(s.artist)) if ra else 70
    sc = 0.6 * t + 0.4 * a
    alt = rt != _tags(s.title)
    if rv != _var(s.title):
        sc -= 15
    close = False
    if row.secs and s.duration_s:
        d = abs(row.secs - s.duration_s)
        close = d <= 2
        sc += 6 if close else 0 if d <= 5 else -d if d <= 10 else -min(30, d * 1.5)
    if row.album and s.album and fuzz.token_set_ratio(row.album.casefold(), s.album.casefold()) >= 85:
        sc += 4
    if row.explicit is not None and row.explicit != ytmusic.is_explicit(s):
        sc -= 4
    if alt or (t < 70 and not (close and a >= 85)):
        sc = min(sc, ACCEPT - 1)
    return max(0.0, min(100.0, sc))


def _match(row: Row) -> None:
    pre = _prep(row)
    first = _SEP.split(row.artist)[0].strip() if row.artist else ''
    queries = dict.fromkeys((f'{first} {row.title}'.strip(), f'{first} {pre[0]}'.strip(),
                             f'{row.title} {row.album}'.strip()))
    seen: dict[str, MusicItem] = {}
    best = (0.0, None)
    for q in queries:
        seen.update({s.id: s for s in ytmusic.search_songs(q, 6)})
        best = max(((score(row, s, pre), s) for s in seen.values()), key=lambda x: x[0], default=(0.0, None))
        if best[0] >= ACCEPT + 10:
            break
    if best[1] is None:
        row.status = 'failed'
        return
    row.score, row.pick = best
    row.status = 'matched' if row.score >= ACCEPT else 'missing'
    if row.status == 'missing':
        row.pick = None


class Importer:
    def __init__(self, rows: list[Row]):
        self.rows = rows
        self._cur = 0

    def run(self, progress=None, workers: int = 12) -> None:
        lock = threading.Lock()
        total = len(self.rows)
        for attempt in range(2):
            groups: dict[tuple, list[Row]] = {}
            for r in self.rows:
                if r.status in ('pending', 'failed'):
                    groups.setdefault((r.title.casefold(), r.artist.casefold(), r.secs), []).append(r)
            if not groups:
                return
            if attempt:
                time.sleep(1.0)
            state = [total - sum(map(len, groups.values())), 0]

            def one(rs: list[Row]) -> None:
                try:
                    _match(rs[0])
                except Exception:
                    logger.debug('match failed for %r', rs[0].title, exc_info=True)
                    rs[0].status = 'failed'
                for o in rs[1:]:
                    o.status, o.score, o.pick = rs[0].status, rs[0].score, rs[0].pick
                with lock:
                    state[0] += len(rs)
                    d = state[0]
                    emit = progress is not None and (d - state[1] >= 10 or d == total)
                    if emit:
                        state[1] = d
                if emit:
                    progress(d, total)

            with ThreadPoolExecutor(workers, thread_name_prefix='pirachest-import') as pool:
                list(pool.map(one, groups.values()))

    def drain(self, final: bool = False) -> list[MusicItem]:
        out = []
        while self._cur < len(self.rows) and (final or self.rows[self._cur].status in ('matched', 'missing')):
            r = self.rows[self._cur]
            self._cur += 1
            if r.status == 'matched' and r.pick is not None:
                out.append(r.pick)
        return out

    def unmatched(self) -> list[Row]:
        return [r for r in self.rows if r.status != 'matched']


def _selfcheck() -> None:
    from types import SimpleNamespace as NS
    row = Row(0, 'Karma Police', 'Radiohead', 'OK Computer', 261)
    ok = NS(id='a', title='Karma Police', artist='Radiohead', album='OK Computer', duration_s=261, download_url='')
    live = NS(id='b', title='Karma Police (Live)', artist='Radiohead', album='', duration_s=262, download_url='')
    other = NS(id='c', title='Karma Police', artist='Someone Else', album='', duration_s=300, download_url='')
    feat = Row(1, 'LOYALTY. FEAT. RIHANNA.', 'Kendrick Lamar;Rihanna', '', 227)
    lyt = NS(id='d', title='LOYALTY. (feat. Rihanna)', artist='Kendrick Lamar, Rihanna', album='', duration_s=227, download_url='')
    jp = Row(2, '黄昏のBAY CITY', 'Junko Yagami', '', 240)
    jps = NS(id='e', title='Tasogare no Bay City', artist='Junko Yagami', album='', duration_s=240, download_url='')
    assert score(row, ok) >= ACCEPT + 12 > ACCEPT > score(row, live) and score(row, other) < ACCEPT
    arab = Row(3, 'Space Song - Arabic Version', 'YAD Oud', '', 70)
    plain = NS(id='f', title='Space Song', artist='YAD Oud', album='', duration_s=320, download_url='')
    assert score(arab, plain) < ACCEPT
    assert score(feat, lyt) >= ACCEPT and score(jp, jps) >= ACCEPT
    assert _secs('215000') == 215 and _secs('3:35') == 215


if __name__ == '__main__':
    _selfcheck()
    print('ok')
