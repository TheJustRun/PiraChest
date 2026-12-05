from __future__ import annotations

import logging
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Optional

import requests
from bs4 import BeautifulSoup

from src.core.cache import cache
from src.core.books.books.common import (
    BookItem, BookSearchResult, DownloadCancelled, REQUEST_TIMEOUT, USER_AGENT, clean_url, default_downloads_dir,
    download_stream, probe_session, safe_filename, session, split_list,
)

logger = logging.getLogger(__name__)

DEFAULT_BASE = 'https://annas-archive.li'
DEFAULT_MIRRORS = ('https://annas-archive.li', 'https://annas-archive.pm', 'https://annas-archive.in',
                   'https://annas-archive.org', 'https://annas-archive.se', 'https://annas-archive.is')
LIBGEN_MIRRORS = ('https://libgen.bz', 'https://libgen.li', 'https://libgen.gl',
                  'https://libgen.la', 'https://libgen.is', 'https://libgen.rs', 'https://libgen.st')
PAGE_SIZE = 20
_NS = 'books_anna'
_TTL = 1200
_V = 'v4'
_CONNECT_TIMEOUT = 4
_DEAD_TTL = 90

SORTS = {
    'relevance': '',
    'newest': 'newest',
    'oldest': 'oldest',
    'largest': 'largest',
    'smallest': 'smallest',
    'newest_added': 'newest_added',
    'random': 'random',
}
FORMATS = ('EPUB', 'PDF', 'MOBI', 'AZW3', 'AZW', 'DJVU', 'FB2', 'CBZ', 'TXT', 'RTF', 'LIT')
LANGUAGES = {
    'en': 'English', 'ar': 'Arabic', 'fr': 'French', 'de': 'German', 'es': 'Spanish',
    'it': 'Italian', 'ru': 'Russian', 'zh': 'Chinese', 'ja': 'Japanese', 'ko': 'Korean',
    'pt': 'Portuguese', 'nl': 'Dutch', 'pl': 'Polish', 'tr': 'Turkish', 'uk': 'Ukrainian',
    'fa': 'Persian', 'hi': 'Hindi', 'id': 'Indonesian', 'vi': 'Vietnamese', 'th': 'Thai',
}
_BLOCKED = ('ddos-guard', 'just a moment', 'cf-chl', 'captcha', 'abovedomains',
            'forsale.min.js', 'this domain is for sale', 'domain is for sale')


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
    custom = clean_url(_setting('annas_base_url'))
    mirrors = split_list(_setting('annas_mirrors'))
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
        # A short cooldown (rate limit) is not a reason to forget the working
        # mirror; only a real failure clears the preference.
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


def _retry_after(resp: requests.Response) -> Optional[float]:
    try:
        return max(0.0, min(5.0, float(resp.headers.get('Retry-After') or 0)))
    except (TypeError, ValueError):
        return None


def _get(url: str, params=None, timeout=(_CONNECT_TIMEOUT, REQUEST_TIMEOUT),
         retries: int = 0) -> requests.Response:
    resp: Optional[requests.Response] = None
    for attempt in range(retries + 1):
        try:
            resp = probe_session().get(url, params=params, headers=_headers(), timeout=timeout)
        except requests.RequestException as exc:
            reason, network = _describe(exc)
            if attempt >= retries:
                raise _MirrorError(reason, network) from exc
            time.sleep(min(0.4 * (2 ** attempt), 2.0))
            continue
        if resp.status_code in (429, 503) and attempt < retries:
            delay = _retry_after(resp)
            resp.close()
            time.sleep(delay if delay is not None else min(0.8 * (2 ** attempt), 4.0))
            continue
        return resp
    assert resp is not None
    return resp



def _blocked(html: str) -> bool:
    low = (html or '')[:200000].lower()
    return any(marker in low for marker in _BLOCKED)


def _text(node) -> str:
    return re.sub(r'\s+', ' ', node.get_text(' ', strip=True) if node else '').strip()


def _meta(card, selectors: tuple[str, ...]) -> str:
    for selector in selectors:
        node = card.select_one(selector)
        if node:
            value = _text(node)
            if value:
                return value
    return ''


