import datetime
import logging
import random
import re
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
import requests
from src.core.net import ensure_requests_guard as _ensure_requests_guard
_ensure_requests_guard()
from src.core.config import network
from src.core.cache import cache
from src.core import worker

_TTL_SHORT = 3600
_TTL_LONG = 21600
_TTL_DETAIL = 86400
_MEM_MAX = 128
logger = logging.getLogger(__name__)

try:
    from src.core.net import guarded_requests as _guarded_requests
    _session = _guarded_requests(8)
except Exception:
    _session = requests.Session()
_session.trust_env = False


def _key(path: str, params: dict | None) -> str:
    if not params:
        return path
    return path + "?" + "&".join(f"{k}={params[k]}" for k in sorted(params))


def _tbhb_fallback(path: str, params: dict | None) -> dict | None:
    try:
        from src.core.tbhb import api as tbhb
    except Exception:
        return None
    p = (path or "").strip("/")
    parts = p.split("/")
    params = params or {}
    page = params.get("page", 1)
    if p.startswith("trending/") and len(parts) >= 2:
        return tbhb.trending_media("tv" if parts[1] == "tv" else "movie")
    if p in ("search/movie", "search/tv"):
        return tbhb.tmdb_search(parts[1], str(params.get("query") or ""), page)
    lists = {
        "movie/popular": ("movie_list", "popular"),
        "movie/top_rated": ("movie_list", "top_rated"),
        "movie/now_playing": ("movie_list", "now_playing"),
        "tv/popular": ("tv_list", "popular"),
        "tv/top_rated": ("tv_list", "top_rated"),
        "tv/on_the_air": ("tv_list", "on_the_air"),
    }
    if p in lists:
        method, name = lists[p]
        return getattr(tbhb, method)(name, page)
    if len(parts) == 2 and parts[0] in ("movie", "tv"):
        return tbhb.movie_details(parts[1]) if parts[0] == "movie" else tbhb.tv_details(parts[1])
    if len(parts) == 4 and parts[0] == "tv" and parts[2] == "season":
        return tbhb.tv_season(parts[1], parts[3])
    if len(parts) == 3 and parts[0] in ("movie", "tv") and parts[1].isdigit():
        if parts[2] == "credits":
            data = tbhb.movie_details(parts[1]) if parts[0] == "movie" else tbhb.tv_details(parts[1])
            return data.get("credits") if isinstance(data.get("credits"), dict) else {"cast": [], "crew": []}
        if parts[2] == "external_ids":
            data = tbhb.movie_details(parts[1]) if parts[0] == "movie" else tbhb.tv_details(parts[1])
            return {"id": data.get("id", parts[1]), "imdb_id": data.get("imdb_id")}
    return None


_mem: "OrderedDict[str, tuple[float, dict]]" = OrderedDict()
_inflight: dict[str, threading.Event] = {}
_lock = threading.Lock()


def _get(path: str, params: dict | None = None, ttl: int = _TTL_SHORT, use_cache: bool = True) -> dict:
    key = _key(path, params)
    while True:
        with _lock:
            hit = _mem.get(key)
            if use_cache and hit is not None and time.time() - hit[0] < ttl:
                _mem.move_to_end(key)
                return hit[1]
            event = _inflight.get(key)
            if event is None:
                _inflight[key] = event = threading.Event()
                leader = True
            else:
                leader = False
        if leader:
            break
        event.wait(20)
        with _lock:
            hit = _mem.get(key)
            if hit is not None and time.time() - hit[0] < ttl:
                return hit[1]
            if key not in _inflight:
                _inflight[key] = event = threading.Event()
                break
    try:
        data = _load(key, path, params, ttl, use_cache)
        with _lock:
            _mem[key] = (time.time(), data)
            while len(_mem) > _MEM_MAX:
                _mem.popitem(last=False)
        return data
    finally:
        with _lock:
            _inflight.pop(key, None)
        event.set()


