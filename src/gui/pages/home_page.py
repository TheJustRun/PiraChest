import importlib
import itertools
import json
import logging
import math
import os
import random
import time
from contextlib import suppress
from functools import lru_cache, partial
from itertools import zip_longest
from types import SimpleNamespace
from typing import Optional
from PySide6.QtCore import QEasingCurve, QEvent, QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, QUrl, QVariantAnimation, Signal
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QTransform
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget
from qfluentwidgets import FluentIcon, SmoothScrollArea, SubtitleLabel, TitleLabel, TransparentToolButton
from src.core.artwork import FIT
from ..stuff.grid import PosterStrip, _LIFT, images
from src.core.config import continue_store, home_row_order, paths as app_paths, settings as app_settings, is_tab_enabled, tab_visibility_bus
from src.core.theme import palette, register_theme_refresh, apply_tool_button_theme, themed_icon, to_color, fade_in, animations_enabled
from src.core.translations import current_language, register_locale_refresh, tr
from src.gui.design import after_paint as _after_paint, alpha as _alpha, font as _font, live_tip as _live_tip
logger = logging.getLogger(__name__)
_ICON_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'photos')
_PROVIDER_ICONS = None
_PROVIDER_LABELS = None


def _provider_maps():
    global _PROVIDER_ICONS, _PROVIDER_LABELS
    if _PROVIDER_LABELS is None:
        try:
            from src.core.repacks.base import SOURCE_ICON_FILES, SOURCE_SHORT_LABELS
        except Exception:
            logger.exception('Repack source maps unavailable for Home')
            SOURCE_ICON_FILES, SOURCE_SHORT_LABELS = {}, {}
        _PROVIDER_ICONS = SOURCE_ICON_FILES
        _PROVIDER_LABELS = SOURCE_SHORT_LABELS
    return _PROVIDER_ICONS, _PROVIDER_LABELS


def _provider_icons():
    return _provider_maps()[0]


def _provider_labels():
    return _provider_maps()[1]


_badge_cache: dict[str, QPixmap] = {}


def _provider_badge(provider: str):
    pix = _badge_cache.get(provider)
    if pix is None:
        icon_file = _provider_icons().get(provider or '')
        icon_path = os.path.join(_ICON_DIR, icon_file) if icon_file else None
        if not (icon_path and os.path.isfile(icon_path)):
            return None
        icon = QPixmap(icon_path).scaled(22, 22, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        if icon.isNull():
            return None
        pix = QPixmap(28, 28)
        pix.fill(Qt.GlobalColor.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 150))
        p.drawRoundedRect(0, 0, 28, 28, 6, 6)
        p.drawPixmap((28 - icon.width()) // 2, (28 - icon.height()) // 2, icon)
        p.end()
        _badge_cache[provider] = pix
    return None if pix.isNull() else pix


_lazy_cache: dict = {}


_DEFAULT_BACKDROP = '#ff6a3d'
_colors: dict = {}


def _dominant_color(pixmap: QPixmap) -> Optional[QColor]:
    image = pixmap.scaled(24, 36, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.FastTransformation).toImage()
    buckets: dict = {}
    for y in range(image.height()):
        for x in range(image.width()):
            h, sat, val, _ = image.pixelColor(x, y).getHsv()
            if h < 0 or val < 25:
                continue
            weight = sat / 255.0 + 0.05
            key = h // 30
            total = buckets.get(key)
            if total is None:
                buckets[key] = [weight, h * weight, sat * weight, val * weight]
            else:
                total[0] += weight
                total[1] += h * weight
                total[2] += sat * weight
                total[3] += val * weight
    if not buckets:
        return None
    w, h, sat, val = max(buckets.values(), key=lambda b: b[0])
    return QColor.fromHsv(int(h / w) % 360, int(sat / w), int(val / w))
def _art_color(source: str, pixmap: QPixmap) -> Optional[QColor]:
    if source not in _colors:
        color = _dominant_color(pixmap)
        if color is not None:
            h, s, v, _ = color.getHsv()
            color = QColor.fromHsv(h, max(90, min(220, s)), max(70, min(190, v)))
        if len(_colors) >= 128:
            _colors.pop(next(iter(_colors)))
        _colors[source] = color
    return _colors[source]


_LANG_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'lang')
_KIND_META = {
    'repack': ('home.dashboard_popular_eyebrow', 'home.dashboard_popular_body', 'pc_games_enabled', ('repacks', 'fitgirl')),
    'movie': ('home.dashboard_popular_movie_eyebrow', 'home.dashboard_popular_movie_body', 'tv_enabled', ('tv', 'movies')),
    'show': ('home.dashboard_popular_show_eyebrow', 'home.dashboard_popular_show_body', 'tv_enabled', ('tv', 'series')),
    'anime': ('home.dashboard_popular_anime_eyebrow', 'home.dashboard_popular_anime_body', 'tv_enabled', ('tv', 'anime')),
    'music': ('music.new_from', 'home.dashboard_popular_music_body', 'music_enabled', ('music', 'music')),
    'manga': ('home.dashboard_popular_manga_eyebrow', 'home.dashboard_popular_manga_body', 'books_enabled', ('books', 'manga')),
}


_playlist_cache = (None, [])


def _file_stamp(path: str):
    try:
        stat = os.stat(path)
        return (stat.st_mtime_ns, stat.st_size)
    except OSError:
        return None


def _n_songs(n: int) -> str:
    if n == 1:
        return tr('music.one_song').format(n=n)
    if n == 2:
        return tr('music.two_songs').format(n=n)
    if 3 <= n % 100 <= 10:
        return tr('music.few_songs').format(n=n)
    return tr('music.n_songs').format(n=n)


def _saved_playlists() -> list:
    global _playlist_cache
    path = os.path.join(app_paths.config_dir, 'music', 'music_playlists.json')
    covers_path = os.path.join(app_paths.app_data_dir, 'music_covers', 'pl_covers.json')
    stamp = (current_language(), _file_stamp(path), _file_stamp(covers_path))
    if stamp == _playlist_cache[0]:
        return _playlist_cache[1]
    try:
        with open(path, 'r', encoding='utf-8') as fh:
            entries = json.load(fh).get('playlists', [])
    except (OSError, ValueError, AttributeError):
        _playlist_cache = (stamp, [])
        return []
    if not isinstance(entries, list):
        _playlist_cache = (stamp, [])
        return []
    custom = {}
    with suppress(OSError, ValueError):
        with open(covers_path, encoding='utf-8') as fh:
            custom = json.load(fh)
    playlists = []
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            continue
        songs = entry.get('songs')
        covers = ([song.get('artwork_url') or song.get('cover_url') for song in songs if isinstance(song, dict)]
                  if isinstance(songs, list) else [])
        chosen = custom.get(entry.get('id'))
        if chosen and covers:
            covers.insert(0, chosen)
            covers.pop()
        playlists.append(SimpleNamespace(
            id=entry.get('id') or str(index),
            name=entry.get('name') or tr('music.untitled'),
            songs=[SimpleNamespace(cover_url=cover) for cover in covers],
        ))
    _playlist_cache = (stamp, playlists)
    return playlists


_splash_cache: dict = {}


def _splash_lines(lang: str) -> list:
    for code in (lang, 'en'):
        path = os.path.join(_LANG_DIR, 'splash', f'sp_{code}.txt')
        try:
            stamp = os.stat(path).st_mtime_ns
            hit = _splash_cache.get(path)
            if hit is None or hit[0] != stamp:
                with open(path, encoding='utf-8') as fh:
                    hit = _splash_cache[path] = (stamp, [x.strip() for x in fh if x.strip()])
        except OSError:
            continue
        if hit[1]:
            return hit[1]
    return []


