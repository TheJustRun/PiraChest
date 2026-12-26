from __future__ import annotations

import html
import logging
import os
import re
import threading
import time
from typing import Any, Optional
from urllib.parse import unquote, urlsplit

import requests
from bs4 import BeautifulSoup

from src.core.net import ensure_requests_guard as _ensure_requests_guard
_ensure_requests_guard()

from src.core.books.books.common import BookItem, BookSearchResult, download_stream, safe_filename
from src.core.cache import cache

logger = logging.getLogger(__name__)

BASE = 'https://getcomics.org'
USER_AGENT = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
              '(KHTML, like Gecko) Chrome/124.0 Safari/537.36 PiraChest/1.0')
TIMEOUT = (4, 15)
_NS = 'books_comics'
_TTL = 1200
_V = 'v6'
CATEGORIES = (
    ('', 'All Comics'),
    ('dc', 'DC Comics'),
    ('marvel', 'Marvel'),
    ('other-comics', 'Other Comics'),
)
TAGS = (
    ('', 'All Publishers & Tags'),
    ('dc-week', 'DC Week'),
    ('vertigo', 'Vertigo'),
    ('wildstorm', 'Wildstorm'),
    ('marvel-now', 'Marvel Week'),
    ('indie-week', 'Weekly Pack'),
    ('europe-comics', 'Europe Comics'),
    ('image-comics', 'Image Comics'),
    ('image-week', 'Image Week'),
    ('2000ad', '2000AD'),
    ('aftershock-comics', 'Aftershock'),
    ('antartic-press', 'Antartic Press'),
    ('archie', 'Archie'),
    ('avatar-press', 'Avatar Press'),
    ('aspen', 'Aspen'),
    ('black-mask-studio', 'Black Mask'),
    ('boom-studios', 'Boom Studios'),
    ('dark-horse', 'Dark Horse'),
    ('dynamite-entertainment', 'Dynamite'),
    ('idw', 'IDW'),
    ('lion-forge-comics', 'Lion Forge'),
    ('oni-press', 'Oni Press'),
    ('valiant', 'Valiant'),
    ('zenescope', 'Zenescope'),
)
_HIDDEN_CATEGORY_CLASSES = {'category-news', 'category-sponsored', 'category-blog'}
_HIDDEN_CATEGORY_LABELS = {'news', 'sponsored', 'blog', 'site update news'}
_TAG_LABELS: dict[str, str] = {}
_TAG_SLUGS: dict[str, str] = {}
for _slug, _label in TAGS:
    if not _slug:
        continue
    _words = _slug.replace('-', ' ')
    for _key in (_label.casefold(), _slug.casefold(), _words.casefold()):
        _TAG_LABELS.setdefault(_key, _label if _key == _label.casefold() else _words.title())
        _TAG_SLUGS.setdefault(_key, _slug)
for _label in ('DC Comics', 'Marvel Comics', 'Other Comics'):
    _TAG_LABELS.setdefault(_label.casefold(), _label)


def genre_label(name: str) -> str:
    text = _norm(name)
    key = text.lstrip('-').strip().casefold()
    return _TAG_LABELS.get(key, text)


def tag_slug(name: str) -> str:
    text = _norm(name)
    key = text.lstrip('-').strip().casefold()
    if key in _TAG_SLUGS:
        return _TAG_SLUGS[key]
    return re.sub(r'[^a-z0-9]+', '-', key).strip('-')
_DIRECT_EXT = re.compile(r'\.(?:zip|cbz|cbr|rar|7z|pdf|epub|mobi|azw3|torrent)$', re.I)
_PIXELDRAIN_RE = re.compile(r'pixeldrain\.com/(?:u|file|api/file)/([A-Za-z0-9_-]+)', re.I)
_UNSUPPORTED_HOSTS = (
    'terabox', '1024tera', 'vikingfile', 'vik1ngf1le', 'datanodes', 'mega.nz', 'mega.io',
    'mediafire', '1fichier', 'krakenfiles', 'drive.google', 'gofile', 'bowfile', 'mixdrop',
    'rapidgator', 'nitroflare', 'filefactory', 'uploadhaven', 'rootz', 'filesfly',
)
_YEAR_RE = re.compile(
    r'\bYear\s*:\s*((?:19|20)\d{2}(?:\s*[-/]\s*(?:(?:19|20)\d{2}|\d{2}))?)', re.I)
