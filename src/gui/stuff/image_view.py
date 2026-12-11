from __future__ import annotations
import math
import os
import re
import threading
import urllib.request
from contextlib import suppress
from PySide6.QtCore import Qt, QEvent, QElapsedTimer, QEasingCurve, QPointF, QRect, QRectF, QSize, QSizeF, QTimer, QObject, Signal, QVariantAnimation, QAbstractAnimation
from PySide6.QtGui import QColor, QFont, QCursor, QFontMetrics, QImage, QPainter, QPainterPath, QPen, QPixmap, QPolygonF, QTransform
from PySide6.QtWidgets import QApplication, QFileDialog, QPushButton, QWidget
from qfluentwidgets import InfoBar, InfoBarPosition, isDarkTheme
from shiboken6 import isValid
from src.core.artwork import FIT, image_file, images
from src.core.playback import MpvError, MpvFrameSink
from src.core.theme import LAYOUT, animations_enabled, palette, register_theme_refresh, to_color
from src.core.translations import tr

_AA = QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
_EXTS = ('.jpg', '.jpeg', '.png', '.webp')
_ZERO = QPointF(0, 0)
_PAD = 28


_TH = [None, {}]


def _c(key: str, alpha: int | None = None) -> QColor:
    pal = palette()
    if _TH[0] is not pal:
        _TH[0], _TH[1] = pal, {}
    c = _TH[1].get((key, alpha))
    if c is None:
        c = QColor(to_color(pal[key]))
        if alpha is not None:
            c.setAlpha(alpha)
        _TH[1][(key, alpha)] = c
    return c


def _radius() -> float:
    _c('page_bg')
    r = _TH[1].get('r')
    if r is None:
        try:
            r = float(str(LAYOUT.get('card_radius', '10px')).replace('px', ''))
        except ValueError:
            r = 10.0
        _TH[1]['r'] = r
    return r


def _rounded(pm: QPixmap, w: float, h: float, radius: float, dpr: float) -> QPixmap:
    out = QPixmap(max(1, round(w * dpr)), max(1, round(h * dpr)))
    out.setDevicePixelRatio(dpr)
    out.fill(Qt.GlobalColor.transparent)
    q = QPainter(out)
    q.setRenderHints(_AA)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, w, h), radius, radius)
    q.setClipPath(path)
    q.drawPixmap(QRectF(0, 0, w, h), pm, QRectF(pm.rect()))
    q.end()
    return out


def _tilt_xf(rect: QRectF, tx: float, ty: float, k: float) -> QTransform:
    c = rect.center()
    pm = (abs(tx) + abs(ty)) / 2 or 1.0
    mag = min(1.0, math.hypot(tx, ty))
    corners = ((-1, -1, rect.topLeft()), (1, -1, rect.topRight()), (1, 1, rect.bottomRight()), (-1, 1, rect.bottomLeft()))
    src, dst = QPolygonF(), QPolygonF()
    for sx, sy, pt in corners:
        s = 1 - k * mag * ((sx * tx + sy * ty) / 2 + pm) / (2 * pm)
        src.append(pt)
        dst.append(QPointF(c.x() + (pt.x() - c.x()) * s, c.y() + (pt.y() - c.y()) * s))
    return QTransform.quadToQuad(src, dst)


