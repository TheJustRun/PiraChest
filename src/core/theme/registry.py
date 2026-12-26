from __future__ import annotations

import functools
import json
import os
from contextlib import suppress
from typing import Optional

from .layout import LAYOUT
from .palettes import _ROLE_SET, _parse_rgba, _rederive_stale, resolve_palette
from .presets import APP_VERSION, ThemePreset, TitleBarSpec, _BASE, _BUILTINS, _accent_src, _float, _format_accepts, _format_spec, _int, _log, _parse_backdrop

@functools.lru_cache(maxsize=1)
def _themes_dir() -> str:
    try:
        from src.core.config import paths
        base = paths.app_data_dir
    except Exception:
        base = os.path.join(os.path.expanduser("~"), ".pirachest")
    d = os.path.join(base, "themes")
    with suppress(OSError):
        os.makedirs(d, exist_ok=True)
    return d


def _load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _read_json(path):
    try:
        return _load_json(path)
    except (OSError, ValueError):
        return None


def _write_json(path, data) -> None:
    tmp = path + ".tmp"
    with suppress(OSError):
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(tmp, path)


def _user_accent_color() -> Optional[str]:
    try:
        from src.core.config import settings
        c = str(getattr(settings, "accent_color", "") or "").strip()
        return c if _parse_rgba(c) else None
    except Exception:
        return None


_SFX_KEYS = ("hover", "click", "navigate", "ambiance", "popout_info", "popout_success",
             "popout_warning", "popout_error")


def _resolve_asset(theme_dir, value) -> Optional[str]:
    if not isinstance(value, str) or not value.strip():
        return None
    value = value.strip()
    path = value if os.path.isabs(value) else os.path.normpath(os.path.join(theme_dir, value))
    if not os.path.isabs(value) and not path.startswith(os.path.normpath(theme_dir) + os.sep):
        return None
    return path if os.path.isfile(path) else None


def _resolve_sfx(theme_dir, key, value) -> Optional[str]:
    path = _resolve_asset(theme_dir, value)
    if path or key != 'ambiance' or not isinstance(value, str) or not value.strip():
        return path
    raw = value.strip().replace('\\', '/')
    folder = os.path.dirname(raw)
    stem = os.path.splitext(os.path.basename(raw))[0] or 'ambiance'
    for ext in ('.mp3', '.ogg', '.opus', '.wav', '.flac', '.m4a'):
        found = _resolve_asset(theme_dir, os.path.join(folder, stem + ext) if folder else stem + ext)
        if found:
            return found
    return None


def _resolve_icon_image(theme_dir, value) -> Optional[str]:
    if isinstance(value, str) and value and not os.path.isabs(value) and os.sep not in value and "/" not in value:
        return _resolve_asset(theme_dir, os.path.join("icons", value)) or _resolve_asset(theme_dir, value)
    return _resolve_asset(theme_dir, value)


def _parse_icon_spec(theme_dir, spec) -> Optional[dict]:
    if isinstance(spec, str):
        name = spec.strip().upper()
        return {"type": "fluent", "value": name} if name else None
    if isinstance(spec, dict):
        image = _resolve_icon_image(theme_dir, spec.get("image"))
        if image:
            return {"type": "image", "value": image, "crop": bool(spec.get("crop", True))}
        fluent = spec.get("fluent")
        if isinstance(fluent, str) and fluent.strip():
            return {"type": "fluent", "value": fluent.strip().upper()}
    return None


def _parse_background(theme_dir, bg) -> dict:
    out = dict(background_type="image", background_path=None, background_blur=12, background_darken=45,
               background_scope="client", background_shader_path=None, background_shader_image_path=None,
               background_shader_fps=0.0, background_shader_aa=0, background_shader_scale=1.0)
    if not isinstance(bg, dict):
        return out
    scope = str(bg.get("scope") or "client").strip().lower()
    out["background_scope"] = scope if scope in ("content", "client", "window") else "client"
    kind = str(bg.get("type") or "").strip().lower()
    src = bg.get("file")
    if kind not in ("image", "shader") and isinstance(bg.get("shader"), str):
        kind = "shader"
    if kind == "shader" and not (isinstance(src, str) and src.strip()):
        src = bg.get("shader")
    path = _resolve_asset(theme_dir, src)
    if kind == "shader":
        if path:
            aa = _int(bg.get("aa"), 0, 8, 0)
            out.update(background_type="shader", background_shader_path=path,
                       background_shader_image_path=_resolve_asset(theme_dir, bg.get("image")),
                       background_shader_fps=_float(bg.get("fps"), 0.0, 240.0, 0.0),
                       background_shader_aa=aa if aa in (0, 2, 4, 8) else 0,
                       background_shader_scale=_float(bg.get("scale"), 0.25, 1.0, 1.0))
        return out
    if path:
        out.update(background_path=path, background_blur=_int(bg.get("blur"), 0, 100, 12),
                   background_darken=_int(bg.get("darken"), 0, 100, 45))
    return out


