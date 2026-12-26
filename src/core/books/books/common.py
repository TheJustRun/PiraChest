from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import tempfile
import time
from dataclasses import asdict, dataclass, field, fields
from concurrent.futures import ThreadPoolExecutor, wait
from typing import Any, Callable, Optional

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from src.core.net import ensure_requests_guard as _ensure_requests_guard
_ensure_requests_guard()

logger = logging.getLogger(__name__)

REQUEST_TIMEOUT = 20
USER_AGENT = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
              '(KHTML, like Gecko) Chrome/124.0 Safari/537.36 PiraChest/1.0')
COVER_DIR = os.path.join(tempfile.gettempdir(), 'pirachest', 'book_covers')
_COVER_MAX_AGE = 30 * 86400
_MAX_COVER_BYTES = 8 * 1024 * 1024

_session: Optional[requests.Session] = None
_probe: Optional[requests.Session] = None
_session_lock = threading.Lock()


def _make_session(retry: Retry) -> requests.Session:
    try:
        from src.core.net import guarded_requests
    except ImportError:
        s = requests.Session()
    else:
        s = guarded_requests(24)
    s.headers.update({'User-Agent': USER_AGENT})
    for adapter in s.adapters.values():
        if isinstance(adapter, HTTPAdapter):
            adapter.max_retries = retry
    return s


def session() -> requests.Session:
    global _session
    if _session is None:
        with _session_lock:
            if _session is None:
                _session = _make_session(Retry(
                    total=2, connect=1, read=1, backoff_factor=0.4,
                    status_forcelist=(429, 500, 502, 503, 504),
                    allowed_methods=('GET', 'POST'), respect_retry_after_header=True,
                    raise_on_status=False))
    return _session


def probe_session() -> requests.Session:
    global _probe
    if _probe is None:
        with _session_lock:
            if _probe is None:
                _probe = _make_session(Retry(total=0, raise_on_status=False))
    return _probe


def reset_session() -> None:
    global _session, _probe
    with _session_lock:
        olds, _session, _probe = [_session, _probe], None, None
    for old in olds:
        if old is not None:
            try:
                old.close()
            except Exception:
                pass


def clean_url(url: str) -> str:
    return (url or '').strip().rstrip('/')


def split_list(value: Any) -> list[str]:
    if isinstance(value, (list, tuple)):
        items = value
    else:
        items = re.split(r'[,;\s]+', str(value or ''))
    out, seen = [], set()
    for item in items:
        text = str(item or '').strip()
        key = text.lower()
        if text and key not in seen:
            seen.add(key)
            out.append(text)
    return out


def safe_filename(name: str, fallback: str = 'book') -> str:
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', ' ', str(name or ''))
    text = re.sub(r'\s+', ' ', text).strip(' .')
    return text[:150] or fallback


def default_downloads_dir() -> str:
    from src.core.config import settings
    return getattr(settings, 'download_dir_books', '') or os.path.join(settings.download_dir, 'books')


@dataclass
class BookItem:
    id: str
    source: str
    hash: str = ''
    md5: str = ''
    title: str = ''
    author: str = ''
    year: str = ''
    format: str = ''
    size: str = ''
    filesize: int = 0
    language: str = ''
    rating: str = ''
    cover_url: str = ''
    description: str = ''
    publisher: str = ''
    series: str = ''
    pages: str = ''
    isbn: str = ''
    href: str = ''
    download: str = ''
    date: str = ''
    content_type: str = ''
    categories: list[str] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def key(self) -> str:
        return f'{self.source}:{self.id or self.md5 or self.hash}'

    @property
    def web_url(self) -> str:
        if self.href and self.href.startswith('http'):
            return self.href
        if self.source == 'libgen' and self.href:
            from src.core.books.books import libgen as lg
            return lg.book_url(self.href)
        return self.href

    @property
    def subtitle(self) -> str:
        parts = [self.author, self.year, (self.format or '').upper(), self.size]
        return ' · '.join(str(p) for p in parts if p and str(p) != 'N/A')

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> 'BookItem':
        names = {f.name for f in fields(cls)}
        kwargs = {k: v for k, v in (data or {}).items() if k in names}
        kwargs.setdefault('id', '')
        kwargs.setdefault('source', 'libgen')
        kwargs['categories'] = list(kwargs.get('categories') or [])
        extra = kwargs.get('extra')
        kwargs['extra'] = dict(extra) if isinstance(extra, dict) else {}
        return cls(**kwargs)