class TiltMixin:
    _TILT_K = 0.07
    _TILT_RATE = 13.0

    def _tilt_init(self) -> None:
        self._tilt_on = False
        self._tcur = [0.0, 0.0]
        self._ttar = [0.0, 0.0]
        self._tc = None
        self._tilt_clock = QElapsedTimer()
        self._tilt_timer = QTimer(self)
        self._tilt_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._tilt_timer.setInterval(16)
        self._tilt_timer.timeout.connect(self._tilt_step)
        self.setMouseTracking(True)

    def _tilt_set_enabled(self, on: bool) -> None:
        self._tilt_on = bool(on)
        if not on:
            self._tilt_hide()
            self.update()

    def _tilt_target(self, pos, rect: QRectF | None = None) -> None:
        if not self._tilt_on or not animations_enabled():
            return
        r = rect or QRectF(self.rect())
        c = r.center()
        self._ttar = [max(-1.0, min(1.0, (pos.x() - c.x()) / max(1.0, r.width() / 2))),
                      max(-1.0, min(1.0, (pos.y() - c.y()) / max(1.0, r.height() / 2)))]
        self._tilt_kick()

    def _tilt_release(self) -> None:
        self._ttar = [0.0, 0.0]
        if not self._tilt_at_rest():
            self._tilt_kick()

    def _tilt_kick(self) -> None:
        if not self._tilt_timer.isActive():
            self._tilt_clock.start()
            self._tilt_timer.start()

    def _tilt_step(self) -> None:
        k = 1.0 - math.exp(-self._TILT_RATE * min(0.05, self._tilt_clock.restart() / 1000.0))
        moving = False
        for i in (0, 1):
            d = self._ttar[i] - self._tcur[i]
            if abs(d) < 0.003:
                self._tcur[i] = self._ttar[i]
            else:
                self._tcur[i] += d * k
                moving = True
        if not moving:
            self._tilt_timer.stop()
        self._tilt_update()

    def _tilt_update(self) -> None:
        self.update()

    def _tilt_at_rest(self) -> bool:
        return self._tcur[0] == 0.0 and self._tcur[1] == 0.0

    def _tilt_hide(self) -> None:
        self._tilt_timer.stop()
        self._tcur = [0.0, 0.0]
        self._ttar = [0.0, 0.0]
        self._tc = None

    def _tilt_art(self, pm, radius: float):
        key = (pm.cacheKey(), radius)
        if self._tc is None or self._tc[0] != key:
            dpr = pm.devicePixelRatio() or 1.0
            self._tc = (key, _rounded(pm, pm.width() / dpr, pm.height() / dpr, radius, dpr))
        return self._tc[1]

    def _tilt_paint(self, p: QPainter, pm, radius: float) -> None:
        rect = QRectF(self.rect())
        art = self._tilt_art(pm, radius)
        p.setRenderHints(_AA)
        if not self._tilt_at_rest():
            p.setTransform(_tilt_xf(rect, self._tcur[0], self._tcur[1], self._TILT_K))
        p.drawPixmap(rect, art, QRectF(art.rect()))


class TiltCover(TiltMixin, QWidget):
    clicked = Signal()

    def __init__(self, parent=None, placeholder: bool = False):
        super().__init__(parent)
        self._pm = QPixmap()
        self._radius = 10.0
        self._interactive = self._down = False
        self._ph = placeholder
        self._tilt_init()
        if placeholder:
            register_theme_refresh(self, self.update)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def setBorderRadius(self, tl, *_) -> None:
        self._radius = float(tl)
        self.update()

    def setImage(self, image) -> None:
        if isinstance(image, QImage):
            image = QPixmap.fromImage(image)
        self._pm = image if isinstance(image, QPixmap) else QPixmap(image or '')
        self.update()

    def clear(self) -> None:
        self.setImage(QPixmap())
        self.set_interactive(False)

    def movie(self):
        return None

    def view(self, src, title: str = '') -> None:
        open_image(src, self.window(), title, self._pm)

    def set_interactive(self, on: bool) -> None:
        self._interactive = bool(on)
        self._tilt_set_enabled(on)
        self.setCursor(Qt.CursorShape.PointingHandCursor if on else Qt.CursorShape.ArrowCursor)

    def mouseMoveEvent(self, e) -> None:
        self._tilt_target(e.position())
        super().mouseMoveEvent(e)

    def leaveEvent(self, e) -> None:
        self._tilt_release()
        super().leaveEvent(e)

    def mousePressEvent(self, e) -> None:
        self._down = self._interactive and e.button() == Qt.MouseButton.LeftButton
        e.accept()

    def mouseReleaseEvent(self, e) -> None:
        if self._down and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()
        self._down = False
        e.accept()

    def hideEvent(self, e) -> None:
        self._tilt_hide()
        super().hideEvent(e)

    def paintEvent(self, _) -> None:
        p = QPainter(self)
        if not self._pm.isNull():
            self._tilt_paint(p, self._pm, self._radius)
        elif self._ph:
            p.setRenderHints(_AA)
            path = QPainterPath()
            path.addRoundedRect(QRectF(self.rect()), self._radius, self._radius)
            p.fillPath(path, to_color(palette()['poster_fallback_bg']))
        p.end()


