from __future__ import annotations

import re
from typing import Optional

from .layout import PALETTE_ROLES

_ACCENT_ROLES = ("nav_selected_icon", "nav_selected_text", "input_border_focus", "dialog_accent_text",
                 "detail_subtitle")
_RULES = {
    "card_bg": "lift(@page_bg,.035)", "muted": "mix(@primary_text,@page_bg,.4)",
    "accent_text": "@accent", "on_accent": "#ffffff",
    "card_hover": "mix(@card_bg,@primary_text,.06)", "card_border": "alpha(@primary_text,.08)",
    "input_bg": "@card_bg", "input_border": "alpha(@primary_text,.14)",
    "input_border_hover": "alpha(@primary_text,.22)", "input_border_focus": "@accent",
    "btn_bg": "mix(@card_bg,@primary_text,.04)", "btn_border": "@input_border",
    "btn_hover": "mix(@card_bg,@primary_text,.1)", "btn_text": "@primary_text",
    "detail_title": "@primary_text", "detail_subtitle": "@accent", "detail_meta": "@muted",
    "detail_box_bg": "@card_bg", "detail_box_border": "@card_border",
    "state_paused": "@state_queued", "state_cancelled": "@state_queued", "state_completed": "@state_seeding",
    "faint_text": "mix(@muted,@page_bg,.25)", "body_text": "mix(@primary_text,@page_bg,.15)",
    "surface_tint": "alpha(@primary_text,.05)", "surface_tint_strong": "alpha(@primary_text,.09)",
    "surface_border": "alpha(@primary_text,.1)", "hover_tint": "alpha(@primary_text,.06)",
    "inactive_dot": "alpha(@primary_text,.22)", "poster_fallback_bg": "@card_bg",
    "section_card_bg": "mix(@card_bg,@primary_text,.05)", "section_card_border": "@surface_border",
    "scrollbar_handle": "alpha(@primary_text,.47)", "scrollbar_handle_hover": "alpha(@primary_text,.75)",
    "list_bg": "alpha(@page_bg,.5)",
    "nav_bg": "@page_bg", "nav_text": "@primary_text", "nav_icon": "@primary_text",
    "nav_selected_bg": "alpha(@primary_text,.12)", "nav_selected_text": "@accent", "nav_selected_icon": "@accent",
    "nav_hover_bg": "alpha(@primary_text,.07)",
    "dialog_bg": "@page_bg", "dialog_border": "@card_border", "dialog_title_text": "@primary_text",
    "dialog_body_text": "@body_text", "dialog_accent_text": "@accent", "icon_color": "@primary_text",
    "state_queued": "@muted", "state_downloading": "@accent", "state_verifying": "@accent",
    "state_seeding": "@accent", "state_error": "#d13438",
}
_ROLE_SET = frozenset(PALETTE_ROLES)
_RGB_RE = re.compile(r"rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*(?:,\s*([\d.]+)\s*)?\)", re.I)
_FN_RE = re.compile(r"(alpha|mix|lift)\((.*)\)")


def _parse_rgba(text):
    t = text.strip()
    m = _RGB_RE.fullmatch(t)
    if m:
        r, g, b = (max(0, min(255, round(float(m.group(i))))) for i in (1, 2, 3))
        a = 1.0 if m.group(4) is None else float(m.group(4))
        return r, g, b, max(0.0, min(1.0, a / 255 if a > 1 else a))
    if t.startswith("#"):
        h = t[1:]
        if len(h) in (3, 4):
            h = "".join(c * 2 for c in h)
        if len(h) in (6, 8):
            try:
                v = [int(h[i:i + 2], 16) for i in range(0, len(h), 2)]
            except ValueError:
                return None
            return v[0], v[1], v[2], (v[3] / 255 if len(v) == 4 else 1.0)
    return None


def _fmt(c) -> str:
    r, g, b, a = c
    if a >= 0.999:
        return f"#{r:02x}{g:02x}{b:02x}"
    return f"rgba({r}, {g}, {b}, {f'{a:.3f}'.rstrip('0').rstrip('.') or '0'})"


def _lin(v):
    v /= 255
    return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4


def _lum(rgb) -> float:
    return 0.2126 * _lin(rgb[0]) + 0.7152 * _lin(rgb[1]) + 0.0722 * _lin(rgb[2])


def _ratio(a, b) -> float:
    la, lb = _lum(a), _lum(b)
    if la < lb:
        la, lb = lb, la
    return (la + 0.05) / (lb + 0.05)


def _flat(c, under) -> tuple:
    a = c[3] if len(c) > 3 else 1.0
    return tuple(round(c[i] * a + under[i] * (1 - a)) for i in range(3))


