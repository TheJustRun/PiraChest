from __future__ import annotations

import math
import random
import time

from PySide6.QtCore import Qt, QPointF, QRectF, QTimer
from PySide6.QtGui import (QBrush, QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF,
                           QRadialGradient)
from PySide6.QtWidgets import QWidget

PALETTE = ('#ff4f9a', '#ffc83d', '#35d0e0', '#7ddc57', '#a98bff', '#ff7a45', '#ffffff', '#4d8dff')
GOLD = ('#ffe08a', '#ffca28', '#fff3b0', '#ffb300', '#ffd54f')
AMBIENT = ('snow', 'stars')
RECT, RIBBON, DOT, SNOW, TWINKLE, FIRE, SPARK = range(7)
LANTERN, CRESCENT, STAR4, STAR8, CRESCENT_STAR = range(5)

_cache: dict = {}
_shades: dict = {}


def _sprite(key, w, h, draw):
    pm = _cache.get(key)
    if pm is None:
        pm = QPixmap(w, h)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        draw(p)
        p.end()
        _cache[key] = pm
    return pm


def _radial(d, stops):
    g = QRadialGradient(d / 2, d / 2, d / 2)
    for t, color in stops:
        g.setColorAt(t, color)
    return g


def glow_sprite(color: str = '#ffffff', d: int = 64) -> QPixmap:
    def draw(p):
        c = QColor(color)
        stops = []
        for t, a in ((0, 255), (.25, 150), (.6, 40), (1, 0)):
            cc = QColor(c)
            cc.setAlpha(a)
            stops.append((t, cc))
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
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(_radial(32, [(0, QColor(235, 244, 255, 255)), (.45, QColor(235, 244, 255, 200)),
                                       (1, QColor(235, 244, 255, 0))])))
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
        moon = QPainterPath()
        moon.addEllipse(QRectF(40, 40, 80, 80))
        cut = QPainterPath()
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
        star = star_sprite('#ffd36b')
        p.drawPixmap(QRectF(92, 48, 36, 36), star, QRectF(star.rect()))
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
        p.drawPixmap(QRectF(-14, 12, w + 28, w + 28), glow_sprite('#ffb83d'), QRectF(0, 0, 64, 64))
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
        c = color.lighter(100 + level * 11) if level >= 0 else color.darker(100 - level * 11)
        _shades[key] = c
    return c


class _Particle:
    __slots__ = ('x', 'y', 'vx', 'vy', 'size', 'rot', 'vrot', 'flip', 'vflip', 'color', 'name', 'kind', 'life',
                 'alpha', 'trail', 'crystal')

    def __init__(self, x, y, vx, vy, size, kind, color=None, alpha=1.0, vrot=None, vflip=None, crystal=False):
        r = random.random
        self.x, self.y, self.vx, self.vy, self.size, self.kind = x, y, vx, vy, size, kind
        self.rot = r() * 6.28
        self.vrot = random.uniform(-.25, .25) if vrot is None else vrot
        self.flip = r() * 6.28
        self.vflip = random.uniform(.15, .4) if vflip is None else vflip
        self.color = color
        self.name = color.name() if color is not None else ''
        self.life = 1.0
        self.alpha = alpha
        self.trail = [] if kind == FIRE else None
        self.crystal = crystal


class _Hanger:
    __slots__ = ('xf', 'length', 'kind', 'phase', 'size', 'speed')

    def __init__(self, xf, length, kind, phase, size, speed):
        self.xf, self.length, self.kind, self.phase, self.size, self.speed = xf, length, kind, phase, size, speed