@dataclass
class BookSearchResult:
    entries: list[BookItem]
    has_more: bool = False
    total: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {'entries': [e.to_dict() for e in self.entries], 'has_more': self.has_more, 'total': self.total}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> 'BookSearchResult':
        return cls(
            entries=[BookItem.from_dict(e) for e in (data or {}).get('entries') or []],
            has_more=bool((data or {}).get('has_more')),
            total=int((data or {}).get('total') or 0),
        )


def _prune_covers() -> None:
    cutoff = time.time() - _COVER_MAX_AGE
    try:
        for name in os.listdir(COVER_DIR):
            path = os.path.join(COVER_DIR, name)
            try:
                if os.path.getmtime(path) < cutoff:
                    os.remove(path)
            except OSError:
                pass
    except OSError:
        pass


_pruned = False


def fetch_cover(url: str) -> str:
    if not url or not url.startswith('http'):
        return url or ''
    path = os.path.join(COVER_DIR, hashlib.sha1(url.encode('utf-8')).hexdigest() + '.img')
    if os.path.isfile(path) and os.path.getsize(path) > 0:
        return path
    global _pruned
    tmp = f'{path}.{threading.get_ident()}.part'
    try:
        os.makedirs(COVER_DIR, exist_ok=True)
        if not _pruned:
            _pruned = True
            _prune_covers()
        resp = session().get(url, timeout=REQUEST_TIMEOUT, stream=True)
        resp.raise_for_status()
        ctype = (resp.headers.get('Content-Type') or '').lower()
        if ctype and 'image' not in ctype:
            raise ValueError('not an image')
        total = 0
        with open(tmp, 'wb') as fh:
            for chunk in resp.iter_content(65536):
                total += len(chunk)
                if total > _MAX_COVER_BYTES:
                    raise ValueError('cover too large')
                fh.write(chunk)
        if not total:
            raise ValueError('empty cover')
        os.replace(tmp, path)
        return path
    except Exception as exc:
        logger.debug('Book cover fetch failed for %s: %s', url, exc)
        try:
            os.remove(tmp)
        except OSError:
            pass
        return url


def localize_covers(books: list[BookItem]) -> None:
    todo = [b for b in books if b.cover_url.startswith('http')]
    if not todo:
        return
    with ThreadPoolExecutor(max_workers=8) as pool:
        for book, path in zip(todo, pool.map(lambda b: fetch_cover(b.cover_url), todo)):
            book.cover_url = path


class BookDownloadJob:

    def __init__(self, book: BookItem, dest_dir: str, download_manager, item_id: str,
                 resolver: Callable[..., str]):
        self.book = book
        self.dest_dir = dest_dir
        self.dm = download_manager
        self.item_id = item_id
        self.resolver = resolver
        self.cancelled = False

    def cancel(self) -> None:
        self.cancelled = True

    def run(self) -> None:
        try:
            from src.core.downloader import DLState
        except Exception:
            pass
        self.dm.update_external(self.item_id, progress=0.0, note='Starting…')
        last = [0.0]

        def progress(done: int, total: int) -> None:
            percent = (done / total * 100.0) if total else 0.0
            self.dm.update_external(self.item_id, downloaded_bytes=int(done),
                                    total_bytes=int(total or 0), progress=percent)
            last[0] = percent

        try:
            path = self.resolver(self.book, self.dest_dir, progress, lambda: self.cancelled,
                                 lambda note: self.dm.update_external(self.item_id, note=note))
            self.dm.complete_external(self.item_id, path)
        except Exception as exc:
            logger.exception('Book download failed: %s', self.book.title)
            self.dm.fail_external(self.item_id, str(exc) or 'Download failed')


class DownloadCancelled(RuntimeError):
    def __init__(self):
        super().__init__('Cancelled.')


class _Fatal(RuntimeError):
    pass


class _NoRange(RuntimeError):
    pass


class _Abort(RuntimeError):
    pass


class _Http(RuntimeError):
    pass


class _Verify(RuntimeError):
    pass


