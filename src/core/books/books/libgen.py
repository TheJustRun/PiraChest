from __future__ import annotations

import html
import logging
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Optional
from urllib.parse import parse_qs, urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

from src.core.net import ensure_requests_guard as _ensure_requests_guard
_ensure_requests_guard()

from src.core.cache import cache
from src.core.books.books.common import (
    BookItem, BookSearchResult, DownloadCancelled, USER_AGENT, clean_url,
    default_downloads_dir, download_stream, probe_session, safe_filename, split_list,
)

logger = logging.getLogger(__name__)

DEFAULT_BASE = 'https://libgen.bz'
DEFAULT_MIRRORS = ('https://libgen.bz', 'https://libgen.vg', 'https://libgen.li')
PAGE_SIZE = 25
_NS = 'books_libgen'
_TTL = 1200
_V = 'v1'
_CONNECT_TIMEOUT = 4
_READ_TIMEOUT = 16
_DEAD_TTL = 90

SORTS = {
    'relevance': None,
    'newest': ('year', 'desc'),
    'oldest': ('year', 'asc'),
    'largest': ('filesize', 'desc'),
    'smallest': ('filesize', 'asc'),
    'newest_added': ('time_added', 'desc'),
    'random': None,
}
FORMATS = ('EPUB', 'PDF', 'MOBI', 'AZW3', 'AZW', 'DJVU', 'FB2', 'CBZ', 'CBR', 'TXT', 'RTF', 'LIT')
LANGUAGES = {
    'en': 'English', 'ar': 'Arabic', 'fr': 'French', 'de': 'German', 'es': 'Spanish',
    'it': 'Italian', 'ru': 'Russian', 'zh': 'Chinese', 'ja': 'Japanese', 'ko': 'Korean',
    'pt': 'Portuguese', 'nl': 'Dutch', 'pl': 'Polish', 'tr': 'Turkish', 'uk': 'Ukrainian',
    'fa': 'Persian', 'hi': 'Hindi', 'id': 'Indonesian', 'vi': 'Vietnamese', 'th': 'Thai',
}
LANGUAGE_CODES = {
    'en': 'eng', 'ar': 'ara', 'fr': 'fre', 'de': 'ger', 'es': 'spa', 'it': 'ita',
    'ru': 'rus', 'zh': 'chi', 'ja': 'jpn', 'ko': 'kor', 'pt': 'por', 'nl': 'dut',
    'pl': 'pol', 'tr': 'tur', 'uk': 'ukr', 'fa': 'fas', 'hi': 'hin', 'id': 'ind',
    'vi': 'vie', 'th': 'tha',
}
_LANGUAGE_BY_CODE = {code: LANGUAGES[key] for key, code in LANGUAGE_CODES.items()}
_BLOCKED = (
    'just a moment', 'cf-chl', 'checking your browser', 'ddos-guard',
    'attention required', 'captcha',
)


class _MirrorError(Exception):

    def __init__(self, reason: str, network: bool = False):
        super().__init__(reason)
        self.network = network


def _setting(name: str, default: str = '') -> str:
    try:
        from src.core.config import settings
        return str(getattr(settings, name, default) or default)
    except Exception:
        return default


def _bases() -> list[str]:
    custom = clean_url(_setting('libgen_base_url'))
    mirrors = split_list(_setting('libgen_mirrors'))
    out: list[str] = []
    for base in [custom, *mirrors, *DEFAULT_MIRRORS]:
        base = clean_url(base)
        if not base:
            continue
        if not base.startswith('http'):
            base = 'https://' + base
        if base not in out:
            out.append(base)
    return out


_state_lock = threading.Lock()
_BASE_MEMORY: list[str] = []
_DEAD: dict[str, float] = {}


def _host(base: str) -> str:
    return base.split('//', 1)[-1].split('/', 1)[0]


def _remember(base: str) -> None:
    with _state_lock:
        _BASE_MEMORY[:] = [clean_url(base)]
        _DEAD.pop(clean_url(base), None)


def _mark_dead(base: str, ttl: float = _DEAD_TTL) -> None:
    base = clean_url(base)
    with _state_lock:
        _DEAD[base] = (time.monotonic(), ttl)
        if ttl >= _DEAD_TTL and _BASE_MEMORY and _BASE_MEMORY[0] == base:
            _BASE_MEMORY.clear()


