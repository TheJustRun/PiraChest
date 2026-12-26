from __future__ import annotations

import logging
import re

from PySide6.QtCore import QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QStackedWidget
from qfluentwidgets import InfoBar, InfoBarPosition, isDarkTheme

from src.core.theme import _palette_color, palette
from src.core.translations import register_locale_refresh

_log = logging.getLogger(__name__)
_after_paint_queue = []
_after_paint_scheduled = False


def after_paint(callback) -> None:
    global _after_paint_scheduled
    _after_paint_queue.append(callback)
    if not _after_paint_scheduled:
        _after_paint_scheduled = True
        QTimer.singleShot(0, _flush_after_paint)


def _flush_after_paint() -> None:
    global _after_paint_scheduled
    _after_paint_scheduled = False
    for _ in range(min(len(_after_paint_queue), 100)):
        if not _after_paint_queue:
            break
        callback = _after_paint_queue.pop(0)
        try:
            callback()
        except Exception:
            _log.debug('after_paint callback failed', exc_info=True)
    if _after_paint_queue and not _after_paint_scheduled:
        _after_paint_scheduled = True
        QTimer.singleShot(0, _flush_after_paint)


class LazyTab(QStackedWidget):
    def __init__(self, factory, parent=None):
        super().__init__(parent)
        self._factory = factory
        self._built = False

    @property
    def built(self) -> bool:
        return self._built

    def ensure(self):
        if not self._built:
            self._built = True
            page = self._factory()
            if page is not None:
                self.addWidget(page)
                self.setCurrentWidget(page)
            return page
        return self.currentWidget()

    def invalidate(self) -> None:
        while self.count():
            page = self.widget(0)
            self.removeWidget(page)
            page.deleteLater()
        self._built = False

RADIUS = {'card': 10, 'panel': 12, 'pill': 9, 'chip': 7, 'thumb': 6}
SPACE = {'xs': 4, 'sm': 8, 'md': 12, 'lg': 16, 'xl': 24}

_QUERY_WS_RE = re.compile(r'\s+')


def clean_query(text) -> str:
    value = _QUERY_WS_RE.sub(' ', str(text or '')).strip()
    return value.strip('"\'.,;:!?()[]{}<>')
DURATION = {'fade': 140, 'pop': 220, 'slide': 260}
ALIGN_LEFT = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
ALIGN_CENTER = int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)


def pal(token: str, fallback=None) -> QColor:
    try:
        color = _palette_color(palette(), token)
    except Exception:
        color = None
    if color is None:
        if fallback is not None:
            return QColor(fallback)
        return QColor(255, 255, 255) if isDarkTheme() else QColor(0, 0, 0)
    return color


def fg() -> QColor:
    color = pal('primary_text')
    color.setAlpha(255)
    return color


def muted(fallback=None) -> QColor:
    return pal('muted', fallback)


def dim(alpha: float = 0.62) -> QColor:
    color = fg()
    color.setAlphaF(alpha)
    return color


def luma(color: QColor) -> float:
    return 0.299 * color.red() + 0.587 * color.green() + 0.114 * color.blue()


def mix(a: QColor, b: QColor, t: float) -> QColor:
    t = max(0.0, min(1.0, float(t)))
    return QColor(
        round(a.red() + (b.red() - a.red()) * t),
        round(a.green() + (b.green() - a.green()) * t),
        round(a.blue() + (b.blue() - a.blue()) * t),
        round(a.alpha() + (b.alpha() - a.alpha()) * t),
    )