_STALL = 20
_MAX_CONNS = 6
_MIN_SPLIT = 4 * 1024 * 1024
_CHUNK = 262144
_MAX_STALLS = 4


def _open(url: str, headers: dict, start: int, end: int):
    hdrs = {**headers, 'Range': f'bytes={start}-' + (str(end) if end >= 0 else ''),
            'Accept-Encoding': 'identity'}
    resp = session().get(url, headers=hdrs, stream=True, timeout=(10, _STALL), allow_redirects=True)
    try:
        if resp.status_code == 416:
            raise _NoRange()
        if resp.status_code >= 400:
            raise _Http(f'HTTP {resp.status_code}')
        if 'text/html' in (resp.headers.get('Content-Type') or '').lower():
            raise _Fatal('Download limit reached or the server returned an HTML page.')
        return resp
    except BaseException:
        resp.close()
        raise


class _Download:
    def __init__(self, url, path, progress, is_cancelled, headers, note, md5, connections):
        self.url, self.path = url, path
        self.progress, self.is_cancelled = progress, is_cancelled
        self.hdrs = headers
        self.note = note or (lambda _t: None)
        self.md5 = (md5 or '').lower()
        self.conns = max(1, connections)
        self.tmp = path + '.part'
        self.meta = self.tmp + '.json'
        self.total = 0
        self.ranged = False
        self.segs: list[list[int]] = []
        self.shown = 0
        self.abort = threading.Event()
        self.md5_retries = 0
        self.size_retries = 0

    def done(self) -> int:
        return sum(s[2] - s[0] for s in self.segs)

    def cancelled(self) -> bool:
        return bool(self.is_cancelled and self.is_cancelled())

    def report(self) -> None:
        self.shown = max(self.shown, self.done())
        if self.progress:
            self.progress(self.shown, self.total)

    def reset(self) -> None:
        self.segs = []
        for p in (self.tmp, self.meta):
            try:
                os.remove(p)
            except OSError:
                pass

    def save(self) -> None:
        try:
            with open(self.meta, 'w') as fh:
                json.dump([self.total, self.segs, self.md5], fh)
        except OSError:
            pass

    def load(self) -> None:
        try:
            with open(self.meta) as fh:
                total, segs, md5 = json.load(fh)
            if md5 != self.md5 or os.path.getsize(self.tmp) != total or not segs:
                raise ValueError
            self.total, self.segs, self.ranged = total, segs, True
            self.shown = self.done()
        except Exception:
            self.reset()

    def run(self) -> str:
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        self.load()
        self.report()
        stalls = 0
        while True:
            if self.cancelled():
                self.reset()
                raise DownloadCancelled()
            before = self.done()
            try:
                self.attempt()
                if self.finalize():
                    return self.path
            except DownloadCancelled:
                self.reset()
                raise
            except _Fatal as exc:
                if not self.done():
                    self.reset()
                raise RuntimeError(str(exc)) from exc
            except _Verify as exc:
                self.reset()
                raise RuntimeError(str(exc)) from exc
            except _NoRange:
                self.reset()
                self.conns = 1
                stalls += 1
                if stalls >= _MAX_STALLS:
                    raise RuntimeError('The server does not support resuming and keeps dropping.')
            except Exception as exc:
                self.save()
                stalls = 0 if self.done() > before else stalls + 1
                if isinstance(exc, _Http):
                    self.conns = max(1, self.conns // 2)
                if stalls >= _MAX_STALLS:
                    raise RuntimeError(str(exc) or type(exc).__name__) from exc
                self.note('Connection lost, resuming…')
                end = time.monotonic() + min(0.5 * 2 ** stalls, 5)
                while time.monotonic() < end and not self.cancelled():
                    time.sleep(0.1)

    def start(self):
        resp = _open(self.url, self.hdrs, 0, -1)
        try:
            if resp.status_code == 206:
                m = re.search(r'/(\d+)\s*$', resp.headers.get('Content-Range') or '')
                self.total = int(m.group(1)) if m else 0
                self.ranged = bool(self.total)
            else:
                self.total = int(resp.headers.get('Content-Length') or 0)
                self.ranged = False
            total = self.total
            if self.ranged and total >= _MIN_SPLIT and self.conns > 1:
                n = min(self.conns, total >> 20)
                size = -(-total // n)
                self.segs = [[i * size, min(total, (i + 1) * size) - 1, i * size]
                             for i in range(n) if i * size < total]
            else:
                self.segs = [[0, total - 1 if total else -1, 0]]
            with open(self.tmp, 'wb') as fh:
                fh.truncate(total)
            self.save()
            return resp
        except BaseException:
            resp.close()
            raise

    def attempt(self) -> None:
        first = None if self.segs else self.start()
        try:
            todo = [i for i, s in enumerate(self.segs) if s[1] < 0 or s[2] <= s[1]]
            if not todo:
                return
            self.abort.clear()
            pool = ThreadPoolExecutor(max_workers=min(self.conns, len(todo)))
            futs = [pool.submit(self.segment, i, first if i == 0 else None) for i in todo]
            saved = time.monotonic()
            try:
                while True:
                    finished, pending = wait(futs, timeout=0.25)
                    self.report()
                    if self.cancelled():
                        raise DownloadCancelled()
                    if time.monotonic() - saved > 2:
                        self.save()
                        saved = time.monotonic()
                    if not pending or any(f.exception() for f in finished):
                        break
            finally:
                self.abort.set()
                pool.shutdown(wait=True)
            errors = [e for e in (f.exception() for f in futs) if e and not isinstance(e, _Abort)]
            errors.sort(key=lambda e: not isinstance(e, (_Fatal, _NoRange)))
            if errors:
                raise errors[0]
            self.report()
        finally:
            if first is not None:
                first.close()

    def segment(self, index: int, resp) -> None:
        seg = self.segs[index]
        with open(self.tmp, 'r+b', buffering=0) as fh:
            while True:
                if self.abort.is_set():
                    raise _Abort()
                end, pos = seg[1], seg[2]
                if 0 <= end < pos:
                    return
                if resp is None:
                    resp = _open(self.url, self.hdrs, pos, end)
                if resp.status_code != 206 and pos > 0:
                    resp.close()
                    raise _NoRange()
                try:
                    fh.seek(pos)
                    for chunk in resp.iter_content(_CHUNK):
                        if self.abort.is_set():
                            raise _Abort()
                        if 0 <= end < pos + len(chunk) - 1:
                            chunk = chunk[:end - pos + 1]
                        fh.write(chunk)
                        pos += len(chunk)
                        seg[2] = pos
                        if 0 <= end < pos:
                            break
                finally:
                    resp.close()
                    resp = None
                if end < 0:
                    seg[1] = pos - 1
                    return
                if pos <= end:
                    raise IOError('Connection closed early')

    def finalize(self) -> bool:
        size = os.path.getsize(self.tmp)
        if self.total and size != self.total:
            self.size_retries += 1
            self.reset()
            if self.size_retries > 2:
                raise _Verify('The download kept arriving incomplete. Try another mirror.')
            return False
        if size < 1024:
            self.reset()
            raise RuntimeError('The server sent an empty or invalid file.')
        if self.md5:
            self.note('Verifying…')
            digest = hashlib.md5()
            with open(self.tmp, 'rb') as fh:
                for block in iter(lambda: fh.read(1 << 20), b''):
                    digest.update(block)
            if digest.hexdigest() != self.md5:
                self.md5_retries += 1
                self.reset()
                self.conns = 1
                self.shown = 0
                if self.md5_retries > 2:
                    raise _Verify('The downloaded file failed verification '
                                  '(checksum mismatch). Try another mirror.')
                self.note('Checksum mismatch, retrying…')
                return False
        self.total = size
        self.shown = size
        self.report()
        os.replace(self.tmp, self.path)
        try:
            os.remove(self.meta)
        except OSError:
            pass
        return True


def download_stream(url: str, path: str, progress: Optional[Callable[[int, int], None]] = None,
                    is_cancelled: Optional[Callable[[], bool]] = None,
                    headers: Optional[dict] = None, referer: str = '',
                    note: Optional[Callable[[str], None]] = None, md5: str = '',
                    connections: int = 1) -> str:
    hdrs = dict(headers or {})
    if referer:
        hdrs['Referer'] = referer
    return _Download(url, path, progress, is_cancelled, hdrs, note, md5, connections).run()
