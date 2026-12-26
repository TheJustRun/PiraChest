from __future__ import annotations

import logging
import math
import os
import random
import sys
import time
from collections import deque
from pathlib import Path

from PySide6.QtCore import QElapsedTimer, QEvent, QPointF, QRectF, QSettings, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QBoxLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    AvatarWidget,
    BodyLabel,
    CaptionLabel,
    FluentIcon,
    HyperlinkButton,
    ImageLabel,
    PrimaryPushButton,
    PushButton,
    SimpleCardWidget,
    StrongBodyLabel,
    SubtitleLabel,
    TitleLabel,
    TransparentToolButton,
)

from src.core.theme import (
    palette,
    register_theme_refresh,
    settings_qss,
    themed_icon,
    to_color,
)
from src.core.translations import register_locale_refresh, tr
from src.gui.design import after_paint as _after_paint, mix as _mix, set_font as _font
from src.core.config import APP_NAME, ICON_FILE, LOGO_FILE, VERSION_LABEL
DISCORD_URL = 'https://discord.gg/j7dBxTZMDE'
_GUI_DIR = Path(__file__).resolve().parent.parent
_PHOTO_ROOTS = tuple(dict.fromkeys(
    [_GUI_DIR / 'photos']
    + ([Path(sys._MEIPASS) / 'src' / 'gui' / 'photos'] if getattr(sys, '_MEIPASS', None) else [])
))
PHOTO_DIR = str(next((r for r in _PHOTO_ROOTS if r.is_dir()), _PHOTO_ROOTS[0]))


def find_logo_path() -> str | None:
    return next(
        (str(p) for n in (LOGO_FILE, ICON_FILE, 'logo.png', 'icon.png', 'logo.ico', 'icon.ico')
         for r in _PHOTO_ROOTS if (p := r / n).is_file()),
        None,
    )

logger = logging.getLogger(__name__)


_SERVICE_ROWS = (
    ('about.services_games', (
        ('FitGirl Repacks', 'https://fitgirl-repacks.site'),
        ('GOG', 'https://www.gog.com'),
        ('GOG-Revived', 'https://gog-rev.com'),
    )),
    ('about.services_books', (
        ('MangaDex', 'https://mangadex.org'),
    )),
    ('about.services_screen', (
        ('TMDB', 'https://www.themoviedb.org'),
        ('YouTube', 'https://www.youtube.com'),
        ('AniList', 'https://anilist.co'),
        ('Jikan', 'https://jikan.moe'),
        ('aniDB', 'https://anidb.net'),
        ('Kitsu', 'https://kitsu.app'),
        ('ani.zip', 'https://api.ani.zip'),
        ('TheIntroDB', 'https://theintrodb.org'),
        ('Torrentio', 'https://torrentio.strem.fun'),
        ('The Black Hole Bay', 'https://theblackholebay.lol'),
        ('The Pirate Bay', 'https://thepiratebay.org'),
        ('1337x', 'https://1337x.to'),
        ('IPTV-org', 'https://iptv-org.github.io'),
        ('vylaSDK', 'https://gitlab.com/vyla-entertainment/sdk'),
    )),
    ('about.services_anime', (
        ('AniBD', ''),
        ('AniDB.app', 'https://anidb.app'),
        ('AniKoto', 'https://anikototv.to'),
        ('AnimeDunya', 'https://anime-dunya.com'),
        ('AnimeGG', 'https://www.animegg.org'),
        ('AniNeko', 'https://anineko.to'),
        ('AniPub', 'https://www.anipub.org'),
        ('AniZone', 'https://anizone.to'),
        ('KickAssAnime', 'https://kaa.lt'),
        ('MegaPlay', 'https://megaplay.buzz'),
    )),
    ('about.services_music', (
        ('YouTube Music', 'https://music.youtube.com'),
        ('LRCLIB', 'https://lrclib.net'),
    )),
    ('about.services_roms', (
        ('Minerva Archive', 'https://cdn.minerva-archive.org'),
    )),
)

_PACKAGES = (
    'PySide6', 'PySide6-Fluent-Widgets', 'PySideSix-Frameless-Window',
    'libtorrent', 'yt-dlp', 'FFmpeg', 'requests', 'httpx', 'BeautifulSoup4',
    'musicdl', 'ytmusicapi', 'mutagen', 'tinytag',
    'aigpy', 'm3u8', 'orjson', 'json-repair', 'puremagic', 'filetype',
    'pathvalidate', 'platformdirs', 'cryptography', 'pycryptodome',
    'pycryptodomex', 'pywidevine', 'rich', 'prettytable', 'tabulate',
    'prompt-toolkit', 'click', 'emoji', 'bleach', 'winrt-runtime',
    'winrt-Windows.Foundation', 'winrt-Windows.Media',
    'winrt-Windows.Media.Playback', 'winrt-Windows.Storage.Streams',
)