_SIZE_RE = re.compile(
    r'\bSize\s*:\s*(\d+(?:\.\d+)?\s*(?:KB|MB|GB|TB|B)'
    r'(?:\s*(?://|/|\+)\s*\d+(?:\.\d+)?\s*(?:KB|MB|GB|TB|B))?)', re.I)
_SEG_RE = re.compile(
    r'\b(Language|Image Format|Format|Pages|Publisher|Author|Writer|Artist|Series|Rating)'
    r'\s*:\s*([^|\n]+?)(?=\s*\||\n|$)', re.I)
_FORMAT_RE = re.compile(r'\b(CBR|CBZ|PDF|EPUB|MOBI|AZW3|DJVU|TXT)\b', re.I)

_session: Optional[requests.Session] = None
_lock = threading.Lock()


def _http() -> requests.Session:
    global _session
    if _session is None:
        with _lock:
            if _session is None:
                s = requests.Session()
                s.headers.update({
                    'User-Agent': USER_AGENT,
                    'Accept': 'text/html,application/xhtml+xml;q=0.9,*/*;q=0.8',
                    'Accept-Language': 'en-US,en;q=0.9',
                })
                _session = s
    return _session


def _fetch(url: str, params=None, timeout=TIMEOUT) -> str:
    last: Exception | str = 'network error'
    for attempt in range(3):
        try:
            resp = _http().get(url, params=params, timeout=timeout)
            if resp.status_code in (429, 500, 502, 503, 504) and attempt < 2:
                last = f'HTTP {resp.status_code}'
                try:
                    delay = float(resp.headers.get('Retry-After') or 0)
                except (TypeError, ValueError):
                    delay = 0
                time.sleep(min(max(delay, 2.0 * (attempt + 1)), 8.0))
                continue
            if not resp.ok:
                raise RuntimeError(f'GetComics returned HTTP {resp.status_code}')
            if not resp.text:
                raise RuntimeError('GetComics returned an empty page')
            return resp.text
        except requests.RequestException as exc:
            last = exc
            if attempt < 2:
                time.sleep(1.5 * (attempt + 1))
                continue
    raise RuntimeError(f'Could not reach GetComics: {last}')


def _norm(text) -> str:
    if hasattr(text, 'get_text'):
        text = text.get_text(' ', strip=True)
    return re.sub(r'\s+', ' ', str(text or '').replace('\xa0', ' ')).strip()


def _meta(text: str) -> dict[str, str]:
    text = str(text or '').replace('\xa0', ' ')
    meta: dict[str, str] = {}
    match = _YEAR_RE.search(text)
    if match:
        meta['year'] = re.sub(r'\s*[-/]\s*', '-', match.group(1)).strip()
    match = _SIZE_RE.search(text)
    if match:
        meta['size'] = _norm(match.group(1))
    for match in _SEG_RE.finditer(text):
        key = match.group(1).lower()
        value = _norm(match.group(2)).strip(' .|-')
        if value and key not in meta:
            meta[key] = value
    return meta


def _strip_meta(text: str) -> str:
    for rx in (_YEAR_RE, _SIZE_RE, _SEG_RE):
        text = rx.sub(' ', text or '')
    return re.sub(r'\s+', ' ', text).replace('|', ' ').strip(' .|-')[:2000]


def _title_case(label: str) -> str:
    return ' '.join(part.capitalize() if part.islower() else part for part in label.split())


