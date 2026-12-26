from __future__ import annotations

import functools
import json
import os
import time
import weakref
from contextlib import suppress
from typing import Optional
import shiboken6
from PySide6.QtCore import QEvent, QFileSystemWatcher, QObject, QThread, QTimer
from PySide6.QtGui import QColor, QFontDatabase, QLinearGradient
from PySide6.QtWidgets import QApplication
from qfluentwidgets import isDarkTheme, qconfig, Theme
from qfluentwidgets.common.style_sheet import styleSheetManager

from .layout import LAYOUT
from .palettes import _brighten_for_backdrop, resolve_palette
from .presets import APP_SERIES, APP_VERSION_TUPLE, _BASE, _DARK, _LIGHT, _accent_src, _format_bounds, _format_spec, _log
from .registry import PresetRegistry, _user_accent_color
from .stores import IconOverrideStore, OverrideStore
from .color import to_color
from .backdrop import DwmBackdrop
from .rules import apply_widget_rules
from .nav import _ACTIVE_CHROME, clear_nav_icon_cache

class _RefreshBus(QObject):

    def __init__(self, mgr: "ThemeManager"):
        super().__init__()
        self._mgr = mgr
        self._subs: dict = {}
        qconfig.themeChanged.connect(self._on_changed)

    def add(self, widget, callback) -> None:
        key = id(widget)
        if len(self._subs) % 64 == 63:
            for k, e in list(self._subs.items()):
                w = e[0]()
                if w is None or not shiboken6.isValid(w):
                    del self._subs[k]
        entry = self._subs.get(key)
        if entry is None:
            def _gone(ref, k=key):
                cur = self._subs.get(k)
                if cur is not None and cur[0] is ref:
                    del self._subs[k]
            entry = self._subs[key] = [weakref.ref(widget, _gone), [], 0]
            widget.installEventFilter(self)
        entry[1].append(callback)
        entry[2] = self._mgr.version

    def _run(self, key, entry) -> None:
        widget = entry[0]()
        if widget is None or not shiboken6.isValid(widget):
            self._subs.pop(key, None)
            return
        entry[2] = self._mgr.version
        for cb in list(entry[1]):
            try:
                cb()
            except RuntimeError:
                self._subs.pop(key, None)
                return
            except Exception:
                _log.exception("theme refresh callback failed")

    def _on_changed(self, *_args) -> None:
        ver = self._mgr.version
        for key, entry in list(self._subs.items()):
            if entry[2] == ver:
                continue
            widget = entry[0]()
            if widget is None or not shiboken6.isValid(widget):
                self._subs.pop(key, None)
                continue
            vis = getattr(widget, "isVisible", None)
            if vis is None or vis():
                self._run(key, entry)

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Type.Show:
            entry = self._subs.get(id(obj))
            if entry is not None and entry[2] != self._mgr.version:
                self._run(id(obj), entry)
        return False

    def refresh_all(self) -> None:
        for key, entry in list(self._subs.items()):
            widget = entry[0]()
            if widget is None or not shiboken6.isValid(widget):
                self._subs.pop(key, None)
                continue
            vis = getattr(widget, "isVisible", None)
            if vis is None or vis():
                self._run(key, entry)


_LOADED_FONT_FAMILIES: dict = {}


def _flat_surfaces(pal: dict) -> dict:
    for key in list(pal):
        if key.endswith(("_border", "_border_hover", "_border_focus")):
            pal[key] = "rgba(0, 0, 0, 0)"
    for key in ("page_bg", "card_bg", "card_hover"):
        base = to_color(pal[key])
        stops = ", ".join(
            f"stop:{at} rgba({c.red()}, {c.green()}, {c.blue()}, {base.alpha()})"
            for at, c in ((0, base.lighter(107)), (0.42, base), (1, base.darker(106))))
        pal[key + "_gradient"] = f"qlineargradient(x1:0, y1:0, x2:0, y2:1, {stops})"
    h, s, l, _ = to_color(pal["dialog_bg"]).getHslF()
    h = max(h, 0.0)
    light = l > 0.5
    up, down = (0.04, 0.09) if light else (0.035, 0.05)
    top = QColor.fromHslF(h, min(s * 1.15, 1.0), min(l + up, 1.0)).name()
    bottom = QColor.fromHslF(h, min(s * (1.15 if light else 1.0), 1.0), max(l - down, 0.0)).name()
    _set_dialog_gradient(pal, top, bottom)
    return pal