def _builtin_preset(folder: str, data: dict) -> ThemePreset:
    qss = os.path.join(folder, "theme.qss")
    custom_qss = ""
    if os.path.isfile(qss):
        with open(qss, "r", encoding="utf-8") as f:
            custom_qss = f.read()
    dark = bool(data.get("base_dark", True))
    src = data.get("palette", {})
    if "accent" in data:
        src = {**_BASE[dark], **src, **_accent_src(data["accent"])}
        src.pop("on_accent", None)
    return ThemePreset(
        data["id"], data.get("label", data["id"]), resolve_palette(src), dark,
        locked_accent=data.get("locked_accent", True), src=src, custom_qss=custom_qss,
        **_parse_background(folder, data.get("background")),
    )


BUILTIN_PRESETS: dict = {
    data["id"]: _builtin_preset(folder, data)
    for folder, data in sorted((v for v in _BUILTINS.values() if not v[1].get("mode")),
                               key=lambda v: v[1].get("order", 1000))
}


class PresetRegistry:

    def __init__(self):
        self.errors: dict = {}
        self.warnings: dict = {}
        self._all: dict = dict(BUILTIN_PRESETS)
        self.reload()

    def reload(self) -> None:
        merged, errors, warns = dict(BUILTIN_PRESETS), {}, {}
        root = _themes_dir()
        try:
            names = sorted(n for n in os.listdir(root)
                           if not n.startswith(("_", ".")) and os.path.isdir(os.path.join(root, n)))
        except OSError:
            names = []
        for name in names:
            w: list = []
            try:
                preset = self._load_dir(os.path.join(root, name), merged, w)
            except Exception as exc:
                errors[name] = f"{type(exc).__name__}: {exc}"
                continue
            if preset.id in BUILTIN_PRESETS:
                errors[name] = f"id '{preset.id}' collides with a built-in theme"
                continue
            if preset.id in merged:
                winner = os.path.basename(merged[preset.id].dir) or merged[preset.id].id
                errors[name] = f"id '{preset.id}' is already used by '{winner}'"
                continue
            merged[preset.id] = preset
            if preset.dir and not _format_accepts(preset.format_version):
                w.append(f"theme version {preset.format_version or 'missing'}, this build is {APP_VERSION}")
            if w:
                warns[name] = w
        self._all, self.errors, self.warnings = merged, errors, warns
        for n, e in errors.items():
            _log.warning("theme '%s' skipped: %s", n, e)
        for n, ws in warns.items():
            _log.warning("theme '%s': %s", n, "; ".join(ws))

    @staticmethod
    def _load_dir(theme_dir, known, warns) -> ThemePreset:
        return PresetRegistry.from_data(theme_dir, _load_json(os.path.join(theme_dir, "theme.json")), known, warns)

    def set_draft(self, preset: ThemePreset) -> None:
        self._all = {**self._all, preset.id: preset}

    def clear_draft(self) -> None:
        self._all = {k: v for k, v in self._all.items() if k != "__draft__"}

    @staticmethod
    def from_data(theme_dir, data, known, warns) -> ThemePreset:
        if not isinstance(data, dict):
            raise ValueError("theme.json must be a JSON object")
        tid = str(data.get("id") or os.path.basename(theme_dir)).strip()
        if not tid:
            raise ValueError("empty theme id")
        parent = known.get(data.get("extends")) if isinstance(data.get("extends"), str) else None
        if data.get("extends") and parent is None:
            warns.append(f"extends '{data['extends']}' not found; using base theme")
        dark = bool(data.get("base_dark", parent.base_dark if parent else True))
        src = dict(parent.src if parent else _BASE[dark])
        raw = data.get("palette")
        touched: set = set()
        for k, v in (raw.items() if isinstance(raw, dict) else ()):
            if k in _ROLE_SET and isinstance(v, str):
                src[k] = v
                touched.add(k)
            else:
                warns.append(f"palette.{k}: unknown role or non-string value ignored")
        if isinstance(data.get("accent"), str) and data["accent"].strip():
            src["accent"] = data["accent"].strip()
            touched.add("accent")
        _rederive_stale(src, touched)
        palette = resolve_palette(src, warns)

        fam, fp = data.get("font_families"), data.get("font_paths")
        families = tuple(f for f in fam if isinstance(f, str)) if isinstance(fam, list) else None
        fonts = tuple(x if os.path.isabs(x) else os.path.join(theme_dir, x)
                      for x in fp if isinstance(x, str)) if isinstance(fp, list) else None
        sfx_raw = data.get("sfx") if isinstance(data.get("sfx"), dict) else {}
        sfx = {k: p for k in _SFX_KEYS if (p := _resolve_sfx(theme_dir, k, sfx_raw.get(k))) is not None} or None
        icons_raw = data.get("icons") if isinstance(data.get("icons"), dict) else {}
        icons = {k: s for k, v in icons_raw.items()
                 if isinstance(k, str) and (s := _parse_icon_spec(theme_dir, v)) is not None}
        layout = {k: str(v) for k, v in (data.get("layout") or {}).items() if k in LAYOUT} \
            if isinstance(data.get("layout"), dict) else {}
        qss_path = os.path.join(theme_dir, "theme.qss")
        try:
            custom_qss = open(qss_path, encoding="utf-8").read(262144) if os.path.isfile(qss_path) else ""
        except OSError:
            custom_qss = ""
        rr, wi = data.get("rules"), data.get("widget_icons")
        rules = tuple({"selector": str(r["selector"]).strip(), "state": str(r.get("state") or ""), "css": str(r["css"]).strip()}
                      for r in (rr if isinstance(rr, list) else ())
                      if isinstance(r, dict) and r.get("selector") and r.get("css"))
        wicons = tuple({"match": str(i["match"]).strip(), "spec": s} for i in (wi if isinstance(wi, list) else ())
                       if isinstance(i, dict) and i.get("match") and (s := _parse_icon_spec(theme_dir, i.get("spec"))))
        custom_qss = "\n".join(x for x in (custom_qss, str(data.get("qss") or ""),
                                           *(f'{r["selector"]}{r["state"]} {{ {r["css"]} }}' for r in rules)) if x)
        fmt = data.get("format_version")
        format_version = _format_spec(fmt)
        return ThemePreset(
            id=tid, label=str(data.get("label") or tid), palette=palette, base_dark=dark,
            font_families=families, font_paths=fonts,
            locked_accent=bool(data.get("locked_accent", True)),
            sfx_paths=sfx, icons=icons or None, backdrop=_parse_backdrop(data),
            titlebar=TitleBarSpec.from_dict(data.get("titlebar")),
            transparent_window=bool(data.get("transparent_window", False)),
            src=src, layout=layout, custom_qss=custom_qss, dir=theme_dir, rules=rules, widget_icons=wicons, win7_frame=bool(data.get("win7_frame", False)),
            format_version=format_version,
            **_parse_background(theme_dir, data.get("background")),
        )

    def all(self) -> dict:
        return self._all

    def get(self, preset_id):
        return self._all.get(preset_id) if preset_id else None


