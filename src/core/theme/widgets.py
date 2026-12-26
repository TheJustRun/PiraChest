from __future__ import annotations

from contextlib import suppress
from typing import Optional
from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter
from qfluentwidgets import Slider

from .presets import _POPOUT_SFX_HOOK, _log
from .stores import _fluent_icon_by_name, icon_slot_default_name
from .icons import fluent_qicon, image_icon, tinted_icon
from .color import to_color
from .nav import _ACTIVE_CHROME
from .theme_manager import manager, palette, register_theme_refresh, resolve_icon_color

_INFOBAR_KIND_BY_ICON_VALUE = {
    "success": "success",
    "error": "error",
    "warning": "warning",
    "info": "info",
    "information": "info",
}


def _patch_infobar_theming() -> None:
    from qfluentwidgets import InfoBar
    if getattr(InfoBar, "_pirachest_themed", False):
        return

    original_show_event = InfoBar.showEvent

    def _infobar_kind(self) -> str:
        icon = getattr(self, "icon", None)
        value = getattr(icon, "value", None)
        if isinstance(value, str):
            return _INFOBAR_KIND_BY_ICON_VALUE.get(value.lower(), "info")
        name = getattr(icon, "name", None)
        if isinstance(name, str):
            return _INFOBAR_KIND_BY_ICON_VALUE.get(name.lower(), "info")
        return "info"

    def _themed_show_event(self, event) -> None:
        original_show_event(self, event)
        hook = _POPOUT_SFX_HOOK[0]
        if hook is not None:
            with suppress(Exception):
                hook(_infobar_kind(self))

    InfoBar.showEvent = _themed_show_event
    InfoBar._pirachest_themed = True


_LABEL_ROLE_BY_CLASS = {
    "CaptionLabel": "muted",
    "MutedLabel": "muted",
    "BodyLabel": "body_text",
    "ItalicBodyLabel": "body_text",
    "StrongBodyLabel": "primary_text",
    "SubtitleLabel": "primary_text",
    "TitleLabel": "primary_text",
    "LargeTitleLabel": "primary_text",
    "DisplayLabel": "primary_text",
}


def _patch_label_theming() -> None:
    from qfluentwidgets.components.widgets.label import FluentLabelBase
    if getattr(FluentLabelBase, "_pirachest_patched", False):
        return

    def _role_for(label) -> str:
        override = getattr(label, "_pirachest_role", None)
        if override is not None:
            return override
        for cls in type(label).__mro__:
            role = _LABEL_ROLE_BY_CLASS.get(cls.__name__)
            if role is not None:
                return role
        return "primary_text"

    def _patched_apply_theme_color(self) -> None:
        try:
            self.setProperty("pirachestRole", _role_for(self))
        except RuntimeError:
            pass

    FluentLabelBase._applyThemeColor = _patched_apply_theme_color

    def _set_text_color(self, light=QColor(0, 0, 0), dark=QColor(255, 255, 255)) -> None:
        self._lightColor = QColor(light)
        self._darkColor = QColor(dark)

    FluentLabelBase.setTextColor = _set_text_color
    FluentLabelBase._pirachest_patched = True


    original_show_event = FluentLabelBase.showEvent

    def _patched_show_event(self, event) -> None:
        if not getattr(self, "_pirachest_initial_color_applied", False):
            self._pirachest_initial_color_applied = True
            _patched_apply_theme_color(self)
        original_show_event(self, event)

    FluentLabelBase.showEvent = _patched_show_event


def apply_label_theme(label, role: str = "muted") -> None:
    _patch_label_theming()
    label._pirachest_role = role
    label.setProperty("pirachestRole", role)


def themed_icon(slot_id: Optional[str], default_icon=None, size: int = 20, color: Optional[str] = None) -> QIcon:
    spec = manager.resolve_icon_spec(slot_id) if slot_id else None
    tint_color = to_color(color if color is not None else resolve_icon_color(), "#ffffff").name()
    if default_icon is None and slot_id:
        _n = icon_slot_default_name(slot_id)
        default_icon = _fluent_icon_by_name(_n) if _n else None

    if spec is not None and spec.get("type") == "image":
        icon = image_icon(spec["value"], size, crop=bool(spec.get("crop", True)))
        if not icon.isNull():
            return icon
    if spec is not None and spec.get("type") == "fluent":
        fluent = _fluent_icon_by_name(spec["value"])
        if fluent is not None:
            default_icon = fluent

    if hasattr(default_icon, "icon"):
        with suppress(Exception):
            return fluent_qicon(default_icon, tint_color)
    return tinted_icon(default_icon, tint_color, size)