class _SplashLabel(QLabel):
    _BASE_ANGLE = -14.0
    _WOBBLE_DEGREES = 3.5
    _MAX_SCALE = 1.05
    _BOB = 2.0
    _PERIOD_MS = 5000
    _THROBS = 3
    _FONT_PX = 15

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        font = self.font()
        font.setBold(True)
        font.setPixelSize(self._FONT_PX)
        self.setFont(font)
        self._text_color = QColor('#ffd166')
        self._shadow_color = QColor(0, 0, 0, 130)
        self._pm: Optional[QPixmap] = None
        self._t = 0.0
        self._base = self._BASE_ANGLE
        self._started_at = 0.0
        self._clock = QTimer(self)
        self._clock.setInterval(50)
        self._clock.setTimerType(Qt.TimerType.CoarseTimer)
        self._clock.timeout.connect(self._advance)

    def setText(self, text: str) -> None:
        super().setText(text)
        self._pm = None
        self.update()

    def fit_width(self, avail: float) -> None:
        size = self._FONT_PX
        if avail > 0 and self.text():
            font = self.font()
            font.setPixelSize(self._FONT_PX)
            width = QFontMetrics(font).horizontalAdvance(self.text())
            target = max(80.0, (avail - 28.0) / 0.98)
            if width > target:
                size = max(9, min(self._FONT_PX, int(self._FONT_PX * target / width)))
        if size == self.font().pixelSize():
            return
        font = self.font()
        font.setPixelSize(size)
        self.setFont(font)
        self._pm = None
        self.update()

    def set_base_angle(self, degrees: float) -> None:
        self._base = degrees
        self.update()

    def set_color(self, color: str) -> None:
        self._text_color = QColor(color)
        self._pm = None
        self.update()

    def start_animation(self) -> None:
        if not self._clock.isActive():
            self._started_at = time.perf_counter() - self._t * (self._PERIOD_MS / 1000.0)
            self._clock.start()

    def stop_animation(self) -> None:
        self._clock.stop()

    def _advance(self) -> None:
        self._t = ((time.perf_counter() - self._started_at) * 1000.0 / self._PERIOD_MS) % 1.0
        self.update()

    def _raster(self) -> QPixmap:
        k = self.devicePixelRatioF() * 2
        fm = self.fontMetrics()
        text = self.text()
        w, h = fm.horizontalAdvance(text) + 4, fm.height() + 4
        pm = QPixmap(int(w * k) + 1, int(h * k) + 1)
        pm.setDevicePixelRatio(k)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setFont(self.font())
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        box = QRectF(0, 0, w, h)
        p.setPen(self._shadow_color)
        p.drawText(box.translated(1.0, 1.0), Qt.AlignmentFlag.AlignCenter, text)
        p.setPen(self._text_color)
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
        p.end()
        return pm

    def paintEvent(self, event) -> None:
        if not self.text():
            return
        if self._pm is None or self._pm.devicePixelRatio() != self.devicePixelRatioF() * 2:
            self._pm = self._raster()
        pm = self._pm
        turn = self._t * 6.283185307179586
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.SmoothPixmapTransform | QPainter.RenderHint.Antialiasing)
        center = QRectF(self.rect()).center()
        painter.translate(center.x(), center.y() + math.sin(turn * 2 + 1.3) * self._BOB)
        painter.rotate(self._base + math.sin(turn) * self._WOBBLE_DEGREES)
        scale = 1.0 + (self._MAX_SCALE - 1.0) * (0.5 + 0.5 * math.sin(turn * self._THROBS))
        painter.scale(scale, scale)
        k = pm.devicePixelRatio()
        painter.drawPixmap(QPointF(-pm.width() / k / 2, -pm.height() / k / 2), pm)
        painter.end()


def _lazy(module: str, attr: Optional[str] = None, package: Optional[str] = None):
    key = (module, attr)
    if key not in _lazy_cache:
        try:
            mod = importlib.import_module(module, package)
            if attr:
                try:
                    val = getattr(mod, attr)
                except AttributeError:
                    val = importlib.import_module(f'{mod.__name__}.{attr}')
            else:
                val = mod
            _lazy_cache[key] = val
        except Exception:
            logger.exception('%s unavailable for Home', module)
            _lazy_cache[key] = None
    return _lazy_cache[key]


def _on(key: str) -> bool:
    return bool(getattr(app_settings, key, False))


def _shown(key: str) -> bool:
    return bool(getattr(app_settings, f'home_show_{key}', True))


@lru_cache(maxsize=512)
def _clean_repack_title(raw: str) -> str:
    title = raw or ''
    try:
        from src.core.repacks.base import display_title

        return display_title(title) or title
    except Exception:
        logger.debug('Could not clean repack title', exc_info=True)
        return title


def _entry_title(entry) -> str:
    try:
        from src.core.repacks.base import entry_display_title

        return entry_display_title(entry) or tr('download.unknown')
    except Exception:
        logger.debug('Could not read repack entry title', exc_info=True)
        return _clean_repack_title(getattr(entry, 'title', '') or '') or tr('download.unknown')


def _set_scroll_content(area: QScrollArea, widget: QWidget) -> None:
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setWidgetResizable(True)
    area.setStyleSheet('QScrollArea{background:transparent;border:none;}')
    area.setWidget(widget)
    widget.setAutoFillBackground(False)
    area.viewport().setAutoFillBackground(False)


def _palette_colors() -> tuple:
    c = palette()
    return to_color(c['primary_text']), to_color(c['muted']), to_color(c['surface_tint'])


_backdrops: dict = {}


def _soft_backdrop(pixmap: QPixmap, grain: int = 6) -> QPixmap:
    key = (pixmap.cacheKey(), grain)
    back = _backdrops.get(key)
    if back is None:
        smooth = Qt.TransformationMode.SmoothTransformation
        stretch = Qt.AspectRatioMode.IgnoreAspectRatio
        back = pixmap.scaled(grain, grain * 4 // 3, stretch, smooth).scaled(grain * 6, grain * 8, stretch, smooth)
        if len(_backdrops) >= 64:
            _backdrops.pop(next(iter(_backdrops)))
        _backdrops[key] = back
    return back


def _cover_source(pixmap: QPixmap, target: QRectF) -> QRectF:
    w, h = pixmap.width(), pixmap.height()
    ratio = target.width() / target.height()
    cw, ch = min(w, h * ratio), min(h, w / ratio)
    return QRectF((w - cw) / 2, (h - ch) / 2, cw, ch)


class _Card:
    WIDTH = HEIGHT = 0
    IMG = (0, 0)
    SCRIM_END = (0, 0)
    ART_RADIUS = 9
    removable = False
    CONTAIN = True
    _uids = itertools.count()

    def x_rect(self) -> QRect:
        return QRect(self.WIDTH - 32, 4, 28, 28)

    def __init__(self, key: str, title: str, subtitle: str = '', provider: Optional[str] = None,
                 progress: Optional[float] = None):
        self.uid = next(self._uids)
        self.key, self.title, self.subtitle = str(key), title, subtitle
        self.provider, self.progress = provider, progress
        self.image: Optional[str] = None
        self.on_click = None

    def set_image_path(self, path: Optional[str]) -> None:
        self.image = path or None

    def min_height(self) -> int:
        return self.HEIGHT

    def art_rect(self) -> QRectF:
        raise NotImplementedError

    def paint_details(self, p: QPainter, base_font: QFont, pal: dict, hover: bool) -> None:
        raise NotImplementedError

    def render(self, pixmap: Optional[QPixmap], height: int, ratio: float, base_font: QFont, state: str) -> QPixmap:
        pal = palette()
        hover = state != 'normal'
        out = QPixmap(round(self.WIDTH * ratio), round(height * ratio))
        out.setDevicePixelRatio(ratio)
        out.fill(Qt.GlobalColor.transparent)
        base = self.surface(_alpha(to_color(pal['card_hover' if hover else 'card_bg']), 225), pixmap, hover)
        rect = QRectF(0, 0, self.WIDTH, height)
        shape = QPainterPath()
        shape.addRoundedRect(rect, 14, 14)
        p = QPainter(out)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
                         | QPainter.RenderHint.TextAntialiasing)
        p.fillRect(rect, base)
        if pixmap is not None:
            self.paint_backdrop(p, rect, pixmap, base, hover)
        art = self.art_rect()
        if pixmap is not None:
            if self.CONTAIN:
                k = min(art.width() / pixmap.width(), art.height() / pixmap.height())
                c, w, h = art.center(), pixmap.width() * k, pixmap.height() * k
                art = QRectF(c.x() - w / 2, c.y() - h / 2, w, h)
            source = _cover_source(pixmap, art)
            texture = QPixmap(pixmap)
            texture.setDevicePixelRatio(1.0)
            brush = QBrush(texture)
            sx, sy = art.width() / source.width(), art.height() / source.height()
            brush.setTransform(QTransform(sx, 0, 0, sy, art.x() - source.x() * sx, art.y() - source.y() * sy))
        else:
            brush = QBrush(to_color(pal['poster_fallback_bg']))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(brush)
        p.drawRoundedRect(art, self.ART_RADIUS, self.ART_RADIUS)
        if pixmap is None:
            icon = themed_icon('home.poster_placeholder', FluentIcon.PHOTO, size=32, color=pal['muted'])
            icon.paint(p, QRect(int(art.center().x()) - 16, int(art.center().y()) - 16, 32, 32))
        elif hover:
            p.setBrush(QColor(255, 255, 255, 14))
            p.drawRoundedRect(art, self.ART_RADIUS, self.ART_RADIUS)

        self.shown_art = art
        self.paint_details(p, base_font, pal, hover)

        if state == 'pressed':
            p.fillRect(rect, QColor(0, 0, 0, 35))
        outside = QPainterPath()
        outside.addRect(rect)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
        p.fillPath(outside.subtracted(shape), QColor(0, 0, 0, 255))
        p.end()
        return out

    def surface(self, base: QColor, pixmap: Optional[QPixmap], hover: bool) -> QColor:
        return base

    def paint_backdrop(self, p: QPainter, rect: QRectF, pixmap: QPixmap, base: QColor, hover: bool) -> None:
        back = _soft_backdrop(pixmap)
        light = to_color(palette()['page_bg']).lightness() > 150
        p.setOpacity((0.42 if hover else 0.32) if light else (0.8 if hover else 0.65))
        p.drawPixmap(rect, back, _cover_source(back, rect))
        p.setOpacity(1.0)
        scrim = QLinearGradient(rect.topLeft(), QPointF(self.SCRIM_END[0] * rect.width(), self.SCRIM_END[1] * rect.height()))
        for stop, alpha in ((0.0, 40), (0.55, 120), (1.0, 190)) if light else ((0.0, 0), (0.55, 70), (1.0, 140)):
            scrim.setColorAt(stop, _alpha(base, alpha))
        p.fillRect(rect, scrim)

    def paint_text(self, p: QPainter, base_font: QFont, pal: dict, left: int, top: int, width: int) -> None:
        title_font = _font(base_font, 14, QFont.Weight.DemiBold)
        metrics = QFontMetrics(title_font)
        p.setFont(title_font)
        p.setPen(to_color(pal['primary_text']))
        y = top
        for line in _two_lines(metrics, self.title, width).split('\n'):
            p.drawText(left, y + metrics.ascent(), line)
            y += metrics.height()
        if self.subtitle:
            sub_font = _font(base_font, 12)
            sub_metrics = QFontMetrics(sub_font)
            p.setFont(sub_font)
            p.setPen(to_color(pal['muted']))
            p.drawText(left, y + 3 + sub_metrics.ascent(),
                       sub_metrics.elidedText(self.subtitle, Qt.TextElideMode.ElideRight, width))