def _parse_article(article) -> Optional[BookItem]:
    classes = set(article.get('class') or [])
    if classes & _HIDDEN_CATEGORY_CLASSES or 'sticky' in classes:
        return None
    labels = {_norm(node).casefold() for node in article.select('.post-category')}
    labels.discard('')
    if labels and labels <= _HIDDEN_CATEGORY_LABELS:
        return None
    link = article.select_one('h2.post-title a, h1.post-title a, .post-title a, a.post-read-more')
    if link is None:
        link = article.find('a', href=True)
    if link is None:
        return None
    href = str(link.get('href') or '').strip()
    if not href.startswith('http'):
        return None
    title = _norm(article.select_one('h1.post-title, h2.post-title, .post-title'))
    if not title:
        title = _norm(link.get('title') or link.get_text(' ', strip=True))
    if not title:
        return None
    slug = href.split('?', 1)[0].rstrip('/').rsplit('/', 1)[-1]
    ident = slug or str(article.get('id') or '').replace('post-', '')
    if not ident:
        return None
    cover = str(article.get('data-background-image') or '')
    if not cover:
        for img in article.select('img'):
            candidate = str(img.get('src') or img.get('data-src') or img.get('data-lazy-src') or '')
            if candidate.startswith('http') and 'gravatar' not in candidate and 'logo' not in candidate:
                cover = candidate
                break
    excerpt = _norm(article.select_one('.post-excerpt'))
    meta = _meta(excerpt)
    desc = _strip_meta(excerpt)
    fmt = ''
    match = _FORMAT_RE.search(meta.get('format', '') or excerpt)
    if match:
        fmt = match.group(1).upper()
    categories: list[str] = []
    seen_cats: set[str] = set()
    tag_slugs: dict[str, str] = {}
    for node in article.select('.post-category'):
        label = _norm(node)
        if label and label.casefold() not in seen_cats:
            seen_cats.add(label.casefold())
            categories.append(label)
        match = re.search(r'/tag/([^/?#]+)', str(node.get('href') or ''), re.I)
        if label and match:
            tag_slugs[label] = unquote(match.group(1))
    for cls in article.get('class') or []:
        if cls.startswith('tag-'):
            slug = cls[4:].strip()
            label = _title_case(slug.replace('-', ' ').strip())
            if label and label.casefold() not in seen_cats:
                seen_cats.add(label.casefold())
                categories.append(label)
            if label and slug:
                tag_slugs[label] = slug
    date_node = article.select_one('time[datetime], time')
    date = ''
    if date_node is not None:
        date = str(date_node.get('datetime') or _norm(date_node)).strip()
    extra: dict[str, Any] = {}
    if date:
        extra['published'] = date
    if meta.get('image format'):
        extra['image_format'] = meta['image format']
    if tag_slugs:
        extra['tag_slugs'] = tag_slugs
    return BookItem(
        id=ident, source='getcomics', hash=slug or ident, title=title[:400],
        author=meta.get('writer', '') or meta.get('author', ''), year=meta.get('year', ''),
        format=fmt, size=meta.get('size', ''), language=meta.get('language', ''),
        cover_url=html.unescape(cover), description=desc, href=href, date=date,
        content_type='comic', categories=categories[:30], extra=extra,
    )


def _parse_list(html_text: str, page: int) -> BookSearchResult:
    soup = BeautifulSoup(html_text, 'html.parser')
    entries: list[BookItem] = []
    seen: set[str] = set()
    for article in soup.select('article.post, article.cover-post'):
        try:
            item = _parse_article(article)
        except Exception as exc:
            logger.debug('GetComics card parse failed: %s', exc)
            continue
        if item is None or item.id in seen:
            continue
        seen.add(item.id)
        entries.append(item)
    has_more = bool(soup.select_one('a.nextpostslink, a.next.page-numbers'))
    if not has_more:
        hrefs = ' '.join(str(a.get('href') or '') for a in soup.select('a.page-numbers'))
        has_more = any(int(n) > page for n in re.findall(r'/page/(\d+)/', hrefs))
    return BookSearchResult(entries, has_more=has_more, total=0)