@functools.lru_cache(maxsize=32)
def _eased_stops(top: str, bottom: str, steps: int = 12) -> tuple:
    a, b = to_color(top), to_color(bottom)
    out = []
    for i in range(steps + 1):
        t = i / steps
        e = t ** 3
        out.append((t, QColor.fromRgbF(*(x + (y - x) * e for x, y in zip(a.getRgbF()[:3], b.getRgbF()[:3])))))
    return tuple(out)


def _set_dialog_gradient(pal: dict, top: str, bottom: str) -> None:
    pal["dialog_top"], pal["dialog_bottom"] = top, bottom
    stops = ", ".join(f"stop:{t:.3f} {c.name()}" for t, c in _eased_stops(top, bottom))
    pal["dialog_bg_gradient"] = f"qlineargradient(x1:0, y1:0, x2:0, y2:1, {stops})"


def dialog_gradient(rect) -> QLinearGradient:
    pal = palette()
    gradient = QLinearGradient(rect.left(), rect.top(), rect.left(), rect.bottom())
    for t, c in _eased_stops(pal["dialog_top"], pal["dialog_bottom"]):
        gradient.setColorAt(t, c)
    return gradient


def _xmb_dialog(pal: dict) -> None:
    accent = to_color(pal["accent"]).getRgbF()[:3]

    def blend(base, amount) -> str:
        return QColor.fromRgbF(*(b + (a - b) * amount for b, a in zip(base, accent))).name()

    top = blend((0.28, 0.16, 0.44), 0.55)
    bottom = blend((0.16, 0.13, 0.35), 0.35)
    pal["dialog_bg"] = blend((0.22, 0.145, 0.395), 0.45)
    _set_dialog_gradient(pal, top, bottom)
    for key, amount in (("card_bg", 0.3), ("card_hover", 0.45)):
        alpha = to_color(pal[key]).alpha()
        color = QColor(blend((0.13, 0.09, 0.25), amount))
        pal[key] = f"rgba({color.red()}, {color.green()}, {color.blue()}, {alpha})"
        stops = ", ".join(
            f"stop:{at} rgba({c.red()}, {c.green()}, {c.blue()}, {alpha})"
            for at, c in ((0, color.lighter(118)), (1, color.darker(112))))
        pal[key + "_gradient"] = f"qlineargradient(x1:0, y1:0, x2:0, y2:1, {stops})"