def _load(key: str, path: str, params: dict | None, ttl: int, use_cache: bool) -> dict:
    if use_cache:
        cached = cache.load("tmdb", key, ttl_seconds=ttl)
        if cached is not None:
            return cached
    try:
        resp = _session.get(f"{network.tmdb_proxy_base}{path}", params=params, timeout=15)
        resp.raise_for_status()
        data = resp.json()
    except requests.RequestException as exc:
        fallback = _tbhb_fallback(path, params)
        if fallback is None:
            raise
        logger.warning("TMDB proxy failed (%s); using TBHB metadata for %s", exc, path)
        data = fallback
    cache.save("tmdb", key, data)
    return data


def image_url(path: str | None, size: str = "w342") -> str | None:
    if not path:
        return None
    return f"{network.tmdb_image_base}/{size}{path}"


def trending(media_type: str = "all", time_window: str = "day", page: int = 1, use_cache: bool = True) -> dict:
    return _get(f"/trending/{media_type}/{time_window}", {"page": page}, _TTL_SHORT, use_cache)


def popular(media_type: str = "movie", page: int = 1, use_cache: bool = True) -> dict:
    return _get(f"/{media_type}/popular", {"page": page}, _TTL_LONG, use_cache)


def top_rated(media_type: str = "movie", page: int = 1, use_cache: bool = True) -> dict:
    return _get(f"/{media_type}/top_rated", {"page": page}, _TTL_LONG, use_cache)


def now_playing(page: int = 1, use_cache: bool = True) -> dict:
    return _get("/movie/now_playing", {"page": page}, _TTL_SHORT, use_cache)


def on_the_air(page: int = 1, use_cache: bool = True) -> dict:
    return _get("/tv/on_the_air", {"page": page}, _TTL_SHORT, use_cache)


def search(media_type: str, query: str, page: int = 1, use_cache: bool = True) -> dict:
    return _get(f"/search/{media_type}", {"query": query, "page": page}, _TTL_SHORT, use_cache)


def details(media_type: str, tmdb_id: int, use_cache: bool = True) -> dict:
    return _get(f"/{media_type}/{tmdb_id}", None, _TTL_LONG, use_cache)


def credits(media_type: str, tmdb_id: int, use_cache: bool = True) -> dict:
    return _get(f"/{media_type}/{tmdb_id}/credits", None, _TTL_LONG, use_cache)


def external_ids(media_type: str, tmdb_id: int, use_cache: bool = True) -> dict:
    return _get(f"/{media_type}/{tmdb_id}/external_ids", None, _TTL_LONG, use_cache)


_MOVIE_FULL = {"append_to_response": "credits,external_ids,images,recommendations,videos",
               "include_image_language": "en,null", "include_video_language": "en,null"}


def movie_full(tmdb_id: int, use_cache: bool = True) -> dict:
    return _get(f"/movie/{tmdb_id}", _MOVIE_FULL, _TTL_DETAIL, use_cache)


_TV_IMAGES = {"append_to_response": "images", "include_image_language": "en,null"}


def tv_images(tmdb_id: int, use_cache: bool = True) -> dict:
    data = _get(f"/tv/{tmdb_id}", _TV_IMAGES, _TTL_DETAIL, use_cache)
    return data.get("images") or {}


_prefetched: set[int] = set()


def prefetch_movies(ids, limit: int = 6) -> None:
    for tmdb_id in list(ids)[:limit]:
        if not isinstance(tmdb_id, int) or tmdb_id in _prefetched:
            continue
        _prefetched.add(tmdb_id)
        worker.submit(movie_full, args=(tmdb_id,), priority=worker.Priority.LOW)


def collection(collection_id: int, use_cache: bool = True) -> dict:
    return _get(f"/collection/{collection_id}", None, _TTL_DETAIL, use_cache)


def season(tv_id: int, season_number: int, use_cache: bool = True) -> dict:
    return _get(f"/tv/{tv_id}/season/{season_number}", None, _TTL_LONG, use_cache)