def _toward(rgb, pole: int, t: float) -> tuple:
    end = 255 if pole > 0 else 0
    return tuple(round(x + (end - x) * t) for x in rgb[:3])


def _smooth(lo, hi, x) -> float:
    t = max(0.0, min(1.0, (x - lo) / (hi - lo)))
    return t * t * (3 - 2 * t)


def _legible(fg, surfaces, target: float, pole: Optional[int] = None, flip: bool = True,
             floor: float = 0.0) -> tuple:
    rgb, a = tuple(fg[:3]), fg[3]

    def worst(c):
        return min(_ratio(_flat(tuple(c) + (a,), s), s) for s in surfaces)

    if worst(rgb) >= target:
        return fg
    if pole is None:
        pole = 1 if _lum(rgb) >= sum(_lum(s) for s in surfaces) / len(surfaces) else -1

    def search(p, level):
        best = worst(_toward(rgb, p, 1.0))
        if best < level:
            return None
        lo, hi = 0.0, 1.0
        for _ in range(18):
            mid = (lo + hi) / 2
            if worst(_toward(rgb, p, mid)) >= level:
                hi = mid
            else:
                lo = mid
        return _toward(rgb, p, hi) + (a,)

    got = search(pole, target)
    if got is None and floor:
        best = worst(_toward(rgb, pole, 1.0))
        if best >= floor:
            got = search(pole, max(floor, min(target, best * 0.92)))
    if got is None and flip:
        got = search(-pole, target)
    if got is None:
        got = max((_toward(rgb, p, 1.0) for p in ((pole, -pole) if flip else (pole,))), key=worst) + (a,)
    return got


_SURF = ("page_bg", "card_bg", "section_card_bg")
_NAV_SURF = ("page_bg", "nav_hover_bg", "nav_selected_bg")
_LEGIBILITY = (
    ("primary_text", _SURF, 4.5, True, 0), ("body_text", _SURF, 4.5, True, 0), ("detail_title", _SURF, 4.5, True, 0),
    ("muted", _SURF, 4.0, True, 3.5), ("detail_meta", _SURF, 4.0, True, 3.5), ("faint_text", _SURF, 3.0, True, 2.8),
    ("btn_text", ("btn_bg",), 4.5, True, 0), ("nav_text", _NAV_SURF, 4.5, True, 0), ("nav_icon", _NAV_SURF, 3.0, True, 0),
    ("icon_color", _SURF[:2], 3.0, True, 0),
    ("dialog_title_text", ("dialog_bg",), 4.5, True, 0), ("dialog_body_text", ("dialog_bg",), 4.5, True, 0),
    ("accent_text", _SURF, 4.5, False, 3.0), ("detail_subtitle", _SURF + ("detail_box_bg",), 4.0, False, 3.0),
    ("dialog_accent_text", ("dialog_bg",), 4.5, False, 3.0),
    ("nav_selected_text", ("page_bg", "nav_selected_bg"), 3.5, False, 2.8),
    ("nav_selected_icon", ("page_bg", "nav_selected_bg"), 3.0, False, 2.5),
    *((r, _SURF[:2], 2.5, False, 2.0) for r in ("state_queued", "state_downloading", "state_verifying", "state_paused",
                                              "state_seeding", "state_completed", "state_error", "state_cancelled")),
)


def _enforce_legibility(out: dict, src: dict) -> None:
    def parse(role):
        return _parse_rgba(str(out.get(role) or ""))
    page, prim = parse("page_bg"), parse("primary_text")
    if not page or not prim:
        return
    ink_light = _lum(prim) >= _lum(page)
    page_op = _flat(page, (0, 0, 0) if ink_light else (255, 255, 255))
    cache = {"page_bg": page_op}

    def surface(role):
        if role not in cache:
            c = parse(role)
            cache[role] = _flat(c, page_op) if c else None
        return cache[role]

    for role, roles, target, ink, floor in _LEGIBILITY:
        fg = parse(role)
        surfaces = [x for x in map(surface, roles) if x]
        if not fg or not surfaces:
            continue
        new = _legible(fg, surfaces, target, 1 if ink_light else -1, flip=not ink, floor=floor)
        if new != fg:
            out[role] = _fmt(new)
    if "on_accent" not in src:
        acc = parse("accent")
        if acc:
            a = _flat(acc, page_op)
            out["on_accent"] = "#ffffff" if _ratio((255, 255, 255), a) >= _ratio((17, 17, 17), a) else "#111111"


_SURFACE_ROOTS = frozenset({"page_bg", "card_bg", "primary_text"})
_REF_RE = re.compile(r"@(\w+)")