class ThemeManager:
    def __init__(self) -> None:
        self.presets = PresetRegistry()
        self.overrides = OverrideStore()
        self.icons = IconOverrideStore()
        self.version = 0
        self._active: Optional[str] = None
        self._meta: Optional[ThemePreset] = None
        self._pal: Optional[dict] = None
        self._layout: dict = dict(LAYOUT)
        self._qss: dict = {}
        self._sig = 0
        self._memo: dict = {}
        self._force = False
        self._notify_pending = False
        self._live = False
        self._applying = False
        self._reapply = False
        self._freeze_depth = 0
        self._frozen: list = []
        self._applied_version = -1
        self._watcher = None
        self._debounce = None
        qconfig.themeChanged.connect(self._on_external_change)
        self.bus = _RefreshBus(self)


    def _compute(self) -> dict:
        meta = self._meta
        if meta is not None:


            accent = None if meta.locked_accent else _user_accent_color()
            key = (meta.id, accent)
            pal = self._memo.get(key)
            if pal is None:
                pal = (meta.with_accent(accent) if accent else meta).palette
        else:
            dark, accent = isDarkTheme(), _user_accent_color()
            key = (None, dark, accent)
            pal = self._memo.get(key)
            if pal is None:
                pal = resolve_palette({**_BASE[dark], **_accent_src(accent)}) if accent else (_DARK if dark else _LIGHT)
        if len(self._memo) > 64:
            self._memo.clear()
        self._memo[key] = pal
        pal = dict(pal)
        if meta is not None and (meta.background_shader_path or meta.background_path):
            _brighten_for_backdrop(pal)
        self.overrides.apply_font_overrides(pal)
        pal = _flat_surfaces(pal)
        if key[0] == "XMB":
            _xmb_dialog(pal)
        return pal

    def _rebuild(self) -> dict:
        new, old = self._compute(), self._pal
        if self._force or old is None or new != old or self._pal_meta is not self._meta:
            self.version += 1
            self._layout = {**LAYOUT, **(self._meta.layout if self._meta else {})}
            self._sig = hash((tuple(new.items()), tuple(self._layout.items()), self._meta.custom_qss if self._meta else ""))
            self._force = False
            clear_nav_icon_cache()
        self._pal, self._pal_meta = new, self._meta
        return new

    _pal_meta: Optional[ThemePreset] = None

    def _on_external_change(self, *_args) -> None:
        if not self._applying:
            self._rebuild()

    def go_live(self) -> None:
        self._live = True
        if self._notify_pending or self._applied_version != self.version:
            self._apply_loop()

    def _notify(self, force: bool = False) -> None:
        self._force = self._force or force
        self._rebuild()
        if self._live or QThread.currentThread().loopLevel() > 0:
            if self._applying:
                self._reapply = True
                return
            self._apply_loop()
            return
        if not self._notify_pending:
            self._notify_pending = True
            QTimer.singleShot(0, self._apply_loop)

    def _apply_loop(self) -> None:
        self._notify_pending = False
        self._applying = True
        self._freeze()
        try:
            while True:
                self._emit()
                if not (self._reapply and self._applied_version != self.version):
                    break
                self._reapply = False
        finally:
            self._applying = False
            self._thaw()

    def _emit(self) -> None:
        from .qss import _restyle_qfluent_widgets, apply_app_palette
        if self._applied_version == self.version:
            return
        self._applied_version = self.version
        self._notify_pending = False
        accent = palette().get("accent")
        color_changed = False
        if accent:
            color = QColor(accent)
            if qconfig.themeColor.value != color:
                quiet = qconfig.blockSignals(True)
                qconfig.themeColor.value = color
                qconfig.blockSignals(quiet)
                color_changed = True
        t = [time.perf_counter()]
        apply_app_palette()
        t.append(time.perf_counter())
        _restyle_qfluent_widgets()
        t.append(time.perf_counter())
        apply_widget_rules()
        t.append(time.perf_counter())
        qconfig.themeChanged.emit(qconfig.theme)
        if color_changed:
            qconfig.themeColorChanged.emit(qconfig.themeColor.value)
        qconfig.themeChangedFinished.emit()
        t.append(time.perf_counter())
        if os.environ.get('PIRACHEST_PROFILE_THEME'):
            names = ('palette', 'qfluent_restyle', 'widget_rules', 'themeChanged_slots')
            _log.warning('theme apply: subs=%d qss_widgets=%d', len(self.bus._subs), len(styleSheetManager.widgets))
            _log.warning('theme apply: %s', ', '.join(f'{n} {(b - a) * 1000:.0f}ms' for n, a, b in zip(names, t, t[1:])))

    def all_presets(self) -> dict: return self.presets.all()
    def preset(self, preset_id): return self.presets.get(preset_id)
    def preset_ids(self) -> tuple: return tuple(self.presets.all())
    def active_preset_id(self): return self._active
    def layout(self) -> dict: return self._layout

    def preset_label(self, preset_id: str) -> str:
        meta = self.preset(preset_id)
        return meta.label if meta is not None else preset_id

    def accent_locked(self, preset_id: Optional[str] = None) -> bool:
        meta = self.preset(preset_id if preset_id is not None else self._active)
        return False if meta is None else meta.locked_accent

    def palette(self, dark: Optional[bool] = None) -> dict:
        if dark is not None:
            base = dict(_DARK if dark else _LIGHT)
            self.overrides.apply_font_overrides(base)
            return base
        return self._pal if self._pal is not None else self._rebuild()

    def qss(self, key, template) -> str:
        from .qss import _render
        pal = self.palette()
        k = (self._sig, key)
        out = self._qss.get(k)
        if out is None:
            if len(self._qss) > 400:
                self._qss.clear()
            out = self._qss[k] = _render(template() if callable(template) else template, pal, self._layout)
        return out


    def _set_active(self, meta: Optional[ThemePreset]) -> None:
        self._meta, self._active = meta, (meta.id if meta else None)
        self._watch(meta)

    def _freeze(self) -> None:
        if self._freeze_depth == 0:
            app = QApplication.instance()
            for window in (app.topLevelWidgets() if app is not None else ()):
                try:
                    if window.isVisible() and window.updatesEnabled():
                        window.setUpdatesEnabled(False)
                        self._frozen.append(window)
                except RuntimeError:
                    pass
        self._freeze_depth += 1

    def _thaw(self) -> None:
        self._freeze_depth -= 1
        if self._freeze_depth:
            return
        frozen, self._frozen = self._frozen, []
        for window in frozen:
            with suppress(RuntimeError):
                window.setUpdatesEnabled(True)
                window.update()

    def activate(self, preset_id: Optional[str] = None, dark: Optional[bool] = None) -> None:
        self._freeze()
        try:
            self._activate_unfrozen(preset_id, dark)
        finally:
            self._thaw()

    def _activate_unfrozen(self, preset_id: Optional[str] = None, dark: Optional[bool] = None) -> None:
        meta = self.presets.get(preset_id)
        self._set_active(meta)
        if meta is not None:
            dark = meta.base_dark
            accent = meta.accent if meta.locked_accent else (_user_accent_color() or meta.accent)
        else:
            accent = _user_accent_color()
            dark = isDarkTheme() if dark is None else dark
        self._rebuild()
        target = Theme.DARK if dark else Theme.LIGHT
        quiet = qconfig.blockSignals(True)
        try:
            if qconfig.theme != target:
                qconfig.theme = target
            if qconfig.themeMode.value != target:
                qconfig.themeMode.value = target
            if accent:
                color = QColor(accent)
                if qconfig.themeColor.value != color:
                    qconfig.themeColor.value = color
        finally:
            qconfig.blockSignals(quiet)
        self._notify()

    def preview(self, data: dict, theme_dir: str) -> list:
        warns: list = []
        preset = PresetRegistry.from_data(theme_dir, {**data, "id": "__draft__"}, self.presets.all(), warns)
        self.presets.set_draft(preset)
        self._memo.clear()
        if self._active != "__draft__" or preset.base_dark != isDarkTheme():
            self.activate("__draft__")
        else:
            self._meta = preset
            self._notify(force=True)
        return warns

    def preview_light(self, data: dict, theme_dir: str) -> None:
        if self._active != "__draft__":
            self.preview(data, theme_dir)
            return
        preset = PresetRegistry.from_data(theme_dir, {**data, "id": "__draft__"}, self.presets.all(), [])
        self.presets.set_draft(preset)
        self._meta = preset
        apply_widget_rules()


        clear_nav_icon_cache()
        self.bus.refresh_all()
        chrome = _ACTIVE_CHROME.get("chrome")
        if chrome is not None:
            with suppress(Exception):
                chrome.apply()

    def end_preview(self, restore: Optional[str]) -> None:
        self.presets.clear_draft()
        self._memo.clear()
        self.activate(restore)

    def set_active_preset(self, preset_id: Optional[str]) -> None:
        meta = self.presets.get(preset_id)
        if (meta.id if meta else None) == self._active:
            return
        self._set_active(meta)
        self._notify()

    def notify_accent_changed(self) -> None:
        self._notify()

    def reload_custom_presets(self) -> None:
        self.presets.reload()
        self._memo.clear()
        self._meta = self.presets.get(self._active)
        if self._meta is None:
            self._active = None
        self._watch(self._meta)
        self._force = True
        self._rebuild()
        self._notify()


    def _watch(self, meta: Optional[ThemePreset]) -> None:

        shader = meta.background_shader_path if meta is not None else None
        paths = [p for p in ((meta.dir, os.path.join(meta.dir, "theme.json"), os.path.join(meta.dir, "theme.qss"), shader)
                             if meta is not None and meta.dir else ()) if p and os.path.exists(p)]
        if self._watcher is None:
            if not paths or QApplication.instance() is None:
                return
            self._watcher = QFileSystemWatcher()
            self._debounce = QTimer()
            self._debounce.setSingleShot(True)
            self._debounce.setInterval(250)
            self._debounce.timeout.connect(self._hot_reload)
            self._watcher.directoryChanged.connect(lambda *_: self._debounce.start())
            self._watcher.fileChanged.connect(lambda *_: self._debounce.start())
        old = self._watcher.files() + self._watcher.directories()
        if old:
            self._watcher.removePaths(old)
        if paths:
            self._watcher.addPaths(paths)

    def _hot_reload(self) -> None:
        if self._meta is None or not self._meta.dir:
            return
        if self._active == "__draft__":


            self.activate("__draft__")
            return
        self.reload_custom_presets()
        self.activate(self._active)


    def set_font_color_override(self, role, color) -> None:
        if self.overrides.set_font(role, color):
            self._notify()

    def clear_font_color_overrides(self) -> None:
        if self.overrides.clear_font():
            self._notify()

    def set_text_color_for_id(self, tr_id, color) -> None:
        if self.overrides.set_text_for_id(tr_id, color):
            self._notify(force=True)

    def set_icon_color_for_id(self, tr_id, color) -> None:
        if self.overrides.set_icon_for_id(tr_id, color):
            self._notify(force=True)

    def clear_tr_color_overrides(self) -> None:
        if self.overrides.clear_tr():
            self._notify(force=True)

    def resolve_text_color(self, role: str, tr_id: Optional[str] = None) -> str:
        return self.overrides.resolve_text(self.palette(), role, tr_id)

    def resolve_icon_color(self, role: str = "icon_color", tr_id: Optional[str] = None) -> str:
        return self.overrides.resolve_icon(self.palette(), role, tr_id)

    def resolve_icon_spec(self, slot_id: str) -> Optional[dict]:
        spec = self.icons.get(slot_id)
        if spec is not None:
            return spec
        return self._meta.icons.get(slot_id) if self._meta is not None and self._meta.icons else None

    def set_icon_override(self, slot_id, kind, value, crop: bool = True) -> None:
        changed = self.icons.set_image(slot_id, value, crop=crop) if kind == "image" else self.icons.set_fluent(slot_id, value)
        if changed:
            self._notify(force=True)

    def clear_icon_override(self, slot_id) -> None:
        if self.icons.clear(slot_id):
            self._notify(force=True)

    def clear_all_icon_overrides(self) -> None:
        if self.icons.clear_all():
            self._notify(force=True)

    def resolve_font_families(self, meta: ThemePreset) -> Optional[tuple]:
        loaded: list = []
        for path in (meta.font_paths or ()):
            if not os.path.isfile(path):
                continue
            fams = _LOADED_FONT_FAMILIES.get(path)
            if fams is None:
                font_id = QFontDatabase.addApplicationFont(path)
                if font_id == -1:
                    continue
                fams = _LOADED_FONT_FAMILIES[path] = tuple(QFontDatabase.applicationFontFamilies(font_id))
            loaded.extend(f for f in fams if f not in loaded)
        loaded.extend(f for f in (meta.font_families or ()) if f not in loaded)
        return tuple(loaded) if loaded else None