def reset_mirror_state() -> None:
    with _state_lock:
        _BASE_MEMORY.clear()
        _DEAD.clear()


def _cooldown(exc: BaseException) -> float:
    text = str(exc).lower()
    if '429' in text or 'rate' in text:
        return 45.0
    return _DEAD_TTL


def _ordered_bases() -> list[str]:
    bases = _bases()
    now = time.monotonic()
    with _state_lock:
        remembered = _BASE_MEMORY[0] if _BASE_MEMORY else ''
        dead = {b for b, (t, ttl) in _DEAD.items() if now - t < ttl}
    healthy = [b for b in bases if b not in dead and b != remembered]
    cooled = [b for b in bases if b in dead and b != remembered]
    head = [remembered] if remembered in bases else []
    return head + healthy + cooled


def book_url(href: str) -> str:
    href = str(href or '')
    if href.startswith('http'):
        return href
    if not href:
        return ''
    base = (_ordered_bases() or [DEFAULT_BASE])[0]
    return base + '/' + href.lstrip('/')


def _headers() -> dict[str, str]:
    return {
        'User-Agent': USER_AGENT,
        'Accept': 'text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8',
        'Accept-Language': 'en-US,en;q=0.9',
    }


def _describe(exc: BaseException) -> tuple[str, bool]:
    low = f'{type(exc).__name__} {exc}'.lower()
    if any(k in low for k in ('nameresolution', 'getaddrinfo', 'name or service not known',
                              'nodename nor servname', 'failed to resolve')):
        return 'DNS lookup failed', True
    if isinstance(exc, requests.exceptions.SSLError) or 'ssl' in low:
        return 'TLS/certificate error', True
    if isinstance(exc, (requests.exceptions.ConnectTimeout, requests.exceptions.ReadTimeout)) or 'timed out' in low:
        return 'timed out', True
    if isinstance(exc, requests.exceptions.ConnectionError):
        return 'connection refused or reset', True
    return type(exc).__name__, False


def _get(url: str, params=None, timeout=(_CONNECT_TIMEOUT, _READ_TIMEOUT)) -> requests.Response:
    try:
        return probe_session().get(url, params=params, headers=_headers(), timeout=timeout)
    except requests.RequestException as exc:
        reason, network = _describe(exc)
        raise _MirrorError(reason, network) from exc


def _blocked(html_text: str) -> bool:
    low = (html_text or '')[:200000].lower()
    return any(marker in low for marker in _BLOCKED)


def _text(node) -> str:
    return re.sub(r'\s+', ' ', node.get_text(' ', strip=True) if node else '').strip()


def _query_param(href: str, name: str) -> str:
    try:
        return (parse_qs(urlsplit(str(href or '')).query).get(name) or [''])[0]
    except Exception:
        return ''


def _language_code(value: Any) -> str:
    token = str(value or '').strip()
    if not token:
        return ''
    low = token.casefold()
    if low in LANGUAGE_CODES:
        return LANGUAGE_CODES[low]
    if low in _LANGUAGE_BY_CODE:
        return low
    for key, label in LANGUAGES.items():
        if label.casefold() == low:
            return LANGUAGE_CODES[key]
    return ''


def _language_label(value: Any) -> str:
    code = str(value or '').strip().casefold()
    if code in _LANGUAGE_BY_CODE:
        return _LANGUAGE_BY_CODE[code]
    if code in LANGUAGE_CODES:
        return LANGUAGES[code]
    for key, label in LANGUAGES.items():
        if key.casefold() == code or label.casefold() == code:
            return label
    return ''


def _clean_title(anchor) -> str:
    parts = []
    for string in anchor.find_all(string=True):
        parent = string.parent
        if parent is not None and parent.name == 'i' and parent.get_text(strip=True).isdigit():
            continue
        parts.append(str(string))
    title = re.sub(r'\s+', ' ', ''.join(parts)).strip()
    return title or _text(anchor)


