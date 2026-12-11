from __future__ import annotations

import gc
import math
import random
from collections import deque
from contextlib import suppress
from time import perf_counter

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, Qt, QTimer, QUrl, Slot
from PySide6.QtGui import (QBrush, QColor, QGuiApplication, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
                           QPolygonF, QRadialGradient)
from PySide6.QtWidgets import QWidget

PALETTE = ('#ff4f9a', '#ffc83d', '#35d0e0', '#7ddc57', '#a98bff', '#ff7a45', '#ffffff', '#4d8dff')
GOLD = ('#ffe08a', '#ffca28', '#fff3b0', '#ffb300', '#ffd54f')
AMBIENT = ('snow', 'stars')
ONE_SHOT = ('popper', 'gold', 'fireworks')
RECT, RIBBON, DOT, SNOW, TWINKLE, FIRE, SPARK = range(7)
LANTERN, CRESCENT, STAR4, STAR8, CRESCENT_STAR = range(5)

_TRACK = (QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.Hide, QEvent.Type.WindowStateChange)
_REF_AREA = 1100 * 740
_CELL = 6
_cache: dict = {}
_fits: dict = {}
_shades: dict = {}
_dpr = 1.0


def use_dpr(value: float) -> None:
    global _dpr
    value = max(1.0, min(4.0, round(float(value) * 4) / 4))
    if value != _dpr:
        _dpr = value
        _cache.clear()
        _fits.clear()


def idle(win, strict: bool = True) -> bool:
    if win.isMinimized() or not win.isVisible():
        return True
    return strict and QGuiApplication.applicationState() != Qt.ApplicationState.ApplicationActive


def release_sprites() -> None:
    _cache.clear()
    _fits.clear()
    _shades.clear()


def _density(w: int, h: int) -> float:
    return max(0.6, min(3.0, max(w, 1) * max(h, 1) / _REF_AREA))


def _sprite(key, w, h, draw):
    pm = _cache.get(key)
    if pm is None:
        pm = QPixmap(math.ceil(w * _dpr), math.ceil(h * _dpr))
        pm.setDevicePixelRatio(_dpr)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        draw(p)
        p.end()
        _cache[key] = pm
    return pm


def _fit(sprite: QPixmap, w: float, h: float) -> QPixmap:
    pw, ph = max(1, round(w * _dpr)), max(1, round(h * _dpr))
    key = (sprite.cacheKey(), pw, ph)
    pm = _fits.get(key)
    if pm is None:
        if len(_fits) > 400:
            _fits.clear()
        pm = QPixmap.fromImage(sprite.toImage().scaled(pw, ph, Qt.AspectRatioMode.IgnoreAspectRatio,
                                                       Qt.TransformationMode.SmoothTransformation))
        pm.setDevicePixelRatio(_dpr)
        _fits[key] = pm
    return pm


def _blit(p, pm, x, y, w, h) -> None:
    p.drawPixmap(QRectF(x, y, w, h), pm, QRectF(pm.rect()))


def _radial(d, stops):
    g = QRadialGradient(d / 2, d / 2, d / 2)
    for t, c in stops:
        g.setColorAt(t, c)
    return g


def glow_sprite(color: str = '#ffffff', d: int = 64) -> QPixmap:
    def draw(p):
        stops = []
        for t, a in ((0, 255), (.25, 150), (.6, 40), (1, 0)):
            c = QColor(color)
            c.setAlpha(a)
            stops.append((t, c))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(_radial(d, stops)))
        p.drawEllipse(0, 0, d, d)
    return _sprite(('g', color, d), d, d, draw)


def star_sprite(color: str = '#ffffff', d: int = 64) -> QPixmap:
    def draw(p):
        p.drawPixmap(0, 0, glow_sprite(color, d))
        c, r, k = d / 2, d / 2 - 2, d * .07
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 245))
        p.drawPolygon(QPolygonF([QPointF(c, c - r), QPointF(c + k, c - k), QPointF(c + r, c), QPointF(c + k, c + k),
                                 QPointF(c, c + r), QPointF(c - k, c + k), QPointF(c - r, c), QPointF(c - k, c - k)]))
    return _sprite(('s', color, d), d, d, draw)


