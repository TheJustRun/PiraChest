from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field, replace
from typing import Optional
from src.core.config import BUILD, VERSION

from .palettes import _ACCENT_ROLES, resolve_palette

_BUILTIN_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "gui", "stuff", "themes")


def _read_builtins() -> dict:
    found = {}
    with os.scandir(_BUILTIN_DIR) as entries:
        for entry in entries:
            if not entry.is_dir():
                continue
            try:
                with open(os.path.join(entry.path, "theme.json"), "r", encoding="utf-8") as f:
                    data = json.load(f)
                found[data["id"]] = (entry.path, data)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                logging.getLogger(__name__).warning("built-in theme '%s' skipped: %s", entry.name, exc)
    return found


_BUILTINS = _read_builtins()


_BACKDROPS = ("none", "acrylic", "blur")
_CORNERS = ("default", "square", "round", "small")


def _clamp_int(value, low: int, high: int, default: int = 0) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    if number <= 0:
        return default
    return max(low, min(high, number))


def _opt_str(value) -> Optional[str]:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _num(value, default):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else default


def _pair(value, default: tuple) -> tuple:
    if isinstance(value, (list, tuple)) and len(value) == 2 and all(_num(v, None) is not None for v in value):
        return int(value[0]), int(value[1])
    return default


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _deep_merge(base: dict, extra: dict) -> dict:
    out = dict(base)
    for key, value in extra.items():
        out[key] = _deep_merge(out[key], value) if isinstance(value, dict) and isinstance(out.get(key), dict) else value
    return out


def _layers(value) -> tuple:
    return tuple(v for v in value if isinstance(v, dict)) if isinstance(value, (list, tuple)) else ()


_TITLEBAR_DEFAULTS: dict = {
    "mode": "overlay",
    "height": 48,
    "icon": 20,
    "title": {"size": 14, "bold": True, "color": "@nav_text", "padding": 4},
    "chips": {
        "height": 22, "radius": 11, "padding": 10, "spacing": 5, "gap": 8, "icon": 13, "size": 12,
        "inherit_buttons": False,


        "style": {
            "normal": {"text": "@nav_text", "fill": "@surface_tint_strong"},
            "hover": {"fill": "@surface_border"},
            "pressed": {"fill": "@surface_border"},
        },
    },
    "nav": {
        "radius": 5,
        "text": "@nav_text", "selected_text": "@nav_selected_text",
        "icon": "@nav_icon", "selected_icon": "@nav_selected_icon",
        "indicator": "@nav_selected_icon", "separator": "@surface_border",
        "hover": {"fill": "@nav_hover_bg"},
        "selected": {"fill": "@nav_selected_bg"},

        "text_glow": {},
    },


    "chrome": "linked",
    "sidebar": {},
    "buttons": {
        "width": 46, "height": 32, "spacing": 0, "bleed": 0,
        "glyphs": {
            "min": [{"shape": "rect", "x": -5, "y": 0, "w": 10, "h": 1}],
            "max": [{"shape": "ring", "x": -5, "y": -5, "w": 10, "h": 10, "t": 1}],
            "restore": [
                {"shape": "ring", "x": -3, "y": -5, "w": 8, "h": 8, "t": 1, "clip_out": [-5, -3, 8, 8]},
                {"shape": "ring", "x": -5, "y": -3, "w": 8, "h": 8, "t": 1},
            ],
            "close": [
                {"shape": "line", "points": [[-5, -5], [5, 5]], "width": 1},
                {"shape": "line", "points": [[5, -5], [-5, 5]], "width": 1},
            ],
        },
        "style": {
            "normal": {"glyph": "@nav_text"},
            "hover": {"fill": "@surface_tint_strong"},
            "pressed": {"fill": "@surface_border"},
        },
        "kinds": {"close": {"style": {
            "hover": {"fill": "#E81123", "glyph": "#FFFFFF"},
            "pressed": {"fill": "#F1707A", "glyph": "#FFFFFF"},
        }}},
    },
}