def _two_lines(fm, text: str, width: int) -> str:
    width -= 1
    words, line, i = text.split(), '', 0
    while i < len(words):
        trial = f'{line} {words[i]}'.strip()
        if line and fm.horizontalAdvance(trial) > width:
            break
        line, i = trial, i + 1
    tail = ' '.join(words[i:]).rstrip(' -\u2013+/,:')
    elide = Qt.TextElideMode.ElideRight
    return fm.elidedText(line, elide, width) + (f'\n{fm.elidedText(tail, elide, width)}' if tail else '')


class _PosterCard(_Card):
    WIDTH, IMG = 160, (144, 204)
    SCRIM_END = (0, 1)

    def min_height(self) -> int:
        return self.IMG[1] + 62 + (18 if self.subtitle else 0)

    def art_rect(self) -> QRectF:
        return QRectF(8, 8, *self.IMG)

    def paint_details(self, p: QPainter, base_font: QFont, pal: dict, hover: bool) -> None:
        badge = _provider_badge(self.provider or '')
        if badge is not None:
            p.drawPixmap(14, 14, badge)
        self.paint_text(p, base_font, pal, 8, self.IMG[1] + 16, self.WIDTH - 16)


class _AlbumCard(_PosterCard):
    IMG = (144, 144)


class _WideCard(_Card):
    WIDTH, HEIGHT, IMG = 320, 116, (68, 96)
    SCRIM_END = (1, 0)
    removable = False
    tint: Optional[QColor] = None

    def surface(self, base: QColor, pixmap: Optional[QPixmap], hover: bool) -> QColor:
        color = _art_color(self.image, pixmap) if pixmap is not None and self.image else None
        if color is not None:
            h, sat, val, _ = color.getHsv()
            color = QColor.fromHsv(h, sat, max(val, 175))
        self.tint = color
        return base

    def x_rect(self) -> QRect:
        return QRect(self.WIDTH - 32, 4, 28, 28)

    def _paint_x(self, p: QPainter, hover: bool) -> None:
        c = QPointF(self.x_rect().center())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 120 if hover else 70))
        p.drawEllipse(c, 9, 9)
        p.setPen(QPen(QColor(255, 255, 255, 235 if hover else 170), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(c + QPointF(-3.2, -3.2), c + QPointF(3.2, 3.2))
        p.drawLine(c + QPointF(-3.2, 3.2), c + QPointF(3.2, -3.2))

    def art_rect(self) -> QRectF:
        return QRectF(10, 10, *self.IMG)

    def paint_details(self, p: QPainter, base_font: QFont, pal: dict, hover: bool) -> None:
        art = self.art_rect()
        if hover:
            c = art.center()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 90))
            p.drawRoundedRect(self.shown_art, 9, 9)
            p.setBrush(QColor(255, 255, 255, 235))
            p.drawEllipse(c, 17, 17)
            play = QPainterPath(c + QPointF(-4.5, -7.5))
            play.lineTo(c + QPointF(8, 0))
            play.lineTo(c + QPointF(-4.5, 7.5))
            play.closeSubpath()
            p.fillPath(play, QColor('#111111'))
        left = int(art.right()) + 14
        width = self.WIDTH - left - (34 if self.removable else 14)
        self.paint_text(p, base_font, pal, left, 16, width)
        if self.removable:
            self._paint_x(p, hover)
        width = self.WIDTH - left - 14
        if self.progress is None:
            return
        value = max(0.0, min(100.0, self.progress))
        row = QRectF(left, art.bottom() - 13, width, 14)
        p.setFont(_font(base_font, 11, QFont.Weight.DemiBold))
        p.setPen(to_color(pal['muted']))
        p.drawText(row, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f'{value:.0f}%')
        track = QRectF(left, row.center().y() - 2, width - 40, 4)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_alpha(to_color(pal['primary_text']), 32))
        p.drawRoundedRect(track, 2, 2)
        if value:
            accent = self.tint or to_color(pal['accent'])
            fill = QRectF(track.left(), track.top(), max(4.0, track.width() * value / 100), 4)
            grad = QLinearGradient(fill.topLeft(), fill.topRight())
            grad.setColorAt(0.0, accent.darker(118))
            grad.setColorAt(1.0, accent.lighter(112))
            p.setBrush(grad)
            p.drawRoundedRect(fill, 2, 2)


class _PlaylistCard(_WideCard):
    IMG = (96, 96)


class _CardStrip(PosterStrip):
    committed = Signal()
    removed = Signal(object)
    _SNAP = False
    _PRELOAD = 6
    _GRACE_MS = 150
    _HOVER_CURSOR = Qt.CursorShape.ArrowCursor
    _MARGIN = (2, 14)

    def __init__(self, height: int):
        card_h = self._nominal_h = height - sum(self._MARGIN)
        super().__init__(cell_w=_PosterCard.WIDTH, poster_h=card_h, cover_attrs=('image',), key_attr='uid',
                         title_attr='title', show_caption=False, img_size=_PosterCard.IMG, cell_h=card_h,
                         gap=14, pad=2, top=self._MARGIN[0], height=height, colors_fn=_palette_colors)
        self._snaps: dict = {}
        self._badges: dict[int, QRect] = {}
        self._home_pix: dict = {}
        self._home_wait: set = set()
        self._home_owner = QObject(self)
        self._staged: Optional[list] = None
        self._items: list = []
        self._keys: set = set()
        self._born: set = set()
        self._dying = None
        self._x_card = None
        self._t = 1.0
        self._fx = QVariantAnimation(self)
        self._fx.setDuration(150)
        self._fx.setStartValue(0.0)
        self._fx.setEndValue(1.0)
        self._fx.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fx.valueChanged.connect(self._on_fx)
        self._fx.finished.connect(self._end_fx)
        self._need: set = set()
        self.count = 0
        self._grace = QTimer(self)
        self._grace.setSingleShot(True)
        self._grace.timeout.connect(self._commit)
        self.poster_clicked.connect(self._on_card_clicked)

    def _home_request(self, src: str) -> None:
        if src in self._home_wait:
            return
        self._home_wait.add(src)
        size = QSize(*self._img) if isinstance(self._img, tuple) else self._img
        images.get(src, size, partial(self._home_loaded, src), mode=FIT, owner=self._home_owner)

    def _home_loaded(self, src: str, pixmap) -> None:
        self._home_wait.discard(src)
        if pixmap is not None and not pixmap.isNull():
            if len(self._home_pix) >= 48:
                self._home_pix.pop(next(iter(self._home_pix)))
            self._home_pix[src] = pixmap
            self.viewport().update()
        if self._staged is not None and not self._need & self._home_wait:
            self._commit()

    def _on_card_clicked(self, card) -> None:
        callback = getattr(card, 'on_click', None)
        if callback is None:
            return
        try:
            callback(card.key)
        except Exception:
            logger.exception('Home card click failed')

    def set_cards(self, cards: list) -> None:
        self._staged = cards
        self._need = set()
        if cards:
            for card in cards[:self._PRELOAD]:
                src = card.image
                if src and src not in self._home_pix and images.peek(src, cards[0].IMG, mode=FIT) is None:
                    self._need.add(src)
                    self._home_request(src)
        if self._need & self._home_wait:
            self._grace.start(self._GRACE_MS)
        else:
            self._commit()

    def patch(self, cards: list) -> bool:
        if (self._staged is not None or self._dying is not None or len(cards) != len(self._items)
                or any(a.key != b.key for a, b in zip(cards, self._items))):
            return False
        for old, new in zip(self._items, cards):
            if old.progress != new.progress:
                old.progress = new.progress
                for k in [k for k in self._snaps if k[0] == old.uid]:
                    del self._snaps[k]
        self.viewport().update()
        return True

    def _run_fx(self) -> None:
        self._fx.stop()
        self._t = 0.0
        self._fx.start()

    def _on_fx(self, value) -> None:
        self._t = float(value)
        self.viewport().update()

    def _end_fx(self) -> None:
        self._t = 1.0
        self._born = set()
        if self._dying is not None:
            self.removed.emit(self._dying)

    def _life(self, key: str) -> float:
        if self._dying is not None and self._dying.key == key:
            return 1.0 - self._t
        return self._t if key in self._born else 1.0

    def _x_hit(self, point: QPoint):
        for pos, card in enumerate(self._items):
            if card.removable and card.x_rect().translated(self._cell_rect(pos).topLeft()).contains(point):
                return card
        return None

    def mousePressEvent(self, event) -> None:
        card = self._x_hit(event.position().toPoint()) if event.button() == Qt.MouseButton.LeftButton else None
        if card is not None and self._dying is None:
            self._x_card = card
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        card, self._x_card = self._x_card, None
        if card is not None:
            if self._x_hit(event.position().toPoint()) is card:
                self._dying = card
                if animations_enabled():
                    self._run_fx()
                else:
                    self.removed.emit(card)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _commit(self) -> None:
        self._grace.stop()
        cards, self._staged = self._staged, None
        if cards is None:
            return
        value = self._bar().value()
        if cards:
            self._cw, self._img = cards[0].WIDTH, cards[0].IMG

        self._cell_h = max([self._nominal_h] + [card.min_height() for card in cards])
        self.setFixedHeight(self._cell_h + sum(self._MARGIN))
        self._snaps.clear()
        self._badges.clear()
        keys = {card.key for card in cards}
        fresh = keys - self._keys if self._keys and animations_enabled() else set()
        self._keys, self._items, self._dying, self._born = keys, cards, None, fresh
        self.set_entries(cards)
        self._bar().setValue(value)
        if fresh:
            self._run_fx()
        self.count = len(cards)
        self.committed.emit()

    def _render(self, card: _Card, pixmap: Optional[QPixmap], state: str) -> QPixmap:
        pal = palette()
        key = (card.uid, state, pixmap.cacheKey() if pixmap else 0, pal['card_bg'], pal['accent'])
        render = self._snaps.pop(key, None)
        if render is None:
            render = card.render(pixmap, self._cell_h, self.devicePixelRatioF(), self.font(), state)
            if card.provider in _badge_cache:
                self._badges[card.uid] = QRect(14, 14, 28, 28)
            if len(self._snaps) >= 24:
                del self._snaps[next(iter(self._snaps))]
        self._snaps[key] = render
        return render

    def hideEvent(self, event) -> None:
        self._snaps.clear()
        super().hideEvent(event)

    def _paint_card(self, p, pos: int, cell: QRect) -> None:
        card = self._entry(pos)
        src = self._src(pos)
        pixmap = None
        if src:
            pixmap = images.peek(src, self._img, mode=FIT) or self._home_pix.get(src)
            if pixmap is not None and pixmap.isNull():
                pixmap = None
            if pixmap is None:
                self._home_request(src)
        life = self._life(card.key)
        if life <= 0:
            return
        anim = life < 1
        if anim:
            p.save()
            center = QPointF(cell.center())
            scale = 0.92 + 0.08 * life
            p.translate(center)
            p.scale(scale, scale)
            p.translate(-center)
            p.setOpacity(life)
        top = cell.topLeft()
        if self._pressed == pos and self._x_card is None:
            p.drawPixmap(top, self._render(card, pixmap, 'pressed'))
        else:
            p.drawPixmap(top, self._render(card, pixmap, 'normal'))
            fade = min(1.0, self._lift.get(pos, 0.0) / _LIFT)
            if fade:
                p.setOpacity(life * fade)
                p.drawPixmap(top, self._render(card, pixmap, 'hover'))
                if not anim:
                    p.setOpacity(1.0)
        if anim:
            p.restore()

    def _tip(self, pos: int, point: QPoint) -> str:
        card = self._entry(pos)
        if card.removable and card.x_rect().translated(self._cell_rect(pos).topLeft()).contains(point):
            return tr('home.dashboard_continue_remove')
        badge = self._badges.get(card.uid)
        if badge is None or not badge.translated(self._cell_rect(pos).topLeft()).contains(point):
            return ''
        return _provider_labels().get(card.provider, card.provider)

    def _apply_colors(self) -> None:
        self._snaps.clear()
        super()._apply_colors()