class _SnakeBoard(QWidget):
    closed = Signal()
    scoreChanged = Signal(int, int)
    gameOverChanged = Signal(bool)
    stateChanged = Signal()

    COLS = 28
    ROWS = 18
    BASE_INTERVAL = 100
    MIN_INTERVAL = 55
    BUFFER = 3
    KEYS = {
        Qt.Key.Key_Up: (0, -1), Qt.Key.Key_W: (0, -1),
        Qt.Key.Key_Down: (0, 1), Qt.Key.Key_S: (0, 1),
        Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_A: (-1, 0),
        Qt.Key.Key_Right: (1, 0), Qt.Key.Key_D: (1, 0),
    }
    GOLD = QColor('#ffcf4d')
    MILESTONES = (
        (5, 'about.snake_ms_5', 'Sssspeedy!'),
        (10, 'about.snake_ms_10', 'Snake charmer!'),
        (15, 'about.snake_ms_15', 'Untouchable!'),
        (20, 'about.snake_ms_20', 'Legend!'),
        (30, 'about.snake_ms_30', 'Serpent king!'),
    )

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(240, 180)
        self._pirachest_owns_arrows = True
        self._pirachest_no_sfx = True
        self._store = QSettings('PiraChest', 'PiraSnake')
        self._loop = QTimer(self)
        self._loop.setTimerType(Qt.TimerType.PreciseTimer)
        self._loop.setInterval(10)
        self._loop.timeout.connect(self._on_loop)
        self._clock = QElapsedTimer()
        self._snake = deque()
        self._cells = set()
        self._queued = []
        self._dir = (1, 0)
        self._food = (0, 0)
        self._gold = None
        self._gold_until = 0.0
        self._score = 0
        self._best = int(self._store.value('best', 0))
        self._over = False
        self._paused = False
        self._playing = False
        self._portal = False
        self._new_best = False
        self._acc = 0.0
        self._old_tail = None
        self._popups = []
        self._ripples = []
        self._caption = ('', 0.0)
        self._shake_until = 0.0
        self._tongue_at = 0.0
        self._tongue_next = 2.0
        self._drag = None
        self._bg = None
        self._accent = QColor('#4f7cff')
        self._surface = QColor('#202020')
        self._theme_cache()
        self._reset()

    score = property(lambda self: self._score)
    best = property(lambda self: self._best)
    is_over = property(lambda self: self._over)
    is_paused = property(lambda self: self._paused)
    portal_walls = property(lambda self: self._portal)

    def _interval(self) -> int:
        return max(self.MIN_INTERVAL, self.BASE_INTERVAL - int(self._score * 2.2))

    def _now(self) -> float:
        return time.monotonic()

    def _busy(self, now: float) -> bool:
        """True while running or while short-lived effects are still on screen."""
        if self._playing and not self._paused and not self._over:
            return True
        return bool(self._popups) or bool(self._ripples) or now < self._shake_until \
            or (bool(self._caption[0]) and now - self._caption[1] < 1.4)

    def _on_loop(self) -> None:
        now = self._now()
        if not self._busy(now):
            # Idle: park the timer at a slow poll rate instead of repainting at 100 fps.
            self._clock.restart()
            if self._loop.interval() != 120:
                self._loop.start(120)
            return
        if self._loop.interval() != 10:
            # Waking from idle: restart the timer fast and begin a fresh dt window.
            self._loop.start(10)
            self._clock.restart()
            return
        dt = min(self._clock.restart(), 100.0)
        if self._playing and not self._paused and not self._over:
            self._acc += dt
            guard = 0
            while self._acc >= self._interval() and guard < 4:
                self._acc -= self._interval()
                self._step()
                guard += 1
                if self._over:
                    self._acc = 0.0
                    break
            self._acc = min(self._acc, float(self._interval()))
        if now >= self._tongue_next:
            self._tongue_at = now
            self._tongue_next = now + random.uniform(1.8, 4.2)
        self._popups = [x for x in self._popups if now - x[3] < 0.75]
        self._ripples = [x for x in self._ripples if now - x[1] < 0.5]
        self.update()

    def start(self) -> None:
        self._reset()
        self._playing = True
        self._acc = 0.0
        self._clock.restart()
        self._loop.start(10)
        self.setFocus()
        self.stateChanged.emit()

    def stop(self) -> None:
        self._playing = False
        self._paused = False
        self.update()
        self.stateChanged.emit()

    def _theme_cache(self) -> None:
        pal = palette()
        self._accent = to_color(pal.get('accent', '#4f7cff'), '#4f7cff')
        self._surface = to_color(pal.get('section_card_bg', '#202020'), '#202020')

    def invalidate(self) -> None:
        self._theme_cache()
        self._bg = None
        self.update()

    def _reset(self) -> None:
        cx, cy = self.COLS // 2, self.ROWS // 2
        self._snake = deque((cx - i, cy) for i in range(3))
        self._cells = set(self._snake)
        self._dir = (1, 0)
        self._queued = []
        self._old_tail = None
        self._acc = 0.0
        self._score = 0
        self._gold = None
        self._gold_until = 0.0
        self._over = self._paused = False
        self._new_best = False
        self._popups = []
        self._ripples = []
        self._caption = ('', 0.0)
        self._shake_until = 0.0
        self._place_food()
        self.update()
        self.scoreChanged.emit(0, self._best)
        self.gameOverChanged.emit(False)

    def _place_food(self) -> None:
        free = [(c, r) for c in range(self.COLS) for r in range(self.ROWS)
                if (c, r) not in self._cells and (c, r) != self._food]
        if free:
            self._food = random.choice(free)
        self._gold = None
        if self._score >= 3 and len(free) > 9 and random.random() < 0.18:
            rest = [x for x in free if x != self._food]
            if rest:
                self._gold = random.choice(rest)
                self._gold_until = self._now() + 6.5

    def _step(self) -> None:
        if self._gold is not None and self._now() > self._gold_until:
            self._gold = None
        if self._queued:
            self._dir = self._queued.pop(0)
        hx, hy = self._snake[0]
        nx, ny = hx + self._dir[0], hy + self._dir[1]
        if self._portal:
            nx %= self.COLS
            ny %= self.ROWS
        head = (nx, ny)
        gold = head == self._gold
        grow = head == self._food or gold
        tail = self._snake[-1]
        if not (0 <= nx < self.COLS and 0 <= ny < self.ROWS) \
                or (head in self._cells and (grow or head != tail)):
            self._finish()
            return
        self._snake.appendleft(head)
        self._cells.add(head)
        self._old_tail = None if grow else tail
        if grow:
            gained = 3 if gold else 1
            before = self._score
            self._score += gained
            if self._score > self._best:
                self._new_best = self._new_best or self._best > 0
                self._best = self._score
            accent = self._accent
            self._popups.append((head, f'+{gained}', self.GOLD.name() if gold else '#ffffff', self._now()))
            self._ripples.append((head, self._now(), QColor(self.GOLD) if gold else accent))
            for mark, key, text in self.MILESTONES:
                if before < mark <= self._score:
                    self._caption = (tr(key, text), self._now())
                    break
            self._place_food()
            self.scoreChanged.emit(self._score, self._best)
        else:
            self._snake.pop()
            if tail != head:
                self._cells.discard(tail)
        self.update()

    def _finish(self) -> None:
        self._playing = False
        self._over = True
        self._shake_until = self._now() + 0.32
        self._store.setValue('best', self._best)
        self._store.sync()
        self.gameOverChanged.emit(True)
        self.stateChanged.emit()
        self.update()

    def _steer(self, d) -> None:
        if self._over or not self._playing:
            return
        last = self._queued[-1] if self._queued else self._dir
        if d != last and (d[0] + last[0], d[1] + last[1]) != (0, 0) and len(self._queued) < self.BUFFER:
            self._queued.append(d)
            if not self._paused and self._acc / self._interval() > 0.32:
                self._acc = self._interval()

    def keyPressEvent(self, event) -> None:
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self.closed.emit()
        elif self._over and key in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.start()
        elif key == Qt.Key.Key_R:
            self.start()
        elif key == Qt.Key.Key_T:
            self._portal = not self._portal
            self.stateChanged.emit()
            self.update()
        elif key in (Qt.Key.Key_Space, Qt.Key.Key_P) and self._playing:
            self._paused = not self._paused
            self.stateChanged.emit()
            self.update()
        elif key in self.KEYS:
            self._steer(self.KEYS[key])
        else:
            super().keyPressEvent(event)
            return
        event.accept()

    def mousePressEvent(self, event) -> None:
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag = event.position()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag is not None:
            delta = event.position() - self._drag
            if abs(delta.x()) >= 14 or abs(delta.y()) >= 14:
                if abs(delta.x()) > abs(delta.y()):
                    d = (1, 0) if delta.x() > 0 else (-1, 0)
                else:
                    d = (0, 1) if delta.y() > 0 else (0, -1)
                self._steer(d)
                self._drag = event.position()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._drag = None
        super().mouseReleaseEvent(event)

    def focusInEvent(self, event) -> None:
        super().focusInEvent(event)
        if self._paused and not self._over and self._playing:
            self._paused = False
            self.stateChanged.emit()
        self.update()

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        if self._playing and not self._over:
            self._paused = True
            self.stateChanged.emit()
        self.update()

    def showEvent(self, event) -> None:
        if not self._loop.isActive():
            self._clock.restart()
            self._loop.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self._playing = False
        self._loop.stop()
        super().hideEvent(event)

    def resizeEvent(self, event) -> None:
        self._bg = None
        super().resizeEvent(event)

    def _field(self) -> tuple[QRectF, float]:
        cell = min((self.width() - 20) / self.COLS, (self.height() - 20) / self.ROWS)
        w, h = cell * self.COLS, cell * self.ROWS
        return QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h), cell

    def _background(self, field: QRectF, cell: float) -> QPixmap:
        dpr = self.devicePixelRatioF()
        bg = QPixmap((self.size() * dpr))
        bg.setDevicePixelRatio(dpr)
        bg.fill(Qt.GlobalColor.transparent)
        surface = self._surface
        tile = QColor(255, 255, 255, 7) if surface.lightness() < 128 else QColor(0, 0, 0, 9)
        p = QPainter(bg)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        clip = QPainterPath()
        clip.addRoundedRect(field, 12, 12)
        p.setClipPath(clip)
        p.fillRect(field, surface.darker(125) if surface.lightness() < 128 else surface.darker(106))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(tile)
        for r in range(self.ROWS):
            for c in range(r & 1, self.COLS, 2):
                p.drawRect(QRectF(field.x() + c * cell, field.y() + r * cell, cell, cell))
        p.end()
        return bg

    @staticmethod
    def _star(c: QPointF, r: float) -> QPainterPath:
        path = QPainterPath()
        for i in range(10):
            ang = math.pi / 2 + i * math.pi / 5
            rr = r if i % 2 == 0 else r * 0.45
            pt = QPointF(c.x() + rr * math.cos(ang), c.y() - rr * math.sin(ang))
            if i == 0:
                path.moveTo(pt)
            else:
                path.lineTo(pt)
        path.closeSubpath()
        return path

    def paintEvent(self, event) -> None:
        field, cell = self._field()
        if cell <= 0:
            return
        if self._bg is None:
            self._bg = self._background(field, cell)
        accent = self._accent
        now = self._now()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if now < self._shake_until:
            p.translate(random.uniform(-2.5, 2.5), random.uniform(-2.5, 2.5))
        p.drawPixmap(0, 0, self._bg)

        if self._portal:
            edge = QColor(accent)
            edge.setAlpha(140)
            pen = QPen(edge, 1.6)
            pen.setStyle(Qt.PenStyle.DashLine)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(pen)
            p.drawRoundedRect(field, 12, 12)

        ox, oy = field.x(), field.y()

        def center(c):
            return QPointF(ox + (c[0] + 0.5) * cell, oy + (c[1] + 0.5) * cell)

        breathe = 0.42 + 0.05 * math.sin(now * 4.2)
        f = center(self._food)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 92, 92, 36))
        p.drawEllipse(f, cell * breathe, cell * breathe)
        p.setBrush(QColor('#ff5b5b'))
        p.drawEllipse(QPointF(f.x(), f.y() + cell * 0.04), cell * 0.27, cell * 0.27)
        stem = QPen(QColor('#9c6b45'), max(1.2, cell * 0.06))
        stem.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(stem)
        p.drawLine(QPointF(f.x(), f.y() - cell * 0.20), QPointF(f.x() + cell * 0.05, f.y() - cell * 0.34))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor('#7bd88f'))
        p.save()
        p.translate(f.x() + cell * 0.14, f.y() - cell * 0.31)
        p.rotate(-32)
        p.drawEllipse(QRectF(-cell * 0.11, -cell * 0.055, cell * 0.22, cell * 0.11))
        p.restore()

        if self._gold is not None:
            remaining = self._gold_until - now
            if remaining > 2.0 or math.sin(now * 14) > -0.2:
                g = center(self._gold)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(255, 207, 77, 52))
                p.drawEllipse(g, cell * 0.50, cell * 0.50)
                p.setBrush(self.GOLD)
                p.drawPath(self._star(g, cell * 0.34))

        cells = list(self._snake)
        if self._playing and not self._over:
            t = max(0.0, min(1.0, self._acc / self._interval()))
        else:
            t = 1.0
        segments = []
        cur = [cells[0]]
        for a, b in zip(cells, cells[1:]):
            if abs(a[0] - b[0]) > 1 or abs(a[1] - b[1]) > 1:
                segments.append(cur)
                cur = [b]
            else:
                cur.append(b)
        segments.append(cur)
        paths = []
        for si, seg in enumerate(segments):
            pts = [center(c) for c in seg]
            if si == 0 and len(pts) > 1:
                a, b = cells[0], cells[1]
                if abs(a[0] - b[0]) <= 1 and abs(a[1] - b[1]) <= 1:
                    pts[0] = pts[1] + (pts[0] - pts[1]) * t
            paths.append(pts)
        if self._old_tail is not None and not self._over and segments:
            tail_cell = segments[-1][-1]
            if abs(tail_cell[0] - self._old_tail[0]) <= 1 and abs(tail_cell[1] - self._old_tail[1]) <= 1:
                tail = center(self._old_tail)
                last = paths[-1][-1]
                paths[-1].append(tail + (last - tail) * t)

        body = QColor('#ff5b5b') if self._over else accent
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(body, cell * 0.68, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        for pts in paths:
            if len(pts) == 1:
                p.drawEllipse(pts[0], cell * 0.34, cell * 0.34)
                continue
            path = QPainterPath(pts[0])
            for pt in pts[1:]:
                path.lineTo(pt)
            p.drawPath(path)
        head = paths[0][0]
        dx, dy = self._dir
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(body)
        p.drawEllipse(head, cell * 0.40, cell * 0.40)
        if not self._over and now - self._tongue_at < 0.26:
            tip = QPointF(head.x() + dx * cell * 0.62, head.y() + dy * cell * 0.62)
            base = QPointF(head.x() + dx * cell * 0.34, head.y() + dy * cell * 0.34)
            pen = QPen(QColor('#ff6b6b'), max(1.2, cell * 0.08))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawLine(base, tip)
            for s in (-1, 1):
                fork = QPointF(tip.x() + dx * cell * 0.16 - dy * s * cell * 0.12,
                               tip.y() + dy * cell * 0.16 + dx * s * cell * 0.12)
                p.drawLine(tip, fork)
            p.setPen(Qt.PenStyle.NoPen)
        if self._over:
            dead = QPen(QColor(255, 255, 255, 230), max(1.1, cell * 0.05))
            dead.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(dead)
            h = cell * 0.085
            for s in (-1, 1):
                ex = head.x() + dx * cell * 0.14 - dy * s * cell * 0.18
                ey = head.y() + dy * cell * 0.14 + dx * s * cell * 0.18
                p.drawLine(QPointF(ex - h, ey - h), QPointF(ex + h, ey + h))
                p.drawLine(QPointF(ex - h, ey + h), QPointF(ex + h, ey - h))
        else:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(15, 17, 24))
            for s in (-1, 1):
                p.drawEllipse(QPointF(head.x() + dx * cell * 0.14 - dy * s * cell * 0.18,
                                      head.y() + dy * cell * 0.14 + dx * s * cell * 0.18),
                              cell * 0.075, cell * 0.075)

        p.setBrush(Qt.BrushStyle.NoBrush)
        for pos, t0, color in self._ripples:
            tt = (now - t0) / 0.5
            if tt >= 1:
                continue
            ring = QColor(color)
            ring.setAlpha(int(180 * (1 - tt)))
            p.setPen(QPen(ring, max(1.2, cell * 0.10 * (1 - tt) + 0.8)))
            p.drawEllipse(center(pos), cell * (0.3 + tt), cell * (0.3 + tt))

        for pos, text, colorname, t0 in self._popups:
            tt = (now - t0) / 0.75
            if tt >= 1:
                continue
            c = center(pos)
            font = QFont(self.font())
            font.setPixelSize(max(12, int(cell * 0.75)))
            font.setWeight(QFont.Weight.DemiBold)
            ink = QColor(colorname)
            ink.setAlpha(int(235 * (1 - tt)))
            p.setFont(font)
            p.setPen(ink)
            p.drawText(QRectF(c.x() - cell, c.y() - cell * 0.6 - 16 * tt, cell * 2, cell * 1.2),
                       Qt.AlignmentFlag.AlignHCenter, text)

        text, until = self._caption
        if text and now - until < 1.4:
            tt = (now - until) / 1.4
            alpha = 255 if tt < 0.15 else int(255 * max(0.0, (1 - tt) / 0.85))
            font = QFont(self.font())
            font.setPixelSize(max(14, int(cell * 0.95)))
            font.setWeight(QFont.Weight.Bold)
            ink = QColor(accent)
            ink.setAlpha(alpha)
            p.setFont(font)
            p.setPen(ink)
            p.drawText(QRectF(field.x(), field.y() + field.height() * 0.10, field.width(), cell * 1.6),
                       Qt.AlignmentFlag.AlignHCenter, text)

        if self._over or self._paused:
            clip = QPainterPath()
            clip.addRoundedRect(field, 12, 12)
            p.fillPath(clip, QColor(0, 0, 0, 130))
            font = QFont(self.font())
            font.setPixelSize(max(15, int(cell * 1.05)))
            font.setWeight(QFont.Weight.DemiBold)
            p.setPen(QColor(255, 255, 255, 240))
            p.setFont(font)
            top = QRectF(field.x(), field.y() + field.height() * 0.28, field.width(), cell * 1.6)
            if self._over:
                p.drawText(top, Qt.AlignmentFlag.AlignHCenter, tr('about.snake_over_title', 'Game over'))
                font.setPixelSize(max(12, int(cell * 0.72)))
                font.setWeight(QFont.Weight.Normal)
                p.setFont(font)
                line = tr('about.snake_score_line', 'Score {score}', score=self._score) \
                    + '  ·  ' + tr('about.snake_best_line', 'Best {score}', score=self._best)
                p.drawText(QRectF(field.x(), top.y() + cell * 1.7, field.width(), cell),
                           Qt.AlignmentFlag.AlignHCenter, line)
                if self._new_best:
                    p.setPen(self.GOLD)
                    font.setPixelSize(max(13, int(cell * 0.8)))
                    font.setWeight(QFont.Weight.DemiBold)
                    p.setFont(font)
                    p.drawText(QRectF(field.x(), top.y() + cell * 2.8, field.width(), cell),
                               Qt.AlignmentFlag.AlignHCenter, tr('about.snake_new_best', 'New best!'))
            else:
                p.drawText(QRectF(field.x(), field.y() + field.height() * 0.40, field.width(), cell * 1.6),
                           Qt.AlignmentFlag.AlignHCenter, tr('about.snake_paused', 'Paused'))


