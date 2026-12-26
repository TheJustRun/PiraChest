from __future__ import annotations

from contextlib import suppress
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QIcon
from PySide6.QtWidgets import QWidget
from qfluentwidgets import isDarkTheme

_ACTIVE_CHROME: dict = {}
_NAV_ICON_CACHE: dict[tuple, QIcon] = {}


def _register_nav_chrome(chrome: "WindowChrome") -> None:
    _ACTIVE_CHROME["chrome"] = chrome
    with suppress(Exception):
        _patch_nav_paint()


def clear_nav_icon_cache() -> None:
    _NAV_ICON_CACHE.clear()


try:
    from qfluentwidgets.components.navigation.navigation_widget import NavigationWidget
except Exception:
    try:
        from qfluentwidgets.components.navigation.navigation_panel import NavigationWidget
    except Exception:
        NavigationWidget = QWidget


_NAV_PAINT_PATCHED = False


def _nav_indicator_color(widget):
    try:
        light, dark = widget.lightIndicatorColor, widget.darkIndicatorColor
    except Exception:
        return None
    try:
        from qfluentwidgets.common.color import autoFallbackThemeColor
        color = autoFallbackThemeColor(light, dark)
    except Exception:
        try:
            from qfluentwidgets.common.color import isDarkTheme
            color = dark if isDarkTheme() else light
        except Exception:
            color = light
    try:
        return color if isinstance(color, QColor) and color.isValid() else None
    except Exception:
        return None


def _patch_nav_paint() -> None:
    global _NAV_PAINT_PATCHED
    if _NAV_PAINT_PATCHED:
        return
    try:
        from PySide6.QtGui import QPainter as _QP
        from PySide6.QtCore import Qt as _Qt
        from qfluentwidgets.common.icon import drawIcon as _drawIcon
        from qfluentwidgets.components.navigation.navigation_widget import (
            NavigationPushButton,
            NavigationSeparator,
        )
    except Exception:
        return

    orig_push = NavigationPushButton.paintEvent

    def _patched_push(self, e) -> None:


        from .chrome import _draw_text
        chrome = _ACTIVE_CHROME.get("chrome")
        if chrome is None:
            orig_push(self, e)
            return

        try:
            res = chrome._res or {}
            glow_holder = res.get("nav_glow_holder") or (None, 0)
            nav = res.get("nav") or {}
            nav_radius = float(nav.get("radius", 5))
            hover_fill = chrome.color((nav.get("hover") or {}).get("fill"))
            selected_fill = chrome.color((nav.get("selected") or {}).get("fill"))
        except Exception:
            orig_push(self, e)
            return
        try:
            p = _QP(self)
            p.setRenderHints(_QP.RenderHint.Antialiasing | _QP.RenderHint.TextAntialiasing | _QP.RenderHint.SmoothPixmapTransform)
            p.setPen(_Qt.PenStyle.NoPen)
            pressed = bool(getattr(self, "isPressed", False))
            selected = bool(getattr(self, "isSelected", False) or getattr(self, "isAboutSelected", False))
            hovered = bool(getattr(self, "isEnter", False))
            if pressed:
                p.setOpacity(0.85)
            if not self.isEnabled():
                p.setOpacity(0.4)
            if selected or pressed or hovered:
                fill = selected_fill if selected else hover_fill
                if fill is None:
                    fill = hover_fill
                if fill is not None and fill.isValid():
                    fill = QColor(fill)
                    if selected:
                        tint = _nav_indicator_color(self)
                        if tint is not None and QColor(tint).isValid():
                            fill = QColor(tint)
                        fill.setAlpha(52 if hovered else 40)
                    else:
                        fill.setAlpha(min(fill.alpha(), 34 if pressed else 22))
                    p.setBrush(fill)
                    p.drawRoundedRect(QRectF(self.rect()).adjusted(3, 3, -3, -3), max(nav_radius, 8.0), max(nav_radius, 8.0))
            with suppress(Exception):


                if self._canDrawIndicator():
                    bar = _nav_indicator_color(self)
                    if bar is not None:
                        p.setBrush(bar)
                        p.drawRoundedRect(self.indicatorRect(), 1.5, 1.5)
            m = self._margins()
            pl, pr = m.left(), m.right()
            with suppress(Exception):
                _drawIcon(self._icon, p, QRectF(11.5 + pl, 10, 16, 16))
            if getattr(self, "isCompacted", False):
                p.end()
                return
            try:
                p.setFont(self.font())
                glow, glow_radius = glow_holder
                if glow is not None and glow_radius > 0:
                    _draw_text(p, self.font(), QRectF(
                        (44 + pl if not self.icon().isNull() else pl + 16), 0,
                        self.width() - 13 - (44 + pl if not self.icon().isNull() else pl + 16) - pr,
                        self.height()), self.text(), self.textColor(), glow, glow_radius)
                else:
                    p.setPen(self.textColor())
                    left = 44 + pl if not self.icon().isNull() else pl + 16
                    p.drawText(QRectF(left, 0, self.width() - 13 - left - pr, self.height()),
                               _Qt.AlignmentFlag.AlignVCenter, self.text())
            except Exception:
                with suppress(Exception):
                    p.setPen(self.textColor())
                    left = 44 + pl if not self.icon().isNull() else pl + 16
                    p.drawText(QRectF(left, 0, self.width() - 13 - left - pr, self.height()),
                               _Qt.AlignmentFlag.AlignVCenter, self.text())
            p.end()
        except Exception:
            with suppress(Exception):
                p.end()
            orig_push(self, e)

    NavigationPushButton.paintEvent = _patched_push

    with suppress(Exception):
        orig_sep = NavigationSeparator.paintEvent

        def _patched_sep(self, e) -> None:
            chrome = _ACTIVE_CHROME.get("chrome")
            if chrome is None:
                orig_sep(self, e)
                return
            with suppress(Exception):
                sep = (chrome._res or {}).get("nav_separator")
                if isinstance(sep, QColor):
                    from PySide6.QtGui import QPainter as _QP2
                    from PySide6.QtGui import QPen as _QPen2
                    p = _QP2(self)
                    pen = _QPen2(sep)
                    pen.setCosmetic(True)
                    p.setPen(pen)
                    p.drawLine(0, 1, self.width(), 1)
                    p.end()
                    return
            orig_sep(self, e)

        NavigationSeparator.paintEvent = _patched_sep
    _NAV_PAINT_PATCHED = True
