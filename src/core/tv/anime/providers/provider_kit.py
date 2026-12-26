from __future__ import annotations

from typing import Any, Optional

from ..anime_backend import (
    SHOW_IDENTITY_TTL, build_titles, episode_meta, expected_count, find_top_slugs,
    get_entry as get, get_media, get_prequel_offset, is_fresh, select_series,
    set_entry as cache_set,
)


def provider_episode(ep_num: Any, series: dict) -> int:
    number = int(ep_num)
    return number + series["offset"] if series["mode"] == "offset" else number


def watch_payload(anilist_id: Any, ep_num: Any, audio: str, provider_episode_num: int, streams: list[dict], **extra) -> dict:
    payload = {
        "anilistId": int(anilist_id),
        "episode": int(ep_num),
        "providerEpisode": provider_episode_num,
        "audio": audio,
        "streams": streams,
    }
    payload.update(extra)
    return payload


async def resolve_series(
    anilist_id: Any,
    ctx: Optional[dict],
    *,
    provider: str,
    label: str,
    search,
    scrape_series,
    adjust=None,
    score_min=None,
) -> dict:
    ctx = ctx or {}
    cache_key = f"np:{provider}:{anilist_id}"
    cached = get(cache_key)
    if is_fresh(cached):
        return cached["data"]

    media = ctx.get("media") or await get_media(anilist_id)
    titles = build_titles(media, ctx.get("anizip"))
    candidates = await search(titles)
    if adjust is not None:
        candidates = await adjust(candidates, media)
    expected = expected_count(media, ctx.get("anizip"), ctx.get("jikanEps"))
    try:
        offset = await get_prequel_offset(anilist_id)
    except Exception:
        offset = 0

    kwargs = {}
    if score_min is not None:
        kwargs["min_score"] = score_min(media, expected) if callable(score_min) else score_min
    selected = await select_series(
        candidates, scrape_series, expected, (media or {}).get("status"), offset, **kwargs
    )
    if not selected:
        raise RuntimeError(f"{label} match not found for AniList {anilist_id}")

    data = {"slug": selected["slug"], "title": selected["title"], "mode": selected["mode"], "offset": offset, "score": selected["score"]}
    cache_set(cache_key, data, SHOW_IDENTITY_TTL)
    return data


def _episode_base(number: int, src: dict, ctx: dict) -> dict:
    meta = episode_meta(number, ctx)
    return {
        "number": number,
        "title": meta["title"] or src.get("title") or f"Episode {number}",
        "duration": meta["duration"],
        "filler": meta["filler"],
        "uncensored": meta["uncensored"],
        "description": meta["description"],
        "image": meta["image"],
        "airDate": meta["airDate"],
        "sourceNumber": src["number"],
    }


def build_episode_lists(anilist_id: Any, series: dict, provider_episodes: list[dict], ctx: dict, provider: str) -> dict:
    sub, dub = [], []
    for src in provider_episodes:
        number = src["number"] - series["offset"] if series["mode"] == "offset" else src["number"]
        if number < 1:
            continue
        base = _episode_base(number, src, ctx)
        if src["hasSub"]:
            sub.append({"id": f"watch/{provider}/{anilist_id}/sub/{provider}-{number}", **base, "audio": "sub"})
        if src["hasDub"]:
            dub.append({"id": f"watch/{provider}/{anilist_id}/dub/{provider}-{number}", **base, "audio": "dub"})
    return {"sub": sub, "dub": dub}


def build_episode_lists_all(anilist_id: Any, provider_episodes: list[dict], ctx: dict, provider: str) -> dict:
    sub, dub = [], []
    for src in provider_episodes:
        number = src["number"]
        meta = episode_meta(number, ctx)
        base = {
            "number": number,
            "title": meta["title"] or src.get("title") or f"Episode {number}",
            "duration": meta["duration"],
            "filler": meta["filler"],
            "uncensored": meta["uncensored"],
            "description": meta["description"],
            "image": meta["image"],
            "airDate": meta["airDate"],
        }
        sub.append({"id": f"watch/{provider}/{anilist_id}/sub/{provider}-{number}", **base, "audio": "sub"})
        dub.append({"id": f"watch/{provider}/{anilist_id}/dub/{provider}-{number}", **base, "audio": "dub"})
    return {"sub": sub, "dub": dub}


async def episodes_payload(anilist_id: Any, ctx: Optional[dict], *, provider: str, resolve, scrape_series) -> dict:
    ctx = ctx or {}
    media = ctx.get("media") or await get_media(anilist_id)
    local_ctx = {**ctx, "media": media}
    series = await resolve(anilist_id, local_ctx)
    episodes = await scrape_series(series["slug"])
    return {
        "meta": {
            "id": series["slug"],
            "title": series["title"],
            "source": provider,
            "matchScore": round(series["score"], 3),
            "numbering": series["mode"],
            "episodeOffset": series["offset"] if series["mode"] == "offset" else 0,
        },
        "episodes": build_episode_lists(anilist_id, series, episodes, local_ctx, provider),
    }