class _SnakeOverlay(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._pirachest_owns_arrows = True
        self._shot = None
        self._card = SimpleCardWidget(self)
        layout = self._card_layout = QVBoxLayout(self._card)
        layout.setContentsMargins(24, 18, 24, 16)
        layout.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(8)
        self._title = SubtitleLabel('', self._card)
        self._score_lbl = QLabel(self._card)
        self._score_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._score_lbl.setFixedHeight(26)
        _font(self._score_lbl, 13, QFont.Weight.DemiBold)
        self._best_lbl = QLabel(self._card)
        self._best_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._best_lbl.setFixedHeight(26)
        _font(self._best_lbl, 12)
        self._close = TransparentToolButton(FluentIcon.CLOSE, self._card)
        self._close.setFixedSize(30, 30)
        self._close.clicked.connect(self.close_game)
        header.addWidget(self._title)
        header.addStretch(1)
        header.addWidget(self._score_lbl)
        header.addWidget(self._best_lbl)
        header.addWidget(self._close)
        layout.addLayout(header)

        self._board = _SnakeBoard(self._card)
        self._board.closed.connect(self.close_game)
        self._board.scoreChanged.connect(self._on_score)
        self._board.gameOverChanged.connect(self._on_game_over)
        self._board.stateChanged.connect(self._refresh_hint)
        layout.addWidget(self._board, 1)

        footer = QHBoxLayout()
        self._hint = CaptionLabel('', self._card)
        self._hint.setWordWrap(True)
        self._portal_lbl = QLabel(self._card)
        self._portal_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._portal_lbl.setFixedHeight(24)
        _font(self._portal_lbl, 11, QFont.Weight.DemiBold)
        self._portal_lbl.hide()
        footer.addWidget(self._hint, 1)
        footer.addWidget(self._portal_lbl)
        layout.addLayout(footer)
        self.hide()

    def open_game(self) -> None:
        parent = self.parentWidget()
        if parent is not None:
            self.setGeometry(parent.rect())
            shot = parent.grab()
            p = QPainter(shot)
            p.fillRect(shot.rect(), QColor(0, 0, 0, 150))
            p.end()
            self._shot = shot
        self.show()
        self.raise_()
        self._board.start()

    def close_game(self) -> None:
        self._board.stop()
        self.hide()
        self._shot = None
        parent = self.parentWidget()
        if parent is not None:
            parent.setFocus()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        # Scale down with the page instead of overflowing it on small windows.
        w = min(self.width(), max(300, min(self.width() - 32, 1080)))
        h = min(self.height(), max(360, min(self.height() - 32, 800)))
        side = 24 if w >= 420 else 12
        self._card_layout.setContentsMargins(side, 18 if w >= 420 else 12, side, 16 if w >= 420 else 12)
        self._best_lbl.setVisible(w >= 380)
        self._card.setGeometry((self.width() - w) // 2, (self.height() - h) // 2, w, h)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        if self._shot is None:
            p.fillRect(event.rect(), QColor(20, 20, 20))
        else:
            p.drawPixmap(self.rect(), self._shot)

    def mousePressEvent(self, event) -> None:
        if self._card.geometry().contains(event.position().toPoint()):
            super().mousePressEvent(event)
        else:
            self._board.setFocus(Qt.FocusReason.MouseFocusReason)
            event.accept()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.close_game()
            event.accept()
        else:
            super().keyPressEvent(event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._board.setFocus(Qt.FocusReason.OtherFocusReason)

    def _on_score(self, score: int, best: int) -> None:
        self._score_lbl.setText(tr('about.snake_score', 'Score {score}', score=score))
        self._best_lbl.setText(tr('about.snake_best', 'Best {score}', score=best))

    def _on_game_over(self, over: bool) -> None:
        self._refresh_hint()

    def _refresh_hint(self) -> None:
        board = self._board
        if board.is_over:
            text = tr('about.snake_over', 'Game over · Space to restart')
        elif board.is_paused:
            text = tr('about.snake_paused_hint', 'Paused · Space to resume')
        else:
            text = tr('about.snake_hint', 'Arrows / WASD · drag to steer · Space pause · R restart · T walls')
        self._hint.setText(text)
        self._portal_lbl.setVisible(board.portal_walls)

    def retranslate(self) -> None:
        self._title.setText(tr('about.snake_title', 'PiraSnake'))
        self._portal_lbl.setText(tr('about.snake_portal_on', 'portal walls ON'))
        self._on_score(self._board.score, self._board.best)
        self._refresh_hint()

    def refresh_theme(self) -> None:
        c = palette()
        primary = c.get('primary_text', '#ffffff')
        muted = c.get('muted', '#999999')
        accent = c.get('accent', '#4f7cff')
        on_accent = c.get('on_accent', '#ffffff')
        btn_bg = c.get('btn_bg', c.get('card_bg', '#2a2a2a'))
        btn_text = c.get('btn_text', c.get('primary_text', '#ffffff'))
        self._title.setStyleSheet(f'font-size: 17px; font-weight: 600; color: {primary};')
        self._score_lbl.setStyleSheet(
            f'background-color: {accent}; color: {on_accent}; border-radius: 13px; padding: 0 14px;')
        self._best_lbl.setStyleSheet(
            f'background-color: {btn_bg}; color: {btn_text}; border-radius: 13px; padding: 0 14px;')
        self._hint.setStyleSheet(f'color: {muted};')
        self._portal_lbl.setStyleSheet(
            f'color: {accent}; border: 1px solid {accent}; border-radius: 12px; padding: 0 10px;')
        self._board.invalidate()


class _ClickableCaption(CaptionLabel):
    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pirachest_no_sfx = True

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)


def _muted_color():
    return to_color(palette().get('muted', '#8a8a8a'), '#8a8a8a')


def _muted(label):
    label.setProperty('muted', True)
    color = _muted_color()
    label.setTextColor(color, color)
    return label


class _Panel(QFrame):
    RADIUS = 10

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('aboutPanel')
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, False)
        self._pirachest_no_kb_nav = True
        self._pirachest_no_sfx = True
        self._bg = QColor(32, 32, 32, 95)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._bg)
        painter.drawRoundedRect(QRectF(self.rect()), self.RADIUS, self.RADIUS)

    def retheme(self):
        colors = palette()
        self._bg = to_color(colors.get('card_bg', colors.get('section_card_bg', '#202020')), '#202020')
        self._bg.setAlpha(min(self._bg.alpha(), 95))
        self.update()