def flake_sprite() -> QPixmap:
    def draw(p):
        c = QColor(235, 244, 255)
        stops = [(0, c), (.45, QColor(235, 244, 255, 200)), (1, QColor(235, 244, 255, 0))]
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(_radial(32, stops)))
        p.drawEllipse(0, 0, 32, 32)
    return _sprite('flake', 32, 32, draw)


def crystal_sprite() -> QPixmap:
    def draw(p):
        d = 48
        p.setPen(QPen(QColor(240, 248, 255, 235), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.translate(d / 2, d / 2)
        for _ in range(3):
            p.rotate(60)
            p.drawLine(QPointF(-d * .42, 0), QPointF(d * .42, 0))
            for s in (-1, 1):
                p.drawLine(QPointF(s * d * .26, 0), QPointF(s * d * .36, -d * .09))
                p.drawLine(QPointF(s * d * .26, 0), QPointF(s * d * .36, d * .09))
    return _sprite('crystal', 48, 48, draw)


def crescent_sprite() -> QPixmap:
    def draw(p):
        p.setOpacity(.28)
        p.drawPixmap(0, 0, glow_sprite('#e2b449', 160))
        p.setOpacity(1)
        moon, cut = QPainterPath(), QPainterPath()
        moon.addEllipse(QRectF(40, 40, 80, 80))
        cut.addEllipse(QRectF(58, 32, 76, 76))
        g = QLinearGradient(40, 40, 120, 120)
        g.setColorAt(0, QColor('#fff1b8'))
        g.setColorAt(1, QColor('#e2b449'))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(g))
        p.drawPath(moon.subtracted(cut))
    return _sprite('crescent', 160, 160, draw)


def crescent_star_sprite() -> QPixmap:
    def draw(p):
        p.drawPixmap(0, 0, crescent_sprite())
        _blit(p, star_sprite('#ffd36b'), 92, 48, 36, 36)
    return _sprite('crescent_star', 160, 160, draw)


def star8_sprite() -> QPixmap:
    def draw(p):
        d = 64
        p.setOpacity(.45)
        p.drawPixmap(0, 0, glow_sprite('#ffc94d', d))
        p.setOpacity(1)
        g = QLinearGradient(0, 0, d, d)
        g.setColorAt(0, QColor('#fff0b0'))
        g.setColorAt(1, QColor('#d99a2b'))
        p.setBrush(QBrush(g))
        p.setPen(QPen(QColor('#8a5a12'), 1.2))
        p.translate(d / 2, d / 2)
        for angle in (0, 45):
            p.save()
            p.rotate(angle)
            p.drawRect(QRectF(-d * .3, -d * .3, d * .6, d * .6))
            p.restore()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(140, 90, 20, 190))
        p.drawEllipse(QRectF(-d * .1, -d * .1, d * .2, d * .2))
    return _sprite('star8', 64, 64, draw)


def lantern_sprite() -> QPixmap:
    def draw(p):
        w = 64
        p.setOpacity(.55)
        _blit(p, glow_sprite('#ffb83d'), -14, 12, w + 28, w + 28)
        p.setOpacity(1)
        gold = QLinearGradient(0, 0, w, 0)
        for t, c in ((0, '#9c6a1c'), (.5, '#f6d57a'), (1, '#9c6a1c')):
            gold.setColorAt(t, QColor(c))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(gold)
        cap = QPainterPath()
        cap.moveTo(w * .5, 2)
        cap.lineTo(w * .72, 20)
        cap.lineTo(w * .28, 20)
        cap.closeSubpath()
        p.drawPath(cap)
        p.drawRoundedRect(QRectF(w * .22, 19, w * .56, 5), 2, 2)
        body = QPainterPath()
        body.moveTo(w * .26, 24)
        body.cubicTo(w * .02, 40, w * .02, 66, w * .26, 80)
        body.lineTo(w * .74, 80)
        body.cubicTo(w * .98, 66, w * .98, 40, w * .74, 24)
        body.closeSubpath()
        glass = QLinearGradient(0, 24, 0, 80)
        glass.setColorAt(0, QColor('#ffe9a8'))
        glass.setColorAt(.6, QColor('#ffb347'))
        glass.setColorAt(1, QColor('#d9822b'))
        p.setBrush(glass)
        p.drawPath(body)
        p.setBrush(QColor(120, 60, 10, 170))
        for x in (w * .36, w * .5, w * .64):
            p.drawRoundedRect(QRectF(x - 1, 26, 2, 52), 1, 1)
        p.setBrush(gold)
        p.drawRoundedRect(QRectF(w * .24, 79, w * .52, 6), 2, 2)
        p.drawEllipse(QRectF(w * .5 - 3, 86, 6, 6))
    return _sprite('lantern', 64, 100, draw)