def _parse_row(row, base: str) -> Optional[BookItem]:
    cells = row.find_all('td', recursive=False)
    if len(cells) < 9:
        return None
    offset = 1 if len(cells) >= 10 and not _text(cells[0]) else 0
    if len(cells) - offset < 9:
        return None
    title_cell = cells[offset]
    edition_links = [
        a for a in title_cell.find_all('a', href=True)
        if 'edition.php' in str(a.get('href') or '')
    ]
    if not edition_links:
        return None
    title_anchor = max(edition_links, key=lambda a: len(_text(a)))
    href = str(title_anchor.get('href') or '')
    edition_id = _query_param(href, 'id')
    title = _clean_title(title_anchor)
    if not title:
        return None

    series = ''
    series_link = title_cell.find('a', href=lambda h: h and 'series.php' in str(h))
    if series_link is not None:
        series = _text(series_link)
    else:
        first_bold = title_cell.find('b')
        if first_bold is not None and not any(
                'edition.php' in str(a.get('href') or '') for a in first_bold.find_all('a', href=True)):
            candidate = _text(first_bold)
            if candidate and candidate.casefold() != title.casefold():
                series = candidate
    if series.casefold() == title.casefold():
        series = ''

    isbn = ''
    green = title_cell.find('font', attrs={'color': re.compile('green', re.I)})
    if green is not None:
        raw = _text(green)
        isbn = re.sub(r'\s*;\s*', '; ', raw).strip(' ;,')

    author = _text(cells[offset + 1])
    author = re.sub(r'\s*\((?:Author|Editor|Translator|Contributor|Illustrator|Compiler)\)', '', author, flags=re.I)
    author = re.sub(r'\s+', ' ', author).strip(' ;,')
    publisher = _text(cells[offset + 2])
    year_match = re.search(r'\b(1[5-9]\d{2}|20\d{2})\b', _text(cells[offset + 3]))
    year = year_match.group(1) if year_match else _text(cells[offset + 3])
    language = _text(cells[offset + 4])
    pages = _text(cells[offset + 5])
    if pages in ('0', '0 / 0'):
        pages = ''

    size_cell = cells[offset + 6]
    size = _text(size_cell)
    file_link = size_cell.find('a', href=lambda h: h and 'file.php' in str(h))
    file_id = _query_param(str(file_link.get('href') or ''), 'id') if file_link is not None else ''
    fmt = _text(cells[offset + 7]).lower()

    mirror_cell = cells[offset + 8]
    ads_link = mirror_cell.find('a', href=lambda h: h and 'ads.php' in str(h))
    md5 = _query_param(str(ads_link.get('href') or ''), 'md5').lower() if ads_link is not None else ''
    if not md5:
        match = re.search(r'md5=([0-9a-fA-F]{32})', str(mirror_cell))
        md5 = match.group(1).lower() if match else ''

    cover = ''
    if offset == 1:
        img = cells[0].find('img')
        if img is not None:
            src = str(img.get('src') or img.get('data-src') or '').strip()
            if src:
                cover = urljoin(clean_url(base) + '/', src)

    if edition_id:
        href = f'/edition.php?id={edition_id}'
    ident = md5 or file_id or edition_id
    return BookItem(
        id=ident,
        source='libgen',
        hash=ident,
        md5=md5,
        title=title[:400],
        author=author,
        year=year,
        format=fmt.upper(),
        size=size,
        language=language,
        cover_url=cover,
        description='',
        publisher=publisher,
        series=series,
        pages=pages,
        isbn=isbn,
        href=href,
        download='',
        date='',
        content_type='book',
        extra={'base': clean_url(base)},
    )


def _parse_page(html_text: str, base: str, page: int) -> BookSearchResult:
    soup = BeautifulSoup(html_text, 'html.parser')
    entries: list[BookItem] = []
    seen: set[str] = set()
    table = soup.find('table', id='tablelibgen')
    if table is not None:
        for row in table.find_all('tr'):
            if row.find('th') is not None:
                continue
            try:
                item = _parse_row(row, base)
            except Exception as exc:
                logger.debug('Library Genesis card parse failed: %s', exc)
                continue
            if item is None or not item.title:
                continue
            dedupe = item.md5 or item.id or item.title.casefold()
            if dedupe in seen:
                continue
            seen.add(dedupe)
            entries.append(item)
            if len(entries) >= PAGE_SIZE:
                break
    pages = 0
    per_page = PAGE_SIZE
    match = re.search(
        r'new Paginator\("paginator_example_(?:top|bottom)",\s*(\d+),\s*(\d+),\s*(\d+)',
        html_text,
    )
    if match:
        pages = int(match.group(1))
        per_page = int(match.group(2) or PAGE_SIZE)
    total = pages * per_page if pages else 0
    has_more = bool(pages and page < pages)
    return BookSearchResult(entries, has_more=has_more, total=total)