class _Saved(QObject):
    done = Signal(bool, str)

    def __init__(self):
        super().__init__()
        self.done.connect(self._show)

    @staticmethod
    def _show(ok: bool, text: str) -> None:
        win = QApplication.activeWindow()
        if win is None:
            return
        if ok:
            InfoBar.success(tr('lightbox.saved', default='Image saved'), text, duration=2500, position=InfoBarPosition.BOTTOM, parent=win)
        else:
            InfoBar.error(tr('lightbox.save_failed', default='Could not save image'), text, duration=4000, position=InfoBarPosition.BOTTOM, parent=win)


_saved: _Saved | None = None


def _read(path: str) -> bytes:
    with open(path, 'rb') as fh:
        return fh.read()


def _save(src: str, dest: str, fallback: QImage, saved: _Saved) -> None:
    try:
        data = b''
        with suppress(Exception):
            local = src if os.path.isfile(src) else image_file(src) if src else ''
            if local and os.path.isfile(local):
                data = _read(local)
        if not data and src.lower().startswith(('http://', 'https://')):
            req = urllib.request.Request(src, headers={'User-Agent': 'Mozilla/5.0'})
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = resp.read(64 * 1024 * 1024)
        have = ('.jpg' if data[:3] == b'\xff\xd8\xff' else '.png' if data[:8] == b'\x89PNG\r\n\x1a\n'
                else '.webp' if data[:4] == b'RIFF' and data[8:12] == b'WEBP' else '')
        if data and os.path.splitext(dest)[1].lower().replace('.jpeg', '.jpg') == have:
            with open(dest, 'wb') as fh:
                fh.write(data)
        else:
            img = QImage.fromData(data) if data else QImage()
            if img.isNull():
                img = fallback
            if img.isNull() or not img.save(dest):
                raise OSError('unsupported image format')
        saved.done.emit(True, os.path.basename(dest))
    except Exception as exc:
        saved.done.emit(False, str(exc))


