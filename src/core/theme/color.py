from __future__ import annotations

import re
import sys
from PySide6.QtGui import QColor
from qfluentwidgets import isDarkTheme

from .palettes import _flat, _fmt, _legible, _lum, _parse_rgba, _ratio

IS_WIN = sys.platform == "win32"

_RGBA = re.compile(r"rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*(?:,\s*([\d.]+)\s*)?\)", re.I)


def to_color(value, fallback: str = "#000000") -> QColor:
    if isinstance(value, QColor):
        return QColor(value)
    if isinstance(value, str):
        text = value.strip()
        match = _RGBA.fullmatch(text)
        if match:
            r, g, b = (max(0, min(255, int(float(match.group(i))))) for i in (1, 2, 3))
            raw = match.group(4)
            if raw is None:
                alpha = 255
            else:
                number = float(raw)
                alpha = int(round(number * 255)) if number <= 1 else int(number)
            return QColor(r, g, b, max(0, min(255, alpha)))
        color = QColor(text)
        if color.isValid():
            return color
    return QColor(fallback)


def _linear_channel(c: float) -> float:
    c = c / 255.0
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _luminance(color: QColor) -> float:
    return (
        0.2126 * _linear_channel(color.red())
        + 0.7152 * _linear_channel(color.green())
        + 0.0722 * _linear_channel(color.blue())
    )


def contrast_ratio(fg: QColor, bg: QColor) -> float:
    from .theme_manager import palette
    def _composite(top: QColor, bottom: QColor) -> QColor:
        a = top.alpha() / 255.0
        if a >= 1.0:
            return QColor(top.red(), top.green(), top.blue())
        r = int(round(top.red() * a + bottom.red() * (1 - a)))
        g = int(round(top.green() * a + bottom.green() * (1 - a)))
        b = int(round(top.blue() * a + bottom.blue() * (1 - a)))
        return QColor(r, g, b)

    bg_opaque = bg
    if bg.alpha() < 255:

        try:
            base = QColor(palette().get("page_bg", "#202020"))
        except Exception:
            base = QColor("#202020")
        if base.alpha() < 255:
            base = QColor(18, 18, 18) if isDarkTheme() else QColor(255, 255, 255)
        bg_opaque = _composite(bg, base)
    fg_opaque = _composite(fg, bg_opaque)
    l1, l2 = _luminance(fg_opaque), _luminance(bg_opaque)
    if l1 < l2:
        l1, l2 = l2, l1
    return (l1 + 0.05) / (l2 + 0.05)


def ensure_contrast(fg: QColor, bg: QColor, min_ratio: float = 4.5) -> QColor:
    if fg is None or bg is None:
        return fg
    try:
        if contrast_ratio(fg, bg) >= min_ratio:
            return QColor(fg)
    except Exception:
        return fg

    for direction in (-1, 1):
        trial = QColor(fg)
        h, s, v, _a = trial.getHsvF()
        if h < 0:
            for _ in range(24):
                val = max(0.0, min(1.0, trial.valueF() + direction * 0.06))
                trial = QColor.fromHsvF(0.0, 0.0, val, fg.alphaF())

                try:
                    if contrast_ratio(trial, bg) >= min_ratio:
                        return trial
                except Exception:
                    return trial
                if (direction < 0 and val <= 0.0) or (direction > 0 and val >= 1.0):
                    break
            continue
        for _ in range(24):
            v = max(0.0, min(1.0, v + direction * 0.06))

            trial = QColor.fromHsvF(h, min(1.0, s), v, fg.alphaF())
            try:
                if contrast_ratio(trial, bg) >= min_ratio:
                    return trial
            except Exception:
                return trial
            if (direction < 0 and v <= 0.0) or (direction > 0 and v >= 1.0):
                break

    try:
        black = QColor(0, 0, 0, fg.alpha())
        white = QColor(255, 255, 255, fg.alpha())
        return white if contrast_ratio(white, bg) > contrast_ratio(black, bg) else black
    except Exception:
        return fg


def _surface_rgb(bg=None) -> tuple:
    from .theme_manager import palette
    pal = palette()
    page = _parse_rgba(pal.get("page_bg", "#000000")) or (0, 0, 0, 1.0)
    page_op = _flat(page, (0, 0, 0) if _lum(page[:3]) < 0.5 else (255, 255, 255))
    if bg is None:
        return page_op
    if isinstance(bg, QColor):
        c = (bg.red(), bg.green(), bg.blue(), bg.alphaF())
    else:
        c = _parse_rgba(str(pal.get(bg, bg)))
    return _flat(c, page_op) if c else page_op


def legible_text(fg, bg=None, min_ratio: float = 4.5) -> str:
    from .theme_manager import palette
    pal = palette()
    c = _parse_rgba(str(pal.get(fg, fg))) if not isinstance(fg, QColor) else (fg.red(), fg.green(), fg.blue(), fg.alphaF())
    if c is None:
        return str(fg)
    prim = _parse_rgba(pal.get("primary_text", "#ffffff")) or (255, 255, 255, 1.0)
    surf = _surface_rgb(bg)
    return _fmt(_legible(c, [surf], min_ratio, pole=1 if _lum(prim[:3]) >= _lum(surf) else -1,
                         floor=min(3.0, min_ratio * 0.7)))


def text_on(bg) -> str:
    s = _surface_rgb(bg)
    return "#ffffff" if _ratio((255, 255, 255), s) >= _ratio((17, 17, 17), s) else "#111111"