def icon_override_pixmap(slot_id: str, size: int, hd: bool = False):
    spec = manager.resolve_icon_spec(slot_id)
    if not spec:
        return None
    px = size * (2 if hd else 1)
    if spec.get("type") == "image":
        icon = image_icon(spec["value"], px, crop=bool(spec.get("crop", True)))
    elif spec.get("type") == "fluent":
        fluent = _fluent_icon_by_name(spec["value"])
        icon = themed_icon(None, fluent, size=px) if fluent is not None else QIcon()
    else:
        return None
    if icon.isNull():
        return None
    pix = icon.pixmap(px, px)
    if pix.isNull():
        return None
    if hd:
        pix.setDevicePixelRatio(2.0)
    return pix


def accent_icon(slot_id: Optional[str], default_icon=None, size: int = 20) -> QIcon:
    return themed_icon(slot_id, default_icon, size=size, color=palette().get("on_accent", "#ffffff"))


def branded_icon(slot_id: Optional[str], default_icon=None, size: int = 20) -> QIcon:
    spec = manager.resolve_icon_spec(slot_id) if slot_id else None
    if spec is not None and spec.get("type") == "image":
        icon = image_icon(spec["value"], size, crop=bool(spec.get("crop", True)))
        if not icon.isNull():
            return icon
    if spec is not None and spec.get("type") == "fluent":
        fluent = _fluent_icon_by_name(spec["value"])
        if fluent is not None:
            return themed_icon(None, fluent, size=size)
    if isinstance(default_icon, QIcon):
        return QIcon(default_icon)
    if isinstance(default_icon, str):
        icon = QIcon(default_icon)
        if not icon.isNull():
            return icon
    return themed_icon(slot_id, default_icon, size=size)


def count_badge_qss(radius: int = 7, font_size: int = 10) -> str:
    pal = palette()
    return (f"background-color: {pal['accent']}; color: {pal['on_accent']}; "
            f"border-radius: {radius}px; font-size: {font_size}px; font-weight: 600;")


def themed_nav_icon(slot_id: Optional[str], default_icon, size: int = 20) -> QIcon:
    from .qss import nav_icon_color
    chrome = _ACTIVE_CHROME.get("chrome")
    if chrome is not None:
        with suppress(Exception):
            return chrome.themed_nav_icon(slot_id or "", default_icon, size=size)
    tint = nav_icon_color()
    return themed_icon(slot_id, default_icon, size=size, color=tint)


def apply_slot_icon_theme(widget, slot_id: str, default_icon, size: int = 16) -> None:

    def _apply(*_args) -> None:
        widget.setIcon(themed_icon(slot_id, default_icon, size))
    register_theme_refresh(widget, _apply)


class ThemedSlider(Slider):

    def __init__(self, *args, groove_length: int = 180, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._len = groove_length
        self._track = self._fill = QColor()
        horizontal = self.orientation() == Qt.Orientation.Horizontal
        (self.setMinimumWidth if horizontal else self.setMinimumHeight)(groove_length)
        register_theme_refresh(self, self._apply_theme)

    def _apply_theme(self) -> None:
        from .qss import _palette_color
        pal = palette()
        self._fill = _palette_color(pal, "accent") or QColor()
        self._track = _palette_color(pal, "primary_text") or QColor()
        self._track.setAlpha(80)
        self.setThemeColor(self._fill, self._fill)
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(self._len, 22) if self.orientation() == Qt.Orientation.Horizontal else QSize(22, self._len)

    def setValue(self, value: int) -> None:
        super().setValue(value)
        self._adjustHandlePos()

    def _span(self) -> int:
        return max(self.maximum() - self.minimum(), 1)

    def _adjustHandlePos(self) -> None:
        delta = round((self.value() - self.minimum()) / self._span() * self.grooveLength)
        self.handle.move(*((delta, 0) if self.orientation() == Qt.Orientation.Horizontal else (0, delta)))

    def _posToValue(self, pos) -> int:
        raw = pos.x() if self.orientation() == Qt.Orientation.Horizontal else pos.y()
        frac = min(1.0, max(0.0, (raw - self.handle.width() / 2) / max(self.grooveLength, 1)))
        return round(self.minimum() + frac * self._span())

    def paintEvent(self, event) -> None:
        self._adjustHandlePos()
        r = self.handle.width() / 2
        horizontal = self.orientation() == Qt.Orientation.Horizontal
        length = (self.width() if horizontal else self.height()) - 2 * r
        filled = (self.value() - self.minimum()) / self._span() * length
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        for color, size in ((self._track, length), (self._fill, filled)):
            if size > 0:
                p.setBrush(color)
                p.drawRoundedRect(QRectF(r, r - 2, size, 4) if horizontal else QRectF(r - 2, r, 4, size), 2, 2)
        p.end()


try:
    _patch_label_theming()
except Exception:
    _log.exception('label theming patch failed')