def _source_kind(label: str, url: str) -> Optional[str]:
    low = label.casefold()
    if 'read online' in low:
        return None
    if url.startswith('magnet:'):
        return 'magnet'
    if 'torrent' in low:
        return 'torrent'
    parsed = urlsplit(url)
    host = parsed.netloc.lower()
    if 'pixeldrain.com' in host:
        return 'pixeldrain'
    if any(token in host for token in _UNSUPPORTED_HOSTS):
        return None
    if _DIRECT_EXT.search(parsed.path or ''):
        return 'direct'
    if host == 'getcomics.org' or host.endswith('.getcomics.org'):
        return 'auto'
    return None


def _parse_sources(scope) -> list[dict[str, str]]:
    sources: list[dict[str, str]] = []
    seen: set[str] = set()
    for anchor in scope.select('.aio-button-center a[href], a[href^="magnet:"]'):
        url = html.unescape(str(anchor.get('href') or '').strip())
        if not url or (not url.startswith(('http://', 'https://', 'magnet:'))):
            continue
        if url in seen:
            continue
        label = _norm(anchor) or str(anchor.get('title') or '').strip() or 'Download'
        if 'readcomicsonline' in url.lower() or 'read online' in label.casefold():
            continue
        kind = _source_kind(label, url)
        if kind is None:
            continue
        seen.add(url)
        sources.append({'name': label, 'url': url, 'kind': kind})
    return sources


def pick_source(sources: list[dict[str, str]]) -> Optional[dict[str, str]]:
    return next(iter(sources or []), None)


def _is_pixeldrain(url: str) -> bool:
    return bool(_PIXELDRAIN_RE.search(url or ''))


def _resolve_pixeldrain(url: str) -> tuple[str, str, str]:
    match = _PIXELDRAIN_RE.search(url or '')
    if not match:
        raise RuntimeError('Unrecognized Pixeldrain link.')
    ident = match.group(1)
    name = ''
    try:
        info = _http().get(f'https://pixeldrain.com/api/file/{ident}/info', timeout=(4, 10))
        if info.ok:
            data = info.json()
            name = str(data.get('name') or '')
            if data.get('can_download') is False:
                raise RuntimeError(data.get('availability_message') or 'This Pixeldrain file cannot be downloaded.')
    except RuntimeError:
        raise
    except Exception:
        pass
    return 'http', f'https://pixeldrain.com/api/file/{ident}?download', name


def _filename_from(headers, url: str) -> str:
    disposition = headers.get('Content-Disposition') or headers.get('content-disposition') or ''
    match = re.search(r"filename\*\s*=\s*(?:UTF-8'')?([^;]+)", disposition, re.I)
    if match:
        return unquote(match.group(1).strip().strip('"'))
    match = re.search(r'filename\s*=\s*"?([^";]+)"?', disposition, re.I)
    if match:
        return unquote(match.group(1).strip())
    return unquote(os.path.basename(urlsplit(url).path))


def resolve_source(source: dict[str, str]) -> tuple[str, str, str]:
    kind = str(source.get('kind') or '')
    url = html.unescape(str(source.get('url') or '').strip())
    if not url:
        raise RuntimeError('This download source has no link.')
    if kind == 'magnet':
        return 'magnet', url, ''
    if kind == 'torrent':
        return 'torrent', url, ''
    if kind == 'pixeldrain' or _is_pixeldrain(url):
        return _resolve_pixeldrain(url)
    resp = None
    try:
        resp = _http().get(url, stream=True, timeout=(8, 20), allow_redirects=True)
        if resp.status_code >= 400:
            raise RuntimeError(f'{source.get("name") or "Download"} returned HTTP {resp.status_code}.')
        final = resp.url or url
        headers = resp.headers
    except requests.RequestException as exc:
        raise RuntimeError(f'Could not resolve {source.get("name") or "download"} link: {exc}') from exc
    finally:
        if resp is not None:
            resp.close()
    if _is_pixeldrain(final):
        return _resolve_pixeldrain(final)
    ctype = (headers.get('Content-Type') or headers.get('content-type') or '').lower()
    if 'text/html' in ctype or 'application/xhtml' in ctype:
        raise RuntimeError('The server returned a web page instead of a file. Try another source.')
    return 'http', final, _filename_from(headers, final)