class _Sep(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(1)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def paintEvent(self, event):
        painter = QPainter(self)
        line = to_color(palette().get('primary_text', '#ffffff'), '#ffffff')
        line.setAlpha(34)
        painter.fillRect(self.rect(), line)


_GUI_ROOTS = tuple(dict.fromkeys(
    [_GUI_DIR] + ([Path(sys._MEIPASS) / 'src' / 'gui'] if getattr(sys, '_MEIPASS', None) else [])))


def _discord_icon():
    for root in _GUI_ROOTS:
        path = root / 'photos' /'d.png'
        if path.is_file():
            return QIcon(str(path))
    return FluentIcon.CHAT


def _is_mono(pixmap):
    """True when every visible pixel is (near-)grey, i.e. a glyph that is safe to recolor."""
    image = pixmap.scaled(24, 24).toImage()
    for y in range(image.height()):
        for x in range(image.width()):
            c = image.pixelColor(x, y)
            if c.alpha() > 40 and c.saturation() > 40:
                return False
    return True


def _pixmap(src, color, size, dpr=1.0, force=True):
    """Crisp (HiDPI) pixmap of a FluentIcon/QIcon, recolored with `color` (SourceIn)."""
    icon = src.icon() if hasattr(src, 'icon') else src
    n = max(1, round(size * dpr))
    pm = icon.pixmap(QSize(n, n))
    if pm.isNull():
        return pm
    if force or _is_mono(pm):
        painter = QPainter(pm)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
        painter.fillRect(pm.rect(), QColor(color))
        painter.end()
    pm.setDevicePixelRatio(dpr)
    return pm


def _padded(src, color, size, dpr=1.0, gap=7):
    """Recolored pixmap with a transparent right margin: built-in icon-to-text spacing."""
    pm = _pixmap(src, color, size, dpr, force=True)
    if pm.isNull():
        return pm
    out = QPixmap(max(1, round((size + gap) * dpr)), max(1, round(size * dpr)))
    out.setDevicePixelRatio(dpr)
    out.fill(Qt.GlobalColor.transparent)
    painter = QPainter(out)
    painter.drawPixmap(0, 0, pm)
    painter.end()
    return out


class _Glyph(QLabel):
    def __init__(self, icon, size=16, height=28, dy=1):
        super().__init__()
        self._icon, self._size, self._dy = icon, size, dy
        self.setFixedSize(size, height)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)

    def tint(self, color):
        self.setPixmap(_pixmap(self._icon, color, self._size, self.devicePixelRatioF()))

    def paintEvent(self, event):
        pm = self.pixmap()
        if pm is None or pm.isNull():
            return
        dpr = pm.devicePixelRatio() or 1.0
        x = (self.width() - pm.width() / dpr) / 2
        y = (self.height() - pm.height() / dpr) / 2 + self._dy
        QPainter(self).drawPixmap(QPointF(x, y), pm)


