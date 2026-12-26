from __future__ import annotations

import html as html_lib
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Optional
from urllib.parse import quote, urlencode

from ..base import (
    RepackEntry,
    RepackPage,
    RepackDetails,
    RepackSource,
    DEFAULT_TTL_SECONDS,
    Cancelled,
    check_cancelled,
    http_get_json,
    load_page,
    save_page,
    load_details,
    save_details,
    submit_ctx,
)

logger = logging.getLogger(__name__)

_BASE = 'https://gog.squid.wtf'
_API = f'{_BASE}/api'
_GOG_API = 'https://api.gog.com/v2/games'
_CATALOG = 'https://catalog.gog.com/v1/catalog'
_PAGE_SIZE = 48
_GENRE_FALLBACK = ['Action', 'Adventure', 'Arcade', 'Building', 'Card Game', 'Chess', 'Combat', 'Comedy',
                   'Detective-mystery', 'Economic', 'Educational', 'Espionage', 'Exploration', 'FPP', 'Fantasy',
                   'Fighting', 'Hidden Object', 'Historical', 'Horror', 'JRPG', 'Managerial', 'Metroidvania',
                   'Modern', 'Mystery', 'Narrative', 'Naval', 'Off-road', 'Open World', 'Pinball', 'Platformer',
                   'Point-and-click', 'Programming', 'Puzzle', 'Racing', 'Rally', 'Real-time', 'Roguelike',
                   'Role-playing', 'Sandbox', 'Sci-fi', "Shoot 'em Up", 'Shooter', 'Simulation', 'Soccer',
                   'Sports', 'Stealth', 'Strategy', 'Survival', 'TPP', 'Tactical', 'Team sport', 'Touring',
                   'Turn-based', 'Virtual life', 'Visual Novel']
_SCREENSHOT_LIMIT = 6
_REQUEST_TIMEOUT = 20
_CATALOG_TTL_SECONDS = 7 * 24 * 60 * 60
_HTTP_HEADERS = {'Accept': 'application/json'}
_UNIT = {'B': 1, 'KB': 1024, 'MB': 1024 ** 2, 'GB': 1024 ** 3, 'TB': 1024 ** 4}
_SIZE_RE = re.compile(r'([\d.]+)\s*(B|KB|MB|GB|TB)', re.I)

_executor = ThreadPoolExecutor(max_workers=16, thread_name_prefix='gogsquid-fetch')


def shutdown_executor(wait: bool = True) -> None:
    try:
        _executor.shutdown(wait=wait, cancel_futures=True)
    except Exception:
        logger.warning('Failed to shut down GOG Archive fetch executor', exc_info=True)


def _size_bytes(text) -> int:
    match = _SIZE_RE.search(str(text or ''))
    if not match:
        return 0
    return int(float(match.group(1)) * _UNIT[match.group(2).upper()])


def _human_size(value: int) -> str:
    if value <= 0:
        return ''
    for unit in ('TB', 'GB', 'MB'):
        if value >= _UNIT[unit]:
            return f'{value / _UNIT[unit]:.1f} {unit}'
    return f'{value / 1024:.0f} KB'


def _released(timestamp) -> str:
    try:
        return time.strftime('%Y-%m-%d', time.gmtime(int(timestamp)))
    except (TypeError, ValueError, OSError):
        return ''


def _html_to_text(raw) -> str:
    text = str(raw or '')
    text = re.sub(r'(?is)<(video|audio|script|style|iframe)\b[^>]*>.*?</\1>', ' ', text)
    text = re.sub(r'(?is)</?(video|audio|source|script|style|iframe)\b[^>]*>', ' ', text)
    text = re.sub(r'(?is)<li\b[^>]*>', '\n- ', text)
    text = re.sub(r'(?is)<br\s*/?>', '\n', text)
    text = re.sub(r'(?is)</(p|div|li|h[1-6]|tr|blockquote|ul|ol)\s*>', '\n\n', text)
    text = re.sub(r'(?s)<[^>]+>', '', text)
    text = html_lib.unescape(text).replace('\xa0', ' ')
    lines = [re.sub(r'[ \t]+', ' ', line).strip() for line in text.splitlines()]
    out: list[str] = []
    for line in lines:
        if not line:
            if out and out[-1] != '':
                out.append('')
        else:
            out.append(line)
    return '\n'.join(out).strip()