def _card_for(anchor):
    node = anchor
    for _ in range(6):
        parent = node.parent
        if parent is None or parent.name in ('body', 'html', '[document]'):
            break
        node = parent
        if node.name in ('div', 'article', 'li', 'section') and (
                node.find('h3') or len(_text(node)) > 130):
            return node
    return anchor.parent or anchor


def _origin(href: str) -> str:
    return '/'.join(href.split('/')[:3]) if href.startswith('http') else ''


def _parse_card(anchor) -> Optional[BookItem]:
    href = str(anchor.get('href') or '')
    if not href or '/search' in href or '/account' in href:
        return None
    md5_match = re.search(r'/md5/([0-9a-fA-F]{32})', href)
    book_match = re.search(r'/books/([^/?#]+)', href)
    if not md5_match and not book_match:
        return None
    book_slug = book_match.group(1) if book_match else ''
    id_match = re.match(r'\d+', book_slug) if book_slug else None
    book_id = id_match.group(0) if id_match else book_slug
    card = _card_for(anchor)
    text = _text(card)
    title = _meta(card, ('h3', 'div.text-violet-900', 'div[class*="violet"]',
                         'a[href*="/books/"]'))
    if not title or len(title) > 400:
        title = (anchor.get('title') or _text(anchor) or 'Unknown Title')[:400]
    author = _meta(card, ('div.text-amber-900', 'div[class*="amber"]'))
    if not author:
        lines = [line.strip() for line in card.get_text('\n', strip=True).split('\n') if line.strip()]
        for line in lines:
            if line.casefold() != title.casefold() and not line.startswith('·') \
                    and not re.match(r'^(1[5-9]\d{2}|20\d{2})$', line):
                author = line[:200]
                break
    author = re.sub(r'^\s*by\s+', '', author, flags=re.I).strip()
    if author.casefold() == title.casefold():
        author = ''
    fmt = ''
    for token in re.findall(r'\b(EPUB|PDF|MOBI|AZW3|AZW|DJVU|FB2|CBZ|TXT|RTF|LIT)\b', text):
        fmt = token
        break
    size_match = re.search(r'(\d+(?:\.\d+)?\s*(?:KB|MB|GB|TB|B))\b', text)
    year_match = re.search(r'\b(1[5-9]\d{2}|20\d{2})\b', text)
    lang = ''
    lang_match = re.search(
        r'\b(English|Arabic|French|German|Spanish|Italian|Russian|Chinese|Japanese|Korean|'
        r'Portuguese|Dutch|Polish|Turkish|Ukrainian|Persian|Hindi|Indonesian|Vietnamese|Thai)\b', text)
    if lang_match:
        lang = lang_match.group(1)
    cover = ''
    for img in card.select('img[src], img[data-src]'):
        src = str(img.get('src') or img.get('data-src') or '')
        if src.startswith('http') and 'fallback' not in src and 'no-cover' not in src:
            cover = src
            break
    desc = ''
    for p in card.select('p'):
        value = _text(p)
        if len(value) > len(desc):
            desc = value
    if desc.casefold() == title.casefold():
        desc = ''
    md5 = md5_match.group(1).lower() if md5_match else ''
    return BookItem(
        id=md5 or book_id,
        source='anna',
        hash=md5 or book_slug,
        md5=md5,
        title=title, author=author,
        year=year_match.group(1) if year_match else '',
        format=fmt,
        size=size_match.group(1) if size_match else '',
        language=lang,
        cover_url=cover,
        description=desc,
        href=href if href.startswith('http') else '',
        download='legacy-md5' if md5 else '',
        content_type='book',
        extra={'base': _origin(href)},
    )


def _parse_soup(soup: BeautifulSoup) -> list[BookItem]:
    anchors = soup.select('a[href*="/md5/"], a[href*="/books/"]')
    entries: list[BookItem] = []
    seen: set[str] = set()
    for anchor in anchors:
        try:
            item = _parse_card(anchor)
        except Exception as exc:
            logger.debug("Anna's card parse failed: %s", exc)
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
    return entries


