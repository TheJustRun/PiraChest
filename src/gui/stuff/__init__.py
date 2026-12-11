from __future__ import annotations

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

_pixmaps: dict = {}
_svgs: dict = {}
_installed = False
_orig_draw = None
_orig_write = None


def _icon_key(icon):
    if isinstance(icon, str):
        return icon
    if isinstance(icon, (bytes, bytearray, QByteArray)):
        return bytes(icon)
    return None


def _draw_cached(icon, painter, rect) -> None:
    key0 = _icon_key(icon)
    if key0 is None:
        return _orig_draw(icon, painter, rect)
    box = QRectF(rect)
    device = painter.device()
    dpr = device.devicePixelRatioF() if device is not None else 1.0
    w = max(1, round(box.width() * dpr))
    h = max(1, round(box.height() * dpr))
    key = (key0, w, h, round(dpr, 2))
    pm = _pixmaps.get(key)
    if pm is None:
        if len(_pixmaps) > 768:
            _pixmaps.clear()
        renderer = QSvgRenderer(icon)
        pm = QPixmap(w, h)
        pm.fill(Qt.GlobalColor.transparent)
        q = QPainter(pm)
        q.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        renderer.render(q, QRectF(0, 0, w, h))
        q.end()
        pm.setDevicePixelRatio(dpr)
        _pixmaps[key] = pm
    painter.drawPixmap(box.topLeft(), pm)


def install_icon_cache() -> None:
    global _installed, _orig_draw, _orig_write
    if _installed:
        return
    try:
        from qfluentwidgets.common import icon as _icon
    except Exception:
        return
    _orig_draw = _icon.drawSvgIcon
    _orig_write = _icon.writeSvg

    def _write_svg(iconPath, indexes=None, **attributes):
        if not isinstance(iconPath, str) or not iconPath.lower().endswith('.svg'):
            return _orig_write(iconPath, indexes, **attributes)
        try:
            key = (iconPath, tuple(indexes) if indexes is not None else (),
                   tuple(sorted((str(k), repr(v)) for k, v in attributes.items())))
        except TypeError:
            return _orig_write(iconPath, indexes, **attributes)
        try:
            return _svgs[key]
        except KeyError:
            pass
        result = _orig_write(iconPath, indexes, **attributes)
        if len(_svgs) > 1024:
            _svgs.clear()
        _svgs[key] = result
        return result

    _icon.drawSvgIcon = _draw_cached
    _icon.writeSvg = _write_svg
    _installed = True