def default_downloads_dir() -> str:
    from src.core.config import settings
    return getattr(settings, 'download_dir_comics', '') or os.path.join(settings.download_dir, 'comics')


def download_book(book: BookItem, dest_dir: Optional[str] = None, progress=None, is_cancelled=None,
                  note=None, source: Optional[dict[str, str]] = None) -> str:
    note = note or (lambda _text: None)
    sources = list(book.extra.get('download_sources') or [])
    source = source or pick_source(sources)
    if source is None:
        raise RuntimeError('No downloadable source found for this comic.')
    note(f'Resolving {source.get("name") or "download"}…')
    kind, direct, filename = resolve_source(source)
    if kind != 'http':
        raise RuntimeError('This source must be downloaded as a torrent.')
    dest = dest_dir or default_downloads_dir()
    os.makedirs(dest, exist_ok=True)
    name = safe_filename(filename or book.title, 'comic')
    if not os.path.splitext(name)[1]:
        fmt = re.sub(r'[^a-z0-9]', '', (book.format or '').lower())
        name = f'{name}.{fmt if fmt in ("cbz", "cbr", "pdf", "epub") else "zip"}'
    path = os.path.join(dest, name)
    return download_stream(direct, path, progress, is_cancelled,
                           headers={'User-Agent': USER_AGENT, 'Referer': book.href},
                           note=note, connections=4)


def _list_url(page: int, category: str = '', tag: str = '') -> str:
    category = str(category or '').strip().strip('/')
    tag = str(tag or '').strip().strip('/')
    if category:
        path = f'/cat/{category}/'
    elif tag:
        path = f'/tag/{tag}/'
    else:
        path = '/'
    if page > 1:
        path = f'{path}page/{page}/' if path != '/' else f'/page/{page}/'
    return BASE + path


def search(query: str, page: int = 1, use_cache: bool = True, category: str = '',
           tag: str = '') -> BookSearchResult:
    query = re.sub(r'\s+', ' ', str(query or '')).strip()
    category = str(category or '').strip().strip('/')
    tag = str(tag or '').strip().strip('/')
    key = f'{_V}:search:{page}:{category}:{tag}:{query.casefold()}'
    if use_cache:
        try:
            cached = cache.load(_NS, key, ttl_seconds=_TTL)
            if cached is not None:
                return BookSearchResult.from_dict(cached)
        except Exception as exc:
            logger.debug('GetComics cache read failed: %s', exc)
    url = _list_url(page, category, tag)
    params: dict[str, str] = {}
    if query:
        params['s'] = query
    if category and tag:
        params['tag'] = tag
    result = _parse_list(_fetch(url, params=params or None), page)
    if use_cache and result.entries:
        try:
            cache.save(_NS, key, result.to_dict())
        except Exception as exc:
            logger.debug('GetComics cache write failed: %s', exc)
    return result


def browse(page: int = 1, use_cache: bool = True, category: str = '', tag: str = '') -> BookSearchResult:
    return search('', page, use_cache, category=category, tag=tag)


