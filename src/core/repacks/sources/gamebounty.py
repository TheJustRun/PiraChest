from __future__ import annotations
import base64
import html as _h
import json
import logging
import random
import re
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Optional
from urllib.parse import quote, unquote, urlparse
import httpx

from ..base import (RepackEntry, RepackPage, RepackDetails, RepackSource, DEFAULT_TTL_SECONDS,
                    http_client, http_get, load_page, save_page, load_details, save_details)

logger = logging.getLogger(__name__)
_BASE = 'https://gamebounty.st'
_PAGE_SIZE = 48
_LD_RE = re.compile(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.S | re.I)
_GENRE_FALLBACK = ['Action', 'Adventure', 'Arcade', "Beat 'em up", 'Card Game', 'Casual', 'City Builder',
                   'Dating Sim', 'Dungeon Crawler', 'Fighting', 'Hack and Slash', 'Horror', 'Idle', 'Indie',
                   'Interactive Fiction', 'JRPG', 'Life Sim', 'Management', 'Metroidvania', 'MMO', 'Mystery',
                   'Platformer', 'Point & Click', 'Puzzle', 'Racing', 'Rhythm', 'Roguelike', 'RPG', 'Sandbox',
                   "Shoot 'em up", 'Shooter', 'Simulation', 'Souls-like', 'Sports', 'Stealth', 'Strategy',
                   'Survival', 'Tactics', 'Tower Defense', 'Visual Novel']
_TAG = re.compile(r'<[^>]+>')
_WS = re.compile(r'\s+')
_CARD = re.compile(r'<a href="(/[^"]+?)-free-pc-download" aria-label="([^"]*)"')
_IMG = re.compile(r'<img[^>]+src="([^"]+)"')
_GEN = re.compile(r'text-\[12px\] text-2">([^<]*)</p>')
_SIZE = re.compile(r'</svg>(\d[\d.]*\s?[KMGT]B)</span>')
ADULT_QS = 'adult=only'


def shutdown_executor(wait: bool = True) -> None:
    return
_LISTS = {'trending': '/trending', 'top': '/top-games', 'new': '/new-releases',
          'updated': '/recently-updated', 'under5': '/games/under-5gb', 'collections': '/collections'}
_COLL = re.compile(r'<a class="fade-up block no-underline" href="/collections/([^"]+)">(.*?)</a>', re.S)
_H2 = re.compile(r'<h2[^>]*>(.*?)</h2>', re.S)
_COUNT = re.compile(r'>(\d+)(?:<!-- -->)? (?:<!-- -->)?games<')
_SHOT = re.compile(r'https://shared[^"\'\s<>]+?\.1920x1080\.jpg[^"\'\s<>]*')
_SCREENSHOT_LIMIT = 6


def _cover(src: str) -> str:
    src = _h.unescape(src)
    src = re.sub(r'([?&]w=)\d+', r'\g<1>640', src)
    return _BASE + src if src.startswith('/') else src


def _get(url: str) -> str:
    r = http_get(url, timeout=12, headers={'Accept': 'text/html'})
    r.raise_for_status()
    return r.text


def _text(doc: str) -> str:
    return _WS.sub(' ', _h.unescape(_TAG.sub(' ', doc))).strip()


def _logo(doc: str) -> str:
    plain = unquote(_h.unescape(doc).replace('\\/', '/').replace('\\u002F', '/'))
    steam = r'https://[\w.-]*steamstatic\.com/(?:store_item_assets/)?steam/apps/'
    urls = re.findall(r'https://cdn\d*\.steamgriddb\.com/logo(?:_thumb)?/[\w-]+\.(?:png|webp)', plain)
    urls += re.findall(steam + r'\d+/(?:[0-9a-f]{40}/)?logo(?:_2x)?\.png(?:\?t=\d+)?', plain)
    appid = re.search(r'store\.steampowered\.com/app/(\d+)', plain)
    if appid:
        base = f'https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/{appid[1]}/'
        urls += [base + 'logo_2x.png', base + 'logo.png']
    for url in dict.fromkeys(urls):
        try:
            with http_client.stream('HEAD', url, timeout=5) as resp:
                if resp.status_code == 200:
                    return url
        except httpx.HTTPError:
            continue
    return ''