def _gog_api_fields(data: dict) -> dict:
    if not isinstance(data, dict):
        return {}
    links = data.get('_links') or {}
    embedded = data.get('_embedded') or {}

    def _href(container: dict, key: str) -> str:
        value = (container or {}).get(key)
        return value.get('href') if isinstance(value, dict) else ''

    shots: list[str] = []
    for shot in embedded.get('screenshots') or []:
        href = (((shot or {}).get('_links') or {}).get('self') or {}).get('href') or ''
        if not href:
            continue
        url = href.replace('{formatter}', '1600')
        if '{' not in url:
            shots.append(url)
    return {
        'cover_url': _href(links, 'boxArtImage'),
        'background_url': _href(links, 'backgroundImage'),
        'description': _html_to_text(data.get('description') or data.get('overview') or ''),
        'screenshots': list(dict.fromkeys(shots))[:_SCREENSHOT_LIMIT],
    }


def _pixeldrain_groups(download_links: dict) -> list[dict]:
    """Only PixelDrain can be turned into a plain HTTP file URL."""
    parts: list[dict] = []
    for section in sorted(download_links or {}, key=lambda name: (name != 'game', name)):
        hosters = download_links.get(section) or {}
        host = hosters.get('pixeldrain') if isinstance(hosters, dict) else None
        for link in (host or {}).get('links') or []:
            url = (link.get('link') or '').strip()
            if not url:
                continue
            name = link.get('label') or ''
            parts.append({'url': url, 'label': name, 'name': name})
    if not parts:
        return []
    label = f'PixelDrain ({len(parts)} files)' if len(parts) > 1 else 'PixelDrain'
    return [{'host': 'PixelDrain', 'label': label, 'url': parts[0]['url'], 'parts': parts}]