def details_for_entry(entry: BookItem, use_cache: bool = True) -> BookItem:
    ident = entry.id or entry.hash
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
    url = entry.href if (entry.href or '').startswith('http') else f'{BASE}/{ident}/'
    try:
        html_text = _fetch(url, timeout=(4, 12))
    except Exception as exc:
        logger.debug('GetComics details fetch failed for %s: %s', ident, exc)
        return entry
    try:
        soup = BeautifulSoup(html_text, 'html.parser')
        result = BookItem.from_dict(entry.to_dict())
        result.href = url
        title_node = soup.select_one('h1.post-title, article h1')
        og_title = soup.select_one('meta[property="og:title"]')
        title = _norm(title_node) if title_node is not None else ''
        if not title and og_title is not None:
            title = _norm(og_title.get('content'))
        title = re.sub(r'\s*[–-]\s*GetComics\s*$', '', title, flags=re.I).strip()
        if title and len(title) < 400:
            result.title = title
        og_image = soup.select_one('meta[property="og:image"]')
        cover = _norm(og_image.get('content')) if og_image is not None else ''
        if cover.startswith('http'):
            result.cover_url = html.unescape(cover)
        content = soup.select_one('section.post-contents') or soup.select_one('article.post-body')
        desc_parts: list[str] = []
        meta: dict[str, str] = {}
        if content is not None:
            meta = _meta(content.get_text(' ', strip=True))
            for child in content.find_all(recursive=False):
                if child.name in ('script', 'style', 'ins', 'iframe'):
                    continue
                classes = child.get('class') or []
                if 'aio-button-center' in classes or child.select_one('.aio-button-center'):
                    continue
                text = _norm(child)
                if not text:
                    continue
                if child.name in ('h2', 'h3') and 'download' in text.casefold():
                    break
                if 'download now' in text.casefold():
                    break
                if re.match(r'^(Language|Image Format|Year|Size|Format|Pages)\s*:', text):
                    continue
                desc_parts.append(text)
        desc = '\n\n'.join(desc_parts).strip()
        if desc:
            result.description = desc
        else:
            og_desc = soup.select_one('meta[name="description"], meta[property="og:description"]')
            fallback = _norm(og_desc.get('content')) if og_desc is not None else ''
            if fallback:
                result.description = fallback
        for attr, key_name in (('year', 'year'), ('size', 'size'), ('language', 'language'),
                               ('format', 'format'), ('pages', 'pages'), ('publisher', 'publisher'),
                               ('series', 'series'), ('rating', 'rating')):
            value = meta.get(key_name, '')
            if value:
                setattr(result, attr, value)
        if not result.author:
            result.author = meta.get('author', '') or meta.get('writer', '')
        if not result.format and content is not None:
            match = _FORMAT_RE.search(content.get_text(' ', strip=True))
            if match:
                result.format = match.group(1).upper()
        if meta.get('image format'):
            result.extra['image_format'] = meta['image format']
        source_scope = content if content is not None else soup
        sources = _parse_sources(source_scope)
        if sources:
            result.extra['download_sources'] = sources
        scope = soup.select_one('article.post-body') or soup
        categories: list[str] = []
        seen_cats: set[str] = set()
        tag_slugs: dict[str, str] = {}
        for node in scope.select('a.post-category, .post-tags a, .post-categories a'):
            label = _norm(node)
            if label and label.casefold() not in seen_cats:
                seen_cats.add(label.casefold())
                categories.append(label)
            match = re.search(r'/tag/([^/?#]+)', str(node.get('href') or ''), re.I)
            if label and match:
                tag_slugs[label] = unquote(match.group(1))
        if categories:
            result.categories = categories[:30]
        if tag_slugs:
            result.extra['tag_slugs'] = tag_slugs
        date_node = scope.select_one('time[datetime], time')
        if date_node is not None:
            date = str(date_node.get('datetime') or _norm(date_node)).strip()
            if date:
                result.date = date
                result.extra['published'] = date
        if use_cache and ident:
            try:
                cache.save(_NS, key, result.to_dict())
            except Exception as exc:
                logger.debug('GetComics details cache write failed: %s', exc)
        return result
    except Exception as exc:
        logger.debug('GetComics details parse failed for %s: %s', ident, exc)
        return entry