def _shade(color: QColor, level: int) -> QColor:
    key = (color.rgb(), level)
    c = _shades.get(key)
    if c is None:
        c = _shades[key] = color.lighter(100 + level * 11) if level >= 0 else color.darker(100 - level * 11)
    return c


class _Particle:
    __slots__ = ('x', 'y', 'vx', 'vy', 'size', 'rot', 'vrot', 'flip', 'vflip', 'color', 'name', 'kind', 'life',
                 'alpha', 'trail', 'crystal')

    def __init__(self, x, y, vx, vy, size, kind, color=None, alpha=1.0, vrot=None, vflip=None, crystal=False):
        self.x, self.y, self.vx, self.vy, self.size, self.kind = x, y, vx, vy, size, kind
        self.rot = random.random() * 6.28
        self.vrot = random.uniform(-.25, .25) if vrot is None else vrot
        self.flip = random.random() * 6.28
        self.vflip = random.uniform(.15, .4) if vflip is None else vflip
        self.color = color
        self.name = color.name() if color is not None else ''
        self.life = 1.0
        self.alpha = alpha
        self.trail = deque(maxlen=7) if kind == FIRE else None
        self.crystal = crystal


class _Hanger:
    __slots__ = ('xf', 'length', 'kind', 'phase', 'size', 'speed')

    def __init__(self, xf, length, kind, phase, size, speed):
        self.xf, self.length, self.kind, self.phase, self.size, self.speed = xf, length, kind, phase, size, speed