class GogArchiveSource(RepackSource):
    key = 'gogsquid'
    display_name = 'GOG Archive'
    tag_aliases = {
        'rpg': 'Role-playing',
        'fps': 'FPP',
        'point and click': 'Point-and-click',
        'shoot em up': "Shoot 'em Up",
        'scifi': 'Sci-fi',
        'turn based': 'Turn-based',
        'real time': 'Real-time',
        'open world': 'Open World',
    }

    def __init__(self, ttl_seconds: int = DEFAULT_TTL_SECONDS):
        self._ttl = ttl_seconds
        self._catalog_memo: tuple[float, dict] | None = None

    def _fetch_catalog_page(self, page: int) -> list[dict]:
        query = urlencode({
            'limit': 100,
            'page': page,
            'productType': 'in:game',
            'countryCode': 'US',
            'locale': 'en-US',
            'currencyCode': 'USD',
        })
        data = http_get_json(f'{_CATALOG}?{query}', timeout=_REQUEST_TIMEOUT, headers=_HTTP_HEADERS)
        return (data.get('products') if isinstance(data, dict) else None) or []

    def _load_catalog_index(self, use_cache: bool = True) -> dict:
        memo = self._catalog_memo
        if use_cache and memo is not None and time.monotonic() - memo[0] < _CATALOG_TTL_SECONDS:
            return memo[1]
        cache_key = '__gog_catalog_index__'
        if use_cache:
            cached = load_page(self.key, cache_key, ttl_seconds=_CATALOG_TTL_SECONDS)
            if cached is not None:
                index = (cached.get('entries') or [{}])[0].get('map') or {}
                self._catalog_memo = (time.monotonic(), index)
                return index
        try:
            query = urlencode({
                'limit': 100,
                'page': 1,
                'productType': 'in:game',
                'countryCode': 'US',
                'locale': 'en-US',
                'currencyCode': 'USD',
            })
            first_data = http_get_json(f'{_CATALOG}?{query}', timeout=_REQUEST_TIMEOUT, headers=_HTTP_HEADERS)
            first = (first_data.get('products') if isinstance(first_data, dict) else None) or []
            try:
                total_pages = int(first_data.get('pages') or 1) if isinstance(first_data, dict) else 1
            except (TypeError, ValueError):
                total_pages = 1
            pages: list[list[dict]] = [first]
            complete = True
            if total_pages > 1:
                futures = [
                    _executor.submit(self._fetch_catalog_page, page)
                    for page in range(2, total_pages + 1)
                ]
                for future in futures:
                    try:
                        pages.append(future.result())
                    except Cancelled:
                        for pending in futures:
                            pending.cancel()
                        raise
                    except Exception as exc:
                        complete = False
                        logger.info('GOG catalog page unavailable: %s', exc)
            index: dict[str, dict] = {}
            for products in pages:
                for product in products:
                    slug = (product.get('slug') or '').strip()
                    if not slug:
                        continue
                    index[slug] = {
                        'id': str(product.get('id') or ''),
                        'cover': product.get('coverVertical') or '',
                    }
            if complete and index:
                save_page(self.key, cache_key, [{'map': index}], False)
            self._catalog_memo = (time.monotonic(), index)
            return index
        except Cancelled:
            raise
        except Exception as exc:
            logger.warning('Could not load GOG vertical cover index: %s', exc)
            return {}

    def _fetch_vertical_cover(self, slug: str, use_cache: bool = True) -> str:
        if not slug:
            return ''
        cache_key = f'cover:{slug}'
        if use_cache:
            cached = load_details(self.key, cache_key, ttl_seconds=_CATALOG_TTL_SECONDS)
            if cached is not None:
                return str(cached.get('cover') or '')
        try:
            check_cancelled()
            data = http_get_json(f'{_API}/games/{quote(slug)}', timeout=_REQUEST_TIMEOUT, headers=_HTTP_HEADERS)
            gog_id = str(data.get('id') or '').strip()
            cover = ''
            if gog_id:
                api = http_get_json(f'{_GOG_API}/{quote(gog_id)}?locale=en-US',
                                    timeout=_REQUEST_TIMEOUT, headers=_HTTP_HEADERS)
                cover = _gog_api_fields(api).get('cover_url') or ''
            if cover:
                save_details(self.key, cache_key, {'cover': cover})
            return cover
        except Cancelled:
            raise
        except Exception as exc:
            logger.info('GOG vertical cover unavailable for %s: %s', slug, exc)
            return ''

    def _fill_missing_covers(self, entries: list[RepackEntry], use_cache: bool) -> None:
        missing = [entry for entry in entries
                   if entry.slug and not str(entry.poster_url or '').lower().split('?', 1)[0].endswith(('.jpg', '.jpeg', '.png'))]
        if not missing:
            return
        futures = {
            submit_ctx(_executor, self._fetch_vertical_cover, entry.slug, use_cache): entry
            for entry in missing
        }
        for future in as_completed(list(futures)):
            entry = futures[future]
            try:
                cover = future.result()
            except Cancelled:
                for pending in futures:
                    pending.cancel()
                raise
            except Exception:
                cover = ''
            if cover:
                entry.poster_url = cover

    def _entry(self, game: dict, catalog: dict | None = None) -> RepackEntry:
        slug = game.get('slug') or ''
        genres = [str(g) for g in (game.get('genres') or []) if g]
        title = game.get('title') or slug
        info = (catalog or {}).get(slug) or {}
        return RepackEntry(
            source=self.key,
            title=title,
            url=f'{_BASE}/game/{slug}',
            poster_url=info.get('cover') or game.get('image'),
            slug=slug,
            meta_text=', '.join(genres[:2]),
            extra={
                'genres': ', '.join(genres),
                'genre_list': genres,
                'developer': game.get('developer') or '',
                'rating': game.get('rating'),
                'popularity_ranking': game.get('popularity_ranking'),
                'release_timestamp': game.get('release_timestamp'),
                'current_version': game.get('current_version') or '',
                'infohash': game.get('infohash') or '',
                'gog_id': info.get('id') or '',
            },
        )

    def _fetch(self, page: int, params: dict, cache_key: str, use_cache: bool) -> RepackPage:
        cache_key = f'v3:{cache_key}'
        if use_cache:
            cached = load_page(self.key, cache_key, ttl_seconds=self._ttl)
            if cached is not None:
                return RepackPage(
                    entries=[RepackEntry.from_dict(e) for e in cached.get('entries') or []],
                    page=page, has_more=bool(cached.get('has_more')),
                )
        query = {'page': page, 'limit': _PAGE_SIZE}
        query.update(params)
        check_cancelled()
        data = http_get_json(f'{_API}/games?{urlencode(query, doseq=True)}', timeout=_REQUEST_TIMEOUT, headers=_HTTP_HEADERS)
        catalog = self._load_catalog_index(use_cache=use_cache)
        entries = [self._entry(game, catalog) for game in (data.get('games') or []) if game.get('slug')]
        self._fill_missing_covers(entries, use_cache=use_cache)
        try:
            pages = int(data.get('pages') or 0)
        except (TypeError, ValueError):
            pages = 0
        has_more = bool(pages and page < pages)
        save_page(self.key, cache_key, [e.to_dict() for e in entries], has_more)
        return RepackPage(entries=entries, page=page, has_more=has_more)

    def fetch_page(self, page: int, use_cache: bool = True) -> RepackPage:
        return self._fetch(page, {}, f'page:{page}', use_cache)

    @staticmethod
    def _split_genre_filter(text: str) -> tuple[list[str], list[str]]:
        inc: list[str] = []
        exc: list[str] = []
        seen: set[str] = set()
        for raw in str(text or '').split(','):
            name = raw.strip()
            if not name:
                continue
            is_exc = name.startswith('-') and len(name) > 1
            clean = name[1:].strip() if is_exc else name
            key = clean.casefold()
            if not clean or key in seen:
                continue
            seen.add(key)
            (exc if is_exc else inc).append(clean)
        return inc, exc

    def all_tag_names(self) -> list[str]:
        cache_key = '__filters_genres__'
        cached = load_details(self.key, cache_key, ttl_seconds=_CATALOG_TTL_SECONDS)
        if cached is not None:
            names = [str(g) for g in cached.get('genres') or [] if g]
            if names:
                return names
        try:
            data = http_get_json(f'{_API}/filters', timeout=_REQUEST_TIMEOUT, headers=_HTTP_HEADERS)
            names = [str(g) for g in (data.get('genres') or []) if g]
            if names:
                save_details(self.key, cache_key, {'genres': names})
            return names
        except Exception as exc:
            logger.info('GOG genres unavailable: %s', exc)
            return list(_GENRE_FALLBACK)

    def _fetch_genres(self, inc: list[str], exc: list[str], page: int = 1,
                      use_cache: bool = True) -> RepackPage:
        if not inc and not exc:
            return self.fetch_page(page, use_cache=use_cache)
        exc_sorted = sorted(dict.fromkeys(self.canonical_tag_names(exc)), key=str.casefold)
        banned_keys = {g.casefold() for g in exc_sorted}
        inc_canon = [g for g in self.canonical_tag_names(inc) if g.casefold() not in banned_keys]
        inc_sorted = sorted(dict.fromkeys(inc_canon), key=str.casefold)
        if len(inc_sorted) == 1 and not exc_sorted:
            return self._fetch(page, {'genre': inc_sorted[0]}, f'genre:{inc_sorted[0]}:{page}', use_cache)
        key_part = 'genre-v4:' + '+'.join(inc_sorted) + '-x-' + '+'.join(exc_sorted)
        cache_key = f'v4:{key_part}:{page}'
        if use_cache:
            cached = load_page(self.key, cache_key, ttl_seconds=self._ttl)
            if cached is not None:
                return RepackPage(
                    entries=[RepackEntry.from_dict(e) for e in cached.get('entries') or []],
                    page=page, has_more=bool(cached.get('has_more')),
                )
        needed_inc = {g.casefold() for g in inc_sorted}
        banned = {g.casefold() for g in exc_sorted}
        primary = inc_sorted[0] if inc_sorted else ''
        want = page * _PAGE_SIZE
        matched: list[RepackEntry] = []
        raw_page = 1
        has_more = False
        while len(matched) < want:
            if raw_page > 1 and not has_more:
                break
            params = {'genre': primary} if primary else {}
            raw = self._fetch(raw_page, params, f'rawgenre:{primary.casefold() or "*"}:{raw_page}', use_cache)
            has_more = bool(raw.has_more)
            for entry in raw.entries:
                genres = (entry.extra or {}).get('genre_list') or [
                    g.strip() for g in str((entry.extra or {}).get('genres') or '').split(',') if g.strip()
                ]
                gset = {str(g).casefold() for g in genres}
                if needed_inc and not needed_inc <= gset:
                    continue
                if banned and banned & gset:
                    continue
                matched.append(entry)
            raw_page += 1
            if not raw.entries and not has_more:
                break
        start = (page - 1) * _PAGE_SIZE
        entries = matched[start:start + _PAGE_SIZE]
        more = len(matched) > want or (len(matched) >= want and has_more)
        save_page(self.key, cache_key, [e.to_dict() for e in entries], more)
        return RepackPage(entries=entries, page=page, has_more=more)

    def fetch_list(self, list_key: str, page: int = 1, use_cache: bool = True) -> RepackPage:
        if not list_key:
            return self.fetch_page(page, use_cache=use_cache)
        if list_key.startswith('genre:'):
            inc, exc = self._split_genre_filter(list_key[6:])
            return self._fetch_genres(inc, exc, page, use_cache)
        return self.fetch_page(page, use_cache=use_cache)

    def fetch_tag(self, tag: str, page: int = 1, use_cache: bool = True, exclude=None) -> RepackPage:
        inc, exc = self._split_genre_filter(tag)
        for name in str(exclude or '').split(','):
            clean = name.strip().lstrip('-').strip()
            if clean and clean.casefold() not in {e.casefold() for e in exc}:
                exc.append(clean)
        return self._fetch_genres(inc, exc, page, use_cache)

    def search(self, query: str, page: int = 1, use_cache: bool = True) -> RepackPage:
        query = (query or '').strip()
        if not query:
            return RepackPage(entries=[], page=page, has_more=False)
        return self._fetch(page, {'search': query}, f'search:{query.casefold()}:{page}', use_cache)

    def fetch_details(self, entry: RepackEntry, use_cache: bool = True) -> RepackDetails:
        slug = entry.slug or ''
        if not slug:
            match = re.search(r'/game/([^/?#]+)', entry.url or '')
            slug = match.group(1) if match else ''
        if not slug:
            raise RuntimeError('GOG Archive entry has no slug')
        cache_key = f'v4:{slug}'
        if use_cache:
            cached = load_details(self.key, cache_key, ttl_seconds=self._ttl)
            if cached is not None:
                return RepackDetails.from_dict(cached)

        check_cancelled()
        data = http_get_json(f'{_API}/games/{quote(slug)}', timeout=_REQUEST_TIMEOUT, headers=_HTTP_HEADERS)
        title = data.get('title') or entry.title
        genres = [str(g) for g in (data.get('genres') or []) if g]
        tags = [str(t) for t in (data.get('tags') or []) if t]
        files = data.get('files') or {}
        all_files = [item for group in files.values() if isinstance(group, list) for item in group]
        total_bytes = sum(_size_bytes(item.get('size')) for item in all_files if isinstance(item, dict))
        size_info = _human_size(total_bytes) or None

        gog_id = str(data.get('id') or (entry.extra or {}).get('gog_id') or '').strip()
        api_fields: dict = {}
        if gog_id:
            try:
                check_cancelled()
                api_data = http_get_json(f'{_GOG_API}/{quote(gog_id)}?locale=en-US',
                                         timeout=_REQUEST_TIMEOUT, headers=_HTTP_HEADERS)
                api_fields = _gog_api_fields(api_data)
            except Cancelled:
                raise
            except Exception as exc:
                logger.info('GOG details enrichment unavailable for %s: %s', slug, exc)

        cover_url = api_fields.get('cover_url') or (entry.extra or {}).get('cover') or ''
        if not cover_url:
            catalog = self._load_catalog_index(use_cache=use_cache)
            cover_url = ((catalog.get(slug) or {}).get('cover')) or ''
        cover_url = cover_url or entry.poster_url or data.get('image')

        magnet = (data.get('magnet_link') or '').strip()
        infohash = (data.get('infohash') or '').strip()
        if not magnet and infohash:
            magnet = f'magnet:?xt=urn:btih:{infohash}&dn={quote(title)}'

        developer = data.get('developer') or ''
        publisher = data.get('publisher') or ''
        version = data.get('current_version') or data.get('gog_version') or ''

        extra = {
            'magnet_url': magnet,
            'repack_size': size_info,
            'current_version': version,
            'rating': f"{data['rating']}/5" if data.get('rating') is not None else '',
            'genres': ', '.join(genres),
            'company': developer or publisher,
            'released': _released(data.get('release_timestamp')),
            'has_torrent': bool(magnet),
            'infohash': infohash,
            'logo_url': ((api_data.get('_links') or {}).get('logo') or {}).get('href') if api_fields else '',
        }
        if api_fields.get('screenshots'):
            extra['screenshot_urls'] = api_fields['screenshots']
        links = _pixeldrain_groups(data.get('download_links') or {})
        if links:
            extra['download_links'] = links
        extra = {key: value for key, value in extra.items() if value not in (None, '', False)}

        details = RepackDetails(
            source=self.key,
            url=f'{_BASE}/game/{slug}',
            title=title,
            cover_url=cover_url,
            cover_path=None,
            description=api_fields.get('description') or '',
            size_info=size_info,
            extra=extra,
        )
        save_details(self.key, cache_key, details.to_dict())
        return details

    def fetch_latest_repacks(self, use_cache: bool = True) -> list[RepackEntry]:
        # The catalog is served by popularity; a "latest" row would duplicate the grid.
        return []

    def fetch_upcoming_repacks(self, use_cache: bool = True) -> Optional[RepackDetails]:
        return None
