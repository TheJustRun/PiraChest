from __future__ import annotations

import os
from collections import OrderedDict
from typing import Optional
from PySide6.QtCore import QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QIconEngine, QImage, QPainter, QPixmap
from qfluentwidgets import isDarkTheme

class _LRU(OrderedDict):
    def __init__(self, limit: int):
        super().__init__()
        self._limit = limit

    def fetch(self, key):
        value = self.get(key)
        if value is not None:
            self.move_to_end(key)
        return value

    def put(self, key, value) -> None:
        self[key] = value
        self.move_to_end(key)
        while len(self) > self._limit:
            self.popitem(last=False)


class _ScaleToFillIconEngine(QIconEngine):

    def __init__(self, pixmap: QPixmap, cache: Optional[dict] = None) -> None:
        super().__init__()
        self._pixmap = pixmap
        self._cache = {} if cache is None else cache

    def paint(self, painter: QPainter, rect, mode, state) -> None:
        w, h = int(rect.width()), int(rect.height())
        if self._pixmap.isNull() or w <= 0 or h <= 0:
            return
        scaled = self._cache.get((w, h))
        if scaled is None:
            scaled = self._pixmap.scaled(w, h, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            if len(self._cache) >= 4:
                self._cache.pop(next(iter(self._cache)))
            self._cache[(w, h)] = scaled
        x, y = rect.x() + (w - scaled.width()) / 2, rect.y() + (h - scaled.height()) / 2
        painter.drawPixmap(QRectF(x, y, scaled.width(), scaled.height()), scaled, QRectF(scaled.rect()))

    def clone(self) -> "_ScaleToFillIconEngine":
        return _ScaleToFillIconEngine(self._pixmap, self._cache)


_pix_cache = _LRU(128)
_tinted = _LRU(256)
_filled = _LRU(32)
_fluent_qicons = _LRU(512)


def fluent_qicon(icon, color) -> QIcon:
    ink = QColor(color).name()
    try:
        key = (icon, ink, isDarkTheme())
        hit = _fluent_qicons.fetch(key)
    except TypeError:
        return icon.icon(color=QColor(color))
    if hit is None:
        hit = icon.icon(color=ink)
        _fluent_qicons.put(key, hit)
    return QIcon(hit)


def _autocropped_pixmap(path: str) -> QPixmap:
    pix = QPixmap(path)
    img = pix.toImage()
    if pix.isNull() or not img.hasAlphaChannel():
        return pix
    img = img.convertToFormat(QImage.Format.Format_ARGB32)
    w, h = img.width(), img.height()
    k = min(1.0, 64 / max(w, h))
    thumb = img if k >= 1.0 else img.scaled(max(1, int(w * k)), max(1, int(h * k)),
                                            Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.FastTransformation)
    tw, th = thumb.width(), thumb.height()
    alpha = bytes(thumb.constBits())[:tw * th * 4][3::4]
    rows = [y for y in range(th) if max(alpha[y * tw:(y + 1) * tw]) > 8]
    if not rows:
        return pix
    cols = [x for x in range(tw) if max(alpha[x::tw]) > 8]
    sx, sy = w / tw, h / th
    x0, y0 = max(0, int(cols[0] * sx)), max(0, int(rows[0] * sy))
    x1, y1 = min(w, int((cols[-1] + 1) * sx) + 1), min(h, int((rows[-1] + 1) * sy) + 1)
    return pix.copy(x0, y0, x1 - x0, y1 - y0)


def image_icon(path: str, size: int = 20, crop: bool = True) -> QIcon:
    try:
        key = (path, bool(crop), os.stat(path).st_mtime_ns)
    except OSError:
        return QIcon()
    pix = _pix_cache.fetch(key)
    if pix is None:
        pix = QPixmap(path) if not crop else _autocropped_pixmap(path)
        if pix.isNull():
            return QIcon()
        _pix_cache.put(key, pix)
    return QIcon(_ScaleToFillIconEngine(pix))


def _tinted_key(icon, color, bake):
    value = getattr(icon, "value", None)
    if hasattr(icon, "icon") and value is not None:
        return ("f", str(value), str(color), bake)
    try:
        q = icon if isinstance(icon, QIcon) else (icon.icon() if hasattr(icon, "icon") else QIcon(icon))
        return ("q", int(q.cacheKey()), str(color), bake)
    except Exception:
        return None


def tinted_icon(icon, color, size: int = 20) -> QIcon:
    bake = max(int(size) * 2, 64)
    key = _tinted_key(icon, color, bake)
    hit = _tinted.fetch(key) if key else None
    if hit is not None:
        return QIcon(hit)
    try:
        base = icon.icon() if hasattr(icon, "icon") else QIcon(icon)
    except Exception:
        base = icon if isinstance(icon, QIcon) else QIcon()
    src = base.pixmap(QSize(bake, bake))
    if src.isNull():
        return base
    out = QPixmap(src.size())
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.drawPixmap(0, 0, src)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    p.fillRect(out.rect(), QColor(color))
    p.end()
    icon_out = QIcon(_ScaleToFillIconEngine(out))
    if key:
        _tinted.put(key, icon_out)
    return QIcon(icon_out)


def filled_icon(icon, bake: int = 128) -> QIcon:
    try:
        key = (icon, bake)
        hit = _filled.fetch(key)
    except TypeError:
        key = None
        hit = None
    if hit is not None:
        return QIcon(hit)
    from collections import deque
    try:
        base = icon.icon(color=QColor("white")) if hasattr(icon, "icon") else QIcon(icon)
    except Exception:
        base = icon if isinstance(icon, QIcon) else QIcon()
    mask = base.pixmap(QSize(bake, bake)).toImage().convertToFormat(QImage.Format.Format_Alpha8)
    if mask.isNull():
        if key is not None:
            _filled.put(key, base)
        return base
    w, h, bpl = mask.width(), mask.height(), mask.bytesPerLine()
    data = bytearray(mask.constBits())
    outside = bytearray(w * h)
    queue = deque(i for x in range(w) for i in (x, (h - 1) * w + x))
    queue.extend(i for y in range(h) for i in (y * w, y * w + w - 1))
    while queue:
        i = queue.popleft()
        if outside[i] or data[(i // w) * bpl + i % w] > 40:
            continue
        outside[i] = 1
        x, y = i % w, i // w
        if x:
            queue.append(i - 1)
        if x < w - 1:
            queue.append(i + 1)
        if y:
            queue.append(i - w)
        if y < h - 1:
            queue.append(i + w)
    for y in range(h):
        row = y * bpl
        for x in range(w):
            if not outside[y * w + x]:
                data[row + x] = 255
    solid = QImage(bytes(data), w, h, bpl, QImage.Format.Format_Alpha8).convertToFormat(QImage.Format.Format_ARGB32)
    out = QIcon(QPixmap.fromImage(solid))
    if key is not None:
        _filled.put(key, out)
    return QIcon(out)


def trimmed_icon(pixmap: QPixmap, fill: float = 0.88, bake: int = 128) -> QIcon:
    image = pixmap.toImage().convertToFormat(QImage.Format.Format_ARGB32)
    box = QRect(0, 0, 0, 0)
    alpha = image.convertToFormat(QImage.Format.Format_Alpha8)
    if not alpha.isNull():
        w, h, bpl = alpha.width(), alpha.height(), alpha.bytesPerLine()
        data = bytes(alpha.constBits())
        rows = [y for y in range(h) if max(data[y * bpl:y * bpl + w]) > 8]
        cols = [x for x in range(w) if max(data[x:w * bpl:bpl]) > 8]
        if rows and cols:
            box = QRect(cols[0], rows[0], cols[-1] - cols[0] + 1, rows[-1] - rows[0] + 1)
    if box.isEmpty():
        return QIcon(pixmap)
    glyph = image.copy(box)
    side = round(bake * fill)
    glyph = glyph.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    canvas = QPixmap(bake, bake)
    canvas.fill(Qt.GlobalColor.transparent)
    p = QPainter(canvas)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.drawImage((bake - glyph.width()) // 2, (bake - glyph.height()) // 2, glyph)
    p.end()
    return QIcon(canvas)