def _covered(widget) -> bool:
    return bool(getattr(widget.window(), '_splash_active', False))


class _CardRow(QWidget):
    def __init__(self, title: str, on_see_all=None, row_height: int = 290):
        super().__init__()
        self._sig = None
        self._enabled = True
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(10)
        header = QHBoxLayout()
        self.title_lbl = SubtitleLabel(title)
        header.addWidget(self.title_lbl, 1)
        if on_see_all is not None:
            btn = TransparentToolButton(themed_icon('home.see_all_chevron', FluentIcon.RIGHT_ARROW), self)

            def _refresh_chevron(*_a) -> None:
                btn.setIcon(themed_icon('home.see_all_chevron', FluentIcon.RIGHT_ARROW))

            _refresh_chevron()
            register_theme_refresh(btn, _refresh_chevron)
            apply_tool_button_theme(btn)
            _live_tip(btn, lambda: tr('home.dashboard_see_all'))
            btn.clicked.connect(lambda *_: on_see_all())
            header.addWidget(btn)
        outer.addLayout(header)
        self._strip = _CardStrip(row_height)
        outer.addWidget(self._strip)
        self.on_context = None
        self.on_remove = None
        self._strip.removed.connect(self._forward_remove)
        self._strip.context_requested.connect(self._forward_context)
        self._strip.committed.connect(self._sync)
        self.hide()

    def _forward_remove(self, card) -> None:
        if self.on_remove is not None:
            self.on_remove(card)

    def _forward_context(self, card, pos) -> None:
        if self.on_context is not None:
            self.on_context(card, pos)

    def set_cards(self, cards: list) -> None:
        shape = tuple((card.key, card.title, card.subtitle, card.image, card.provider) for card in cards)
        sig = (shape, tuple(card.progress for card in cards))
        if self._sig == sig:
            return
        same = self._sig is not None and self._sig[0] == shape
        self._sig = sig
        if not (same and self._strip.patch(cards)):
            self._strip.set_cards(cards)

    def set_enabled(self, flag: bool) -> None:
        self._enabled = flag
        self._sync()

    def _sync(self) -> None:
        show = self._enabled and self._strip.count > 0
        reveal = show and self.isHidden() and animations_enabled() and not _covered(self)
        self.setVisible(show)
        if reveal:
            fade_in(self, 150)


class _HeroCard(_Card):
    HEIGHT, IMG = 232, (155, 232)
    CONTAIN = False
    ART_RADIUS = 0

    def __init__(self, eyebrow: str, title: str, body: str, action: str, poster: Optional[str]):
        super().__init__('featured', title, body)
        self.eyebrow, self.action = eyebrow, action
        self.color: Optional[QColor] = None
        self.set_image_path(poster)

    def art_rect(self) -> QRectF:
        return QRectF(0, 0, *self.IMG)

    def surface(self, base: QColor, pixmap: Optional[QPixmap], hover: bool) -> QColor:
        if not self.image:
            return base
        color = _art_color(self.image, pixmap) if pixmap is not None else None
        self.color = color or QColor(_DEFAULT_BACKDROP)
        return self.color.lighter(108) if hover else QColor(self.color)

    def paint_backdrop(self, p: QPainter, rect: QRectF, pixmap: QPixmap, base: QColor, hover: bool) -> None:
        shade = QLinearGradient(rect.topLeft(), rect.bottomRight())
        shade.setColorAt(0.0, base.lighter(106))
        shade.setColorAt(1.0, base.darker(112))
        p.fillRect(rect, shade)
        wide = rect.adjusted(self.IMG[0], 0, 0, 0)
        back = _soft_backdrop(pixmap, 24)
        p.setOpacity(0.65)
        p.drawPixmap(wide, back, _cover_source(back, wide))
        p.setOpacity(1.0)
        veil = QLinearGradient(wide.topLeft(), wide.topRight())
        for stop, alpha in ((0.0, 255), (0.4, 245), (0.8, 120), (1.0, 40)):
            veil.setColorAt(stop, _alpha(base, alpha))
        p.fillRect(wide, veil)

    def paint_details(self, p: QPainter, base_font: QFont, pal: dict, hover: bool) -> None:
        solid = self.color
        text = to_color(pal['primary_text'])
        if solid is not None:
            text = QColor('#1a1a1a' if solid.lightness() > 165 else '#ffffff')
        muted = _alpha(text, 220)
        left = self.IMG[0] + 28
        width = max(1, self.WIDTH - left - 24)
        flags = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        def line(top: int, height: int, font: QFont, color: QColor, value: str) -> None:
            p.setFont(font)
            p.setPen(color)
            value = QFontMetrics(font).elidedText(value, Qt.TextElideMode.ElideRight, width)
            p.drawText(QRect(left, top, width, height), flags, value)

        line(42, 18, _font(base_font, 12, QFont.Weight.DemiBold), muted, self.eyebrow)
        line(64, 38, _font(base_font, 26, QFont.Weight.DemiBold), text, self.title)
        p.setFont(_font(base_font, 13))
        p.setPen(muted)
        p.drawText(QRect(left, 106, min(width, 620), 40),
                   int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop) | int(Qt.TextFlag.TextWordWrap),
                   self.subtitle)
        if not self.action:
            return
        font = _font(base_font, 13, QFont.Weight.DemiBold)
        button = QRectF(left, 156, min(width, max(128, QFontMetrics(font).horizontalAdvance(self.action) + 40)), 34)
        fill = to_color(pal['accent']) if solid is None else solid.lighter(140)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(fill.lighter(112) if hover else fill)
        p.drawRoundedRect(button, 8, 8)
        p.setFont(font)
        p.setPen(QColor('#1a1a1a' if fill.lightness() > 165 else '#ffffff'))
        p.drawText(button, Qt.AlignmentFlag.AlignCenter, self.action)