def _when(text: str, label: str) -> str:
    m = re.search(label + r'\s*(\d+|an?)\s*(minute|hour|day|week|month|year)s?\s*ago', text)
    if not m:
        return ''
    seconds = {'minute': 60, 'hour': 3600, 'day': 86400, 'week': 604800, 'month': 2592000, 'year': 31536000}[m[2]]
    stamp = time.time() - seconds * (int(m[1]) if m[1].isdigit() else 1)
    return time.strftime('%d %b %Y, %H:%M' if seconds < 86400 else '%d %b %Y', time.localtime(stamp))


def _ld_genres(doc: str) -> dict[str, list[str]]:
    """Map game URLs to their full genre list from JSON-LD cards."""
    out: dict[str, list[str]] = {}
    for match in _LD_RE.finditer(doc):
        try:
            data = json.loads(match.group(1).strip())
        except Exception:
            continue
        stack = [data]
        while stack:
            node = stack.pop()
            if isinstance(node, dict):
                kind = node.get('@type')
                if kind == 'VideoGame' or (isinstance(kind, list) and 'VideoGame' in kind):
                    url = str(node.get('url') or '').strip().rstrip('/')
                    raw = node.get('genre')
                    if isinstance(raw, str):
                        genres = [g.strip() for g in raw.split(',') if g.strip()]
                    elif isinstance(raw, list):
                        genres = [str(g).strip() for g in raw if str(g).strip()]
                    else:
                        genres = []
                    if url and genres:
                        out[url] = genres
                for value in node.values():
                    if isinstance(value, (dict, list)):
                        stack.append(value)
            elif isinstance(node, list):
                stack.extend(value for value in node if isinstance(value, (dict, list)))
    return out


def _find(rx: str, text: str, flags: int = 0) -> str:
    m = re.search(rx, text, flags)
    return m.group(1).strip() if m else ''


_DESC_TAGS = {'p', 'br', 'strong', 'b', 'em', 'i', 'u', 'ul', 'ol', 'li', 'h1', 'h2', 'h3', 'h4', 'img', 'a'}


def _absolute(url: str) -> str:
    if url.startswith('//'):
        return 'https:' + url
    return _BASE + url if url.startswith('/') else url


def _description(doc: str) -> tuple[str, str]:
    """Return the store description as (clean HTML, plain text), keeping its layout and images."""
    from bs4 import BeautifulSoup, Comment
    section = BeautifulSoup(doc, 'html.parser').find('section', attrs={'aria-labelledby': 'about-game'})
    body = section.select_one('div.prose') if section else None
    if body is None:
        return '', ''
    lead = section.find('p', recursive=False)
    if lead is not None:
        body.insert(0, lead.extract())
    for node in body.find_all(string=lambda s: isinstance(s, Comment)):
        node.extract()
    for node in body.find_all(['script', 'style', 'iframe', 'svg']):
        node.decompose()
    # Qt cannot play inline video, so show its poster frame instead.
    for video in body.find_all('video'):
        poster = video.get('poster')
        if poster:
            video.name, video.attrs = 'img', {'src': poster}
            video.clear()
        else:
            video.decompose()
    for tag in body.find_all(True):
        if tag.name not in _DESC_TAGS:
            tag.unwrap()
            continue
        attrs = {}
        if tag.name == 'img':
            src = _absolute(tag.get('src') or tag.get('data-src') or '')
            if not src.startswith('http'):
                tag.decompose()
                continue
            attrs['src'] = src
            attrs['style'] = 'max-width:100%'
        elif tag.name == 'a' and str(tag.get('href', '')).startswith('http'):
            attrs['href'] = tag['href']
        tag.attrs = attrs
    html = body.decode_contents().strip()

    plain = BeautifulSoup(html, 'html.parser')
    for br in plain.find_all('br'):
        br.replace_with('\n')
    for li in plain.find_all('li'):
        li.insert(0, '\n• ')
    for block in plain.find_all(['p', 'ul', 'ol', 'h1', 'h2', 'h3', 'h4']):
        block.insert_before('\n\n')
        block.insert_after('\n\n')
    text = re.sub(r'[ \t]+', ' ', plain.get_text())
    text = re.sub(r' *\n *', '\n', text)
    return html, re.sub(r'\n{3,}', '\n\n', text).strip()