def _html_search(base: str, query: str, page: int, sort: str, languages: list[str],
                 formats: list[str]) -> BookSearchResult:
    params: list[tuple[str, str]] = [('page', str(page)), ('q', query or '')]
    for lang in languages:
        params.append(('lang', lang))
    for fmt in formats:
        params.append(('ext', fmt.lower()))
    order = SORTS.get(sort)
    if order:
        params.append(('sort', order))
    resp = _get(f'{base}/search', params=params)
    if not resp.ok:
        raise _MirrorError(f'HTTP {resp.status_code}')
    if not resp.text:
        raise _MirrorError('empty response')
    soup = BeautifulSoup(resp.text, 'html.parser')
    entries = _parse_soup(soup)
    if not entries and _blocked(resp.text):
        raise _MirrorError('blocked by anti-bot or parked-domain page')
    origin = clean_url(base)
    for item in entries:
        if not item.href:
            item.href = f'/md5/{item.md5}' if item.md5 else (f'/books/{item.id}' if item.id else '')
        item.extra['base'] = origin
    total = 0
    page_match = re.search(r'page\s+(\d+)\s+of\s+(\d+)', _text(soup), re.I)
    if page_match:
        total = int(page_match.group(2)) * PAGE_SIZE
    has_more = bool(entries) and (total > page * PAGE_SIZE if total else len(entries) >= PAGE_SIZE)
    return BookSearchResult(entries, has_more=has_more, total=total)


def _unreachable_message(failures: list[str], reasons: list[str]) -> str:
    tried = '; '.join(failures[:5]) or 'no mirrors configured'
    if reasons and all(r == 'DNS lookup failed' for r in reasons):
        return ("Could not resolve any Anna's Archive address (DNS lookup failed on every mirror). "
                'The domains are probably blocked by your network/ISP or are no longer active. '
                'Try a VPN or a different DNS server (e.g. 1.1.1.1), or set a working mirror in '
                f'Settings → Books. Tried: {tried}')
    return (f"Could not reach Anna's Archive. Tried: {tried}. "
            'Set a working mirror in Settings → Books, or check your connection.')


def search(query: str, page: int = 1, sort: str = 'relevance', languages: Any = None,
           formats: Any = None, use_cache: bool = True) -> BookSearchResult:
    query = re.sub(r'\s+', ' ', str(query or '')).strip()
    languages = split_list(languages or _setting('books_languages'))
    formats = [f.upper() for f in split_list(formats or _setting('books_formats'))]
    key = f'{_V}:search:{page}:{sort}:{query}:{",".join(languages)}:{" ".join(formats)}'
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
    futures = {pool.submit(_html_search, base, query, page, sort, languages, formats): base
               for base in bases}
    try:
        for future in as_completed(futures):
            base = futures[future]
            try:
                candidate = future.result()
            except _MirrorError as exc:
                _mark_dead(base, _cooldown(exc))
                failures.append(f'{_host(base)}: {exc}')
                reasons.append(str(exc))
                logger.debug("Anna's search failed on %s: %s", base, exc)
                continue
            except Exception as exc:
                if type(exc).__name__ == 'NetworkBlocked':
                    raise RuntimeError(str(exc)) from exc
                _mark_dead(base)
                failures.append(f'{_host(base)}: {type(exc).__name__}')
                reasons.append(type(exc).__name__)
                logger.warning("Anna's search crashed on %s: %s", base, exc, exc_info=True)
                continue
            if candidate.entries or page > 1:
                result, winner = candidate, base
                break
            if result is None:
                result, winner = candidate, base
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    if (result is None or (not result.entries and page == 1)) and any('429' in r for r in reasons):
        # Anna's rate limit is per IP and transient; give the best mirror a couple
        # of spaced retries instead of failing the whole search.
        retry_base = _BASE_MEMORY[0] if _BASE_MEMORY else bases[0]
        for delay in (1.2, 2.8):
            time.sleep(delay)
            try:
                candidate = _html_search(retry_base, query, page, sort, languages, formats)
            except Exception as exc:
                logger.debug("Anna's search retry failed on %s: %s", retry_base, exc)
                continue
            if candidate.entries or page > 1:
                result, winner = candidate, retry_base
                break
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