def _html_query(base: str, query: str, page: int, sort: str,
                languages: list[str], formats: list[str]) -> BookSearchResult:
    page = max(1, int(page or 1))
    params: dict[str, Any] = {
        'res': str(PAGE_SIZE),
        'covers': 'on',
        'filesuns': 'all',
        'curtab': 'f',
        'page': str(page),
    }
    if not query:
        params['req'] = 'fmode:last'
        params['topics1'] = 'all'
    else:
        parts = [query]
        for language in languages:
            code = _language_code(language)
            if code:
                parts.append(f'lang:{code}')
        for fmt in formats:
            token = re.sub(r'[^a-z0-9]', '', str(fmt or '').lower())
            if token:
                parts.append(f'ext:{token}')
        params['req'] = ' '.join(parts)
        params['gmode'] = 'on'
        order = SORTS.get(sort)
        if order:
            params['order'], params['ordermode'] = order
    resp = _get(f'{base}/index.php', params=params)
    if not resp.ok:
        raise _MirrorError(f'HTTP {resp.status_code}')
    if not resp.text:
        raise _MirrorError('empty response')
    result = _parse_page(resp.text, base, page)
    if not result.entries and _blocked(resp.text):
        raise _MirrorError('blocked by anti-bot or parked-domain page')
    return result


def _unreachable_message(failures: list[str], reasons: list[str]) -> str:
    tried = '; '.join(failures[:5]) or 'no mirrors configured'
    if reasons and all(r == 'DNS lookup failed' for r in reasons):
        return ("Could not resolve any Library Genesis address (DNS lookup failed on every mirror). "
                'The domains are probably blocked by your network/ISP or are no longer active. '
                'Try a VPN or a different DNS server (e.g. 1.1.1.1), or set a working mirror in '
                f'Settings → Books. Tried: {tried}')
    return (f'Could not reach Library Genesis. Tried: {tried}. '
            'Set a working mirror in Settings → Books, or check your connection.')


def _perform(query: str, page: int, sort: str, languages: Any, formats: Any,
             use_cache: bool) -> BookSearchResult:
    query = re.sub(r'\s+', ' ', str(query or '')).strip()
    languages = split_list(languages or _setting('books_languages'))
    formats = split_list(formats or _setting('books_formats'))
    mode = 'browse' if not query else 'search'
    key = f'{_V}:{mode}:{page}:{sort}:{query}:{",".join(languages)}:{" ".join(formats)}'
    if use_cache:
        try:
            cached = cache.load(_NS, key, ttl_seconds=_TTL)
            if cached is not None:
                return BookSearchResult.from_dict(cached)
        except Exception as exc:
            logger.debug('Book cache read failed: %s', exc)
    result: Optional[BookSearchResult] = None
    winner = ''
    failures: list[str] = []
    reasons: list[str] = []
    bases = _ordered_bases()
    if not bases:
        raise RuntimeError(_unreachable_message(failures, reasons))
    pool = ThreadPoolExecutor(max_workers=min(4, len(bases)))
    futures = {
        pool.submit(_html_query, base, query, page, sort, languages, formats): base
        for base in bases
    }
    try:
        for future in as_completed(futures):
            base = futures[future]
            try:
                candidate = future.result()
            except _MirrorError as exc:
                _mark_dead(base, _cooldown(exc))
                failures.append(f'{_host(base)}: {exc}')
                reasons.append(str(exc))
                logger.debug('Library Genesis search failed on %s: %s', base, exc)
                continue
            except Exception as exc:
                if type(exc).__name__ == 'NetworkBlocked':
                    raise RuntimeError(str(exc)) from exc
                _mark_dead(base)
                failures.append(f'{_host(base)}: {type(exc).__name__}')
                reasons.append(type(exc).__name__)
                logger.warning('Library Genesis search crashed on %s: %s', base, exc, exc_info=True)
                continue
            if candidate.entries or page > 1:
                result, winner = candidate, base
                break
            if result is None:
                result, winner = candidate, base
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    if result is None:
        raise RuntimeError(_unreachable_message(failures, reasons))
    if winner and result.entries:
        _remember(winner)
    if use_cache and result.entries:
        try:
            cache.save(_NS, key, result.to_dict())
        except Exception as exc:
            logger.debug('Book cache write failed: %s', exc)
    return result