def _card(parent_layout, stretch=0, margins=(24, 20, 24, 20)):
    card = _Panel()
    box = QVBoxLayout(card)
    box.setContentsMargins(*margins)
    box.setSpacing(8)
    parent_layout.addWidget(card, stretch)
    return box


class _Link(HyperlinkButton):
    # No __init__ override: qfluentwidgets' overloads re-call self.__init__(parent),
    # which broke when the subclass changed the signature. Use _link() to build one.
    def tint(self, color):
        self.setStyleSheet(
            f'HyperlinkButton {{ color: {color}; background: transparent; border: none; outline: none;'
            ' padding: 0; margin: 0; text-align: left; }'
            'HyperlinkButton:hover, HyperlinkButton:focus { outline: none; text-decoration: underline; }')


def _link(url, text='', height=28):
    button = _Link(url, text)
    _font(button, 14)
    button.setFixedHeight(height)
    button.setToolTip(url)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    return button


class _FlowHost(QWidget):
    """Wrapping row of widgets whose height follows its width, so rows never overlap."""

    def __init__(self, hgap=22, vgap=4, parent=None):
        super().__init__(parent)
        self._items = []
        self._hgap, self._vgap = hgap, vgap
        policy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def addWidget(self, widget):
        widget.setParent(self)
        self._items.append(widget)
        self.updateGeometry()

    def _arrange(self, width, move=True) -> int:
        width = max(width, 1)
        x = y = row_h = 0
        for w in self._items:
            size = w.sizeHint().expandedTo(w.minimumSize()).boundedTo(w.maximumSize())
            iw, ih = min(size.width(), width), size.height()
            if x and x + iw > width:
                x, y, row_h = 0, y + row_h + self._vgap, 0
            if move:
                w.setGeometry(x, y, iw, ih)
            x += iw + self._hgap
            row_h = max(row_h, ih)
        return y + row_h

    def heightForWidth(self, width):
        return self._arrange(width, move=False)

    def sizeHint(self):
        return QSize(sum(w.sizeHint().width() + self._hgap for w in self._items), self.heightForWidth(self.width() or 10000))

    def minimumSizeHint(self):
        return QSize(0, self.minimumHeight())

    def _relayout(self):
        h = self._arrange(self.width())
        if self.minimumHeight() != h:
            self.setMinimumHeight(h)

    def event(self, e):
        if e.type() == QEvent.Type.LayoutRequest:
            self._relayout()
        return super().event(e)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._relayout()