@dataclass(frozen=True)
class TitleBarSpec:
    mode: str = "overlay"
    height: int = 48
    height_maximized: int = 0
    frame: int = 0
    frame_maximized: int = 0
    inset_left: int = 46
    padding: tuple = (0, 0)
    padding_maximized: tuple = (0, 0)
    icon: int = 20
    corner: Optional[str] = None
    dark: Optional[bool] = None
    backdrop_tint: Optional[str] = None
    force_fallback: bool = False
    title: dict = field(default_factory=dict)
    buttons: dict = field(default_factory=dict)
    chips: dict = field(default_factory=dict)
    nav: dict = field(default_factory=dict)
    hole: str = "client"
    nav_background: Optional[str] = None
    chrome: str = "linked"
    sidebar: dict = field(default_factory=dict)
    layers: tuple = ()
    fallback: tuple = ()

    @classmethod
    def from_dict(cls, data) -> Optional["TitleBarSpec"]:
        if not isinstance(data, dict):
            return None
        d = _deep_merge(_TITLEBAR_DEFAULTS, data)
        framed = str(d.get("mode")).strip().lower() == "frame"
        corner = (_opt_str(d.get("corner")) or "").lower()
        padding = _pair(d.get("padding"), (0, 0))
        chrome = str(d.get("chrome") or "linked").strip().lower()
        if chrome not in ("linked", "split"):
            chrome = "linked"
        return cls(
            mode="frame" if framed else "overlay",
            height=_clamp_int(d.get("height"), 16, 96, 48),
            height_maximized=_clamp_int(d.get("height_maximized"), 16, 96),
            frame=_clamp_int(d.get("frame"), 1, 24) if framed else 0,
            frame_maximized=_clamp_int(d.get("frame_maximized"), 1, 24) if framed else 0,
            inset_left=int(_num(d.get("inset_left"), 0 if framed else 46)),
            padding=padding,
            padding_maximized=_pair(d.get("padding_maximized"), padding),
            icon=_clamp_int(d.get("icon"), 8, 48, 20),
            corner=corner if corner in _CORNERS else None,
            dark=d["dark"] if isinstance(d.get("dark"), bool) else None,
            backdrop_tint=_opt_str(d.get("backdrop_tint")),
            force_fallback=bool(d.get("force_fallback", False)),
            title=_dict(d.get("title")),
            buttons=_dict(d.get("buttons")),
            chips=_dict(d.get("chips")),
            nav=_dict(d.get("nav")),
            hole="content" if d.get("hole") == "content" else "client",
            nav_background=_opt_str(d.get("nav_background")),
            chrome=chrome,
            sidebar=_dict(d.get("sidebar")),
            layers=_layers(d.get("layers")),
            fallback=_layers(d.get("fallback")),
        )


APP_VERSION = f"{VERSION}-{BUILD}" if BUILD else VERSION
APP_SERIES = ".".join(VERSION.split(".")[:2]) + ".x"
_MAX_BUILD = 999999

_DEFAULT_TITLEBAR = TitleBarSpec.from_dict({})


def _parse_backdrop(data: dict) -> Optional[str]:
    value = data.get("backdrop")
    if isinstance(value, str) and value.strip().lower() in _BACKDROPS:
        return value.strip().lower()
    return None


_BASE = {True: _BUILTINS["dark"][1]["palette"], False: _BUILTINS["light"][1]["palette"]}
_DARK = resolve_palette(_BASE[True])
_LIGHT = resolve_palette(_BASE[False])
_log = logging.getLogger(__name__)
_POPOUT_SFX_HOOK: list = [None]


def set_popout_sfx_hook(fn) -> None:
    _POPOUT_SFX_HOOK[0] = fn


def _accent_src(accent: str) -> dict:
    return {"accent": accent, "nav_selected_bg": "mix(@card_bg,@accent,.24)",
            **dict.fromkeys(_ACCENT_ROLES, "@accent")}


def _int(value, lo, hi, default):
    try:
        n = int(value)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, n))


def _float(value, lo, hi, default):
    try:
        n = float(value)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, n)) if n == n else default


def _format_spec(value) -> Optional[str]:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        value = f"{value}.0"
    elif isinstance(value, float):
        value = str(value)
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _version_tuple(text: str):
    text = text.strip().lower()
    text = re.sub(r"[.\-_]?canary[.\-_]?", "-", text).strip("-")
    match = re.match(r"^(\d+)\.(\d+)(?:\.(\d+))?(?:-(\d+))?$", text)
    if not match:
        return None
    major, minor, patch, build = match.groups()
    return (int(major), int(minor or 0), int(patch or 0), int(build or 0)), build is not None