def browse(page: int = 1, sort: str = 'newest_added', use_cache: bool = True) -> BookSearchResult:
    return search('', page, sort, use_cache=use_cache)



def _detail_urls(entry: BookItem) -> list[str]:
    if (entry.href or '').startswith('http'):
        return [entry.href]
    path = entry.href or (f'/md5/{entry.md5}' if entry.md5 else f'/books/{entry.id}')
    bases: list[str] = []
    for base in [clean_url(str(entry.extra.get('base') or '')), *_ordered_bases()]:
        if base and base not in bases:
            bases.append(base)
    return [f'{b}/{path.lstrip("/")}' for b in bases[:4]]


def details_for_entry(entry: BookItem, use_cache: bool = True) -> BookItem:
    ident = entry.id or entry.md5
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
    resp = None
    url = ''
    for url in _detail_urls(entry):
        try:
            resp = _get(url, timeout=(_CONNECT_TIMEOUT, 8))
            if resp.ok and resp.text:
                break
            resp = None
        except _MirrorError as exc:
            logger.debug("Anna's details failed on %s: %s", url, exc)
            resp = None
    if resp is None:
        return entry
    try:
        soup = BeautifulSoup(resp.text, 'html.parser')
        result = BookItem.from_dict(entry.to_dict())
        result.href = url
        result.extra['base'] = _origin(url)
        title = _text(soup.title) if soup.title else ''
        if not title:
            og = soup.select_one('meta[property="og:title"]')
            title = str(og.get('content') or '').strip() if og else ''
        if title:
            title = re.sub(r'\s*\|\s*Anna.s Archive\s*$', '', title, flags=re.I).strip()
        if title and result.author:
            title = re.sub(rf'\s+by\s+{re.escape(result.author)}\s*$', '', title, flags=re.I).strip()
        if title and len(title) < 400:
            result.title = title
        desc_node = soup.select_one('.js-book-top-box-description, div[class*="description"], meta[property="og:description"]')
        if desc_node is not None:
            desc = desc_node.get('content') if desc_node.name == 'meta' else _text(desc_node)
            if desc and len(desc) > len(result.description or ''):
                result.description = desc
        panel = soup.select_one('#book-panel-details')
        text = panel.get_text('\n', strip=True) if panel else _text(soup)
        lines = [line.strip() for line in text.split('\n') if line.strip()]
        lowered = [line.casefold().rstrip(':') for line in lines]
        for attr, label in (('publisher', 'publisher'), ('pages', 'pages'), ('language', 'language'),
                            ('format', 'format'), ('isbn', 'isbn'), ('year', 'publication year')):
            if getattr(result, attr):
                continue
            try:
                index = lowered.index(label)
            except ValueError:
                continue
            value = lines[index + 1] if index + 1 < len(lines) else ''
            if value and value.casefold() != label:
                setattr(result, attr, value)
        if panel:
            try:
                index = lowered.index('categories')
                value = lines[index + 1] if index + 1 < len(lines) else ''
                result.categories = [part.strip() for part in value.split(',') if part.strip()][:30]
            except (ValueError, IndexError):
                pass
        img = soup.select_one('meta[property="og:image"]')
        cover = str(img.get('content') or '') if img else ''
        if not cover:
            for node in soup.select('img[src]'):
                src = str(node.get('src') or '')
                if src.startswith('http') and 'fallback' not in src and 'no-cover' not in src:
                    cover = src
                    break
        if cover:
            result.cover_url = cover
        if use_cache and ident:
            try:
                cache.save(_NS, key, result.to_dict())
            except Exception as exc:
                logger.debug('Book details cache write failed: %s', exc)
        return result
    except Exception as exc:
        logger.debug("Anna's details parse failed for %s: %s", ident, exc)
        return entry



def _isbn13(value: str) -> str:
    digits = re.sub(r'[^0-9Xx]', '', str(value or '')).upper()
    if len(digits) == 13 and digits.isdigit():
        return digits
    if len(digits) == 10 and digits[:9].isdigit():
        core = '978' + digits[:9]
        total = sum((1 if i % 2 == 0 else 3) * int(d) for i, d in enumerate(core))
        return core + str((10 - total % 10) % 10)
    return ''