_rng = random.SystemRandom()
_RANDOM_MIN_VOTES = 3
_RANDOM_BATCH = 8
_RANDOM_ROUNDS = 5
_FALLBACK_MAX_ID = {"movie": 1_500_000, "tv": 320_000}
_max_ids: dict[str, tuple[float, int]] = {}


def _latest_id(media_type: str) -> int:
    with _lock:
        hit = _max_ids.get(media_type)
        if hit is not None and time.time() - hit[0] < _TTL_LONG:
            return hit[1]
    try:
        resp = _session.get(f"{network.tmdb_proxy_base}/{media_type}/latest", timeout=10)
        resp.raise_for_status()
        value = int(resp.json().get("id"))
    except (requests.RequestException, ValueError, TypeError, AttributeError):
        logger.warning("TMDB latest id lookup failed for %s", media_type)
        return _FALLBACK_MAX_ID[media_type]
    if value < 1:
        return _FALLBACK_MAX_ID[media_type]
    with _lock:
        _max_ids[media_type] = (time.time(), value)
    return value


def _probe(media_type: str, tmdb_id: int) -> dict | None:
    try:
        resp = _session.get(f"{network.tmdb_proxy_base}/{media_type}/{tmdb_id}", timeout=8)
        if resp.status_code != 200:
            return None
        data = resp.json()
    except (requests.RequestException, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _presentable(data: dict, today: str) -> bool:
    if data.get("adult") or not data.get("poster_path") or not (data.get("overview") or "").strip():
        return False
    date = data.get("release_date") or data.get("first_air_date") or ""
    return bool(date) and date <= today


def _remote_random(media_type: str, exclude: int | None) -> dict | None:
    try:
        resp = _session.get(f"{network.tmdb_proxy_base}/random/{media_type}",
                            params={"exclude": exclude} if exclude else None, timeout=25)
        if resp.status_code != 200:
            return None
        data = resp.json()
    except (requests.RequestException, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("id") else None


def random_title(media_type: str, exclude: int | None = None) -> dict:
    remote = _remote_random(media_type, exclude)
    if remote:
        return remote
    top = _latest_id(media_type)
    today = datetime.date.today().isoformat()
    tried: set[int] = set()
    fallback = None
    with ThreadPoolExecutor(max_workers=_RANDOM_BATCH) as pool:
        for _ in range(1):
            ids = []
            while len(ids) < _RANDOM_BATCH:
                tmdb_id = _rng.randint(1, top)
                if tmdb_id not in tried and tmdb_id != exclude:
                    tried.add(tmdb_id)
                    ids.append(tmdb_id)
            for data in pool.map(lambda i: _probe(media_type, i), ids):
                if not data or not _presentable(data, today):
                    continue
                if (data.get("vote_count") or 0) >= _RANDOM_MIN_VOTES:
                    return data
                if fallback is None:
                    fallback = data
    return fallback or {}


_GENRE_ALIASES = {"scifi": "sciencefiction", "sci": "sciencefiction", "romcom": "romance"}


def _norm_genre(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(text).lower())


def genres(media_type: str, use_cache: bool = True) -> list:
    return _get(f"/genre/{media_type}/list", None, _TTL_DETAIL, use_cache).get("genres") or []


def resolve_genres(media_type: str, names) -> dict:
    pool = genres(media_type)
    by_norm = {_norm_genre(g.get("name", "")): g for g in pool}
    ids, tags, missing, seen = [], [], [], set()
    for name in names:
        key = _norm_genre(name)
        found = by_norm.get(key) or by_norm.get(_GENRE_ALIASES.get(key, ""))
        if found is None and key:
            for cand in pool:
                if key in (_norm_genre(p) for p in re.split(r"[&,]", cand.get("name", ""))):
                    found = cand
                    break
        if found is None:
            missing.append(name)
        elif found["id"] not in seen:
            seen.add(found["id"])
            ids.append(found["id"])
            tags.append(found["name"])
    return {"tags": tags, "ids": ids, "missing": missing,
            "pool": [g.get("name", "") for g in pool]}


def discover(media_type: str, genre_ids, page: int = 1, use_cache: bool = True) -> dict:
    today = datetime.date.today().isoformat()
    date_key = "primary_release_date.lte" if media_type == "movie" else "first_air_date.lte"
    params = {"with_genres": ",".join(str(i) for i in genre_ids), "sort_by": "popularity.desc",
              "include_adult": "false", date_key: today, "page": page}
    return _get(f"/discover/{media_type}", params, _TTL_SHORT, use_cache)


_TTL_SKIP = 7 * 86400
_TTL_SKIP_MISS = 6 * 3600


def _skip_fetch(url: str, params: dict) -> dict | None:
    try:
        resp = _session.get(url, params=params, timeout=8)
    except requests.RequestException as exc:
        logger.warning("Skip lookup failed (%s): %s", url, exc)
        return None
    if resp.status_code == 404:
        return {}
    if resp.status_code != 200:
        logger.warning("Skip lookup %s returned HTTP %s", url, resp.status_code)
        return None
    try:
        data = resp.json()
    except ValueError:
        return None
    return data if isinstance(data, dict) else {}


def _seg(start, end) -> list | None:
    try:
        s = max(0, int(start or 0))
        e = None if end is None else int(end)
    except (TypeError, ValueError):
        return None
    return [s, e] if e is None or e > s else None


def _theintrodb(tmdb_id: int, season, episode) -> dict | None:
    params: dict = {"tmdb_id": tmdb_id}
    if season is not None:
        params.update(season=season, episode=episode)
    data = _skip_fetch("https://api.theintrodb.org/v2/media", params)
    if data is None:
        return None
    out = {"intro": [], "credits": []}
    for kind in ("intro", "credits"):
        for item in data.get(kind) or []:
            seg = _seg(item.get("start_ms"), item.get("end_ms")) if isinstance(item, dict) else None
            if seg and (kind == "credits" or seg[1] is not None):
                out[kind].append(seg)
    return out


def _skipdb(imdb_id: str, season, episode) -> dict | None:
    params: dict = {"imdb_id": imdb_id}
    if season is None:
        params["is_movie"] = "true"
    else:
        params.update(season=season, episode=episode)
    data = _skip_fetch("https://api.introdb.app/segments", params)
    if data is None:
        return None
    out = {"intro": [], "credits": []}
    for kind, name in (("intro", "intro"), ("credits", "outro")):
        item = data.get(name)
        seg = _seg(item.get("start_ms"), item.get("end_ms")) if isinstance(item, dict) else None
        if seg and (kind == "credits" or seg[1] is not None):
            out[kind].append(seg)
    return out


def skip_segments(media_type: str, tmdb_id: int, imdb_id: str | None = None, season: int | None = None,
                  episode: int | None = None, use_cache: bool = True) -> dict:
    if media_type != "tv":
        season = episode = None
    key = f"{media_type}:{tmdb_id}:{season}:{episode}"
    if use_cache:
        hit = cache.load("skip", key, ttl_seconds=_TTL_SKIP)
        if isinstance(hit, dict) and (hit.get("intro") or hit.get("credits")
                                      or time.time() - hit.get("at", 0) < _TTL_SKIP_MISS):
            return hit
    result = {"intro": [], "credits": []}
    failed = False
    sources = [lambda: _theintrodb(tmdb_id, season, episode)]
    if imdb_id:
        sources.append(lambda: _skipdb(imdb_id, season, episode))
    for fetch in sources:
        if result["intro"] and result["credits"]:
            break
        found = fetch()
        if found is None:
            failed = True
            continue
        for kind in ("intro", "credits"):
            if not result[kind]:
                result[kind] = found[kind]
    result["at"] = time.time()
    logger.info("Skip segments %s: intro=%s credits=%s", key, result["intro"], result["credits"])
    if not failed or result["intro"] or result["credits"]:
        cache.save("skip", key, result)
    return result


def anime_skip_segments(anilist_id, number, fallback: dict | None = None) -> dict:
    key = str(anilist_id)
    info = cache.load("skip_map", key, ttl_seconds=_TTL_SKIP)
    if not isinstance(info, dict):
        info = {}
        try:
            resp = _session.get("https://api.ani.zip/mappings", params={"anilist_id": anilist_id}, timeout=8)
            data = resp.json() if resp.status_code == 200 else {}
            mp = data.get("mappings") or {}
            info = {"tmdb": mp.get("themoviedb_id"), "imdb": mp.get("imdb_id"), "type": mp.get("type"),
                    "eps": {k: [v.get("seasonNumber"), v.get("episodeNumber")]
                            for k, v in (data.get("episodes") or {}).items() if isinstance(v, dict)}}
            if info["tmdb"] or info["imdb"]:
                cache.save("skip_map", key, info)
        except (requests.RequestException, ValueError, AttributeError):
            logger.warning("ani.zip mapping lookup failed for %s", anilist_id)
    fb = fallback or {}
    tid = info.get("tmdb") or fb.get("themoviedbId")
    tid = tid[0] if isinstance(tid, (list, tuple)) and tid else tid
    imdb = info.get("imdb") or fb.get("imdbId")
    try:
        tid = int(tid)
    except (TypeError, ValueError):
        logger.info("No TMDB id for anime %s; skip data unavailable", anilist_id)
        return {}
    movie = str(info.get("type") or fb.get("format") or fb.get("type") or "").upper() == "MOVIE"
    season, ep = fb.get("tmdbSeason") or fb.get("defaultTvdbSeason") or 1, number
    pair = (info.get("eps") or {}).get(str(number)) or []
    if len(pair) == 2 and all(isinstance(x, int) and x > 0 for x in pair):
        season, ep = pair
    try:
        season = int(season)
    except (TypeError, ValueError):
        season = 1
    return skip_segments("movie" if movie else "tv", tid, imdb or None, season, ep)


def anime_banner(anilist_id) -> str:
    key = str(anilist_id)
    hit = cache.load("anime_banner", key, ttl_seconds=_TTL_SKIP)
    if isinstance(hit, dict):
        return hit.get("url") or ""
    url = ""
    try:
        resp = _session.get("https://api.ani.zip/mappings", params={"anilist_id": anilist_id}, timeout=8)
        if resp.status_code != 200:
            return ""
        images = resp.json().get("images") or []
        if isinstance(images, dict):
            images = [{"coverType": k, "url": v} for k, v in images.items()]
        for kind in ("fanart", "banner"):
            url = next((i.get("url") for i in images if isinstance(i, dict) and str(i.get("coverType")).lower() == kind and i.get("url")), "")
            if url:
                break
    except (requests.RequestException, ValueError, AttributeError):
        return ""
    cache.save("anime_banner", key, {"url": url})
    return url


def _async(fn):
    def wrapper(*args, on_done=None, on_error=None, **kwargs):
        return worker.submit(fn, args=args, kwargs=kwargs, on_done=on_done, on_error=on_error)
    return wrapper


trending_async = _async(trending)
popular_async = _async(popular)
top_rated_async = _async(top_rated)
now_playing_async = _async(now_playing)
on_the_air_async = _async(on_the_air)
search_async = _async(search)
details_async = _async(details)
credits_async = _async(credits)
external_ids_async = _async(external_ids)
tv_images_async = _async(tv_images)
season_async = _async(season)
random_title_async = _async(random_title)
resolve_genres_async = _async(resolve_genres)
discover_async = _async(discover)


def movie_full_async(tmdb_id, on_done=None, on_error=None):
    return worker.submit(movie_full, args=(tmdb_id,), on_done=on_done, on_error=on_error, priority=worker.Priority.HIGH)


collection_async = _async(collection)
skip_segments_async = _async(skip_segments)
anime_banner_async = _async(anime_banner)