def fitted_logo(pixmap: QPixmap, max_width: int, max_height: int, dpr: float = 1.0):
    """Crop a game logo to its visible pixels and fit it into a consistent box.

    Returns ``(pixmap, logical_width, logical_height)`` or ``(None, 0, 0)``.
    """
    if pixmap is None or pixmap.isNull():
        return None, 0, 0
    pm = QPixmap(pixmap)
    pm.setDevicePixelRatio(1.0)
    image = pm.toImage()
    alpha = image.convertToFormat(image.Format.Format_Alpha8)
    data, step, width = bytes(alpha.constBits()), alpha.bytesPerLine(), alpha.width()
    # Steam/GOG logo PNGs often carry a wide, low-opacity glow or dark matte
    # rectangle around the actual wordmark. Those pixels are invisible on the
    # page but would otherwise inflate the crop box, shrinking and offsetting
    # the visible logo. Crop to solid artwork first, falling back to softer
    # thresholds only for genuinely faint logos.
    left = top = -1
    for cutoff in (160, 96, 32, 1):
        table = bytes(0 if a < cutoff else 1 for a in range(256))
        left, right, top, bottom = width, -1, alpha.height(), -1
        for y in range(alpha.height()):
            row = data[y * step:y * step + width].translate(table)
            first = row.find(1)
            if first >= 0:
                if top == alpha.height():
                    top = y
                bottom = y
                left = min(left, first)
                right = max(right, row.rfind(1))
        if right >= left and bottom >= top:
            break
    if right >= left and bottom >= top:
        pm = pm.copy(left, top, right - left + 1, bottom - top + 1)
    w, h = max(1, pm.width()), max(1, pm.height())
    scale = min(max(1, max_width) / w, max(1, max_height) / h)
    logical_w = max(1, round(w * scale))
    logical_h = max(1, round(h * scale))
    ratio = max(1.0, float(dpr or 1.0))
    out = pm.scaled(max(1, round(logical_w * ratio)), max(1, round(logical_h * ratio)),
                    Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    out.setDevicePixelRatio(ratio)
    return out, logical_w, logical_h


def cap_luma(color: QColor, limit: float) -> QColor:
    factor = min(1.0, limit / max(luma(color), 1.0))
    return QColor(round(color.red() * factor), round(color.green() * factor), round(color.blue() * factor))


def ink_tint(color: QColor) -> QColor:
    color = cap_luma(color, 78)
    hue, sat, val, _ = color.getHsvF()
    return QColor.fromHsvF(max(hue, 0.0), min(1.0, sat * 1.12), val) if sat >= 0.1 else color


def ink_alpha(alpha: int) -> QColor:
    base = 255 if isDarkTheme() else 0
    return QColor(base, base, base, alpha)


def alpha(color: QColor, value: int) -> QColor:
    out = QColor(color)
    out.setAlpha(value)
    return out


def css_rgba(color: QColor, value: int | None = None) -> str:
    color = QColor(color)
    if value is not None:
        color.setAlpha(value)
    return f'rgba({color.red()}, {color.green()}, {color.blue()}, {color.alpha()})'


def font(base: QFont | None, px: int, weight=None) -> QFont:
    out = QFont(base) if base is not None else QFont()
    out.setPixelSize(px)
    if weight is not None:
        out.setWeight(weight)
    return out


def set_font(widget, px: int, weight=None) -> None:
    widget.setFont(font(widget.font(), px, weight))


def elide(metrics: QFontMetrics, text: str, width: int) -> str:
    return metrics.elidedText(text, Qt.TextElideMode.ElideRight, max(0, int(width)))


def tabular(base: QFont) -> QFont:
    try:
        base.setFeature(QFont.Tag('tnum'), 1)
    except Exception:
        pass
    return base


def live_tip(widget, text) -> None:
    widget.setToolTip(text())
    register_locale_refresh(widget, lambda *_: widget.setToolTip(text()))


def toast(parent, kind: str, title: str, content: str = '', ms: int = 3000) -> None:
    getattr(InfoBar, kind)(
        title=title, content=content, orient=Qt.Orientation.Horizontal, isClosable=True,
        position=InfoBarPosition.TOP_RIGHT, duration=ms, parent=parent,
    )


def rounded_path(rect, radius: float) -> QPainterPath:
    path = QPainterPath()
    path.addRoundedRect(QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
    return path


def paint_rounded(painter: QPainter, rect, fill: QColor | None = None, *, radius: float = RADIUS['card'],
                  border: QColor | None = None, border_width: float = 1.0) -> QPainterPath:
    path = rounded_path(rect, radius)
    if fill is not None:
        painter.fillPath(path, fill)
    if border is not None:
        painter.setPen(QPen(border, border_width))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)
    return path


def paint_shadow(painter: QPainter, rect, *, steps=(12, 9, 6, 3), spread: int = 3, alpha_value: int = 9,
                 radius: float = RADIUS['pill']) -> None:
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(0, 0, 0, alpha_value))
    for i in steps:
        painter.drawRoundedRect(QRectF(rect).adjusted(-i, -i + spread, i, i + spread), radius + i, radius + i)


def divider(painter: QPainter, rect: QRect) -> None:
    painter.setPen(QPen(pal('divider', '#2a2a2a'), 1))
    painter.drawLine(rect.left(), rect.center().y(), rect.right(), rect.center().y())