def _requirements(doc: str) -> str:
    """Read the Minimum / Recommended table."""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(doc, 'html.parser')
    grid = soup.find('div', style=re.compile(r'grid-template-columns:\s*minmax\(140px'))
    if grid is None:
        return ''
    # A row is a label cell (it has an icon) followed by its values; a value can be missing.
    rows, heads = [], []
    for cell in grid.find_all('div', recursive=False):
        text = cell.get_text(' ', strip=True)
        if cell.find('svg'):
            rows.append((text, []))
        elif rows:
            rows[-1][1].append(text)
        elif text:
            heads.append(text)
    out = []
    for column, head in enumerate(heads):
        lines = [f'• {label}: {values[column]}' for label, values in rows if column < len(values) and values[column]]
        if lines:
            out.append(head + ':\n' + '\n'.join(lines))
    return '\n\n'.join(out)


_DIRECT_SUFFIXES = ('.rar', '.zip', '.7z', '.001', '.tar', '.gz')
_HOST_NAMES = {'filesyard.com': 'FilesYard', 'dropdrive.rip': 'DropDrive',
               'pixeldrain.com': 'PixelDrain', 'fileditchfiles.st': 'Fileditch'}


def _host_name(url: str) -> str:
    host = (urlparse(url).netloc or '').lower().removeprefix('www.')
    for domain, name in _HOST_NAMES.items():
        if host == domain or host.endswith('.' + domain):
            return name
    return host or 'Direct'


def _decode_api_link(href: str) -> str:
    token = href.rstrip('/').rsplit('/', 1)[-1]
    try:
        token += '=' * (-len(token) % 4)
        return base64.urlsafe_b64decode(token).decode('utf-8')
    except Exception:
        return ''


def _download_groups(doc: str) -> list[dict]:
    """Group mirror links by host so a multi-part game downloads as one set."""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(doc, 'html.parser')
    section = soup.find(id='downloads') or soup
    groups: dict[str, dict] = {}
    for anchor in section.find_all('a', href=True):
        href = (anchor.get('href') or '').strip()
        part_url = _decode_api_link(href) if href.startswith('/api/dl/') else href
        low = part_url.lower()
        if not part_url.startswith(('http://', 'https://')):
            continue
        if not (href.startswith('/api/dl/') or low.split('?')[0].endswith(_DIRECT_SUFFIXES)
                or 'pixeldrain.com' in low):
            continue
        label = re.sub(r'\s+', ' ', anchor.get_text(' ', strip=True)) or 'Download'
        host = _host_name(part_url)
        if host == 'DropDrive':
            # DropDrive gates downloads behind a JavaScript ad check.
            continue
        entry = groups.setdefault(host, {'host': host, 'parts': []})
        entry['parts'].append({'url': part_url, 'label': label, 'name': ''})
    out = []
    for entry in groups.values():
        parts = entry['parts']
        # Byte-identical duplicates appear when a mirror is advertised twice.
        seen, unique = set(), []
        for part in parts:
            if part['url'] not in seen:
                seen.add(part['url'])
                unique.append(part)
        if not unique:
            continue
        entry['parts'] = unique
        count = len(unique)
        entry['url'] = unique[0]['url']
        entry['label'] = f"{entry['host']} ({count} parts)" if count > 1 else f"{entry['host']} ({unique[0]['label']})"
        out.append(entry)
    order = {'FilesYard': 0, 'Fileditch': 1, 'PixelDrain': 2, 'DropDrive': 3}
    return sorted(out, key=lambda g: order.get(g['host'], 9))


def _resolve_filesyard(url: str) -> dict:
    """Turn a FilesYard share page into a signed direct download URL."""
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                      '(KHTML, like Gecko) Chrome/131.0 Safari/537.36',
        'Accept': 'text/html,application/xhtml+xml',
    }
    with httpx.Client(headers=headers, follow_redirects=True, timeout=30) as client:
        page = client.get(url)
        page.raise_for_status()
        doc = page.text
        button = re.search(r'<button[^>]*download-button-[^>]*>', doc)
        if button is None:
            raise RuntimeError('FilesYard download button not found')
        attrs = dict(re.findall(r'(data-[a-z-]+)="([^"]*)"', button.group(0)))
        delay = 5.0
        match = re.search(r'window\.countdownSeconds\s*=\s*(\d+(?:\.\d+)?)', doc)
        if match:
            delay = float(match.group(1))
        if delay > 0:
            time.sleep(min(delay, 30) + 0.5)
        payload = {'u_id': attrs.get('data-file-id', ''), 's_id': attrs.get('data-stat-id', ''),
                   'file_link': attrs.get('data-file-link', '')}
        response = client.post(
            'https://filesyard.com/downloading', json=payload,
            headers={'Accept': 'application/json', 'Referer': url, 'Origin': 'https://filesyard.com'})
        try:
            data = response.json()
        except Exception:
            data = {}
        download_url = data.get('download_url') if isinstance(data, dict) else ''
        if not download_url:
            message = data.get('message') if isinstance(data, dict) else ''
            raise RuntimeError(message or f'FilesYard refused the download (HTTP {response.status_code})')
    return {'url': download_url, 'name': attrs.get('data-file-name', '')}