manager = ThemeManager()


all_presets = manager.all_presets
all_preset_ids = manager.preset_ids
preset_meta = manager.preset
preset_label = manager.preset_label
active_preset_id = manager.active_preset_id
accent_locked = manager.accent_locked
set_active_preset = manager.set_active_preset
activate_theme = manager.activate
go_live_theme = manager.go_live
notify_accent_changed = manager.notify_accent_changed
resolve_font_families = manager.resolve_font_families
palette = manager.palette
reload_custom_themes = manager.reload_custom_presets
set_font_color_override = manager.set_font_color_override
clear_font_color_overrides = manager.clear_font_color_overrides
set_text_color_for_id = manager.set_text_color_for_id
set_icon_color_for_id = manager.set_icon_color_for_id
clear_tr_color_overrides = manager.clear_tr_color_overrides
resolve_text_color = manager.resolve_text_color
resolve_icon_color = manager.resolve_icon_color
set_icon_override = manager.set_icon_override
clear_icon_override = manager.clear_icon_override
clear_all_icon_overrides = manager.clear_all_icon_overrides


def theme_format_version(preset_id) -> Optional[str]:
    meta = preset_meta(preset_id)
    return meta.format_version if meta is not None else None


def theme_format_state(preset_id) -> str:
    meta = preset_meta(preset_id)
    if meta is None or not meta.dir:
        return "ok"
    if meta.format_version is None:
        return "missing"
    bounds = _format_bounds(meta.format_version)
    if bounds is None:
        return "invalid"
    lo, hi = bounds
    if APP_VERSION_TUPLE < lo:
        return "new"
    if APP_VERSION_TUPLE > hi:
        return "old"
    return "ok"