class _ServiceRow(QWidget):
    """Icon + category + wrapping links; the links drop under the title when the row is narrow."""

    NAME_W = 150
    COMPACT_BELOW = 430

    def __init__(self, glyph, name, host, parent=None):
        super().__init__(parent)
        self._glyph, self._name, self._host = glyph, name, host
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(12)
        self._grid.setVerticalSpacing(2)
        self._grid.setColumnStretch(2, 1)
        self._arrange(False)

    def _arrange(self, compact):
        g, top = self._grid, Qt.AlignmentFlag.AlignTop
        for w in (self._glyph, self._name, self._host):
            g.removeWidget(w)
        g.addWidget(self._glyph, 0, 0, top)
        if compact:
            self._name.setMinimumWidth(0)
            self._name.setMaximumWidth(16777215)
            g.addWidget(self._name, 0, 1, 1, 2, top)
            g.addWidget(self._host, 1, 1, 1, 2)
        else:
            self._name.setFixedWidth(self.NAME_W)
            g.addWidget(self._name, 0, 1, top)
            g.addWidget(self._host, 0, 2)
        self._compact = compact

    def resizeEvent(self, event):
        super().resizeEvent(event)
        compact = self.width() < self.COMPACT_BELOW + (16 if self._compact else -16)
        if compact != self._compact:
            self._arrange(compact)