def resolve_download(url: str) -> dict:
    """Resolve a mirror page to a direct file URL plus a suggested file name."""
    host = (urlparse(url).netloc or '').lower()
    if 'filesyard.com' in host:
        return _resolve_filesyard(url)
    if 'pixeldrain.com' in host or host.endswith('pixeldra.in'):
        token = urlparse(url).path.rstrip('/').rsplit('/', 1)[-1]
        if token:
            # Use the unlimited proxy mirror; the official API throttles free IPs.
            return {'url': f'https://cdn.pixeldrain.eu.cc/{token}?download', 'name': ''}
    path = urlparse(url).path
    return {'url': url, 'name': path.rstrip('/').rsplit('/', 1)[-1] if path else ''}


class GameBountySource(RepackSource):
    key = 'gamebounty'
    display_name = 'GameBounty'
    tag_aliases = {
        'roleplaying': 'RPG',
        'pointandclick': 'Point & Click',
        'pointclick': 'Point & Click',
    }

    def __init__(self, ttl_seconds: int = DEFAULT_TTL_SECONDS):
        self._ttl = ttl_seconds

    def _cards(self, doc: str) -> list[RepackEntry]:
        out, seen = [], set()
        ld = _ld_genres(doc)
        parts = doc.split('<a href="/')
        for part in parts[1:]:
            m = _CARD.match('<a href="/' + part[:400])
            if not m or m.group(1) in seen:
                continue
            slug = m.group(1).lstrip('/')
            seen.add(m.group(1))
            chunk = part[:4000]
            img, gen, size = _IMG.search(chunk), _GEN.search(chunk), _SIZE.search(chunk)
            url = f'{_BASE}/{slug}-free-pc-download'
            full = ld.get(url.rstrip('/')) or []
            genres_text = ', '.join(full) if full else (_h.unescape(gen.group(1)) if gen else '')
            out.append(RepackEntry(
                source=self.key, title=_h.unescape(m.group(2)), url=url,
                poster_url=img.group(1) if img else None, slug=slug,
                meta_text=size.group(1) if size else None,
                extra={'size': size.group(1) if size else '', 'genres': genres_text,
                       'genre_list': full}))
        return out

    def _collections(self, doc: str) -> list[RepackEntry]:
        out = []
        for slug, body in _COLL.findall(doc):
            h2, n = _H2.search(body), _COUNT.search(body)
            covers = list(dict.fromkeys(_cover(u) for u in _IMG.findall(body)))[:4]
            out.append(RepackEntry(
                source=self.key, title=_text(h2.group(1)) if h2 else slug, url=f'{_BASE}/collections/{slug}',
                poster_url=covers[0] if covers else None, slug=f'collections/{slug}',
                extra={'collection': slug, 'size': '', 'genres': '', 'covers': covers, 'count': f'{n.group(1)} games' if n else ''}))
        return out

    def _url(self, path: str, page: int, extra: str = '') -> str:
        qs = [extra, f'page={page}']
        return f'{_BASE}{path}?' + '&'.join(q for q in qs if q)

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
        cached = load_details(self.key, '__genre_names_v2__', ttl_seconds=7 * 86400)
        if cached is not None:
            names = [str(g) for g in cached.get('genres') or [] if g]
            if names:
                return names
        names: list[str] = []
        seen: set[str] = set()

        def add(name: str) -> None:
            clean = re.sub(r'\s+', ' ', str(name or '')).strip()
            key = self._tag_key(clean)
            if clean and key and key not in seen and len(clean) < 40 and not re.search(r'\d', clean):
                seen.add(key)
                names.append(clean)

        try:
            doc = _get(_BASE + '/genre/action')
            for _slug, label in re.findall(r'<a[^>]+href="/genre/([^"?#]+)"[^>]*>(.*?)</a>', doc, re.S | re.I):
                label = re.sub(r'<span[^>]*>.*?</span>', '', label, flags=re.S | re.I)
                add(_text(label))
        except Exception as exc:
            logger.info('GameBounty genre navigation unavailable: %s', exc)
        try:
            home = _get(_BASE + '/')
            for genres in _ld_genres(home).values():
                for name in genres:
                    add(name)
        except Exception as exc:
            logger.info('GameBounty homepage genres unavailable: %s', exc)
        for name in _GENRE_FALLBACK:
            add(name)
        if names:
            save_details(self.key, '__genre_names_v2__', {'genres': names})
        return names

    def _list(self, url: str, cache_key: str, page: int, use_cache: bool, parse=None) -> RepackPage:
        cache_key = 'b:' + cache_key
        if use_cache:
            c = load_page(self.key, cache_key, ttl_seconds=self._ttl)
            if c is not None:
                return RepackPage([RepackEntry.from_dict(e) for e in c['entries']], page, c['has_more'])
        doc = _get(url)
        entries, more = (parse or self._cards)(doc), 'rel="next"' in doc
        if entries:
            save_page(self.key, cache_key, [e.to_dict() for e in entries], more)
        return RepackPage(entries, page, more)

    def fetch_page(self, page: int, use_cache: bool = True) -> RepackPage:
        return self._list(self._url('/', page), str(page), page, use_cache)

    def _fetch_genres(self, inc: list[str], exc: list[str], page: int = 1,
                      use_cache: bool = True) -> RepackPage:
        if not inc and not exc:
            return self.fetch_page(page, use_cache=use_cache)
        exc_sorted = sorted(dict.fromkeys(self.canonical_tag_names(exc)), key=str.casefold)
        banned_keys = {g.casefold() for g in exc_sorted}
        inc_canon = [g for g in self.canonical_tag_names(inc) if g.casefold() not in banned_keys]
        inc_sorted = sorted(dict.fromkeys(inc_canon), key=str.casefold)
        if not exc_sorted:
            genres_qs = '&'.join(f'genre={quote(g)}' for g in inc_sorted)
            cache_key = f'list:genre-v3:{genres_qs}:{page}'
            return self._list(self._url('/', page, genres_qs), cache_key, page, use_cache)
        cache_key = 'b:genre-filter-v3:' + '+'.join(inc_sorted) + '-x-' + '+'.join(exc_sorted) + f':{page}'
        if use_cache:
            cached = load_page(self.key, cache_key, ttl_seconds=self._ttl)
            if cached is not None:
                return RepackPage([RepackEntry.from_dict(e) for e in cached.get('entries') or []],
                                  page, bool(cached.get('has_more')))
        needed_inc = {g.casefold() for g in inc_sorted}
        banned = {g.casefold() for g in exc_sorted}
        want = page * _PAGE_SIZE
        matched: list[RepackEntry] = []
        raw_page = 1
        has_more = False
        while len(matched) < want:
            if raw_page > 1 and not has_more:
                break
            if inc_sorted:
                genres_qs = '&'.join(f'genre={quote(g)}' for g in inc_sorted)
                raw = self._list(self._url('/', raw_page, genres_qs),
                                 f'rawgenre-v3:{genres_qs}:{raw_page}', raw_page, use_cache)
            else:
                raw = self.fetch_page(raw_page, use_cache)
            has_more = bool(raw.has_more)
            for entry in raw.entries:
                genre_list = (entry.extra or {}).get('genre_list') or [
                    g.strip() for g in str((entry.extra or {}).get('genres') or '').split(',') if g.strip()
                ]
                gset = {str(g).casefold() for g in genre_list}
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
        return RepackPage(entries, page, more)

    def fetch_list(self, list_key: str, page: int = 1, use_cache: bool = True) -> RepackPage:
        if list_key == 'collections':
            return self._list(self._url('/collections', page), f'list:collections2:{page}', page, use_cache, self._collections)
        if list_key == 'adult':
            return self._list(self._url('/', page, ADULT_QS), f'list:adult:{page}', page, use_cache)
        if list_key.startswith('genre:'):
            inc, exc = self._split_genre_filter(list_key[6:])
            return self._fetch_genres(inc, exc, page, use_cache)
        if list_key.startswith('collection:'):
            slug = list_key[11:]
            return self._list(self._url(f'/collections/{slug}', page), f'list:{list_key}:{page}', page, use_cache)
        return self._list(self._url(_LISTS[list_key], page), f'list:{list_key}:{page}', page, use_cache)

    def search(self, query: str, page: int = 1, use_cache: bool = True) -> RepackPage:
        q = (query or '').strip()
        if not q:
            return RepackPage([], page, False)
        return self._list(self._url('/', page, f'q={quote(q)}'), f'q2:{q.casefold()}:{page}', page, use_cache)

    def random_entry(self, exclude: Optional[str] = None) -> Optional[RepackEntry]:
        doc = _get(self._url('/', 1))
        pages = int(_find(r'Page 1 of (\d+)', _text(doc)) or 1)
        for _ in range(3):
            entries = self.fetch_page(random.randint(1, pages)).entries
            pool = [e for e in entries if e.url != exclude] or entries
            if pool:
                return random.choice(pool)
        return None

    def fetch_latest_repacks(self, use_cache: bool = True) -> list[RepackEntry]:
        entries = self.fetch_page(1, use_cache).entries[:12]

        def stamp(entry):
            key = f'date:{entry.url}'
            cached = load_details(self.key, key, ttl_seconds=self._ttl) if use_cache else None
            if cached is not None:
                entry.extra['date'] = cached['date']
                return
            try:
                value = _when(_text(_get(entry.url)), 'Updated')
                if value:
                    parsed = time.strptime(value, '%d %b %Y, %H:%M' if ':' in value else '%d %b %Y')
                    entry.extra['date'] = time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(time.mktime(parsed)))
                    save_details(self.key, key, {'date': entry.extra['date']})
            except Exception as exc:
                logger.info('GameBounty date unavailable for %s: %s', entry.url, exc)

        with ThreadPoolExecutor(12) as pool:
            list(pool.map(stamp, entries))
        return sorted(entries, key=lambda e: e.extra.get('date') or '', reverse=True)

    def fetch_popular_repacks(self, use_cache: bool = True) -> list[RepackEntry]:
        found, page, more = {}, 1, True
        while more and len(found) < 30 and page <= 5:
            result = self.fetch_list('trending', page, use_cache)
            found.update((e.url, e) for e in result.entries)
            more, page = result.has_more, page + 1
        return list(found.values())[:30]

    def fetch_details(self, entry: RepackEntry, use_cache: bool = True) -> RepackDetails:
        key = f'details:v8:{entry.url}'
        if use_cache:
            c = load_details(self.key, key, ttl_seconds=self._ttl)
            if c is not None:
                return RepackDetails.from_dict(c)
        doc = _get(entry.url)
        t = _text(doc)
        title = _find(r'<h1[^>]*>(.*?)</h1>', doc, re.S)
        title = _text(title).removesuffix(' Free Download') or entry.title
        desc_html, desc = _description(doc)
        desc = desc or _find(rf'About {re.escape(title)} (.+?) (?:From the store page|Screenshots)', t)
        build = _find(r'Version\s*(Build\s*\d+)', t) or _find(r'This release\s*Version\s*(v?\d[\w.]*?)(?=\s*Size)', t)
        size = _find(r'Size \(compressed\) (\d[\d.]*\s?[KMGT]B)', t) or entry.extra.get('size', '')
        genres = [_text(g) for g in dict.fromkeys(re.findall(r'href="/genre/[^"]+"[^>]*>(.*?)</a>', doc, re.S))]
        shots = list(dict.fromkeys(_h.unescape(u) for u in _SHOT.findall(doc)))[:_SCREENSHOT_LIMIT]
        og = _find(r'property="og:image" content="([^"]+)"', doc)
        extra = {
            'current_version': build, 'repack_size': size,
            'developer': unquote(_find(r'/search\?developer=([^"&]+)', doc) or ''), 'publisher': unquote(_find(r'/search\?publisher=([^"&]+)', doc) or ''),
            'posted': _when(t, 'Posted'), 'updated': _when(t, 'Updated'),
            'released': _find(r'Released (\d+ \w+, \d{4})', t), 'genres': ', '.join(genres) or entry.extra.get('genres', ''),
            'rating': _find(r'Reviews and playtime (.+? of [\d,]+)', t),
            'uploader': _find(r'Uploaded by (\S+)', t), 'credits': _find(r'Credits (.+?) (?:Posted|Reviews)', t),
            'screenshot_urls': shots, 'description_html': desc_html,
            'system_requirements': _requirements(doc),
            'logo_url': _logo(doc),
        }
        download_links = _download_groups(doc)
        if download_links:
            extra['download_links'] = download_links
            extra['download_groups'] = True
        details = RepackDetails(source=self.key, url=entry.url, title=title,
                                cover_url=entry.poster_url or og or None, description=desc,
                                size_info=size or None, extra={k: v for k, v in extra.items() if v})
        save_details(self.key, key, details.to_dict())
        return details