def theme_format_ok(preset_id) -> bool:
    return theme_format_state(preset_id) == "ok"


def set_theme_format(preset_id, version: str = APP_SERIES) -> bool:
    meta = preset_meta(preset_id)
    if meta is None or not meta.dir:
        return False
    path = os.path.join(meta.dir, "theme.json")
    try:
        with open(path, encoding="utf-8-sig") as fh:
            text = fh.read()
        data = json.loads(text)
        if not isinstance(data, dict):
            return False
        if data.get("format_version") == version:
            return True
        existing = _format_spec(data.get("format_version"))
        if existing is not None and _format_bounds(existing) is not None:
            return False
        tmp = path + ".tmp"
        if "format_version" in data:
            data["format_version"] = version
            with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
                json.dump(data, fh, ensure_ascii=False, indent=2)
                fh.write("\n")
        else:
            index = text.find("{")
            if index < 0:
                return False
            with open(tmp, "w", encoding="utf-8", newline="") as fh:
                fh.write(text[:index + 1] + f'\n  "format_version": {json.dumps(version, ensure_ascii=False)},' + text[index + 1:])
        os.replace(tmp, path)
    except (OSError, ValueError, TypeError):
        with suppress(OSError):
            os.remove(path + ".tmp")
        return False
    manager.reload_custom_presets()
    return True