class AboutPage(QWidget):
    GITHUB_URL = 'https://github.com/TheJustRun/PiraChest'
    AUTHOR_NAME = 'JustRun'
    AUTHOR_URL = 'https://github.com/TheJustRun'
    LOGO_ARTIST_REDDIT_USER = 'u/spicysaltysparty'
    LOGO_ARTIST_URL = 'https://reddit.com/u/spicysaltysparty'
    AMBIANCE_ARTIST_NAME = 'The Improuver'
    AMBIANCE_ARTIST_URL = 'https://www.youtube.com/@innerfailure'
    LOGO = 128
    SIDEBAR = 304
    WIDE_AT = 820
    SIDE_BY_SIDE_AT = 520

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('aboutPage')
        self.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self._logo_clicks = self._version_clicks = 0
        self._logo_timer = QTimer(self, singleShot=True, timeout=self._reset_logo_clicks)
        self._version_timer = QTimer(self, singleShot=True, timeout=self._reset_version_clicks)
        self._texts = []
        self._icons = []
        self._header_icons = []
        self._buttons = []

        self._wide = self._side = self._tier = None
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet('QScrollArea,#aboutBody{background:transparent;border:none}')
        scroll.viewport().setAutoFillBackground(False)
        body = QWidget()
        body.setObjectName('aboutBody')
        scroll.setWidget(body)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)
        root = self._root = QBoxLayout(QBoxLayout.Direction.LeftToRight, body)
        root.setContentsMargins(28, 28, 28, 28)
        root.setSpacing(16)
        self._build_identity(root)
        main = self._main = QVBoxLayout()
        main.setSpacing(16)
        root.addLayout(main, 1)
        self._build_services(main)
        bottom = self._bottom = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        bottom.setSpacing(16)
        main.addLayout(bottom)
        self._build_thanks(bottom)
        self._build_packages(bottom)

        # Static child caches: no findChildren() sweeps on every theme/locale refresh.
        self._links = self.findChildren(_Link)
        self._cards = self.findChildren(_Panel)
        self._seps = self.findChildren(_Sep)
        self._muted_labels = [w for w in self.findChildren(QWidget) if w.property('muted')]
        # The minigame easter egg is built lazily on first unlock: zero cost until then.
        self._snake_overlay = None
        self._reassert = QTimer(self, singleShot=True, interval=80)
        self._reassert.timeout.connect(self._reassert_styles)
        self._theme_state = None
        register_locale_refresh(self, self._apply_locale)
        register_theme_refresh(self, self._apply_theme_colors)

    def _tr(self, widget, key, default=None, suffix=''):
        self._texts.append((widget, key, default, suffix))
        return widget

    def _header(self, col, cls, key, icon, default=None):
        row = QHBoxLayout()
        row.setSpacing(10)
        glyph = _Glyph(icon, 20, 28)
        self._header_icons.append(glyph)
        label = self._tr(cls(), key, default)
        label.setFixedHeight(28)
        label.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        row.addWidget(glyph)
        row.addWidget(label)
        row.addStretch(1)
        col.addLayout(row)

    def _build_identity(self, root):
        col = _card(root, margins=(28, 32, 28, 24))
        self._identity = col.parentWidget()
        self._identity.setFixedWidth(self.SIDEBAR)
        center = Qt.AlignmentFlag.AlignHCenter
        col.addStretch(2)

        path = find_logo_path()
        pixmap = QPixmap(path) if path else themed_icon('about.app', FluentIcon.APPLICATION, size=256).pixmap(256, 256)
        logo = self._logo = ImageLabel()
        logo.setImage(pixmap)
        logo.setFixedSize(self.LOGO, self.LOGO)
        logo.clicked.connect(self._on_logo_clicked)
        col.addWidget(logo, 0, center)
        col.addSpacing(20)
        title = TitleLabel(APP_NAME)
        title.setWordWrap(True)
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        col.addWidget(title)
        self._version_lbl = _muted(_ClickableCaption())
        self._version_lbl.clicked.connect(self._on_version_clicked)
        col.addWidget(self._version_lbl, 0, center)
        col.addSpacing(8)
        desc = self._desc = self._tr(BodyLabel(), 'about.description')
        desc.setWordWrap(True)
        desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
        col.addWidget(desc)
        self._secret_hint = _muted(CaptionLabel('↑ ↑ ↓ ↓ ← → ← → B A'))
        self._secret_hint.hide()
        col.addWidget(self._secret_hint, 0, center)
        col.addSpacing(20)

        for cls, icon, key, url in (
            (PrimaryPushButton, FluentIcon.GITHUB, 'about.open_github', self.GITHUB_URL),
            (PushButton, _discord_icon(), 'about.open_discord', DISCORD_URL),
        ):
            primary = cls is PrimaryPushButton
            button = self._tr(cls(''), key)
            self._buttons.append((button, icon, primary))
            _font(button, 15, QFont.Weight.DemiBold if primary else QFont.Weight.Normal)
            button.setFixedHeight(36)
            button.setIconSize(QSize(23, 16))
            button.clicked.connect(lambda _=False, u=url: QDesktopServices.openUrl(QUrl(u)))
            col.addWidget(button)
        col.addStretch(3)
        col.addWidget(_Sep())
        col.addSpacing(8)

        row = QHBoxLayout()
        row.setSpacing(12)
        photo = os.path.join(PHOTO_DIR, 'author.png')
        avatar = AvatarWidget(photo) if os.path.isfile(photo) else AvatarWidget()
        avatar.setText(self.AUTHOR_NAME)
        avatar._pirachest_no_sfx = True
        avatar.setFixedSize(44, 44)
        avatar.setRadius(22)
        row.addWidget(avatar, 0, Qt.AlignmentFlag.AlignVCenter)
        who = QVBoxLayout()
        who.setSpacing(0)
        self._made_by = StrongBodyLabel()
        self._made_by.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        role = _muted(self._tr(CaptionLabel(), 'about.developer_role'))
        role.setWordWrap(True)
        role.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        who.addWidget(self._made_by, 0, Qt.AlignmentFlag.AlignLeft)
        who.addWidget(role, 0, Qt.AlignmentFlag.AlignLeft)
        profile = self._tr(_link(self.AUTHOR_URL, height=24), 'about.profile', suffix=' ↗')
        profile.setToolTip('')
        who.addWidget(profile, 0, Qt.AlignmentFlag.AlignLeft)
        row.addLayout(who, 1)
        for w in (self._made_by, role):
            w.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.MinimumExpanding)
        col.addLayout(row)

    def _build_services(self, main):
        col = _card(main, 1)
        col.setSpacing(8)
        self._header(col, SubtitleLabel, 'about.services_title', FluentIcon.GLOBE, 'Services & sources')
        col.addSpacing(8)
        icons = (FluentIcon.GAME, FluentIcon.LIBRARY, FluentIcon.MOVIE, FluentIcon.VIDEO, FluentIcon.MUSIC, FluentIcon.SAVE)
        for index, ((key, services), icon) in enumerate(zip(_SERVICE_ROWS, icons)):
            if index:
                col.addWidget(_Sep())
            glyph = _Glyph(icon, 16, 28)
            self._icons.append(glyph)
            name = self._tr(StrongBodyLabel(), key)
            name.setWordWrap(True)
            name.setMinimumHeight(28)
            name.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
            host = _FlowHost(22, 2)
            for title, url in services:
                item = _link(url, title) if url else _muted(BodyLabel(title))
                item.setFixedHeight(28)
                host.addWidget(item)
            wrap = QVBoxLayout()
            wrap.setContentsMargins(0, 0, 0, 0)
            wrap.addWidget(_ServiceRow(glyph, name, host))
            col.addLayout(wrap, 1)  # rows share spare height evenly instead of fixed padding
        col.addStretch(0)

    def _build_thanks(self, bottom):
        col = _card(bottom, 2)
        self._thanks_card = col.parentWidget()
        self._header(col, StrongBodyLabel, 'about.special_thanks', FluentIcon.HEART)
        self._thanks = []
        for _ in range(4):
            label = BodyLabel()
            label.setWordWrap(True)
            label.setOpenExternalLinks(True)
            self._thanks.append(label)
            col.addWidget(label)
        col.addStretch(1)

    def _build_packages(self, bottom):
        col = _card(bottom, 3)
        self._packages_card = col.parentWidget()
        self._header(col, StrongBodyLabel, 'about.packages_title', FluentIcon.CODE, 'Built with')
        packages = _muted(CaptionLabel(',  '.join(n.replace('-', '\u2011') for n in _PACKAGES)))
        packages.setWordWrap(True)
        col.addWidget(packages)
        col.addStretch(1)

    def _ensure_snake(self):
        """Build the minigame overlay on first use so the page stays lightweight."""
        if self._snake_overlay is None:
            self._snake_overlay = _SnakeOverlay(self)
            self._snake_overlay.setGeometry(self.rect())
            self._snake_overlay.refresh_theme()
            self._snake_overlay.retranslate()
        return self._snake_overlay

    def _on_logo_clicked(self) -> None:
        overlay = self._snake_overlay
        if overlay is not None and overlay.isVisible():
            return
        self._logo_clicks += 1
        self._logo_timer.start(2500)
        if self._logo_clicks >= 10:
            self._reset_logo_clicks()
            self._ensure_snake().open_game()

    def _reset_logo_clicks(self) -> None:
        self._logo_clicks = 0
        self._logo_timer.stop()

    def _on_version_clicked(self) -> None:
        self._version_clicks += 1
        self._version_timer.start(1800)
        if self._version_clicks >= 3:
            self._reset_version_clicks()
            self._secret_hint.setVisible(True)

    def _reset_version_clicks(self) -> None:
        self._version_clicks = 0
        self._version_timer.stop()

    @staticmethod
    def _hyst(prev, value, limit, gap=24):
        # Hysteresis keeps the layout from flip-flopping right at a breakpoint.
        if prev is None:
            return value >= limit
        return value >= (limit - gap if prev else limit + gap)

    def _update_mode(self) -> None:
        w = self.width()
        wide = self._hyst(self._wide, w, self.WIDE_AT)
        margin = 28 if w >= 700 else 14
        sidebar = max(236, min(self.SIDEBAR, int(w * 0.3)))
        side = self._hyst(self._side, w - 2 * margin - ((sidebar + 16) if wide else 0), self.SIDE_BY_SIDE_AT)
        tier = (wide, side, margin, sidebar)
        if tier == self._tier:
            return
        self._tier = tier
        self._wide, self._side = wide, side
        root = self._root
        root.setDirection(QBoxLayout.Direction.LeftToRight if wide else QBoxLayout.Direction.TopToBottom)
        root.setContentsMargins(margin, margin, margin, margin)
        root.setSpacing(margin if margin < 28 else 16)
        root.setStretchFactor(self._main, 1)
        if wide:
            self._identity.setFixedWidth(sidebar)
        else:
            self._identity.setMinimumWidth(0)
            self._identity.setMaximumWidth(16777215)
        self._logo.setFixedSize(*(128 if wide else 96,) * 2)
        self._bottom.setDirection(QBoxLayout.Direction.LeftToRight if side else QBoxLayout.Direction.TopToBottom)
        self._bottom.setStretchFactor(self._thanks_card, 2)
        self._bottom.setStretchFactor(self._packages_card, 3)

    def _fit_wrapped(self) -> None:
        for label in self._identity.findChildren(QLabel):
            if label.wordWrap() and label.width() > 0:
                label.setMinimumHeight(label.heightForWidth(label.width()))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._update_mode()
        _after_paint(self._fit_wrapped)
        overlay = getattr(self, '_snake_overlay', None)
        if overlay is not None:
            overlay.setGeometry(self.rect())

    def hideEvent(self, event) -> None:
        overlay = getattr(self, '_snake_overlay', None)
        if overlay is not None and overlay.isVisible():
            overlay.close_game()
        super().hideEvent(event)

    def _apply_locale(self):
        for widget, key, default, suffix in self._texts:
            widget.setText((tr(key, default) if default else tr(key)) + suffix)
        self._version_lbl.setText(tr('about.version', version=VERSION_LABEL))
        self._made_by.setText(tr('about.made_by', name=self.AUTHOR_NAME))
        self._apply_theme_colors()
        if self._snake_overlay is not None:
            self._snake_overlay.retranslate()

    def _about_qss(self) -> str:
        colors = palette()
        primary = to_color(colors.get('primary_text', '#ffffff'), '#ffffff')
        link = to_color(colors.get('accent_text', colors.get('accent', '#4f7cff')), '#4f7cff')
        return (
            '#aboutPage TitleLabel, #aboutPage StrongBodyLabel { color: ' + primary.name() + '; }'
            '#aboutPage HyperlinkButton { color: ' + link.name() + '; background: transparent;'
            ' border: none; outline: none; padding: 0; margin: 0; text-align: left; }'
            '#aboutPage HyperlinkButton:hover, #aboutPage HyperlinkButton:focus'
            ' { outline: none; text-decoration: underline; }'
        )

    def _style_action_buttons(self) -> None:
        colors = palette()
        accent = to_color(colors.get('accent', '#4f7cff'), '#4f7cff')
        on_accent = to_color(colors.get('on_accent', '#ffffff'), '#ffffff')
        btn_bg = to_color(colors.get('btn_bg', colors.get('card_bg', '#2a2a2a')), '#2a2a2a')
        btn_hover = to_color(colors.get('btn_hover', btn_bg), btn_bg)
        btn_text = to_color(colors.get('btn_text', colors.get('primary_text', '#ffffff')), '#ffffff')
        dpr = self.devicePixelRatioF()
        for button, icon, primary in self._buttons:
            ink = on_accent if primary else btn_text
            QPushButton.setIcon(button, QIcon(_padded(icon, ink, 16, dpr)))
            button.setIconSize(QSize(23, 16))
            if primary:
                button.setStyleSheet(
                    'PrimaryPushButton { background-color: ' + accent.name() + '; color: ' + ink.name()
                    + '; border: none; outline: none; border-radius: 8px; padding: 8px 16px; font-weight: 600; }'
                    'PrimaryPushButton:hover { background-color: ' + _mix(accent, ink, 0.18).name() + '; }'
                    'PrimaryPushButton:pressed { background-color: ' + _mix(accent, ink, 0.10).name() + '; }'
                    'PrimaryPushButton:focus { border: none; outline: none; }'
                    'PrimaryPushButton:disabled { color: ' + _mix(ink, btn_bg, 0.4).name() + '; }')
            else:
                button.setStyleSheet(
                    'PushButton { background-color: ' + btn_bg.name() + '; color: ' + ink.name()
                    + '; border: none; outline: none; border-radius: 8px; padding: 8px 16px; }'
                    'PushButton:hover { background-color: ' + btn_hover.name() + '; }'
                    'PushButton:pressed { background-color: ' + _mix(btn_bg, ink, 0.10).name() + '; }'
                    'PushButton:focus { border: none; outline: none; }')

    def _reassert_styles(self) -> None:
        colors = palette()
        color = colors.get('accent_text', colors.get('accent', '#4f7cff'))
        for button in self._links:
            button.tint(color)
        for card in self._cards:
            card.retheme()
        self._style_action_buttons()

    def _apply_theme_colors(self):
        colors = palette()
        color = colors.get('accent_text', colors.get('accent', '#4f7cff'))
        qss = settings_qss(('#aboutPage',)) + self._about_qss()
        state = (qss, str(color), str(_muted_color()),
                 str(colors.get('primary_text', '')), str(colors.get('card_bg', '')),
                 str(colors.get('section_card_bg', '')), str(colors.get('accent', '')),
                 str(colors.get('on_accent', '')), str(colors.get('btn_bg', '')),
                 str(colors.get('btn_hover', '')), str(colors.get('btn_text', '')))
        if self._theme_state == state:
            return
        self._theme_state = state
        if self.styleSheet() != qss:
            self.setStyleSheet(qss)
        for button in self._links:
            button.tint(color)
        accent_ink = to_color(color, '#4f7cff')
        body_ink = to_color(colors.get('primary_text', '#ffffff'), '#ffffff')
        for glyph in self._icons:
            glyph.tint(accent_ink)
        for glyph in self._header_icons:
            glyph.tint(body_ink)
        muted = _muted_color()
        for label in self._muted_labels:
            label.setTextColor(muted, muted)
        for card in self._cards:
            card.retheme()
        for sep in self._seps:
            sep.update()
        self._style_action_buttons()
        self._reassert.start()

        def link(url, text):
            return f'<a href="{url}" style="color:{color}; text-decoration:none;">{text}</a>'

        texts = (
            tr('about.logo_credit', name=link(self.LOGO_ARTIST_URL, self.LOGO_ARTIST_REDDIT_USER)),
            tr('about.ambiance_credit', 'Ambiance track created by {name}',
               name=link(self.AMBIANCE_ARTIST_URL, self.AMBIANCE_ARTIST_NAME)),
            tr('about.reze_credit_content'),
            tr('about.mangadex_credit_content'),
        )
        for label, text in zip(self._thanks, texts):
            label.setText(text)
        if self._snake_overlay is not None:
            self._snake_overlay.refresh_theme()