class _Btn(QPushButton):
    def __init__(self, kind: str, parent=None, glass: bool = False):
        super().__init__(parent)
        self._kind, self._glass = kind, glass
        self.setFixedSize(36, 36)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def paintEvent(self, _) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        on = self.isEnabled()
        p.setPen(Qt.PenStyle.NoPen)
        if self.isDown():
            p.setBrush(_c('accent', 70))
        elif self.underMouse() and on:
            p.setBrush(_c('surface_tint_strong'))
        elif self._glass:
            p.setBrush(_c('card_bg', 225))
        else:
            p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(self.rect().adjusted(1, 1, -1, -1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        pen = QPen(_c('primary_text', 235 if on else 70), 1.8)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        cx, cy, d, k = 18, 18, 6, self._kind
        if k in ('plus', 'minus'):
            p.drawLine(cx - d, cy, cx + d, cy)
            if k == 'plus':
                p.drawLine(cx, cy - d, cx, cy + d)
        elif k == 'close':
            p.drawLine(cx - d, cy - d, cx + d, cy + d)
            p.drawLine(cx - d, cy + d, cx + d, cy - d)
        elif k == 'pause':
            p.drawLine(cx - 4, cy - 7, cx - 4, cy + 7)
            p.drawLine(cx + 4, cy - 7, cx + 4, cy + 7)
        elif k == 'play':
            p.drawPolygon(QPolygonF([QPointF(cx - 4, cy - 8), QPointF(cx + 7, cy), QPointF(cx - 4, cy + 8)]))
        elif k == 'fit':
            for sx, sy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
                x, y = cx + sx * 7, cy + sy * 7
                p.drawLine(x, y, x - sx * 4, y)
                p.drawLine(x, y, x, y - sy * 4)
        else:
            p.drawLine(cx, cy - 7, cx, cy + 3)
            p.drawLine(cx - 5, cy - 2, cx, cy + 3)
            p.drawLine(cx + 5, cy - 2, cx, cy + 3)
            p.drawLine(cx - 7, cy + 8, cx + 7, cy + 8)
        p.end()


class ImageViewer(TiltMixin, QWidget):
    finished = Signal(int)
    _DIM = 225
    _MAX = 8.0
    _TILT_K = 0.045

    def __init__(self, image_path: str, parent=None, title: str = '', pix: QPixmap | None = None):
        super().__init__(parent)
        self._path, self._title = image_path or '', title or ''
        self._pix = pix if pix is not None and not pix.isNull() else None
        self._up = self._pix is not None
        self._hires = self._closing = self._live = False
        self._t = 0.0
        self._zoom = 1.0
        self._pan = QPointF(_ZERO)
        self._drag = None
        self._z0 = self._z1 = (1.0, QPointF(_ZERO))
        self._bar = QRectF()
        self._art = self._shadow = None
        self._stg = self._bgd = None
        self._solid = False
        self._label = ''
        self._f_bar = QFont(self.font())
        self._f_bar.setPixelSize(13)
        self._f_bar.setWeight(QFont.Weight.DemiBold)
        self._f_title = QFont(self._f_bar)
        self._f_title.setPixelSize(15)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._tilt_init()
        self._tilt_on = True
        self._close = _Btn('close', self, True)
        self._out, self._in, self._fit, self._dl = (_Btn(k, self) for k in ('minus', 'plus', 'fit', 'download'))
        for b, key, text in ((self._out, 'zoom_out', 'Zoom out'), (self._in, 'zoom_in', 'Zoom in'),
                             (self._fit, 'fit', 'Fit to screen'), (self._dl, 'download', 'Download'),
                             (self._close, 'close', 'Close')):
            b.setToolTip(tr(f'lightbox.{key}', default=text))
        self._close.clicked.connect(self.close_lightbox)
        self._out.clicked.connect(lambda: self._zoom_by(1 / 1.6))
        self._in.clicked.connect(lambda: self._zoom_by(1.6))
        self._fit.clicked.connect(lambda: self._set_view(1.0, _ZERO))
        self._dl.clicked.connect(self._action)
        self._anim = self._animation(180, self._on_anim)
        self._anim.setEasingCurve(QEasingCurve.Type.OutQuint)
        self._anim.finished.connect(self._on_anim_finished)
        self._zanim = self._animation(150, self._on_zoom_anim)
        self._zanim.finished.connect(self._sync)
        self._reload = QTimer(self)
        self._reload.setSingleShot(True)
        self._reload.setInterval(120)
        self._reload.timeout.connect(self._request)
        if parent is not None:
            parent.installEventFilter(self)
            self.setGeometry(parent.rect())
            self._bgd = self._snap(parent)
        self._sync()
        register_theme_refresh(self, self._retheme)

    def _retheme(self) -> None:
        self._shadow = self._stg = None
        self.update()
        for b in (self._close, self._out, self._in, self._fit, self._dl):
            b.update()

    def _animation(self, ms: int, slot) -> QVariantAnimation:
        a = QVariantAnimation(self)
        a.setDuration(ms)
        a.setStartValue(0.0)
        a.setEndValue(1.0)
        a.setEasingCurve(QEasingCurve.Type.OutCubic)
        a.valueChanged.connect(slot)
        return a

    def _stage(self) -> QRectF:
        return QRectF(self.rect()).adjusted(48, 64, -48, -96)

    def _fit_rect(self) -> QRectF:
        s = self._stage()
        if self._pix is not None:
            dpr = self._pix.devicePixelRatio() or 1.0
            w, h = self._pix.width() / dpr, self._pix.height() / dpr
        else:
            w, h = 640.0, 360.0
        k = min(s.width() / max(1.0, w), s.height() / max(1.0, h))
        if not (self._hires or self._up):
            k = min(1.0, k)
        w, h = w * k, h * k
        c = s.center()
        return QRectF(c.x() - w / 2, c.y() - h / 2, w, h)

    def _target_rect(self) -> QRectF:
        f, z = self._fit_rect(), self._zoom
        c = f.center() + self._pan
        return QRectF(c.x() - f.width() * z / 2, c.y() - f.height() * z / 2, f.width() * z, f.height() * z)

    def _clamp(self, zoom: float, pan: QPointF) -> QPointF:
        f, s = self._fit_rect(), self._stage()
        ox, oy = max(0.0, (f.width() * zoom - s.width()) / 2), max(0.0, (f.height() * zoom - s.height()) / 2)
        return QPointF(max(-ox, min(ox, pan.x())), max(-oy, min(oy, pan.y())))

    def _set_view(self, zoom: float, pan: QPointF) -> None:
        zoom = max(1.0, min(self._MAX, zoom))
        pan = self._clamp(zoom, pan) if zoom > 1.0 else QPointF(_ZERO)
        self._zanim.stop()
        self._tilt_release()
        self._z0, self._z1 = (self._zoom, QPointF(self._pan)), (zoom, pan)
        if zoom > 1.01 and not self._hires:
            self._hires = True
            self._request()
        if animations_enabled():
            self._zanim.start()
        else:
            self._zoom, self._pan = zoom, pan
            self._label = f'{round(zoom * 100)}%'
            self._sync()
            self.update()

    def _on_zoom_anim(self, v) -> None:
        k = float(v)
        (z0, p0), (z1, p1) = self._z0, self._z1
        self._zoom = z0 + (z1 - z0) * k
        self._pan = QPointF(p0.x() + (p1.x() - p0.x()) * k, p0.y() + (p1.y() - p0.y()) * k)
        self._label = f'{round(self._zoom * 100)}%'
        self.update()

    def _zoom_by(self, factor: float, anchor=None) -> None:
        z0, p0 = self._z1 if self._zanim.state() == QAbstractAnimation.State.Running else (self._zoom, self._pan)
        z1 = max(1.0, min(self._MAX, z0 * factor))
        if z1 == z0:
            return
        f = self._fit_rect()
        c = f.center() + p0
        a = anchor if anchor is not None else c
        self._set_view(z1, QPointF(a.x() - (a.x() - c.x()) * z1 / z0, a.y() - (a.y() - c.y()) * z1 / z0) - f.center())

    def _sync(self) -> None:
        zoomed = self._zoom > 1.001
        self._out.setEnabled(zoomed)
        self._fit.setEnabled(zoomed)
        self._in.setEnabled(self._zoom < self._MAX - 0.001)
        self._label = f'{round(self._zoom * 100)}%'
        self.setCursor(Qt.CursorShape.OpenHandCursor if zoomed and self._target_rect().contains(QPointF(self.mapFromGlobal(QCursor.pos()))) else Qt.CursorShape.ArrowCursor)

    def _request(self) -> None:
        if not self._path:
            return
        s, k = self._stage(), 3 if self._hires else 1
        size = (min(4096, max(120, int(s.width() * k))), min(4096, max(120, int(s.height() * k))))
        hit = images.peek(self._path, size, FIT)
        if hit is not None and not hit.isNull():
            self._on_ready(hit)
        else:
            images.get(self._path, size, self._on_ready, mode=FIT, owner=self)

    def _on_ready(self, pix) -> None:
        if not isValid(self) or pix is None or pix.isNull():
            return
        if not self._up and self._pix is not None and pix.width() * pix.height() <= self._pix.width() * self._pix.height():
            return
        self._pix, self._up, self._art = pix, False, None
        self.update()

    def _on_anim(self, v) -> None:
        self._t = float(v)
        if self._t >= 1.0 and not self._closing:
            self._set_solid(True)
        self.update()

    def _on_anim_finished(self) -> None:
        if self._closing:
            self._end()

    def _end(self) -> None:
        self.hide()
        self._bgd = self._stg = None
        self._solid = False
        self.finished.emit(0)
        self.deleteLater()

    def close_lightbox(self) -> None:
        if self._closing:
            return
        self._closing = True
        self._set_solid(False)
        self._anim.stop()
        if not animations_enabled():
            self._end()
            return
        self._anim.setDirection(QAbstractAnimation.Direction.Backward)
        self._anim.start()

    def _action(self) -> None:
        self.download()

    def download(self) -> None:
        global _saved
        stem, ext = os.path.splitext(os.path.basename(self._path.split('?')[0].split('#')[0]))
        name = re.sub(r'[\\/:*?"<>|\r\n\t]+', ' ', self._title).strip(' .') or stem or 'image'
        ext = ext.lower() if ext.lower() in _EXTS else '.jpg'
        from src.core.config import settings
        folder = getattr(settings, 'download_dir', '') or ''
        if not os.path.isdir(folder):
            folder = os.path.join(os.path.expanduser('~'), 'Pictures')
            if not os.path.isdir(folder):
                folder = os.path.expanduser('~')
        dest, _ = QFileDialog.getSaveFileName(self.window(), tr('lightbox.save_as', default='Save image'),
                                              os.path.join(folder, name + ext), 'Images (*.jpg *.jpeg *.png *.webp)')
        if not dest:
            return
        if not os.path.splitext(dest)[1]:
            dest += ext
        if _saved is None:
            _saved = _Saved()
        fallback = self._pix.toImage() if self._pix is not None else QImage()
        threading.Thread(target=_save, args=(self._path, dest, fallback, _saved), daemon=True).start()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        if self.parentWidget():
            self.setGeometry(self.parentWidget().rect())
        self.raise_()
        self.setFocus(Qt.FocusReason.PopupFocusReason)
        if animations_enabled():
            self._set_solid(False)
            self._anim.setDirection(QAbstractAnimation.Direction.Forward)
            self._anim.start()
        else:
            self._t = 1.0
            self._set_solid(True)
        self._request()

    def hideEvent(self, e) -> None:
        self._tilt_hide()
        self._art = self._shadow = self._stg = None
        images.release(self)
        super().hideEvent(e)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._close.move(self.width() - 56, 20)
        x, y = (self.width() - 216) // 2, self.height() - 64
        self._bar = QRectF(x - 8, y - 8, 232, 52)
        for b, dx in ((self._out, 0), (self._in, 100), (self._fit, 140), (self._dl, 180)):
            b.move(x + dx, y)
        self._pan = self._clamp(self._zoom, self._pan)
        self._reload.start()

    def eventFilter(self, obj, e) -> bool:
        if e.type() == QEvent.Type.Resize and obj is self.parentWidget():
            self.setGeometry(obj.rect())
        return False

    def _tilt_update(self) -> None:
        self.update(self._target_rect().toAlignedRect().adjusted(-2, -2, 2, 2))

    def _fit_art(self, rect: QRectF, r: float) -> QPixmap:
        dpr = self.devicePixelRatioF()
        key = (self._pix.cacheKey(), rect.width(), rect.height(), r, dpr)
        if self._art is None or self._art[0] != key:
            src = self._pix
            if src.width() > rect.width() * dpr * 1.5:
                src = src.scaled(round(rect.width() * dpr), round(rect.height() * dpr), Qt.AspectRatioMode.IgnoreAspectRatio,
                                 Qt.TransformationMode.FastTransformation if self._live else Qt.TransformationMode.SmoothTransformation)
                src.setDevicePixelRatio(dpr)
            self._art = (key, _rounded(src, rect.width(), rect.height(), r, dpr))
        return self._art[1]

    def _fit_shadow(self, rect: QRectF, r: float) -> QPixmap:
        dpr, dark = self.devicePixelRatioF(), isDarkTheme()
        w, h = rect.width(), rect.height()
        key = (w, h, r, dpr, dark)
        if self._shadow is None or self._shadow[0] != key:
            k = 14
            tw, th = w + 2 * _PAD, h + 2 * _PAD
            small = QImage(int(tw // k) + 2, int(th // k) + 2, QImage.Format.Format_ARGB32_Premultiplied)
            small.fill(Qt.GlobalColor.transparent)
            fx, fy = tw / small.width(), th / small.height()
            q = QPainter(small)
            q.setRenderHints(_AA)
            q.setPen(Qt.PenStyle.NoPen)
            q.setBrush(QColor(0, 0, 0, 200 if dark else 120))
            q.drawRoundedRect(QRectF(_PAD / fx, (_PAD + 14) / fy, w / fx, h / fy), r / fx, r / fy)
            q.end()
            big = QPixmap.fromImage(small.scaled(round(tw * dpr), round(th * dpr), Qt.AspectRatioMode.IgnoreAspectRatio,
                                                 Qt.TransformationMode.SmoothTransformation))
            big.setDevicePixelRatio(dpr)
            self._shadow = (key, big)
        return self._shadow[1]

    def _set_solid(self, on: bool) -> None:
        on = bool(on) and self._bgd is not None
        if on != self._solid:
            self._solid = on
            self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, on)
            self.update()

    def _snap(self, parent):
        try:
            bg = parent.grab()
        except Exception:
            return None
        if bg.isNull():
            return None
        base = QColor(_c('page_bg'))
        base.setAlpha(255)
        out = QPixmap(bg.size())
        out.setDevicePixelRatio(bg.devicePixelRatio())
        out.fill(base)
        q = QPainter(out)
        q.drawPixmap(0, 0, bg)
        q.fillRect(QRect(0, 0, bg.width(), bg.height()), _c('page_bg', self._DIM))
        q.end()
        return out

    def _backdrop(self) -> QPixmap:
        d = self.devicePixelRatioF()
        want = QSize(round(self.width() * d), round(self.height() * d))
        if self._bgd.size() != want and not want.isEmpty():
            self._bgd = self._bgd.scaled(want, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.FastTransformation)
            self._bgd.setDevicePixelRatio(d)
            self._stg = None
        return self._bgd

    def _stage_pm(self, rect: QRectF, r: float):
        d = self.devicePixelRatioF()
        key = (rect.x(), rect.y(), rect.width(), rect.height(), r, d)
        if self._stg is None or self._stg[0] != key:
            sh = self._fit_shadow(rect, r)
            tl = rect.topLeft() - QPointF(_PAD, _PAD)
            w, h = sh.width() / d, sh.height() / d
            pm = QPixmap(sh.size())
            pm.setDevicePixelRatio(d)
            base = QColor(_c('page_bg'))
            base.setAlpha(255)
            pm.fill(base)
            q = QPainter(pm)
            q.drawPixmap(QRectF(0, 0, w, h), self._bgd, QRectF(tl.x() * d, tl.y() * d, w * d, h * d))
            q.drawPixmap(QPointF(0, 0), sh)
            q.end()
            self._stg = (key, pm, tl)
        return self._stg[1], self._stg[2]

    def _paint_chrome(self, p: QPainter, dirty) -> None:
        if dirty.intersects(self._bar.toAlignedRect()):
            bar = QPainterPath()
            bar.addRoundedRect(self._bar, 26, 26)
            p.fillPath(bar, _c('card_bg', 238))
            p.setPen(QPen(_c('surface_border'), 1))
            p.drawPath(bar)
            p.setPen(_c('primary_text', 220))
            p.setFont(self._f_bar)
            p.drawText(QRectF(self._bar.x() + 44, self._bar.y(), 64, self._bar.height()), Qt.AlignmentFlag.AlignCenter, self._label)
        if self._title:
            area = QRectF(28, 18, self.width() - 110, 40)
            if dirty.intersects(area.toAlignedRect()):
                p.setFont(self._f_title)
                p.setPen(_c('primary_text'))
                p.drawText(area, int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                           QFontMetrics(self._f_title).elidedText(self._title, Qt.TextElideMode.ElideRight, self.width() - 110))

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        p.setRenderHints(_AA)
        t, rect, zoomed, r, dirty, pm = self._t, self._target_rect(), self._zoom > 1.001, _radius(), ev.rect(), self._pix
        d = self.devicePixelRatioF()
        if not zoomed:
            rect = QRectF(round(rect.x() * d) / d, round(rect.y() * d) / d, round(rect.width() * d) / d, round(rect.height() * d) / d)
        if self._solid:
            bg = self._backdrop()
            if pm is not None and not zoomed:
                sp, tl = self._stage_pm(rect, r)
                if not QRectF(tl, QSizeF(sp.width() / d, sp.height() / d)).contains(QRectF(dirty)):
                    p.drawPixmap(0, 0, bg)
                p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
                p.drawPixmap(tl, sp)
                p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
                art = self._fit_art(rect, r)
                if self._tilt_at_rest():
                    p.drawPixmap(rect.topLeft(), art)
                else:
                    p.setTransform(_tilt_xf(rect, self._tcur[0], self._tcur[1], self._TILT_K))
                    p.drawPixmap(rect.topLeft(), art)
                    p.resetTransform()
                self._paint_chrome(p, dirty)
                p.end()
                return
            p.drawPixmap(0, 0, bg)
        else:
            p.fillRect(dirty, _c('page_bg', int(self._DIM * t)))
        p.setOpacity(t)
        path = QPainterPath()
        path.addRoundedRect(rect, r, r)
        if pm is None:
            p.fillPath(path, _c('poster_fallback_bg'))
        elif zoomed:
            clip = QPainterPath()
            clip.addRoundedRect(self._stage(), r, r)
            path = path.intersected(clip)
            p.setClipPath(path)
            p.drawPixmap(rect, pm, QRectF(pm.rect()))
            p.setClipping(False)
        else:
            c = rect.center()
            if t < 1.0:
                s = 0.94 + 0.06 * t
                p.translate(c)
                p.scale(s, s)
                p.translate(-c.x(), -c.y())
            shadow, art = self._fit_shadow(rect, r), self._fit_art(rect, r)
            p.drawPixmap(rect.topLeft() - QPointF(_PAD, _PAD), shadow)
            if not self._tilt_at_rest():
                p.setTransform(_tilt_xf(rect, self._tcur[0], self._tcur[1], self._TILT_K), True)
            p.drawPixmap(rect.topLeft(), art)
            p.resetTransform()
        self._paint_chrome(p, dirty)
        p.end()

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            if not self._target_rect().contains(e.position()) and not self._bar.contains(e.position()):
                self.close_lightbox()
            elif self._zoom > 1.001:
                self._drag = (e.position(), QPointF(self._pan))
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
        e.accept()

    def mouseReleaseEvent(self, e) -> None:
        if self._drag is not None:
            self._drag = None
            self._sync()
        e.accept()

    def mouseMoveEvent(self, e) -> None:
        pos, rect = e.position(), self._target_rect()
        if self._drag is not None:
            self._pan = self._clamp(self._zoom, self._drag[1] + (pos - self._drag[0]))
            self.update()
        elif self._zoom > 1.001:
            self.setCursor(Qt.CursorShape.OpenHandCursor if rect.contains(pos) else Qt.CursorShape.ArrowCursor)
        elif rect.contains(pos):
            self._tilt_target(pos, rect)
        else:
            self._tilt_release()
        e.accept()

    def leaveEvent(self, e) -> None:
        self._tilt_release()
        super().leaveEvent(e)

    def mouseDoubleClickEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton and self._target_rect().contains(e.position()):
            if self._zoom > 1.05:
                self._set_view(1.0, _ZERO)
            else:
                self._zoom_by(2.5, e.position())
        e.accept()

    def wheelEvent(self, e) -> None:
        if e.angleDelta().y():
            self._zoom_by(math.pow(1.0018, e.angleDelta().y()), e.position())
        e.accept()

    def keyPressEvent(self, e) -> None:
        k = e.key()
        if k == Qt.Key.Key_Escape:
            self.close_lightbox()
        elif k in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
            self._zoom_by(1.6)
        elif k in (Qt.Key.Key_Minus, Qt.Key.Key_Underscore):
            self._zoom_by(1 / 1.6)
        elif k == Qt.Key.Key_0:
            self._set_view(1.0, _ZERO)
        elif k == Qt.Key.Key_S and self._path and e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.download()
        e.accept()

    def closeEvent(self, e) -> None:
        if not self._closing:
            e.ignore()
            self.close_lightbox()
            return
        super().closeEvent(e)


class VideoViewer(ImageViewer):
    def __init__(self, video_url: str, downloader, parent=None, title: str = ''):
        super().__init__('', parent, title)
        self._url, self._downloader, self._vf = video_url, downloader, None
        self._up = self._live = True
        self._dl._kind = 'pause'
        self._dl.setToolTip(tr('lightbox.pause', default='Pause'))
        self._playing = True
        try:
            self._player = MpvFrameSink(self, max_width=min(1280, round(max(640, self.width()) * self.devicePixelRatioF())))
        except MpvError:
            self._player = None
            return
        self._player.frame_ready.connect(self._frame)
        downloader.video_ready.connect(self._on_video)
        downloader.request(video_url)

    def _on_video(self, url: str, path: str) -> None:
        if url == self._url and self._player is not None:
            self._player.load(path)
            if not self._playing:
                self._player.pause()

    def _frame(self, image: QImage) -> None:
        self._vf = image
        if self._pix is None:
            self.update()
        else:
            self._tilt_update()

    def _action(self) -> None:
        if self._player is None:
            return
        self._playing = not self._playing
        (self._player.play if self._playing else self._player.pause)()
        self._dl._kind = 'pause' if self._playing else 'play'
        self._dl.setToolTip(tr(f'lightbox.{self._dl._kind}', default=self._dl._kind.title()))
        self._dl.update()

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key.Key_Space:
            self._action()
            e.accept()
        else:
            super().keyPressEvent(e)

    def paintEvent(self, ev) -> None:
        if self._vf is not None:
            img, self._vf = self._vf, None
            if not img.isNull():
                self._pix = QPixmap.fromImage(img)
        super().paintEvent(ev)

    def _end(self) -> None:
        with suppress(TypeError, RuntimeError):
            self._downloader.video_ready.disconnect(self._on_video)
        if self._player is not None:
            self._player.close()
        super()._end()


def open_video(url, downloader, parent, title: str = '') -> VideoViewer | None:
    if not url:
        return None
    v = VideoViewer(str(url), downloader, parent, title)
    v.show()
    return v


def open_image(src, parent, title: str = '', pix: QPixmap | None = None) -> ImageViewer | None:
    if not src:
        return None
    v = ImageViewer(str(src), parent, title, pix)
    v.show()
    return v