class OccasionOverlay(QWidget):
    def __init__(self, parent, settings) -> None:
        super().__init__(parent)
        self._s = settings
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._tick)
        self._mode = ''
        self._once = False
        self._parts: list[_Particle] = []
        self._hangers: list[_Hanger] = []
        self._age = 0.0
        self._last = 0.0
        self._t0 = 0.0
        self._flash = 0.0
        self._op = 1.0
        self._g = 0.0
        self._drag = 1.0
        self._sway = 0.0
        self._burst = -1
        self._media = None
        self.hide()

    def launch(self) -> None:
        from . import current, sound_path
        o = current(self._s)
        if o is None:
            return
        path = sound_path(o[0])
        if path and getattr(self._s, 'sfx_volume', 25) > 0:
            self._play(path)
        self._start(o[2])

    def refresh(self) -> None:
        from . import current
        o = current(self._s)
        if o is None or (o[2] in AMBIENT and not self._ambient()):
            self._stop()
        elif o[2] != self._mode:
            self._start(o[2])

    def _ambient(self) -> bool:
        return bool(getattr(self._s, 'occasions_ambient', True))

    def _play(self, path: str) -> None:
        try:
            from src.core.playback import MpvPlayer
            volume = max(0, min(100, int(self._s.sfx_volume))) / 100
            self._media = MpvPlayer(self)
            self._media.set_volume(volume)
            self._media.load(path)
        except Exception:
            self._media = None

    def _start(self, mode: str) -> None:
        if not getattr(self._s, 'animations_enabled', True) or (mode in AMBIENT and not self._ambient()):
            return
        parent = self.parentWidget()
        if parent is None:
            return
        self.setGeometry(parent.rect())
        self._mode = mode
        self._parts = []
        self._hangers = []
        self._age = self._last = self._flash = 0.0
        self._burst = -1
        self._once = mode in ('popper', 'gold', 'fireworks')
        self._t0 = time.perf_counter()
        w, h = max(self.width(), 1), max(self.height(), 1)
        spawn = {'popper': self._spawn_popper, 'gold': self._spawn_gold, 'snow': self._spawn_snow,
                 'stars': self._spawn_garland}.get(mode)
        self._op, self._g, self._drag, self._sway = 1.0, 0.0, 1.0, 0.0
        if spawn:
            spawn(w, h)
        elif mode == 'fireworks':
            self._op = 0.8
        self._timer.setInterval(16 if self._once else 50 if mode == 'stars' else 33)
        self.show()
        self.raise_()
        self._timer.start()

    def _spawn_popper(self, w, h) -> None:
        self._op, self._g, self._drag, self._sway, self._flash = 1.0, 0.85, 0.984, 0.25, 1.0
        u = h / 900
        for i in range(180):
            left = i % 2 == 0
            a = math.radians(random.uniform(50, 84) if left else random.uniform(96, 130))
            v = random.uniform(30, 62) * u
            kind = (RECT, RECT, RECT, RIBBON, RIBBON, DOT)[i % 6]
            size = random.uniform(10, 16) if kind == DOT else random.uniform(11, 20)
            self._parts.append(_Particle(w * (0.02 if left else 0.98), h + 6, math.cos(a) * v, -math.sin(a) * v,
                                         size, kind, QColor(random.choice(PALETTE))))
        for i in range(36):
            left = i % 2 == 0
            a = math.radians(random.uniform(55, 85) if left else random.uniform(95, 125))
            v = random.uniform(20, 44) * u
            self._parts.append(_Particle(w * (0.02 if left else 0.98), h, math.cos(a) * v, -math.sin(a) * v,
                                         random.uniform(26, 44), SPARK, QColor(random.choice(GOLD)), vrot=0))

    def _spawn_gold(self, w, h) -> None:
        self._op, self._sway = 0.8, 0.5
        r = random.random
        for _ in range(46):
            self._parts.append(_Particle(r() * w, -r() * h * .5, random.uniform(-.4, .4), random.uniform(1.6, 3.4),
                                         random.uniform(14, 28), TWINKLE, QColor(random.choice(GOLD)),
                                         vflip=random.uniform(.1, .3)))
        for _ in range(40):
            self._parts.append(_Particle(r() * w, -r() * h * .5, random.uniform(-.5, .5), random.uniform(1.8, 3.6),
                                         random.uniform(7, 12), RIBBON, QColor(random.choice(GOLD))))

    def _spawn_snow(self, w, h) -> None:
        self._op = 0.85
        white = QColor('#ffffff')
        for lo, hi, vlo, vhi, alpha, n in ((4, 7, .7, 1.3, .35, 28), (8, 13, 1.4, 2.2, .5, 18), (15, 26, 2.6, 3.6, .22, 7)):
            for _ in range(n):
                crystal = 8 <= lo and hi < 20 and random.random() < .22
                self._parts.append(_Particle(random.random() * w, random.random() * h, random.uniform(-.3, .3),
                                             random.uniform(vlo, vhi), random.uniform(lo, hi) * (1.6 if crystal else 1),
                                             SNOW, white, alpha, vrot=random.uniform(.02, .06), crystal=crystal))

    def _spawn_garland(self, w, h) -> None:
        self._op = 0.0
        count = max(6, int(w / 58))
        sizes = {LANTERN: (17, 27), CRESCENT: (11, 18), STAR4: (9, 15), STAR8: (11, 19), CRESCENT_STAR: (12, 20)}
        kinds = (LANTERN, LANTERN, CRESCENT, CRESCENT, STAR4, STAR8, STAR8, CRESCENT_STAR, CRESCENT_STAR)
        for i in range(count):
            kind = random.choice(kinds)
            self._hangers.append(_Hanger((i + .5 + random.uniform(-.3, .3)) / count, random.uniform(8, 50), kind,
                                         random.random() * 6, random.uniform(*sizes[kind]), random.uniform(.6, 1.4)))

    def _stop(self) -> None:
        self._timer.stop()
        self._parts = []
        self._hangers = []
        self._mode = ''
        self.hide()

    def _burst_at(self, w, h) -> None:
        u = h / 900
        cx, cy = random.uniform(.2, .8) * w, random.uniform(.14, .42) * h
        colors = random.sample(PALETTE, 2)
        for i in range(64):
            a = i / 64 * math.tau + random.uniform(-.05, .05)
            v = random.uniform(3.2, 8.5) * u * 1.4
            self._parts.append(_Particle(cx, cy, math.cos(a) * v, math.sin(a) * v, random.uniform(10, 16), FIRE,
                                         QColor(colors[i % 2])))

    def _tick(self) -> None:
        if not self._once and not self.window().isActiveWindow():
            self._last = 0.0
            return
        now = time.perf_counter()
        f = min(3.0, (now - self._last) / 0.0333) if self._last else 0.5
        self._last = now
        w, h = self.width(), self.height()
        self._age += f
        self._flash = max(0.0, self._flash - 0.05 * f)
        if self._mode == 'stars':
            self._op = min(1.0, (now - self._t0) / 1.5)
            for hg in self._hangers:
                hg.phase += 0.016 * hg.speed * f
        drag = self._drag ** f
        alive = []
        for q in self._parts:
            k = q.kind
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
                if len(q.trail) > 7:
                    q.trail.pop(0)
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
            alive.append(q)
        self._parts = alive
        if self._mode == 'fireworks':
            n = int(self._age // 26)
            if n != self._burst and n < 4:
                self._burst = n
                self._burst_at(w, h)
        if self._once and not alive and self._flash <= 0 and (self._mode != 'fireworks' or self._age > 100):
            self._stop()
            return
        self.update()

    def hideEvent(self, e) -> None:
        self._timer.stop()
        super().hideEvent(e)

    def showEvent(self, e) -> None:
        if self._mode:
            self._timer.start()
        super().showEvent(e)

    def paintEvent(self, _e) -> None:
        if not (self._parts or self._flash or self._hangers):
            return
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        op = self._op
        w, h = self.width(), self.height()
        if self._flash > 0:
            d = h * 1.1
            glow = glow_sprite('#ffd27a')
            src = QRectF(glow.rect())
            p.setOpacity(0.4 * self._flash * op)
            for x in (0, w):
                p.drawPixmap(QRectF(x - d / 2, h - d / 2, d, d), glow, src)
        if self._hangers:
            self._paint_garland(p, w, op)
        flake = flake_sprite()
        for q in self._parts:
            k = q.kind
            if k <= DOT:
                self._paint_confetti(p, q, op)
            elif k == SNOW:
                p.setOpacity(op * q.alpha)
                if q.crystal:
                    sprite = crystal_sprite()
                    p.save()
                    p.translate(q.x, q.y)
                    p.rotate(math.degrees(q.rot))
                    p.drawPixmap(QRectF(-q.size / 2, -q.size / 2, q.size, q.size), sprite, QRectF(sprite.rect()))
                    p.restore()
                else:
                    p.drawPixmap(QRectF(q.x - q.size / 2, q.y - q.size / 2, q.size, q.size), flake, QRectF(flake.rect()))
            elif k == TWINKLE:
                a = 0.15 + 0.85 * (0.5 + 0.5 * math.sin(q.flip))
                sprite = star_sprite(q.name)
                s = q.size * (0.65 + 0.5 * a)
                p.setOpacity(op * a)
                p.drawPixmap(QRectF(q.x - s / 2, q.y - s / 2, s, s), sprite, QRectF(sprite.rect()))
            elif k == FIRE:
                self._paint_spark_trail(p, q, op)
            else:
                sprite = star_sprite(q.name)
                p.setOpacity(op * q.life)
                p.drawPixmap(QRectF(q.x - q.size / 2, q.y - q.size / 2, q.size, q.size), sprite, QRectF(sprite.rect()))
        p.end()

    @staticmethod
    def _paint_confetti(p, q, op) -> None:
        fl = math.cos(q.flip)
        size = q.size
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
        n = len(q.trail)
        for i in range(1, n):
            p.setOpacity(op * q.life * i / n * 0.7)
            p.setPen(QPen(q.color, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(QPointF(*q.trail[i - 1]), QPointF(*q.trail[i]))
        glow = glow_sprite(q.name)
        p.setOpacity(op * q.life)
        p.drawPixmap(QRectF(q.x - q.size / 2, q.y - q.size / 2, q.size, q.size), glow, QRectF(glow.rect()))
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
            x = hg.xf * w
            size, kind = hg.size, hg.kind
            p.save()
            p.translate(x, sag(x))
            p.rotate(math.sin(hg.phase) * 4)
            p.setOpacity(0.45 * op)
            p.setPen(QPen(gold, 1))
            p.drawLine(QPointF(0, 0), QPointF(0, hg.length))
            p.translate(0, hg.length)
            p.setOpacity(0.92 * op * ((0.88 + 0.12 * math.sin(hg.phase * 2.3)) if kind == LANTERN else 1))
            if kind == LANTERN:
                sprite = lantern_sprite()
                target = QRectF(-size / 2, 0, size, size * 100 / 64)
            elif kind in (CRESCENT, CRESCENT_STAR):
                sprite = crescent_sprite() if kind == CRESCENT else crescent_star_sprite()
                target = QRectF(-size, -size * .55, size * 2, size * 2)
            else:
                sprite = star8_sprite() if kind == STAR8 else star_sprite('#ffd36b')
                target = QRectF(-size / 2, 0, size, size)
            p.drawPixmap(target, sprite, QRectF(sprite.rect()))
            p.restore()