TEXT_COLOR_ROLE_GROUPS: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    ("settings.font_group_general", (
        ("primary_text", "settings.font_role_primary_text"),
        ("body_text", "settings.font_role_body_text"),
        ("muted", "settings.font_role_muted_text"),
        ("faint_text", "settings.font_role_faint_text"),
    )),
    ("settings.font_group_nav", (
        ("nav_text", "settings.font_role_nav_text"),
        ("nav_selected_text", "settings.font_role_nav_selected_text"),
    )),
    ("settings.font_group_dialogs", (
        ("dialog_title_text", "settings.font_role_dialog_title"),
        ("dialog_body_text", "settings.font_role_dialog_body"),
        ("dialog_accent_text", "settings.font_role_dialog_accent"),
    )),
    ("settings.font_group_details", (
        ("detail_title", "settings.font_role_detail_title"),
        ("detail_subtitle", "settings.font_role_detail_subtitle"),
        ("detail_meta", "settings.font_role_detail_meta"),
    )),
    ("settings.font_group_misc", (
        ("btn_text", "settings.font_role_btn_text"),
    )),
)

ICON_COLOR_ROLE_GROUPS: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    ("settings.icon_group_nav", (
        ("nav_icon", "settings.icon_role_nav_icon"),
        ("nav_selected_icon", "settings.icon_role_nav_selected_icon"),
    )),
    ("settings.icon_group_misc", (
        ("icon_color", "settings.icon_role_icon_color"),
    )),
)

FONT_COLOR_ROLE_GROUPS = TEXT_COLOR_ROLE_GROUPS + ICON_COLOR_ROLE_GROUPS


def _roles_of(groups) -> tuple[str, ...]:
    return tuple(role for _label, entries in groups for role, _key in entries)


def font_color_roles() -> tuple[str, ...]:
    return _roles_of(FONT_COLOR_ROLE_GROUPS)


_FONT_ROLES = frozenset(font_color_roles())