class OccasionOverlay(QWidget):
    def __init__(self, parent, settings, native: bool | None = None) -> None:
        win = bool(native)
        super().__init__(parent, (Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                                  | Qt.WindowType.WindowTransparentForInput
                                  | Qt.WindowType.WindowDoesNotAcceptFocus) if win and parent else Qt.WindowType.Widget)
        self._win = bool(win and parent)
        self._s = settings
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        if self._win:
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
            self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._settle = QTimer(self)
        self._settle.setSingleShot(True)
        self._settle.setInterval(200)
        self._settle.timeout.connect(self._adapt_to_size)
        self._mode = self._oid = self._finished = ''
        self._once = False
        self._parts: list[_Particle] = []
        self._hangers: list[_Hanger] = []
        self._pops: list[list] = []
        self._age = self._last = self._flash = self._g = self._sway = self._snow_density = 0.0
        self._f = 1.0
        self._op = self._drag = 1.0
        self._burst, self._bursts, self._garland_h = -1, 4, 0
        self._media = self._qt = self._qt_out = None
        self._mpv_failed = False
        self._sound = False
        self._gc_off = self._armed = False
        self.hide()
        if parent is not None:
            parent.installEventFilter(self)
            parent.window().installEventFilter(self)

    def setGeometry(self, *a) -> None:
        if self._win and self.parentWidget() is not None:
            self._sync()
        else:
            super().setGeometry(*a)

    def _sync(self) -> None:
        p = self.parentWidget()
        super().setGeometry(QRect(p.mapToGlobal(QPoint(0, 0)), p.size()) if self._win else p.rect())

    def _warm(self, mode: str) -> None:
        if mode in ('popper', 'fireworks'):
            for c in PALETTE:
                glow_sprite(c)
            glow_sprite('#ffd27a')
        if mode in ('popper', 'gold'):
            for c in GOLD:
                star_sprite(c)
        if mode == 'snow':
            flake_sprite()
            crystal_sprite()
        elif mode == 'stars':
            for fn in (lantern_sprite, crescent_star_sprite, star8_sprite):
                fn()
            star_sprite('#ffd36b')

    def launch(self) -> None:
        from . import current, sound_path
        o = current(self._s)
        if o is None:
            return
        self._finished = ''
        path = sound_path(o[0])
        if path and getattr(self._s, 'sfx_volume', 25) > 0:
            self._play(path)
            QTimer.singleShot(90, lambda: self._start(o[2], o[0]))
        else:
            self._start(o[2], o[0])

    def refresh(self) -> None:
        from . import current
        o = current(self._s)
        if o is None or not self._animated() or (o[2] in AMBIENT and not self._ambient()):
            self._stop()
        elif o[2] != self._mode and o[0] != self._finished:
            self._start(o[2], o[0])

    def _animated(self) -> bool:
        return bool(getattr(self._s, 'animations_enabled', True))

    def _ambient(self) -> bool:
        return bool(getattr(self._s, 'occasions_ambient', True))

    def _release_media(self) -> None:
        for obj in (self._media, self._qt):
            with suppress(Exception):
                obj.stop()

    @Slot(str)
    def _on_media_state(self, state: str) -> None:
        if state == 'playing':
            self._sound = True
        elif state == 'stopped' and self._sound:
            self._sound = False
            QTimer.singleShot(400, self._drop_audio)

    def _drop_audio(self) -> None:
        if self._sound or (self._once and self._mode):
            return
        media, qt, out, self._media, self._qt, self._qt_out = self._media, self._qt, self._qt_out, None, None, None
        for obj in (media, qt, out):
            if obj is not None:
                with suppress(Exception):
                    obj.stop()
                with suppress(Exception):
                    getattr(obj, 'close', lambda: None)()
                with suppress(Exception):
                    obj.deleteLater()

    def _play(self, path: str) -> None:
        volume = max(0, min(100, int(getattr(self._s, 'sfx_volume', 25)))) / 100
        if not self._mpv_failed:
            try:
                if self._media is None:
                    from src.core.playback import MpvPlayer
                    self._media = MpvPlayer(self)
                    self._media.state_changed.connect(self._on_media_state)
                self._sound = False
                self._media.set_volume(volume)
                self._media.load(path)
                return
            except Exception:
                self._mpv_failed = True
        try:
            if self._qt is None:
                from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
                self._qt_out = QAudioOutput(self)
                self._qt = QMediaPlayer(self)
                self._qt.setAudioOutput(self._qt_out)
                self._qt.mediaStatusChanged.connect(
                    lambda st: st == QMediaPlayer.MediaStatus.EndOfMedia and QTimer.singleShot(400, self._drop_audio))
            self._qt_out.setVolume(volume)
            self._qt.setSource(QUrl.fromLocalFile(path))
            self._qt.play()
        except Exception:
            pass

    def _start(self, mode: str, oid: str = '') -> None:
        parent = self.parentWidget()
        if parent is None or not self._animated() or (mode in AMBIENT and not self._ambient()):
            return
        self._sync()
        use_dpr(self.devicePixelRatioF())
        self._warm(mode)
        self._mode, self._oid, self._once = mode, oid, mode in ONE_SHOT
        self._parts, self._hangers, self._pops = [], [], []
        self._age = self._last = self._flash = self._snow_density = 0.0
        self._burst = -1
        self._op, self._g, self._drag, self._sway = 1.0, 0.0, 1.0, 0.0
        w, h = max(self.width(), 1), max(self.height(), 1)
        spawn = {'popper': self._spawn_popper, 'gold': self._spawn_gold, 'snow': self._spawn_snow,
                 'stars': self._spawn_garland}.get(mode)
        if spawn:
            spawn(w, h)
        elif mode == 'fireworks':
            self._op = 0.8
            self._bursts = max(3, min(7, round(w / 380)))
        self._timer.setTimerType(Qt.TimerType.PreciseTimer if self._once else Qt.TimerType.CoarseTimer)
        self._timer.setInterval(16 if self._once else 33)
        self._f = 1.0
        if self._once and gc.isenabled():
            gc.freeze()
            gc.disable()
            self._gc_off = True
        self._armed = False
        self.show()
        self.raise_()
        QTimer.singleShot(30, self._begin)

    def _begin(self) -> None:
        if self._mode:
            self._armed, self._last = True, 0.0
            self._timer.start()

    def _stop(self) -> None:
        self._timer.stop()
        self._settle.stop()
        self._parts, self._hangers, self._pops = [], [], []
        self._flash = 0.0
        self._mode = ''
        release_sprites()
        if self._gc_off:
            self._gc_off = False
            gc.unfreeze()
            gc.enable()
        self.hide()

    def _finish(self) -> None:
        self._finished = self._oid
        self._stop()
        QTimer.singleShot(400, self._drop_audio)

    def eventFilter(self, obj, event) -> bool:
        t = event.type()
        if not self._mode or t not in _TRACK:
            return False
        if self._win:
            w = self.parentWidget().window()
            if w.isVisible() and not w.isMinimized():
                self._sync()
                if not self.isVisible():
                    self.show()
            elif self.isVisible():
                self.hide()
        elif t == QEvent.Type.Resize and obj is self.parentWidget() and self.isVisible():
            self._sync()
        return False

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        if self._mode in AMBIENT:
            self._settle.start()

    def _adapt_to_size(self) -> None:
        w, h = max(self.width(), 1), max(self.height(), 1)
        if self._mode == 'snow':
            wanted = _density(w, h)
            if wanted > self._snow_density * 1.25:
                self._add_snow(w, h, wanted - self._snow_density)
                self._snow_density = wanted
            elif wanted < self._snow_density * .6:
                del self._parts[max(8, int(len(self._parts) * wanted / self._snow_density)):]
                self._snow_density = wanted
        elif self._mode == 'stars' and abs(max(6, int(w / 58)) - len(self._hangers)) >= 2:
            op, age = self._op, self._age
            self._spawn_garland(w, h)
            self._op, self._age = op, age
        self.update()

    def _spawn_popper(self, w, h) -> None:
        self._g, self._drag, self._sway, self._flash = 0.85, 0.984, 0.25, 1.0
        u = h / 900
        spread = max(1.0, min(2.0, w / (1.6 * h)))
        dens = min(2.0, _density(w, h) ** .5)
        for i in range(int(180 * dens)):
            left = i % 2 == 0
            a = math.radians(random.uniform(50, 84) if left else random.uniform(96, 130))
            v = random.uniform(30, 62) * u
            kind = (RECT, RECT, RECT, RIBBON, RIBBON, DOT)[i % 6]
            size = random.uniform(10, 16) if kind == DOT else random.uniform(11, 20)
            self._parts.append(_Particle(w * (0.02 if left else 0.98), h + 6, math.cos(a) * v * spread,
                                         -math.sin(a) * v, size, kind, QColor(random.choice(PALETTE))))
        for i in range(int(36 * dens)):
            left = i % 2 == 0
            a = math.radians(random.uniform(55, 85) if left else random.uniform(95, 125))
            v = random.uniform(20, 44) * u
            self._parts.append(_Particle(w * (0.02 if left else 0.98), h, math.cos(a) * v * spread, -math.sin(a) * v,
                                         random.uniform(26, 44), SPARK, QColor(random.choice(GOLD)), vrot=0))

    def _spawn_gold(self, w, h) -> None:
        self._op, self._sway = 0.8, 0.5
        r = random.random
        k = min(2.5, _density(w, h) ** .7)
        for _ in range(int(46 * k)):
            self._parts.append(_Particle(r() * w, -r() * h * .5, random.uniform(-.4, .4), random.uniform(1.6, 3.4),
                                         random.uniform(14, 28), TWINKLE, QColor(random.choice(GOLD)),
                                         vflip=random.uniform(.1, .3)))
        for _ in range(int(40 * k)):
            self._parts.append(_Particle(r() * w, -r() * h * .5, random.uniform(-.5, .5), random.uniform(1.8, 3.6),
                                         random.uniform(7, 12), RIBBON, QColor(random.choice(GOLD))))

    def _spawn_snow(self, w, h) -> None:
        self._op = 0.85
        self._snow_density = _density(w, h)
        self._add_snow(w, h, self._snow_density)

    def _add_snow(self, w, h, scale: float) -> None:
        white = QColor('#ffffff')
        for lo, hi, vlo, vhi, alpha, n in ((4, 7, .7, 1.3, .35, 28), (8, 13, 1.4, 2.2, .5, 18), (15, 26, 2.6, 3.6, .22, 7)):
            for _ in range(round(n * scale)):
                crystal = 8 <= lo and hi < 20 and random.random() < .22
                self._parts.append(_Particle(random.random() * w, random.random() * h, random.uniform(-.3, .3),
                                             random.uniform(vlo, vhi), random.uniform(lo, hi) * (1.6 if crystal else 1),
                                             SNOW, white, alpha, vrot=random.uniform(.02, .06), crystal=crystal))

    def _spawn_garland(self, w, h) -> None:
        self._op = 0.0
        self._age = 0.0
        count = max(6, int(w / 58))
        sizes = {LANTERN: (17, 27), CRESCENT: (11, 18), STAR4: (9, 15), STAR8: (11, 19), CRESCENT_STAR: (12, 20)}
        kinds = (LANTERN, LANTERN, CRESCENT, CRESCENT, STAR4, STAR8, STAR8, CRESCENT_STAR, CRESCENT_STAR)
        self._hangers = []
        for i in range(count):
            kind = random.choice(kinds)
            self._hangers.append(_Hanger((i + .5 + random.uniform(-.3, .3)) / count, random.uniform(8, 50), kind,
                                         random.random() * 6, random.uniform(*sizes[kind]), random.uniform(.6, 1.4)))
        self._garland_h = int(26 + max(hg.length + hg.size * 2.4 for hg in self._hangers))

    def _burst_at(self, w, h) -> None:
        u = h / 900
        cx, cy = random.uniform(.2, .8) * w, random.uniform(.14, .42) * h
        colors = random.sample(PALETTE, 2)
        rings = {'peony': [(64, 3.2, 8.5)], 'ring': [(54, 6.6, 6.8)],
                 'double': [(40, 3.4, 3.7), (56, 6.8, 7.0)]}[random.choice(('peony', 'peony', 'ring', 'double'))]
        for ri, (count, lo, hi) in enumerate(rings):
            for i in range(count):
                a = i / count * math.tau + random.uniform(-.05, .05) + ri * .12
                v = random.uniform(lo, hi) * u * 1.4
                self._parts.append(_Particle(cx, cy, math.cos(a) * v, math.sin(a) * v, random.uniform(10, 16), FIRE,
                                             QColor(colors[(i + ri) % 2])))
        self._pops.append([cx, cy, 1.0, colors[0]])

    @staticmethod
    def _bounds(q) -> tuple[float, float, float, float]:
        m = q.size * 1.3 + 6
        if q.trail:
            xs = [t[0] for t in q.trail] + [q.x]
            ys = [t[1] for t in q.trail] + [q.y]
            return min(xs) - m, min(ys) - m, max(xs) + m, max(ys) + m
        return q.x - m, q.y - m, q.x + m, q.y + m

    @staticmethod
    def _mark(cells: set, box, w: int, h: int) -> None:
        x0, y0, x1, y1 = box
        if x1 < 0 or y1 < 0 or x0 >= w or y0 >= h:
            return
        for cy in range(max(int(y0) >> _CELL, 0), min(int(y1) >> _CELL, (h - 1) >> _CELL) + 1):
            for cx in range(max(int(x0) >> _CELL, 0), min(int(x1) >> _CELL, (w - 1) >> _CELL) + 1):
                cells.add((cx, cy))

    def _tick(self) -> None:
        parent = self.parentWidget()
        if parent is None or idle(parent.window(), not self._once):
            self._last = 0.0
            return
        now = perf_counter()
        raw = min(3.0, (now - self._last) / 0.0333) if self._last else 0.5
        self._last = now
        self._f = self._f * .6 + raw * .4
        self._step(self._f)

    def _step(self, f: float) -> None:
        w, h = self.width(), self.height()
        self._age += f
        self._flash = max(0.0, self._flash - 0.05 * f)
        if self._mode == 'stars':
            self._op = min(1.0, self._age / 45)
            for hg in self._hangers:
                hg.phase += 0.016 * hg.speed * f
        drag = self._drag ** f
        cells: set = set()
        mark, bounds = self._mark, self._bounds
        track = not (self._win and self._once)
        alive = []
        for q in self._parts:
            k = q.kind
            if track:
                mark(cells, bounds(q), w, h)
            if k <= DOT:
                q.vx *= drag
                q.vy += self._g * f
                if self._g and q.vy > 0:
                    q.vy *= drag
                q.x += (q.vx + math.sin(q.rot) * self._sway * (1 + k)) * f
                q.y += q.vy * f
                q.rot += q.vrot * f
                q.flip += q.vflip * f
                if q.y > h + 40 and self._age > 8:
                    continue
            elif k == SNOW:
                q.rot += q.vrot * f
                q.x += (q.vx + math.sin(q.rot) * .5) * f
                q.y += q.vy * f
                if q.y > h + 30:
                    q.y, q.x = -30, random.random() * w
                if q.x > w + 30:
                    q.x = -30
                elif q.x < -30:
                    q.x = w + 30
            elif k == TWINKLE:
                q.flip += q.vflip * f
                q.x += (q.vx + math.sin(q.flip) * .4) * f
                q.y += q.vy * f
                if q.y > h + 30:
                    continue
            elif k == FIRE:
                q.trail.append((q.x, q.y))
                q.vx *= 0.972 ** f
                q.vy = q.vy * 0.972 ** f + 0.11 * f
                q.x += q.vx * f
                q.y += q.vy * f
                q.life -= 0.017 * f
                if q.life <= 0:
                    continue
            else:
                q.vx *= 0.97 ** f
                q.vy *= 0.97 ** f
                q.x += q.vx * f
                q.y += q.vy * f
                q.life -= 0.05 * f
                if q.life <= 0:
                    continue
            if track:
                mark(cells, bounds(q), w, h)
            alive.append(q)
        self._parts = alive
        d = h * .5
        pops = []
        for pop in self._pops:
            if track:
                mark(cells, (pop[0] - d / 2, pop[1] - d / 2, pop[0] + d / 2, pop[1] + d / 2), w, h)
            pop[2] -= 0.07 * f
            if pop[2] > 0:
                pops.append(pop)
        self._pops = pops
        if self._mode == 'fireworks':
            n = int(self._age // 26)
            if n != self._burst and n < self._bursts:
                self._burst = n
                self._burst_at(w, h)
        if (self._once and not alive and self._flash <= 0 and not pops
                and (self._mode != 'fireworks' or self._burst >= self._bursts - 1)):
            self._finish()
        elif self._flash > 0 or not track:
            self.update()
        elif self._hangers:
            self.update(0, 0, w, self._garland_h)
        else:
            for cx, cy in cells:
                self.update(cx << _CELL, cy << _CELL, 1 << _CELL, 1 << _CELL)

    def hideEvent(self, e) -> None:
        self._timer.stop()
        super().hideEvent(e)

    def showEvent(self, e) -> None:
        if self._mode and self._armed:
            self._timer.start()
        super().showEvent(e)

    def paintEvent(self, _e) -> None:
        if not (self._parts or self._flash or self._hangers or self._pops):
            return
        use_dpr(self.devicePixelRatioF())
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        op, w, h = self._op, self.width(), self.height()
        if self._flash > 0:
            d = h * 1.1
            glow = glow_sprite('#ffd27a')
            p.setOpacity(0.4 * self._flash * op)
            for x in (0, w):
                _blit(p, glow, x - d / 2, h - d / 2, d, d)
        if self._pops:
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
            d = h * .5
            for x, y, life, color in self._pops:
                p.setOpacity(op * life * life * .55)
                _blit(p, glow_sprite(color), x - d / 2, y - d / 2, d, d)
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        if self._hangers:
            self._paint_garland(p, w, op)
        flake = flake_sprite()
        for q in self._parts:
            k, s = q.kind, q.size
            if q.x < -50 or q.x > w + 50 or q.y < -50 or q.y > h + 50:
                continue
            if k <= DOT:
                self._paint_confetti(p, q, op)
            elif k == SNOW:
                p.setOpacity(op * q.alpha)
                if q.crystal:
                    p.save()
                    p.translate(q.x, q.y)
                    p.rotate(math.degrees(q.rot))
                    _blit(p, crystal_sprite(), -s / 2, -s / 2, s, s)
                    p.restore()
                else:
                    _blit(p, flake, q.x - s / 2, q.y - s / 2, s, s)
            elif k == TWINKLE:
                a = 0.15 + 0.85 * (0.5 + 0.5 * math.sin(q.flip))
                s *= 0.65 + 0.5 * a
                p.setOpacity(op * a)
                _blit(p, star_sprite(q.name), q.x - s / 2, q.y - s / 2, s, s)
            elif k == FIRE:
                self._paint_spark_trail(p, q, op)
            else:
                p.setOpacity(op * q.life)
                _blit(p, star_sprite(q.name), q.x - s / 2, q.y - s / 2, s, s)
        p.end()

    @staticmethod
    def _paint_confetti(p, q, op) -> None:
        fl, size = math.cos(q.flip), q.size
        p.setOpacity(op * 0.95)
        p.save()
        p.translate(q.x, q.y)
        p.rotate(math.degrees(q.rot))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_shade(q.color, int(fl * 4)))
        if q.kind == RECT:
            rect = QRectF(-size / 2, -size * .3, size, size * .6) if abs(fl) > .15 else QRectF(-size / 2, -.5, size, 1)
            p.drawRoundedRect(rect, 1.5, 1.5)
        elif q.kind == RIBBON:
            wv = size * .35 * max(abs(fl), .2)
            p.drawRoundedRect(QRectF(-wv / 2, -size * 1.1, wv, size * 2.2), wv / 2, wv / 2)
        else:
            p.drawEllipse(QRectF(-size * .3, -size * .3, size * .6, size * .6 * max(abs(fl), .35)))
        p.restore()

    @staticmethod
    def _paint_spark_trail(p, q, op) -> None:
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
        pts = [*q.trail]
        n = len(pts)
        p.setPen(QPen(q.color, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        for i in range(1, n):
            p.setOpacity(op * q.life * i / n * 0.7)
            p.drawLine(QPointF(*pts[i - 1]), QPointF(*pts[i]))
        p.setOpacity(op * q.life)
        _blit(p, glow_sprite(q.name), q.x - q.size / 2, q.y - q.size / 2, q.size, q.size)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)

    def _paint_garland(self, p, w, op) -> None:
        gold = QColor('#e2b449')
        sag = lambda x: 8 + 6 * math.sin(x * 0.013)
        p.setOpacity(0.4 * op)
        p.setPen(QPen(gold, 1))
        p.drawPolyline([QPointF(x, sag(x)) for x in range(0, w + 12, 12)])
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(gold)
        for x in range(10, w, 26):
            p.drawEllipse(QPointF(x, sag(x)), 1.4, 1.4)
        for hg in self._hangers:
            x, size, kind = hg.xf * w, hg.size, hg.kind
            p.save()
            p.translate(x, sag(x))
            p.rotate(math.sin(hg.phase) * 4)
            p.setOpacity(0.45 * op)
            p.setPen(QPen(gold, 1))
            p.drawLine(QPointF(0, 0), QPointF(0, hg.length))
            p.translate(0, hg.length)
            p.setOpacity(0.92 * op * ((0.88 + 0.12 * math.sin(hg.phase * 2.3)) if kind == LANTERN else 1))
            if kind == LANTERN:
                pm, at = _fit(lantern_sprite(), size, size * 100 / 64), QPointF(-size / 2, 0)
            elif kind in (CRESCENT, CRESCENT_STAR):
                pm = _fit(crescent_sprite() if kind == CRESCENT else crescent_star_sprite(), size * 2, size * 2)
                at = QPointF(-size, -size * .55)
            else:
                pm = _fit(star8_sprite() if kind == STAR8 else star_sprite('#ffd36b'), size, size)
                at = QPointF(-size / 2, 0)
            p.drawPixmap(at, pm)
            p.restore()