def _libgen_mirrors() -> list[str]:
    return [m for m in (clean_url(x) for x in (split_list(_setting('annas_libgen_mirrors')) or LIBGEN_MIRRORS)) if m]


_MD5_CACHE: dict[str, str] = {}


def _libgen_lookup(mirror: str, query: str) -> str:
    try:
        resp = probe_session().get(mirror + '/index.php', params={'req': query, 'res': '10'},
                                   headers=_headers(), timeout=(_CONNECT_TIMEOUT, 8))
        match = (re.search(r'md5=([0-9a-fA-F]{32})', resp.text)
                 or re.search(r'/md5/([0-9a-fA-F]{32})', resp.text))
        return match.group(1).lower() if match else ''
    except Exception as exc:
        logger.debug('Library Genesis lookup failed on %s: %s', mirror, exc)
        return ''


def _libgen_md5(book: BookItem) -> str:
    if book.md5:
        return book.md5
    query = _isbn13(book.isbn) or ' '.join(part for part in (book.title, book.author) if part).strip()
    if not query:
        return ''
    key = f'{_isbn13(book.isbn)}|{query}'.casefold()
    if key in _MD5_CACHE:
        return _MD5_CACHE[key]
    mirrors = _libgen_mirrors()
    if not mirrors:
        return ''
    pool = ThreadPoolExecutor(max_workers=min(4, len(mirrors)))
    futures = {pool.submit(_libgen_lookup, m, query): m for m in mirrors}
    found = ''
    try:
        for future in as_completed(futures):
            try:
                md5 = future.result()
            except Exception:
                continue
            if md5:
                found = md5
                break
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    if found:
        if len(_MD5_CACHE) > 512:
            _MD5_CACHE.clear()
        _MD5_CACHE[key] = found
    return found


def _resolve_ads(mirror: str, md5: str) -> tuple[str, str]:
    ads_url = f'{mirror}/ads.php?md5={md5}'
    last: Exception = RuntimeError('no download link')
    for _attempt in range(2):
        try:
            resp = probe_session().get(ads_url, headers=_headers(), timeout=(_CONNECT_TIMEOUT, 12))
            resp.raise_for_status()
            match = re.search(r'href=["\']([^"\']*get\.php[^"\']*)["\']', resp.text, re.I)
            if match:
                link = match.group(1).replace('&amp;', '&')
                if not link.startswith('http'):
                    link = mirror + '/' + link.lstrip('/')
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
    errors: list[str] = []
    note('Finding the Library Genesis copy…')
    md5 = _libgen_md5(book)
    if not md5:
        raise RuntimeError('No Library Genesis copy was found for this book. Open the book page on '
                           "Anna's Archive to download it with an account.")
    mirrors = _libgen_mirrors()
    if not mirrors:
        raise RuntimeError('No Library Genesis mirrors are configured.')
    note('Contacting mirrors…')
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
                return download_stream(link, path, progress, is_cancelled,
                                       headers={'User-Agent': USER_AGENT}, referer=ads_url,
                                       note=note, md5=md5, connections=1)
            except DownloadCancelled:
                raise
            except Exception as exc:
                if is_cancelled and is_cancelled():
                    raise DownloadCancelled()
                errors.append(f'{host}: {exc}')
                note('Switching mirror - resuming…')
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
    referer = ''
    if book.href or book.md5:
        referer = book_url(book.href or f'/md5/{book.md5}')
    if note:
        note('Downloading…')
    if download.startswith('http'):
        return download_stream(download, path, progress, is_cancelled,
                               headers=_headers(), referer=referer, note=note, md5=book.md5)
    if download.startswith('/'):
        base = str(book.extra.get('base') or (_ordered_bases() or [DEFAULT_BASE])[0])
        return download_stream(clean_url(base) + download, path, progress, is_cancelled,
                               headers=_headers(), referer=referer, note=note, md5=book.md5)
    return _libgen_download(book, path, progress, is_cancelled, note=note)