def register_theme_refresh(widget, callback) -> None:
    callback()
    manager.bus.add(widget, callback)


def _layout() -> dict:
    return manager.layout()


def _meta_if(preset_id, kind: str):
    meta = manager.preset(preset_id)
    return meta if meta is not None and meta.background_type == kind else None


def theme_background(preset_id):
    m = _meta_if(preset_id, "image")
    return (m.background_path, m.background_blur, m.background_darken) if m and m.background_path else None


def theme_background_info(preset_id) -> dict:
    m = _meta_if(preset_id, "shader")
    if m and m.background_shader_path:
        return {"shader": m.background_shader_path}
    m = _meta_if(preset_id, "image")
    if m and m.background_path:
        return {"path": m.background_path, "blur": m.background_blur, "darken": m.background_darken}
    return {}


def theme_shader_path(preset_id):
    m = _meta_if(preset_id, "shader")
    return m.background_shader_path if m else None


def theme_shader_image_path(preset_id):
    m = _meta_if(preset_id, "shader")
    return m.background_shader_image_path if m else None


def theme_shader_fps(preset_id) -> float:
    m = _meta_if(preset_id, "shader")
    return m.background_shader_fps if m else 0.0


def theme_shader_aa(preset_id) -> int:
    m = _meta_if(preset_id, "shader")
    return m.background_shader_aa if m else 0


def theme_shader_scale(preset_id) -> float:
    m = _meta_if(preset_id, "shader")
    return m.background_shader_scale if m else 1.0


def theme_sfx_path(preset_id, key):
    m = manager.preset(preset_id)
    return (m.sfx_paths or {}).get(key) if m else None


def theme_backdrop(preset_id):
    m = manager.preset(preset_id)
    return m.backdrop if m else None


def theme_background_scope(preset_id) -> str:
    m = manager.preset(preset_id)
    return m.background_scope if m else "client"


def theme_titlebar(preset_id):
    m = manager.preset(preset_id)
    return m.titlebar if m else None


def theme_transparent_window(preset_id) -> bool:
    m = manager.preset(preset_id)
    if m is None:
        return False
    if m.transparent_window:
        return True
    return bool(m.backdrop) and m.backdrop != "none" and DwmBackdrop.supports(m.backdrop)


def theme_win7_frame(preset_id) -> bool:
    m = manager.preset(preset_id)
    return bool(m and m.win7_frame)


def _transparent_window_enabled() -> bool:
    return theme_transparent_window(manager.active_preset_id())