def search(query: str, page: int = 1, sort: str = 'relevance', languages: Any = None,
           formats: Any = None, use_cache: bool = True) -> BookSearchResult:
    return _perform(query, page, sort, languages, formats, use_cache)


def browse(page: int = 1, sort: str = 'newest_added', use_cache: bool = True) -> BookSearchResult:
    return _perform('', page, sort, None, None, use_cache)


def _edition_id(entry: BookItem) -> str:
    ident = _query_param(entry.href, 'id')
    if ident.isdigit():
        return ident
    return ''


def _detail_bases(entry: BookItem) -> list[str]:
    bases: list[str] = []
    for base in [clean_url(str((entry.extra or {}).get('base') or '')), *_ordered_bases()]:
        if base and base not in bases:
            bases.append(base)
    return bases[:4]


def _strip_html(value: str) -> str:
    if not re.search(r'<[a-z][^>]*>', value, re.I):
        return value
    return BeautifulSoup(value, 'html.parser').get_text('\n', strip=True)


def _normalize_description(values: list[str]) -> str:
    best = ''
    for raw in values:
        text = str(raw or '').replace('\r\n', '\n').replace('\r', '\n')
        if not text.strip():
            continue
        plain_source = not re.search(r'<[a-z][^>]*>', text, re.I)
        if not plain_source:
            text = _strip_html(text)
        text = re.sub(r'[ \t]+\n', '\n', text)
        text = re.sub(r'\n{3,}', '\n\n', text).strip()
        if plain_source and text:
            return text
        if len(text) > len(best):
            best = text
    return best


def _merge_details(entry: BookItem, row: dict, base: str) -> BookItem:
    result = BookItem.from_dict(entry.to_dict())
    edition_id = _edition_id(entry)
    if edition_id:
        result.href = f'/edition.php?id={edition_id}'
    result.extra = dict(entry.extra or {})
    result.extra['base'] = clean_url(base)

    def put(attr: str, value: Any) -> None:
        text = re.sub(r'\s+', ' ', str(value or '')).strip()
        if text and text not in ('0', 'N/A'):
            setattr(result, attr, text)

    if not result.title:
        put('title', row.get('title'))
    for attr, key in (
        ('author', 'author'), ('publisher', 'publisher'), ('year', 'year'),
        ('series', 'series_name'), ('pages', 'pages'),
    ):
        put(attr, row.get(key))

    isbns: list[str] = []
    tags: list[str] = []
    descriptions: list[str] = []
    toc = ''
    language_code = ''
    asin = ''
    for item in (row.get('add') or {}).values():
        if not isinstance(item, dict):
            continue
        name = str(item.get('name_en') or '').strip().casefold()
        value = item.get('value')
        if value is None:
            continue
        text = str(value).strip()
        if not text:
            continue
        if name == 'isbn':
            if text not in isbns:
                isbns.append(text)
        elif name == 'tags':
            if text not in tags:
                tags.append(text)
        elif name == 'description':
            descriptions.append(text)
        elif name == 'table of contents':
            if len(text) > len(toc):
                toc = text
        elif name == 'language':
            if not language_code:
                language_code = text
        elif name == 'asin':
            asin = text
    if isbns:
        result.isbn = '; '.join(isbns[:6])
    if tags:
        result.categories = tags[:30]
    if language_code:
        label = _language_label(language_code)
        if label:
            result.language = label
    description = _normalize_description(descriptions)
    if not description and toc:
        toc_text = toc.replace('\r\n', '\n').replace('\r', '\n').strip()
        if toc_text:
            description = '## Table of Contents\n\n' + toc_text
    if description:
        result.description = description
    for attr, key in (('edition', 'edition'), ('city', 'city'), ('doi', 'doi')):
        value = str(row.get(key) or '').strip()
        if value and value != '0':
            result.extra[attr] = value
    if asin:
        result.extra['asin'] = asin
    return result