class _FeaturedCard(QWidget):
    activated = Signal(str, object)
    context_requested = Signal(object, QPoint)
    hovered = Signal(bool)

    def __init__(self):
        super().__init__()
        self.setFixedHeight(_HeroCard.HEIGHT)
        self._hover = False
        self._target: Optional[_HeroCard] = None
        self._card: Optional[_HeroCard] = None
        self._pix: Optional[QPixmap] = None
        self._old: Optional[QPixmap] = None
        self._shots: dict = {}
        self._t = 1.0
        self._state = None
        self._mode = ''
        self._payload = None
        self._fade = QVariantAnimation(self)
        self._fade.setDuration(220)
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)
        self._fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade.valueChanged.connect(self._on_fade)
        self._fade.finished.connect(self._end_fade)

    def set_content(self, mode: str, eyebrow: str, title: str, body: str, action: str, poster: Optional[str] = None, payload=None) -> None:
        self._payload = payload
        state = (mode, eyebrow, title, body, action, poster)
        if state == self._state:
            return
        self._state, self._mode = state, mode
        self._target = _HeroCard(eyebrow, title, body, action, poster)
        if self._target.image:
            self._request(self._target)
        else:
            self._swap(None)
        self.setVisible(True)

    def _request(self, card: _HeroCard) -> None:
        size = QSize(*card.IMG)
        cached = images.peek(card.image, size)
        if cached is not None:
            self._on_poster(card, cached)
        else:
            images.get(card.image, size, partial(self._on_poster, card), owner=self)

    def _on_poster(self, card: _HeroCard, pixmap) -> None:
        if card is self._target:
            self._swap(None if pixmap is None or pixmap.isNull() else pixmap)

    def _swap(self, pixmap: Optional[QPixmap]) -> None:
        changed = self._card is not None and self._card is not self._target
        old = self._shot() if changed and self.isVisible() and animations_enabled() else None
        self._card, self._pix = self._target, pixmap
        self._shots.clear()
        self._fade.stop()
        self._old, self._t = old, 1.0
        if old is not None:
            self._t = 0.0
            self._fade.start()
        self.update()

    def _on_fade(self, value) -> None:
        self._t = float(value)
        self.update()

    def _end_fade(self) -> None:
        self._old = None
        self.update()

    def _shot(self) -> QPixmap:
        pal = palette()
        state = 'hover' if self._hover else 'normal'
        ratio = self.devicePixelRatioF()
        key = (state, self.width(), ratio, pal['card_bg'], pal['primary_text'])
        shot = self._shots.get(key)
        if shot is None:
            if len(self._shots) >= 2:
                self._shots.clear()
            self._card.WIDTH = self.width()
            shot = self._shots[key] = self._card.render(self._pix, self.height(), ratio, self.font(), state)
        return shot

    def paintEvent(self, event) -> None:
        if self._card is None:
            return
        p = QPainter(self)
        if self._old is not None:
            p.setOpacity(1.0 - self._t)
            p.drawPixmap(0, 0, self._old)
            p.setOpacity(self._t)
        p.drawPixmap(0, 0, self._shot())
        p.end()

    def _set_hover(self, on: bool) -> None:
        if on != self._hover:
            self._hover = on
            clickable = on and self._card is not None and bool(self._card.action)
            self.setCursor(Qt.CursorShape.PointingHandCursor if clickable else Qt.CursorShape.ArrowCursor)
            self.update()
            self.hovered.emit(on)

    def enterEvent(self, event) -> None:
        self._set_hover(True)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._set_hover(False)
        super().leaveEvent(event)

    def contextMenuEvent(self, event) -> None:
        if self._card is not None and self._payload is not None:
            self.context_requested.emit(self._payload, event.globalPos())
            event.accept()
            return
        super().contextMenuEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if (event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint())
                and self._card is not None and self._card.action):
            self.activated.emit(self._mode, self._payload)
        super().mouseReleaseEvent(event)

    def hideEvent(self, event) -> None:
        with suppress(Exception):
            images.release(self)
        self._fade.stop()
        self._old = self._pix = None
        self._shots.clear()
        super().hideEvent(event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        card = self._target
        if card is not None and card.image and (self._card is not card or self._pix is None):
            with suppress(Exception):
                self._request(card)


class HomePage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._popular: list = []
        self._gb_trending: list = []
        self._deferred = 0
        self._latest: dict = {}
        self._latest_timer = QTimer(self)
        self._latest_timer.setSingleShot(True)
        self._latest_timer.setInterval(600)
        self._latest_timer.timeout.connect(partial(self._flush_latest, True))
        self._sigs: dict = {'playlists': ()}
        self._rows: dict = {}
        self._row_order: list = []
        self._cands: dict = {}
        self._anime_lists: dict = {}
        self._rot_idx = 0
        self._animation_active = True
        self._gen = 0
        self._pending: set = set()
        self._started = False
        self._last_refresh = 0.0
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.timeout.connect(self.refresh)
        self._rot_timer = QTimer(self)
        self._rot_timer.setInterval(9000)

        self._rot_timer.setTimerType(Qt.TimerType.CoarseTimer)
        self._rot_timer.timeout.connect(self._rotate)
        self._continue_timer = QTimer(self)
        self._continue_timer.setSingleShot(True)
        self._continue_timer.setInterval(100)
        self._continue_timer.timeout.connect(self._refresh_continue)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)


        scroll = SmoothScrollArea()
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.verticalScrollBar().setSingleStep(60)
        self._vbar = scroll.verticalScrollBar()
        self._vbar.valueChanged.connect(self._sync_splash_animation)
        container = QWidget()
        _set_scroll_content(scroll, container)
        outer.addWidget(scroll)
        layout = QVBoxLayout(container)
        layout.setContentsMargins(24, 12, 28, 20)
        layout.setSpacing(24)
        self._rows_layout = layout
        self._occ_banner = None
        self._welcome_lbl = TitleLabel('')
        self._welcome_lbl.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(self._welcome_lbl)
        self._splash = _SplashLabel(container)
        self._splash_key: Optional[str] = None
        self._all_disabled = False
        self._featured = _FeaturedCard()
        self._featured.activated.connect(self._on_featured_activated)
        self._featured.context_requested.connect(self._on_featured_context)
        self._featured.hovered.connect(self._on_featured_hover)
        layout.addWidget(self._featured)
        add = partial(self._add_row, layout)
        add('continue', 'home.dashboard_continue', None, height=132)
        self._continue_row.on_context = self._on_continue_context
        self._continue_row.on_remove = self._remove_continue
        add('trending_games', 'home.dashboard_trending_games', lambda: self._goto('pc_games_page'), gate='pc_games_enabled')
        add('recent_games', 'home.dashboard_recent_games', lambda: self._goto('pc_games_page'), gate='pc_games_enabled')
        self._trending_games_row.on_context = self._on_game_context
        self._recent_games_row.on_context = self._on_game_context
        add('trending_tv', 'home.dashboard_trending_tv', lambda: self._goto('tv_page'), gate='tv_enabled')
        add('trending_anime', 'home.dashboard_trending_anime', lambda: self._goto('tv_page', 'show_tab', 'anime'), gate='tv_enabled')
        add('new_anime', 'home.dashboard_new_anime', lambda: self._goto('tv_page', 'show_tab', 'anime'), gate='tv_enabled')
        add('popular_manga', 'home.dashboard_popular_manga_eyebrow', lambda: self._goto('books_page'), gate='books_enabled')
        add('new_manga', 'home.dashboard_new_manga', lambda: self._goto('books_page'), gate='books_enabled')
        add('new_music', 'music.new_from', lambda: self._goto('music_page'), height=240, gate='music_enabled')
        add('playlists', 'home.dashboard_playlists_title', lambda: self._goto('music_page'), height=132, gate='music_enabled')
        layout.addStretch(1)
        self._empty_notice = TitleLabel('')
        self._empty_notice.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_notice.setWordWrap(True)
        self._empty_notice.hide()
        layout.addWidget(self._empty_notice)
        layout.addStretch(1)
        self._splash_timer = _single_shot_timer(self, 0, self._position_splash)
        self._features_timer = QTimer(self)
        self._features_timer.setSingleShot(True)
        self._features_timer.timeout.connect(self._apply_features_update)
        tab_visibility_bus.changed.connect(self.on_features_changed)
        register_locale_refresh(self, self._apply_locale)
        register_theme_refresh(self, self._apply_theme_colors)
        self._gen += 1
        self._apply_features_update()
        self._started = True
        self._update_featured()
        try:
            continue_store().changed.connect(self._schedule_continue)
        except Exception:
            logger.exception('Could not connect the continue store')
        app = QApplication.instance()
        if app is not None:
            app.applicationStateChanged.connect(self._on_app_state_changed)
            app.aboutToQuit.connect(continue_store().flush)

    def _add_row(self, layout, key: str, title_key: str, see_all=None, height: int = 290, gate: Optional[str] = None) -> None:
        row = _CardRow(tr(title_key), see_all, height)
        layout.addWidget(row)
        setattr(self, f'_{key}_row', row)
        self._rows[key] = (row, title_key, gate)

    def _apply_row_order(self) -> None:
        order = home_row_order()
        if order == self._row_order:
            return
        self._row_order = order
        index = self._rows_layout.indexOf(self._featured) + 1
        for key in order:
            row = self._rows[key][0]
            self._rows_layout.removeWidget(row)
            self._rows_layout.insertWidget(index, row)
            index += 1

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._sync_rot_animation()
        if self._features_timer.isActive():
            self._features_timer.start(0)
        self.refresh()
        self._splash_timer.start()

    def hideEvent(self, event) -> None:
        self._rot_timer.stop()
        self._splash.stop_animation()
        super().hideEvent(event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._splash_timer.start()

    def set_animation_active(self, active: bool) -> None:
        self._animation_active = bool(active)
        self._sync_splash_animation()

    def changeEvent(self, event) -> None:
        if event.type() == QEvent.Type.WindowStateChange:
            self._sync_rot_animation()
        super().changeEvent(event)

    def _on_app_state_changed(self, _state) -> None:
        self._sync_splash_animation()
        self._sync_rot_animation()

    def _sync_rot_animation(self) -> None:
        app = QApplication.instance()
        active = (self.isVisible() and not self.window().isMinimized()
                  and _on('home_featured_rotate') and _shown('featured')
                  and (app is None or app.applicationState() == Qt.ApplicationState.ApplicationActive))
        if active:
            if not self._rot_timer.isActive():
                self._rot_timer.start()
        else:
            self._rot_timer.stop()

    def _sync_splash_animation(self, *_a) -> None:
        app = QApplication.instance()
        focused = app is None or app.applicationState() == Qt.ApplicationState.ApplicationActive
        active = (self._animation_active and animations_enabled() and focused
                  and not self.window().isMinimized()
                  and self.isVisible() and self._splash.isVisible()
                  and self._splash.geometry().bottom() > self._vbar.value())
        if active:
            self._splash.start_animation()
        else:
            self._splash.stop_animation()

    def content_settled(self) -> bool:
        if self._pending or self._latest_timer.isActive() or self._continue_timer.isActive():
            return False
        if self._featured._card is not self._featured._target:
            return False
        return all(row._strip._staged is None and not row._strip._home_wait for row, _, _ in self._rows.values())

    def _settle(self, key: str, *_args) -> None:
        if key in self._pending:
            self._pending.discard(key)
            if not self._pending:
                self._update_featured()

    def _pick_splash(self) -> None:
        lines = _splash_lines(current_language())
        occ = None
        with suppress(Exception):
            from ..stuff import occ as _occ
            occ = _occ.current(app_settings)
        self._splash_key = f'occ.{occ[0]}.splash' if occ else ('sp' if lines else None)
        self._splash.setText(tr(self._splash_key) if occ else random.choice(lines) if lines else '')
        self._position_splash()

    def _position_splash(self) -> None:
        rect = self._welcome_lbl.geometry()
        text = self._splash.text() or ''
        if (self._all_disabled or self._splash_key is None or rect.isEmpty() or not text
                or not (_on('home_enabled') and _shown('welcome') and _shown('splash'))):
            self._splash.setVisible(False)
            self._sync_splash_animation()
            return
        fm = self._welcome_lbl.fontMetrics()
        right = rect.center().x() + fm.horizontalAdvance(self._welcome_lbl.text()) // 2
        anchor_y = rect.center().y() + fm.height() // 2 - fm.descent()
        parent = self._splash.parentWidget()
        parent_w = parent.width() if parent is not None else self.width()
        right_room = max(80.0, parent_w - right - 20)
        self._splash.fit_width(min(parent_w - 24, right_room * 2))
        sfm = self._splash.fontMetrics()
        tw, th = sfm.horizontalAdvance(text), sfm.height()
        wobble = _SplashLabel._WOBBLE_DEGREES
        room = anchor_y - th / 2 - math.ceil(_SplashLabel._BOB) - 2
        s = _SplashLabel._MAX_SCALE
        fit = math.degrees(math.asin(max(0.0, min(1.0, room / (tw / 2 * s))))) - wobble
        base = max(4.0, min(abs(_SplashLabel._BASE_ANGLE), fit))
        self._splash.set_base_angle(-base)
        ang = math.radians(base + wobble)
        bw = (tw * math.cos(ang) + th * math.sin(ang)) * s
        bh = (tw * math.sin(ang) + th * math.cos(ang)) * s + 2 * _SplashLabel._BOB
        w, h = max(110, int(bw + 28)), max(56, int(bh + 24))
        cx, cy = right, anchor_y
        self._splash.setFixedSize(w, h)
        self._splash.move(int(cx - w / 2), int(cy - h / 2))
        self._splash.raise_()
        self._splash.setVisible(True)
        self._sync_splash_animation()

    def _candidates(self) -> list:
        return [(k, v) for k, v in self._cands.items() if _on(_KIND_META[k][2]) and is_tab_enabled(*_KIND_META[k][3])]

    def _set_cand(self, kind: str, title, poster, entry) -> None:
        if entry is None:
            self._cands.pop(kind, None)
        else:
            self._cands[kind] = (title, poster, entry)
        self._sync_rot_animation()

    def _show_candidate(self, cands: list) -> None:
        kind, (title, poster, entry) = cands[self._rot_idx % len(cands)]
        eb_key, body_key, _, _ = _KIND_META[kind]
        action = tr('home.dashboard_browse_pc_games') if kind == 'repack' else tr('home.dashboard_open_item')
        self._featured.set_content('ref', tr(eb_key), title, tr(body_key, 'A new release from an artist you listen to.') if kind == 'music' else tr(body_key), action, poster, (kind, entry))

    def _on_featured_hover(self, _on: bool) -> None:
        self._sync_rot_animation()

    def _rotate(self) -> None:
        if not self.isVisible():
            return
        cands = self._candidates()
        if len(cands) < 2:
            return
        self._rot_idx = (self._rot_idx + 1) % len(cands)
        self._show_candidate(cands)

    def _schedule_continue(self) -> None:
        if self.isVisible():
            self._continue_timer.start()

    @staticmethod
    def _read_continue(kinds: list) -> list:
        try:
            return continue_store().items(kinds)
        except Exception:
            logger.exception('Could not read the continue list')
            return []

    def _refresh_continue(self) -> None:
        kinds = [k for k in ('music', 'tv') if _on(f'{k}_enabled')]
        cards = []
        if kinds:
            for item in self._read_continue(kinds):
                card = self._continue_card(item)
                if card is not None:
                    cards.append(card)
                if len(cards) >= int(app_settings.home_continue_limit):
                    break
        self._continue_row.set_cards(cards)

    def _continue_card(self, item: dict):
        payload = item.get('payload')
        if not isinstance(payload, dict) or not payload:
            self._drop_continue(item.get('id'))
            return None
        position = max(0, int(item.get('position_ms') or 0))
        duration = max(0, int(item.get('duration_ms') or 0))
        progress = (100.0 * position / duration) if duration > 0 else None
        card = _WideCard(item.get('id') or '', item.get('title') or tr('download.unknown'),
                         item.get('subtitle') or '', progress=progress)
        card.removable = True
        card.set_image_path(item.get('poster') or None)
        card.on_click = lambda *_a, row=item: self._resume_continue(row)
        return card

    def _resume_continue(self, item: dict) -> None:
        kind = item.get('kind')
        item = next((r for r in self._read_continue([kind]) if r.get('id') == item.get('id')), item)
        payload = item.get('payload') or {}
        if not payload:
            self._drop_continue(item.get('id'))
            return
        if kind == 'music':
            self._goto('music_page', 'resume_song', payload, int(item.get('position_ms') or 0))
        elif kind == 'tv':
            self._goto('tv_page', 'resume_continue', payload)

    def _drop_continue(self, item_id) -> None:
        if not item_id:
            return
        try:
            continue_store().remove(str(item_id))
        except Exception:
            logger.debug('Could not drop a continue entry', exc_info=True)

    def _remove_continue(self, card) -> None:
        self._drop_continue(getattr(card, 'key', ''))
        self._refresh_continue()

    def _on_continue_context(self, card, pos) -> None:
        from qfluentwidgets import Action, RoundMenu
        menu = RoundMenu(parent=self)
        action = Action(FluentIcon.DELETE, tr('home.dashboard_continue_remove'), menu)
        action.triggered.connect(lambda *_: self._remove_continue(card))
        menu.addAction(action)
        menu.exec(pos)

    def _open_url(self, url: str) -> None:
        url = str(url or '').strip()
        if url.startswith(('http://', 'https://')):
            QDesktopServices.openUrl(QUrl(url))

    def _game_menu(self, title: str, url: str, pos) -> None:
        from qfluentwidgets import Action, RoundMenu
        menu = RoundMenu(parent=self)
        if str(url or '').startswith(('http://', 'https://')):
            open_action = Action(FluentIcon.GLOBE, tr('sailseek.action_open_source'), menu)
            open_action.triggered.connect(lambda *_: self._open_url(url))
            menu.addAction(open_action)
        if title:
            copy_action = Action(FluentIcon.COPY, tr('home.copy_title'), menu)
            copy_action.triggered.connect(lambda *_: QApplication.clipboard().setText(title))
            menu.addAction(copy_action)
        if menu.actions():
            menu.exec(pos)

    def _on_game_context(self, card, pos) -> None:
        self._game_menu(getattr(card, 'title', '') or '', getattr(card, 'key', '') or '', pos)

    def _on_featured_context(self, payload, pos) -> None:
        if isinstance(payload, tuple) and len(payload) == 2 and payload[0] == 'repack':
            entry = payload[1]
            self._game_menu(_entry_title(entry), getattr(entry, 'url', '') or '', pos)

    _UPDATES = ('_fetch_repacks', '_fetch_tv', '_fetch_anime', '_fetch_manga', '_fetch_new_music', '_refresh_playlists', 'refresh')

    def on_features_changed(self, *_args) -> None:
        self._gen += 1
        self._features_timer.start(350 if self.isVisible() else 900)

    _STAGGER = {
        '_fetch_repacks': 60,
        '_fetch_tv': 180,
        '_fetch_anime': 320,
        '_fetch_manga': 420,
        '_fetch_new_music': 260,
    }

    def _apply_features_update(self) -> None:
        gen = self._gen
        for name in self._UPDATES:
            delay = self._STAGGER.get(name, 0) if not self._started else 0
            if delay:
                self._deferred += 1
                QTimer.singleShot(delay, self, partial(self._run_deferred, name, gen))
            else:
                self._run_update(name, gen)

    def _run_deferred(self, name: str, gen: int) -> None:
        self._deferred = max(0, self._deferred - 1)
        self._run_update(name, gen)
        if not self._deferred:
            self._update_featured()

    def _run_update(self, name: str, gen: int) -> None:
        if gen != self._gen:
            return
        try:
            getattr(self, name)()
        except Exception:
            logger.exception('Home update failed: %s', name)

    def _apply_locale(self, *_args) -> None:
        self._welcome_lbl.setText(tr('home.dashboard_welcome'))
        for row, title_key, _ in self._rows.values():
            row.title_lbl.setText(tr(title_key))
        self._empty_notice.setText(tr('home.dashboard_all_empty'))
        self._pick_splash()
        self._sigs.clear()
        self.refresh()

    def _apply_theme_colors(self, *_args) -> None:
        c = palette()
        self._welcome_lbl.setStyleSheet(f"color: {c['primary_text']};")
        self._splash.set_color(c.get('accent', '#ffd166'))

    def _sync_banner(self, gate: bool) -> None:
        banner = self._occ_banner
        if banner is None:
            from ..stuff import occ
            if not occ.active_ids():
                return
            from ..stuff.occ.banner import OccBanner
            banner = self._occ_banner = OccBanner(app_settings)
            self._rows_layout.insertWidget(0, banner)
        banner.refresh(gate)

    def refresh(self) -> None:
        now = time.perf_counter()
        elapsed = now - self._last_refresh
        if elapsed < 0.12:
            if not self._refresh_timer.isActive():
                self._refresh_timer.start(max(1, int((0.12 - elapsed) * 1000)))
            return
        self._last_refresh = now
        live = _on('home_enabled')
        self._apply_row_order()
        self._sync_banner(live and _shown('welcome') and not all(not _on(k) for k in ('pc_games_enabled', 'tv_enabled', 'books_enabled', 'music_enabled', 'minerva_enabled')))
        for key, (row, _, gate) in self._rows.items():
            row.set_enabled(live and _shown(key) and (gate is None or _on(gate)))
        all_disabled = not any(_on(k) for k in ('pc_games_enabled', 'tv_enabled', 'books_enabled', 'music_enabled', 'minerva_enabled'))
        self._all_disabled = all_disabled
        self._refresh_playlists()
        if self._started:
            self._fetch_new_music()
        self._update_featured()
        self._welcome_lbl.setVisible(live and not all_disabled and _shown('welcome'))
        self._featured.setVisible(live and not all_disabled and _shown('featured'))
        self._empty_notice.setVisible(live and all_disabled)
        interval = int(app_settings.home_rotate_seconds) * 1000
        if self._rot_timer.interval() != interval:
            self._rot_timer.setInterval(interval)
        self._position_splash()
        self._refresh_continue()
        self._sync_rot_animation()

    def _update_featured(self) -> None:
        if self._all_disabled:
            return
        cands = self._candidates()
        if cands:
            self._show_candidate(cands)
        elif self._started and not self._pending and not self._deferred:
            self._featured.set_content('empty', tr('home.dashboard_featured_eyebrow'), tr('home.dashboard_no_featured_title'), tr('home.dashboard_no_featured_body'), tr('home.dashboard_browse_pc_games'))

    def _fetch_new_music(self) -> None:
        if not _on('music_enabled'):
            self._cands.pop('music', None)
            self._new_music_row.set_cards([])
            self._sigs.pop('new_music', None)
            return
        library = _lazy('src.core.music.library')
        worker = _lazy('src.core.worker')
        if library is None or worker is None or 'new_music' in self._pending:
            return
        try:
            stamp = os.stat(library._TASTE_FILE).st_mtime_ns
        except OSError:
            stamp = 0
        if self._sigs.get('new_music') == stamp:
            return
        self._sigs['new_music'] = stamp
        self._pending.add('new_music')
        worker.submit(library._new_music_job, on_done=self._on_new_music, on_error=partial(self._settle, 'new_music'))

    def _on_new_music(self, releases) -> None:
        cards = []
        self._cands.pop('music', None)
        for a in (releases or []) if _on('music_enabled') else []:
            card = _AlbumCard(a['id'], a['title'], ' \u00b7 '.join(str(v) for v in (a['artist'], a.get('type'), a.get('year')) if v))
            card.set_image_path(a.get('cover_url'))
            card.on_click = lambda *_a, i=a['id']: self._open_release(i)
            if not cards:
                self._set_cand('music', a['title'], a.get('cover_url'), a['id'])
            cards.append(card)
        self._new_music_row.set_cards(cards)
        self._settle('new_music')
        self._update_featured()

    def _open_release(self, album_id: str) -> None:
        self._goto('music_page', 'open_release', album_id)

    def _refresh_playlists(self) -> None:
        playlists = [p for p in _saved_playlists() if p.songs][:10] if _on('music_enabled') else []
        sig = tuple((p.id, p.name, len(p.songs), next((s.cover_url for s in p.songs if s.cover_url), None)) for p in playlists)
        if self._sigs.get('playlists') == sig:
            return
        self._sigs['playlists'] = sig
        cards = []
        for p in playlists:
            card = _PlaylistCard(p.id, p.name, _n_songs(len(p.songs)))
            card.set_image_path(next((getattr(s, 'cover_url', None) for s in p.songs if getattr(s, 'cover_url', None)), None))
            cards.append(card)
        self._playlists_row.set_cards(cards)

    def _page(self, name: str):
        window = self.window()
        page = getattr(window, name, None)
        return (window, page) if page is not None and hasattr(window, 'switchTo') else (None, None)

    def _goto(self, name: str, method: Optional[str] = None, *args):
        window, page = self._page(name)
        if page is None:
            return None
        window.switchTo(page)
        if method:
            page.call_when_ready(method, *args)
        return page

    def _open_tv(self, entry, kind: str) -> None:
        self._goto('tv_page', 'open_detail', entry, kind)

    def _open_anime(self, entry) -> None:
        self._goto('tv_page', 'open_anime_detail', entry)

    def _open_repack(self, entry, source: str) -> None:
        self._goto('pc_games_page', 'open_detail', entry, source)

    def _on_featured_activated(self, mode: str, payload) -> None:
        if mode == 'ref' and payload is not None:
            kind, entry = payload
            if kind == 'repack':
                self._open_repack(entry, 'fitgirl')
            elif kind in ('movie', 'show'):
                self._open_tv(entry, kind)
            elif kind == 'anime':
                self._open_anime(entry)
            elif kind == 'music':
                self._open_release(entry)
            else:
                self._goto('books_page', 'open_manga_detail', entry)
        else:
            self._goto('pc_games_page')

    def _repack_card(self, entry, source: str) -> _PosterCard:
        title = _entry_title(entry)
        card = _PosterCard(getattr(entry, 'url', title), title, provider=source)
        path = getattr(entry, 'poster_path', None)
        card.set_image_path(path if path and os.path.isfile(path) else getattr(entry, 'poster_url', None))
        card.on_click = lambda *_a, e=entry, s=source: self._open_repack(e, s)
        return card

    def _fetch_repacks(self) -> None:
        if not _on('pc_games_enabled'):
            return
        worker = _lazy('src.core.worker')
        if worker is None:
            return
        if is_tab_enabled('repacks', 'fitgirl'):
            self._fetch_popular(True)
        else:
            self._popular = []
        if is_tab_enabled('repacks', 'gamebounty'):
            self._fetch_gb_trending(True)
        else:
            self._gb_trending = []
        self._render_trending()
        sources = self._latest_sources()
        for source in _provider_labels():
            if source not in sources:
                self._latest.pop(source, None)
        self._flush_latest()
        for source in sources:
            self._fetch_latest(source, True)
        self._latest_timer.start()

    def _fetch_latest(self, source: str, use_cache: bool) -> None:
        worker = _lazy('src.core.worker')
        if worker is not None:
            self._pending.add(f'latest:{source}')
            worker.fetch_latest_repacks_async(source, on_done=partial(self._on_latest, source=source, cached=use_cache),
                                              use_cache=use_cache)

    @staticmethod
    def _latest_sources() -> list:
        return [s for s in _provider_labels() if is_tab_enabled('repacks', s)]

    def _flush_latest(self, force: bool = False) -> None:
        sources = self._latest_sources()
        if force or not sources or sources[0] in self._latest:
            self._latest_timer.stop()
            dated = self._interleave(*(self._latest.get(s, ()) for s in sources))
            dated.sort(key=lambda pair: pair[0], reverse=True)
            self._recent_games_row.set_cards([card for _date, card in dated])

    def _fetch_popular(self, use_cache: bool) -> None:
        worker = _lazy('src.core.worker')
        if worker is not None:
            self._pending.add('popular')
            worker.fetch_popular_repacks_async('fitgirl', on_done=partial(self._on_popular, cached=use_cache),
                                               use_cache=use_cache)

    def _on_popular(self, entries, cached: bool = False) -> None:
        if not is_tab_enabled('repacks', 'fitgirl'):
            self._settle('popular')
            return
        if not entries and cached:
            self._fetch_popular(False)
            return
        self._popular = list(entries or [])
        first = self._popular[0] if self._popular else None
        if first is not None:
            poster = getattr(first, 'poster_path', None)
            if not (poster and os.path.isfile(poster)):
                poster = getattr(first, 'poster_url', None)
            self._set_cand('repack', _entry_title(first), poster, first)
        else:
            self._cands.pop('repack', None)
        self._render_trending()
        self._settle('popular')
        self._update_featured()

    def _fetch_gb_trending(self, use_cache: bool) -> None:
        worker = _lazy('src.core.worker')
        if worker is not None:
            self._pending.add('popular:gamebounty')
            worker.fetch_popular_repacks_async('gamebounty', on_done=partial(self._on_gb_trending, cached=use_cache),
                                               use_cache=use_cache)

    def _on_gb_trending(self, entries, cached: bool = False) -> None:
        if not is_tab_enabled('repacks', 'gamebounty'):
            self._settle('popular:gamebounty')
            return
        if not entries and cached:
            self._fetch_gb_trending(False)
            return
        self._gb_trending = list(entries or [])
        self._render_trending()
        self._settle('popular:gamebounty')

    def _render_trending(self) -> None:
        self._trending_games_row.set_cards(self._interleave(
            [self._repack_card(e, 'fitgirl') for e in self._popular[:12]],
            [self._repack_card(e, 'gamebounty') for e in self._gb_trending[:12]]))

    @staticmethod
    def _interleave(*lists) -> list:
        return [card for group in zip_longest(*lists) for card in group if card is not None]

    def _on_latest(self, entries, source: str = 'fitgirl', cached: bool = False) -> None:
        if not is_tab_enabled('repacks', source):
            self._settle(f'latest:{source}')
            return
        if not entries and cached:
            self._fetch_latest(source, False)
            return
        self._latest[source] = [((getattr(e, 'extra', None) or {}).get('date') or '', self._repack_card(e, source)) for e in list(entries or [])[:12]]
        self._settle(f'latest:{source}')
        self._flush_latest(not any(key.startswith('latest:') for key in self._pending))

    def _fetch_tv(self) -> None:
        if not _on('tv_enabled'):
            return
        if not (is_tab_enabled('tv', 'movies') or is_tab_enabled('tv', 'series')):
            self._trending_tv_row.set_cards([])
            return
        tmdb = _lazy('src.core.tv', 'tmdb')
        if tmdb is not None:
            self._pending.add('tv')
            tmdb.trending_async('all', 'week', on_done=self._on_tv, on_error=partial(self._settle, 'tv'))

    def _on_tv(self, data) -> None:
        tmdb = _lazy('src.core.tv', 'tmdb')
        cards = []
        first = None
        for entry in (data or {}).get('results') or []:
            kind = 'movie' if entry.get('title') else 'show'
            if not is_tab_enabled('tv', 'movies' if kind == 'movie' else 'series'):
                continue
            title = entry.get('title') or entry.get('name') or tr('download.unknown')
            year = (entry.get('release_date') or entry.get('first_air_date') or '')[:4]
            card = _PosterCard(entry.get('id') or title, title, year)
            poster = entry.get('poster_path')
            url = tmdb.image_url(poster) if tmdb is not None and poster else None
            card.set_image_path(url)
            if first is None:
                first = (kind, title, url, entry)
            card.on_click = lambda *_a, e=entry, k=kind: self._open_tv(e, k)
            cards.append(card)
            if len(cards) >= 12:
                break
        self._trending_tv_row.set_cards(cards)
        self._cands.pop('movie', None)
        self._cands.pop('show', None)
        if first is not None:
            self._set_cand(first[0], first[1], first[2], first[3])
        self._settle('tv')
        self._update_featured()

    def _fetch_anime(self) -> None:
        if not _on('tv_enabled'):
            self._anime_lists.clear()
            self._trending_anime_row.set_cards([])
            self._new_anime_row.set_cards([])
            return
        if not is_tab_enabled('tv', 'anime'):
            self._anime_lists.clear()
            self._trending_anime_row.set_cards([])
            self._new_anime_row.set_cards([])
            return
        backend = _lazy('src.core.tv.anime', 'anime_backend')
        worker = _lazy('src.core.worker')
        if backend is None or worker is None:
            return

        for which in ('trending', 'season'):
            self._pending.add(f'anime:{which}')
            worker.submit_coro(backend.browse_category, args=(which,),
                               on_done=partial(self._on_anime_list, which),
                               on_error=partial(self._settle, f'anime:{which}'))

    def _on_anime_list(self, which: str, results) -> None:
        if not is_tab_enabled('tv', 'anime'):
            self._settle(f'anime:{which}')
            return
        self._anime_lists[which] = list(results or [])
        trending = self._anime_lists.get('trending') or []
        trending_ids = {e.get('id') for e in trending}
        season = [e for e in (self._anime_lists.get('season') or []) if e.get('id') not in trending_ids]
        self._trending_anime_row.set_cards(self._anime_cards(trending, self._open_anime))
        self._new_anime_row.set_cards(self._anime_cards(season, self._open_anime))
        self._cands.pop('anime', None)
        if trending:
            first = trending[0]
            title = (first.get('title') or {}).get('english') or (first.get('title') or {}).get('romaji') \
                or (first.get('title') or {}).get('native') or tr('download.unknown')
            self._set_cand('anime', title, first.get('coverImage'), first)
        self._settle(f'anime:{which}')
        self._update_featured()

    @staticmethod
    def _anime_cards(results, opener, limit: int = 12) -> list:
        cards = []
        for entry in (results or [])[:limit]:
            title = (entry.get('title') or {}).get('english') or (entry.get('title') or {}).get('romaji') \
                or (entry.get('title') or {}).get('native') or tr('download.unknown')
            meta = ' \u00b7 '.join(str(v) for v in (entry.get('format'), entry.get('seasonYear')) if v)
            card = _PosterCard(entry.get('id') or title, title, meta)
            card.set_image_path(entry.get('coverImage'))
            card.on_click = lambda *_a, e=entry: opener(e)
            cards.append(card)
        return cards

    def _entry_cards(self, result, cover_attr: str, opener, with_author: bool = False) -> list:
        cards = []
        for e in list(getattr(result, 'entries', None) or [])[:12]:
            title = getattr(e, 'title', '') or tr('download.unknown')
            card = _PosterCard(getattr(e, 'id', title), title, (getattr(e, 'author', '') or '') if with_author else '')
            card.set_image_path(getattr(e, cover_attr, None))
            card.on_click = lambda *_a, e=e: opener(e)
            cards.append(card)
        return cards

    def _fetch_manga(self) -> None:
        if not _on('books_enabled') or not is_tab_enabled('books', 'manga'):
            self._popular_manga_row.set_cards([])
            self._new_manga_row.set_cards([])
            return
        manager = _lazy('src.core.books.manga', 'manager')
        worker = _lazy('src.core.worker')
        if manager is None or worker is None:
            return
        for sort in ('followedCount', 'createdAt'):
            key = f'manga:{sort}'
            self._pending.add(key)
            worker.submit(manager.browse, args=(manager.BrowseFilters(sort=sort), 1), kwargs={'use_cache': True},
                          on_done=partial(self._on_manga, sort), on_error=partial(self._settle, key))

    def _on_manga(self, sort: str, result) -> None:
        if not is_tab_enabled('books', 'manga'):
            self._settle(f'manga:{sort}')
            return
        popular = sort == 'followedCount'
        row = self._popular_manga_row if popular else self._new_manga_row
        row.set_cards(self._entry_cards(result, 'cover_url', lambda e: self._goto('books_page', 'open_manga_detail', e)))
        if popular:
            entries = list(getattr(result, 'entries', None) or [])
            if entries:
                e = entries[0]
                self._set_cand('manga', getattr(e, 'title', '') or tr('download.unknown'), getattr(e, 'cover_url', None), e)
            else:
                self._cands.pop('manga', None)
        self._settle(f'manga:{sort}')
        self._update_featured()


def _single_shot_timer(parent, interval_ms: int, slot):
    from PySide6.QtCore import QTimer
    timer = QTimer(parent)
    timer.setSingleShot(True)
    timer.setInterval(interval_ms)
    timer.timeout.connect(slot)
    return timer


class AccentColorMixin:
    def _default_button_color(self) -> QColor:
        return QColor(palette().get('accent', '#00b7c3'))

    def set_accent_color(self, color) -> None:
        self._current_accent_color = color
        self._reapply_accent_color()

    def _deferred_reapply_accent_color(self) -> None:
        _after_paint(self._reapply_accent_color)


class DetailsViewMixin:
    def _clear_meta(self) -> None:
        for field in self._meta_widgets:
            self._meta_grid.removeWidget(field)
            field.deleteLater()
        self._meta_widgets.clear()

    def _clear_tags(self) -> None:
        for tag in self._tag_widgets:
            self._tags_layout.removeWidget(tag)
            tag.deleteLater()
        self._tag_widgets.clear()

    def _show_cover_fallback(self, title: str) -> None:
        self._cover_fallback_title_lbl.setText(title)
        self._cover_fallback.setVisible(True)


class MediaPageBase(QWidget):
    def _switch_stack_animated(self, widget) -> None:
        if self._stack.currentWidget() is widget:
            return
        self._stack.setCurrentWidget(widget)
        fade_in(widget, 130)