def _next_base(version):
    return (version[0], version[1], version[2] + 1, 0) if version[2] < _MAX_BUILD else (version[0], version[1] + 1, 0, 0)


def _prev_end(version):
    if version[2]:
        return (version[0], version[1], version[2] - 1, _MAX_BUILD)
    if version[1]:
        return (version[0], version[1] - 1, _MAX_BUILD, _MAX_BUILD)
    if version[0]:
        return (version[0] - 1, _MAX_BUILD, _MAX_BUILD, _MAX_BUILD)
    return None


def _format_bounds(spec: str):
    text = spec.strip().lower()
    if text in ("*", "any"):
        return (0, 0, 0, 0), (_MAX_BUILD, _MAX_BUILD, _MAX_BUILD, _MAX_BUILD)
    lo = (0, 0, 0, 0)
    hi = (_MAX_BUILD, _MAX_BUILD, _MAX_BUILD, _MAX_BUILD)
    seen = False
    for part in re.split(r"[,\s]+", text):
        if not part:
            continue
        seen = True
        wildcard = re.match(r"^(\d+)(?:\.(\d+))?\.(?:x|\*)$", part)
        if wildcard:
            major, minor = int(wildcard.group(1)), wildcard.group(2)
            if minor is None:
                lo = max(lo, (major, 0, 0, 0))
                hi = min(hi, (major, _MAX_BUILD, _MAX_BUILD, _MAX_BUILD))
            else:
                lo = max(lo, (major, int(minor), 0, 0))
                hi = min(hi, (major, int(minor), _MAX_BUILD, _MAX_BUILD))
            continue
        match = re.match(r"^(>=|<=|>|<|=)?(.+)$", part)
        parsed = _version_tuple(match.group(2)) if match else None
        if parsed is None:
            return None
        op = (match.group(1) or "=") if match else "="
        version, has_build = parsed
        if op in ("=", ">="):
            lo = max(lo, version)
            if op == "=":
                hi = min(hi, version if has_build else version[:3] + (_MAX_BUILD,))
        elif op == ">":
            lo = max(lo, version[:3] + (version[3] + 1,) if has_build else _next_base(version))
        elif op == "<=":
            hi = min(hi, version if has_build else version[:3] + (_MAX_BUILD,))
        else:
            end = (version[:3] + (version[3] - 1,)) if has_build and version[3] else _prev_end(version)
            if end is None:
                return None
            hi = min(hi, end)
    return (lo, hi) if seen else None


APP_VERSION_TUPLE = (_version_tuple(APP_VERSION) or ((0, 0, 0, 0), False))[0]


def _format_accepts(spec: Optional[str]) -> bool:
    bounds = _format_bounds(spec) if spec is not None else None
    if bounds is None:
        return False
    lo, hi = bounds
    return lo <= APP_VERSION_TUPLE <= hi


@dataclass(frozen=True)
class ThemePreset:
    id: str
    label: str
    palette: dict
    base_dark: bool
    font_families: Optional[tuple] = None
    font_paths: Optional[tuple] = None
    locked_accent: bool = True
    background_path: Optional[str] = None
    background_blur: int = 12
    background_darken: int = 45
    background_scope: str = "client"
    sfx_paths: Optional[dict] = None
    background_type: str = "image"
    background_shader_path: Optional[str] = None
    background_shader_image_path: Optional[str] = None
    background_shader_fps: float = 0.0
    background_shader_aa: int = 0
    background_shader_scale: float = 1.0
    icons: Optional[dict] = None
    backdrop: Optional[str] = None
    titlebar: Optional[TitleBarSpec] = None
    transparent_window: bool = False
    src: dict = field(default_factory=dict)
    layout: dict = field(default_factory=dict)
    custom_qss: str = ""
    dir: Optional[str] = None
    rules: tuple = ()
    widget_icons: tuple = ()
    win7_frame: bool = False
    format_version: Optional[str] = None

    @property
    def accent(self) -> str:
        return self.palette["accent"]

    def with_accent(self, accent: Optional[str]) -> "ThemePreset":
        if not accent:
            return self
        src = dict(self.src)
        src.pop("on_accent", None)
        return replace(self, palette=resolve_palette({**src, **_accent_src(accent)}))