def details_for_entry(entry: BookItem, use_cache: bool = True) -> BookItem:
    edition_id = _edition_id(entry)
    ident = edition_id or entry.id or entry.md5
    key = f'{_V}:details:{ident}'
    if use_cache and ident:
        try:
            cached = cache.load(_NS, key, ttl_seconds=7 * 86400)
        except Exception:
            cached = None
        if cached:
            merged = BookItem.from_dict(cached)
            if not merged.cover_url:
                merged.cover_url = entry.cover_url
            return merged
    if not edition_id:
        return entry
    row = None
    used_base = ''
    for base in _detail_bases(entry):
        try:
            resp = _get(
                f'{base}/json.php',
                params={'object': 'e', 'addkeys': '*', 'ids': edition_id},
                timeout=(_CONNECT_TIMEOUT, 12),
            )
            if not resp.ok or not resp.text:
                continue
            data = resp.json()
            if isinstance(data, dict):
                candidate = data.get(str(edition_id)) or next(iter(data.values()), None)
                if isinstance(candidate, dict):
                    row, used_base = candidate, base
                    break
        except Exception as exc:
            logger.debug('Library Genesis details failed on %s: %s', base, exc)
    if row is None:
        return entry
    try:
        result = _merge_details(entry, row, used_base)
        if use_cache and ident:
            try:
                cache.save(_NS, key, result.to_dict())
            except Exception as exc:
                logger.debug('Book details cache write failed: %s', exc)
        return result
    except Exception as exc:
        logger.debug('Library Genesis details parse failed for %s: %s', ident, exc)
        return entry


def _download_mirrors() -> list[str]:
    return _ordered_bases() or list(DEFAULT_MIRRORS)


def _resolve_ads(mirror: str, md5: str) -> tuple[str, str]:
    ads_url = f'{mirror}/ads.php?md5={md5}'
    last: Exception = RuntimeError('no download link')
    for _attempt in range(2):
        try:
            resp = probe_session().get(ads_url, headers=_headers(), timeout=(_CONNECT_TIMEOUT, 12))
            resp.raise_for_status()
            match = re.search(r'href=["\']([^"\']*get\.php[^"\']*)["\']', resp.text, re.I)
            if match:
                link = urljoin(ads_url, html.unescape(match.group(1)))
                return link, ads_url
            low = resp.text.lower()
            last = RuntimeError('blocked' if any(x in low for x in ('ddos-guard', 'captcha', 'access denied'))
                                else 'no download link')
            break
        except Exception as exc:
            last = RuntimeError(_describe(exc)[0])
            time.sleep(0.4)
    raise last


def _libgen_download(book: BookItem, path: str, progress, is_cancelled, note=None) -> str:
    note = note or (lambda _text: None)
    md5 = (book.md5 or '').lower()
    if not md5:
        raise RuntimeError('No download link is available for this Library Genesis record.')
    mirrors = _download_mirrors()
    if not mirrors:
        raise RuntimeError('No Library Genesis mirrors are configured.')
    errors: list[str] = []
    note('Contacting Library Genesis mirrors…')
    pool = ThreadPoolExecutor(max_workers=min(4, len(mirrors)))
    futures = {pool.submit(_resolve_ads, m, md5): m for m in mirrors}
    try:
        for future in as_completed(futures):
            mirror = futures[future]
            host = _host(mirror)
            if is_cancelled and is_cancelled():
                raise DownloadCancelled()
            try:
                link, ads_url = future.result()
            except Exception as exc:
                errors.append(f'{host}: {exc}')
                continue
            note(f'Downloading from {host}…')
            try:
                return download_stream(
                    link, path, progress, is_cancelled,
                    headers={'User-Agent': USER_AGENT}, referer=ads_url,
                    note=note, md5=md5, connections=1,
                )
            except DownloadCancelled:
                raise
            except Exception as exc:
                if is_cancelled and is_cancelled():
                    raise DownloadCancelled()
                errors.append(f'{host}: {exc}')
                note('Switching mirror — resuming…')
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    raise RuntimeError('All Library Genesis mirrors failed. ' + ('; '.join(errors[:3]) or 'Try again later.'))


def download_book(book: BookItem, dest_dir: Optional[str] = None,
                  progress=None, is_cancelled=None, note=None) -> str:
    dest_dir = dest_dir or default_downloads_dir()
    fmt = re.sub(r'[^a-z0-9]', '', (book.format or 'epub').lower()) or 'epub'
    name = safe_filename(f'{book.author} - {book.title}' if book.author else book.title)
    path = os.path.join(dest_dir, f'{name}.{fmt}')
    download = str(book.download or '')
    if note:
        note('Downloading…')
    if download.startswith('http'):
        referer = book_url(book.href) if book.href else ''
        return download_stream(
            download, path, progress, is_cancelled,
            headers=_headers(), referer=referer, note=note, md5=book.md5,
        )
    return _libgen_download(book, path, progress, is_cancelled, note=note)