def _rederive_stale(src: dict, touched: set) -> None:
    if touched & {"page_bg", "card_bg"}:
        for role in ("nav_bg", "nav_selected_bg", "nav_hover_bg"):
            v = src.get(role)
            if role not in touched and isinstance(v, str) and _parse_rgba(v) is not None:
                del src[role]
    known = set(touched & _SURFACE_ROOTS)
    if not known:
        return
    grew = True
    while grew:
        grew = False
        for role, rule in _RULES.items():
            if role not in known and any(r in known for r in _REF_RE.findall(rule)):
                known.add(role)
                grew = True
    for role in known - touched - {"list_bg"}:
        v = src.get(role)
        if isinstance(v, str) and _parse_rgba(v) is not None:
            del src[role]


def _apply_fn(name, args, color):
    try:
        if name == "lift":
            c, t = color(args[0]), float(args[1])
            lum = _lum(c[:3])
            f = 1 + 1.2 * max(0.0, 1 - abs(lum - 0.25) / 0.25) + 11 * _smooth(0.25, 0.6, lum)
            return _fmt(_toward(c, 1, min(1.0, t * f)) + (c[3],))
        if name == "alpha":
            r, g, b, a = color(args[0])
            return _fmt((r, g, b, a * float(args[1])))
        c1, c2, t = color(args[0]), color(args[1]), float(args[2])
        rgb = tuple(round(x * (1 - t) + y * t) for x, y in zip(c1[:3], c2[:3], strict=True))
        return _fmt(rgb + (c1[3] * (1 - t) + c2[3] * t,))
    except (TypeError, ValueError, IndexError):
        return None


_TEXT_TIERS = (("body_text", 0.95), ("muted", 0.84), ("detail_meta", 0.84), ("faint_text", 0.70),
               ("dialog_body_text", 0.92))
_BACKDROP_ACCENT_ROLES = ("accent_text", "detail_subtitle")


def _apply_text_tiers(pal: dict) -> None:
    for role, alpha in _TEXT_TIERS:
        source = "dialog_title_text" if role.startswith("dialog_") else "primary_text"
        ink = _parse_rgba(str(pal.get(source) or ""))
        page = _parse_rgba(str(pal.get("dialog_bg" if role.startswith("dialog_") else "page_bg") or ""))
        if ink and page:
            under = _flat(page, (0, 0, 0) if _lum(ink[:3]) >= _lum(page[:3]) else (255, 255, 255))
            pal[role] = _fmt(_flat(ink[:3] + (ink[3] * alpha,), under) + (1.0,))


def _brighten_for_backdrop(pal: dict, amount: float = 0.4) -> None:
    ink = _parse_rgba(str(pal.get("primary_text") or ""))
    if not ink:
        return
    for role in _BACKDROP_ACCENT_ROLES:
        color = _parse_rgba(str(pal.get(role) or ""))
        if color:
            rgb = tuple(round(c * (1 - amount) + i * amount) for c, i in zip(color[:3], ink[:3], strict=True))
            pal[role] = _fmt(rgb + (color[3],))


def resolve_palette(src: dict, errors: Optional[list] = None) -> dict:
    expr = {**_RULES, **src}
    out: dict = {}
    busy: set = set()

    def note(msg):
        if errors is not None:
            errors.append(msg)

    def color(arg):
        arg = arg.strip()
        return _parse_rgba(val(arg[1:]) if arg.startswith("@") else arg)

    def val(role):
        if role in out:
            return out[role]
        raw = expr.get(role)
        if raw is None or role in busy:
            note(f"{role}: {'circular reference' if raw is not None else 'undefined role'}")
            out[role] = "#ff00ff"
            return "#ff00ff"
        busy.add(role)
        text = str(raw).strip()
        if text.startswith("@"):
            res = val(text[1:])
        else:
            m = _FN_RE.fullmatch(text)
            res = _apply_fn(m.group(1), [a.strip() for a in m.group(2).split(",")], color) if m else None
            if res is None:
                parsed = _parse_rgba(text)
                if parsed:
                    res = _fmt(parsed)
                else:
                    res = text
                    if m:
                        note(f"{role}: cannot evaluate '{text}'")
        busy.discard(role)
        out[role] = res
        return res

    pg, pt = color("@page_bg"), color("@primary_text")
    if pg and pt:
        under = (0, 0, 0) if pg[3] >= 0.999 or _lum(pg[:3]) < 0.5 else (255, 255, 255)
        page_op = _flat(pg, under)
        if _ratio(_flat(pt, page_op), page_op) < 2.0:
            expr["primary_text"] = "#f4f4f5" if _ratio((244, 244, 245), page_op) >= _ratio((17, 19, 24), page_op) else "#111318"
            out.clear()
    res = {r: val(r) for r in PALETTE_ROLES}
    _enforce_legibility(res, src)
    _apply_text_tiers(res)
    return res
