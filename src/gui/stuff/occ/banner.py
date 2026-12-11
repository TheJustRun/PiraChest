from __future__ import annotations

import math
import random
import weakref

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QImageReader, QLinearGradient, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QWidget

from . import _BY_ID, ambient, current, photo_paths
from .overlay import idle, star_sprite

_live = weakref.WeakSet()


def refresh_all() -> None:
    for banner in list(_live):
        banner.refresh()


def _load(path: str, w: int, h: int):
    r = QImageReader(path)
    r.setAutoTransform(True)
    s = r.size()
    if s.isValid():
        s.scale(w, h, Qt.AspectRatioMode.KeepAspectRatioByExpanding)
        r.setScaledSize(s)
    img = r.read()
    return None if img.isNull() else img.copy((img.width() - w) // 2, (img.height() - h) // 2, w, h)


class OccBanner(QWidget):
    HEIGHT = 120

    def __init__(self, settings, parent=None) -> None:
        super().__init__(parent)
        self._s = settings
        self._oid = self._glint = ''
        self._gate = True
        self._paths: list[str] = []
        self._base: QPixmap | None = None
        self._key = (0, 0, 1.0)
        self._color = QColor('#ffffff')
        self._t = 0.0
        self._glints = [(random.random(), random.random(), random.uniform(.5, 1), random.uniform(.6, 1.6))
                        for _ in range(14)]
        self.setFixedHeight(self.HEIGHT)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)
        self._rebuild = QTimer(self)
        self._rebuild.setSingleShot(True)
        self._rebuild.setInterval(120)
        self._rebuild.timeout.connect(self._rebuild_now)
        self.hide()
        _live.add(self)

    def refresh(self, gate: bool | None = None) -> None:
        if gate is not None:
            self._gate = gate
        o = current(self._s) if ambient(self._s) else None
        oid = o[0] if o else ''
        paths = photo_paths(oid) if oid else []
        if oid != self._oid or paths != self._paths:
            self._oid, self._paths, self._base = oid, paths, None
            self._color = QColor(_BY_ID[oid][1]) if oid else QColor('#ffffff')
            self._glint = self._color.lighter(150).name()
        self.setVisible(bool(paths and self._gate))
        self._sync_timer()
        self.update()

    def _animated(self) -> bool:
        return bool(getattr(self._s, 'animations_enabled', True))

    def _sync_timer(self) -> None:
        if self.isVisible() and self._animated():
            self._timer.start()
        else:
            self._timer.stop()

    def showEvent(self, e) -> None:
        self._sync_timer()
        super().showEvent(e)

    def hideEvent(self, e) -> None:
        self._timer.stop()
        self._rebuild.stop()
        self._base = None
        super().hideEvent(e)

    def _tick(self) -> None:
        if not idle(self.window()):
            self._t += 0.05
            self.update()

    def _rebuild_now(self) -> None:
        self._base = None
        self.update()

    def _build(self, key) -> None:
        w, h, dpr = key
        pw, ph = round(w * dpr), round(h * dpr)
        count = max(3, min(5, len(self._paths)))
        base = QPixmap(pw, ph)
        base.setDevicePixelRatio(dpr)
        base.fill(Qt.GlobalColor.transparent)
        p = QPainter(base)
        p.setRenderHints(QPainter.RenderHint.SmoothPixmapTransform)
        sw, spw = w / count, pw // count + 2
        for i in range(count):
            img = _load(self._paths[i % len(self._paths)], spw, ph)
            if img is not None:
                p.drawImage(QRectF(i * sw, 0, spw / dpr, h), img)
        for i in range(1, count):
            g = QLinearGradient(i * sw - 10, 0, i * sw + 10, 0)
            g.setColorAt(0, QColor(0, 0, 0, 0))
            g.setColorAt(.5, QColor(0, 0, 0, 110))
            g.setColorAt(1, QColor(0, 0, 0, 0))
            p.fillRect(QRectF(i * sw - 10, 0, 20, h), g)
        tint = QColor(self._color)
        tint.setAlpha(46)
        p.fillRect(QRectF(0, 0, w, h), tint)
        shade = QLinearGradient(0, 0, 0, h)
        shade.setColorAt(0, QColor(0, 0, 0, 20))
        shade.setColorAt(1, QColor(0, 0, 0, 120))
        p.fillRect(QRectF(0, 0, w, h), shade)
        p.end()
        self._base, self._key = base, key

    def paintEvent(self, _e) -> None:
        if not self._paths:
            return
        w, h = self.width(), self.height()
        key = (w, h, self.devicePixelRatioF())
        if self._base is None:
            self._build(key)
        elif key != self._key:
            self._rebuild.start()
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0, 0, w, h), 14, 14)
        p.setClipPath(clip)
        p.drawPixmap(QRectF(0, 0, w, h), self._base, QRectF(self._base.rect()))
        if self._animated():
            x = ((self._t * 0.16) % 1.6 - 0.3) * w
            sheen = QLinearGradient(x - 90, 0, x + 90, h)
            clear, lit = QColor(255, 255, 255, 0), QColor(255, 255, 255, 46)
            sheen.setColorAt(0, clear)
            sheen.setColorAt(.5, lit)
            sheen.setColorAt(1, clear)
            p.fillRect(QRectF(0, 0, w, h), sheen)
            sprite = star_sprite(self._glint)
            src = QRectF(sprite.rect())
            for gx, gy, ph, speed in self._glints:
                a = 0.5 + 0.5 * math.sin(self._t * speed * 2 + ph * 6)
                k = 8 + 14 * a * ph
                p.setOpacity(0.15 + 0.7 * a)
                p.drawPixmap(QRectF(gx * w - k / 2, gy * h - k / 2, k, k), sprite, src)
        p.end()
