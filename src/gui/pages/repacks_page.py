from __future__ import annotations
import logging
import json
import os
import random
import re
import threading
import time
from contextlib import suppress
from functools import partial, wraps
from PySide6.QtCore import Qt, QSize, QRect, QThread, QObject, Signal, QPropertyAnimation, QEasingCurve, QTimer, QVariantAnimation, QEvent
from shiboken6 import isValid as _qt_is_valid
from PySide6.QtGui import QBrush, QColor, QIcon, QImage, QFontMetrics, QMovie, QTextDocument
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLayout, QLayoutItem, QScrollArea, QDialog, QTreeWidgetItem, QHeaderView, QGridLayout, QLabel, QSizePolicy, QFileDialog, QGraphicsOpacityEffect, QGraphicsDropShadowEffect, QTextBrowser, QListWidget, QListWidgetItem, QAbstractScrollArea, QAbstractButton
from PySide6.QtCore import QRectF, QPointF
from PySide6.QtGui import QPainter, QPainterPath, QLinearGradient, QPolygonF, QPen, QFont, QPixmap
from concurrent.futures import ThreadPoolExecutor
from time import monotonic as _now
from qfluentwidgets import CardWidget, FluentIcon, Pivot, TitleLabel, SubtitleLabel, BodyLabel, StrongBodyLabel, CaptionLabel, TransparentToolButton, PushButton, PrimaryPushButton, ImageLabel, PillPushButton, FlowLayout as QFlowLayout, themeColor, SearchLineEdit, LineEdit, CheckBox, ComboBox, TreeWidget, MessageBoxBase, IndeterminateProgressRing, SmoothScrollArea, HyperlinkButton, qconfig, isDarkTheme
from .home_page import AccentColorMixin, DetailsViewMixin, MediaPageBase
from PySide6.QtGui import QCursor, QAction, QDesktopServices, QKeySequence, QShortcut, QPainter, QPainterPath, QPen, QPixmap, QRegion
from PySide6.QtWidgets import QApplication, QMenu, QPushButton as _QPB, QStackedWidget, QStyle, QSystemTrayIcon, QWidgetItem, QToolButton
from PySide6.QtCore import QCoreApplication, QRectF, QUrl, QPoint
from qfluentwidgets import InfoBar, InfoBarPosition, RoundMenu
_bookmark_icon_cache: dict[tuple, QIcon] = {}

from ..stuff.grid import _GS_ALIAS_WORDS as _TM_ALIASES, _GS_STOP as _TM_STOP, _fold as _tm_fold, _matches as _tm_contains


def _tm_fallback_query(query: str) -> str:
    words = _tm_fold(query).split()
    if not words:
        return ''
    first = words[0]
    if len(words) > 1:
        return first if len(first) >= 3 else ''
    if len(first) <= 5:
        return ''
    return first[:max(4, len(first) - 3)]


def _tm_variants(query: str) -> list[str]:
    q = ' '.join(str(query or '').split())
    out: list[str] = []
    expanded = []
    for word in q.split():
        alias = _TM_ALIASES.get(_tm_fold(word))
        expanded.extend(alias or [word])
    candidates = [q]
    if re.search(r'[&+]', q):
        candidates.append(' '.join(re.sub(r'\s*[&+]\s*', ' and ', q).split()))
    if re.search(r'\band\b', q, re.I):
        candidates.append(re.sub(r'\band\b', '&', q, flags=re.I))
    candidates.append(' '.join(expanded))
    plain = _tm_fold(q)
    candidates.append(plain)
    candidates.append(' '.join(w for w in plain.split() if w not in _TM_STOP))
    seen: set[str] = set()
    for value in candidates:
        key = value.casefold()
        if value and key not in seen:
            seen.add(key)
            out.append(value)
    return out


def _bookmark_icon(filled: bool=False) -> QIcon:
    base = to_color(resolve_icon_color(), '#ffffff')
    key = (filled, base.rgba())
    cached = _bookmark_icon_cache.get(key)
    if cached is not None:
        return cached
    import math
    pm = QPixmap(96, 96)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath()
    for i in range(10):
        ang = -math.pi / 2 + i * math.pi / 5
        outer, inner = (46.0, 21.5) if filled else (42.0, 17.5)
        r = outer if i % 2 == 0 else inner
        x, y = (48.0 + r * math.cos(ang), 48.0 + r * math.sin(ang))
        path.moveTo(x, y) if i == 0 else path.lineTo(x, y)
    path.closeSubpath()
    if filled:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(base)
    else:
        pen = QPen(base)
        pen.setWidthF(8.0)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(path)
    p.end()
    icon = _bookmark_icon_cache[key] = QIcon(pm)
    return icon
from src.core.models import assess_source_files, classify_file
from src.core.repacks.base import RepackEntry, RepackDetails, SOURCE_ICON_FILES, display_title, entry_display_title, magnet_display_name, REPACK_LIST_MENUS
from PySide6.QtWidgets import QAbstractItemView
from qfluentwidgets import Flyout, FlyoutAnimationType, FlyoutViewBase, ListWidget
from src.core.worker import fetch_all_tags_async, random_entry_async, resolve_tags_async, fetch_tag_async, fetch_pink_paw_async, fetch_list_async, fetch_page_async, fetch_details_async, fetch_upcoming_repacks_async, fetch_search_async, fetch_popular_repacks_async, cancel as cancel_task, Priority
from src.core.downloader import DownloadManager, DLState, category_dir
from src.core.theme import palette, to_color, register_theme_refresh, apply_pivot_theme, apply_tool_button_theme, branded_icon, tinted_icon, count_badge_qss, icon_override_pixmap, resolve_icon_color, themed_icon, apply_slot_icon_theme, animations_enabled
from src.gui.design import after_paint as _after_paint, fitted_logo, ink_alpha as _ink
from src.gui.stuff.combo_box import show_dropdown
from ..stuff.grid import BusyRing, PosterGrid, PosterStrip, ViewModeButton, attrs_subtitle, play_sfx
from ..stuff.image_view import TiltCover, open_image, open_video
_source_subtitle = attrs_subtitle('source', labels={'fitgirl': 'FitGirl Repacks', 'gog': 'GOG Revived', 'gamebounty': 'GameBounty', 'gogsquid': 'GOG Archive'})


def _entry_title(entry) -> str:
    return entry_display_title(entry)


_BADGE_KEYS = ('pink_paw', 'hypervisor', 'switch', 'ns2', 'ps3')
_BADGE_FILES = {'pink_paw': 'pinkpaw.png', 'hypervisor': 'hv_icon.png', 'switch': 'ns.png', 'ns2': 'ns2.png', 'ps3': 'ps3.png'}
_badge_cache: dict = {}
_EXCL_CACHE: dict = {}
_EXCL_CACHE_MAX = 64
_TAG_EXCLUDE_SOURCES = frozenset({'fitgirl'})
_EXCL_LANES = 4
_EXCL_MAX_PAGES = 120
BADGE_SLOT_PREFIX = 'badge.'


def _badge_text(key: str) -> tuple:
    return tr(f'repacks.badge_{key}_title'), tr(f'repacks.badge_{key}_text')


def _badge_pixmap(key: str, size: int, hd: bool = False):
    cache_key = (key, size, hd)
    pix = _badge_cache.get(cache_key)
    if pix is None:
        pix = icon_override_pixmap(BADGE_SLOT_PREFIX + key, size, hd)
        if pix is not None:
            _badge_cache[cache_key] = pix
            return pix
        from PySide6.QtGui import QPixmap as _Pix
        pix = _Pix(os.path.join(_PHOTO_DIR, _BADGE_FILES[key] if key != 'banner' else 'hv_banner.png'))
        if not pix.isNull():
            scale = 2 if hd else 1
            pix = pix.scaled(size * scale, size * scale, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            if hd:
                pix.setDevicePixelRatio(2.0)
        _badge_cache[cache_key] = pix
    return pix


def _banner_pixmap(height: int):
    cache_key = ('banner', height)
    pix = _badge_cache.get(cache_key)
    if pix is None:
        pix = icon_override_pixmap(BADGE_SLOT_PREFIX + 'hypervisor', height, True)
        if pix is not None:
            _badge_cache[cache_key] = pix
            return pix
        from PySide6.QtGui import QPixmap as _Pix
        pix = _Pix(os.path.join(_PHOTO_DIR, 'hv_banner.png'))
        if not pix.isNull():
            pix = pix.scaledToHeight(height * 2, Qt.TransformationMode.SmoothTransformation)
            out = QPixmap(pix.size())
            out.fill(Qt.GlobalColor.transparent)
            p = QPainter(out)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            clip = QPainterPath()
            clip.addRoundedRect(0, 0, pix.width(), pix.height(), 12, 12)
            p.setClipPath(clip)
            p.drawPixmap(0, 0, pix)
            p.end()
            out.setDevicePixelRatio(2.0)
            pix = out
        _badge_cache[cache_key] = pix
    return pix


def _entry_badges(entry) -> list:
    return [p for p in (_badge_pixmap(k, 24, True) for k in badges_for(entry) if k != 'hypervisor') if not p.isNull()]


class BadgeInfoDialog(MessageBoxBase):
    def __init__(self, key: str, parent=None):
        super().__init__(parent)
        title, text = _badge_text(key)
        self.viewLayout.addWidget(SubtitleLabel(title, self))
        body = BodyLabel(text, self)
        body.setWordWrap(True)
        body.setStyleSheet(f'color: {_muted_text_color()}; font-size: 14px;')
        self.viewLayout.addWidget(body)
        self.yesButton.setText(tr('repacks.badge_ok'))
        self.cancelButton.hide()
        self.widget.setFixedWidth(420)


def show_badge_info(key: str, parent) -> None:
    BadgeInfoDialog(key, parent).exec()


class _BadgeLabel(QLabel):
    clicked = Signal(str)

    def __init__(self, key: str, parent=None):
        super().__init__(parent)
        self._key = key
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setStyleSheet('background: transparent;')
        self.setToolTip(_badge_text(key)[0])

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self._key)
        super().mousePressEvent(event)


def _entry_slug(entry) -> str:
    slug = str(getattr(entry, 'slug', '') or '')
    if slug:
        return slug
    url = str(getattr(entry, 'url', '') or '').rstrip('/')
    return url.rsplit('/', 1)[-1] if url else ''


class _PinkPawStore(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self._slugs: dict[str, dict] = {}
        self._pending: set = set()

    def request(self, source: str) -> None:
        if source in self._slugs or source in self._pending:
            return
        self._pending.add(source)
        fetch_pink_paw_async(source, on_done=lambda slugs, s=source: self._loaded(s, slugs),
                             on_error=lambda _m, s=source: self._pending.discard(s))

    def _loaded(self, source: str, data) -> None:
        self._pending.discard(source)
        self._slugs[source] = {k: {str(x).lower() for x in v} for k, v in (data or {}).items()}
        self.changed.emit()

    def badges(self, entry) -> list:
        lists = self._slugs.get(str(getattr(entry, 'source', '') or ''))
        slug = _entry_slug(entry).lower()
        if not lists or not slug:
            return []
        return [k for k in _BADGE_KEYS if slug in lists.get(k, ())]


_pink_paw_store_obj = None


def pink_paw_store() -> _PinkPawStore:
    global _pink_paw_store_obj
    if _pink_paw_store_obj is None:
        _pink_paw_store_obj = _PinkPawStore()
    return _pink_paw_store_obj


def badges_for(entry) -> list:
    return pink_paw_store().badges(entry)


def is_pink_paw(entry) -> bool:
    return 'pink_paw' in badges_for(entry)


def _adult_path() -> str:
    return os.path.join(os.path.dirname(_bookmarks_path()), 'pirachest_hide_adult.flag')


class _AdultStore(QObject):
    changed = Signal()
    _resolved = Signal(list, object)

    def __init__(self):
        super().__init__()
        self.hidden = os.path.isfile(_adult_path())
        try:
            with open(self._cache_path(), encoding='utf-8') as f:
                self._known = {str(k): bool(v) for k, v in json.load(f).items()}
        except (OSError, ValueError, AttributeError):
            self._known = {}
        self._seen: set[str] = set(self._known)
        self._flagged: set[str] = {s for s, adult in self._known.items() if adult}
        self._pool = ThreadPoolExecutor(1)
        self._resolved.connect(self._done)

    @staticmethod
    def _cache_path() -> str:
        return os.path.join(os.path.dirname(_bookmarks_path()), 'pirachest_adult_v3.json')

    def set_hidden(self, hidden: bool) -> None:
        self.hidden = hidden
        try:
            if hidden:
                os.makedirs(os.path.dirname(_adult_path()), exist_ok=True)
                open(_adult_path(), 'w').close()
            elif os.path.isfile(_adult_path()):
                os.remove(_adult_path())
        except OSError:
            logger.exception('Failed to save the adult filter setting')
        self.changed.emit()

    def is_flagged(self, entry) -> bool:
        from src.core.repacks.base import adult_key, is_adult
        return is_adult(entry) or adult_key(entry) in self._flagged

    def request(self, entries, force: bool = False) -> None:
        if not (self.hidden or force):
            return
        from src.core.repacks.base import adult_key, steam_appid
        batch = []
        for e in entries:
            key = adult_key(e)
            if key and key not in self._seen:
                self._seen.add(key)
                batch.append((key, steam_appid(e), _entry_slug(e) if e.source == 'fitgirl' else None))
        if batch:
            self._pool.submit(self._lookup, batch)

    def _lookup(self, batch: list) -> None:
        found, checked = set(), set()
        try:
            from src.core.repacks.base import steam_adult
            found, checked = steam_adult({k: a for k, a, slug in batch if not slug})
        except Exception:
            logger.warning('Steam adult lookup failed', exc_info=True)
        slugs = {slug: k for k, _a, slug in batch if slug}
        try:
            if slugs:
                from src.core.repacks.sources.fitgirl import adult_slugs
                found |= {slugs[s] for s in adult_slugs(list(slugs)) if s in slugs}
                checked |= set(slugs.values())
        except Exception:
            logger.warning('Adult tag lookup failed', exc_info=True)
        self._resolved.emit([k for k, _a, _s in batch], (found, checked))

    def _done(self, keys: list, result) -> None:
        found, checked = result
        self._seen.difference_update(set(keys) - checked)
        self._known.update((k, k in found) for k in checked)
        try:
            os.makedirs(os.path.dirname(self._cache_path()), exist_ok=True)
            with open(self._cache_path() + '.tmp', 'w', encoding='utf-8') as f:
                json.dump(self._known, f)
            os.replace(self._cache_path() + '.tmp', self._cache_path())
        except OSError:
            logger.warning('Failed to cache adult lookups', exc_info=True)
        if found:
            self._flagged |= found
            self.changed.emit()

    def visible(self, entries) -> list:
        if not self.hidden:
            return list(entries)
        from src.core.repacks.base import adult_key, is_adult
        self._flagged.update(adult_key(e) for e in entries if is_adult(e))
        self.request(entries)
        return [e for e in entries if adult_key(e) not in self._flagged]


_adult_store_obj = None


def adult_store() -> _AdultStore:
    global _adult_store_obj
    if _adult_store_obj is None:
        _adult_store_obj = _AdultStore()
    return _adult_store_obj


class _AdultButton(QToolButton):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(32, 32)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setChecked(adult_store().hidden)
        self.toggled.connect(self._toggled)
        self._sync()

    def _toggled(self, on: bool) -> None:
        self._sync()
        adult_store().set_hidden(on)

    def _sync(self) -> None:
        if not self.isEnabled():
            tip = _tr_or('repacks.adult_paused', 'Filter paused while browsing adult games')
        elif self.isChecked():
            tip = _tr_or('repacks.adult_show', 'Show adult games')
        else:
            tip = _tr_or('repacks.adult_hide', 'Hide adult games')
        self.setToolTip(tip)
        self.setAccessibleName(tip)
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            p.setOpacity(0.35)
        p.setPen(Qt.PenStyle.NoPen)
        if self.isEnabled() and (self.underMouse() or self.hasFocus()):
            p.setBrush(_ink(24))
            p.drawRoundedRect(QRectF(self.rect()), 6, 6)
        ink = to_color(resolve_icon_color(), '#ffffff')
        on = self.isChecked() and self.isEnabled()
        shield = QPainterPath(QPointF(16, 6))
        shield.lineTo(25, 9.5)
        shield.lineTo(25, 16)
        shield.cubicTo(25, 21.5, 21, 24.5, 16, 27)
        shield.cubicTo(11, 24.5, 7, 21.5, 7, 16)
        shield.lineTo(7, 9.5)
        shield.closeSubpath()
        font = QFont(self.font())
        font.setPixelSize(10)
        font.setBold(True)
        label = QPainterPath()
        label.addText(0, 0, font, '18')
        label.translate(QPointF(16, 15.5) - label.boundingRect().center())
        if on:
            p.fillPath(shield.subtracted(label), ink)
        else:
            p.strokePath(shield, QPen(ink, 1.5))
            p.fillPath(label, ink)


class _BoxedArrow(TransparentToolButton):
    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(_ink(34 if self.isEnabled() else 18), 1))
        p.setBrush(_ink(18 if self.isEnabled() else 8))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)
        p.end()
        super().paintEvent(event)


def _fluent_icon(*names):
    for name in names:
        icon = getattr(FluentIcon, name, None)
        if icon is not None:
            return icon
    return FluentIcon.GAME


class _DiceButton(QToolButton):

    def __init__(self, tip: str, parent=None) -> None:
        super().__init__(parent)
        self.setFixedSize(32, 32)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setToolTip(tip)
        self.setAccessibleName(tip)
        self._hover = 0.0
        self._angle = 0.0
        self._hover_anim = QVariantAnimation(self)
        self._hover_anim.setDuration(160)
        self._hover_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._hover_anim.valueChanged.connect(self._set_hover)
        self._spin_anim = QVariantAnimation(self)
        self._spin_anim.setStartValue(0.0)
        self._spin_anim.setEndValue(360.0)
        self._spin_anim.setDuration(520)
        self._spin_anim.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._spin_anim.valueChanged.connect(self._set_angle)
        self._spin_anim.finished.connect(lambda: self._set_angle(0.0))
        self.pressed.connect(self._roll)

    def set_busy(self, busy: bool) -> None:
        self._spin_anim.setLoopCount(-1 if busy else 1)
        if busy:
            self._roll()

    def _roll(self) -> None:
        if self._spin_anim.state() != QVariantAnimation.State.Running:
            self._spin_anim.start()

    def _set_hover(self, value) -> None:
        self._hover = float(value)
        self.update()

    def _set_angle(self, value) -> None:
        self._angle = float(value)
        self.update()

    def _fade_to(self, target: float) -> None:
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover)
        self._hover_anim.setEndValue(target)
        self._hover_anim.start()

    def enterEvent(self, event) -> None:
        self._fade_to(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._fade_to(0.0)
        super().leaveEvent(event)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        ink = to_color(palette().get('primary_text', '#ffffff'), '#ffffff')
        h = max(self._hover, 1.0 if self.hasFocus() else 0.0)
        alpha = 42 if self.isDown() else int(28 * h)
        if alpha:
            bg = QColor(ink)
            bg.setAlpha(alpha)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(bg)
            p.drawRoundedRect(QRectF(self.rect()), 6, 6)
        side = 15.0
        p.translate(self.width() / 2, self.height() / 2)
        ink = to_color(resolve_icon_color(), '#ffffff')
        p.rotate(-12.0 * self._hover + self._angle)
        scale = 0.9 if self.isDown() else 1.0 + 0.08 * self._hover
        p.scale(scale, scale)
        p.setOpacity(0.8 + 0.2 * self._hover)
        p.setPen(QPen(ink, 1.6))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(-side / 2, -side / 2, side, side), 3.4, 3.4)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(ink)
        off = side * 0.25
        for dx, dy in ((-1, -1), (1, -1), (0, 0), (-1, 1), (1, 1)):
            p.drawEllipse(QPointF(dx * off, dy * off), 1.3, 1.3)
        p.end()


def _decorate_repack_entry(entry):
    try:
        from src.core.repacks.base import parse_title

        parsed = parse_title(getattr(entry, 'title', '') or '')
        if parsed.clean:
            entry.clean_title = parsed.clean
        entry.meta_text = parsed.display_meta
    except Exception:
        logger.debug('Ignored exception', exc_info=True)
    try:
        entry.pink_paw = is_pink_paw(entry)
    except Exception:
        logger.debug('Ignored exception', exc_info=True)
    try:
        from src.core.config import settings as _settings

        if not getattr(_settings, 'steam_enrichment_enabled', False):
            entry.poster_fallback = None
        elif not getattr(entry, 'poster_path', None) and not getattr(entry, 'poster_url', None):
            from src.core.repacks import enrichment as service

            entry.poster_fallback = service.cached_card_art(entry) or None
    except Exception:
        logger.debug('Ignored exception', exc_info=True)
    return entry


def _entry_search_text(entry) -> str:
    try:
        from src.core.repacks import enrichment as service

        return service.search_text_for(entry)
    except Exception:
        return str(getattr(entry, 'title', '') or '')


def _entry_meta_text(entry) -> str:
    return str(getattr(entry, 'meta_text', '') or '')


def _titles_enabled() -> bool:
    try:
        from src.core.config import settings as _s
        return bool(getattr(_s, 'repack_show_titles', False))
    except Exception:
        return False
from src.core.translations import tr, register_locale_refresh
from src.core.repacks.installer import get_install_coordinator, parse_size_bytes, inspect_inno_setup, build_inno_selection, default_install_dir, remember_install_dir
_SOURCE_DONATION_URLS = {'fitgirl': 'https://fitgirl-repacks.site/donations/', 'gog': 'https://gog-rev.com/support/',
                         'gogsquid': 'https://give.calibour.com/donate/4f49d2e78cbeaa1daba4e926c6ddb43d',
                         'gamebounty': 'https://gamebounty.st/support'}
_SOURCE_UPCOMING_SUPPORTED = {'fitgirl'}
_TAG_SOURCES = ('fitgirl',)
_GENRE_SOURCES = {'gamebounty': ['Action', 'Adventure', 'Arcade', "Beat 'em up", 'Card Game', 'Casual', 'Dungeon Crawler', 'Hack and Slash', 'Horror', 'Idle', 'Indie', 'Interactive Fiction', 'JRPG', 'Management', 'Metroidvania', 'Mystery', 'Platformer', 'Puzzle', 'RPG', 'Racing', 'Rhythm', 'Roguelike', 'Sandbox', "Shoot 'em up", 'Shooter', 'Simulation', 'Souls-like', 'Sports', 'Stealth', 'Strategy', 'Survival', 'Tower Defense', 'Visual Novel'],
                   'gogsquid': ['Action', 'Adventure', 'Arcade', 'Building', 'Card Game', 'Chess', 'Combat', 'Comedy', 'Detective-mystery', 'Economic', 'Educational', 'Espionage', 'Exploration', 'FPP', 'Fantasy', 'Fighting', 'Hidden Object', 'Historical', 'Horror', 'JRPG', 'Managerial', 'Metroidvania', 'Modern', 'Mystery', 'Narrative', 'Naval', 'Off-road', 'Open World', 'Pinball', 'Platformer', 'Point-and-click', 'Programming', 'Puzzle', 'Racing', 'Rally', 'Real-time', 'Roguelike', 'Role-playing', 'Sandbox', 'Sci-fi', "Shoot 'em Up", 'Shooter', 'Simulation', 'Soccer', 'Sports', 'Stealth', 'Strategy', 'Survival', 'TPP', 'Tactical', 'Team sport', 'Touring', 'Turn-based', 'Virtual life', 'Visual Novel'],
                   'gog': ['Action', 'Adventure', 'Arcade', 'Building', 'Card Game', 'Casual', 'Chess', 'Combat', 'Comedy', 'Detective-mystery', 'Economic', 'Educational', 'Espionage', 'Exploration', 'Fantasy', 'Fighting', 'FPP', 'Hidden Object', 'Historical', 'Horror', 'Indie', 'JRPG', 'Managerial', 'Metroidvania', 'Modern', 'Mystery', 'Narrative', 'Naval', 'Off-road', 'Open World', 'Pinball', 'Platformer', 'Point-and-click', 'Programming', 'Puzzle', 'Racing', 'Rally', 'Real-time', 'Roguelike', 'Role-playing', 'RPG', 'Sandbox', 'Sci-fi', "Shoot 'em Up", 'Shooter', 'Simulation', 'Soccer', 'Sports', 'Stealth', 'Strategy', 'Survival', 'Tactical', 'Team sport', 'Touring', 'TPP', 'Turn-based', 'Virtual life', 'Visual Novel']}

_NAV_REFRESH_INTERVAL_S = 180.0


_DETAILS_PREFETCH_MAX = 3
_DETAILS_PREFETCH_PER_SCREEN = 12
logger = logging.getLogger(__name__)
_GUI_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_PHOTO_DIR = os.path.join(_GUI_DIR, 'photos')
_SOURCE_TAB_ICON_FILENAMES = SOURCE_ICON_FILES

def _source_tab_icon(source_key: str, size: int = 22) -> QIcon | None:
    filename = _SOURCE_TAB_ICON_FILENAMES.get(source_key)
    if not filename:
        return None
    path = os.path.join(_PHOTO_DIR, filename)
    if not os.path.isfile(path):
        return None
    icon = branded_icon(f'repacks.tab_{source_key}', QIcon(path), size=size)
    return icon if not icon.isNull() else None
import json as _json

def _bookmarks_path() -> str:
    try:
        from src.core.config import paths as _paths
        base = _paths.config_dir
    except Exception:
        base = os.path.join(os.path.expanduser('~'), '.pirachest')
    return os.path.join(base, 'pirachest_bookmarks.json')

class _BookmarkStore(QObject):
    changed = Signal()
    _lock = threading.Lock()

    def __init__(self):
        super().__init__()
        self._items = {}
        self._loaded = False

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        try:
            with open(_bookmarks_path(), 'r', encoding='utf-8') as fh:
                data = _json.load(fh)
            if isinstance(data, list):
                for d in data:
                    if isinstance(d, dict) and d.get('url'):
                        self._items[f'{d.get('source', '')}|{d.get('url', '')}'] = d
        except Exception:
            logger.debug('Ignored exception', exc_info=True)

    def _save(self) -> None:
        try:
            path = _bookmarks_path()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = path + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as fh:
                _json.dump(list(self._items.values()), fh, ensure_ascii=False, indent=1)
            os.replace(tmp, path)
        except Exception:
            logger.exception('Failed to save bookmarks')

    def all(self) -> list:
        with self._lock:
            self._ensure_loaded()
            return list(self._items.values())

    def count(self) -> int:
        with self._lock:
            self._ensure_loaded()
            return len(self._items)

    def has(self, source: str, url: str) -> bool:
        with self._lock:
            self._ensure_loaded()
            return f'{source}|{url}' in self._items

    def add_entry(self, entry) -> bool:
        source = getattr(entry, 'source', '') or ''
        url = getattr(entry, 'url', '') or ''
        if not url:
            return False
        with self._lock:
            self._ensure_loaded()
            key = f'{source}|{url}'
            if key in self._items:
                return False
            self._items[key] = {'source': source, 'title': getattr(entry, 'title', ''), 'url': url, 'slug': getattr(entry, 'slug', None), 'poster_url': getattr(entry, 'poster_url', None), 'poster_path': getattr(entry, 'poster_path', None)}
        self._save()
        self.changed.emit()
        return True

    def remove(self, source: str, url: str) -> bool:
        with self._lock:
            self._ensure_loaded()
            key = f'{source}|{url}'
            if key not in self._items:
                return False
            del self._items[key]
        self._save()
        self.changed.emit()
        return True

    def to_entry(self, d: dict) -> RepackEntry:
        entry = RepackEntry(
            source=d.get('source', ''), title=d.get('title', ''), url=d.get('url', ''),
            poster_url=d.get('poster_url'), poster_path=d.get('poster_path'), slug=d.get('slug'),
            clean_title=d.get('clean_title'), meta_text=d.get('meta_text'),
            poster_fallback=d.get('poster_fallback'))
        return _decorate_repack_entry(entry)
_bookmark_store = None

def bookmark_store() -> _BookmarkStore:
    global _bookmark_store
    if _bookmark_store is None:
        _bookmark_store = _BookmarkStore()
    return _bookmark_store
_DWMWA_USE_IMMERSIVE_DARK_MODE = 20
_DWMWA_WINDOW_CORNER_PREFERENCE = 33
_DWMWA_SYSTEMBACKDROP_TYPE = 38
_DWMWCP_ROUND = 2
_DWMSBT_TRANSIENTWINDOW = 3

class FlowLayout(QLayout):
    def __init__(self, parent=None, margin: int=0, spacing: int=12):
        super().__init__(parent)
        self._items: list[QLayoutItem] = []
        self.setContentsMargins(margin, margin, margin, margin)
        self.setSpacing(spacing)

    def addItem(self, item: QLayoutItem) -> None:
        self._items.append(item)

    def insertWidget(self, index: int, widget: QWidget) -> None:
        self.addChildWidget(widget)
        index = max(0, min(index, len(self._items)))
        self._items.insert(index, QWidgetItem(widget))
        self.invalidate()

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int):
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect: QRect) -> None:
        if rect == self.geometry():
            super().setGeometry(rect)
            return
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        size += QSize(margins.left() + margins.right(), margins.top() + margins.bottom())
        return size

    def _do_layout(self, rect: QRect, test_only: bool) -> int:
        left, top, right, bottom = self.getContentsMargins()
        effective_rect = rect.adjusted(left, top, -right, -bottom)
        base_spacing = self.spacing()
        visible_items = [item for item in self._items if item.widget() is None or item.widget().isVisible()]
        row: list[QLayoutItem] = []
        y = effective_rect.y()
        line_height = 0
        available_w = effective_rect.width()

        def _flush_row(is_last: bool) -> None:
            nonlocal y, line_height
            if not row:
                return
            n = len(row)
            items_w = sum((it.sizeHint().width() for it in row))
            if n > 1 and (not is_last):
                gap = max(base_spacing, (available_w - items_w) / (n - 1))
            else:
                gap = base_spacing
            x = effective_rect.x()
            row_line_h = 0
            for it in row:
                iw = it.sizeHint().width()
                ih = it.sizeHint().height()
                if not test_only:
                    it.setGeometry(QRect(round(x), y, iw, ih))
                x += iw + gap
                row_line_h = max(row_line_h, ih)
            line_height = row_line_h
            y += line_height + base_spacing
        for item in visible_items:
            item_width = item.sizeHint().width()
            items_w_if_added = sum((it.sizeHint().width() for it in row)) + item_width
            gaps_if_added = len(row) * base_spacing
            if row and items_w_if_added + gaps_if_added > available_w:
                _flush_row(is_last=False)
                row = [item]
            else:
                row.append(item)
        if row:
            _flush_row(is_last=True)
        total_h = y - base_spacing - effective_rect.y() if line_height else 0
        return total_h + top + bottom
from src.core.artwork import images, image_file, FIT, FRAME
from src.core.playback import MpvError, MpvFrameSink

def _stop_previous_movie(image_label) -> None:
    try:
        movie = image_label.movie()
    except Exception:
        movie = None
    if movie is not None:
        movie.stop()
        movie.deleteLater()
        QLabel.setMovie(image_label, None)

class _SteppedAnimator(QObject):
    finished = Signal()

    def __init__(self, setter, parent=None):
        super().__init__(parent)
        self._setter = setter
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(150)
        self._anim.valueChanged.connect(lambda v: self._setter(float(v)))
        self._anim.finished.connect(self.finished.emit)

    def stop(self) -> None:
        self._anim.stop()

    def setDuration(self, ms: int) -> None:
        self._anim.setDuration(max(ms, 16))

    def setStartValue(self, value) -> None:
        self._anim.setStartValue(float(value))

    def setEndValue(self, value) -> None:
        self._anim.setEndValue(float(value))
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def start(self) -> None:
        self._anim.start()

class _AnimatedPosterMixin:
    _LIFT_PX = 8
    _HOVER_MS = 130
    _PRESS_MS = 90

    def _init_poster_animations(self) -> None:
        self._anim_base_pos = self._poster_lbl.pos()
        self._pos_anim = _SteppedAnimator(self._apply_lift_offset)

    def _apply_lift_offset(self, offset_y: float) -> None:
        poster_lbl = getattr(self, '_poster_lbl', None)
        if poster_lbl is None or not _qt_is_valid(self) or (not _qt_is_valid(poster_lbl)):
            self._stop_poster_animation()
            return
        base = self._anim_base_pos
        poster_lbl.move(base.x(), round(base.y() - offset_y))
        self.update()

    def _stop_poster_animation(self) -> None:
        pos_anim = getattr(self, '_pos_anim', None)
        if pos_anim is not None and _qt_is_valid(pos_anim):
            pos_anim.stop()

    def _animate_to(self, offset_y: int, duration: int) -> None:
        if not _qt_is_valid(self) or not _qt_is_valid(self._poster_lbl):
            return
        self._pos_anim.stop()
        if duration <= 0 or not animations_enabled():
            self._apply_lift_offset(float(offset_y))
            return
        current_offset = self._anim_base_pos.y() - self._poster_lbl.pos().y()
        self._pos_anim.setDuration(duration)
        self._pos_anim.setStartValue(current_offset)
        self._pos_anim.setEndValue(offset_y)
        self._pos_anim.start()

    def animate_hover_enter(self) -> None:
        self._animate_to(self._LIFT_PX, self._HOVER_MS)

    def animate_hover_leave(self) -> None:
        self._animate_to(0, self._HOVER_MS)

    def animate_press(self) -> None:
        self._animate_to(self._LIFT_PX - 3, self._PRESS_MS)

    def animate_release(self, still_hovering: bool) -> None:
        if still_hovering:
            self._animate_to(self._LIFT_PX, self._PRESS_MS)
        else:
            self._animate_to(0, self._PRESS_MS)

    def hideEvent(self, event) -> None:
        self._stop_poster_animation()
        poster_lbl = getattr(self, '_poster_lbl', None)
        if poster_lbl is not None and _qt_is_valid(poster_lbl):
            poster_lbl.move(self._anim_base_pos)
        super().hideEvent(event)

class PosterCard(_AnimatedPosterMixin, QWidget):
    clicked_poster = Signal(object)
    download_requested = Signal(object)
    hovered = Signal(object)
    POSTER_WIDTH = 150
    POSTER_HEIGHT = 210
    _HOVER_HEADROOM_PX = 8

    def __init__(self, parent=None):
        super().__init__(parent)
        self._entry = None
        self.setFixedSize(self.POSTER_WIDTH, self.POSTER_HEIGHT + self._HOVER_HEADROOM_PX)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet('background: transparent; border: none;')
        self._poster_lbl = ImageLabel(self)
        self._poster_lbl.setBorderRadius(6, 6, 6, 6)
        self._poster_lbl.setGeometry(0, self._HOVER_HEADROOM_PX, self.POSTER_WIDTH, self.POSTER_HEIGHT)
        self._fallback_icon = None
        self._source_badge_lbl = None
        self._badge_lbls = []
        self._badge_state = None
        self._init_poster_animations()

    def bind(self, entry) -> None:
        self._entry = entry
        if self._fallback_icon is not None:
            self._fallback_icon.deleteLater()
            self._fallback_icon = None
            self._poster_lbl.setStyleSheet('')
        if self._source_badge_lbl is not None:
            self._source_badge_lbl.deleteLater()
            self._source_badge_lbl = None
        self.set_badges(badges_for(entry))
        _stop_previous_movie(self._poster_lbl)
        self._poster_lbl.setImage(None)
        self._poster_lbl.setFixedSize(self.POSTER_WIDTH, self.POSTER_HEIGHT)
        if entry.poster_path:
            self.set_poster_path(entry.poster_path)
        elif not entry.poster_url:
            self.show_fallback_icon()

    def set_badges(self, keys) -> None:
        offset = 26 if hasattr(self, '_remove_x') else 0
        keys = tuple(k for k in keys if k != 'hypervisor')
        state = (keys, offset)
        if state == self._badge_state:
            return
        self._badge_state = state
        for lbl in self._badge_lbls:
            lbl.deleteLater()
        self._badge_lbls = []
        for i, key in enumerate(keys):
            pix = _badge_pixmap(key, 22, True)
            if pix.isNull():
                continue
            badge = QLabel(self._poster_lbl)
            badge.setPixmap(pix)
            badge.setFixedSize(26, 26)
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            badge.setToolTip(_badge_text(key)[0])
            shadow = QGraphicsDropShadowEffect(badge)
            shadow.setBlurRadius(6)
            shadow.setOffset(0, 1)
            shadow.setColor(QColor(0, 0, 0, 170))
            badge.setGraphicsEffect(shadow)
            badge.move(self.POSTER_WIDTH - 26 - 6 - offset - i * 30, 6)
            badge.show()
            badge.raise_()
            self._badge_lbls.append(badge)

    def set_source_badge(self, source: str) -> None:
        filename = _SOURCE_TAB_ICON_FILENAMES.get(source)
        if not filename or self._source_badge_lbl is not None:
            return
        path = os.path.join(_PHOTO_DIR, filename)
        if not os.path.isfile(path):
            return
        icon = branded_icon(f'repacks.tab_{source}', QIcon(path), size=20)
        pix = icon.pixmap(20, 20)
        if pix.isNull():
            return
        badge = QLabel(self._poster_lbl)
        badge.setPixmap(pix)
        badge.setFixedSize(26, 26)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setStyleSheet(
            f'background-color: {palette()["card_bg"]};'
            f' border: 1px solid {palette()["surface_border"]}; border-radius: 6px;')
        badge.move(6, 6)
        badge.show()
        badge.raise_()
        self._source_badge_lbl = badge

    def enterEvent(self, event):
        if self._entry is not None:
            self.hovered.emit(self._entry)
        grid = self.parent()
        while grid is not None and not hasattr(grid, 'is_scrolling'):
            grid = grid.parent()
        if grid is not None and grid.is_scrolling:
            super().enterEvent(event)
            return
        self.raise_()
        self.animate_hover_enter()
        play_sfx('hover')
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.hovered.emit(None)
        self.animate_hover_leave()
        super().leaveEvent(event)

    def show_fallback_icon(self) -> None:
        if self._fallback_icon is not None:
            return
        self._poster_lbl.setStyleSheet(f'background-color: {_surface_tint_color(14)}; border-radius: 6px;')
        wrapper = QWidget(self._poster_lbl)
        wrapper.setFixedSize(self.POSTER_WIDTH, self.POSTER_HEIGHT)
        wrapper.setStyleSheet('background: transparent;')
        wrapper_layout = QVBoxLayout(wrapper)
        wrapper_layout.setContentsMargins(10, 0, 10, 0)
        wrapper_layout.setSpacing(8)
        wrapper_layout.addStretch(1)
        icon_lbl = QLabel(wrapper)
        icon_lbl.setPixmap(themed_icon('repacks.card_fallback', FluentIcon.GAME, size=36, color=_body_text_color()).pixmap(36, 36))
        icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_lbl.setStyleSheet('background: transparent;')
        wrapper_layout.addWidget(icon_lbl)
        title_lbl = QLabel(_entry_title(self._entry), wrapper)
        title_lbl.setWordWrap(True)
        title_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title_lbl.setStyleSheet(f'background: transparent; font-size: 11px; color: {palette()['primary_text']};')
        title_lbl.setMaximumHeight(60)
        wrapper_layout.addWidget(title_lbl)
        wrapper_layout.addStretch(1)
        wrapper.show()
        self._fallback_icon = wrapper

    @property
    def entry(self):
        return self._entry

    @property
    def poster_url(self) -> str | None:
        return self._entry.poster_url if self._entry is not None else None

    def set_poster_path(self, path: str) -> None:
        if self._fallback_icon is not None:
            self._fallback_icon.deleteLater()
            self._fallback_icon = None
            self._poster_lbl.setStyleSheet('')
        _stop_previous_movie(self._poster_lbl)
        self._entry.poster_path = path

        def _apply(pix, _path=path):
            if not _qt_is_valid(self) or not _qt_is_valid(self._poster_lbl):
                return
            if self._entry is None or self._entry.poster_path != _path:
                return
            if pix.isNull():
                self.show_fallback_icon()
                return
            self._poster_lbl.setImage(pix)
            self._poster_lbl.setFixedSize(self.POSTER_WIDTH, self.POSTER_HEIGHT)
        images.get(path, (self.POSTER_WIDTH, self.POSTER_HEIGHT), _apply, mode=FRAME, owner=self)

    def unload_pixmap(self) -> None:
        if self._entry is not None and self._entry.poster_path and not self._poster_lbl.isNull():
            _stop_previous_movie(self._poster_lbl)
            self._poster_lbl.setImage(None)
            self._poster_lbl.setFixedSize(self.POSTER_WIDTH, self.POSTER_HEIGHT)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton:
            self._show_grid_context_menu()
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self.animate_press()
        super().mousePressEvent(event)

    def _show_grid_context_menu(self) -> None:
        menu = _mica_menu(self)
        act_open = QAction(tr('repacks.open_details'), menu)
        act_dl = QAction(tr('repacks.download').capitalize(), menu)
        act_web = QAction(tr('repacks.open_in_website'), menu)
        source = getattr(self._entry, 'source', '') or ''
        marked = bookmark_store().has(source, getattr(self._entry, 'url', ''))
        act_bm = QAction(tr('repacks.remove_bookmark') if marked else tr('repacks.bookmark_it'), menu)
        act_open.triggered.connect(lambda _checked=False: self.clicked_poster.emit(self._entry))
        act_dl.triggered.connect(lambda _checked=False: self.download_requested.emit(self._entry))
        act_web.triggered.connect(lambda _checked=False: open_external_url(getattr(self._entry, 'url', '')))
        act_bm.triggered.connect(lambda _checked=False: bookmark_store().remove(source, self._entry.url) if marked else bookmark_store().add_entry(self._entry))
        menu.addAction(act_open)
        menu.addAction(act_dl)
        menu.addAction(act_web)
        menu.addAction(act_bm)
        menu.exec(self.cursor().pos())

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.MiddleButton and self._entry is not None and self.rect().contains(event.position().toPoint()):
            src = next((str(v) for v in (getattr(self._entry, a, None) for a in ('poster_path', 'poster_url', 'poster_fallback', 'steam_poster')) if v), '')
            open_image(src, self.window(), getattr(self._entry, 'display_title', ''))
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            still_hovering = self.rect().contains(event.position().toPoint())
            self.animate_release(still_hovering)
            if still_hovering:
                play_sfx('click')
                self.clicked_poster.emit(self._entry)
        super().mouseReleaseEvent(event)

class PopularCarousel(QWidget):
    poster_clicked = Signal(object)
    download_requested = Signal(object)
    context_requested = Signal(object, object)
    hovered = Signal(object)

    PAGE_SIZE = 5
    MIN_VISIBLE = 2
    _ROW_FIXED_OVERHEAD = 96
    _CARD_SPACING = 14

    def __init__(self, parent=None):
        super().__init__(parent)
        self._entries: list = []
        self._page = 0
        self._dots: list[QWidget] = []
        self._rendered_key = None
        card_h = PosterCard.POSTER_HEIGHT + PosterCard._HOVER_HEADROOM_PX
        self._section_h = card_h + 8 + 24 + 10 + 6 + 10
        self.setFixedHeight(self._section_h)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(10)
        self._header_lbl = StrongBodyLabel(tr('repacks.most_popular_this_week'))
        self._header_lbl.setStyleSheet(f'font-size: 16px; font-weight: 600; color: {palette()["primary_text"]};')
        self._header_lbl.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        outer.addWidget(self._header_lbl)

        self._strip = PosterStrip(
            cell_w=PosterCard.POSTER_WIDTH, poster_h=PosterCard.POSTER_HEIGHT, key_attr='url', title_attr='display_title',
            cover_attrs=('poster_path', 'poster_url', 'poster_fallback', 'steam_poster'), show_caption=False,
            colors_fn=_grid_colors, gap=self._CARD_SPACING, height=card_h + 8, tooltip_fn=lambda _entry: '',
            fallback_icon_fn=lambda: themed_icon('repacks.card_fallback', FluentIcon.GAME, size=48, color=_body_text_color()))
        self._strip._badge_fn = _entry_badges
        self._strip.poster_clicked.connect(self.poster_clicked.emit)
        self._strip.context_requested.connect(self.context_requested.emit)
        self._strip.hovered.connect(self.hovered.emit)

        row = QHBoxLayout()
        row.setSpacing(10)
        row.addStretch(1)
        self.prev_btn = self._arrow('repacks.latest_prev', FluentIcon.LEFT_ARROW, -1)
        self.next_btn = self._arrow('repacks.latest_next', FluentIcon.RIGHT_ARROW, 1)
        row.addWidget(self.prev_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        self._holder = QWidget(self)
        self._holder.setStyleSheet('background: transparent;')
        holder_row = QHBoxLayout(self._holder)
        holder_row.setContentsMargins(0, 0, 0, 0)
        holder_row.addWidget(self._strip, 0, Qt.AlignmentFlag.AlignHCenter)
        row.addWidget(self._holder)
        row.addWidget(self.next_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addStretch(1)
        outer.addLayout(row)

        self._dots_row = QHBoxLayout()
        self._dots_row.setSpacing(6)
        self._dots_row.addStretch(1)
        self._dots_row.addStretch(1)
        outer.addLayout(self._dots_row)

        self.setVisible(False)
        register_locale_refresh(self, self._apply_locale)

    def _arrow(self, key, icon, step):
        button = _BoxedArrow(themed_icon(key, icon), self)
        apply_tool_button_theme(button)
        button.setFixedSize(36, 36)
        button.clicked.connect(lambda *_: self._go(step))
        return button

    def _apply_locale(self, *_args) -> None:
        self._header_lbl.setText(tr('repacks.most_popular_this_week'))

    def _visible_count(self) -> int:
        row_width = self.width() - self._ROW_FIXED_OVERHEAD
        card_w = PosterCard.POSTER_WIDTH + self._CARD_SPACING
        return max(self.MIN_VISIBLE, min(self.PAGE_SIZE, row_width // card_w))

    def set_entries(self, entries: list) -> None:
        self._entries = entries or []
        self._page = 0
        self._rendered_key = None
        self.setVisible(bool(self._entries))
        self.setFixedHeight(self._section_h if self._entries else 0)
        self._render()

    def set_section_visible(self, visible: bool) -> None:
        self.setVisible(bool(visible) and bool(self._entries))

    def _render(self, animate: bool = False) -> None:
        count = self._visible_count()
        pages = (len(self._entries) + count - 1) // count
        self._page = max(0, min(self._page, pages - 1))
        if self._rendered_key == (count, self._page):
            return
        self._rendered_key = (count, self._page)
        start = max(0, min(self._page * count, len(self._entries) - count))
        entries = self._entries[start:start + count]
        step = PosterCard.POSTER_WIDTH + self._CARD_SPACING
        self._holder.setFixedWidth(count * step - self._CARD_SPACING + 4)
        self._strip.setFixedWidth(max(1, len(entries)) * step - self._CARD_SPACING + 4)
        if animate and self._strip.isVisible() and animations_enabled():
            self._strip.play_wave(False, lambda: self._strip.set_entries(entries), 110)
        else:
            self._strip.set_entries(entries)
        self.prev_btn.setEnabled(self._page > 0)
        self.next_btn.setEnabled(self._page < pages - 1)
        self._sync_dots(pages)

    def refresh_badges(self, *_args) -> None:
        for entry in self._entries:
            _decorate_repack_entry(entry)
        self._strip.refresh()

    def _sync_dots(self, pages: int) -> None:
        while len(self._dots) > pages:
            dot = self._dots.pop()
            self._dots_row.removeWidget(dot)
            dot.deleteLater()
        while len(self._dots) < pages:
            dot = _QPB(self)
            dot.setCursor(Qt.CursorShape.PointingHandCursor)
            dot.clicked.connect(lambda _c=False, page=len(self._dots): self._go(page - self._page))
            self._dots_row.insertWidget(self._dots_row.count() - 1, dot)
            self._dots.append(dot)
        self._update_dot_colors()

    def _update_dot_colors(self) -> None:
        for i, dot in enumerate(self._dots):
            color = themeColor().name() if i == self._page else _inactive_dot_color()
            dot.setFixedSize(18 if i == self._page else 7, 7)
            dot.setStyleSheet(f'background-color: {color}; border: none; border-radius: 3px;')

    def _go(self, step: int) -> None:
        self._page += step
        self._render(True)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._render()

    def showEvent(self, event):
        super().showEvent(event)
        self._render()


class BookmarkPosterCard(PosterCard):
    open_requested = Signal(object)
    download_requested = Signal(object)
    website_requested = Signal(object)
    remove_requested = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._remove_x = _QPB('✕', self._poster_lbl)
        self._remove_x.setFixedSize(20, 20)
        self._remove_x.setCursor(Qt.CursorShape.PointingHandCursor)
        self._style_remove_x()
        register_theme_refresh(self, self._style_remove_x)
        self._remove_x.clicked.connect(lambda _checked=False: self.remove_requested.emit(self._entry))
        self._remove_x.show()
        self._remove_x.raise_()

    def _style_remove_x(self) -> None:
        pal = palette()
        with suppress(RuntimeError):
            self._remove_x.setStyleSheet(
                'QPushButton {'
                f' background-color: {pal["card_bg"]}; color: {pal["primary_text"]};'
                f' border: 1px solid {pal["card_border"]}; border-radius: 10px; font-size: 11px;'
                ' }'
                ' QPushButton:hover {'
                f' background-color: {pal["state_error"]}; color: {pal["on_accent"]};'
                ' }')

    def bind(self, entry) -> None:
        super().bind(entry)
        self.set_source_badge(getattr(entry, 'source', ''))
        self._remove_x.raise_()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        x = getattr(self, '_remove_x', None)
        if x is not None:
            x.move(max(0, self._poster_lbl.width() - 26), 6)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton:
            self._show_menu(event.globalPosition().toPoint())
            event.accept()
            return
        super().mousePressEvent(event)

    def _show_menu(self, global_pos) -> None:
        menu = _mica_menu(self)
        act_open = QAction(tr('repacks.open_details'), menu)
        act_dl = QAction(tr('repacks.download').capitalize(), menu)
        act_web = QAction(tr('repacks.open_in_website'), menu)
        act_rm = QAction(tr('repacks.remove_bookmark'), menu)
        act_open.triggered.connect(lambda _checked=False: self.open_requested.emit(self._entry))
        act_dl.triggered.connect(lambda _checked=False: self.download_requested.emit(self._entry))
        act_web.triggered.connect(lambda _checked=False: self.website_requested.emit(self._entry))
        act_rm.triggered.connect(lambda _checked=False: self.remove_requested.emit(self._entry))
        menu.addAction(act_open)
        menu.addAction(act_dl)
        menu.addAction(act_web)
        menu.addSeparator()
        menu.addAction(act_rm)
        menu.exec(global_pos)

class BookmarksPage(QWidget):
    open_requested = Signal(object)
    download_requested = Signal(object)
    back_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('bookmarksPage')
        self.setStyleSheet('background: transparent;')
        outer = QVBoxLayout(self)


        outer.setContentsMargins(24, 12, 24, 0)
        outer.setSpacing(10)
        back_btn = PushButton(themed_icon('repacks.bookmarks_back', FluentIcon.RETURN), tr('repacks.back_to_grid'))
        back_btn.setFixedHeight(32)
        self._back_btn = back_btn
        back_btn.clicked.connect(self.back_requested.emit)
        outer.addWidget(back_btn, 0, Qt.AlignmentFlag.AlignLeft)
        self._scroll = SmoothScrollArea(self)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self._scroll.setStyleSheet('QScrollArea { background: transparent; border: none; }')
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._wrap = QWidget()
        self._wrap.setStyleSheet('background: transparent;')
        self._wrap_lay = QVBoxLayout(self._wrap)
        self._wrap_lay.setContentsMargins(4, 6, 8, 6)
        self._wrap_lay.setSpacing(0)
        self._flow_container = QWidget(self._wrap)
        self._flow_container.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self._flow_container.setStyleSheet('background: transparent;')
        self._flow = FlowLayout(self._flow_container, margin=0, spacing=14)
        self._wrap_lay.addWidget(self._flow_container)
        self._wrap_lay.addStretch(1)
        self._scroll.setWidget(self._wrap)
        outer.addWidget(self._scroll, 1)
        outer.addStretch(0)
        self._empty = QWidget(self)
        self._empty.setStyleSheet('background: transparent;')
        empty_lay = QVBoxLayout(self._empty)
        empty_lay.setContentsMargins(0, 0, 0, 0)
        empty_lay.setSpacing(8)
        empty_lay.addStretch(1)
        self._empty_icon = QLabel(self._empty)
        self._empty_icon.setFixedSize(44, 44)
        self._empty_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_lay.addWidget(self._empty_icon, 0, Qt.AlignmentFlag.AlignHCenter)
        self._empty_title = StrongBodyLabel(self._empty)
        self._empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_lay.addWidget(self._empty_title)
        self._empty_hint = CaptionLabel(self._empty)
        self._empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_hint.setWordWrap(True)
        empty_lay.addWidget(self._empty_hint)
        empty_lay.addStretch(1)
        self._empty.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._empty.hide()
        self._style_empty()
        register_theme_refresh(self, self._style_empty)
        register_locale_refresh(self, self._apply_empty_locale)
        self._cards = []
        self._dirty = True
        bookmark_store().changed.connect(lambda: setattr(self, '_dirty', True))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._empty.setGeometry(self.rect())

    def _apply_empty_locale(self, *_args) -> None:
        self._empty_title.setText(tr('repacks.bookmarks_empty_title'))
        self._empty_hint.setText(tr('repacks.bookmarks_empty_hint'))

    def _style_empty(self) -> None:
        with suppress(RuntimeError):
            self._empty_icon.setPixmap(_bookmark_icon(True).pixmap(44, 44))
            self._apply_empty_locale()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._dirty:
            self.rebuild()
        _after_paint(self._force_relayout)

    def rebuild(self) -> None:
        self._dirty = False
        entries = [bookmark_store().to_entry(d) for d in bookmark_store().all()]
        for card in self._cards:
            self._flow.removeWidget(card)
            card.hide()
            card.setParent(None)
            card.deleteLater()
        self._cards.clear()
        for entry in entries:
            card = BookmarkPosterCard(self._flow_container)
            card.bind(entry)
            card.clicked_poster.connect(lambda e: self.open_requested.emit(e))
            card.open_requested.connect(self.open_requested.emit)
            card.download_requested.connect(self.download_requested.emit)
            card.website_requested.connect(self._open_website)
            card.remove_requested.connect(self._remove)
            self._flow.addWidget(card)
            card.show()
            self._cards.append(card)
            if entry.poster_path and os.path.isfile(entry.poster_path):
                card.set_poster_path(entry.poster_path)
            elif entry.poster_url:
                card.set_poster_path(entry.poster_url)
            else:
                card.show_fallback_icon()
        self._empty.setGeometry(self.rect())
        self._empty.raise_()
        self._empty.setVisible(not entries)
        self._scroll.setVisible(bool(entries))
        self._flow.invalidate()
        self._flow.update()
        self._flow.activate()
        self._flow_container.updateGeometry()
        _after_paint(self._force_relayout)

    def _force_relayout(self) -> None:
        self._flow.activate()
        self._flow.update()
        self._flow_container.updateGeometry()


    def _open_website(self, entry) -> None:
        open_external_url(getattr(entry, 'url', ''))

    def _remove(self, entry) -> None:
        bookmark_store().remove(getattr(entry, 'source', ''), getattr(entry, 'url', ''))
        self.rebuild()
        bar = InfoBar.info(title=tr('repacks.remove_bookmark'), content=_entry_title(entry), orient=Qt.Orientation.Horizontal,
                           isClosable=True, position=InfoBarPosition.TOP_RIGHT, duration=5000, parent=self.window())
        undo = PushButton(_tr_or('common.undo', 'Undo'))
        undo.clicked.connect(lambda: (bookmark_store().add_entry(entry), self.rebuild(), bar.close()))
        bar.addWidget(undo)

class MetaField(QWidget):
    def __init__(self, label: str, value: str, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        align = Qt.AlignmentFlag.AlignLeft
        label_lbl = CaptionLabel(label.upper())
        label_lbl.setAlignment(align)
        label_lbl.setStyleSheet(f'font-weight: 400; color: {_muted_text_color()};')
        layout.addWidget(label_lbl)
        value_lbl = StrongBodyLabel(value)
        value_lbl.setAlignment(align)
        value_lbl.setWordWrap(True)
        value_lbl.setStyleSheet(f'font-weight: 700; color: {palette()['primary_text']};')
        layout.addWidget(value_lbl)

_HEART_ICON_CACHE: dict = {}


def _filled_heart_icon() -> QIcon:
    ink = to_color(resolve_icon_color(), '#ffffff')
    cached = _HEART_ICON_CACHE.get(ink.rgba())
    if cached is not None:
        return cached
    path = QPainterPath()
    path.moveTo(.5, .88)
    for c in ((.18, .62, .04, .45, .04, .28), (.04, .14, .15, .06, .27, .06), (.37, .06, .46, .12, .5, .2),
              (.54, .12, .63, .06, .73, .06), (.85, .06, .96, .14, .96, .28), (.96, .45, .82, .62, .5, .88)):
        path.cubicTo(*c)
    path.closeSubpath()
    pm = QPixmap(96, 96)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(96, 96)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(ink)
    p.drawPath(path)
    p.end()
    icon = _HEART_ICON_CACHE[ink.rgba()] = QIcon(pm)
    return icon


def _discord_logo_icon() -> QIcon | None:
    import sys
    from pathlib import Path
    here = Path(__file__).resolve().parent
    candidates = [base / sub / 'd.png' for base in (here, here.parent) for sub in ('photo', 'photos')]
    bundle = getattr(sys, '_MEIPASS', None)
    if bundle:
        candidates.append(Path(bundle) / 'src' / 'gui' / 'photos' / 'd.png')
    for candidate in candidates:
        if candidate.is_file():
            pm = QPixmap(str(candidate))
            if not pm.isNull():
                return tinted_icon(QIcon(pm), resolve_icon_color(), 20)
    logger.warning('Discord icon not found')
    return None


def make_tag_pill(text: str, parent=None, on_click=None, tip: str | None = None) -> PillPushButton:
    pill = PillPushButton(text, parent)
    pill.setChecked(True)
    pill.setCheckable(False)
    if on_click is not None:
        pill.setCursor(Qt.CursorShape.PointingHandCursor)
        pill.setToolTip(tip or tr('repacks.tag_pill_tooltip', tag=text))
        pill.clicked.connect(lambda _checked=False, t=text: on_click(t))
    else:
        pill.setCursor(Qt.CursorShape.ArrowCursor)

    def _repolish():
        style = pill.style()
        style.unpolish(pill)
        style.polish(pill)
        pill.update()
    register_theme_refresh(pill, _repolish)
    return pill

class _FrameView(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._img = None
        self._clip = QPainterPath()
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def resizeEvent(self, event) -> None:
        self._clip = QPainterPath()
        self._clip.addRoundedRect(QRectF(self.rect()), 8, 8)

    def set_frame(self, image: QImage) -> None:
        self._img = image
        self.update()

    def paintEvent(self, event) -> None:
        if self._img is None:
            return
        p = QPainter(self)
        p.setClipPath(self._clip)
        size = self._img.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding)
        target = QRectF(0, 0, size.width(), size.height())
        target.moveCenter(QRectF(self.rect()).center())
        p.drawImage(target, self._img)


class _VideoThumb(QWidget):
    MAX_W = 280
    HEIGHT = 158
    clicked = Signal(str)

    def __init__(self, video_url: str, downloader, parent=None):
        super().__init__(parent)
        self._video_url = video_url
        self._downloader = downloader
        self._path = None
        self._view = None
        self._player = None
        self._paused = False
        self.changed = 0.0
        self.setFixedSize(self.MAX_W, self.HEIGHT)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    @property
    def active(self) -> bool:
        return self._player is not None

    def activate(self) -> None:
        if self._player is not None:
            return
        try:
            self._player = MpvFrameSink(self, max_width=round(self.MAX_W * self.devicePixelRatioF()))
        except MpvError:
            logging.getLogger(__name__).warning('Video preview unavailable', exc_info=True)
            return
        self.changed = time.monotonic()
        self._view = _FrameView(self)
        self._view.setGeometry(0, 0, self.MAX_W, self.HEIGHT)
        self._view.show()
        self._player.frame_ready.connect(self._view.set_frame)
        self._downloader.video_ready.connect(self._on_video_ready, Qt.ConnectionType.UniqueConnection)
        self._downloader.request(self._video_url)

    def deactivate(self) -> None:
        if self._player is None:
            return
        self.changed = time.monotonic()
        with suppress(TypeError, RuntimeError):
            self._downloader.video_ready.disconnect(self._on_video_ready)
        if self._path is None:
            self._downloader.cancel(self._video_url)
        self._player.close()
        self._view.hide()
        self._player.deleteLater()
        self._view.deleteLater()
        self._player = self._view = self._path = None

    def _play(self) -> None:
        if self._player is not None and self._path is not None and not self._paused and self.isVisible():
            self._player.play()

    def _on_video_ready(self, url: str, path: str) -> None:
        if url != self._video_url or self._player is None:
            return
        self._path = path
        self._player.load(path)
        if self._paused or not self.isVisible():
            self._player.pause()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._play()

    def hideEvent(self, event) -> None:
        if self._player is not None:
            self._player.pause()
        super().hideEvent(event)

    def pause(self) -> None:
        self._paused = True
        if self._player is not None:
            self._player.pause()

    def resume(self) -> None:
        self._paused = False
        if self._player is None and self.isVisible():
            self.activate()
        self._play()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_ink(18))
        p.drawRoundedRect(QRectF(self.rect()), 8, 8)
        c = QRectF(self.rect()).center()
        p.setBrush(_ink(120))
        p.drawPolygon(QPolygonF([c + QPointF(-9, -12), c + QPointF(13, 0), c + QPointF(-9, 12)]))

    def mousePressEvent(self, event) -> None:
        self.clicked.emit(self._video_url)
        super().mousePressEvent(event)


class _ScreenshotThumb(QWidget):
    MAX_W = 280
    MAX_H = 280
    FALLBACK_H = 158
    clicked = Signal(str)

    def __init__(self, url: str, parent=None, delay_ms: int = 0):
        super().__init__(parent)
        self._path = url
        self._started = False
        self.setFixedSize(self.MAX_W, self.FALLBACK_H)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self._img = ImageLabel(self)
        self._img.setBorderRadius(8, 8, 8, 8)
        self._img.setFixedSize(self.MAX_W, self.FALLBACK_H)
        layout.addWidget(self._img)
        if delay_ms > 0:
            QTimer.singleShot(delay_ms, self, self._start)
        else:
            self._start()

    def _start(self) -> None:
        if self._started or not _qt_is_valid(self):
            return
        self._started = True
        images.get(self._path, (self.MAX_W, self.MAX_H), self._on_ready, mode=FIT, owner=self)

    def _on_ready(self, pix) -> None:
        if pix.isNull() or not _qt_is_valid(self):
            return
        dpr = pix.devicePixelRatio() or 1.0
        w, h = pix.width() / dpr, pix.height() / dpr
        if w > self.MAX_W:
            h = h * self.MAX_W / w
            w = self.MAX_W
        w, h = max(1, round(w)), max(1, round(h))
        self.setFixedSize(w, h)
        self._img.setFixedSize(w, h)
        self._img.setImage(pix)
        self._img.setScaledSize(QSize(w, h))

    def mousePressEvent(self, event) -> None:
        self.clicked.emit(self._path)
        super().mousePressEvent(event)


class ScreenshotGallery(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        from src.core.repacks.video_downloader import VideoDownloader
        self._thumbs: list[QWidget] = []
        self._videos: list[_VideoThumb] = []
        self._scroll = None
        self._video_downloader = VideoDownloader(self)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(10)
        self._header = StrongBodyLabel(tr('repacks.screenshots'))
        self._header.setStyleSheet(f'font-size: 14px; font-weight: 600; color: {palette()['primary_text']};')
        outer.addWidget(self._header)
        self._stack_layout = QVBoxLayout()
        self._stack_layout.setContentsMargins(0, 0, 0, 0)
        self._stack_layout.setSpacing(10)
        outer.addLayout(self._stack_layout)
        self.setVisible(False)
        register_locale_refresh(self, self._apply_locale)

    def _apply_locale(self, *_args) -> None:
        self._header.setText(tr('repacks.screenshots'))

    def set_urls(self, urls: list[str]) -> None:
        self.clear()
        if not urls:
            self.setVisible(False)
            return
        self.setVisible(True)
        for index, url in enumerate(sorted(urls, key=lambda u: not u.startswith('video::'))):
            if url.startswith('video::'):
                thumb = _VideoThumb(url[7:], self._video_downloader, self)
                thumb.clicked.connect(self._on_video_clicked)
                self._videos.append(thumb)
            else:
                thumb = _ScreenshotThumb(url, self, delay_ms=min(index, 8) * 45)
                thumb.clicked.connect(self._on_thumb_clicked)
            self._stack_layout.addWidget(thumb)
            self._thumbs.append(thumb)
        if self._videos:
            QTimer.singleShot(50, self, self.update_visible_videos)

    def clear(self) -> None:
        for video in self._videos:
            video.deactivate()
        for thumb in self._thumbs:
            images.release(thumb)
            self._stack_layout.removeWidget(thumb)
            thumb.deleteLater()
        self._thumbs.clear()
        self._videos.clear()

    def pause_videos(self) -> None:
        for video in self._videos:
            video.deactivate()

    def play_external(self, url: str, title: str = '') -> None:
        if url:
            open_video(url, self._video_downloader, self.window(), title)

    def _scroll_area(self):
        if self._scroll is None:
            widget = self.parentWidget()
            while widget is not None and not isinstance(widget, SmoothScrollArea):
                widget = widget.parentWidget()
            self._scroll = widget
        return self._scroll

    def update_visible_videos(self) -> None:
        if not self._videos:
            return
        scroll = self._scroll_area()
        if scroll is None:
            for video in self._videos:
                video.activate()
            return
        top = scroll.verticalScrollBar().value() - 300
        bottom = top + 600 + scroll.viewport().height()
        content = scroll.widget()
        now = time.monotonic()
        for video in self._videos:
            y = video.mapTo(content, QPoint(0, 0)).y()
            if y + video.height() >= top and y <= bottom:
                video.activate()
            elif video.active and now - video.changed >= 1.0:
                video.deactivate()

    def _open(self, opener, target) -> None:
        for video in self._videos:
            video.pause()
        viewer = opener(target, self.window()) if opener is open_image else opener(target, self._video_downloader, self.window())
        if viewer:
            viewer.finished.connect(self._resume_videos)
        else:
            self._resume_videos()

    def _resume_videos(self, *_args) -> None:
        for video in self._videos:
            video.resume()

    def _on_thumb_clicked(self, path: str) -> None:
        self._open(open_image, path)

    def _on_video_clicked(self, video_url: str) -> None:
        self._open(open_video, video_url)


class _SiteLinkButton(HyperlinkButton):
    def __init__(self, text: str, parent, icon, style_fn, qss_fn):
        self._qss_fn = qss_fn
        super().__init__(parent)
        self._style_fn = style_fn
        self.setText(text)
        self.setIcon(icon)
        self.setIconSize(QSize(14, 14))

    def setStyleSheet(self, style: str) -> None:
        qss_fn = getattr(self, '_qss_fn', None)
        super().setStyleSheet(qss_fn() if qss_fn is not None else style)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._style_fn(self)

    def setUrl(self, url) -> None:
        super().setUrl(url)
        self._style_fn(self)


class CachedRichLabel(BodyLabel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._hfw_cache = {}

    def heightForWidth(self, width: int) -> int:
        cached = self._hfw_cache.get(width)
        if cached is not None:
            return cached
        height = super().heightForWidth(width)
        if len(self._hfw_cache) > 8:
            self._hfw_cache.clear()
        self._hfw_cache[width] = height
        return height

    def _drop_hfw_cache(self) -> None:
        cache = getattr(self, '_hfw_cache', None)
        if cache:
            cache.clear()

    def setText(self, text: str) -> None:
        self._drop_hfw_cache()
        super().setText(text)

    def setStyleSheet(self, style: str) -> None:
        self._drop_hfw_cache()
        super().setStyleSheet(style)

    def changeEvent(self, event) -> None:
        try:
            if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange,
                                QEvent.Type.PaletteChange):
                self._drop_hfw_cache()
        except Exception:
            logger.debug('Ignored exception', exc_info=True)
        super().changeEvent(event)


class CollapsibleSection(QWidget):
    _ANIM_MS = 200
    _HDR = 50
    _PAD = 16
    toggled = Signal(bool)

    def __init__(self, title: str, parent=None, expanded: bool=False):
        super().__init__(parent)
        self._title = title
        self._expanded = expanded
        self._p = 1.0 if expanded else 0.0
        self._hovering = False
        self._body_h = 0
        self._current_html = ''
        self._raw_body_text = ''
        self._body_is_features = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, False)
        self._body_lbl = CachedRichLabel(self)
        self._body_lbl.setWordWrap(True)
        self._body_lbl.setTextFormat(Qt.TextFormat.RichText)
        self._body_lbl.setOpenExternalLinks(True)
        self._body_lbl.setCursor(Qt.CursorShape.ArrowCursor)
        self._body_lbl.setVisible(expanded)
        self._anim = QVariantAnimation(self)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._set_progress)
        self._load_theme()
        self._measure()
        self._apply()
        qconfig.themeChanged.connect(self._on_theme_changed)
        qconfig.themeColorChanged.connect(self._on_theme_changed)

    def _load_theme(self) -> None:
        self._title_color = _strong_text_qcolor()
        if isDarkTheme():
            self._bg, self._hover_bg = QColor(255, 255, 255, 15), QColor(255, 255, 255, 21)
        else:
            self._bg, self._hover_bg = QColor(255, 255, 255, 179), QColor(249, 249, 249, 128)
        self._body_lbl.setStyleSheet(f'font-size: 14px; font-weight: 500; line-height: {_DESC_LINE_HEIGHT_PCT}%; color: {_body_text_color()}; background: transparent;')

    def _on_theme_changed(self, *_args) -> None:
        self._refresh_all()
        _after_paint(self._refresh_all)

    def _refresh_all(self) -> None:
        if not _qt_is_valid(self):
            return
        self._load_theme()
        if self._raw_body_text:
            html = render_features_html(self._raw_body_text) if self._body_is_features else render_description_html(self._raw_body_text)
            if html != self._current_html:
                self._current_html = html
                self._body_lbl.setText(html)
        self._measure()
        self._apply()
        self.update()

    def set_body_text(self, text: str) -> None:
        lines = [ln.strip() for ln in (text or '').split('\n') if ln.strip()]
        self._raw_body_text = text or ''
        self._body_is_features = bool(lines) and all(ln.startswith(('•', '- ', '* ')) for ln in lines)
        render = render_features_html if self._body_is_features else render_description_html
        self.set_body_html(render(text))

    def set_body_html(self, html: str) -> None:
        self._current_html = html or ''
        self._body_lbl.setText(self._current_html)
        self._measure()
        self._apply()

    def _measure(self) -> None:
        width = self.width() - 2 * self._PAD
        if width <= 0:
            width = 268
        height = self._body_lbl.heightForWidth(width)
        if height <= 0:
            height = self._body_lbl.sizeHint().height()
        self._body_h = height + 22
        self._body_lbl.setGeometry(self._PAD, self._HDR + 4, width, height)

    def _apply(self) -> None:
        height = self._HDR + round(self._body_h * self._p)
        if self.height() != height:
            self.setFixedHeight(height)
        self._body_lbl.setVisible(self._p > 0.0)
        self.update()

    def _set_progress(self, value) -> None:
        self._p = float(value)
        self._apply()

    def toggle(self) -> None:
        self._set_expanded(not self._expanded)

    def _set_expanded(self, expanded: bool) -> None:
        self._expanded = expanded
        self.toggled.emit(expanded)
        target = 1.0 if expanded else 0.0
        self._anim.stop()
        self._measure()
        if not self.isVisible() or not animations_enabled() or self._p == target:
            self._set_progress(target)
            return
        self._anim.setStartValue(self._p)
        self._anim.setEndValue(target)
        self._anim.setDuration(max(60, int(self._ANIM_MS * abs(target - self._p))))
        self._anim.start()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.oldSize().width() != event.size().width():
            self._measure()
            self._apply()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() < self._HDR:
            self.toggle()
            event.accept()
            return
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space) and \
                event.modifiers() in (Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.KeypadModifier):
            self.toggle()
            event.accept()
            return
        super().keyPressEvent(event)

    def _set_hover(self, value: bool) -> None:
        if self._hovering != value:
            self._hovering = value
            self.update()

    def enterEvent(self, event):
        self._set_hover(True)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._set_hover(False)
        super().leaveEvent(event)

    def focusInEvent(self, event):
        self._set_hover(True)
        super().focusInEvent(event)

    def focusOutEvent(self, event):
        self._set_hover(self.underMouse())
        super().focusOutEvent(event)

    def paintEvent(self, event):
        w, h = self.width(), self.height()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, w, h), 12, 12)
        painter.fillPath(path, self._hover_bg if self._hovering else self._bg)
        if self.hasFocus():
            painter.setPen(QPen(themeColor(), 2))
            painter.drawPath(path)
        font = QFont(self.font())
        font.setPixelSize(14)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(self._title_color)
        title_rect = QRect(self._PAD, 0, w - self._PAD - 48, self._HDR)
        painter.drawText(title_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                         QFontMetrics(font).elidedText(self._title, Qt.TextElideMode.ElideRight, title_rect.width()))
        pen = QPen(self._title_color)
        pen.setWidthF(1.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.translate(w - 22, self._HDR / 2)
        painter.rotate(180.0 * self._p)
        chevron = QPainterPath()
        chevron.moveTo(-4, -2.5)
        chevron.lineTo(0, 2.5)
        chevron.lineTo(4, -2.5)
        painter.drawPath(chevron)
        painter.end()


_BULLET_RE = re.compile('^[•*-]\\s*')
_URL_RE = re.compile('(https?://[^\\s<>\\"]+)')
_HTTP_URL_RE = re.compile('(?i)^https?://')


def open_external_url(url: str) -> bool:
    url = (url or '').strip()
    if not _HTTP_URL_RE.match(url):
        return False
    return bool(QDesktopServices.openUrl(QUrl(url)))

def _escape_html(text: str) -> str:
    return text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')

def _linkify_inline(text: str) -> str:
    def _wrap(match: 're.Match[str]') -> str:
        url = match.group(1)
        return f'<a href="{url}" style="color:{themeColor().name()};">{url}</a>'
    return _URL_RE.sub(_wrap, text)

_DESC_PARAGRAPH_MARGIN_PX = 22
_DESC_LIST_ITEM_SPACING_PX = 8
_DESC_LINE_HEIGHT_PCT = 170
_UPDATE_SEPARATOR_WORDS = {'or', 'and then'}

def render_game_updates_html(raw_html: str) -> str:
    if not raw_html:
        return ''
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(raw_html, 'html.parser')
    color = themeColor().name()
    for ol in soup.find_all('ol'):
        ol['style'] = f'margin:0 0 {_DESC_PARAGRAPH_MARGIN_PX}px 0; padding-left:22px;'
    for li in soup.find_all('li'):
        li['style'] = f'margin-bottom:{_DESC_LIST_ITEM_SPACING_PX}px; line-height:{_DESC_LINE_HEIGHT_PCT}%;'
    for p in soup.find_all('p'):
        text = p.get_text(' ', strip=True).lower()
        is_separator = len(text) <= 80 and any((text == w or text.startswith(w + ' ') or text.endswith(' ' + w) or (f' {w} ' in text) for w in _UPDATE_SEPARATOR_WORDS))
        if is_separator:
            p['style'] = f'margin:{_DESC_LIST_ITEM_SPACING_PX}px 0 {_DESC_PARAGRAPH_MARGIN_PX}px 0; font-style:italic; color:{_muted_text_color()};'
        else:
            p['style'] = f'margin:0 0 {_DESC_PARAGRAPH_MARGIN_PX}px 0;'
    for a in soup.find_all('a'):
        href = (a.get('href') or '').strip()
        if not _HTTP_URL_RE.match(href):
            a.attrs = {}
            continue
        a.attrs = {'href': href, 'style': f'color:{color}; text-decoration:underline; word-wrap:break-word; overflow-wrap:break-word; word-break:break-all;'}
    container = soup.find('div')
    body = container.decode_contents() if container is not None else soup.decode_contents()
    return f'<div style="line-height:{_DESC_LINE_HEIGHT_PCT}%; word-wrap:break-word; overflow-wrap:break-word; word-break:break-all;">{body}</div>'

_DESC_SIZE_NOISE_RE = re.compile(
    r'^(?:\[\s*)?(?:from\s+)?\d+(?:[.,]\d+)?(?:\s*(?:~|～|–|—|-|to)\s*\d+(?:[.,]\d+)?)?'
    r'\s*(?:GB|MB|TB)(?:\s*(?:GB|MB|TB))?(?:\s*\[?\s*Selective\s+Download\s*\]?)?\s*\]?\.?$',
    re.IGNORECASE,
)
_DESC_META_NOISE_RE = re.compile(
    r'^(?:genres?/tags?|companies?|languages?|original\s+size|repack\s+size|final\s+size)\s*:'
    r'|^\[?\s*Selective\s+Download\s*\]?$',
    re.IGNORECASE,
)


def _desc_noise_line(line: str) -> bool:
    candidate = (line or '').replace('\x00', ' ').strip()
    candidate = _BULLET_RE.sub('', candidate).strip()
    if not candidate:
        return True
    return bool(_DESC_SIZE_NOISE_RE.match(candidate) or _DESC_META_NOISE_RE.match(candidate))


def render_description_html(text: str) -> str:
    if not text:
        return ''
    blocks = re.split('\\n\\s*\\n', text.strip())
    html_parts: list[str] = []

    def _flush_prose(prose_lines: list[str]) -> None:
        prose_lines = [line for line in prose_lines if not _desc_noise_line(line)]
        if not prose_lines:
            return
        joined = '\n'.join(prose_lines).strip()
        if not joined:
            return
        if joined.startswith('## '):
            heading_text = _linkify_inline(_escape_html(joined[3:].strip()))
            html_parts.append(f'<p style="margin:0 0 {_DESC_PARAGRAPH_MARGIN_PX}px 0; font-weight:600; font-size:16px;">{heading_text}</p>')
            return
        for line in joined.split('\n'):
            html_parts.append(f'<p style="margin:0 0 {_DESC_PARAGRAPH_MARGIN_PX}px 0;">{_linkify_inline(_escape_html(line))}</p>')

    def _flush_list(bullet_lines: list[str]) -> None:
        if not bullet_lines:
            return
        items = []
        for ln in bullet_lines:
            if _desc_noise_line(ln):
                continue
            item_text = _BULLET_RE.sub('', ln.strip())
            if not item_text:
                continue
            content = _linkify_inline(_escape_html(item_text))
            items.append(f'<li style="margin-bottom:{_DESC_LIST_ITEM_SPACING_PX}px;">{content}</li>')
        if items:
            html_parts.append(f'<ul style="margin:0 0 {_DESC_PARAGRAPH_MARGIN_PX}px 0; padding-left:22px;">' + ''.join(items) + '</ul>')
    for block in blocks:
        block = block.strip('\n')
        if not block.strip():
            continue
        pending_prose: list[str] = []
        pending_bullets: list[str] = []
        for raw_line in block.split('\n'):
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith(('•', '- ', '* ')):
                if pending_prose:
                    _flush_prose(pending_prose)
                    pending_prose = []
                pending_bullets.append(line)
            else:
                if pending_bullets:
                    _flush_list(pending_bullets)
                    pending_bullets = []
                pending_prose.append(line)
        if pending_bullets:
            _flush_list(pending_bullets)
        if pending_prose:
            _flush_prose(pending_prose)
    if html_parts:
        last = html_parts[-1]
        html_parts[-1] = re.sub('margin:0 0 \\d+px 0', 'margin:0', last, count=1)
    return f'<div style="word-wrap:break-word; overflow-wrap:break-word;">{''.join(html_parts)}</div>'
_FEATURE_BLOCK_SPACING_PX = 18

def render_features_html(text: str) -> str:
    if not text:
        return ''
    blocks = re.split('\\n\\s*\\n', text.strip())
    html_parts: list[str] = []

    def _render_list(bullet_lines: list[str]) -> str:
        items_html: list[str] = []
        for raw_line in bullet_lines:
            item_text = _BULLET_RE.sub('', raw_line.strip())
            if not item_text:
                continue
            content = _linkify_inline(_escape_html(item_text))
            items_html.append(f'<li style="margin-bottom:{_FEATURE_BLOCK_SPACING_PX}px;">{content}</li>')
        if not items_html:
            return ''
        items_html[-1] = items_html[-1].replace(f'margin-bottom:{_FEATURE_BLOCK_SPACING_PX}px;', 'margin-bottom:0px;', 1)
        return '<ul style="margin:0 0 ' + str(_FEATURE_BLOCK_SPACING_PX) + 'px 0; padding-left:20px;">' + ''.join(items_html) + '</ul>'
    for block in blocks:
        block = block.strip('\n')
        if not block.strip():
            continue
        pending_prose: list[str] = []
        pending_bullets: list[str] = []
        for raw_line in block.split('\n'):
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith(('•', '- ', '* ')):
                if pending_prose:
                    joined = ' '.join(pending_prose).strip()
                    if joined:
                        html_parts.append(f'<p style="margin:0 0 {_FEATURE_BLOCK_SPACING_PX}px 0; font-weight:600;">{_linkify_inline(_escape_html(joined))}</p>')
                    pending_prose = []
                pending_bullets.append(line)
            else:
                if pending_bullets:
                    rendered = _render_list(pending_bullets)
                    if rendered:
                        html_parts.append(rendered)
                    pending_bullets = []
                pending_prose.append(line)
        if pending_bullets:
            rendered = _render_list(pending_bullets)
            if rendered:
                html_parts.append(rendered)
        if pending_prose:
            joined = ' '.join(pending_prose).strip()
            if joined:
                html_parts.append(f'<p style="margin:0 0 {_FEATURE_BLOCK_SPACING_PX}px 0; font-weight:600;">{_linkify_inline(_escape_html(joined))}</p>')
    if not html_parts:
        return ''
    last = html_parts[-1]
    html_parts[-1] = re.sub('margin(?:-bottom)?:0(?:px)? 0 \\d+px 0;?', 'margin:0;', last, count=1)
    html_parts[-1] = re.sub('margin-bottom:\\d+px;">([^<]*)</li>$', 'margin-bottom:0px;">\\1</li>', html_parts[-1])
    return f'<div style="word-wrap:break-word; overflow-wrap:break-word; word-break:break-all;">{''.join(html_parts)}</div>'
_BACKWARDS_COMPAT_RE = re.compile('(?im)^\\s*This repack (?:IS|is not|IS NOT|is)\\b.*backwards compatible.*$')

def _extract_trailing_backwards_compat(intro_text: str) -> tuple[str, str]:
    if not intro_text:
        return (intro_text, '')
    lines = intro_text.split('\n')
    note_lines: list[str] = []
    while lines and (not lines[-1].strip() or _BACKWARDS_COMPAT_RE.match(lines[-1].strip())):
        line = lines.pop()
        stripped = line.strip()
        if stripped:
            note_lines.insert(0, stripped)
    if not note_lines:
        return (intro_text, '')
    cleaned = '\n'.join(lines).rstrip()
    note = ' '.join(note_lines).strip()
    return (cleaned, note)

_BULLETS = ('•', '- ', '* ')


def _peel_list_groups(text: str) -> tuple[str, list[tuple[str, str]]]:
    if not text or not any(ln.lstrip().startswith(_BULLETS) for ln in text.split('\n')):
        return (text, [])
    lines = text.split('\n')
    keep: list[str] = []
    groups: list[tuple[str, str]] = []
    i = 0
    n = len(lines)

    def _next_nonblank(k: int) -> int:
        while k < n and not lines[k].strip():
            k += 1
        return k

    while i < n:
        head = lines[i].strip()
        if head and not head.startswith(_BULLETS) and len(head) <= 100 and not head.endswith(('.', '!', '?')):
            j = _next_nonblank(i + 1)
            if j < n and lines[j].strip().startswith(_BULLETS):
                body: list[str] = []
                while j < n:
                    cur = lines[j].strip()
                    if cur.startswith(_BULLETS):
                        body.append(cur)
                        j += 1
                        continue
                    k = _next_nonblank(j)
                    if not cur and k < n and lines[k].strip().startswith(_BULLETS):
                        j = k
                        continue
                    break
                groups.append((head.rstrip(':').strip(), '\n'.join(body)))
                i = j
                continue
        keep.append(lines[i])
        i += 1
    return (re.sub('\\n{3,}', '\n\n', '\n'.join(keep)).strip(), groups)


def _merge_sections(sections: list[tuple[str, str]]) -> list[tuple[str, str]]:
    def _norm(value: str) -> str:
        return ' '.join(_BULLET_RE.sub('', value.strip()).casefold().split())

    merged: dict[str, tuple[str, list[str]]] = {}
    seen: set[str] = set()
    for heading, body in sections:
        key = _norm(heading)
        _h, lines = merged.setdefault(key, (heading, []))
        for line in (body or '').split('\n'):
            norm = _norm(line)
            if not norm:
                if lines and lines[-1]:
                    lines.append('')
                continue
            if norm in seen and line.strip().startswith(_BULLETS):
                continue
            seen.add(norm)
            lines.append(line)
    out = []
    for heading, lines in merged.values():
        body = '\n'.join(lines).strip()
        if body:
            out.append((heading, body))
    return out


def _split_description_sections(description: str) -> list[tuple[str, str]]:
    if not description:
        return []
    blocks = re.split('\\n\\n(?=## )', description)
    sections: list[tuple[str, str]] = []
    for block in blocks:
        block = block.strip()
        if not block:
            continue
        if block.startswith('## '):
            newline_idx = block.find('\n')
            if newline_idx == -1:
                heading, body = (block[3:].strip(), '')
            else:
                heading, body = (block[3:newline_idx].strip(), block[newline_idx + 1:].strip())
        else:
            heading, body = ('', block)
        sections.append((heading, body))
    return sections
_BONUS_FILE_PREFIX = 'fg-optional'
_BONUS_PATH_TOKENS = ('optional', 'selective')

class SelectiveDownloadEntry:
    __slots__ = ('label', 'category', 'patterns', 'required', 'size_hint', 'size_bytes', 'file_index')

    def __init__(self, label: str, category: str, patterns: list[str], required: bool=False, size_hint: str='', size_bytes: int=0, file_index: int=0):
        self.label = label
        self.category = category
        self.patterns = patterns
        self.required = required
        self.size_hint = size_hint
        self.size_bytes = size_bytes
        self.file_index = file_index

def _human_size(num_bytes: int) -> str:
    size = float(num_bytes)
    for unit in ('B', 'KB', 'MB', 'GB', 'TB'):
        if size < 1024.0:
            return f'{size:.1f} {unit}' if unit != 'B' else f'{int(size)} {unit}'
        size /= 1024.0
    return f'{size:.1f} PB'

def build_selective_entries_from_torrent(torrent_files: list[str], file_sizes: list[int] | None=None) -> list[SelectiveDownloadEntry]:
    entries: list[SelectiveDownloadEntry] = []
    if not torrent_files:
        return entries
    for i, path in enumerate(torrent_files):
        display_name = path.replace('\\', '/').split('/')[-1] or path
        path_norm = path.replace('\\', '/').lower()
        size_bytes = file_sizes[i] if file_sizes and i < len(file_sizes) else 0
        size_hint = _human_size(size_bytes)
        is_bonus = display_name.lower().startswith(_BONUS_FILE_PREFIX) or any((tok in path_norm for tok in _BONUS_PATH_TOKENS))
        required = not is_bonus
        category = 'Bonus Content' if is_bonus else 'Required'
        entries.append(SelectiveDownloadEntry(label=display_name, category=category, patterns=[path], required=required, size_hint=size_hint, size_bytes=size_bytes, file_index=i + 1))
    return entries

def resolve_selective_file_indices(entries: list[SelectiveDownloadEntry], selected_labels: set[str], torrent_files: list[str]) -> list[int]:
    wanted = [e for e in entries if e.label in selected_labels]
    indices: set[int] = set()
    for entry in wanted:
        if entry.file_index:
            indices.add(entry.file_index)
    return sorted(indices)

class _SourceRow(QAbstractButton):
    def __init__(self, name: str, magnet_url: str | None, accent: QColor, parent=None):
        super().__init__(parent)
        self._name, self._accent, self._key_focus = name, accent, False
        if magnet_url:
            self._sub = magnet_display_name(magnet_url) or tr('repacks.magnet_available')
        else:
            self._sub = tr('repacks.no_magnet_found')
        self.setEnabled(bool(magnet_url))
        self.setCursor(Qt.CursorShape.PointingHandCursor if magnet_url else Qt.CursorShape.ArrowCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setAccessibleName(f'{name}, {self._sub}')
        self.setFixedHeight(60)
        self._offset = 0.0
        self._overflow = 0
        self._scroll = QVariantAnimation(self)
        self._scroll.setStartValue(0.0)
        for step, value in ((0.1, 0.0), (0.45, 1.0), (0.6, 1.0), (0.95, 0.0)):
            self._scroll.setKeyValueAt(step, value)
        self._scroll.setEndValue(0.0)
        self._scroll.setLoopCount(-1)
        self._scroll.valueChanged.connect(self._on_scroll)

    def _font(self, px: int, weight) -> QFont:
        font = QFont(self.font())
        font.setPixelSize(px)
        font.setWeight(weight)
        return font

    def _on_scroll(self, value) -> None:
        self._offset = value * self._overflow
        self.update()

    def enterEvent(self, event) -> None:
        metrics = QFontMetrics(self._font(12, QFont.Weight.Normal))
        self._overflow = metrics.horizontalAdvance(self._sub) - (self.width() - 64)
        if self.isEnabled() and self._overflow > 0:
            # about 45 px per second; each direction takes 35% of the loop
            self._scroll.setDuration(max(2000, int(self._overflow / 45 / 0.35 * 1000)))
            self._scroll.start()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._stop_scroll()
        super().leaveEvent(event)

    def hideEvent(self, event) -> None:
        self._stop_scroll()
        super().hideEvent(event)

    def _stop_scroll(self) -> None:
        self._scroll.stop()
        self._offset = 0.0
        self.update()

    def focusInEvent(self, event) -> None:
        self._key_focus = event.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason)
        super().focusInEvent(event)

    def focusOutEvent(self, event) -> None:
        self._key_focus = False
        super().focusOutEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
            return
        super().keyPressEvent(event)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        strong, muted, _line = _grid_colors()
        accent = QColor(self._accent)
        active = self.isEnabled() and (self.underMouse() or self._key_focus)
        fill, border = _ink(12), _ink(20)
        if active:
            fill, border = QColor(accent), QColor(accent)
            fill.setAlpha(62 if self.isDown() else 38)
            border.setAlpha(150)
        p.setPen(QPen(border, 1))
        p.setBrush(fill)
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)
        if not self.isEnabled():
            p.setOpacity(0.45)
        width = self.width() - 16 - 48
        for text, y, px, weight, color in ((self._name, 10, 14, QFont.Weight.DemiBold, strong),
                                           (self._sub, 32, 12, QFont.Weight.Normal, muted)):
            p.setFont(self._font(px, weight))
            p.setPen(color)
            x, span = 16.0, width
            if y == 32 and self._scroll.state() == QVariantAnimation.State.Running:
                x, span = 16.0 - self._offset, width + self._overflow
            else:
                text = p.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, width)
            p.save()
            p.setClipRect(QRect(16, y, width, 18))
            p.drawText(QRectF(x, y, span, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)
            p.restore()
        if self.isEnabled():
            FluentIcon.DOWNLOAD.render(p, QRectF(self.width() - 32, 22, 16, 16), fill=(accent if active else muted).name())

def _norm_source(text) -> str:
    return re.sub(r'[^a-z0-9]', '', str(text or '').lower())

def _preferred_source_key(download_sources: dict) -> str | None:
    from src.core.config import settings as _s
    preferred = _norm_source(getattr(_s, 'repack_preferred_source', 'ask'))
    if not preferred or preferred == 'ask':
        return None
    for key, data in download_sources.items():
        if data.get('magnet_url') and preferred in _norm_source(f"{key}{data.get('name', '')}"):
            return key
    return None

class SourceSelectDialog(MessageBoxBase):
    def __init__(self, download_sources: dict, parent=None, accent: QColor | None = None):
        super().__init__(parent)
        self._chosen_key: str | None = None
        accent = QColor(accent or themeColor())
        if accent.lightness() < 115:
            accent = QColor.fromHsl(max(0, accent.hslHue()), accent.hslSaturation(), 115)

        self.titleLabel = SubtitleLabel(tr('repacks.choose_download_source'), self)
        self.titleLabel.setWordWrap(True)
        info = CaptionLabel(tr('repacks.pick_mirror_hint'), self)
        info.setWordWrap(True)
        info.setStyleSheet(f'color: {_muted_text_color()};')
        heading = QVBoxLayout()
        heading.setSpacing(2)
        heading.addWidget(self.titleLabel)
        heading.addWidget(info)

        self.viewLayout.setContentsMargins(20, 18, 20, 20)
        self.viewLayout.setSpacing(8)
        self.viewLayout.addLayout(heading)
        self.viewLayout.addSpacing(8)
        for key, data in download_sources.items():
            row = _SourceRow(data.get('name', key), data.get('magnet_url'), accent, self)
            row.clicked.connect(lambda _=False, k=key: self._on_source_clicked(k))
            self.viewLayout.addWidget(row)

        cancel = PushButton(tr('repacks.cancel'), self)
        cancel.setFixedHeight(36)
        cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        def grad(top, bottom):
            return f'qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {top.name()}, stop:1 {bottom.name()})'

        luminance = 0.299 * accent.red() + 0.587 * accent.green() + 0.114 * accent.blue()
        text_color = '#1a1a1a' if luminance > 150 else '#ffffff'
        cancel.setStyleSheet(
            f'PushButton {{ background: {grad(accent.lighter(106), accent.darker(104))}; color: {text_color}; border: none; border-radius: 5px; font-weight: 600; }}'
            f'PushButton:hover, PushButton:focus {{ background: {grad(accent.lighter(118), accent.lighter(106))}; color: {text_color}; }}'
            f'PushButton:pressed {{ background: {grad(accent.darker(108), accent.darker(116))}; color: {text_color}; }}')
        cancel.clicked.connect(self.reject)
        self.viewLayout.addSpacing(8)
        self.viewLayout.addWidget(cancel)

        self.buttonGroup.hide()
        self.widget.setFixedWidth(440)

    def _on_source_clicked(self, key: str) -> None:
        self._chosen_key = key
        self.accept()

    def chosen_source_key(self) -> str | None:
        return self._chosen_key

def external_torrent_client_enabled() -> bool:
    from src.core.config import settings as _s
    return bool(getattr(_s, 'external_torrent_client', False))

def send_to_external_torrent_client(source: str, parent=None) -> bool:
    if not external_torrent_client_enabled():
        return False
    url = QUrl(source) if source.startswith('magnet:') else QUrl.fromLocalFile(source)
    ok = QDesktopServices.openUrl(url)
    if ok:
        InfoBar.success(title=tr('settings.sent_to_external_client_title'), content=tr('settings.sent_to_external_client_content'), orient=Qt.Orientation.Horizontal, isClosable=True, position=InfoBarPosition.TOP_RIGHT, duration=3000, parent=parent)
    else:
        InfoBar.error(title=tr('settings.external_client_failed_title'), content=tr('settings.external_client_failed_content'), orient=Qt.Orientation.Horizontal, isClosable=True, position=InfoBarPosition.TOP_RIGHT, duration=4000, parent=parent)
    return True

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QFrame, QStyledItemDelegate
from qfluentwidgets import TransparentPushButton

_ROLE_KIND = Qt.ItemDataRole.UserRole + 1
_ROLE_TINT = Qt.ItemDataRole.UserRole + 2
_ROLE_NOTE = Qt.ItemDataRole.UserRole + 3
_ROW_H = 28


def _qc(value, fallback: str) -> QColor:
    c = QColor(str(value)) if value else QColor()
    return c if c.isValid() else QColor(fallback)


def _check_state(index) -> Qt.CheckState:
    try:
        return Qt.CheckState(index.siblingAtColumn(0).data(Qt.ItemDataRole.CheckStateRole))
    except (TypeError, ValueError):
        return Qt.CheckState.Unchecked


class _FileTree(TreeWidget):
    resized = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.hover = None
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)

    def _set_hover(self, item) -> None:
        if item is not self.hover:
            self.hover = item
            self.viewport().update()

    def mouseMoveEvent(self, event) -> None:
        self._set_hover(self.itemAt(event.position().toPoint()))
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        self._set_hover(None)
        super().leaveEvent(event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.resized.emit()


class _SpaceBar(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(3)
        self._ratio, self._short = 0.0, False

    def set_state(self, ratio: float, short: bool) -> None:
        self._ratio, self._short = max(0.0, min(1.0, ratio)), short
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setPen(Qt.PenStyle.NoPen)
        r = QRectF(self.rect())
        p.setBrush(QColor(255, 255, 255, 24) if isDarkTheme() else QColor(0, 0, 0, 20))
        p.drawRoundedRect(r, 1.5, 1.5)
        if self._ratio > 0:
            p.setBrush(_qc(palette().get('state_error'), '#d13438') if self._short else themeColor())
            p.drawRoundedRect(QRectF(0, 0, max(3.0, r.width() * self._ratio), r.height()), 1.5, 1.5)


class _FileRowDelegate(QStyledItemDelegate):
    _LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
    _RIGHT = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter

    def __init__(self, tree: _FileTree):
        super().__init__(tree)
        self._tree = tree

    def sizeHint(self, option, index) -> QSize:
        return QSize(option.rect.width(), _ROW_H)

    @staticmethod
    def _box(rect, cat: bool) -> QRectF:
        return QRectF(rect.left() + (22 if cat else 30), rect.center().y() - 7, 14, 14)

    def paint(self, p, option, index) -> None:
        tree, rect, col = self._tree, option.rect, index.column()
        cat = index.data(_ROLE_KIND) == 'cat'
        dark = isDarkTheme()
        text = _qc(palette().get('primary_text'), '#ffffff' if dark else '#1a1a1a')
        muted = _qc(_muted_text_color(), '#9a9a9a' if dark else '#666666')
        accent = QColor(themeColor())
        state = _check_state(index)
        value = str(index.data(Qt.ItemDataRole.DisplayRole) or '')
        font = QFont(option.font)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setClipRect(rect)
        if tree.hover is not None and tree.itemFromIndex(index.siblingAtColumn(0)) is tree.hover:
            p.fillRect(rect, QColor(255, 255, 255, 12) if dark else QColor(0, 0, 0, 9))
        if col == 0:
            box = self._box(rect, cat)
            self._draw_box(p, box, state, accent, muted)
            tx, right = int(box.right()) + 8, rect.right() - 14
            if cat:
                cx, cy = rect.left() + 10, rect.center().y()
                pts = ((-3, -1.5), (0, 1.5), (3, -1.5)) if tree.isExpanded(index) else ((-1.5, -3), (1.5, 0), (-1.5, 3))
                path = QPainterPath()
                path.moveTo(cx + pts[0][0], cy + pts[0][1])
                for dx, dy in pts[1:]:
                    path.lineTo(cx + dx, cy + dy)
                pen = QPen(muted, 1.4)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                p.setPen(pen)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPath(path)
                note = str(index.data(_ROLE_NOTE) or '')
                nw = QFontMetrics(font).horizontalAdvance(note)
                p.setPen(muted)
                p.drawText(QRectF(right - nw, rect.top(), nw, rect.height()), int(self._RIGHT), note)
                right -= nw + 12
                font.setBold(True)
            p.setFont(font)
            p.setPen(text)
            avail = max(int(right - tx), 10)
            p.drawText(QRectF(tx, rect.top(), avail, rect.height()), int(self._LEFT),
                       QFontMetrics(font).elidedText(value, Qt.TextElideMode.ElideRight, avail))
        else:
            font.setPointSizeF(max(font.pointSizeF() - 0.5, 7.5))
            p.setFont(font)
            p.setPen(_qc(index.data(_ROLE_TINT), muted.name()) if col == 1 else muted)
            align = self._LEFT if col == 1 else self._RIGHT
            avail = max(rect.width() - (24 if col == 2 else 20), 10)
            p.drawText(QRectF(rect.left() + 10, rect.top(), avail, rect.height()), int(align),
                       QFontMetrics(font).elidedText(value, Qt.TextElideMode.ElideRight, int(avail)))
        p.restore()

    @staticmethod
    def _draw_box(p, box: QRectF, state, accent: QColor, muted: QColor) -> None:
        if state == Qt.CheckState.Unchecked:
            p.setPen(QPen(muted, 1.2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(box.adjusted(0.6, 0.6, -0.6, -0.6), 3, 3)
            return
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(accent)
        p.drawRoundedRect(box, 3, 3)
        mark = QPen(QColor('#ffffff'), 1.7)
        mark.setCapStyle(Qt.PenCapStyle.RoundCap)
        mark.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(mark)
        c, path = box.center(), QPainterPath()
        if state == Qt.CheckState.Checked:
            path.moveTo(c.x() - 3.4, c.y() + 0.2)
            path.lineTo(c.x() - 1.0, c.y() + 2.6)
            path.lineTo(c.x() + 3.6, c.y() - 2.6)
        else:
            path.moveTo(c.x() - 3.2, c.y())
            path.lineTo(c.x() + 3.2, c.y())
        p.drawPath(path)

    def editorEvent(self, event, model, option, index) -> bool:
        etype = event.type()
        if etype == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
            if index.data(_ROLE_KIND) == 'cat' and not self._box(option.rect, True).adjusted(-6, -6, 6, 6).contains(event.position()):
                self._tree.setExpanded(index, not self._tree.isExpanded(index))
                return True
        elif not (etype == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Select)):
            return False
        item = self._tree.itemFromIndex(index.siblingAtColumn(0))
        if item is None or not item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
            return False
        item.setCheckState(0, Qt.CheckState.Unchecked if item.checkState(0) == Qt.CheckState.Checked else Qt.CheckState.Checked)
        return True


def _tr_or(key: str, default: str) -> str:
    text = tr(key)
    return default if not text or text == key else text


def _list_text(group_id: str, label: str, entries) -> tuple:
    return (_tr_or(f'repacks.group_{group_id}', label),
            {k: _tr_or('repacks.list_item.' + re.sub(r'\W+', '_', str(k)), n) for k, n in entries})


class SelectiveDownloadDialog(MessageBoxBase):
    _ORDERED_CATEGORIES = ('Required', 'Bonus Content')

    def __init__(self, entries: list[SelectiveDownloadEntry], parent=None, subtitle: str | None=None,
                 context: str = 'other', space=None, start_dir: str = ''):
        super().__init__(parent)
        self._entries, self._space, self._start_dir = entries, space, start_dir
        self._rows: list[tuple[SelectiveDownloadEntry, QTreeWidgetItem]] = []
        self._cats: list[QTreeWidgetItem] = []
        self._busy = self._user_sized = self._fitting = False
        pal, dark = palette(), isDarkTheme()
        muted = _muted_text_color()
        lay = self.viewLayout
        lay.setSpacing(8)
        self.titleLabel = StrongBodyLabel(tr('repacks.choose_files_to_download'), self)
        lay.addWidget(self.titleLabel)
        safety = assess_source_files([e.patterns[0] if e.patterns else e.label for e in entries], context=context)
        hint = ' · '.join(filter(None, (subtitle, tr('repacks.required_files_hint'))))
        if safety.level != 'ok':
            hint = f"{hint}\n{safety.summary}. {tr('repacks.file_type_review')}"
        info = CaptionLabel(hint, self)
        info.setWordWrap(True)
        info.setStyleSheet(f'color: {muted};')
        if safety.level != 'ok':
            info.setToolTip(safety.details)
        lay.addWidget(info)
        bar = QHBoxLayout()
        bar.setSpacing(4)
        self._search = SearchLineEdit(self)
        self._search.setPlaceholderText(tr('repacks.search_files'))
        self._search.setClearButtonEnabled(True)
        self._search.setFixedSize(160, 30)
        self._search.textChanged.connect(self._filter)
        bar.addWidget(self._search)
        all_btn = self._all_btn = TransparentPushButton(tr('repacks.select_all'), self)
        all_btn.setFixedHeight(30)
        all_btn.clicked.connect(lambda: self._set_all(Qt.CheckState.Unchecked if self._all_checked() else Qt.CheckState.Checked))
        bar.addWidget(all_btn)
        self._loc_edit = LineEdit(self)
        self._loc_edit.setPlaceholderText(_tr_or('repacks.location_placeholder', 'Empty = default download location'))
        self._loc_edit.setClearButtonEnabled(True)
        self._loc_edit.setFixedHeight(30)
        self._loc_edit.textChanged.connect(self._update_total)
        bar.addWidget(self._loc_edit, 1)
        self._loc_btn = TransparentToolButton(FluentIcon.FOLDER, self)
        self._loc_btn.setFixedSize(30, 30)
        self._loc_btn.setToolTip(_tr_or('repacks.change_location', 'Change location'))
        self._loc_btn.clicked.connect(self._browse)
        bar.addWidget(self._loc_btn)
        lay.addLayout(bar)
        tree = self._tree = _FileTree(self)
        tree.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        tree.setColumnCount(3)
        tree.setHeaderLabels([tr('files.col_name'), tr('repacks.file_type'), tr('repacks.size')])
        tree.headerItem().setTextAlignment(2, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        tree.setRootIsDecorated(False)
        tree.setIndentation(0)
        tree.setUniformRowHeights(True)
        tree.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        tree.setExpandsOnDoubleClick(False)
        tree.setBorderVisible(False)
        tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        tree.viewport().setAutoFillBackground(False)
        tree.setMinimumHeight(300)
        tree.setItemDelegate(_FileRowDelegate(tree))
        head = tree.header()
        head.setStretchLastSection(True)
        head.setSectionsMovable(False)
        head.setHighlightSections(False)
        head.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        head.setMinimumSectionSize(56)
        head.setFixedHeight(26)
        head.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        line = 'rgba(255,255,255,0.10)' if dark else 'rgba(0,0,0,0.10)'
        head.setStyleSheet(
            f"QHeaderView{{background:transparent;border:none;border-bottom:1px solid {line};}}"
            f"QHeaderView::section{{background:transparent;color:{muted};border:none;border-right:1px solid {line};padding:0 10px;font-size:11px;}}"
            f"QHeaderView::section:last{{border-right:none;}}"
            f"QHeaderView::section:hover{{color:{pal.get('primary_text') or muted};}}")
        head.resizeSection(1, 64)
        head.sectionResized.connect(self._section)
        tree.resized.connect(self._fit)
        box = QFrame(self)
        box.setObjectName('fileBox')
        box.setStyleSheet(f"#fileBox{{background:{'rgba(0,0,0,0.28)' if dark else 'rgba(0,0,0,0.045)'};border-radius:8px;}}")
        box_lay = QVBoxLayout(box)
        box_lay.setContentsMargins(4, 2, 4, 4)
        box_lay.addWidget(tree)
        lay.addWidget(box, 1)
        highlighted = {n.lower() for n in safety.highlighted}
        by_cat: dict[str, list[SelectiveDownloadEntry]] = {}
        for e in entries:
            by_cat.setdefault(e.category, []).append(e)
        names = {'Required': tr('repacks.required'), 'Bonus Content': tr('repacks.bonus_content')}
        user_check = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable
        for cat in (*self._ORDERED_CATEGORIES, *(c for c in by_cat if c not in self._ORDERED_CATEGORIES)):
            group = by_cat.get(cat)
            if not group:
                continue
            top = QTreeWidgetItem([names.get(cat, cat), '', ''])
            top.setFlags(user_check)
            top.setData(0, _ROLE_KIND, 'cat')
            top.setData(0, _ROLE_NOTE, f"{len(group)} · {_human_size(sum(e.size_bytes for e in group))}")
            tree.addTopLevelItem(top)
            tree.setFirstColumnSpanned(tree.indexOfTopLevelItem(top), tree.rootIndex(), True)
            for e in group:
                path = e.patterns[0] if e.patterns else e.label
                finfo = classify_file(path)
                child = QTreeWidgetItem([e.label, finfo.label, e.size_hint])
                child.setFlags(user_check)
                for c in range(3):
                    child.setData(c, _ROLE_KIND, 'file')
                child.setToolTip(0, path)
                child.setToolTip(1, finfo.reason)
                if os.path.basename(path.replace('\\', '/')).lower() in highlighted:
                    child.setData(1, _ROLE_TINT, pal['state_error'] if finfo.risk == 'dangerous' else pal['state_verifying'])
                child.setCheckState(0, Qt.CheckState.Checked)
                top.addChild(child)
                self._rows.append((e, child))
            top.setCheckState(0, Qt.CheckState.Checked)
            top.setExpanded(True)
            self._cats.append(top)
        tree.itemChanged.connect(self._changed)
        foot = QHBoxLayout()
        foot.setSpacing(12)
        self._total_lbl = BodyLabel('', self)
        self._total_lbl.setStyleSheet('font-weight:600;')
        self._count_lbl = CaptionLabel('', self)
        self._space_lbl = CaptionLabel('', self)
        self._count_lbl.setStyleSheet(f'color: {muted};')
        foot.addWidget(self._total_lbl)
        foot.addStretch(1)
        foot.addWidget(self._count_lbl)
        foot.addWidget(self._space_lbl)
        lay.addLayout(foot)
        self._bar = _SpaceBar(self)
        lay.addWidget(self._bar)
        self._update_total()
        self.yesButton.setText(tr('repacks.ok'))
        self.cancelButton.setText(tr('repacks.cancel'))
        self.yesButton.setFixedHeight(32)
        self.cancelButton.setFixedHeight(32)
        self.buttonGroup.setMinimumHeight(56)
        self.buttonLayout.setContentsMargins(24, 12, 24, 12)
        self.widget.setMinimumWidth(780)
        self.widget.setMaximumWidth(940)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        _after_paint(self._fit)

    def _browse(self) -> None:
        path = QFileDialog.getExistingDirectory(self, _tr_or('repacks.change_location', 'Change location'), self._loc_edit.text().strip() or self._start_dir)
        if path:
            self._loc_edit.setText(os.path.normpath(path))

    def selected_folder(self) -> str | None:
        return os.path.normpath(self._loc_edit.text().strip()) if self._loc_edit.text().strip() else None

    def _section(self, logical: int, *_args) -> None:
        if not self._fitting and logical < 2:
            self._user_sized = True
            self._clamp(logical)

    def _clamp(self, logical: int) -> None:
        head, vw = self._tree.header(), self._tree.viewport().width()
        if vw <= 0:
            return
        sizes, mins = [head.sectionSize(0), head.sectionSize(1)], (120, 56)
        over = sum(sizes) - (vw - 64)
        if over <= 0:
            return
        for i in (logical if logical < 2 else 1, 1 - logical if logical < 2 else 0):
            cut = min(over, sizes[i] - mins[i])
            sizes[i] -= max(cut, 0)
            over -= max(cut, 0)
        self._fitting = True
        head.resizeSection(0, sizes[0])
        head.resizeSection(1, sizes[1])
        self._fitting = False

    def _fit(self) -> None:
        head, vw = self._tree.header(), self._tree.viewport().width()
        if vw <= 0:
            return
        if self._user_sized:
            self._clamp(0)
            return
        self._fitting = True
        head.resizeSection(0, max(120, vw - head.sectionSize(1) - 90))
        self._fitting = False

    def _sync(self, cat: QTreeWidgetItem) -> None:
        n = sum(cat.child(i).checkState(0) == Qt.CheckState.Checked for i in range(cat.childCount()))
        cat.setCheckState(0, Qt.CheckState.Unchecked if not n else Qt.CheckState.Checked if n == cat.childCount() else Qt.CheckState.PartiallyChecked)

    def _changed(self, item: QTreeWidgetItem, column: int) -> None:
        if self._busy or column != 0:
            return
        self._busy = True
        try:
            if item.parent() is None:
                if item.checkState(0) != Qt.CheckState.PartiallyChecked:
                    for i in range(item.childCount()):
                        if not item.child(i).isHidden():
                            item.child(i).setCheckState(0, item.checkState(0))
                self._sync(item)
            else:
                self._sync(item.parent())
        finally:
            self._busy = False
        self._update_total()

    def _set_all(self, state: Qt.CheckState) -> None:
        self._busy = True
        try:
            for _e, item in self._rows:
                if not item.isHidden():
                    item.setCheckState(0, state)
            for cat in self._cats:
                self._sync(cat)
        finally:
            self._busy = False
        self._update_total()

    def _all_checked(self) -> bool:
        return all(item.checkState(0) == Qt.CheckState.Checked for _e, item in self._rows if not item.isHidden())

    def _filter(self, text: str) -> None:
        q = text.strip().lower()
        for cat in self._cats:
            shown = 0
            for i in range(cat.childCount()):
                child = cat.child(i)
                hit = not q or _tm_contains(q, child.text(0))
                child.setHidden(not hit)
                shown += hit
            cat.setHidden(not shown)
        self._update_total()

    def _update_total(self, *_args) -> None:
        picked = [e for e, item in self._rows if item.checkState(0) == Qt.CheckState.Checked]
        size = sum(e.size_bytes for e in picked)
        self._total_lbl.setText(tr('repacks.total_download_size', size=_human_size(size)))
        self._count_lbl.setText(tr('repacks.files_selected', count=len(picked), total=len(self._rows)))
        try:
            free = self._space(self.selected_folder()) if self._space else None
        except OSError:
            free = None
        short = free is not None and size > free
        self._bar.setVisible(free is not None)
        self._space_lbl.setVisible(free is not None)
        if free is not None:
            self._bar.set_state(size / free if free else float(size > 0), short)
            text = tr('repacks.not_enough_space', need=_human_size(size), size=_human_size(free)) if short else tr('repacks.free_space', size=_human_size(free))
            self._space_lbl.setText(text)
            self._space_lbl.setStyleSheet(f"color: {palette()['state_error'] if short else _muted_text_color()};")
        self.yesButton.setEnabled(bool(picked) and not short)
        self._all_btn.setText(_tr_or('repacks.select_none', 'Select none') if self._all_checked() else tr('repacks.select_all'))

    def selected_indices(self) -> list[int]:
        return sorted({e.file_index for e, item in self._rows if e.file_index and item.checkState(0) == Qt.CheckState.Checked})

    def selected_labels(self) -> set[str]:
        return {e.label for e, item in self._rows if item.checkState(0) == Qt.CheckState.Checked}


def _guarded(method):
    n_params = method.__code__.co_argcount - 1

    @wraps(method)
    def wrapper(self, *args, **kwargs):
        try:
            return method(self, *args[:n_params], **kwargs)
        except Exception as exc:
            logger.exception('Download step %s failed', method.__name__)
            self._recover_from_error(exc)
    return wrapper

class _FileListFetchThread(QThread):
    finished_ok = Signal(list)
    finished_err = Signal(str)

    def __init__(self, manager: DownloadManager, source: str, parent=None, category: str='repacks'):
        super().__init__(parent)
        self._manager = manager
        self._source = source
        self._category = category

    def run(self) -> None:
        try:
            files = self._manager.fetch_file_list(self._source, category=self._category)
        except Exception as exc:
            self.finished_err.emit(str(exc))
            return
        self.finished_ok.emit(files)

class _DdlResolveThread(QThread):
    finished_ok = Signal(list)
    finished_err = Signal(str)

    def __init__(self, link: dict, parent=None):
        super().__init__(parent)
        self._link = link

    def run(self) -> None:
        try:
            from src.core.repacks.sources.gamebounty import resolve_download
            parts = self._link.get('parts') or [self._link]
            resolved = []
            for part in parts:
                url = part.get('url') or ''
                info = resolve_download(url)
                name = info.get('name') or part.get('name') or ''
                resolved.append({'url': info['url'], 'name': name, 'source': url})
        except Exception as exc:
            self.finished_err.emit(str(exc))
            return
        self.finished_ok.emit(resolved)


class _DdlExtractThread(QThread):
    finished_ok = Signal(list)
    finished_err = Signal(str)

    _PART_RAR = re.compile(r'^(.*)\.part(\d+)\.rar$', re.I)
    _SPLIT_VOLUME = re.compile(r'^(.*)\.(7z|zip)\.(\d{3})$', re.I)
    _OLD_RAR_VOLUME = re.compile(r'\.r\d{2}$', re.I)

    def __init__(self, paths: list[str], dest: str, parent=None):
        super().__init__(parent)
        self._paths = paths
        self._dest = dest

    def _first_parts(self) -> list[str]:
        rar_groups: dict[str, tuple[int, str]] = {}
        split_groups: dict[str, tuple[int, str]] = {}
        singles: list[str] = []
        for path in self._paths:
            name = os.path.basename(path)
            if self._OLD_RAR_VOLUME.search(name):
                continue
            match = self._PART_RAR.match(name)
            if match:
                key = os.path.join(os.path.dirname(path), match.group(1).casefold())
                number = int(match.group(2))
                if key not in rar_groups or number < rar_groups[key][0]:
                    rar_groups[key] = (number, path)
                continue
            match = self._SPLIT_VOLUME.match(name)
            if match:
                key = os.path.join(os.path.dirname(path), (match.group(1) + '.' + match.group(2)).casefold())
                number = int(match.group(3))
                if key not in split_groups or number < split_groups[key][0]:
                    split_groups[key] = (number, path)
                continue
            suffix = os.path.splitext(name)[1].lower()
            if suffix in ('.rar', '.zip', '.7z', '.tar', '.gz'):
                singles.append(path)
        return [p for _n, p in rar_groups.values()] + [p for _n, p in split_groups.values()] + singles

    def run(self) -> None:
        try:
            from src.core.debrid.archive import extract_archive
            os.makedirs(self._dest, exist_ok=True)
            extracted: list[str] = []
            first_parts = self._first_parts()
            for path in first_parts:
                extracted.extend(extract_archive(path, self._dest))
        except Exception as exc:
            self.finished_err.emit(str(exc))
            return
        self.finished_ok.emit(extracted)


class _SetupExeFetchThread(QThread):
    finished_ok = Signal(str, object)
    finished_err = Signal(str)
    progress = Signal(int, int)

    def __init__(self, manager: DownloadManager, source: str, parent=None, category: str='repacks'):
        super().__init__(parent)
        self._manager = manager
        self._source = source
        self.source = source
        self._category = category
        self._cancelled = threading.Event()

    def cancel(self) -> None:
        self._cancelled.set()

    def run(self) -> None:
        try:
            path = self._manager.fetch_setup_exe(self._source, category=self._category, should_cancel=self._cancelled.is_set, progress_cb=lambda done, total: self.progress.emit(done, total))
        except Exception as exc:
            self.finished_err.emit(str(exc))
            return
        inspected = {}
        if path and not self._cancelled.is_set():
            try:
                inspected = inspect_inno_setup(path)
            except Exception:
                logger.exception('Could not inspect Inno Setup options for %s', path)
        self.finished_ok.emit(path or '', inspected)

class _LockedStyleButton(PrimaryPushButton):
    _locked_qss: str | None = None

    def lock_style(self, qss: str) -> None:
        self._locked_qss = qss
        super().setStyleSheet(qss)

    def setStyleSheet(self, style: str) -> None:
        super().setStyleSheet(self._locked_qss if self._locked_qss is not None else style)


class _KindLabel(CaptionLabel):
    """Direct/Torrent shown as a two options split by a line."""
    ink = QColor('#ffffff')

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        line = QColor(self.ink)
        line.setAlpha(130)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(line)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if '\n' in self.text():
            p.drawLine(QPointF(r.left(), r.center().y()), QPointF(r.right(), r.center().y()))
        p.end()


class DownloadActionWidget(AccentColorMixin, QWidget):
    download_started = Signal()
    accent_changed = Signal(QColor)

    def __init__(self, manager: DownloadManager, source_key: str | None=None, parent=None):
        super().__init__(parent)
        self._manager = manager
        self._source_key = source_key
        self._details: RepackDetails | None = None
        self._item_id: str | None = None
        self._filelist_thread: _FileListFetchThread | None = None
        self._orphaned_filelist_threads: list[_FileListFetchThread] = []
        self._setup_thread: _SetupExeFetchThread | None = None
        self._pending_queue_args: tuple | None = None
        self._setup_cache: dict[str, str | None] = {}
        self._setup_inspected: dict[str, dict] = {}
        self._setup_retry_counts: dict[str, int] = {}
        self._queued_download_sources: set = set()
        self._ddl_parts: dict | None = None
        self._ddl_resolve_thread: _DdlResolveThread | None = None
        self._ddl_extract_thread: _DdlExtractThread | None = None
        self._ddl_threads: list[QThread] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        button_row = QHBoxLayout()
        button_row.setContentsMargins(0, 0, 0, 0)
        button_row.setSpacing(8)
        self._button = _LockedStyleButton(tr('repacks.download'))
        self._button.setFixedHeight(40)
        self._button.clicked.connect(self._on_click)
        self._button.installEventFilter(self)
        button_row.addWidget(self._button, 1)
        self._kind_lbl = _KindLabel('', self._button)
        self._kind_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._kind_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._kind_lbl.setVisible(False)
        layout.addLayout(button_row)
        self._manager.item_updated.connect(self._on_item_updated)
        self._manager.item_removed.connect(self._on_item_removed)
        self._manager.download_completed.connect(self._on_ddl_part_done)
        self._manager.download_failed.connect(self._on_ddl_part_failed)
        self._current_accent_color: QColor | None = None
        self._button_text_color = '#ffffff'

    def eventFilter(self, obj, event) -> bool:
        if obj is self._button and event.type() in (QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.EnabledChange):
            self._kind_lbl.setVisible(obj.isEnabled() and bool(self._kind_lbl.text()))
            self._place_kind_badge()
        return super().eventFilter(obj, event)

    def set_details(self, details: RepackDetails) -> None:
        self._details = details
        self._item_id = None
        self._pending_queue_args = None
        self._queued_download_sources = set()
        self._setup_retry_counts = {}
        self._cancel_setup_thread()
        self._button.setText(tr('repacks.download'))
        self._button.setEnabled(True)
        self._setup_cache = {}
        self._setup_inspected = {}
        self._update_download_kinds()

    def _update_download_kinds(self) -> None:
        if self._source_key not in ('gamebounty', 'gogsquid') or self._details is None:
            self._kind_lbl.setText('')
            self._kind_lbl.setVisible(False)
            self._reapply_accent_color()
            return
        extra = self._details.extra or {}
        direct = bool(extra.get('download_links'))
        torrent = bool(extra.get('magnet_url') or extra.get('torrent_url'))
        sources = extra.get('download_sources') or {}
        if isinstance(sources, dict) and any(isinstance(v, dict) and v.get('magnet_url') for v in sources.values()):
            torrent = True
        kinds = []
        if direct:
            kinds.append(tr('download.kind_direct'))
        if torrent:
            kinds.append(tr('download.kind_torrent'))
        text = '\n'.join(kinds)  # stacked: never wider than one word
        self._kind_lbl.setText(text)
        self._kind_lbl.setVisible(bool(text))
        self._reapply_accent_color()

    def _style_kind_badge(self) -> None:
        # the separator is painted by _KindLabel; no fill, so the button keeps its colour
        ink = QColor(self._button_text_color)
        self._kind_lbl.ink = ink
        self._kind_lbl.setStyleSheet(
            f'color: {ink.name()}; background: transparent; border: none;'
            ' padding: 1px 6px; font-size: 10px; font-weight: 700;')

    def _place_kind_badge(self) -> None:
        if self._kind_lbl.isHidden():
            return
        self._style_kind_badge()
        self._kind_lbl.adjustSize()
        x = self._button.width() - self._kind_lbl.width() - 8
        y = (self._button.height() - self._kind_lbl.height()) // 2
        self._kind_lbl.move(max(4, x), max(0, y))
        self._kind_lbl.raise_()

    def _recover_from_error(self, exc: BaseException) -> None:
        self._pending_queue_args = None
        if self._item_id is None:
            self._button.setText(tr('repacks.download'))
            self._button.setEnabled(True)
        try:
            title = tr('repacks.download_failed')
            if not title or title == 'repacks.download_failed':
                title = 'Download failed'
            InfoBar.error(title=title, content=str(exc) or exc.__class__.__name__, orient=Qt.Orientation.Horizontal, isClosable=True, position=InfoBarPosition.TOP_RIGHT, duration=6000, parent=self.window())
        except Exception:
            logger.exception('Could not show download error')

    def _cancel_setup_thread(self, only_source: str | None=None) -> None:
        thread = self._setup_thread
        if thread is None or (only_source is not None and thread.source != only_source):
            return
        self._setup_thread = None
        for sig in (thread.finished_ok, thread.finished_err, thread.finished, thread.progress):
            try:
                sig.disconnect()
            except (TypeError, RuntimeError):
                pass
        try:
            if thread.isRunning():
                thread.cancel()
                self._orphaned_filelist_threads.append(thread)
                thread.finished.connect(lambda t=thread: self._cleanup_orphaned_thread(t))
            else:
                thread.deleteLater()
        except RuntimeError:
            pass

    def _prefetch_setup_exe(self, source: str) -> None:
        if self._source_key != 'fitgirl' or self._details is None:
            return
        if not _auto_install_enabled():
            logger.info('setup.exe prefetch skipped for %r: auto install is disabled', getattr(self._details, 'title', ''))
            return
        logger.info('setup.exe prefetch starting for %r', getattr(self._details, 'title', ''))
        self._start_setup_exe_prefetch(source, silent=True)

    def _reapply_accent_color(self) -> None:
        color = self._current_accent_color
        if color is None:
            color = self._default_button_color()
        if color.lightness() < 115:
            color = QColor.fromHsl(max(0, color.hslHue()), color.hslSaturation(), 115)
        luminance = 0.299 * color.red() + 0.587 * color.green() + 0.114 * color.blue()
        text_color = '#1a1a1a' if luminance > 150 else '#ffffff'
        def rgb(col):
            return f'rgb({col.red()}, {col.green()}, {col.blue()})'

        def grad(top, bottom):
            return f'qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {rgb(top)}, stop:1 {rgb(bottom)})'

        base = grad(color.lighter(106), color.darker(104))
        hover = grad(color.lighter(118), color.lighter(106))
        pressed = grad(color.darker(108), color.darker(116))
        font = QFont(self._button.font())
        font.setPointSizeF(11)
        font.setWeight(QFont.Weight.DemiBold)
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.3)
        font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias | QFont.StyleStrategy.PreferQuality)
        font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        self._button.setFont(font)
        self._button_text_color = text_color
        self.accent_changed.emit(QColor(color))
        pad_right = 12
        if not self._kind_lbl.isHidden():
            self._style_kind_badge()  # style first so the measured width is the real one
            pad_right = max(12, self._kind_lbl.sizeHint().width() + 16)
        self._button.lock_style(
            f'PrimaryPushButton {{ background: {base}; color: {text_color}; border: none; border-radius: 5px; padding: 0 {pad_right}px 0 12px; }} '
            f'PrimaryPushButton:hover {{ background: {hover}; color: {text_color}; }} '
            f'PrimaryPushButton:pressed {{ background: {pressed}; color: {text_color}; }} '
            f'PrimaryPushButton:disabled {{ background: {_surface_tint_color(9)}; color: {_muted_text_color()}; }}')
        self._place_kind_badge()

    def _on_links_loaded(self, details) -> None:
        self._links_loading = False
        if self._details is None or not _qt_is_valid(self):
            return
        for key in ('magnet_url', 'torrent_url', 'download_sources', 'download_links'):
            if key in details.extra:
                self._details.extra[key] = details.extra[key]
        self._details.extra.pop('links_pending', None)
        self._update_download_kinds()
        self._on_click()

    def _on_links_failed(self, message=None) -> None:
        self._links_loading = False
        logger.error('Download link fetch failed: %s', message)

    @_guarded
    def _on_click(self) -> None:
        if self._details is None or self._item_id is not None or self._ddl_parts is not None:
            return
        if any(thread.isRunning() for thread in self._ddl_threads):
            return
        if self._details.extra.get('links_pending'):
            if not getattr(self, '_links_loading', False):
                self._links_loading = True
                entry = RepackEntry(source=self._details.source, title=self._details.title, url=self._details.url, extra={'want_links': True})
                fetch_details_async(self._details.source, entry, on_done=self._on_links_loaded, on_error=self._on_links_failed,
                                    use_cache=False, owner=self)
            return
        download_sources = self._details.extra.get('download_sources') or {}
        if download_sources:
            key = _preferred_source_key(download_sources)
            if key is None:
                dialog = SourceSelectDialog(download_sources, parent=self.window(),
                                            accent=self._current_accent_color or self._default_button_color())
                if dialog.exec() != QDialog.DialogCode.Accepted:
                    return
                key = dialog.chosen_source_key()
                if key is None:
                    return
            chosen = download_sources.get(key) or {}
            magnet_url = chosen.get('magnet_url')
            if not magnet_url:
                self._button.setText(tr('repacks.no_magnet_found_short'))
                self._button.setEnabled(False)
                return
            self.download_started.emit()
            if send_to_external_torrent_client(magnet_url, parent=self.window()):
                return
            self._start_selective_download(magnet_url)
            return
        magnet_url = self._details.extra.get('magnet_url')
        torrent_url = self._details.extra.get('torrent_url')
        source = magnet_url or torrent_url
        download_links = self._details.extra.get('download_links') or []
        if self._source_key == 'gogsquid' and source and download_links:
            menu = _mica_menu(self)
            torrent_action = QAction(tr('download.kind_torrent'), menu)
            torrent_action.triggered.connect(lambda checked=False, s=source: self._start_torrent(s))
            menu.addAction(torrent_action)
            for link in download_links:
                if not link.get('url'):
                    continue
                label = link.get('label') or link.get('host') or tr('download.kind_direct')
                direct_action = QAction(f"{tr('download.kind_direct')} - {label}", menu)
                direct_action.triggered.connect(lambda checked=False, l=link: self._start_ddl_download(l))
                menu.addAction(direct_action)
            menu.exec(self._button.mapToGlobal(self._button.rect().bottomLeft()))
            return
        if not source:
            if download_links:
                self.download_started.emit()
                if len(download_links) == 1:
                    self._start_ddl_download(download_links[0])
                else:
                    self._open_ddl_menu(download_links)
                return
            self._button.setText(tr('repacks.no_link_found'))
            self._button.setEnabled(False)
            return
        self._start_torrent(source)

    def _start_torrent(self, source: str) -> None:
        self.download_started.emit()
        if send_to_external_torrent_client(source, parent=self.window()):
            return
        self._start_selective_download(source)

    def _open_ddl_menu(self, links: list[dict]) -> None:
        menu = _mica_menu(self)
        for link in links:
            if not link.get('url'):
                continue
            label = link.get('label') or link.get('host') or link['url']
            action = QAction(label, menu)
            action.triggered.connect(lambda checked=False, l=link: self._start_ddl_download(l))
            menu.addAction(action)
        menu.exec(self._button.mapToGlobal(self._button.rect().bottomLeft()))

    @_guarded
    def _start_ddl_download(self, link: dict) -> None:
        url = link.get('url')
        if not url or self._details is None:
            return
        if link.get('parts'):
            self._start_group_ddl(link)
            return
        from urllib.parse import urlparse, unquote
        name = unquote(os.path.basename(urlparse(url).path)) or f'{self._details.title}.zip'
        safe_name = re.sub('[\\\\/:*?"<>|]', '_', name)
        self._button.setText(tr('repacks.queuing'))
        self._button.setEnabled(False)
        self._item_id = self._manager.add_http(url, title=self._details.title, file_name=safe_name, source='Kryoto', category='repacks')

    def _start_group_ddl(self, link: dict) -> None:
        if self._ddl_parts is not None:
            return
        if self._ddl_resolve_thread is not None and self._ddl_resolve_thread.isRunning():
            return
        self._button.setText(tr('repacks.loading_file_list'))
        self._button.setEnabled(False)
        thread = _DdlResolveThread(link, self)
        thread.finished_ok.connect(self._on_ddl_resolved)
        thread.finished_err.connect(self._on_ddl_resolve_failed)
        thread.finished.connect(lambda t=thread: self._cleanup_ddl_thread(t))
        self._ddl_resolve_thread = thread
        self._ddl_threads.append(thread)
        thread.start()

    def _cleanup_ddl_thread(self, thread: QThread) -> None:
        if thread in self._ddl_threads:
            self._ddl_threads.remove(thread)
        if thread is self._ddl_resolve_thread:
            self._ddl_resolve_thread = None
        if thread is self._ddl_extract_thread:
            self._ddl_extract_thread = None
        thread.deleteLater()

    def _on_ddl_resolve_failed(self, message: str) -> None:
        logger.error('Could not resolve download parts: %s', message)
        self._button.setText(tr('repacks.download'))
        self._button.setEnabled(True)
        self._recover_from_error(RuntimeError(message))

    @_guarded
    def _on_ddl_resolved(self, parts: list[dict]) -> None:
        if not parts or self._details is None:
            self._button.setText(tr('repacks.download'))
            self._button.setEnabled(True)
            return
        title = re.sub('[\\\\/:*?"<>|]', '_', self._details.title or 'Game').strip() or 'Game'
        target = os.path.join(category_dir('repacks'), title)
        source_label = {'gamebounty': 'GameBounty', 'gogsquid': 'GOG Archive'}.get(self._source_key or '', 'GameBounty')
        ids = []
        for part in parts:
            name = part.get('name') or ''
            if not name:
                from urllib.parse import urlparse, unquote
                name = unquote(os.path.basename(urlparse(part['url']).path)) or f'{title}.zip'
            safe_name = re.sub('[\\\\/:*?"<>|]', '_', name)
            ids.append(self._manager.add_http(part['url'], title=self._details.title, file_name=safe_name,
                                              source=source_label, category='repacks', save_dir=target))
        self._ddl_parts = {'ids': ids, 'done': set(), 'title': title, 'dir': target}
        self._button.setText(tr('repacks.queuing'))
        if all((item := self._manager.get(iid)) is not None and item.state == DLState.completed for iid in ids):
            self._begin_ddl_extract()

    def _on_ddl_part_done(self, item_id: str, _name: str) -> None:
        pending = self._ddl_parts
        if pending is None or item_id not in pending['ids']:
            return
        pending['done'].add(item_id)
        if len(pending['done']) < len(pending['ids']):
            self._button.setText(f"{tr('repacks.download')} ({len(pending['done'])}/{len(pending['ids'])})")
            return
        self._begin_ddl_extract()

    def _on_ddl_part_failed(self, item_id: str, message: str) -> None:
        pending = self._ddl_parts
        if pending is None or item_id not in pending['ids']:
            return
        self._ddl_parts = None
        self._recover_from_error(RuntimeError(message))
        self._button.setText(tr('repacks.download'))
        self._button.setEnabled(True)

    @_guarded
    def _begin_ddl_extract(self) -> None:
        pending = self._ddl_parts
        if pending is None:
            return
        paths = []
        for item_id in pending['ids']:
            item = self._manager.get(item_id)
            if item is not None and item.download_path:
                paths.append(item.download_path)
        if not paths:
            self._finish_ddl_group([])
            return
        self._button.setText(tr('repacks.queuing'))
        self._ddl_parts = None
        thread = _DdlExtractThread(paths, pending['dir'], self)
        thread.finished_ok.connect(self._on_ddl_extracted)
        thread.finished_err.connect(self._on_ddl_extract_failed)
        thread.finished.connect(lambda t=thread: self._cleanup_ddl_thread(t))
        self._ddl_extract_thread = thread
        self._ddl_threads.append(thread)
        thread.start()

    def _on_ddl_extracted(self, extracted: list[str]) -> None:
        self._finish_ddl_group(extracted)

    def _on_ddl_extract_failed(self, message: str) -> None:
        logger.error('Could not extract downloaded parts: %s', message)
        self._button.setText(tr('repacks.download'))
        self._button.setEnabled(True)
        self._recover_from_error(RuntimeError(message))

    def _finish_ddl_group(self, extracted: list[str]) -> None:
        self._button.setText(tr('repacks.download'))
        self._button.setEnabled(True)
        try:
            InfoBar.success(
                title=tr('download.state_completed'), content='',
                orient=Qt.Orientation.Horizontal, isClosable=True,
                position=InfoBarPosition.TOP_RIGHT, duration=5000, parent=self.window())
        except Exception:
            logger.exception('Could not show extraction notification')

    _FILELIST_TIMEOUT_MS = 15000
    _INSPECT_WAIT_MS = 15000

    def _nothing_found_text(self) -> str:
        return tr('repacks.dead_link_gog') if self._source_key == 'gog' else tr('repacks.nothing_found')

    def _start_selective_download(self, source: str) -> None:
        if self._filelist_thread is not None and self._filelist_thread.isRunning():
            return
        self._button.setText(tr('repacks.loading_file_list'))
        self._button.setEnabled(False)
        thread = _FileListFetchThread(self._manager, source, None, category='tbhb' if self._source_key == 'tbhb' else 'repacks')
        thread.finished_ok.connect(lambda files: self._on_file_list_ready(source, files))
        thread.finished_err.connect(lambda err: self._on_file_list_failed(source, err))
        thread.finished.connect(self._on_filelist_thread_finished)
        self._filelist_thread = thread
        watchdog = QTimer(self)
        watchdog.setSingleShot(True)
        watchdog.timeout.connect(lambda: self._on_filelist_timeout(source))
        self._filelist_watchdog = watchdog
        watchdog.start(self._FILELIST_TIMEOUT_MS)
        thread.start()

    def _on_filelist_timeout(self, source: str) -> None:
        thread = self._filelist_thread
        if thread is None or not thread.isRunning():
            return
        try:
            thread.finished_ok.disconnect()
        except (TypeError, RuntimeError):
            pass
        try:
            thread.finished_err.disconnect()
        except (TypeError, RuntimeError):
            pass
        try:
            thread.finished.disconnect()
        except (TypeError, RuntimeError):
            pass
        self._orphaned_filelist_threads.append(thread)
        thread.finished.connect(lambda t=thread: self._cleanup_orphaned_thread(t))
        self._filelist_thread = None
        logger.warning('File list fetch timed out for source; giving up')
        self._button.setText(self._nothing_found_text())
        self._button.setEnabled(True)

    def _cleanup_orphaned_thread(self, thread: '_FileListFetchThread') -> None:
        if thread in self._orphaned_filelist_threads:
            self._orphaned_filelist_threads.remove(thread)
        thread.deleteLater()

    def _on_filelist_thread_finished(self) -> None:
        watchdog = getattr(self, '_filelist_watchdog', None)
        if watchdog is not None:
            watchdog.stop()
            self._filelist_watchdog = None
        thread = self._filelist_thread
        self._filelist_thread = None
        if thread is not None:
            thread.deleteLater()

    def _on_file_list_failed(self, source: str, err: str) -> None:
        logger.error('Failed to fetch file list for selective download: %s', err)
        self._cancel_setup_thread()
        self._button.setText(self._nothing_found_text())
        self._button.setEnabled(True)

    @_guarded
    def _on_file_list_ready(self, source: str, torrent_files: list[tuple[str, int]]) -> None:
        self._button.setText(tr('repacks.download'))
        self._button.setEnabled(True)
        if self._source_key == 'fitgirl' and self._details is not None:
            self._prefetch_setup_exe(source)
        if not torrent_files or len(torrent_files) == 1:
            if torrent_files and self._warn_low_space(torrent_files[0][1]):
                self._cancel_setup_thread()
                return
            self._queue_download(source, file_ids=None)
            return
        paths = [p for p, _size in torrent_files]
        sizes = [s for _p, s in torrent_files]
        entries = build_selective_entries_from_torrent(paths, sizes)
        dialog = SelectiveDownloadDialog(entries, parent=self.window(), context='repack', start_dir=category_dir(self._space_target()[0]),
                                         space=lambda folder=None: self._manager.usable_space(*self._space_target(), folder=folder))
        if dialog.exec() != QDialog.DialogCode.Accepted:
            self._cancel_setup_thread()
            return
        self.__dict__.setdefault('_save_dirs', {})[source] = dialog.selected_folder() or ''
        file_ids = dialog.selected_indices()
        if not file_ids:
            logger.warning('Selective download selection produced no file indices; downloading full torrent')
            file_ids = None
        self._queue_download(source, file_ids=file_ids)

    def _space_target(self) -> tuple[str, str]:
        tbhb = self._source_key == 'tbhb'
        return ('tbhb' if tbhb else 'repacks', (getattr(self._details, 'category_name', '') or '') if tbhb else '')

    def _warn_low_space(self, need: int) -> bool:
        free = self._manager.usable_space(*self._space_target())
        if free is None or need <= free:
            return False
        InfoBar.warning(title=tr('repacks.not_enough_space_title'), content=tr('repacks.not_enough_space', need=_human_size(need), size=_human_size(free)), orient=Qt.Orientation.Horizontal, isClosable=True, position=InfoBarPosition.TOP_RIGHT, duration=6000, parent=self.window())
        return True

    def _queue_download(self, source: str, file_ids: list[int] | None) -> None:
        if self._source_key == 'fitgirl' and self._details is not None:
            if not _auto_install_enabled():
                self._continue_queue_download(source, file_ids, install_spec=None)
                return
            self._pending_queue_args = (source, file_ids)
            cached = self._setup_cache.get(source, '')
            if cached != '':
                self._show_install_options_dialog(setup_path=cached or '')
                return
            if self._setup_thread is not None and self._setup_thread.source == source:
                self._button.setText(tr('repacks.inspecting_installer'))
                self._button.setEnabled(False)
                try:
                    self._setup_thread.progress.disconnect(self._on_setup_exe_progress)
                except (TypeError, RuntimeError):
                    pass
                self._setup_thread.progress.connect(self._on_setup_exe_progress)
            else:
                self._start_setup_exe_prefetch(source, silent=False)
                if self._setup_thread is None:
                    if self._setup_cache.get(source, '') == '' and self._pending_queue_args is not None:
                        self._show_install_options_dialog(setup_path='')
                    return
            pending = self._pending_queue_args
            QTimer.singleShot(self._INSPECT_WAIT_MS, lambda p=pending, s=source: self._on_inspect_wait_timeout(s, p))
            return
        self._continue_queue_download(source, file_ids, install_spec=None)

    def _has_active_item(self, source: str) -> bool:
        active = (DLState.queued, DLState.downloading, DLState.verifying,
                  DLState.paused, DLState.seeding)
        try:
            return any(item.torrent_file == source and item.state in active
                       for item in self._manager.items_in_order())
        except Exception:
            return False

    @_guarded
    def _start_setup_exe_prefetch(self, source: str, silent: bool) -> None:
        if source in self._queued_download_sources:
            return
        if self._setup_cache.get(source, '') != '':
            return
        if self._has_active_item(source):
            logger.info('setup.exe prefetch skipped for %r: the torrent is already active', getattr(self._details, 'title', ''))
            return
        if self._setup_thread is not None:
            if self._setup_thread.source == source:
                return
            self._cancel_setup_thread()
        self._setup_cache[source] = ''
        if not silent:
            self._button.setText(tr('repacks.inspecting_installer'))
            self._button.setEnabled(False)
        category = 'tbhb' if self._source_key == 'tbhb' else 'repacks'
        thread = _SetupExeFetchThread(self._manager, source, category=category)
        thread.finished_ok.connect(lambda path, inspected, s=source: self._on_setup_exe_ready(s, path, inspected))
        thread.finished_err.connect(lambda err, s=source: self._on_setup_exe_failed(s, err))
        thread.finished.connect(lambda t=thread: self._on_setup_thread_finished(t))
        if not silent:
            thread.progress.connect(self._on_setup_exe_progress)
        self._setup_thread = thread
        thread.start()

    def _on_setup_exe_progress(self, done: int, total: int) -> None:
        base = tr('repacks.inspecting_installer')
        if total > 0:
            pct = int(done / total * 100)
            self._button.setText(f'{base} ({pct}%)')
        else:
            self._button.setText(base)

    def _on_setup_thread_finished(self, thread=None) -> None:
        if thread is None or self._setup_thread is thread:
            self._setup_thread = None

    @_guarded
    def _on_setup_exe_failed(self, source: str, err: str) -> None:
        logger.warning('setup.exe pre-fetch failed for %s, continuing without Inno inspection: %s', source, err)
        retry_count = self._setup_retry_counts.get(source, 0)
        transient = any((tok in (err or '').lower() for tok in ('invalid torrent handle', 'metadata', 'timed out')))
        if transient and retry_count < 4:
            if len(self._setup_retry_counts) > 256:
                self._setup_retry_counts.clear()
            self._setup_retry_counts[source] = retry_count + 1
            self._setup_cache.pop(source, None)
            delay_ms = min(3000 * (retry_count + 1), 12000)
            logger.info('Retrying setup.exe pre-fetch for %s in %dms (attempt %d)', source, delay_ms, retry_count + 2)
            QTimer.singleShot(delay_ms, lambda s=source: self._start_setup_exe_prefetch(s, silent=True))
            return
        self._setup_cache[source] = None
        if self._pending_queue_args is not None and self._pending_queue_args[0] == source:
            self._show_install_options_dialog(setup_path='')

    @_guarded
    def _on_inspect_wait_timeout(self, source: str, pending) -> None:
        if self._pending_queue_args is not pending:
            return
        if self._setup_cache.get(source, '') != '':
            return
        logger.info('Inno inspection is taking too long for %s; continuing with default options', source)
        self._setup_cache[source] = None
        self._cancel_setup_thread(only_source=source)
        self._show_install_options_dialog(setup_path='')

    @_guarded
    def _on_setup_exe_ready(self, source: str, setup_path: str, inspected: dict | None = None) -> None:
        if setup_path:
            logger.info('setup.exe pre-fetch finished for %s -> %s', source, setup_path)
        else:
            logger.warning('setup.exe pre-fetch finished for %s but no path returned (no setup.exe filename found in torrent, or fetch timed out)', source)
        if len(self._setup_cache) > 200:
            self._setup_cache.clear()
            self._setup_inspected.clear()
        self._setup_cache[source] = setup_path or None
        self._setup_inspected[source] = inspected or {}
        if self._pending_queue_args is not None and self._pending_queue_args[0] == source:
            self._show_install_options_dialog(setup_path=setup_path, inspected=inspected or {})

    def _show_install_options_dialog(self, setup_path: str, inspected: dict | None = None) -> None:
        args = self._pending_queue_args
        self._pending_queue_args = None
        if args is None or self._details is None:
            if self._item_id is None:
                self._button.setText(tr('repacks.download'))
                self._button.setEnabled(True)
            return
        source, file_ids = args
        if not _auto_install_enabled():
            self._continue_queue_download(source, file_ids, install_spec=None)
            return
        inspected = inspected or self._setup_inspected.get(source)
        try:
            dlg = GameInstallOptionsDialog(self._details, setup_path=setup_path, inspected=inspected, parent=self.window())
            accepted = dlg.exec() == QDialog.DialogCode.Accepted
            install_spec = dlg.result_spec() if accepted else None
        except Exception:
            logger.exception('Could not show the install options dialog; starting the download without auto-install')
            self._button.setText(tr('repacks.download'))
            self._button.setEnabled(True)
            self._continue_queue_download(source, file_ids, install_spec=None)
            return
        if not accepted:
            self._button.setText(tr('repacks.download'))
            self._button.setEnabled(True)
            return
        self._continue_queue_download(source, file_ids, install_spec=install_spec)

    def _continue_queue_download(self, source: str, file_ids: list[int] | None, install_spec: dict | None) -> None:
        self._queued_download_sources.add(source)
        self._last_queued_source = source
        self._cancel_setup_thread(only_source=source)
        self._button.setText(tr('repacks.queuing'))
        self._button.setEnabled(False)
        if self._source_key == 'tbhb':
            category = 'tbhb'
            console = getattr(self._details, 'category_name', '') or ''
            source_label = getattr(self._details, 'username', '') or 'TBHB'
            logger.info('TBHB download queued: title=%r raw_category=%r resolved_console=%r', self._details.title, getattr(self._details, 'category', None), console)
        else:
            category = 'repacks'
            console = ''
            source_label = 'FitGirl'
        self._item_id = self._manager.add(torrent_file=source, file_id=file_ids[0] if file_ids else 1, file_ids=file_ids, game_name=self._details.title, console=console, source=source_label, category=category,
                                          save_dir=self.__dict__.get('_save_dirs', {}).pop(source, ''))
        if install_spec is not None:
            coordinator = get_install_coordinator()
            coordinator.register_pending(self._item_id, install_spec)
            item = self._manager.get(self._item_id)
            state_name = getattr(getattr(item, 'state', None), 'value', '')
            if item is not None and (state_name in ('completed', 'seeding') or item.progress >= 99.9):
                coordinator.on_download_completed(self._item_id, self._details.title)

    def _on_item_updated(self, item_id: str) -> None:
        if item_id != self._item_id:
            return
        item = self._manager.get(item_id)
        if item is None:
            return
        if item.state == DLState.queued:
            self._button.setText(tr('repacks.queuing'))
        else:
            state = item.state.value
            text = _tr_or(f'download.state_{state}', state.capitalize())
            self._button.setText(f'{text} {int(item.progress)}%' if item.state == DLState.downloading else text)

    def _on_item_removed(self, item_id: str) -> None:
        pending = self._ddl_parts
        if pending is not None and item_id in pending['ids']:
            pending['ids'].remove(item_id)
            pending['done'].discard(item_id)
            if not pending['ids']:
                self._ddl_parts = None
                self._button.setText(tr('repacks.download'))
                self._button.setEnabled(True)
        if item_id != self._item_id:
            return
        self._item_id = None
        self._queued_download_sources.discard(getattr(self, '_last_queued_source', None))
        self._button.setText(tr('repacks.download'))
        self._button.setEnabled(True)

    def shutdown(self) -> None:
        watchdog = getattr(self, '_filelist_watchdog', None)
        if watchdog is not None:
            watchdog.stop()
            self._filelist_watchdog = None
        self._cancel_setup_thread()
        for orphan in list(self._orphaned_filelist_threads):
            try:
                if orphan.isRunning():
                    orphan.wait(500)
            except RuntimeError:
                pass
        thread = self._filelist_thread
        self._filelist_thread = None
        if thread is None:
            return
        for sig in (thread.finished_ok, thread.finished_err, thread.finished):
            try:
                sig.disconnect()
            except (TypeError, RuntimeError):
                pass
        try:
            if thread.isRunning():
                thread.wait(500)
            if thread.isRunning():
                self._orphaned_filelist_threads.append(thread)
                thread.finished.connect(lambda t=thread: self._cleanup_orphaned_thread(t))
            else:
                thread.deleteLater()
        except RuntimeError:
            pass

class ElidedLabel(QLabel):

    def __init__(self, text: str = "", parent=None):
        super().__init__("", parent)
        self._full = ""
        self.setWordWrap(False)
        self.setText(text)

    def setText(self, text: str) -> None:
        self._full = str(text or "")
        self.setToolTip(self._full)
        self._refresh_elide()

    def fullText(self) -> str:
        return self._full

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._refresh_elide()

    def _refresh_elide(self) -> None:
        if not self._full:
            super().setText("")
            return
        width = max(0, self.width() - 2)
        if width <= 0:
            super().setText(self._full)
            return
        text = QFontMetrics(self.font()).elidedText(self._full, Qt.TextElideMode.ElideRight, width)
        super().setText(text)


class SteamInfoWidget(QWidget):
    refresh_requested = Signal()
    change_match_requested = Signal()
    clear_match_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setVisible(False)
        self._row = QHBoxLayout(self)
        self._row.setContentsMargins(0, 0, 0, 0)
        self._row.setSpacing(6)
        self._match_btn = PushButton(tr("steam.match_manually", "Match manually"), self)
        self._match_btn.setFixedHeight(26)
        self._match_btn.clicked.connect(self.change_match_requested.emit)
        self._more_btn = TransparentToolButton(FluentIcon.MORE, self)
        self._more_btn.setFixedSize(28, 28)
        self._more_btn.clicked.connect(self._show_menu)

    def _show_menu(self) -> None:
        from PySide6.QtWidgets import QMenu

        menu = QMenu(self)
        menu.addAction(tr("steam.refresh", "Refresh Steam data"), self.refresh_requested.emit)
        menu.addAction(tr("steam.change_match", "Change match"), self.change_match_requested.emit)
        menu.addSeparator()
        menu.addAction(tr("steam.clear_match", "Remove match"), self.clear_match_requested.emit)
        menu.exec(self._more_btn.mapToGlobal(self._more_btn.rect().bottomLeft()))

    def _reset(self) -> None:
        while self._row.count():
            item = self._row.takeAt(0)
            widget = item.widget()
            if widget is not None and widget not in (self._match_btn, self._more_btn):
                widget.deleteLater()
        self._match_btn.setVisible(False)
        self._more_btn.setVisible(False)

    def set_loading(self) -> None:
        self._reset()
        self.setVisible(False)

    def show_no_match(self, *, enabled: bool = True) -> None:
        self._reset()
        self._row.addWidget(self._match_btn)
        self._row.addStretch(1)
        self._match_btn.setVisible(enabled)
        self.setVisible(enabled)

    def set_enrichment(self, enrichment) -> None:
        self._reset()
        self._row.addWidget(self._more_btn)
        self._row.addStretch(1)
        self._more_btn.setVisible(True)
        self.setVisible(True)

    def clear(self) -> None:
        self._reset()
        self.setVisible(False)


class SteamMatchDialog(MessageBoxBase):

    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self._selected_appid: int | None = None
        self._search_seq = 0
        self.titleLabel = SubtitleLabel(tr("steam.choose_match", "Choose Steam match"), self)
        self.viewLayout.addWidget(self.titleLabel)
        self._hint = CaptionLabel(tr("steam.choose_match_hint", "Search by name or enter a Steam AppID."), self)
        self._hint.setWordWrap(True)
        self.viewLayout.addWidget(self._hint)
        self._query = LineEdit(self)
        self._query.setText(title)
        self._query.setClearButtonEnabled(True)
        self._query.returnPressed.connect(self._search)
        self.viewLayout.addWidget(self._query)
        search_btn = PushButton(tr("steam.search", "Search"), self)
        search_btn.clicked.connect(self._search)
        self.viewLayout.addWidget(search_btn)
        self._results = QListWidget(self)
        self._results.setMinimumHeight(220)
        self._results.itemDoubleClicked.connect(lambda _item: self._accept_selected())
        self.viewLayout.addWidget(self._results)
        self._appid_edit = LineEdit(self)
        self._appid_edit.setPlaceholderText(tr("steam.manual_appid", "Steam AppID (optional)"))
        self.viewLayout.addWidget(self._appid_edit)
        self._status = CaptionLabel("", self)
        self._status.setWordWrap(True)
        self.viewLayout.addWidget(self._status)
        self.yesButton.setText(tr("steam.use_match", "Use match"))
        self.cancelButton.setText(tr("common.cancel", "Cancel"))
        self._apply_theme()
        register_theme_refresh(self, self._apply_theme)
        self._search()

    def _apply_theme(self, *_args) -> None:
        color = palette()["muted"]
        self._hint.setStyleSheet(f"color: {color};")
        self._status.setStyleSheet(f"color: {color};")

    def _search(self) -> None:
        query = self._query.text().strip()
        if len(query) < 2:
            self._status.setText(tr("steam.search_too_short", "Enter at least two characters."))
            return
        self._search_seq += 1
        seq = self._search_seq
        self._status.setText(tr("steam.searching", "Searching Steam…"))
        from src.core.repacks import enrichment as service
        from src.core.worker import submit

        submit(
            service.search_candidates,
            args=(query,),
            on_done=lambda items, s=seq: self._on_results(items, s),
            on_error=lambda error, s=seq: self._on_error(error, s),
            owner=self,
            key=f"steam:dialog:{query.casefold()}",
        )

    def _on_results(self, items, seq: int) -> None:
        if not _qt_is_valid(self) or seq != self._search_seq:
            return
        self._results.clear()
        for item in items or ():
            name = str(item.get("name") or "")
            appid = item.get("appid")
            if not name or not appid:
                continue
            row = QListWidgetItem(f"{name}  ·  {appid}")
            row.setData(Qt.ItemDataRole.UserRole, int(appid))
            self._results.addItem(row)
        if self._results.count():
            self._results.setCurrentRow(0)
            self._status.setText(tr("steam.results_count", "{count} result(s)", count=self._results.count()))
        else:
            self._status.setText(tr("steam.no_results", "No Steam results. You can enter an AppID above."))

    def _on_error(self, error, seq: int) -> None:
        if not _qt_is_valid(self) or seq != self._search_seq:
            return
        logger.debug("Steam match search failed", exc_info=error if isinstance(error, BaseException) else None)
        self._status.setText(tr("steam.search_failed", "Steam search failed. You can enter an AppID above."))

    def _accept_selected(self) -> None:
        if self.validate():
            self.accept()

    def validate(self) -> bool:
        from src.core.repacks import enrichment as service

        manual = str(self._appid_edit.text() or "").strip()
        if manual:
            appid = service.resolve_appid(manual)
            if appid is None:
                self._status.setText(tr("steam.invalid_appid", "Enter a numeric Steam AppID."))
                return False
            self._selected_appid = appid
            return True
        item = self._results.currentItem()
        if item is None:
            self._status.setText(tr("steam.select_result", "Select a result or enter an AppID."))
            return False
        try:
            appid = int(item.data(Qt.ItemDataRole.UserRole))
        except (TypeError, ValueError):
            return False
        if appid <= 0:
            return False
        self._selected_appid = appid
        return True

    def selected_appid(self) -> int | None:
        return self._selected_appid


def _fit_desc_images(html: str) -> str:
    html = re.sub(r'((?:[^>\s]|</(?:a|b|i|u|em|strong|span)>|<img\b[^>]*>))\s*(?=<img\b)', r'\1<br>', html)
    return re.sub(r'<img\b(?![^>]*max-width)', '<img style="max-width:100%"', html)


class _SteamDesc(QTextBrowser):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._html = ''
        self._imgs = {}
        self.setOpenExternalLinks(True)
        self.setFrameShape(QTextBrowser.Shape.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._refresh = QTimer(self)
        self._refresh.setSingleShot(True)
        self._refresh.setInterval(60)
        self._refresh.timeout.connect(lambda: self.setHtml(_fit_desc_images(self._html)))
        self.document().documentLayout().documentSizeChanged.connect(
            lambda size: self.setFixedHeight(int(size.height()) + 6))

    def loadResource(self, kind, url):
        return self._imgs.get(url.toString()) or self._imgs.get(bytes(url.toEncoded()).decode())

    def release(self) -> None:
        self._refresh.stop()
        self._html = ''
        self._imgs = {}
        self.clear()
        self.document().clear()

    def set_content(self, html: str) -> None:
        import html as _html_lib

        self._html = html
        self._imgs = {}
        self.setHtml(_fit_desc_images(html))
        for raw in dict.fromkeys(re.findall(r'<img[^>]+src="([^"]+)"', html)):
            src = _html_lib.unescape(raw)
            images.get(src, (760, 1600), lambda pix, s=src, h=html: self._on_image(s, h, pix), mode=FIT, owner=self)

    def _on_image(self, src: str, html: str, pix) -> None:
        if html != self._html or pix.isNull():
            return
        self._imgs[src] = pix
        self._refresh.start()


class RepackDetailsView(DetailsViewMixin, QWidget):
    back_requested = Signal()
    banner_changed = Signal()
    tag_requested = Signal(str)
    COVER_WIDTH = 280
    COVER_HEIGHT = 392
    LOGO_MAX_W = 440
    LOGO_MAX_H = 150

    @property
    def _META_LABELS(self):
        return (('repack_size', tr('repacks.repack_size')), ('original_size', tr('repacks.original_size')), ('developer', tr('repacks.developer', 'Developer')), ('publisher', tr('repacks.publisher', 'Publisher')), ('platforms', tr('repacks.platforms', 'Platforms')), ('company', tr('repacks.company')), ('languages', tr('repacks.languages')), ('rating', tr('repacks.rating')), ('released', tr('steam.released_label', 'Released')), ('posted', tr('repacks.posted', 'Posted')), ('updated', tr('repacks.updated', 'Updated')), ('metacritic', tr('steam.metacritic_label', 'Metacritic')))

    def __init__(self, manager: DownloadManager, source_key: str | None=None, parent=None):
        super().__init__(parent)
        self._busy = BusyRing(self, 48, 4)
        self._tags_clickable = source_key in _TAG_SOURCES or source_key in _GENRE_SOURCES
        self._download_action = DownloadActionWidget(manager, source_key, self)
        self._cover_src: str | None = None
        self._cover_token = 0
        self._cover_gen = 0
        self._section_widgets: list[CollapsibleSection] = []
        self._meta_widgets: list[MetaField] = []
        self._tag_widgets: list[PillPushButton] = []
        self._expanded_state: dict[str, bool] = {}
        outer = QVBoxLayout(self)


        outer.setContentsMargins(24, 0, 4, 0)
        outer.setSpacing(10)
        back_btn = PushButton(themed_icon('repacks.detail_back', FluentIcon.RETURN), tr('repacks.back_to_grid'))
        back_btn.setFixedHeight(32)
        self._back_btn = back_btn
        self._current_details: RepackDetails | None = None
        self._bookmark_btn = PushButton(tr('repacks.bookmark_it'))
        self._bookmark_btn.setFixedHeight(32)
        self._bookmark_btn.setIcon(_bookmark_icon())
        self._bookmark_btn.setIconSize(QSize(18, 18))
        self._bookmark_btn.clicked.connect(self._on_bookmark_clicked)
        bookmark_store().changed.connect(self._update_bookmark_button)
        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 0, 0, 0)
        btn_row.setSpacing(8)
        btn_row.addWidget(self._back_btn, 0, Qt.AlignmentFlag.AlignLeft)
        btn_row.addWidget(self._bookmark_btn, 0, Qt.AlignmentFlag.AlignLeft)
        btn_row.addStretch(1)
        back_btn.clicked.connect(self.back_requested.emit)
        bind_back_keys(self, self.back_requested.emit)
        self._scroll = SmoothScrollArea(self)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self._scroll.setStyleSheet('QScrollArea { background: transparent; border: none; }')
        outer.addWidget(self._scroll, 1)
        self._scroll.verticalScrollBar().valueChanged.connect(lambda _v: self.banner_changed.emit())
        content = QWidget()
        self._scroll.setWidget(content)
        self._content_layout = QVBoxLayout(content)
        self._content_layout.setContentsMargins(0, 12, 20, 40)
        self._content_layout.setSpacing(16)
        self._content_layout.addLayout(btn_row)
        self.SECTIONS_WIDTH = 300
        top_row = QHBoxLayout()
        top_row.setSpacing(40)
        top_row.setAlignment(Qt.AlignmentFlag.AlignTop)
        cover_container = QWidget()
        cover_container.setFixedWidth(self.COVER_WIDTH)
        cover_col = QVBoxLayout(cover_container)
        cover_col.setContentsMargins(0, 0, 0, 0)
        cover_col.setSpacing(12)
        self._cover_lbl = TiltCover(cover_container)
        self._cover_lbl.clicked.connect(self._enlarge_cover)
        self._cover_lbl.setBorderRadius(10, 10, 10, 10)
        self._cover_lbl.setFixedSize(self.COVER_WIDTH, self.COVER_HEIGHT)
        cover_col.addWidget(self._cover_lbl, 0, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        self._cover_fallback = QWidget(cover_container)
        self._cover_fallback.setFixedSize(self.COVER_WIDTH, self.COVER_HEIGHT)
        self._cover_fallback.setVisible(False)
        self._cover_fallback.setStyleSheet(f'background-color: {_surface_tint_color(14)}; border-radius: 10px;')
        cover_fallback_layout = QVBoxLayout(self._cover_fallback)
        cover_fallback_layout.setContentsMargins(20, 0, 20, 0)
        cover_fallback_layout.setSpacing(10)
        cover_fallback_layout.addStretch(1)
        self._cover_fallback_icon_lbl = QLabel(self._cover_fallback)
        self._cover_fallback_icon_lbl.setPixmap(themed_icon('repacks.detail_cover_fallback', FluentIcon.GAME, size=48, color=_body_text_color()).pixmap(48, 48))
        self._cover_fallback_icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._cover_fallback_icon_lbl.setStyleSheet('background: transparent;')
        cover_fallback_layout.addWidget(self._cover_fallback_icon_lbl)
        self._cover_fallback_title_lbl = QLabel('', self._cover_fallback)
        self._cover_fallback_title_lbl.setWordWrap(True)
        self._cover_fallback_title_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._cover_fallback_title_lbl.setStyleSheet(f'background: transparent; font-size: 13px; color: {palette()['primary_text']};')
        cover_fallback_layout.addWidget(self._cover_fallback_title_lbl)
        cover_fallback_layout.addStretch(1)
        cover_col.addWidget(self._cover_fallback, 0, Qt.AlignmentFlag.AlignTop)
        self._cover_action_area = QWidget(cover_container)
        self._cover_action_area.setFixedWidth(self.COVER_WIDTH)
        self._cover_action_layout = QVBoxLayout(self._cover_action_area)
        self._cover_action_layout.setContentsMargins(0, 0, 0, 0)
        self._cover_action_layout.setSpacing(8)
        cover_col.addWidget(self._cover_action_area, 0, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        self._gallery = ScreenshotGallery(cover_container)
        cover_col.addWidget(self._gallery, 0, Qt.AlignmentFlag.AlignTop)
        self._gallery_visibility_timer = QTimer(self)
        self._gallery_visibility_timer.setSingleShot(True)
        self._gallery_visibility_timer.setInterval(150)
        self._gallery_visibility_timer.timeout.connect(self._gallery.update_visible_videos)
        self._scroll.verticalScrollBar().valueChanged.connect(lambda _v: self._gallery_visibility_timer.start())
        cover_col.addStretch(1)
        top_row.addWidget(cover_container, 0, Qt.AlignmentFlag.AlignTop)
        info_col_container = QWidget()
        info_col = QVBoxLayout(info_col_container)
        info_col.setContentsMargins(0, 0, 0, 0)
        info_col.setSpacing(20)
        self._title_lbl = TitleLabel('')
        self._title_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._title_lbl.setWordWrap(True)
        self._title_lbl.setStyleSheet(f'font-weight: 700; color: {palette()['primary_text']};')
        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(10)
        title_row.addWidget(self._title_lbl, 1)
        self._badge_box = QHBoxLayout()
        self._badge_box.setContentsMargins(0, 0, 0, 0)
        self._badge_box.setSpacing(6)
        self._badge_keys = None
        title_row.addLayout(self._badge_box)
        info_col.addLayout(title_row)
        self._version_lbl = CaptionLabel('')
        self._version_lbl.setVisible(False)
        self._version_lbl.setStyleSheet(f'color: {_muted_text_color()}; font-size: 13px; background: transparent;')
        pink_paw_store().changed.connect(self._sync_badges)
        register_theme_refresh(self, self._on_badge_theme)
        self._logo_slot = QWidget(info_col_container)
        self._logo_slot.setFixedHeight(self.LOGO_MAX_H)
        self._logo_slot.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._logo_slot.setStyleSheet('background: transparent;')
        logo_slot_layout = QHBoxLayout(self._logo_slot)
        logo_slot_layout.setContentsMargins(0, 0, 0, 0)
        logo_slot_layout.setSpacing(0)
        self._logo_lbl = QLabel(self._logo_slot)
        self._logo_lbl.setStyleSheet('background: transparent;')
        self._logo_lbl.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self._logo_lbl.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        logo_slot_layout.addWidget(self._logo_lbl, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        logo_slot_layout.addStretch(1)
        self._logo_slot.setVisible(False)
        title_row.insertWidget(0, self._logo_slot, 1)
        info_col.addWidget(self._version_lbl, 0, Qt.AlignmentFlag.AlignLeft)
        self._logo_src = None
        self._logo_req = 0
        self._steam_desc_html = ''
        self._steam_host = QWidget(info_col_container)
        self._steam_layout = QVBoxLayout(self._steam_host)
        self._steam_layout.setContentsMargins(0, 0, 0, 0)
        self._steam_layout.setSpacing(6)
        self._steam_host.setVisible(False)
        info_col.addWidget(self._steam_host)
        self._meta_lbl = None
        self._steam_widget = None
        self._parsed_title = None
        self._current_entry = None
        self._steam_enrichment = None
        self._steam_gen = 0
        self._meta_extra = {}
        self._banner_src = None
        self._banner_pix = None
        self._banner_cache = (0, None)
        self._meta_grid = QGridLayout()
        self._meta_grid.setHorizontalSpacing(40)
        self._meta_grid.setVerticalSpacing(10)
        self._meta_grid.setColumnStretch(0, 0)
        self._meta_grid.setColumnStretch(1, 0)
        info_col.addLayout(self._meta_grid)
        tags_header = CaptionLabel(tr('repacks.genres_tags'))
        tags_header.setStyleSheet(f'font-weight: 400; color: {_muted_text_color()};')
        self._tags_header = tags_header
        info_col.addWidget(tags_header)
        self._tags_container = QWidget()
        self._tags_layout = QFlowLayout(self._tags_container, needAni=False, isTight=True)
        self._tags_layout.setContentsMargins(0, 0, 0, 0)
        self._tags_layout.setHorizontalSpacing(8)
        self._tags_layout.setVerticalSpacing(8)
        info_col.addWidget(self._tags_container)
        desc_header = StrongBodyLabel(tr('repacks.description'))
        desc_header.setStyleSheet(f'font-size: 16px; font-weight: 600; color: {palette()['primary_text']};')
        self._desc_header = desc_header
        info_col.addWidget(desc_header)
        self._desc_lbl = CachedRichLabel()
        self._desc_lbl.setWordWrap(True)
        self._desc_lbl.setMaximumWidth(820)
        self._desc_lbl.setTextFormat(Qt.TextFormat.RichText)
        self._desc_lbl.setOpenExternalLinks(True)
        self._desc_default_qss_template = 'font-size: 16px; font-weight: 400; line-height: {pct}%; color: {color};'
        self._desc_announcement_qss_template = 'font-size: 15px; font-weight: 400; line-height: {pct}%; color: {color};'
        self._desc_default_qss = self._desc_default_qss_template.format(pct=_DESC_LINE_HEIGHT_PCT, color=_body_text_color())
        self._desc_lbl.setStyleSheet(self._desc_default_qss)
        info_col.addWidget(self._desc_lbl)
        self._steam_desc = _SteamDesc(info_col_container)
        self._steam_desc.setVisible(False)
        info_col.addWidget(self._steam_desc)
        self._raw_intro_text = ''
        self._source_desc_html = ''
        self._is_announcement = False
        qconfig.themeChanged.connect(self._on_theme_changed)
        info_col.addStretch(1)
        top_row.addWidget(info_col_container, 1, Qt.AlignmentFlag.AlignTop)
        sections_container = QWidget()
        sections_container.setFixedWidth(self.SECTIONS_WIDTH)
        self._sections_col = QVBoxLayout(sections_container)
        self._sections_col.setContentsMargins(0, 0, 0, 0)
        self._sections_col.setSpacing(8)
        sections_header = StrongBodyLabel(tr('repacks.details'))
        sections_header.setStyleSheet(f'font-size: 16px; font-weight: 600; color: {palette()['primary_text']};')
        self._sections_header = sections_header
        self._sections_col.addWidget(sections_header)
        link_icon = themed_icon('repacks.site_link', FluentIcon.LINK)
        self._link_color = themeColor()
        self._site_link_btn = _SiteLinkButton(tr('repacks.view_on_website'), sections_container, link_icon, self._style_site_link, self._site_link_qss)
        self._steam_btn = _SiteLinkButton(tr('steam.view_on_steam', 'View on Steam'), sections_container, link_icon, self._style_site_link, self._site_link_qss)
        for btn in (self._site_link_btn, self._steam_btn):
            btn.setFixedHeight(40)
            btn.setIconSize(QSize(16, 16))
            btn.setVisible(False)
            self._sections_col.addWidget(btn)
        self._download_action.accent_changed.connect(self._set_link_color)
        for sig in (qconfig.themeColorChanged, qconfig.themeChanged):
            sig.connect(lambda *_: QTimer.singleShot(0, self._apply_site_link_style))
        self._apply_site_link_style()
        self._sections_insert_index = self._sections_col.count()
        self._sections_header.setVisible(False)
        top_row.addWidget(sections_container, 0, Qt.AlignmentFlag.AlignTop)
        self._content_layout.addLayout(top_row)
        self._content_layout.addStretch(1)
        self.set_cover_action_widget(self._download_action)
        register_locale_refresh(self, self._apply_locale)

    def _on_bookmark_clicked(self) -> None:
        details = self._current_details
        if details is None:
            return
        source = getattr(self._download_action, '_source_key', '') or getattr(details, 'source', '')
        store = bookmark_store()
        if store.has(source, details.url):
            store.remove(source, details.url)
        else:
            store.add_entry(RepackEntry(source=source, title=details.title, url=details.url, poster_url=details.cover_url, poster_path=details.cover_path))

    def _update_bookmark_button(self) -> None:
        details = getattr(self, '_current_details', None)
        if details is None:
            self._bookmark_btn.setVisible(False)
            return
        self._bookmark_btn.setVisible(not bool((details.extra or {}).get('is_announcement')))
        source = getattr(self._download_action, '_source_key', '') or getattr(details, 'source', '')
        marked = bookmark_store().has(source, details.url)
        self._bookmark_btn.setText(tr('repacks.bookmarked') if marked else tr('repacks.bookmark_it'))
        self._bookmark_btn.setIcon(_bookmark_icon(marked))

    def _apply_locale(self, *_args) -> None:
        self._back_btn.setText(tr('repacks.back_to_grid'))
        self._update_bookmark_button()
        self._tags_header.setText(tr('repacks.genres_tags'))
        self._desc_header.setText(tr('repacks.description'))
        self._sections_header.setText(tr('repacks.details'))
        self._site_link_btn.setText(tr('repacks.view_on_website'))
        self._steam_btn.setText(tr('steam.view_on_steam', 'View on Steam'))

    def _site_link_qss(self) -> str:
        color, text = self._link_color, self._link_text_color()

        def grad(top, bottom):
            return f'qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {top.name()}, stop:1 {bottom.name()})'

        return (f'HyperlinkButton {{ background: {grad(color.lighter(106), color.darker(104))}; color: {text}; border: none; border-radius: 5px; padding: 0 12px 0 34px; font-size: 11pt; font-weight: 600; }} '
                f'HyperlinkButton:hover {{ background: {grad(color.lighter(118), color.lighter(106))}; color: {text}; }} '
                f'HyperlinkButton:pressed {{ background: {grad(color.darker(108), color.darker(116))}; color: {text}; }}')

    def _link_text_color(self) -> str:
        c = self._link_color
        return '#1a1a1a' if 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue() > 150 else '#ffffff'

    def _set_link_color(self, color: QColor) -> None:
        self._link_color = color
        self._apply_site_link_style()

    def _style_site_link(self, btn) -> None:
        qss = self._site_link_qss()
        if btn.styleSheet() != qss:
            btn.setStyleSheet(qss)
            btn.setIcon(themed_icon('repacks.site_link', FluentIcon.LINK, color=self._link_text_color()))

    def _apply_site_link_style(self) -> None:
        if _qt_is_valid(self):
            for btn in (self._site_link_btn, self._steam_btn):
                self._style_site_link(btn)

    def _apply_desc_style(self) -> None:
        title_color = palette()['primary_text']
        if self._is_announcement:
            self._title_lbl.setStyleSheet(f'font-size: 26px; font-weight: 700; color: {title_color};')
            self._desc_lbl.setStyleSheet(self._desc_announcement_qss_template.format(pct=_DESC_LINE_HEIGHT_PCT, color=_body_text_color()))
        else:
            self._title_lbl.setStyleSheet(f'font-weight: 700; color: {title_color};')
            self._desc_default_qss = self._desc_default_qss_template.format(pct=_DESC_LINE_HEIGHT_PCT, color=_body_text_color())
            self._desc_lbl.setStyleSheet(self._desc_default_qss)

    def _on_theme_changed(self, *_args) -> None:
        self._refresh_desc_theme()
        self._refresh_cover_fallback_theme()
        self._tags_header.setStyleSheet(f'font-weight: 400; color: {_muted_text_color()};')
        self._desc_header.setStyleSheet(f'font-size: 16px; font-weight: 600; color: {palette()['primary_text']};')
        self._sections_header.setStyleSheet(f'font-size: 16px; font-weight: 600; color: {palette()['primary_text']};')
        self._version_lbl.setStyleSheet(f'color: {_muted_text_color()}; font-size: 13px; background: transparent;')
        if self._meta_lbl is not None:
            self._meta_lbl.setStyleSheet(
                f'color: {_muted_text_color()}; font-size: 12px; background: transparent;')
        self._apply_site_link_style()
        if self._current_details is not None:
            self._fill_meta()
        _after_paint(self._refresh_desc_theme)

    def _refresh_cover_fallback_theme(self) -> None:
        self._cover_fallback.setStyleSheet(f'background-color: {_surface_tint_color(14)}; border-radius: 10px;')
        self._cover_fallback_icon_lbl.setPixmap(themed_icon('repacks.detail_cover_fallback', FluentIcon.GAME, size=48, color=_body_text_color()).pixmap(48, 48))
        self._cover_fallback_title_lbl.setStyleSheet(f'background: transparent; font-size: 13px; color: {palette()['primary_text']};')

    def _refresh_desc_theme(self) -> None:
        self._apply_desc_style()
        if self._raw_intro_text or self._steam_desc_html or self._source_desc_html:
            self._apply_desc_text()

    def set_cover_action_widget(self, widget) -> None:
        while self._cover_action_layout.count():
            item = self._cover_action_layout.takeAt(0)
            if item is not None and item.widget() is not None:
                item.widget().deleteLater()
        if widget is not None:
            self._cover_action_layout.addWidget(widget)


    def _ensure_steam_ui(self) -> None:
        if self._steam_widget is not None:
            return
        self._meta_lbl = ElidedLabel('', self._steam_host)
        self._meta_lbl.setStyleSheet(
            f'color: {_muted_text_color()}; font-size: 12px; background: transparent;')
        self._steam_layout.addWidget(self._meta_lbl)
        self._steam_widget = SteamInfoWidget(self._steam_host)
        self._steam_layout.addWidget(self._steam_widget)
        self._steam_widget.refresh_requested.connect(self._on_steam_refresh)
        self._steam_widget.change_match_requested.connect(self._on_steam_change_match)
        self._steam_widget.clear_match_requested.connect(self._on_steam_clear_match)

    def _update_steam_host(self) -> None:
        meta = bool(self._meta_lbl is not None and self._meta_lbl.fullText())
        steam = self._steam_widget is not None and not self._steam_widget.isHidden()
        self._steam_host.setVisible(meta or steam)

    def _on_badge_theme(self) -> None:
        self._badge_keys = None
        self._sync_badges()

    def _sync_badges(self, *_args) -> None:
        box = getattr(self, '_badge_box', None)
        if box is None:
            return
        keys: list = []
        for source in (getattr(self, '_current_entry', None), getattr(self, '_current_details', None)):
            if source is not None:
                keys.extend(k for k in badges_for(source) if k not in keys)
        if tuple(keys) == self._badge_keys:
            return
        self._badge_keys = tuple(keys)
        while box.count():
            item = box.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        for key in keys:
            pix = _banner_pixmap(22) if key == 'hypervisor' else _badge_pixmap(key, 30)
            if pix.isNull():
                continue
            lbl = _BadgeLabel(key, self)
            lbl.setFixedSize(pix.deviceIndependentSize().toSize() if key == 'hypervisor' else QSize(34, 34))
            lbl.setPixmap(pix)
            lbl.clicked.connect(self._on_badge_clicked)
            box.addWidget(lbl, 0, Qt.AlignmentFlag.AlignTop if key != 'hypervisor' else Qt.AlignmentFlag.AlignVCenter)

    def _on_badge_clicked(self, key: str) -> None:
        show_badge_info(key, self.window())

    def _set_version(self, value) -> None:
        text = str(value or '').strip()
        self._version_lbl.setText(text)
        self._version_lbl.setVisible(bool(text))

    def _apply_clean_title(self, raw_title: str) -> None:
        self._ensure_steam_ui()
        try:
            from src.core.repacks.base import parse_title
            parsed = parse_title(raw_title or '')
        except Exception:
            logger.debug('Title parsing unavailable', exc_info=True)
            parsed = None
        self._parsed_title = parsed
        title = (parsed.clean if parsed else '') or raw_title or ''
        if re.search(r'\s-\w[^-]*$', title) and re.search(re.escape(title) + r'[-‐‑–—]', raw_title or '', re.I):
            title += '-'
        self._title_lbl.setText(title)
        self._sync_badges()
        meta = parsed.display_meta if parsed else ''
        self._meta_lbl.setText(meta)
        self._meta_lbl.setVisible(bool(meta))
        self._update_steam_host()

    def _begin_steam(self, entry) -> None:
        self._steam_gen += 1
        gen = self._steam_gen
        self._steam_enrichment = None
        self._ensure_steam_ui()
        self._steam_widget.clear()
        try:
            from src.core.repacks import enrichment as service

            enabled = service.enrichment_enabled()
        except Exception:
            enabled = False
        is_announcement = bool((getattr(entry, 'extra', None) or {}).get('is_announcement'))
        if not enabled or is_announcement or not entry:
            self._update_steam_host()
            return
        try:
            cached = service.peek_enrichment(entry)
        except Exception:
            cached = None
        if cached is not None:
            self._on_steam_ready(cached, gen)
            try:
                if not service.needs_refresh(entry):
                    return

                def _apply(result, g=gen):
                    if result is not None:
                        self._on_steam_ready(result, g)

                service.request_enrichment(
                    entry, owner=self,
                    on_done=_apply,
                    on_error=lambda error, g=gen: None)
            except Exception:
                logger.debug('Ignored exception', exc_info=True)
            return
        self._steam_widget.set_loading()
        self._update_steam_host()
        try:
            service.request_enrichment(
                entry, owner=self,
                on_done=lambda result, g=gen: self._on_steam_ready(result, g),
                on_error=lambda error, g=gen: self._on_steam_error(error, g))
        except Exception:
            logger.debug('Could not queue Steam enrichment', exc_info=True)
            self._steam_widget.show_no_match(enabled=True)
            self._update_steam_host()

    def _on_steam_ready(self, enrichment, gen: int) -> None:
        if not _qt_is_valid(self) or gen != self._steam_gen:
            return
        self._steam_enrichment = enrichment
        if enrichment is None:
            self._steam_widget.show_no_match(enabled=True)
        else:
            self._steam_widget.set_enrichment(enrichment)
            self._apply_steam_artwork(enrichment)
        self._sync_steam_extras()
        self._update_steam_host()
        if enrichment is not None:
            self._request_steam_art(enrichment, gen)

    def _request_steam_art(self, enrichment, gen: int) -> None:
        try:
            appid = int(enrichment.appid)
        except (TypeError, ValueError):
            return
        if appid <= 0:
            return
        try:
            from src.core.repacks import enrichment as service

            def _apply(art, g=gen, a=appid):
                if not _qt_is_valid(self) or g != self._steam_gen or not isinstance(art, dict):
                    return
                current = self._steam_enrichment
                if current is None or int(getattr(current, 'appid', 0) or 0) != a:
                    return
                merged = dict(getattr(current, 'artwork', None) or {})
                fresh = {k: v for k, v in art.items() if v and merged.get(k) != v}
                if not fresh:
                    return
                merged.update(fresh)
                current.artwork = merged
                entry = self._current_entry
                if entry is not None and not (getattr(entry, 'poster_path', None)
                                              or getattr(entry, 'poster_url', None)):
                    entry.poster_fallback = merged.get('poster') or None
                if fresh.keys() & {'poster', 'hero', 'banner', 'capsule'}:
                    self._apply_steam_artwork(current)
                if fresh.keys() & {'hero', 'banner', 'background', 'logo'}:
                    self._sync_steam_extras()

            service.request_artwork(appid, owner=self, on_done=_apply)
        except Exception:
            logger.debug('Could not queue Steam artwork', exc_info=True)

    def _sync_steam_extras(self) -> None:
        from src.core.config import settings as _s

        enrichment = self._steam_enrichment
        live = enrichment is not None and not self._is_announcement
        self._steam_btn.setVisible(live)
        art = (getattr(enrichment, 'artwork', None) or {}) if live else {}
        banner = art.get('hero') or art.get('banner') or art.get('background') or ''
        self._set_banner(banner if getattr(_s, 'steam_banner', False) else '')
        logo = ''
        if live:
            self._steam_btn.setUrl(f'https://store.steampowered.com/app/{int(enrichment.appid)}/')
            logo = art.get('logo') or f'https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/{int(enrichment.appid)}/logo.png'
        details = self._current_details
        logo = logo if getattr(_s, 'steam_logo', False) else ''
        own = getattr(_s, f'{details.source}_logo', None) if details is not None else None
        if own is not None:
            logo = ((details.extra or {}).get('logo_url') or logo) if own else ''
        self._set_logo(logo)
        self._steam_desc_html = ''
        if live and getattr(_s, 'steam_description', False):
            html = enrichment.about_html
            has_content = len(re.sub(r'<[^>]+>', '', html).strip()) > 20 or '<img' in html
            self._steam_desc_html = html if has_content else enrichment.summary_text
        if self._current_details is not None:
            self._apply_desc_text()
            self._fill_meta()

    def _apply_desc_text(self) -> None:
        html = self._steam_desc_html or self._source_desc_html
        rich = bool(html)
        self._steam_desc.setVisible(rich)
        self._desc_lbl.setVisible(not rich)
        if rich:
            self._steam_desc.setStyleSheet(f'background: transparent; border: none; font-size: 16px; color: {_body_text_color()};')
            if self._steam_desc._html != html:
                self._steam_desc.set_content(html)
        else:
            self._desc_lbl.setText(render_description_html(self._raw_intro_text) or tr('repacks.no_description'))

    def _set_logo(self, src: str) -> None:
        if src == self._logo_src:
            return
        self._logo_src = src
        images.cancel(self._logo_req)
        self._logo_req = 0
        self._logo_lbl.clear()
        self._logo_slot.setVisible(False)
        self._title_lbl.setVisible(True)
        if not src:
            return

        def _apply(pix, _src=src):
            if _src != self._logo_src or pix.isNull():
                return
            out, width, height = fitted_logo(pix, self.LOGO_MAX_W, self.LOGO_MAX_H, self.devicePixelRatioF())
            if out is None:
                return
            self._logo_lbl.setFixedSize(width, height)
            self._logo_lbl.setPixmap(out)
            self._logo_lbl.setToolTip(self._title_lbl.text())
            self._logo_slot.setVisible(True)
            self._title_lbl.setVisible(False)

        # Fetch at 4x the logical slot: source logos carry transparent padding/halo
        # that fitted_logo crops away, so the visible artwork needs extra pixels to
        # stay sharp on HiDPI displays.
        self._logo_req = images.get(src, (self.LOGO_MAX_W * 4, self.LOGO_MAX_H * 4), _apply, mode=FIT, owner=self)

    def _set_banner(self, src: str) -> None:
        if src == self._banner_src:
            return
        self._banner_src = src
        self._banner_pix = None
        self._banner_cache = (0, None)
        self.banner_changed.emit()
        if not src:
            return

        def _apply(pix, _src=src):
            if _src == self._banner_src and not pix.isNull():
                self._banner_pix = pix
                self.banner_changed.emit()

        images.get(src, (1920, 1080), _apply, mode=FIT, owner=self)

    def banner_for(self, width: int):
        pix = self._banner_pix
        if pix is None or width <= 0:
            return None
        if self._banner_cache[0] != width:
            from PySide6.QtGui import QImage, QLinearGradient, QPainter

            pix = QPixmap(pix)
            pix.setDevicePixelRatio(1.0)
            scaled = pix.scaledToWidth(width, Qt.TransformationMode.SmoothTransformation)
            img = scaled.copy(0, 0, width, min(scaled.height(), 900)).toImage()
            img = img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
            fade = QLinearGradient(0, 0, 0, img.height())
            for pos, alpha in ((0.0, 215), (0.16, 130), (0.38, 45), (0.6, 0)):
                fade.setColorAt(pos, QColor(0, 0, 0, alpha))
            painter = QPainter(img)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
            painter.fillRect(img.rect(), fade)
            painter.end()
            self._banner_cache = (width, QPixmap.fromImage(img))
        return self._banner_cache[1]

    def set_top_inset(self, px: int) -> None:
        self._content_layout.setContentsMargins(0, px, 20, 40)

    def banner_offset(self) -> int:
        return self._scroll.verticalScrollBar().value()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.banner_changed.emit()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self.banner_changed.emit()

    def _on_steam_error(self, _error, gen: int) -> None:
        if not _qt_is_valid(self) or gen != self._steam_gen:
            return
        self._steam_widget.show_no_match(enabled=True)
        self._update_steam_host()

    def _apply_steam_artwork(self, enrichment) -> None:
        entry = self._current_entry
        details = self._current_details
        fitgirl_art = bool(
            (entry is not None and (getattr(entry, 'poster_path', None) or getattr(entry, 'poster_url', None)))
            or (details is not None and (getattr(details, 'cover_path', None) or getattr(details, 'cover_url', None)))
        )
        if not fitgirl_art:
            art = getattr(enrichment, 'artwork', None) or {}
            src = art.get('poster') or art.get('hero') or art.get('banner') or art.get('capsule')
            if src:
                self._show_cover(str(src), self._title_lbl.text())
        if details is None:
            return
        base = list(details.screenshot_urls or ())
        if not any(not u.startswith('video::') for u in base):
            urls = base + list(enrichment.screenshots or ())
            if urls:
                self._gallery.set_urls(urls)
                self._gallery.setVisible(True)

    def _queue_manual_steam(self, appid: int) -> None:
        entry = self._current_entry
        if entry is None:
            return
        self._steam_gen += 1
        gen = self._steam_gen
        self._steam_widget.set_loading()
        self._update_steam_host()
        from src.core.worker import submit

        def _task():
            from src.core.repacks import enrichment as service

            return service.set_manual_match(entry, appid)

        submit(_task, on_done=lambda result, g=gen: self._on_steam_ready(result, g),
               on_error=lambda error, g=gen: self._on_steam_error(error, g),
               owner=self, key=f'steam:manual:{appid}:{entry.url}')

    def _on_steam_refresh(self) -> None:
        entry = self._current_entry
        if entry is None:
            return
        self._steam_gen += 1
        gen = self._steam_gen
        self._steam_widget.set_loading()
        self._update_steam_host()
        try:
            from src.core.repacks import enrichment as service

            service.refresh_enrichment(
                entry, owner=self,
                on_done=lambda result, g=gen: self._on_steam_ready(result, g),
                on_error=lambda error, g=gen: self._on_steam_error(error, g))
        except Exception:
            self._on_steam_error(None, gen)

    def _on_steam_change_match(self) -> None:
        entry = self._current_entry
        if entry is None:
            return
        title = (self._parsed_title.clean if self._parsed_title is not None else '') or entry.title
        dialog = SteamMatchDialog(title, self.window())
        try:
            if dialog.exec():
                appid = dialog.selected_appid()
                if appid:
                    self._queue_manual_steam(int(appid))
        finally:
            dialog.deleteLater()

    def _on_steam_clear_match(self) -> None:
        entry = self._current_entry
        if entry is None:
            return
        self._steam_gen += 1
        self._steam_enrichment = None
        try:
            from src.core.repacks import enrichment as service

            service.clear_match(entry)
        except Exception:
            logger.debug('Could not clear Steam match', exc_info=True)
        self._steam_widget.show_no_match(enabled=True)
        self._sync_steam_extras()
        self._update_steam_host()

    def show_loading(self, entry: RepackEntry) -> None:
        self._current_details = None
        self._current_entry = entry
        self._bookmark_btn.setVisible(False)
        self._steam_btn.setVisible(False)
        self._set_banner('')
        self._set_logo('')
        self._steam_desc_html = ''
        self._source_desc_html = ''
        self._is_announcement = False
        self._apply_clean_title(entry.title)
        self._set_version((getattr(entry, 'extra', None) or {}).get('current_version'))
        self._begin_steam(entry)
        self._raw_intro_text = ''
        self._apply_desc_style()
        self._desc_lbl.setText('')
        self._busy.set_active(True)
        self._steam_desc.release()
        self._steam_desc.setVisible(False)
        self._desc_lbl.setVisible(True)
        self._clear_sections()
        self._meta_extra = {}
        self._clear_meta()
        self._clear_tags()
        self._gallery.clear()
        self._gallery.setVisible(False)
        self._site_link_btn.setVisible(False)
        self._download_action.set_accent_color(None)
        self._download_action.setVisible(True)
        cover_src = entry.poster_path or entry.poster_url or None
        if not cover_src and self._steam_enrichment is not None:
            art = getattr(self._steam_enrichment, 'artwork', None) or {}
            cover_src = art.get('poster') or art.get('hero') or art.get('banner') or art.get('capsule')
        cover_src = cover_src or getattr(entry, 'steam_poster', '') or None
        self._show_cover(cover_src, entry.title)

    def show_details(self, details: RepackDetails) -> None:
        self._busy.set_active(False)
        self._current_details = details
        self._download_action.set_details(details)
        self._apply_clean_title(details.title)
        self._set_version((details.extra or {}).get('current_version'))
        self._update_bookmark_button()
        if details.url:
            self._site_link_btn.setUrl(details.url)
        sections = _split_description_sections(details.description)
        self._clear_sections()
        self._clear_meta()
        self._clear_tags()
        intro_text = ''
        extra_sections = []
        for heading, body in sections:
            if not heading:
                intro_text = (intro_text + '\n\n' + body).strip() if intro_text else body
            else:
                extra_sections.append((heading, body))
        intro_text, trailing_compat_note = _extract_trailing_backwards_compat(intro_text)
        if trailing_compat_note:
            for i, (heading, body) in enumerate(extra_sections):
                if heading.strip().lower() == 'backwards compatibility':
                    merged = (body + '\n\n' + trailing_compat_note).strip() if body else trailing_compat_note
                    extra_sections[i] = (heading, merged)
                    break
            else:
                extra_sections.append(('Backwards Compatibility', trailing_compat_note))
        extra = dict(details.extra or {})
        self._source_desc_html = extra.pop('description_html', '')
        if not self._source_desc_html:
            intro_text, moved_groups = _peel_list_groups(intro_text)
            extra_sections.extend(moved_groups)
        self._raw_intro_text = intro_text
        self._apply_desc_text()
        game_features_text = extra.get('game_features')
        if game_features_text:
            extra_sections.append((tr('repacks.game_features', 'Features'), game_features_text))
        system_requirements_text = extra.get('system_requirements')
        if system_requirements_text:
            extra_sections.append((tr('repacks.system_requirements'), system_requirements_text))
        is_announcement = bool(extra.pop('is_announcement', False))
        self._is_announcement = is_announcement
        if is_announcement and self._steam_widget is not None:
            self._steam_gen += 1
            self._steam_enrichment = None
            self._steam_widget.clear()
            self._update_steam_host()
        self._sync_steam_extras()
        self._download_action.setVisible(not is_announcement)
        self._site_link_btn.setVisible(bool(details.url) and (not is_announcement))
        self._apply_desc_style()
        if details.size_info:
            extra.setdefault('repack_size', details.size_info)
        self._meta_extra = extra
        self._fill_meta()
        genres_raw = extra.get('genres', '')
        seen_tags: set[str] = set()
        genre_tags: list[str] = []
        for g in genres_raw.split(','):
            g = g.strip()
            key = g.lower()
            if g and key not in seen_tags:
                seen_tags.add(key)
                genre_tags.append(g)
        self._tags_header.setVisible(bool(genre_tags))
        self._tags_container.setVisible(bool(genre_tags))
        for tag_text in genre_tags:
            pill = make_tag_pill(tag_text, self._tags_container, on_click=self.tag_requested.emit if self._tags_clickable else None)
            pill.adjustSize()
            self._tags_layout.addWidget(pill)
            self._tag_widgets.append(pill)
        if genre_tags:
            _after_paint(self._tags_layout.update)
        self._sections_header.setVisible(bool(extra_sections) or bool(extra.get('repack_features')) or bool(extra.get('game_updates_html')))
        game_updates_html = extra.pop('game_updates_html', '')
        if game_updates_html:
            self._add_section(tr('repacks.game_updates'), html=render_game_updates_html(game_updates_html))
        repack_features_text = extra.pop('repack_features', '')
        if repack_features_text:
            extra_sections = [(h or tr('repacks.repack_features'), b)
                              for h, b in _split_description_sections(repack_features_text)] + extra_sections
        for heading, body in _merge_sections(extra_sections):
            if heading.strip().lower() == 'backwards compatibility':
                heading = tr('repacks.backwards_compatibility')
            self._add_section(heading, text=body)

        keep = bool(details.cover_url) and details.cover_url == self._cover_src
        self._show_cover(self._cover_src if keep else details.cover_path or details.cover_url, details.title)
        self._gallery.set_urls(details.screenshot_urls)
        if self._steam_enrichment is not None:
            self._apply_steam_artwork(self._steam_enrichment)

    def _fill_meta(self) -> None:
        self._clear_meta()
        extra = dict(self._meta_extra)
        enrichment = self._steam_enrichment
        if enrichment is not None and not self._is_announcement:
            if enrichment.release_date:
                extra['released'] = enrichment.release_date
            if enrichment.metacritic:
                extra['metacritic'] = str(enrichment.metacritic)
        row = 0
        col = 0
        for key, label in self._META_LABELS:
            value = extra.get(key)
            if not value:
                continue
            field = MetaField(label, value)
            span = 2 if len(value) > 28 else 1
            if span == 2 and col == 1:
                row += 1
                col = 0
            self._meta_grid.addWidget(field, row, col, 1, span)
            self._meta_widgets.append(field)
            col += span
            if col >= 2:
                col = 0
                row += 1

    def _add_section(self, heading: str, text: str | None=None, html: str | None=None) -> None:
        section = CollapsibleSection(heading, expanded=self._expanded_state.get(heading, False))
        if html is not None:
            section.set_body_html(html)
        else:
            section.set_body_text(text or '')
        section.toggled.connect(lambda is_open, h=heading: self._expanded_state.__setitem__(h, is_open))
        self._sections_col.insertWidget(self._sections_insert_index, section)
        self._section_widgets.append(section)
        self._sections_insert_index += 1

    def show_error(self, message: str) -> None:
        self._busy.set_active(False)
        self._clear_sections()
        self._clear_meta()
        self._clear_tags()
        self._gallery.clear()
        self._gallery.setVisible(False)
        self._source_desc_html = ''
        self._set_version('')
        self._steam_desc.setVisible(False)
        self._desc_lbl.setVisible(True)
        self._desc_lbl.setText(tr('repacks.failed_to_load', message=message))

    def pause_media(self) -> None:
        self._gallery.pause_videos()

    def _clear_sections(self) -> None:
        self._sections_insert_index = self._sections_col.indexOf(self._sections_header) + 1
        for section in self._section_widgets:
            self._sections_col.removeWidget(section)
            section.deleteLater()
        self._section_widgets.clear()

    def _show_cover(self, src: str | None, title: str) -> None:
        if not src:
            self._cover_src = None
            self._cancel_cover()
            self._show_cover_fallback(title)
            return
        self._cover_lbl.setVisible(True)
        self._cover_fallback.setVisible(False)

        def _accent(colors):
            if _qt_is_valid(self) and src == self._cover_src and colors:
                self._download_action.set_accent_color(colors[0])

        if src == self._cover_src:
            images.dominant(src, _accent, owner=self)
            return
        self._cover_src = src
        self._cancel_cover()
        gen = self._cover_gen
        size = (self.COVER_WIDTH, self.COVER_HEIGHT)
        _stop_previous_movie(self._cover_lbl)

        def _apply(pix):
            if gen != self._cover_gen or not _qt_is_valid(self):
                return
            if pix.isNull():
                self._show_cover_fallback(title)
                return
            self._cover_lbl.setImage(pix)
            self._cover_lbl.setFixedSize(pix.deviceIndependentSize().toSize())
            self._cover_action_area.setFixedWidth(self._cover_lbl.width())
            self._cover_lbl.set_interactive(True)

        hit = images.peek(src, size, FIT)
        if hit is not None and not hit.isNull():
            _apply(hit)
        else:
            self._show_cover_fallback(title)
            self._cover_token = images.get(src, size, _apply, mode=FIT, owner=self)
        images.dominant(src, _accent, owner=self)

    def _enlarge_cover(self) -> None:
        src = self._cover_src
        if not src:
            return
        title = self._title_lbl.text() if hasattr(self, '_title_lbl') else ''
        self._cover_lbl.view(src, title)

    def _show_cover_fallback(self, title: str) -> None:
        w, h = self.COVER_WIDTH, self.COVER_HEIGHT
        pix = QPixmap(w * 2, h * 2)
        pix.setDevicePixelRatio(2.0)
        pix.fill(Qt.GlobalColor.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        path = QPainterPath()
        path.addRoundedRect(0, 0, w, h, 10, 10)
        p.fillPath(path, QColor(255, 255, 255, 36) if isDarkTheme() else QColor(0, 0, 0, 36))
        icon = themed_icon('repacks.detail_cover_fallback', FluentIcon.GAME, size=48, color=_body_text_color()).pixmap(48, 48)
        text = QRect(20, h // 2 + 8, w - 40, h // 2 - 20)
        p.setPen(to_color(palette().get('primary_text', '#ffffff'), '#ffffff'))
        f = p.font()
        f.setPixelSize(13)
        p.setFont(f)
        br = p.boundingRect(text, int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap), title or '')
        top = (h - 48 - 10 - br.height()) // 2
        p.drawPixmap(QPoint((w - 48) // 2, top), icon)
        p.drawText(QRect(20, top + 58, w - 40, br.height() + 4), int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap), title or '')
        p.end()
        _stop_previous_movie(self._cover_lbl)
        self._cover_lbl.set_interactive(False)
        self._cover_lbl.setImage(pix)
        self._cover_lbl.setFixedSize(w, h)
        self._cover_action_area.setFixedWidth(w)
        self._cover_fallback.setVisible(False)
        self._cover_lbl.setVisible(True)

    def _cancel_cover(self) -> None:
        self._cover_gen += 1
        if self._cover_token:
            images.cancel(self._cover_token)
            self._cover_token = 0

def _fade_in_widget(widget, duration_ms: int = 140, owner=None, slot: str = "_fade_anim") -> None:
    if not animations_enabled():
        prev = getattr(owner, slot, None) if owner is not None else None
        if prev is not None:
            with suppress(Exception):
                prev.stop()
            if owner is not None:
                with suppress(Exception):
                    setattr(owner, slot, None)
        try:
            if widget is not None and _qt_is_valid(widget) and isinstance(
                    widget.graphicsEffect(), QGraphicsOpacityEffect):
                widget.setGraphicsEffect(None)
        except Exception:
            logger.debug('Ignored exception', exc_info=True)
        return
    try:
        prev = getattr(owner, slot, None) if owner is not None else None
        if prev is not None:
            try:
                target = getattr(prev, "_fade_target", None)
                effect = getattr(prev, "_fade_effect", None)
                prev.stop()
                if target is not None and _qt_is_valid(target):
                    try:
                        if effect is not None and target.graphicsEffect() is effect:
                            target.setGraphicsEffect(None)
                    except RuntimeError:
                        pass
            except Exception:
                logger.debug('Ignored exception', exc_info=True)
            if owner is not None:
                try:
                    setattr(owner, slot, None)
                except Exception:
                    logger.debug('Ignored exception', exc_info=True)
        if widget is None or not _qt_is_valid(widget) or not widget.isVisible():
            return
        effect = QGraphicsOpacityEffect(widget)
        effect.setOpacity(0.0)
        widget.setGraphicsEffect(effect)
        anim = QPropertyAnimation(effect, b"opacity", owner if owner is not None else widget)
        anim.setDuration(max(1, int(duration_ms)))
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim._fade_target = widget
        anim._fade_effect = effect

        def _cleanup() -> None:
            try:
                if _qt_is_valid(widget) and widget.graphicsEffect() is effect:
                    widget.setGraphicsEffect(None)
            except RuntimeError:
                pass
            if owner is not None and getattr(owner, slot, None) is anim:
                try:
                    setattr(owner, slot, None)
                except Exception:
                    logger.debug('Ignored exception', exc_info=True)

        anim.finished.connect(_cleanup)
        if owner is not None:
            try:
                setattr(owner, slot, anim)
            except Exception:
                logger.debug('Ignored exception', exc_info=True)
        anim.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)
    except Exception:
        try:
            if widget is not None and _qt_is_valid(widget):
                widget.setGraphicsEffect(None)
        except Exception:
            logger.debug('Ignored exception', exc_info=True)


class _CollectionsView(QAbstractScrollArea):
    opened = Signal(object)
    near_bottom = Signal()
    _got = Signal(str, object)
    _NEAR_BOTTOM_THRESHOLD_PX = 600
    _M, _G, _W, _H, _SK, _R, _LIFT, _PRESS = 24, 18, 420, 200, 12, 8, 8, 5
    _IN, _OUT, _COVER = 0.32, 0.16, 0.3
    _pool = ThreadPoolExecutor(4)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFrameShape(QAbstractScrollArea.Shape.NoFrame)
        self.setStyleSheet('background: transparent;')
        self.viewport().setMouseTracking(True)
        self.verticalScrollBar().setSingleStep(48)
        self._items, self._keys, self._pix, self._wait, self._hot, self._down, self._lift = [], set(), {}, set(), -1, -1, {}
        self._born, self._shown, self._ghost, self._end = {}, {}, None, 0.0
        self._tick = QTimer(self, interval=16, timeout=self._step)
        self._got.connect(self._store)
        self.verticalScrollBar().valueChanged.connect(self._scrolled)

    def _fx(self, until: float) -> None:
        self._end = max(self._end, until)
        if not self._tick.isActive():
            self._tick.start()

    def clear(self) -> None:
        if self._items and animations_enabled():
            self._ghost = (self._items, self.verticalScrollBar().value(), _now())
            self._fx(_now() + self._OUT)
        self._items, self._keys, self._hot, self._down = [], set(), -1, -1
        self._lift.clear()
        self._sync()

    def add(self, entries) -> None:
        fresh = [e for e in entries if e.url not in self._keys]
        now = _now()
        if animations_enabled():
            for k, e in enumerate(fresh):
                self._born[e.url] = now + min(k, 12) * 0.04
            self._fx(now + min(len(fresh), 12) * 0.04 + self._IN)
        self._keys.update(e.url for e in fresh)
        self._items += fresh
        self._sync()

    def _cols(self) -> int:
        return max(1, (self.viewport().width() - 2 * self._M + self._G) // (self._W + self._G))

    def _rect(self, i: int) -> QRectF:
        c = self._cols()
        w = (self.viewport().width() - 2 * self._M - (c - 1) * self._G) / c
        return QRectF(self._M + i % c * (w + self._G), self._M + i // c * (self._H + self._G), w, self._H)

    def _sync(self) -> None:
        rows = -(-len(self._items) // self._cols())
        bar = self.verticalScrollBar()
        bar.setRange(0, max(0, 2 * self._M + rows * (self._H + self._G) - self._G - self.viewport().height()) if rows else 0)
        bar.setPageStep(self.viewport().height())
        self.viewport().update()

    def _scrolled(self, v: int) -> None:
        self.viewport().update()
        if self.verticalScrollBar().maximum() - v <= self._NEAR_BOTTOM_THRESHOLD_PX:
            self.near_bottom.emit()

    def _at(self, pos) -> int:
        y = pos.y() + self.verticalScrollBar().value()
        row = int((y - self._M) // (self._H + self._G))
        for i in range(max(0, row) * self._cols(), min(len(self._items), (row + 1) * self._cols())):
            if self._rect(i).contains(pos.x(), y):
                return i
        return -1

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._sync()

    def _goal(self, i: int) -> float:
        return (self._PRESS if i == self._down else self._LIFT) if i == self._hot else 0.0

    def _kick(self) -> None:
        if not animations_enabled():
            self._lift = {i: g for i in {*self._lift, self._hot} if (g := self._goal(i))}
            self.viewport().update()
        elif not self._tick.isActive():
            self._tick.start()

    def _step(self) -> None:
        busy = False
        for i in {*self._lift, self._hot}:
            now, goal = self._lift.get(i, 0.0), self._goal(i)
            now += (goal - now) * 0.35
            now = goal if abs(goal - now) < 0.4 else now
            busy = busy or now != goal
            if now:
                self._lift[i] = now
            else:
                self._lift.pop(i, None)
        self.viewport().update()
        if not busy and _now() >= self._end:
            self._tick.stop()

    def mouseMoveEvent(self, e) -> None:
        i = self._at(e.position().toPoint())
        if i != self._hot:
            if i >= 0:
                play_sfx('hover')
            self._hot = i
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if i >= 0 else Qt.CursorShape.ArrowCursor)
            self._kick()

    def leaveEvent(self, e) -> None:
        self._hot = self._down = -1
        self._kick()

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._down = self._at(e.position().toPoint())
            self._kick()

    def mouseReleaseEvent(self, e) -> None:
        i, self._down = self._at(e.position().toPoint()), -1
        self._kick()
        if e.button() == Qt.MouseButton.LeftButton and i >= 0 and i == self._hot:
            play_sfx('click')
            self.opened.emit(self._items[i])

    def _fetch(self, url: str) -> None:
        if url not in self._wait:
            self._wait.add(url)
            self._pool.submit(self._load, url)

    def _load(self, url: str) -> None:
        try:
            from src.core.repacks.base import http_get
            img = QImage.fromData(http_get(url, timeout=10).content)
        except Exception:
            img = QImage()
        with suppress(RuntimeError):
            self._got.emit(url, img)

    def _store(self, url: str, img) -> None:
        if not img.isNull():
            self._pix[url] = QPixmap.fromImage(img.scaledToHeight(min(img.height(), self._H * 2), Qt.TransformationMode.SmoothTransformation))
            if animations_enabled():
                self._shown[url] = _now()
                self._fx(_now() + self._COVER)
            self.viewport().update()

    def paintEvent(self, _) -> None:
        p = QPainter(self.viewport())
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform | QPainter.RenderHint.TextAntialiasing)
        off, h, accent = self.verticalScrollBar().value(), self.viewport().height(), themeColor()
        now = _now()
        if self._ghost:
            items, goff, t0 = self._ghost
            k = (now - t0) / self._OUT
            if k >= 1:
                self._ghost = None
            else:
                p.setOpacity(1 - k)
                for i, e in enumerate(items):
                    r = self._rect(i).translated(0, -goff)
                    if r.bottom() >= 0 and r.top() <= h:
                        self._card(p, e, r, accent, now)
        for i, e in enumerate(self._items):
            r = self._rect(i).translated(0, -off - round(self._lift.get(i, 0.0)))
            if r.bottom() >= 0 and r.top() <= h:
                k = min(1.0, max(0.0, (now - self._born.get(e.url, 0.0)) / self._IN))
                k = 1 - (1 - k) ** 3
                p.setOpacity(k)
                self._card(p, e, r.translated(0, (1 - k) * 14), accent, now)
        p.setOpacity(1)

    def _card(self, p, e, r, accent, now) -> None:
        sk, rad = self._SK, self._R
        shape = QPainterPath()
        shape.addRoundedRect(r, rad, rad)
        p.save()
        p.setClipPath(shape)
        p.fillRect(r, _grid_colors()[2])
        urls = (e.extra or {}).get('covers') or ([e.poster_url] if e.poster_url else [])
        n = len(urls)
        sw = r.width() / max(n, 1)
        for k, u in enumerate(urls):
            xa, xb = r.left() + k * sw, r.left() + (k + 1) * sw
            lo, hi = (sk if k else 0), (sk if k < n - 1 else 0)
            pm = self._pix.get(u)
            if pm is None:
                self._fetch(u)
                continue
            poly = QPainterPath()
            poly.addPolygon(QPolygonF([QPointF(xa + lo, r.top()), QPointF(xb + hi, r.top()), QPointF(xb - hi, r.bottom()), QPointF(xa - lo, r.bottom())]))
            poly.closeSubpath()
            t = QRectF(xa - sk, r.top(), sw + 2 * sk, r.height())
            w, ht = pm.width(), pm.height()
            cw, ch = min(w, ht * t.width() / t.height()), min(ht, w * t.height() / t.width())
            p.save()
            p.setClipPath(poly, Qt.ClipOperation.IntersectClip)
            base = p.opacity()
            p.setOpacity(base * min(1.0, (now - self._shown.get(u, 0.0)) / self._COVER))
            p.drawPixmap(t, pm, QRectF((w - cw) / 2, (ht - ch) / 2, cw, ch))
            p.restore()
        g = QLinearGradient(0, r.top(), 0, r.bottom())
        g.setColorAt(0.2, QColor(0, 0, 0, 0))
        g.setColorAt(1, QColor(0, 0, 0, 200))
        p.fillRect(r, g)
        p.restore()
        f = QFont(self.font())
        f.setPixelSize(16)
        f.setWeight(QFont.Weight.DemiBold)
        p.setFont(f)
        p.setPen(QColor(255, 255, 255))
        box = QRectF(r.left() + 16, r.bottom() - 54, r.width() - 32, 22)
        left = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        p.drawText(box, left, QFontMetrics(f).elidedText(e.title, Qt.TextElideMode.ElideRight, int(box.width())))
        f.setPixelSize(12)
        f.setWeight(QFont.Weight.Normal)
        p.setFont(f)
        count = (e.extra or {}).get('count') or e.meta_text or ''
        meta = (count + '  \u00b7  ') if count else ''
        row = QRectF(box.left(), r.bottom() - 32, box.width(), 18)
        p.setPen(QColor(255, 255, 255, 190))
        p.drawText(row, left, meta)
        p.setPen(accent)
        p.drawText(row.adjusted(QFontMetrics(f).horizontalAdvance(meta), 0, 0, 0), left, tr('repacks.browse', default='Browse') + ' \u2192')


class SourceTab(MediaPageBase):
    _FADE_MS = 140
    tag_set_requested = Signal(list)
    tags_confirmed = Signal(list)
    tags_retry = Signal(list)
    random_busy = Signal(bool)

    def __init__(self, source_key: str, source_name: str, manager: DownloadManager, parent=None):
        super().__init__(parent)
        self._source_key = source_key
        self._source_name = source_name
        self.setStyleSheet('background: transparent;')
        self._current_page = 0
        self._has_more = True
        self._is_loading = False
        self._loaded_once = False
        self._search_query = ''
        self._list_key: str | None = None
        if source_key in _TAG_SOURCES:
            pink_paw_store().request(source_key)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 12, 0, 0)
        layout.setSpacing(8)
        self._tag_bar = QWidget(self)
        self._tag_bar.setStyleSheet('background: transparent;')
        tag_row = QHBoxLayout(self._tag_bar)
        tag_row.setContentsMargins(24, 0, 24, 0)
        tag_row.setSpacing(8)
        self._tag_hint = CaptionLabel(tr('repacks.tag_showing'))
        self._tag_hint.setStyleSheet(f'font-weight: 400; color: {_muted_text_color()}; background: transparent;')
        register_theme_refresh(self._tag_hint, lambda: self._tag_hint.setStyleSheet(
            f'font-weight: 400; color: {_muted_text_color()}; background: transparent;'))
        self._tag_pills = QHBoxLayout()
        self._tag_pills.setContentsMargins(0, 0, 0, 0)
        self._tag_pills.setSpacing(6)
        self._tag_note = CaptionLabel('')
        self._tag_note.setStyleSheet(f'font-weight: 400; color: {_muted_text_color()}; background: transparent;')
        self._tag_note.setVisible(False)
        self._tag_seq = 0
        self._excl_ready = False
        self._excl_loading = False
        self._excl_urls: set = set()
        self._raw_entries: list = []
        self._found: list = []
        adult_store().changed.connect(self._apply_filter)
        self._excl_timer_on = False
        self._tag_pool: list = []
        self._tag_pool_loading = False
        self._tag_open_pending = False
        if source_key in _TAG_SOURCES or source_key in _GENRE_SOURCES:
            QTimer.singleShot(2500, lambda: self._load_tag_pool(True) if _qt_is_valid(self) else None)
        self._tag_add = TransparentToolButton(FluentIcon.ADD)
        apply_tool_button_theme(self._tag_add)
        self._tag_add.setFixedSize(24, 24)
        self._tag_add.setIconSize(QSize(12, 12))
        self._tag_add.setToolTip(tr('repacks.tag_add_tooltip'))
        self._tag_add.clicked.connect(lambda _c=False: self._open_tag_menu())
        tag_row.addWidget(self._tag_hint)
        tag_row.addLayout(self._tag_pills)
        tag_row.addWidget(self._tag_add)
        tag_row.addWidget(self._tag_note)
        tag_row.addStretch(1)
        self._tag_bar.setVisible(False)
        layout.addWidget(self._tag_bar)
        self._suggest_bar = QWidget(self)
        self._suggest_bar.setStyleSheet('background: transparent;')
        self._suggest_row = QHBoxLayout(self._suggest_bar)
        self._suggest_row.setContentsMargins(24, 0, 24, 0)
        self._suggest_row.setSpacing(8)
        self._suggest_bar.setVisible(False)
        self._last_tag_query: list = []
        self._random_token = 0
        self._random_task_id = None
        self._last_random = None
        layout.addWidget(self._suggest_bar)
        self._status_lbl = CaptionLabel('')
        self._status_lbl.setContentsMargins(24, 0, 24, 0)
        self._status_lbl.setVisible(False)
        self._status_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._status_lbl)
        self._stack = QStackedWidget()
        grid_page = QWidget()
        grid_page_layout = QVBoxLayout(grid_page)
        grid_page_layout.setContentsMargins(0, 0, 0, 0)
        grid_page_layout.setSpacing(20)
        grid_row = QWidget()
        self._grid_row = grid_page
        grid_row_layout = QHBoxLayout(grid_row)
        grid_row_layout.setContentsMargins(0, 0, 0, 0)
        grid_row_layout.setSpacing(24)
        carousel = PopularCarousel()
        self._grid = PosterGrid(
            self, header=carousel, subtitle_fn=_source_subtitle, colors_fn=_grid_colors,
            title_attr='display_title', cover_attrs=('poster_path', 'poster_url', 'poster_fallback', 'steam_poster'),
            show_caption=_titles_enabled(), meta_fn=_entry_meta_text, search_fn=_entry_search_text, badge_fn=_entry_badges,
            fallback_icon_fn=lambda: themed_icon('repacks.card_fallback', FluentIcon.GAME, size=48, color=_body_text_color()))
        self._caption_on = _titles_enabled()
        pink_paw_store().changed.connect(self._grid.viewport().update)
        pink_paw_store().changed.connect(carousel.refresh_badges)
        register_theme_refresh(self, self._on_badge_theme)
        self._grid.context_requested.connect(self._show_grid_menu)
        self._grid.poster_clicked.connect(self._show_details)
        self._grid.download_requested.connect(self.open_details_and_download)
        self._grid.near_bottom.connect(self._on_near_bottom)
        self._grid.hovered.connect(self._on_grid_hover)
        self._grid.visible_changed.connect(self._on_visible_changed)
        carousel.hovered.connect(self._on_grid_hover)
        carousel.context_requested.connect(self._show_grid_menu)
        grid_row_layout.addWidget(self._grid, 1)
        self._coll = _CollectionsView(self)
        self._coll.hide()
        self._coll.opened.connect(self._show_details)
        self._coll.near_bottom.connect(self._on_near_bottom)
        grid_row_layout.addWidget(self._coll, 1)
        self._busy_ring = BusyRing(self._grid)
        grid_page_layout.addWidget(grid_row, 1)
        self._retry_bar = QWidget()
        retry_bar_layout = QHBoxLayout(self._retry_bar)
        retry_bar_layout.setContentsMargins(0, 4, 0, 0)
        retry_bar_layout.addStretch(1)
        self._retry_btn = PushButton(self._safe_tr('repacks.retry_loading', 'Retry loading more'))
        self._retry_btn.clicked.connect(self._on_retry_clicked)
        retry_bar_layout.addWidget(self._retry_btn)
        retry_bar_layout.addStretch(1)
        self._retry_bar.setVisible(False)
        grid_page_layout.addWidget(self._retry_bar)
        self._stack.addWidget(grid_page)
        layout.addWidget(self._stack, 1)
        self._details = RepackDetailsView(manager, source_key, self)
        self._details.back_requested.connect(self._show_grid)
        self._stack.addWidget(self._details)
        self._stack.currentChanged.connect(lambda _i: self._refresh_bars())
        self._latest_task = None
        self._latest_entries: list = []
        self._auto_click_download = False
        self._load_watchdog = QTimer(self)
        self._load_watchdog.setSingleShot(True)
        self._load_watchdog.setInterval(12000)
        self._load_watchdog.timeout.connect(self._on_load_watchdog)
        self._last_fetch_mono = 0.0
        self._stall_retries = 0
        self._active_fetch_task_id = None
        self._search_task_id = None
        self._hover_entry = None
        self._prefetch_queue: list[RepackEntry] = []
        self._prefetch_touched: set[str] = set()
        self._prefetch_inflight = 0
        self._prefetch_dwell = QTimer(self)
        self._prefetch_dwell.setSingleShot(True)
        self._prefetch_dwell.setInterval(400)
        self._prefetch_dwell.timeout.connect(self._prefetch_hovered_details)
        self._stack.setCurrentWidget(grid_page)
        self._load_latest_repacks()

    def _set_busy(self, on: bool) -> None:
        self._busy_ring.set_active(on)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        on = _titles_enabled()
        if on == self._caption_on:
            return
        self._caption_on = on
        grid = self._grid
        setter = getattr(grid, 'set_show_caption', None)
        if setter is not None:
            setter(on)
        else:
            for attr in ('show_caption', '_show_caption'):
                if hasattr(grid, attr):
                    setattr(grid, attr, on)
        grid.refresh()

    def _load_latest_repacks(self, use_cache: bool = True) -> None:
        if self._latest_task is not None:
            if use_cache:
                return
            cancel_task(self._latest_task)
        self._latest_task = fetch_popular_repacks_async(self._source_key, on_done=partial(self._on_latest_repacks_loaded, cached=use_cache),
                                                        use_cache=use_cache)
        QTimer.singleShot(20000, partial(self._expire_latest, self._latest_task))

    def _expire_latest(self, task) -> None:
        if task is not None and self._latest_task is task:
            self._latest_task = None

    def _on_latest_repacks_loaded(self, entries: list, cached: bool = False) -> None:
        self._latest_task = None
        if not _qt_is_valid(self):
            return
        if entries:
            self._latest_entries = self._decorate_entries(entries)
        elif cached:
            self._load_latest_repacks(use_cache=False)
            return
        self._apply_latest()

    def _apply_latest(self) -> None:
        if self._latest_entries and not self._search_query and self._list_key is None:
            self._grid.set_latest_entries(adult_store().visible(self._latest_entries))

    def _decorate_entries(self, entries):
        for entry in entries or ():
            _decorate_repack_entry(entry)
        return entries

    def _repacks_page(self):
        p = self.parent()
        while p is not None:
            if hasattr(p, 'open_detail') and hasattr(p, '_tabs'):
                return p
            p = p.parent()
        return None

    def open_details_and_download(self, entry: RepackEntry) -> None:
        src = getattr(entry, 'source', '') or self._source_key
        if src != self._source_key:
            page = self._repacks_page()
            if page is not None:
                page.open_detail(entry, src, auto_download=True)
                return
        self._pending_auto_download_url = getattr(entry, 'url', None)
        self._auto_click_download = True
        self._show_details(entry)

    def _on_retry_clicked(self) -> None:
        self._retry_bar.setVisible(False)
        self._stall_retries = 0
        self._set_status('')
        self._load_next_page(use_cache=False)

    def _on_load_watchdog(self) -> None:
        if not self._is_loading:
            return
        if self._active_fetch_task_id is not None:
            cancel_task(self._active_fetch_task_id)
            self._active_fetch_task_id = None
        if self._stall_retries >= 3:
            self._is_loading = False
            self._set_busy(False)
            self._set_status(tr('repacks.load_failed_message', message=tr('repacks.timed_out')))
            self._retry_bar.setVisible(True)
            logger.error('Repack page load timed out after %d retries for %s', self._stall_retries, self._source_key)
            return
        self._stall_retries += 1
        logger.warning('Repack page load stalled for %s, retrying (attempt %d)', self._source_key, self._stall_retries)
        self._is_loading = False
        self._has_more = True
        QTimer.singleShot(1200, self._on_stall_retry)

    def _on_stall_retry(self) -> None:
        if not self._search_query:
            self._load_next_page(use_cache=False)

    @staticmethod
    def _safe_tr(key: str, fallback: str) -> str:
        try:
            value = tr(key)
        except Exception:
            return fallback
        if not value or value == key:
            return fallback
        return value

    def shutdown(self) -> None:
        self._has_more = False
        self._load_watchdog.stop()
        self._prefetch_dwell.stop()
        self._prefetch_queue.clear()
        if self._active_fetch_task_id is not None:
            cancel_task(self._active_fetch_task_id)
            self._active_fetch_task_id = None
        try:
            self._details._download_action.shutdown()
        except Exception:
            logger.exception('Failed to shut down file-list thread for %s', self._source_key)

    def load_initial(self) -> None:
        if self._loaded_once:
            return
        self._loaded_once = True
        self._load_next_page(use_cache=True)

    def _show_grid_menu(self, entry, global_pos) -> None:
        menu = _mica_menu(self)
        source = getattr(entry, 'source', '') or ''
        url = getattr(entry, 'url', '')
        marked = bookmark_store().has(source, url)
        act_open = QAction(tr('repacks.open_details'), menu)
        act_dl = QAction(tr('repacks.download').capitalize(), menu)
        act_web = QAction(tr('repacks.open_in_website'), menu)
        act_bm = QAction(tr('repacks.remove_bookmark') if marked else tr('repacks.bookmark_it'), menu)
        act_copy = QAction(tr('repacks.copy_link', default='Copy link'), menu)
        act_copy.setEnabled(bool(url))
        act_copy.triggered.connect(lambda _checked=False: QApplication.clipboard().setText(url))
        act_open.triggered.connect(lambda _checked=False: self._show_details(entry))
        act_dl.triggered.connect(lambda _checked=False: self.open_details_and_download(entry))
        act_web.triggered.connect(lambda _checked=False: open_external_url(url))
        act_bm.triggered.connect(lambda _checked=False: bookmark_store().remove(source, url) if marked else bookmark_store().add_entry(entry))
        for act in (act_open, act_dl, act_web, act_copy, act_bm):
            menu.addAction(act)
        menu.exec(global_pos)

    def filter_grid(self, query: str) -> None:
        query = (query or '').strip()
        if query == self._search_query:
            return
        self._search_query = query
        if not query:
            self._restore_browse_view()
            return


        self._stack.setCurrentWidget(self._grid_row)
        self._grid.set_latest_section_visible(False)
        self._drop_prefetch_queue()
        self._grid.filter_by_title(query)
        self._run_search(query)

    def _run_search(self, query: str, send: str | None=None) -> None:
        if send is None:
            self._search_alts = _tm_variants(query)[1:]
            self._search_fallback = False
        self._search_send = send or query
        self._set_busy(True)
        self._set_status(tr('repacks.searching_for', query=query))
        if self._search_task_id is not None:
            cancel_task(self._search_task_id)
        self._search_task_id = fetch_search_async(self._source_key, send or query, 1, on_done=lambda result, q=query: self._on_search_done(q, result), on_error=lambda message, q=query: self._on_search_error(q, message), use_cache=False)

    def _on_search_done(self, query: str, result) -> None:
        if query != self._search_query:
            return
        self._search_task_id = None
        entries = result.entries
        if self._search_send != query:
            entries = [entry for entry in entries if _tm_contains(query, entry.title or '')]
        alts = getattr(self, '_search_alts', None)
        if not entries and alts:
            self._run_search(query, alts.pop(0))
            return
        if not entries and not getattr(self, '_search_fallback', False):
            fallback = _tm_fallback_query(query)
            if fallback and _tm_fold(fallback) != _tm_fold(query):
                self._search_fallback = True
                self._run_search(query, fallback)
                return
        self._set_busy(False)
        self._grid.set_latest_section_visible(False)
        self._coll.hide()
        self._grid.show()
        self._found = self._decorate_entries(entries)
        self._grid.set_entries(self._visible(self._found))
        self._grid.set_highlight(query)
        self._stack.setCurrentWidget(self._grid_row)
        self._set_status('' if entries else tr('repacks.no_games_matching', query=query))

    def _on_search_error(self, query: str, message: str) -> None:
        if query != self._search_query:
            return
        self._search_task_id = None
        self._set_busy(False)
        if message == '__no_search__':
            self._grid.set_latest_section_visible(False)
            self._grid.filter_by_title(query)
            self._stack.setCurrentWidget(self._grid_row)
            self._set_status('')
            return
        self._stack.setCurrentWidget(self._grid_row)
        self._set_status(tr('repacks.search_failed', message=message))
        logger.error('Repack search failed for %s (%r): %s', self._source_key, query, message)

    def show_global_results(self, query: str, entries: list, loading: bool = False) -> None:
        if self._search_task_id is not None:
            cancel_task(self._search_task_id)
            self._search_task_id = None
        if self._active_fetch_task_id is not None:
            cancel_task(self._active_fetch_task_id)
            self._active_fetch_task_id = None
        self._is_loading = False
        self._has_more = False
        self._search_query = query
        self._search_send = query
        self._drop_prefetch_queue()
        self._set_busy(bool(loading))
        self._grid.set_latest_section_visible(False)
        self._coll.hide()
        self._grid.show()
        self._found = self._decorate_entries(list(entries or []))
        self._grid.set_entries(self._visible(self._found))
        self._grid.set_highlight(query)
        self._stack.setCurrentWidget(self._grid_row)
        if loading and not entries:
            self._set_status(tr('repacks.searching_for', query=query))
        elif not loading and not entries:
            self._set_status(tr('repacks.no_games_matching', query=query))
        else:
            self._set_status('')

    def _restore_browse_view(self) -> None:
        if self._search_task_id is not None:
            cancel_task(self._search_task_id)
            self._search_task_id = None
        self._stack.setCurrentWidget(self._grid_row)
        self._set_status('')
        self._retry_bar.setVisible(False)
        self._grid.set_latest_section_visible(self._list_key is None)
        self._grid.clear()
        self._drop_prefetch_queue()
        self._current_page = 0
        self._raw_entries = []
        self._has_more = True
        self._is_loading = False
        self._loaded_once = False
        self.load_initial()

    def refresh(self) -> None:
        if self._stack.currentWidget() is self._details:
            entry = getattr(self._details, '_current_entry', None)
            if entry is not None:
                self._auto_click_download = False
                self._details.show_loading(entry)
                fetch_details_async(self._source_key, entry, on_done=self._on_details_loaded, on_error=self._on_details_error, use_cache=False)
            return
        if self._search_query:
            page = self._repacks_page()
            all_q = page._parse_all_query(page._search_bar.text()) if page is not None else None
            if all_q is not None:
                if all_q:
                    page._run_global_search(all_q, display_key=self._source_key)
                else:
                    self.filter_grid('')
            else:
                self._run_search(self._search_query)
            return
        from src.core.repacks.base import clear_source_cache
        clear_source_cache(self._source_key)
        if self._active_fetch_task_id is not None:
            cancel_task(self._active_fetch_task_id)
            self._active_fetch_task_id = None
        self._load_watchdog.stop()
        self._is_loading = False
        self._stall_retries = 0
        self._stale_pages = 0
        self._drop_prefetch_queue()
        self._retry_bar.setVisible(False)
        self._set_status('')
        browsing_root = self._list_key is None
        self._grid.set_latest_section_visible(browsing_root)
        self._grid.clear()
        self._current_page = 0
        self._has_more = True
        self._load_next_page(use_cache=False)
        if browsing_root:
            self._load_latest_repacks(use_cache=False)

    def _on_badge_theme(self) -> None:
        _badge_cache.clear()
        carousel = getattr(self._grid, '_header', None)
        if carousel is not None and hasattr(carousel, 'refresh_badges'):
            carousel.refresh_badges()
        self._grid.viewport().update()

    def _on_near_bottom(self) -> None:
        if not _qt_is_valid(self) or not _qt_is_valid(self._grid):
            return
        if self._search_query or not self._has_more or self._is_loading:
            return
        view = self._coll if self._coll.isVisibleTo(self) else self._grid
        bar = view.verticalScrollBar()
        if bar.maximum() - bar.value() > view._NEAR_BOTTOM_THRESHOLD_PX:
            return
        self._load_next_page(use_cache=True)

    def _load_next_page(self, use_cache: bool) -> None:
        if not _qt_is_valid(self):
            return
        if self._is_loading or not self._has_more:
            return
        exc = split_tags((self._list_key or '')[4:].split(','))[1] if (self._list_key or '').startswith('tag:') else []
        is_genre_source = self._source_key in _GENRE_SOURCES
        native_exclude = bool(exc) and (self._source_key in _TAG_EXCLUDE_SOURCES or is_genre_source)
        if native_exclude:
            self._excl_ready = True
            self._excl_loading = False
            self._excl_urls = set()
        elif exc and not self._excl_ready and not self._excl_loading:
            if not self._excl_loading:
                self._excl_start(self._list_key, exc)
        self._is_loading = True
        self._load_watchdog.start()
        if self._current_page == 0:
            self._set_busy(True)
        next_page = self._current_page + 1
        key = self._list_key
        self._fetch_seq = getattr(self, '_fetch_seq', 0) + 1
        done = lambda result, k=key, s=self._fetch_seq: self._on_fetched(k, result, s)
        err = lambda message, k=key, s=self._fetch_seq: self._on_fetch_failed(k, message, s)
        inc, tag_exc = split_tags(key[4:].split(',')) if key and key.startswith('tag:') else ([], [])
        if is_genre_source and key and key.startswith('tag:'):
            names = join_tags(inc, tag_exc)
            self._active_fetch_task_id = fetch_list_async(
                self._source_key, 'genre:' + ','.join(names), next_page, on_done=done, on_error=err, use_cache=use_cache)
        elif inc:
            self._active_fetch_task_id = fetch_tag_async(
                self._source_key, ','.join(inc), next_page, on_done=done, on_error=err,
                use_cache=use_cache, exclude=','.join(exc) if native_exclude else None)
        elif key and key.startswith('tag:'):
            self._active_fetch_task_id = fetch_page_async(
                self._source_key, next_page, on_done=done, on_error=err,
                use_cache=use_cache, exclude=','.join(exc) if native_exclude else None)
        elif key:
            self._active_fetch_task_id = fetch_list_async(self._source_key, key, next_page, on_done=done, on_error=err, use_cache=use_cache)
        else:
            self._active_fetch_task_id = fetch_page_async(self._source_key, next_page, on_done=done, on_error=err, use_cache=use_cache)

    def _excl_start(self, key, names) -> None:
        self._excl_loading = True
        self._excl_inflight = 0
        self._excl_urls = set()
        for name in names:
            cached = _EXCL_CACHE.get((self._source_key, norm_tag(name)))
            if cached is not None:
                self._excl_urls |= cached
                continue
            self._excl_tag_urls = getattr(self, '_excl_tag_urls', {})
            self._excl_tag_urls[name] = set()
            self._excl_lanes = getattr(self, '_excl_lanes', {})
            self._excl_lanes[name] = _EXCL_LANES
            for lane in range(_EXCL_LANES):
                self._excl_fetch(key, name, lane + 1)
        if not self._excl_inflight:
            self._excl_finish(key)

    def _excl_fetch(self, key, name, page) -> None:
        self._excl_inflight += 1
        fetch_tag_async(
            self._source_key, name, page,
            on_done=lambda r, n=name, p=page, k=key: self._excl_page(k, n, p, r),
            on_error=lambda _m, n=name, k=key: self._excl_lane_done(k, n), use_cache=True)

    def _excl_page(self, key, name, page, result) -> None:
        if key != self._list_key or not _qt_is_valid(self):
            return
        self._excl_inflight -= 1
        urls = [e.url for e in result.entries]
        self._excl_tag_urls[name].update(urls)
        self._excl_urls.update(urls)
        self._excl_schedule()
        if urls and result.has_more and page + _EXCL_LANES <= _EXCL_MAX_PAGES:
            self._excl_fetch(key, name, page + _EXCL_LANES)
            return
        self._excl_lane_done(key, name, counted=True)

    def _excl_lane_done(self, key, name, counted=False) -> None:
        if key != self._list_key or not _qt_is_valid(self):
            return
        if not counted:
            self._excl_inflight -= 1
        self._excl_lanes[name] -= 1
        if self._excl_lanes[name] == 0:
            cache_key = (self._source_key, norm_tag(name))
            _EXCL_CACHE.pop(cache_key, None)
            _EXCL_CACHE[cache_key] = set(self._excl_tag_urls[name])
            while len(_EXCL_CACHE) > _EXCL_CACHE_MAX:
                _EXCL_CACHE.pop(next(iter(_EXCL_CACHE)))
        if self._excl_inflight <= 0:
            self._excl_finish(key)

    def _excl_finish(self, key) -> None:
        self._excl_loading = False
        self._excl_ready = True
        self._excl_refilter()

    def _excl_schedule(self) -> None:
        if not self._excl_timer_on:
            self._excl_timer_on = True
            QTimer.singleShot(400, self._excl_refilter)

    def _excl_refilter(self) -> None:
        self._excl_timer_on = False
        if not _qt_is_valid(self) or not self._excl_urls:
            return
        self._apply_filter()

    def _adult_view(self) -> bool:
        key = self._list_key or ''
        if self._search_query:
            return False
        if key.startswith('tag:'):
            from src.core.repacks.base import ADULT_TAG_RE
            return any(ADULT_TAG_RE.search(n) for n in split_tags(key[4:].split(','))[0])
        return key == 'adult'

    def _visible(self, entries) -> list:
        return list(entries) if self._adult_view() else adult_store().visible(entries)

    def _apply_filter(self) -> None:
        source = self._found if self._search_query else [e for e in self._raw_entries if e.url not in self._excl_urls]
        kept = self._visible(source)
        if self._list_key != 'collections' and len(kept) != self._grid.count_entries():
            self._grid.clear()
            self._grid.append_entries(kept)
            if self._search_query:
                self._grid.set_highlight(self._search_query)
        self._apply_latest()

    def _on_fetched(self, list_key, result, seq=None) -> None:
        if list_key != self._list_key or (seq is not None and seq != self._fetch_seq):
            return
        self._on_page_loaded(result)

    def _on_fetch_failed(self, list_key, message: str, seq=None) -> None:
        if list_key != self._list_key or (seq is not None and seq != self._fetch_seq):
            return
        self._on_page_error(message)

    def active_list(self) -> str | None:
        return self._list_key

    def _current_tag_names(self) -> list:
        key = self._list_key or ''
        return [n for n in key[4:].split(',') if n] if key.startswith('tag:') else []

    def _open_tag_menu(self) -> None:
        if self._tag_pool:
            show_tag_menu(self._tag_add, self._tag_pool, self._current_tag_names(), self._on_tag_pick, self._on_tag_exclude)
            return
        self._tag_open_pending = True
        self._load_tag_pool(False)

    def _load_tag_pool(self, low: bool) -> None:
        if self._tag_pool or self._tag_pool_loading:
            return
        self._tag_pool_loading = True
        fetch_all_tags_async(self._source_key, on_done=self._on_tag_pool_loaded, on_error=self._on_tag_pool_failed, low=low)

    def _on_tag_pool_loaded(self, names) -> None:
        self._tag_pool_loading = False
        if not _qt_is_valid(self):
            return
        self._tag_pool = [str(n) for n in names or ()]
        if not self._tag_pool:
            self._tag_pool = list(_GENRE_SOURCES.get(self._source_key, ()))
        if self._tag_open_pending and self._tag_pool and self._tag_bar.isVisible():
            self._open_tag_menu()
        self._tag_open_pending = False

    def _on_tag_pool_failed(self, _message: str) -> None:
        self._tag_pool_loading = False
        self._tag_open_pending = False

    def _on_tag_pick(self, name: str) -> None:
        self.tag_set_requested.emit(toggled_tags(self._current_tag_names(), name))

    def _on_tag_exclude(self, name: str) -> None:
        self.tag_set_requested.emit(toggled_tags(self._current_tag_names(), name, True))

    def _sync_tag_bar(self) -> None:
        key = self._list_key or ''
        on = key.startswith('tag:')
        while self._tag_pills.count():
            item = self._tag_pills.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        self._tag_note.setText('')
        self._tag_note.setVisible(False)
        self._clear_suggestions()
        if on:
            names = [n for n in key[4:].split(',') if n]
            for name in names:
                self._tag_pills.addWidget(make_tag_chip(name, self._tag_bar, self._on_tag_pick))
            inc, exc = split_tags(names)
            self._tag_hint.setText(tr('repacks.tag_showing_all' if len(inc) > 1 else 'repacks.tag_showing') if inc else tr('repacks.tag_hiding'))
        self._tag_bar.setVisible(on and self._bars_allowed())

    def search_tags(self, tags: list) -> None:
        self._leave_details()
        if self._source_key not in _TAG_SOURCES and self._source_key not in _GENRE_SOURCES:
            self._set_status(tr('repacks.tag_unavailable'))
            return
        if not tags:
            self._set_status(tr('repacks.tag_usage'))
            return
        self._tag_seq += 1
        seq = self._tag_seq
        self._last_tag_query = list(tags)
        self._clear_suggestions()
        self._set_busy(True)
        self._set_status(tr('repacks.tag_looking_up'))
        want_inc, want_exc = split_tags(tags)
        self._want_exc = want_exc
        resolve_tags_async(self._source_key, join_tags(want_inc, want_exc),
                           on_done=lambda result, s=seq: self._on_tags_resolved(s, result),
                           on_error=lambda message, s=seq: self._on_tags_lookup_failed(s, message))

    def _on_tags_resolved(self, seq: int, result) -> None:
        if seq != self._tag_seq or not _qt_is_valid(self):
            return
        result = result or {}
        found = [str(t) for t in result.get('tags') or ()]
        missing = [str(t) for t in result.get('missing') or ()]
        suggestions = dict(result.get('suggestions') or {})
        if not found:
            self._set_busy(False)
            names = ', '.join(f'"{m}"' for m in missing) or '?'
            hint = '' if suggestions else ' ' + tr('repacks.tag_check_spelling')
            self._set_status(tr('repacks.tag_not_found', names=names) + hint)
            self._show_suggestions(missing, suggestions)
            return
        if 'inc' in result or 'exc' in result:
            inc = [str(t) for t in result.get('inc') or ()]
            exc = [str(t) for t in result.get('exc') or ()]
        else:
            inc, exc = partition_resolved(found, getattr(self, '_want_exc', []))
        if exc:
            banned = {norm_tag(t) for t in exc}
            inc = [t for t in inc if norm_tag(t) not in banned]
        self.show_list('tag:' + ','.join(join_tags(inc, exc)))
        if missing:
            self._tag_note.setText(tr('repacks.tag_ignored', tags=', '.join(missing)))
            self._tag_note.setVisible(True)
            self._show_suggestions(missing, suggestions)
        self.tags_confirmed.emit(join_tags(inc, exc))

    def _bars_allowed(self) -> bool:
        details = getattr(self, '_details', None)
        return details is None or self._stack.currentWidget() is not details

    def _refresh_bars(self) -> None:
        allowed = self._bars_allowed()
        self._tag_bar.setVisible(allowed and bool(self._current_tag_names()))
        self._suggest_bar.setVisible(allowed and self._suggest_row.count() > 0)

    def _clear_suggestions(self) -> None:
        while self._suggest_row.count():
            item = self._suggest_row.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        self._suggest_bar.setVisible(False)

    def _show_suggestions(self, missing: list, suggestions: dict) -> None:
        self._clear_suggestions()
        shown = False
        for name in missing:
            close = suggestions.get(name) or []
            if not close:
                continue
            hint = CaptionLabel(tr('repacks.tag_did_you_mean', name=name))
            hint.setStyleSheet(f'font-weight: 400; color: {_muted_text_color()}; background: transparent;')
            self._suggest_row.addWidget(hint)
            for label in close[:3]:
                pill = make_tag_pill(label, self._suggest_bar, on_click=lambda t, m=name: self._retry_with(m, t))
                pill.adjustSize()
                self._suggest_row.addWidget(pill)
            shown = True
        if shown:
            self._suggest_row.addStretch(1)
        self._suggest_bar.setVisible(shown and self._bars_allowed())

    def _retry_with(self, missing: str, suggestion: str) -> None:
        def norm(t: str) -> str:
            return re.sub(r'\s+', ' ', t or '').strip().lower()
        query, replaced = [], False
        for t in self._last_tag_query:
            if norm(t.lstrip('-')) == norm(missing):
                query.append(('-' if t.startswith('-') else '') + suggestion)
                replaced = True
            else:
                query.append(t)
        if not replaced:
            query.append(suggestion)
        self.tags_retry.emit(query)


    def surprise_me(self) -> None:
        self._random_token += 1
        token = self._random_token
        if self._random_task_id is not None:
            cancel_task(self._random_task_id)
            self._random_task_id = None
        self.random_busy.emit(True)

        rerolls = [5]

        def _done(entry) -> None:
            if token != self._random_token or not _qt_is_valid(self):
                return
            if entry is not None and rerolls[0] and not adult_store().visible([entry]):
                rerolls[0] -= 1
                self._random_task_id = random_entry_async(self._source_key, self._last_random, on_done=_done, on_error=_fail)
                return
            self._random_task_id = None
            self.random_busy.emit(False)
            if entry is None:
                self._random_notice(tr('repacks.random_empty_title', default='Nothing to pick from'),
                                    tr('repacks.random_empty', default='This source has no games yet.'))
                return
            self._last_random = getattr(entry, 'url', None)
            try:
                self._show_details(_decorate_repack_entry(entry))
            except Exception:
                logger.exception('Failed to open random %s game', self._source_key)

        def _fail(message) -> None:
            if token != self._random_token or not _qt_is_valid(self):
                return
            logger.error('%s random pick error: %s', self._source_key, message)
            self._random_task_id = None
            self.random_busy.emit(False)
            self._random_notice(tr('repacks.random_failed_title', default="Couldn't pick a game"),
                                tr('repacks.random_failed', default='Nothing came back this time. Try again in a moment.'))

        try:
            self._random_task_id = random_entry_async(self._source_key, self._last_random, on_done=_done, on_error=_fail)
        except Exception as exc:
            _fail(str(exc))

    def cancel_random(self) -> None:
        self._random_token += 1
        if self._random_task_id is not None:
            cancel_task(self._random_task_id)
            self._random_task_id = None
        self.random_busy.emit(False)

    def _random_notice(self, title: str, content: str) -> None:
        InfoBar.warning(title=title, content=content, orient=Qt.Orientation.Horizontal, isClosable=True,
                        position=InfoBarPosition.TOP_RIGHT, duration=3000, parent=self.window())

    def _on_tags_lookup_failed(self, seq: int, message: str) -> None:
        if seq != self._tag_seq or not _qt_is_valid(self):
            return
        self._set_busy(False)
        self._set_status(tr('repacks.tag_lookup_failed', message=message))

    def _leave_details(self) -> None:
        self._auto_click_download = False
        self._pending_auto_download_url = None
        if self._stack.currentWidget() is not self._grid_row:
            self._switch_stack_animated(self._grid_row)
            with suppress(Exception):
                self._details.pause_media()
            QTimer.singleShot(230, self._refresh_grid_after_show)

    def show_list(self, list_key: str | None) -> None:
        if not _qt_is_valid(self):
            return
        if list_key == self._list_key and self._loaded_once:
            self._leave_details()
            return
        if self._active_fetch_task_id is not None:
            cancel_task(self._active_fetch_task_id)
            self._active_fetch_task_id = None
        self._load_watchdog.stop()
        self._list_key = list_key or None
        self._excl_ready = False
        self._excl_loading = False
        self._excl_urls = set()
        self._raw_entries = []
        self._excl_tag_urls = {}
        self._excl_lanes = {}
        self._search_query = ''
        self._stall_retries = 0
        self._stale_pages = 0
        self._loaded_once = True
        self._is_loading = False
        self._has_more = True
        self._current_page = 0
        self._retry_bar.setVisible(False)
        self._set_status('')
        self._sync_tag_bar()
        self._drop_prefetch_queue()
        self._grid.clear()
        self._coll.clear()
        self._coll.setVisible(list_key == 'collections')
        self._grid.setVisible(list_key != 'collections')
        self._grid.set_latest_section_visible(self._list_key is None)
        self._apply_latest()
        self._leave_details()
        self._load_next_page(use_cache=True)

    def _on_page_loaded(self, result) -> None:
        if not _qt_is_valid(self) or not _qt_is_valid(self._grid):
            return
        self._load_watchdog.stop()
        self._set_busy(False)
        self._active_fetch_task_id = None
        self._stall_retries = 0
        self._last_fetch_mono = time.monotonic()
        self._is_loading = False
        self._retry_bar.setVisible(False)
        if self._current_page and result.page <= self._current_page:
            return
        self._current_page = result.page
        self._has_more = result.has_more
        self._raw_entries.extend(result.entries)
        entries = [e for e in result.entries if e.url not in self._excl_urls] if self._excl_urls else result.entries
        if result.entries and not entries and self._has_more:
            QTimer.singleShot(0, lambda: self._load_next_page(use_cache=True) if _qt_is_valid(self) else None)
            return
        decorated = self._decorate_entries(entries)
        shown = self._visible(decorated)
        if decorated and not shown and self._has_more:
            QTimer.singleShot(0, lambda: self._load_next_page(use_cache=True) if _qt_is_valid(self) else None)
            return
        if self._list_key == 'collections':
            self._coll.add(shown)
            QTimer.singleShot(150, self._on_near_bottom)
            return
        added = sum(1 for e in shown if e.url not in self._grid._keys)
        self._grid.append_entries_ready(shown, on_done=lambda: QTimer.singleShot(150, self._on_near_bottom) if _qt_is_valid(self) else None)
        logger.info('Repack page %d: +%d entries, has_more=%s', result.page, added, result.has_more)
        if added == 0 and shown:
            self._stale_pages = getattr(self, '_stale_pages', 0) + 1
            if self._stale_pages >= 3:
                self._has_more = False
                logger.warning('Repack feed repeating pages; stopped at page %d', result.page)
        elif added > 0:
            self._stale_pages = 0
        if not entries and self._current_page == 1:
            self._set_status(tr('repacks.no_repacks_found'))
        else:
            self._set_status('')

    def _on_page_error(self, message: str) -> None:
        if not _qt_is_valid(self):
            return
        self._load_watchdog.stop()
        self._set_busy(False)
        self._active_fetch_task_id = None
        self._is_loading = False
        self._set_status(tr('repacks.failed_to_load', message=message))
        self._retry_bar.setVisible(True)
        logger.error('Repack page load failed for %s: %s', self._source_key, message)

    def _set_status(self, text: str) -> None:
        self._status_lbl.setText(text)
        self._status_lbl.setVisible(bool(text))

    def _switch_stack_animated(self, widget) -> None:
        if self._stack.currentWidget() is widget:
            return
        try:
            from src.gui.main_window import get_sound_manager
            get_sound_manager().play('navigate')
        except Exception:
            logger.debug('Ignored exception', exc_info=True)
        super()._switch_stack_animated(widget)

    def _show_details(self, entry: RepackEntry) -> None:
        src = getattr(entry, 'source', '') or self._source_key
        if src != self._source_key:
            page = self._repacks_page()
            if page is not None:
                page.open_detail(entry, src)
                return
        slug = (getattr(entry, 'extra', None) or {}).get('collection')
        if slug:
            self.show_list('collection:' + slug)
            p = self.parent()
            while p is not None and not hasattr(p, '_update_list_buttons'):
                p = p.parent()
            if p is not None:
                p._update_list_buttons(self._source_key)
            return
        self._auto_click_download = getattr(entry, 'url', None) == getattr(self, '_pending_auto_download_url', None)
        self._prefetch_dwell.stop()
        self._hover_entry = None
        self._forget_prefetch(entry)
        self._details.show_loading(entry)
        self._switch_stack_animated(self._details)
        fetch_details_async(self._source_key, entry, on_done=self._on_details_loaded, on_error=self._on_details_error, use_cache=True)

    def _on_grid_hover(self, entry) -> None:
        self._prefetch_dwell.stop()
        self._hover_entry = entry
        if entry is not None:
            self._prefetch_dwell.start()

    def _prefetch_hovered_details(self) -> None:
        entry, self._hover_entry = self._hover_entry, None
        if entry is None or not _qt_is_valid(self):
            return
        if self._stack.currentWidget() is not self._grid_row:
            return
        self._queue_details_prefetch([entry], front=True)

    def _on_visible_changed(self, entries) -> None:
        if not _qt_is_valid(self) or self._stack.currentWidget() is not self._grid_row:
            return
        self._queue_details_prefetch(entries[:_DETAILS_PREFETCH_PER_SCREEN])

    def _queue_details_prefetch(self, entries, front: bool = False) -> None:
        fresh = [e for e in entries
                 if getattr(e, 'url', None) and e.url not in self._prefetch_touched]
        if not fresh:
            return
        for e in fresh:
            self._prefetch_touched.add(e.url)
        if front:
            self._prefetch_queue[0:0] = fresh
        else:
            self._prefetch_queue.extend(fresh)
        self._pump_details_prefetch()

    def _pump_details_prefetch(self) -> None:
        while self._prefetch_inflight < _DETAILS_PREFETCH_MAX and self._prefetch_queue:
            entry = self._prefetch_queue.pop(0)
            self._prefetch_inflight += 1
            src = getattr(entry, 'source', '') or self._source_key
            fetch_details_async(src, entry, on_done=lambda d, e=entry: self._on_prefetch_done(e, d),
                                on_error=self._on_prefetch_settled, use_cache=True, owner=self,
                                priority=Priority.PREFETCH)

    def _on_prefetch_done(self, entry, details) -> None:
        if _qt_is_valid(self) and not getattr(entry, 'poster_url', None) and getattr(details, 'cover_url', None):
            entry.poster_url = details.cover_url
            self._grid.refresh_covers()
        self._on_prefetch_settled()

    def _on_prefetch_settled(self, _result=None) -> None:
        self._prefetch_inflight = max(0, self._prefetch_inflight - 1)
        self._pump_details_prefetch()

    def _forget_prefetch(self, entry) -> None:
        url = getattr(entry, 'url', None)
        if not url:
            return
        self._prefetch_touched.add(url)
        if self._prefetch_queue:
            self._prefetch_queue = [e for e in self._prefetch_queue if getattr(e, 'url', None) != url]

    def _drop_prefetch_queue(self) -> None:
        self._prefetch_queue.clear()

    def _on_details_loaded(self, details) -> None:
        self._details.show_details(details)
        if self._auto_click_download:
            self._auto_click_download = False
            QTimer.singleShot(0, self._details._download_action._on_click)

    def _on_details_error(self, message: str) -> None:
        self._details.show_error(message)
        logger.error('Repack details load failed for %s: %s', self._source_key, message)

    def _show_grid(self) -> None:
        self._auto_click_download = False
        self._pending_auto_download_url = None
        self._switch_stack_animated(self._grid_row)
        self._details.pause_media()
        QTimer.singleShot(230, self._refresh_grid_after_show)

    def _refresh_grid_after_show(self) -> None:
        self._grid.refresh()


from PySide6.QtGui import QFont as _QFont
from PySide6.QtCore import QPointF

_FEED_URL = 'https://fitgirl-repacks.site/feed/'
_FEED_POLL_MS = 30 * 60 * 1000
_FEED_FIRST_CHECK_MS = 10 * 1000
_FEED_UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) PiraChest/1.0'


def _norm_title(title: str) -> str:
    t = (title or '').lower().replace('&amp;', '&').replace('&#8217;', "'").replace('’', "'")
    t = re.split(r'\s[–—-]\s|\s\+\s|,\s*from\s|\sv\d', t)[0]
    t = re.sub(r'\(.*?\)|\[.*?\]', ' ', t)
    t = re.sub(r"[^a-z0-9]+", ' ', t)
    return t.strip()


def _watch_path() -> str:
    return os.path.join(os.path.dirname(_bookmarks_path()), 'pirachest_upcoming_watch.json')


class _UpcomingWatchStore(QObject):
    changed = Signal()
    _lock = threading.Lock()

    def __init__(self):
        super().__init__()
        self._items: dict[str, str] = {}
        try:
            with open(_watch_path(), 'r', encoding='utf-8') as fh:
                data = _json.load(fh)
            if isinstance(data, dict):
                self._items = {str(k): str(v) for k, v in data.items() if k}
        except Exception:
            logger.debug('Ignored exception', exc_info=True)

    def _save(self) -> None:
        try:
            path = _watch_path()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = path + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as fh:
                _json.dump(self._items, fh, ensure_ascii=False, indent=1)
            os.replace(tmp, path)
        except Exception:
            logger.exception('Failed to save upcoming watch list')

    def snapshot(self) -> dict[str, str]:
        with self._lock:
            return dict(self._items)

    def has(self, title: str) -> bool:
        with self._lock:
            return _norm_title(title) in self._items

    def toggle(self, title: str) -> bool:
        key = _norm_title(title)
        if not key:
            return False
        with self._lock:
            if key in self._items:
                del self._items[key]
                watched = False
            else:
                self._items[key] = title
                watched = True
        self._save()
        self.changed.emit()
        return watched

    def remove_keys(self, keys) -> None:
        with self._lock:
            for k in keys:
                self._items.pop(k, None)
        self._save()
        self.changed.emit()


_watch_store = None


def upcoming_watch_store() -> _UpcomingWatchStore:
    global _watch_store
    if _watch_store is None:
        _watch_store = _UpcomingWatchStore()
    return _watch_store


class _FeedCheckThread(QThread):
    hits = Signal(list)

    def __init__(self, watched: dict, parent=None):
        super().__init__(parent)
        self._watched = watched

    @staticmethod
    def _get(url: str, limit: int) -> bytes:
        import urllib.request
        req = urllib.request.Request(url, headers={'User-Agent': _FEED_UA, 'Accept': '*/*'})
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.read(limit)

    def run(self) -> None:
        found: list[dict] = []
        try:
            import html as _html
            import xml.etree.ElementTree as ET
            root = ET.fromstring(self._get(_FEED_URL, 4 * 1024 * 1024))
            ns_content = '{http://purl.org/rss/1.0/modules/content/}encoded'
            seen: set[str] = set()
            for item in root.iter('item'):
                raw_title = _html.unescape((item.findtext('title') or '').strip())
                key = _norm_title(raw_title)
                if not key or key in seen or key not in self._watched:
                    continue
                seen.add(key)
                body = item.findtext(ns_content) or item.findtext('description') or ''
                m = re.search(r'<img[^>]+src=["\']([^"\']+)["\']', body)
                poster_url = _html.unescape(m.group(1)) if m else ''
                data = b''
                if poster_url:
                    try:
                        data = self._get(poster_url, 4 * 1024 * 1024)
                    except Exception:
                        data = b''
                found.append({'key': key, 'title': self._watched[key], 'feed_title': raw_title,
                              'url': (item.findtext('link') or '').strip(), 'poster_url': poster_url,
                              'poster_bytes': data})
        except Exception:
            logger.exception('FitGirl feed check failed')
        self.hits.emit(found)


class _ReleaseWatcher(QObject):
    released = Signal(list)

    def __init__(self):
        super().__init__()
        self._thread: _FeedCheckThread | None = None
        self._timer = QTimer(self)
        self._timer.setInterval(_FEED_POLL_MS)
        self._timer.timeout.connect(self.check_now)

    def start(self) -> None:
        if not self._timer.isActive():
            self._timer.start()
            QTimer.singleShot(_FEED_FIRST_CHECK_MS, self.check_now)

    def stop(self) -> None:
        self._timer.stop()
        thread = self._thread
        if thread is not None and _qt_is_valid(thread):
            thread.wait(2000)

    def check_now(self) -> None:
        if self._thread is not None:
            return
        watched = upcoming_watch_store().snapshot()
        if not watched:
            return
        thread = _FeedCheckThread(watched)
        self._thread = thread
        thread.hits.connect(self._on_hits)
        thread.finished.connect(self._on_finished)
        thread.start()

    def _on_finished(self) -> None:
        thread, self._thread = self._thread, None
        if thread is not None:
            thread.deleteLater()

    def _on_hits(self, hits: list) -> None:
        if not hits:
            return
        upcoming_watch_store().remove_keys([h['key'] for h in hits])
        self.released.emit(hits)


_release_watcher = None


def release_watcher() -> _ReleaseWatcher:
    global _release_watcher
    if _release_watcher is None:
        _release_watcher = _ReleaseWatcher()
    return _release_watcher


def bind_back_keys(view: QWidget, on_back) -> None:
    def _go() -> None:
        if not view.window().isFullScreen():
            on_back()
    for seq in ('Esc', 'Alt+Left'):
        shortcut = QShortcut(QKeySequence(seq), view)
        shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
        shortcut.activated.connect(_go)


class ToolCluster(QFrame):

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFixedHeight(36)
        self._lay = QHBoxLayout(self)
        self._lay.setContentsMargins(4, 0, 4, 0)
        self._lay.setSpacing(2)
        self.setStyleSheet('background: transparent;')

    def addWidget(self, widget: QWidget) -> None:
        self._lay.addWidget(widget, 0, Qt.AlignmentFlag.AlignVCenter)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(_ink(10))
        p.setPen(QPen(_ink(22), 1))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)
        p.end()
        super().paintEvent(event)


_filled_bells: dict[str, QIcon] = {}


def _filled_bell_icon() -> QIcon:
    accent = themeColor()
    icon = _filled_bells.get(accent.name())
    if icon is None:
        from PySide6.QtCore import QFile, QIODevice
        from PySide6.QtSvg import QSvgRenderer
        source = QFile(FluentIcon.RINGER.path())
        source.open(QIODevice.OpenModeFlag.ReadOnly)
        svg = bytes(source.readAll()).decode('utf-8')
        source.close()
        svg = re.sub(r'(\sd="[^"]*?[Zz])[^"]*"', r'\1"', svg, count=1)
        svg = re.sub(r'fill="#[0-9a-fA-F]{3,8}"', f'fill="{accent.name()}"', svg)
        pix = QPixmap(96, 96)
        pix.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pix)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        QSvgRenderer(svg.encode('utf-8')).render(painter)
        painter.end()
        icon = QIcon(pix)
        _filled_bells.clear()
        _filled_bells[accent.name()] = icon
    return icon


def _bell_icon(active: bool):
    if active:
        return _filled_bell_icon()
    return getattr(FluentIcon, 'RINGER', None) or getattr(FluentIcon, 'ALARM_CLOCK', None) or FluentIcon.HEART


class _UpcomingRow(QWidget):
    HEIGHT = 48

    def __init__(self, index: int, title: str, parent=None):
        super().__init__(parent)
        self._title, self._index, self._hover = title, index, False
        self._watched = upcoming_watch_store().has(title)
        self.setFixedHeight(self.HEIGHT)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(54, 0, 8, 0)
        lay.setSpacing(8)
        self._lbl = BodyLabel(title)
        self._lbl.setWordWrap(True)
        self._lbl.setStyleSheet(f"font-size: 14px; font-weight: 600; color: {palette()['primary_text']}; background: transparent;")
        lay.addWidget(self._lbl, 1)
        self._bell = TransparentToolButton()
        self._bell.setFixedSize(34, 34)
        self._bell.setIconSize(QSize(18, 18))
        self._bell.clicked.connect(self._toggle)
        lay.addWidget(self._bell)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._sync()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self._toggle()

    def _toggle(self) -> None:
        self._watched = upcoming_watch_store().toggle(self._title)
        self._sync()
        if self._watched:
            QTimer.singleShot(400, release_watcher().check_now)

    def _sync(self) -> None:
        self._bell.setIcon(_bell_icon(self._watched))
        self._bell.setToolTip(tr('repacks.notify_off', default='Notifications on – click to turn off') if self._watched
                              else tr('repacks.notify_on', default='Notify me when this is released'))
        self.update()

    def enterEvent(self, event):
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        accent = themeColor()
        fill = _ink(22 if self._hover else 12)
        if self._watched:
            fill = QColor(accent.red(), accent.green(), accent.blue(), 34)
        p.setPen(QColor(accent.red(), accent.green(), accent.blue(), 120) if self._watched else _ink(20))
        p.setBrush(fill)
        p.drawRoundedRect(r, 10, 10)

        badge = QRectF(12, (self.height() - 28) / 2, 28, 28)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(accent.red(), accent.green(), accent.blue(), 200 if self._watched else 70))
        p.drawEllipse(badge)
        f = _QFont(self.font())
        f.setPixelSize(12)
        f.setWeight(_QFont.Weight.Bold)
        p.setFont(f)
        p.setPen(QColor('white') if self._watched else (QColor('white') if isDarkTheme() else QColor(30, 30, 30)))
        p.drawText(badge, int(Qt.AlignmentFlag.AlignCenter), str(self._index))
        p.end()


class _RowIntro(QWidget):
    STAGGER_MS = 35
    ROW_MS = 240
    RISE_PX = 14
    finished = Signal()

    def __init__(self, rows: list, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setGeometry(parent.rect())
        self._items = []
        for row in rows:
            position = row.mapTo(parent, QPoint(0, 0))
            if position.y() >= parent.height():
                break
            ratio = row.devicePixelRatioF()
            pixmap = QPixmap(row.size() * ratio)
            pixmap.setDevicePixelRatio(ratio)
            pixmap.fill(Qt.GlobalColor.transparent)
            row.render(pixmap, QPoint(), QRegion(), QWidget.RenderFlag.DrawChildren)
            self._items.append((position, pixmap))
        total = self.ROW_MS + self.STAGGER_MS * max(0, len(self._items) - 1)
        self._elapsed = 0.0
        self._animation = QVariantAnimation(self)
        self._animation.setDuration(total)
        self._animation.setStartValue(0.0)
        self._animation.setEndValue(float(total))
        self._animation.valueChanged.connect(self._advance)
        self._animation.finished.connect(self.finished)

    def start(self) -> None:
        self.show()
        self.raise_()
        self._animation.start()

    def stop(self) -> None:
        self._animation.stop()
        self.hide()
        self.deleteLater()

    def _advance(self, value) -> None:
        self._elapsed = float(value)
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        for index, (position, pixmap) in enumerate(self._items):
            progress = max(0.0, min(1.0, (self._elapsed - index * self.STAGGER_MS) / self.ROW_MS))
            if progress <= 0.0:
                continue
            eased = 1.0 - (1.0 - progress) ** 3
            painter.setOpacity(eased)
            painter.drawPixmap(position.x(), position.y() + round((1.0 - eased) * self.RISE_PX), pixmap)
        painter.end()


class UpcomingRepacksCard(QWidget):
    CARD_WIDTH = 520
    SCROLLBAR_GUTTER = 12
    VISIBLE_ROWS = 7
    ROW_GAP = 6
    LIST_TOP = 4
    ROW_BATCH = 8
    TITLE_HEIGHT = 40
    LINE_HEIGHT = 18
    SPACING = 6
    LIST_HEIGHT = LIST_TOP + VISIBLE_ROWS * 48 + (VISIBLE_ROWS - 1) * ROW_GAP
    CARD_HEIGHT = TITLE_HEIGHT + 2 * LINE_HEIGHT + 3 * SPACING + LIST_HEIGHT

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(self.CARD_WIDTH + self.SCROLLBAR_GUTTER, self.CARD_HEIGHT)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(self.SPACING)
        head = QHBoxLayout()
        head.setSpacing(10)
        head.setContentsMargins(0, 0, self.SCROLLBAR_GUTTER, 0)
        self._title_lbl = TitleLabel(tr('repacks.upcoming_repacks'))
        self._title_lbl.setStyleSheet(f"font-weight: 800; color: {palette()['primary_text']};")
        self._title_lbl.setFixedHeight(self.TITLE_HEIGHT)
        head.addWidget(self._title_lbl, 1)
        self._count_lbl = CaptionLabel('')
        self._count_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._count_lbl.setFixedHeight(22)
        self._count_lbl.setStyleSheet(f'background-color: {_surface_tint_color(14)}; border-radius: 11px; padding: 0 10px; color: {_body_text_color()};')
        self._count_lbl.hide()
        head.addWidget(self._count_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(head)
        self._date_lbl = CaptionLabel('')
        self._date_lbl.setTextColor(_qcolor_from_palette(palette(dark=False)['muted']), _qcolor_from_palette(palette(dark=True)['muted']))
        self._date_lbl.setFixedHeight(self.LINE_HEIGHT)
        self._retain_space(self._date_lbl)
        layout.addWidget(self._date_lbl)
        self._hint_lbl = CaptionLabel(tr('repacks.notify_hint', default='Tap the bell next to a game to be notified when it is released.'))
        self._hint_lbl.setFixedHeight(self.LINE_HEIGHT)
        self._retain_space(self._hint_lbl)
        self._hint_lbl.setStyleSheet(f'color: {_muted_text_color()};')
        self._hint_lbl.hide()
        layout.addWidget(self._hint_lbl)
        self._scroll = SmoothScrollArea(self)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setStyleSheet('QScrollArea { background: transparent; border: none; }')
        self._scroll.viewport().setStyleSheet('background: transparent;')
        self._list_container = QWidget()
        self._list_container.setStyleSheet('background: transparent;')
        self._list_layout = QVBoxLayout(self._list_container)
        self._list_layout.setContentsMargins(0, self.LIST_TOP, self.SCROLLBAR_GUTTER, 0)
        self._list_layout.setSpacing(self.ROW_GAP)
        self._list_layout.addStretch(1)
        self._scroll.setWidget(self._list_container)
        self._scroll.setFixedHeight(self.LIST_HEIGHT)
        layout.addWidget(self._scroll)
        self._empty_lbl = BodyLabel('')
        self._empty_lbl.setWordWrap(True)
        self._empty_lbl.setStyleSheet(f'color: {_muted_text_color()};')
        self._list_layout.insertWidget(0, self._empty_lbl)
        self._ring = IndeterminateProgressRing(self._list_container, start=False)
        self._ring.setFixedSize(84, 84)
        self._ring.setStrokeWidth(6)
        self._list_layout.insertWidget(0, self._ring, 0, Qt.AlignmentFlag.AlignHCenter)
        self._empty_lbl.hide()
        self._entry_labels: list[_UpcomingRow] = []
        self._pending_titles: list[str] = []
        self._intro: _RowIntro | None = None
        self._batch_timer = QTimer(self)
        self._batch_timer.setInterval(16)
        self._batch_timer.timeout.connect(self._add_row_batch)

    @staticmethod
    def _retain_space(widget: QWidget) -> None:
        policy = widget.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        widget.setSizePolicy(policy)

    def _add_row_batch(self) -> None:
        batch, self._pending_titles = (self._pending_titles[:self.ROW_BATCH], self._pending_titles[self.ROW_BATCH:])
        for game_title in batch:
            row = _UpcomingRow(len(self._entry_labels) + 1, game_title)
            self._list_layout.insertWidget(self._list_layout.count() - 1, row)
            row.show()
            self._entry_labels.append(row)
        self._list_layout.activate()
        if not self._pending_titles:
            self._batch_timer.stop()

    def _clear_rows(self) -> None:
        self._batch_timer.stop()
        self._pending_titles = []
        if self._intro is not None:
            self._intro.stop()
            self._intro = None
        self._list_container.setMinimumHeight(0)
        self._list_container.show()
        for row in self._entry_labels:
            self._list_layout.removeWidget(row)
            row.deleteLater()
        self._entry_labels.clear()

    def set_titles(self, title: str, date_text: str, game_titles: list[str]) -> None:
        self._title_lbl.setText(title or tr('repacks.upcoming_repacks'))
        self._date_lbl.setText(date_text)
        self._date_lbl.setVisible(bool(date_text))
        self._ring.stop()
        self._ring.hide()
        self._clear_rows()
        game_titles = [t for t in game_titles if t and (not t.strip().startswith('#'))]
        self._count_lbl.setVisible(bool(game_titles))
        self._hint_lbl.setVisible(bool(game_titles))
        if not game_titles:
            self._empty_lbl.setText(tr('repacks.no_upcoming_repacks'))
            self._empty_lbl.setVisible(True)
            return
        self._count_lbl.setText(str(len(game_titles)))
        self._empty_lbl.setVisible(False)
        self._pending_titles = [t.strip() for t in game_titles]
        count = len(self._pending_titles)
        self._list_container.setMinimumHeight(
            self.LIST_TOP + count * _UpcomingRow.HEIGHT + (count - 1) * self.ROW_GAP)
        self._add_row_batch()
        self._play_intro()

    def _play_intro(self) -> None:
        viewport = self._scroll.viewport()
        self._list_container.resize(
            viewport.width(), max(viewport.height(), self._list_container.minimumHeight()))
        self._list_layout.activate()
        for row in self._entry_labels:
            row.ensurePolished()
            row.layout().activate()
        self._scroll.verticalScrollBar().setValue(0)
        self._intro = _RowIntro(self._entry_labels, viewport)
        self._intro.finished.connect(self._end_intro)
        self._list_container.hide()
        self._intro.start()

    def _end_intro(self) -> None:
        intro, self._intro = self._intro, None
        self._list_container.show()
        if intro is not None:
            intro.stop()
        if self._pending_titles:
            self._batch_timer.start()

    def show_loading(self) -> None:
        self._clear_rows()
        self._empty_lbl.hide()
        self._ring.show()
        self._ring.start()

    def set_error(self, message: str) -> None:
        self._ring.stop()
        self._ring.hide()
        self._clear_rows()
        self._date_lbl.setVisible(False)
        self._count_lbl.hide()
        self._hint_lbl.hide()
        self._empty_lbl.setText(tr('repacks.failed_to_load', message=message))
        self._empty_lbl.setVisible(True)


class UpcomingRepacksDialog(MessageBoxBase):
    FADE_IN_MS = 220

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.yesButton.setText(tr('repacks.close'))
        self.cancelButton.hide()
        self._card = UpcomingRepacksCard(self)
        self.viewLayout.addWidget(self._card)
        gutter = self._card.SCROLLBAR_GUTTER
        self.viewLayout.setContentsMargins(24, 22, 24 - gutter, 0)
        self.buttonLayout.setContentsMargins(24, 16, 24, 22)
        self.buttonGroup.setFixedHeight(76)
        self.buttonGroup.setStyleSheet('QFrame#buttonGroup { background: transparent; border: none; }')
        self.yesButton.setFixedHeight(38)
        self.yesButton.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.widget.setFixedSize(self._card.CARD_WIDTH + 48, 22 + self._card.CARD_HEIGHT + 76)
        self.finished.connect(self._force_repaint)
        self._shown_at = 0.0

    def showEvent(self, event) -> None:
        self._shown_at = time.monotonic()
        super().showEvent(event)

    def _force_repaint(self, *_):
        try:
            win = self.window()
            if win is not None:
                win.update()
        except Exception:
            logger.debug('Ignored exception', exc_info=True)

    def show_loading(self) -> None:
        self._card.set_titles(tr('repacks.upcoming_repacks'), '', [])
        self._card.show_loading()

    def show_details(self, details: RepackDetails) -> None:
        remaining = self.FADE_IN_MS - int((time.monotonic() - self._shown_at) * 1000)
        if remaining > 0:
            QTimer.singleShot(remaining, self, lambda: self.show_details(details))
            return
        try:
            from datetime import datetime
            date_text = datetime.now().strftime('%d/%m/%Y')
            titles = list((details.extra or {}).get('upcoming_titles') or [])
            self._card.set_titles(tr('repacks.upcoming_repacks'), date_text, titles)
        except RuntimeError:
            pass

    def show_error(self, message: str) -> None:
        try:
            self._card.set_error(message)
        except RuntimeError:
            pass


class _ReleasedPoster(QWidget):
    clicked = Signal(dict)
    W, H = 168, 236

    def __init__(self, hit: dict, parent=None):
        super().__init__(parent)
        self._hit, self._hover = hit, False
        self._pm = QPixmap()
        data = hit.get('poster_bytes') or b''
        if data:
            self._pm.loadFromData(data)
            self._pm = self._pm.scaled(self.W, self.H - 8, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
        self.setFixedSize(self.W, self.H + 46)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setToolTip(hit.get('title', ''))


    def enterEvent(self, event):
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit(self._hit)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        lift = 6 if self._hover else 0
        cover = QRectF(0, 8 - lift, self.W, self.H - 8)
        path = QPainterPath()
        path.addRoundedRect(cover, 10, 10)
        p.save()
        p.setClipPath(path)
        if not self._pm.isNull():
            scaled = self._pm.scaled(cover.size().toSize(), Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                     Qt.TransformationMode.SmoothTransformation)
            p.drawPixmap(int(cover.x() - (scaled.width() - cover.width()) / 2),
                         int(cover.y() - (scaled.height() - cover.height()) / 2), scaled)
        else:
            p.fillRect(cover, _ink(30))
        p.restore()
        if self._hover:
            p.setPen(QColor(themeColor()))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(cover.adjusted(1, 1, -1, -1), 10, 10)
        f = _QFont(self.font())
        f.setPixelSize(13)
        f.setWeight(_QFont.Weight.DemiBold)
        p.setFont(f)
        p.setPen(_strong_text_qcolor())
        p.drawText(QRectF(2, self.H + 6, self.W - 4, 38),
                   int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap),
                   self._hit.get('title', ''))
        p.end()


class ReleasedRepacksDialog(MessageBoxBase):
    open_requested = Signal(dict)
    COLS = 3

    def __init__(self, hits: list, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.yesButton.setText(tr('repacks.close'))
        self.hideCancelButton()
        self._title = TitleLabel('')
        self._title.setStyleSheet(f"font-weight: 800; color: {palette()['primary_text']};")
        self.viewLayout.addWidget(self._title)
        self._sub = CaptionLabel(tr('repacks.released_hint', default='Click a poster to open the game.'))
        self._sub.setStyleSheet(f'color: {_muted_text_color()};')
        self.viewLayout.addWidget(self._sub)
        self._scroll = SmoothScrollArea(self)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setStyleSheet('QScrollArea { background: transparent; border: none; }')
        self._scroll.viewport().setStyleSheet('background: transparent;')
        self._body = QWidget()
        self._body.setStyleSheet('background: transparent;')
        self._grid = QGridLayout(self._body)
        self._grid.setContentsMargins(0, 12, 0, 0)
        self._grid.setHorizontalSpacing(16)
        self._grid.setVerticalSpacing(14)
        self._scroll.setWidget(self._body)
        self.viewLayout.addWidget(self._scroll)
        self._hits: list[dict] = []
        self.add_items(hits)
        self.widget.setFixedWidth(self.COLS * _ReleasedPoster.W + (self.COLS - 1) * 16 + 80)

    def add_items(self, hits: list) -> None:
        self._hits.extend(hits)
        while self._grid.count():
            w = self._grid.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        for i, hit in enumerate(self._hits):
            tile = _ReleasedPoster(hit)
            tile.clicked.connect(self._on_clicked)
            self._grid.addWidget(tile, i // self.COLS, i % self.COLS)
        n = len(self._hits)
        if n == 1:
            self._title.setText(tr('repacks.released_title_one', default='Your game is out!'))
        else:
            text = tr('repacks.released_title_many', default='{count} games you were waiting for are out!', count=n)
            self._title.setText(text.replace('{count}', str(n)))
        rows = -(-n // self.COLS)
        self._scroll.setFixedHeight(min(2, rows) * (_ReleasedPoster.H + 46 + 14) + 20)

    def _on_clicked(self, hit: dict) -> None:
        self.accept()
        self.open_requested.emit(hit)


def _released_entry(hit: dict) -> RepackEntry:
    return RepackEntry(source='fitgirl', title=hit.get('feed_title') or hit.get('title', ''),
                       url=hit.get('url', ''), poster_url=hit.get('poster_url') or None, poster_path=None)


class _ReleaseNotifier(QObject):
    def __init__(self):
        super().__init__()
        self._page_ref = None
        self._dialog = None
        self._tray = None
        release_watcher().released.connect(self._on_released)

    def attach_page(self, page) -> None:
        import weakref
        self._page_ref = weakref.ref(page)

    def _page(self):
        page = self._page_ref() if self._page_ref else None
        return page if page is not None and _qt_is_valid(page) else None

    def _main_window(self):
        page = self._page()
        if page is not None:
            return page.window()
        tops = [w for w in QApplication.topLevelWidgets()
                if w.isVisible() and w.parent() is None and not isinstance(w, QDialog)]
        return max(tops, key=lambda w: w.width() * w.height()) if tops else None

    def _on_released(self, hits: list) -> None:
        self._show_toast(hits)
        self._show_dialog(hits)

    def _show_dialog(self, hits: list) -> None:
        dialog = self._dialog
        if dialog is not None and _qt_is_valid(dialog) and dialog.isVisible():
            dialog.add_items(hits)
            return
        dialog = ReleasedRepacksDialog(hits, self._main_window())
        dialog.open_requested.connect(self._open_hit)
        dialog.finished.connect(lambda *_: setattr(self, '_dialog', None))
        self._dialog = dialog
        dialog.show()
        dialog.raise_()

    def _open_hit(self, hit: dict) -> None:
        page = self._page()
        if page is not None:
            page._open_released(hit)
            return

        win = self._main_window()
        target = getattr(win, 'pc_games_page', None)
        if target is not None and hasattr(win, 'switchTo'):
            win.switchTo(target)
            target.call_when_ready('open_detail', _released_entry(hit), 'fitgirl')
        elif hit.get('url'):
            open_external_url(hit.get('url') or '')

    def _show_toast(self, hits: list) -> None:
        try:
            if not QSystemTrayIcon.isSystemTrayAvailable():
                return
            app = QApplication.instance()
            icon = app.windowIcon()
            if icon.isNull():
                icon = app.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon)
            old, self._tray = self._tray, None
            if old is not None:
                old.hide()
                old.deleteLater()
            tray = QSystemTrayIcon(icon, self)
            tray.setToolTip(app.applicationName() or 'PiraChest')
            tray.messageClicked.connect(self._on_toast_clicked)
            tray.show()
            names = [h.get('title', '') for h in hits]
            if len(names) == 1:
                body = tr('repacks.toast_one', default='{title} has been released!').replace('{title}', names[0])
            else:
                shown = ', '.join(names[:2])
                rest = len(names) - 2
                body = shown + (f' +{rest}' if rest > 0 else '') + ' ' + tr('repacks.toast_many', default='have been released!')
            tray.showMessage(tr('repacks.toast_title', default='Repack released'), body,
                             QSystemTrayIcon.MessageIcon.Information, 12000)
            self._tray = tray

            def _cleanup(t=tray):
                if self._tray is t:
                    self._tray = None
                if _qt_is_valid(t):
                    t.hide()
                    t.deleteLater()
            QTimer.singleShot(20000, _cleanup)
        except Exception:
            logger.exception('Failed to show release notification')

    def _on_toast_clicked(self) -> None:
        win = self._main_window()
        if win is not None:
            win.showNormal()
            win.raise_()
            win.activateWindow()
        dialog = self._dialog
        if dialog is not None and _qt_is_valid(dialog):
            dialog.raise_()


_release_notifier = None


def release_notifier() -> _ReleaseNotifier:
    global _release_notifier
    if _release_notifier is None:
        _release_notifier = _ReleaseNotifier()
    return _release_notifier


def start_release_watching() -> None:
    release_notifier()
    release_watcher().start()


def _autostart_release_watching() -> None:
    if QCoreApplication.instance() is not None:
        QTimer.singleShot(0, start_release_watching)


_autostart_release_watching()


class _ToolbarFlow(QLayout):

    def __init__(self, spacing: int = 8, vspacing: int = 8):
        super().__init__()
        self._items: list[tuple[QLayoutItem, bool]] = []
        self._vgap = vspacing
        self.setSpacing(spacing)

    def addWidget(self, widget, stretch=0, alignment=Qt.AlignmentFlag(0)) -> None:
        super().addWidget(widget)
        item = self._items.pop()[0]
        self._items.append((item, bool(alignment & Qt.AlignmentFlag.AlignRight)))

    def addStretch(self, *_args) -> None:
        pass

    def addItem(self, item: QLayoutItem) -> None:
        self._items.append((item, False))

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):
        return self._items[index][0] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int):
        return self._items.pop(index)[0] if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._arrange(QRect(0, 0, width, 0), False)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._arrange(rect, True)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        m = self.contentsMargins()
        w = max((it.minimumSize().width() for it, _r in self._items), default=0)
        h = max((it.minimumSize().height() for it, _r in self._items), default=0)
        return QSize(w + m.left() + m.right(), h + m.top() + m.bottom())

    def _arrange(self, rect: QRect, apply: bool) -> int:
        m = self.contentsMargins()
        area = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        gap = self.spacing()
        shown = [(it, r) for it, r in self._items if it.widget() is None or not it.widget().isHidden()]

        def width_of(group):
            return sum(it.sizeHint().width() for it in group) + gap * max(len(group) - 1, 0)

        def pack(group):
            rows, cur = [], []
            for it in group:
                if cur and width_of(cur + [it]) > area.width():
                    rows.append(cur)
                    cur = []
                cur.append(it)
            return rows + ([cur] if cur else [])

        right = [it for it, r in shown if r]
        rows = [[row, []] for row in pack([it for it, r in shown if not r])]
        if right and rows and width_of(rows[-1][0]) + gap + width_of(right) <= area.width():
            rows[-1][1] = right
        else:
            rows += [[[], row] for row in pack(right)]
        y = area.y()
        for left_items, right_items in rows:
            row_h = max((it.sizeHint().height() for it in left_items + right_items), default=0)
            if apply:
                x = area.x()
                for it in left_items:
                    sz = it.sizeHint()
                    it.setGeometry(QRect(QPoint(x, y + (row_h - sz.height()) // 2), sz))
                    x += sz.width() + gap
                x = area.right() + 1 - width_of(right_items)
                for it in right_items:
                    sz = it.sizeHint()
                    it.setGeometry(QRect(QPoint(x, y + (row_h - sz.height()) // 2), sz))
                    x += sz.width() + gap
            y += row_h + self._vgap
        return (y - self._vgap if rows else y) - rect.y() + m.bottom()


class RepacksPage(QWidget):
    _SOURCE_TABS = (
        ('fitgirl', 'FitGirl Repacks'),
        ('gog', 'GOG Revived'),
        ('gogsquid', 'GOG Archive'),
        ('gamebounty', 'GameBounty'),
    )

    def __init__(self, manager: DownloadManager, parent=None):
        super().__init__(parent)
        self._manager = manager
        self.setObjectName('repacksPage')
        self.setStyleSheet('background: transparent;')
        outer = QVBoxLayout(self)


        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(12)
        self._pivot = Pivot()
        self._pivot.setContentsMargins(24, 12, 24, 0)
        self._header = QWidget(self)
        header_layout = QVBoxLayout(self._header)
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.setSpacing(12)
        header_layout.addWidget(self._pivot, 0, Qt.AlignmentFlag.AlignHCenter)
        with suppress(Exception):
            self._pivot.hBoxLayout.setSpacing(40)
            self._pivot.setItemFontSize(15)
        self._top_state = None
        self._floating = False
        self._header_h = 0
        self._header.installEventFilter(self)
        self._search_bar = SearchLineEdit()
        self._search_bar.setPlaceholderText(tr('repacks.search_placeholder'))
        self._search_bar.setMinimumWidth(240)
        self._search_bar.setMaximumWidth(360)
        self._search_bar.setFixedHeight(36)
        self._search_bar.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._search_bar.searchSignal.connect(self._on_search_immediate)
        bind_enter(self._search_bar, lambda: self._on_search_immediate(self._search_bar.text()))
        self._search_bar.clearSignal.connect(lambda: self._on_search_immediate(''))
        from src.gui.stuff.search_history import attach as attach_search_history
        attach_search_history(self._search_bar, 'repacks', self._on_search_immediate)
        clear_key = QShortcut(QKeySequence(Qt.Key.Key_Escape), self._search_bar)
        clear_key.setContext(Qt.ShortcutContext.WidgetShortcut)
        clear_key.activated.connect(self._clear_search)
        self._donate_btn = PushButton(_filled_heart_icon(), tr('repacks.donate_to_fitgirl'))
        apply_tool_button_theme(self._donate_btn)
        register_theme_refresh(self._donate_btn, lambda: self._donate_btn.setIcon(_filled_heart_icon()))
        self._donate_btn.clicked.connect(self._on_donate_clicked)
        self._upcoming_btn = PushButton(themed_icon('repacks.upcoming', FluentIcon.CALENDAR), tr('repacks.upcoming_repacks'))
        apply_tool_button_theme(self._upcoming_btn)
        apply_slot_icon_theme(self._upcoming_btn, 'repacks.upcoming', FluentIcon.CALENDAR)
        self._upcoming_btn.clicked.connect(self._on_upcoming_clicked)
        self._refresh_btn = TransparentToolButton(themed_icon('repacks.refresh', FluentIcon.SYNC))
        apply_tool_button_theme(self._refresh_btn)
        apply_slot_icon_theme(self._refresh_btn, 'repacks.refresh', FluentIcon.SYNC)
        self._refresh_btn.setToolTip(tr('repacks.refresh_tooltip'))
        self._refresh_btn.setFixedSize(32, 32)
        self._refresh_btn.clicked.connect(self._on_refresh_clicked)
        self._dice_btn = _DiceButton(tr('repacks.random', default='Surprise me'), self)
        self._dice_btn.clicked.connect(self._on_random_clicked)
        self._view_btn = ViewModeButton(parent=self, list_tip=tr('repacks.list_view', default='List view'),
                                        grid_tip=tr('repacks.grid_view', default='Grid view'))
        apply_tool_button_theme(self._view_btn)
        self._bookmarks_btn = TransparentToolButton()
        apply_tool_button_theme(self._bookmarks_btn)
        register_theme_refresh(self._bookmarks_btn, lambda: self._bookmarks_btn.setIcon(_bookmark_icon(True)))
        self._bookmarks_btn.setIconSize(QSize(22, 22))
        self._bookmarks_badge = QLabel(self._bookmarks_btn)
        self._bookmarks_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._bookmarks_badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._bookmarks_badge.setStyleSheet(count_badge_qss())
        self._bookmarks_badge.hide()
        _after_paint(self._sync_bookmark_badge)
        self._bookmarks_btn.setToolTip(tr('repacks.bookmarks_tooltip'))
        self._bookmarks_btn.setFixedSize(32, 32)
        self._bookmarks_btn.setCheckable(True)
        self._bookmarks_btn.clicked.connect(self._on_bookmarks_clicked)
        self._discord_btn = PushButton(_discord_logo_icon() or themed_icon('repacks.discord', FluentIcon.CHAT), tr('repacks.gog_discord'))
        apply_tool_button_theme(self._discord_btn)
        register_theme_refresh(self._discord_btn, lambda: self._discord_btn.setIcon(_discord_logo_icon() or themed_icon('repacks.discord', FluentIcon.CHAT)))
        self._discord_btn.clicked.connect(self._on_discord_clicked)
        for btn in (self._donate_btn, self._upcoming_btn, self._discord_btn):
            btn.setFixedHeight(36)
        self._adult_btn = _AdultButton(self)
        cluster = ToolCluster(self)
        for btn in (self._bookmarks_btn, self._refresh_btn, self._view_btn, self._dice_btn, self._adult_btn):
            cluster.addWidget(btn)
        search_row = _ToolbarFlow()
        search_row.setContentsMargins(24, 0, 24, 0)
        search_row.addWidget(self._search_bar, 0, Qt.AlignmentFlag.AlignLeft)
        search_row.addWidget(self._donate_btn, 0, Qt.AlignmentFlag.AlignLeft)
        search_row.addWidget(self._upcoming_btn, 0, Qt.AlignmentFlag.AlignLeft)
        search_row.addWidget(self._discord_btn, 0, Qt.AlignmentFlag.AlignLeft)
        search_row.addWidget(cluster, 0, Qt.AlignmentFlag.AlignLeft)
        search_row.addStretch(1)
        self._tag_from_search = False
        self._global_query = ''
        self._global_token = 0
        self._global_tasks: list = []
        self._global_results: dict[str, list] = {}
        self._global_pending: set[str] = set()
        self._list_bars: dict[str, QWidget] = {}
        self._list_buttons: dict[str, dict[str, tuple]] = {}
        self._list_reset_btns: dict[str, TransparentToolButton] = {}
        for source_key, groups in REPACK_LIST_MENUS.items():
            bar = self._build_list_bar(source_key, groups)
            self._list_bars[source_key] = bar
            search_row.addWidget(bar, 0, Qt.AlignmentFlag.AlignRight)
        header_layout.addLayout(search_row)
        outer.addWidget(self._header)
        self._stack = QStackedWidget()
        outer.addWidget(self._stack, 1)
        self._tabs: dict[str, SourceTab] = {}
        self._tab_display_names: dict[str, str] = dict(self._SOURCE_TABS)
        self._tab_fade_anim: QPropertyAnimation | None = None
        self._current_tab_key: str | None = None
        self._prev_tab_key: str | None = None
        self._bookmark_page = None
        bookmark_store().changed.connect(self._sync_bookmark_badge)
        self._rebuild_tab_selector()
        register_theme_refresh(self, self._refresh_pivot_icons)
        register_theme_refresh(self, self._refresh_badge_style)
        from src.core.config import tab_visibility_bus as _tabvis_bus
        _tabvis_bus.changed.connect(self._on_tab_visibility_changed)
        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self._on_app_about_to_quit)
        qconfig.themeChanged.connect(self._on_global_theme_changed)
        register_locale_refresh(self, self._apply_locale)
        for keys, slot in ((QKeySequence.StandardKey.Find, self._search_bar.setFocus), (QKeySequence.StandardKey.Refresh, self._on_refresh_clicked)):
            shortcut = QShortcut(QKeySequence(keys), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(slot)
        release_notifier().attach_page(self)
        start_release_watching()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._sync_top()

    def eventFilter(self, obj, event) -> bool:
        if obj is self._header and event.type() in (QEvent.Type.LayoutRequest, QEvent.Type.Show, QEvent.Type.Hide):
            _after_paint(self._sync_top)
        return super().eventFilter(obj, event)

    def _sync_top(self) -> None:
        tab = self._stack.currentWidget()
        details = getattr(tab, '_details', None)
        inner = getattr(tab, '_stack', None)
        active = (details is not None and inner is not None and inner.currentWidget() is details
                  and details.isVisible() and self._header_h > 0)
        outer = self.layout()
        if not active:
            if self._floating:
                self._floating = False
                self._header.clearMask()
                outer.insertWidget(0, self._header)
                self._header.show()
            elif self._header.height() > 0:
                self._header_h = self._header.height()
        else:
            if not self._floating:
                self._floating = True
                outer.removeWidget(self._header)
            offset = details.banner_offset()
            self._header.setGeometry(0, -offset, self.width(), self._header_h)
            cut = self._pivot.geometry().bottom() + 1
            if self._pivot.isVisible() and offset > self._pivot.height() // 3:
                self._header.setMask(QRegion(0, cut, self.width(), self._header_h - cut))
            else:
                self._header.clearMask()
            self._header.raise_()
        if self._header_h and self._top_state != self._header_h:
            self._top_state = self._header_h
            for t in self._tabs.values():
                t._details.set_top_inset(self._header_h + 12)
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        details = getattr(self._stack.currentWidget(), '_details', None)
        if details is None or not details.isVisible():
            return
        pix = details.banner_for(self.width())
        if pix is not None:
            QPainter(self).drawPixmap(0, -details.banner_offset(), pix)

    def _open_released(self, hit: dict) -> None:
        entry = _released_entry(hit)
        switch = getattr(self.window(), 'switchTo', None)
        if callable(switch):
            try:
                switch(self)
            except Exception:
                logger.debug('Ignored exception', exc_info=True)
        self.open_detail(entry, 'fitgirl')

    _LIST_ICONS = {'collections': ('LIBRARY', 'TAG'), 'popular': ('PEOPLE', 'FLAG')}

    def _build_list_bar(self, source_key: str, groups) -> QWidget:
        bar = QWidget(self)
        bar.setStyleSheet('background: transparent;')
        row = QHBoxLayout(bar)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        buttons: dict[str, tuple] = {}
        reset = TransparentToolButton(FluentIcon.CLOSE)
        apply_tool_button_theme(reset)
        reset.setFixedSize(32, 32)
        reset.setToolTip(tr('repacks.list_reset', default='Back to latest repacks'))
        reset.clicked.connect(lambda _c=False, k=source_key: self._on_list_chosen(k, None))
        reset.setVisible(False)
        row.addWidget(reset)
        for group_id, group_label, entries in groups:
            icon = _fluent_icon(*self._LIST_ICONS.get(group_id, ('TAG',)))
            slot = f'repacks.list_{group_id}'
            group_label, names = _list_text(group_id, group_label, entries)
            btn = PushButton(themed_icon(slot, icon), group_label)
            btn.setFixedHeight(36)
            apply_tool_button_theme(btn)
            apply_slot_icon_theme(btn, slot, icon)
            btn.clicked.connect(lambda _c=False, k=source_key, g=group_id: self._open_list_menu(k, g))
            row.addWidget(btn)
            buttons[group_id] = (btn, group_label, {lk for lk, _ in entries}, names)
        self._list_buttons[source_key] = buttons
        self._list_reset_btns[source_key] = reset
        bar.setVisible(False)
        return bar

    def _open_list_menu(self, source_key: str, group_id: str) -> None:
        btn, _label, _keys, names = self._list_buttons[source_key][group_id]
        tab = self._ensure_tab(source_key)
        active = tab.active_list() if tab is not None else None
        keys = list(names)
        show_dropdown(
            btn, [(names[k], True) for k in keys],
            lambda i, k=source_key: self._on_list_chosen(k, keys[i]),
            keys.index(active) if active in keys else -1)

    def _on_list_chosen(self, source_key: str, list_key) -> None:
        tab = self._ensure_tab(source_key)
        if tab is None:
            return
        self._leave_bookmarks()
        self._tag_from_search = False
        if self._search_bar.text():
            self._search_bar.clear()
        tab.show_list(list_key)
        if isinstance(list_key, str) and list_key.startswith('tag:'):
            names = [n for n in list_key[4:].split(',') if n]
            self._tag_from_search = True
            self._search_bar.blockSignals(True)
            self._search_bar.setText('tag:' + ', '.join(names))
            self._search_bar.blockSignals(False)
        self._update_list_buttons(source_key)

    def _sync_adult(self, key: str) -> None:
        tab = self._tabs.get(key)
        self._adult_btn.setEnabled(not (tab is not None and tab._adult_view()))
        self._adult_btn._sync()

    def _update_list_buttons(self, key: str) -> None:
        self._sync_adult(key)
        for source_key, bar in self._list_bars.items():
            bar.setVisible(source_key == key)
        tab = self._tabs.get(key)
        active = tab.active_list() if tab is not None else None
        for group_id, (btn, label, keys, names) in self._list_buttons.get(key, {}).items():
            btn.setToolTip(names[active] if active in keys else '')
        reset = self._list_reset_btns.get(key)
        if reset is not None:
            reset.setVisible(bool(active))

    def _apply_locale(self, *_args) -> None:
        self._search_bar.setPlaceholderText(tr('repacks.search_placeholder'))
        self._dice_btn.setToolTip(tr('repacks.random', default='Surprise me'))
        self._upcoming_btn.setText(tr('repacks.upcoming_repacks'))
        self._discord_btn.setText(tr('repacks.gog_discord'))
        self._update_donate_button(self._current_tab_key)
        for source_key, groups in REPACK_LIST_MENUS.items():
            for group_id, group_label, entries in groups:
                btn, _label, keys, _names = self._list_buttons[source_key][group_id]
                label, names = _list_text(group_id, group_label, entries)
                btn.setText(label)
                self._list_buttons[source_key][group_id] = (btn, label, keys, names)
            self._list_reset_btns[source_key].setToolTip(tr('repacks.list_reset', default='Back to latest repacks'))
        self._update_list_buttons(self._current_tab_key)
        self._refresh_btn.setToolTip(tr('repacks.refresh_tooltip'))
        self._bookmarks_btn.setToolTip(tr('repacks.bookmarks_tooltip_count', count=bookmark_store().count()))

    def _on_global_theme_changed(self, *_args) -> None:
        if getattr(self, '_repolish_pending', False) or not self.isVisible():
            return
        self._repolish_pending = True
        _after_paint(self._repolish_subtree)

    def _repolish_subtree(self) -> None:
        self._repolish_pending = False
        for child in self.findChildren(CardWidget):
            try:
                child.style().unpolish(child)
                child.style().polish(child)
            except Exception:
                logger.debug('Ignored exception', exc_info=True)
        self.update()

    def _open_bookmark_details(self, entry) -> None:
        self.open_detail(entry, getattr(entry, 'source', '') or 'fitgirl')

    def _download_bookmark(self, entry) -> None:
        key = getattr(entry, 'source', '') or 'fitgirl'
        from src.core.config import is_tab_enabled
        if not is_tab_enabled('repacks', key):
            return
        tab = self._ensure_tab(key)
        if tab is None:
            return
        self._pivot.setCurrentItem(key)
        tab.open_details_and_download(entry)

    def _on_bookmarks_clicked(self) -> None:
        self._view_btn.setEnabled(not self._bookmarks_btn.isChecked())
        if self._bookmarks_btn.isChecked():
            self._prev_tab_key = self._pivot.currentRouteKey()
            if self._bookmark_page is None:
                self._bookmark_page = BookmarksPage(self)
                self._bookmark_page.open_requested.connect(self._open_bookmark_details)
                self._bookmark_page.download_requested.connect(self._download_bookmark)
                self._bookmark_page.back_requested.connect(self._on_bookmarks_back_clicked)
                self._stack.addWidget(self._bookmark_page)
            self._bookmark_page.rebuild()
            self._stack.setCurrentWidget(self._bookmark_page)
        else:
            key = getattr(self, '_prev_tab_key', None)
            if key not in self._tab_display_names:
                key = next(iter(self._tab_display_names), None)
            tab = self._ensure_tab(key) if key else None
            if tab is not None:
                self._pivot.setCurrentItem(key)
                self._stack.setCurrentWidget(tab)

    def _leave_bookmarks(self) -> None:
        if self._bookmarks_btn.isChecked():
            self._on_bookmarks_back_clicked()

    def _random_saved(self) -> None:
        from src.core.config import is_tab_enabled
        store = bookmark_store()
        entries = [store.to_entry(d) for d in store.all()]
        entries = [e for e in entries if (e.source or 'fitgirl') in self._tab_display_names and is_tab_enabled('repacks', e.source or 'fitgirl')]
        if not entries:
            InfoBar.warning(title=tr('repacks.random_empty_title', default='Nothing to pick from'),
                            content=tr('repacks.bookmarks_empty_title'), orient=Qt.Orientation.Horizontal, isClosable=True,
                            position=InfoBarPosition.TOP_RIGHT, duration=3000, parent=self.window())
            return
        last = getattr(self, '_last_random_saved', None)
        entry = random.choice([e for e in entries if e.url != last] or entries)
        self._last_random_saved = entry.url
        for tab in self._tabs.values():
            tab.cancel_random()
        self._leave_bookmarks()
        self._open_bookmark_details(entry)

    def _on_random_clicked(self) -> None:
        if self._bookmark_page is not None and self._stack.currentWidget() is self._bookmark_page:
            self._random_saved()
            return
        route = self._pivot.currentRouteKey()
        tab = self._tabs.get(route) if route else None
        if tab is None:
            return
        self._leave_bookmarks()
        tab.surprise_me()

    def _on_random_busy(self, source_key: str, busy: bool) -> None:
        if source_key == self._pivot.currentRouteKey():
            self._dice_btn.set_busy(busy)

    def _on_tags_retry(self, source_key: str, tags: list) -> None:
        tab = self._ensure_tab(source_key)
        if tab is None:
            return
        self._tag_from_search = True
        self._search_bar.blockSignals(True)
        self._search_bar.setText('tag:' + ', '.join(tags))
        self._search_bar.blockSignals(False)
        tab.search_tags(tags)

    def _on_bookmarks_back_clicked(self) -> None:
        self._bookmarks_btn.setChecked(False)
        self._view_btn.setEnabled(True)
        key = getattr(self, '_prev_tab_key', None)
        if key not in self._tab_display_names:
            key = next(iter(self._tab_display_names), None)
        tab = self._ensure_tab(key) if key else None
        if tab is not None:
            self._pivot.setCurrentItem(key)
            self._stack.setCurrentWidget(tab)

    def _refresh_badge_style(self) -> None:
        badge = getattr(self, '_bookmarks_badge', None)
        if badge is not None:
            with suppress(RuntimeError):
                badge.setStyleSheet(count_badge_qss())

    def _sync_bookmark_badge(self) -> None:
        n = bookmark_store().count()
        self._bookmarks_btn.setToolTip(tr('repacks.bookmarks_tooltip_count', count=n))
        badge = getattr(self, '_bookmarks_badge', None)
        if badge is None:
            return
        if n > 0:
            text = '99+' if n > 99 else str(n)
            badge.setText(text)
            w = 16 if len(text) < 2 else 22
            badge.resize(w, 15)
            badge.move(32 - w, 0)
            badge.show()
        else:
            badge.hide()

    def _on_app_about_to_quit(self) -> None:
        try:
            release_watcher().stop()
        except Exception:
            logger.exception('Failed to stop release watcher')
        if self._tab_fade_anim is not None:
            self._tab_fade_anim.stop()
            self._tab_fade_anim = None
        task_id = getattr(self, '_upcoming_task', None)
        if task_id is not None:
            cancel_task(task_id)
        for task_id in getattr(self, '_global_tasks', []) or []:
            try:
                cancel_task(task_id)
            except Exception:
                logger.debug('Ignored exception', exc_info=True)
        self._global_tasks = []
        for tab in self._tabs.values():
            try:
                tab.shutdown()
            except Exception:
                logger.exception('Failed to shut down source tab %s', getattr(tab, '_source_key', '?'))
        from src.core.repacks.base import clear_all_cache
        try:
            clear_all_cache()
        except Exception:
            logger.exception('Failed to clear repacks cache on shutdown')

    def _on_tab_changed(self, key: str) -> None:
        tab = self._ensure_tab(key)
        if tab is None:
            return
        for other_key, other in self._tabs.items():
            if other_key != key:
                other.cancel_random()
        self._dice_btn.set_busy(False)
        if self._bookmarks_btn.isChecked():
            self._bookmarks_btn.blockSignals(True)
            self._bookmarks_btn.setChecked(False)
            self._bookmarks_btn.blockSignals(False)
        self._switch_tab_animated(key)
        tab.load_initial()
        text = self._search_bar.text()
        all_query = self._parse_all_query(text)
        if all_query is not None:
            tab.filter_grid('')
            if all_query:
                self._run_global_search(all_query, display_key=key)
        else:
            if getattr(self, '_global_query', '') or getattr(self, '_global_tasks', None):
                self._cancel_global_search()
                self._global_query = ''
            tab.filter_grid('' if self._parse_tag_query(text) is not None else text)
        self._update_donate_button(key)
        self._update_upcoming_button(key)
        self._update_discord_button(key)
        self._update_list_buttons(key)

    def open_detail(self, entry: 'RepackEntry', source_key: str='fitgirl', auto_download: bool=False) -> None:
        from src.core.config import is_tab_enabled
        if not is_tab_enabled('repacks', source_key):
            return
        tab = self._ensure_tab(source_key)
        if tab is None:
            return
        self._pivot.setCurrentItem(source_key)
        self._stack.setCurrentWidget(tab)
        self._current_tab_key = source_key
        self._update_donate_button(source_key)
        self._update_upcoming_button(source_key)
        self._update_discord_button(source_key)
        self._update_list_buttons(source_key)
        if auto_download and hasattr(tab, 'open_details_and_download'):
            tab.open_details_and_download(entry)
        elif hasattr(tab, '_show_details'):
            tab._show_details(entry)

    def nav_state(self) -> dict:
        key = self._current_tab_key or 'fitgirl'
        state = {'tab': key}
        tab = self._tabs.get(key)
        details = getattr(tab, '_details', None)
        stack = getattr(tab, '_stack', None)
        if details is None or stack is None or stack.currentWidget() is not details:
            return state
        entry = getattr(details, '_current_entry', None)
        if entry is not None:
            with suppress(Exception):
                state['entry'] = entry.to_dict()
        return state

    def restore_nav_state(self, state: dict) -> None:
        if not isinstance(state, dict):
            return
        key = state.get('tab')
        tab = self._ensure_tab(key) if key in self._tab_display_names else None
        if tab is not None:
            self._pivot.setCurrentItem(key)
            self._switch_tab_animated(key)
            tab.load_initial()
        data = state.get('entry')
        if tab is not None and isinstance(data, dict):
            try:
                self.open_detail(RepackEntry.from_dict(data), key)
            except Exception:
                logger.debug('Could not restore repack details', exc_info=True)

    def _switch_tab_animated(self, key: str) -> None:
        target = self._ensure_tab(key)
        if target is None:
            return
        if self._current_tab_key == key and self._stack.currentWidget() is target:
            return
        self._current_tab_key = key
        prev_widget = self._stack.currentWidget()
        if prev_widget is not None and prev_widget is not target:
            prev_widget.setGraphicsEffect(None)
        self._stack.setCurrentWidget(target)
        _fade_in_widget(target, SourceTab._FADE_MS, self, "_tab_fade_anim")

    def _update_donate_button(self, key: str) -> None:
        url = _SOURCE_DONATION_URLS.get(key)
        if url:
            display_name = self._tab_display_names.get(key, key)
            self._donate_btn.setText(tr('repacks.donate_to', name=display_name))
            self._donate_btn.setVisible(True)
        else:
            self._donate_btn.setVisible(False)

    def _update_upcoming_button(self, key: str) -> None:
        self._upcoming_btn.setVisible(key in _SOURCE_UPCOMING_SUPPORTED)

    def _update_discord_button(self, key: str) -> None:
        self._discord_btn.setVisible(key == 'gog')

    def _on_discord_clicked(self) -> None:
        QDesktopServices.openUrl(QUrl('https://discord.gg/qXtqrkVXaT'))

    def _on_donate_clicked(self) -> None:
        current_key = self._pivot.currentRouteKey()
        url = _SOURCE_DONATION_URLS.get(current_key)
        if url:
            QDesktopServices.openUrl(QUrl(url))

    def _on_upcoming_clicked(self) -> None:
        current_key = self._pivot.currentRouteKey()
        if current_key not in _SOURCE_UPCOMING_SUPPORTED:
            return
        open_dialog = getattr(self, '_upcoming_dialog', None)
        if open_dialog is not None and _qt_is_valid(open_dialog) and open_dialog.isVisible():
            open_dialog.raise_()
            return
        top_level = self.window()
        dialog = UpcomingRepacksDialog(top_level if top_level is not None else self)
        self._upcoming_dialog = dialog
        dialog.show_loading()
        dialog.setModal(True)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        finished = []

        def _safe_done(details):
            finished.append(True)
            self._upcoming_task = None
            if _qt_is_valid(dialog) and dialog.isVisible():
                dialog.show_details(details)

        def _safe_error(message):
            finished.append(True)
            self._upcoming_task = None
            if _qt_is_valid(dialog) and dialog.isVisible():
                dialog.show_error(message)

        def _cleanup_task(*_):
            task_id, self._upcoming_task = getattr(self, '_upcoming_task', None), None
            self._upcoming_dialog = None
            if task_id is not None:
                cancel_task(task_id)
        dialog.finished.connect(_cleanup_task)
        try:
            task_id = fetch_upcoming_repacks_async(current_key, on_done=_safe_done, on_error=_safe_error, use_cache=True)
        except Exception as exc:
            logger.exception('Could not start the upcoming repacks fetch for %s', current_key)
            _safe_error(str(exc) or exc.__class__.__name__)
            return
        if not finished:
            self._upcoming_task = task_id

    def _on_refresh_clicked(self) -> None:
        current_key = self._pivot.currentRouteKey()
        tab = self._tabs.get(current_key) if current_key else None
        if tab is None:
            return
        try:
            tab.refresh()
        except Exception:
            logger.exception('Failed to refresh repacks tab %r', current_key)

    def refresh_visible(self) -> None:
        try:
            current_key = self._pivot.currentRouteKey()
        except Exception:
            return
        if not current_key:
            return
        tab = self._tabs.get(current_key)
        if tab is None:
            return
        try:
            if tab._stack.currentWidget() is not tab._grid_row:
                return
            if tab._search_query or tab._is_loading:
                return
            if not tab._loaded_once:
                tab.load_initial()
                return


            if time.monotonic() - tab._last_fetch_mono >= _NAV_REFRESH_INTERVAL_S:
                tab._last_fetch_mono = 0.0
                tab.refresh()
        except Exception:
            logger.exception('Failed to auto-refresh repacks tab %r', current_key)
            return
        if current_key in _SOURCE_UPCOMING_SUPPORTED:
            try:
                from src.core.worker import fetch_upcoming_repacks_async
                fetch_upcoming_repacks_async(current_key, use_cache=True, owner=self)
            except Exception:
                logger.exception('Failed to prefetch upcoming repacks for %r', current_key)

    _TAG_QUERY_RE = re.compile(r'^\s*tags?\s*[:\uff1a]\s*(.*)$', re.IGNORECASE | re.DOTALL)
    _ALL_QUERY_RE = re.compile(r'^\s*all\s*[:\uff1a]\s*(.*)$', re.IGNORECASE | re.DOTALL)

    @classmethod
    def _parse_tag_query(cls, text: str):
        match = cls._TAG_QUERY_RE.match(text or '')
        if not match:
            return None
        seen: set = set()
        tags: list = []
        for part in re.split(r'[,;]+', match.group(1)):
            tag = re.sub(r'\s+', ' ', part).strip()
            if tag and tag.lower() not in seen:
                seen.add(tag.lower())
                tags.append(tag)
        return tags

    @classmethod
    def _parse_all_query(cls, text: str):
        match = cls._ALL_QUERY_RE.match(text or '')
        return match.group(1).strip() if match else None

    def _cancel_global_search(self) -> None:
        self._global_token = getattr(self, '_global_token', 0) + 1
        for task_id in getattr(self, '_global_tasks', []) or []:
            try:
                cancel_task(task_id)
            except Exception:
                logger.debug('Ignored exception', exc_info=True)
        self._global_tasks = []
        self._global_pending = set()
        self._global_results = {}

    def _run_global_search(self, query: str, display_key: str | None = None) -> None:
        query = (query or '').strip()
        key = display_key or self._current_tab_key or self._pivot.currentRouteKey()
        if key not in self._tabs:
            key = next(iter(self._tabs), None)
        if key is None:
            return
        if self._bookmarks_btn.isChecked():
            self._leave_bookmarks()
        self._cancel_global_search()
        self._global_query = query
        if not query:
            self._tabs[key].filter_grid('')
            return
        from src.core.config import is_tab_enabled
        enabled = [k for k in self._tab_display_names if is_tab_enabled('repacks', k)]
        if not enabled:
            enabled = list(self._tab_display_names)
        token = self._global_token
        self._global_results = {}
        self._global_pending = set(enabled)
        self._global_tasks = []
        self._tabs[key].show_global_results(query, [], loading=True)
        for src_key in enabled:
            def _done(result, k=src_key, tok=token, q=query, disp=key):
                if tok != self._global_token or not _qt_is_valid(self):
                    return
                self._global_pending.discard(k)
                self._global_results[k] = list(getattr(result, 'entries', []) or [])
                self._render_global_results(tok, q, disp)
            def _err(message, k=src_key, tok=token, q=query, disp=key):
                if tok != self._global_token or not _qt_is_valid(self):
                    return
                self._global_pending.discard(k)
                self._global_results[k] = []
                if message != '__no_search__':
                    logger.warning('Global repack search failed for %s (%r): %s', k, q, message)
                self._render_global_results(tok, q, disp)
            try:
                task_id = fetch_search_async(src_key, query, 1, on_done=_done, on_error=_err,
                                             use_cache=False, owner=self)
                self._global_tasks.append(task_id)
            except Exception as exc:
                self._global_pending.discard(src_key)
                logger.warning('Could not start global repack search for %s: %s', src_key, exc)
        if not self._global_pending:
            self._render_global_results(token, query, key)

    def _render_global_results(self, token: int, query: str, display_key: str) -> None:
        if token != self._global_token or not _qt_is_valid(self):
            return
        tab = self._tabs.get(display_key)
        if tab is None:
            return
        combined = []
        seen: set[tuple] = set()
        for src_key in self._tab_display_names:
            for entry in self._global_results.get(src_key) or []:
                ident = (getattr(entry, 'source', '') or src_key, getattr(entry, 'url', '') or id(entry))
                if ident in seen:
                    continue
                seen.add(ident)
                combined.append(entry)
        tab.show_global_results(query, combined, loading=bool(self._global_pending))

    def _on_search_text_changed(self, text: str) -> None:
        current_key = self._pivot.currentRouteKey()
        tab = self._tabs.get(current_key)
        if tab is None:
            return
        all_query = self._parse_all_query(text)
        if all_query is not None:
            self._run_global_search(all_query, display_key=current_key)
            self._sync_adult(current_key)
            return
        if self._global_query or self._global_tasks:
            self._cancel_global_search()
            self._global_query = ''
        if self._parse_tag_query(text) is not None:
            return
        if not text.strip() and self._tag_from_search:
            self._on_list_chosen(current_key, None)
            return
        tab.filter_grid(text)
        self._sync_adult(current_key)

    def _clear_search(self) -> None:
        if self._search_bar.text():
            self._search_bar.clear()
            self._on_search_immediate('')

    def _on_search_immediate(self, text: str) -> None:
        tags = self._parse_tag_query(text)
        if tags is None:
            self._on_search_text_changed(text)
            return
        current_key = self._pivot.currentRouteKey()
        tab = self._tabs.get(current_key)
        if tab is None:
            return
        self._leave_bookmarks()
        if getattr(self, '_global_query', '') or getattr(self, '_global_tasks', None):
            self._cancel_global_search()
            self._global_query = ''
        self._tag_from_search = True
        tab.search_tags(tags)

    def _on_tags_confirmed(self, source_key: str, tags: list) -> None:
        self._update_list_buttons(source_key)
        if not self._tag_from_search or self._parse_tag_query(self._search_bar.text()) is None:
            return
        self._search_bar.blockSignals(True)
        self._search_bar.setText('tag:' + ', '.join(tags))
        self._search_bar.blockSignals(False)

    def _ensure_tab(self, key: str) -> SourceTab | None:
        tab = self._tabs.get(key)
        if tab is not None:
            return tab
        display_name = self._tab_display_names.get(key)
        if display_name is None:
            return None
        tab = SourceTab(key, display_name, self._manager, self)
        tab._details.banner_changed.connect(self._sync_top)
        tab.random_busy.connect(lambda busy, k=key: self._on_random_busy(k, busy))
        tab.tags_retry.connect(lambda tags, k=key: self._on_tags_retry(k, tags))
        tab.tags_confirmed.connect(lambda tags, k=key: self._on_tags_confirmed(k, tags))
        tab.tag_set_requested.connect(lambda names, k=key: self._on_list_chosen(k, ('tag:' + ','.join(names)) if names else None))
        tab._details.tag_requested.connect(lambda tag, k=key: self._on_list_chosen(k, 'tag:' + tag))
        self._tabs[key] = tab
        self._view_btn.bind(tab._grid)
        self._stack.addWidget(tab)
        if self._header_h:
            tab._details.set_top_inset(self._header_h + 12)
        return tab

    def _rebuild_tab_selector(self) -> None:
        from src.core.config import enabled_tab_keys
        enabled = [k for k in enabled_tab_keys('repacks') if k in self._tab_display_names]
        if not enabled:
            enabled = list(self._tab_display_names.keys())
        current = self._current_tab_key if self._current_tab_key in enabled else enabled[0]
        if getattr(self, '_tab_handler_connected', False):
            try:
                self._pivot.currentItemChanged.disconnect(self._on_tab_changed)
            except (RuntimeError, TypeError):
                pass
        self._pivot.clear()
        for key in enabled:
            self._pivot.addItem(routeKey=key, text=self._tab_display_names.get(key, key), icon=_source_tab_icon(key))
            item = self._pivot.items.get(key)
            if item is not None:
                item.setIconSize(QSize(22, 22))
        apply_pivot_theme(self._pivot)
        self._pivot.setCurrentItem(current)
        self._pivot.currentItemChanged.connect(self._on_tab_changed)
        self._tab_handler_connected = True
        self._pivot.setVisible(len(enabled) > 1)
        self._sync_top()
        tab = self._ensure_tab(current)
        if tab is not None:
            self._stack.setCurrentWidget(tab)
        self._current_tab_key = current
        if tab is not None:
            tab.load_initial()
        self._update_donate_button(current)
        self._update_upcoming_button(current)
        self._update_discord_button(current)
        self._update_list_buttons(current)

    def _on_tab_visibility_changed(self, scope: str) -> None:
        if scope == 'repacks':
            self._rebuild_tab_selector()

    def _refresh_pivot_icons(self) -> None:
        for key, item in getattr(self._pivot, 'items', {}).items():
            icon = _source_tab_icon(key)
            if icon is not None:
                item.setIcon(icon)


def _qcolor_from_palette(value) -> QColor:
    if isinstance(value, QColor):
        return value
    try:
        c = QColor(str(value))
        return c if c.isValid() else QColor(128, 128, 128)
    except Exception:
        return QColor(128, 128, 128)

def _body_text_color() -> str:
    p = palette()
    v = p.get('secondary_text') or p.get('primary_text')
    return str(v) if v else '#dddddd' if isDarkTheme() else '#222222'

def _muted_text_color() -> str:
    p = palette()
    v = p.get('muted') or p.get('secondary_text') or p.get('primary_text')
    return str(v) if v else '#9a9a9a' if isDarkTheme() else '#666666'

def _strong_text_qcolor() -> QColor:
    return _qcolor_from_palette(palette().get('primary_text') or ('#ffffff' if isDarkTheme() else '#1a1a1a'))

def _alpha_rgba(rgb: str, alpha_percent: int) -> str:
    a = max(0, min(100, int(alpha_percent))) * 255 // 100
    return f'rgba({rgb},{a})'

def _surface_tint_color(alpha_percent: int=10) -> str:
    return _alpha_rgba('255,255,255' if isDarkTheme() else '0,0,0', alpha_percent)

def _grid_colors() -> tuple[QColor, QColor, QColor]:
    base = 255 if isDarkTheme() else 0
    return _strong_text_qcolor(), _qcolor_from_palette(_muted_text_color()), QColor(base, base, base, 36)

def _inactive_dot_color() -> str:
    return _alpha_rgba('255,255,255' if isDarkTheme() else '0,0,0', 26)

_EXCLUDE_COLOR = '#e5484d'

def _exclude_color() -> QColor:
    return QColor(str(palette().get('danger') or _EXCLUDE_COLOR))

def split_tags(tags) -> tuple:
    inc, exc = [], []
    for t in tags or ():
        t = (t or '').strip()
        if t.startswith('-') and t[1:].strip():
            exc.append(t[1:].strip())
        elif t:
            inc.append(t)
    return inc, exc

def join_tags(inc, exc) -> list:
    return list(inc) + ['-' + n for n in exc]

def norm_tag(t: str) -> str:
    return re.sub(r'\W+', '', (t or '').lower())

def partition_resolved(found, exc_wanted) -> tuple:
    wanted = {norm_tag(n) for n in exc_wanted}
    inc = [n for n in found if norm_tag(n) not in wanted]
    return inc, [n for n in found if norm_tag(n) in wanted]

def toggled_tags(selected, name: str, exclude: bool=False) -> list:
    name = name.strip()
    exclude = exclude or name.startswith('-')
    base = name.lstrip('-').strip()
    target = '-' + base if exclude else base
    low = base.lower()
    kept = [t for t in selected if t.strip().lstrip('-').strip().lower() != low]
    return kept if any(t.strip().lower() == target.lower() for t in selected) else kept + [target]


class _TagPickerView(FlyoutViewBase):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(260, 340)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)
        self.search = SearchLineEdit(self)
        self.search.setPlaceholderText(tr('repacks.tag_search', default='Search genres'))
        self.list = ListWidget(self)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        self.list.setUniformItemSizes(True)
        layout.addWidget(self.search)
        layout.addWidget(self.list)
        self._rows: list = []
        self._sig = None
        self._on_pick = None
        self._on_exclude = None
        self._flyout = None
        self.search.textChanged.connect(self._filter)
        self.list.itemClicked.connect(self._clicked)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._right_clicked)

    def load(self, names, selected, on_pick, on_exclude=None) -> None:
        self._on_pick = on_pick
        self._on_exclude = on_exclude
        sig = hash(tuple(names))
        if sig != self._sig:
            self.list.setUpdatesEnabled(False)
            self.list.clear()
            self._rows = []
            for name in names:
                item = QListWidgetItem(name)
                item.setData(Qt.ItemDataRole.UserRole, name)
                item.setData(Qt.ItemDataRole.UserRole + 1, norm_tag(name))
                self.list.addItem(item)
                self._rows.append((item, name.strip().lower()))
            self.list.setUpdatesEnabled(True)
            self._sig = sig
        inc, exc = split_tags(selected)
        chosen = {t.lower() for t in inc}
        dropped = {t.lower() for t in exc}
        sel_sig = (frozenset(chosen), frozenset(dropped))
        if sig == getattr(self, '_sel_sig_names', None) and sel_sig == getattr(self, '_sel_sig', None):
            if self.search.text():
                self.search.clear()
            return
        red = QBrush(_exclude_color())
        for item, low in self._rows:
            want = low in chosen
            if item.isSelected() != want:
                item.setSelected(want)
            out = low in dropped
            state = 'x' if out else ('o' if want else '')
            if getattr(item, '_pira_tag_state', None) != state:
                item._pira_tag_state = state
                item.setForeground(red if out else QBrush())
                font = item.font()
                font.setStrikeOut(out)
                item.setFont(font)
        self._sel_sig = sel_sig
        self._sel_sig_names = sig
        if self.search.text():
            self.search.clear()

    def _filter(self, text: str) -> None:
        query = norm_tag(text)
        for item, _low in self._rows:
            hidden = bool(query) and query not in (item.data(Qt.ItemDataRole.UserRole + 1) or '')
            if item.isHidden() != hidden:
                item.setHidden(hidden)

    def _right_clicked(self, pos) -> None:
        item = self.list.itemAt(pos)
        if item is None or self._on_exclude is None:
            return
        if self._flyout is not None:
            self._flyout.close()
        self._on_exclude(item.data(Qt.ItemDataRole.UserRole))

    def _clicked(self, item) -> None:
        name = item.data(Qt.ItemDataRole.UserRole)
        if self._flyout is not None:
            self._flyout.close()
        if self._on_pick is not None:
            self._on_pick(name)


def show_tag_menu(anchor, names, selected, on_pick, on_exclude=None) -> None:
    view = getattr(anchor, '_tag_picker', None)
    if view is None:
        view = _TagPickerView()
        anchor._tag_picker = view
    view.load(names, selected, on_pick, on_exclude)
    previous = view._flyout
    flyout = Flyout.make(view, anchor, anchor.window(), FlyoutAnimationType.DROP_DOWN, isDeleteOnClose=False)
    view._flyout = flyout
    if previous is not None and previous is not flyout:
        try:
            previous.deleteLater()
        except RuntimeError:
            pass
    view.search.setFocus()


class _TagChip(PillPushButton):
    def __init__(self, text: str, parent, on_remove):
        super().__init__(parent)
        self._excluded = text.startswith('-') and len(text) > 1
        self._label = text[1:] if self._excluded else text
        self.setChecked(True)
        self.setCheckable(False)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        space = max(1, QFontMetrics(self.font()).horizontalAdvance('\u00a0'))
        self.setText(self._label + '\u00a0' * (-(-24 // space)))
        self._remove = TransparentToolButton(FluentIcon.CLOSE, self)
        apply_tool_button_theme(self._remove)
        self._remove.setFixedSize(18, 18)
        self._remove.setIconSize(QSize(9, 9))
        self._remove.setCursor(Qt.CursorShape.PointingHandCursor)
        self._remove.setToolTip(tr('repacks.tag_remove', default='Remove'))
        self._remove.clicked.connect(lambda _c=False, t=text: on_remove(t))
        register_theme_refresh(self, self._repolish)

    def _repolish(self) -> None:
        style = self.style()
        style.unpolish(self)
        style.polish(self)
        self.update()

    def paintEvent(self, event) -> None:
        if not self._excluded:
            super().paintEvent(event)
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        color = _exclude_color()
        fill = QColor(color)
        fill.setAlpha(48)
        painter.setPen(QPen(color, 1))
        painter.setBrush(fill)
        painter.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)
        font = self.font()
        font.setStrikeOut(True)
        painter.setFont(font)
        painter.drawText(rect.adjusted(12, 0, -24, 0), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), self._label)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._remove.move(self.width() - 24, (self.height() - 18) // 2)


class _EnterFilter(QObject):
    def __init__(self, edit, fn):
        super().__init__(edit)
        self._fn = fn

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) \
                and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self._fn()
            return True
        return False


def bind_enter(edit, fn) -> None:
    flt = _EnterFilter(edit, fn)
    edit.installEventFilter(flt)
    edit._enter_filter = flt


def make_tag_chip(text: str, parent, on_remove) -> QWidget:
    return _TagChip(text, parent, on_remove)


def _mica_menu(parent=None):
    try:
        return RoundMenu(parent=parent)
    except Exception:
        return QMenu(parent)

def _auto_install_enabled() -> bool:
    try:
        from src.core.config import settings as _s
        return bool(getattr(_s, 'auto_install_games', False))
    except Exception:
        return False

def _muted() -> str:
    return palette()['muted']

def _sanitize_dirname(title: str) -> str:
    name = ''.join((c for c in title or 'Game' if c not in '\\/:*?"<>|')).strip().rstrip('.')
    return name[:80] or 'Game'

class GameInstallOptionsDialog(MessageBoxBase):
    def __init__(self, details, setup_path: str='', inspected: dict | None = None, parent=None):
        super().__init__(parent)
        self._details = details
        if inspected is not None:
            self._inspected = inspected
        elif setup_path:
            self._inspected = inspect_inno_setup(setup_path)
            if not self._inspected.get('available'):
                logger.info('Install options: inspection unavailable for %s, using static options', setup_path)
        else:
            self._inspected = {'available': False}
        self.titleLabel = SubtitleLabel(tr('library.install_options_title'), self)
        self.viewLayout.addWidget(self.titleLabel)
        name = CaptionLabel(_entry_title(details), self)
        name.setStyleSheet(f'color: {_muted()};')
        self.viewLayout.addWidget(name)
        hint = BodyLabel(tr('library.install_options_hint'), self)
        hint.setWordWrap(True)
        self.viewLayout.addWidget(hint)
        row = QHBoxLayout()
        self._dir_edit = LineEdit(self)
        self._dir_edit.setText(default_install_dir())
        self._dir_edit.setMinimumWidth(320)
        browse = PushButton(themed_icon('repacks.browse_folder', FluentIcon.FOLDER), tr('common.browse'), self)
        browse.clicked.connect(self._browse)
        row.addWidget(self._dir_edit, 1)
        row.addWidget(browse)
        self.viewLayout.addLayout(row)
        self._lang_combo = None
        language_items = self._inspected.get('language_items') or []
        if len(language_items) > 1:
            lang_row = QHBoxLayout()
            lang_row.addWidget(BodyLabel(tr('library.opt_language'), self))
            self._lang_combo = ComboBox(self)
            for item in language_items:
                self._lang_combo.addItem(item.get('label') or item['name'], userData=item['name'])
            default_index = next((i for i, item in enumerate(language_items)
                                  if item['name'].lower().startswith('english')), 0)
            self._lang_combo.setCurrentIndex(default_index)
            lang_row.addWidget(self._lang_combo, 1)
            self.viewLayout.addLayout(lang_row)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setStyleSheet('QScrollArea { background: transparent; border: none; }')
        scroll.setMaximumHeight(420)
        body = QWidget()
        body.setStyleSheet('background: transparent;')
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(6)
        scroll.setWidget(body)
        self.viewLayout.addWidget(scroll)

        def section_caption(text: str) -> None:
            c = CaptionLabel(text, body)
            c.setStyleSheet(f'color: {_muted()};')
            body_layout.addWidget(c)

        def chk_flow(items: list[tuple[str, bool]]) -> list[CheckBox]:
            flow = QGridLayout()
            flow.setHorizontalSpacing(16)
            flow.setVerticalSpacing(2)
            boxes = []
            for i, (text, checked) in enumerate(items):
                c = CheckBox(text, body)
                c.setChecked(checked)
                flow.addWidget(c, i // 2, i % 2)
                boxes.append(c)
            wrapper = QWidget(body)
            wrapper.setLayout(flow)
            body_layout.addWidget(wrapper)
            return boxes

        def chk(text: str, checked: bool) -> CheckBox:
            c = CheckBox(text, body)
            c.setChecked(checked)
            body_layout.addWidget(c)
            return c
        auto_default = _auto_install_enabled()
        self._chk_auto = chk(tr('library.opt_auto'), auto_default)
        body_layout.addSpacing(6)
        self._chk_scan_before = chk(tr('library.opt_scan_before'), True)
        self._chk_scan_after = chk(tr('library.opt_scan_after'), False)
        script_verify = self._inspected.get('verify') or {}
        if bool(script_verify):
            self._chk_verify_installer = chk(tr('library.opt_verify_files'), False)
        else:
            self._chk_verify_installer = None
        body_layout.addSpacing(6)
        self._chk_ram = chk(tr('library.opt_ram'), False)
        self._chk_redist = chk(tr('library.opt_directx_vc'), True)
        self._chk_sm = chk(tr('library.opt_startmenu'), True)
        self._local_checks: list[tuple[str, CheckBox]] = []
        local_info = self._inspected.get('local')
        if local_info and local_info.get('items'):
            body_layout.addSpacing(6)
            section_caption(tr('library.opt_local_hint'))
            for g in local_info.get('groups') or []:
                body_layout.addWidget(CaptionLabel(g['label'], body))
                group_items = [it for it in local_info['items'] if it.get('group') == g['name']]
                boxes = chk_flow([(it.get('description') or it['name'], bool(it.get('default_checked', False))) for it in group_items])
                for it, box in zip(group_items, boxes, strict=True):
                    self._local_checks.append((it['name'], box))
            group_items = [it for it in local_info['items'] if not it.get('group')]
            if group_items:
                boxes = chk_flow([(it.get('description') or it['name'], bool(it.get('default_checked', False))) for it in group_items])
                for it, box in zip(group_items, boxes, strict=True):
                    self._local_checks.append((it['name'], box))
        self._other_checks: list[tuple[str, CheckBox]] = []
        other_items = [it for it in self._inspected.get('other') or [] if not it.get('required')]
        if other_items:
            body_layout.addSpacing(6)
            section_caption(tr('library.opt_bonus_hint'))
            boxes = chk_flow([(it.get('description') or it['name'], bool(it.get('default_checked', True))) for it in other_items])
            for it, box in zip(other_items, boxes, strict=True):
                self._other_checks.append((it['name'], box))
        note = CaptionLabel(tr('library.opt_note'), self)
        note.setWordWrap(True)
        note.setStyleSheet(f'color: {_muted()};')
        self.viewLayout.addWidget(note)
        self.yesButton.setText(tr('library.continue_download'))
        self.cancelButton.setText(tr('download.cancel'))
        self.widget.setMinimumWidth(760)

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, tr('library.choose_install_dir'), self._dir_edit.text())
        if d:
            self._dir_edit.setText(d)

    def result_spec(self) -> dict:
        title = self._details.title or 'Game'
        root = self._dir_edit.text().strip() or default_install_dir()
        remember_install_dir(root)
        extra = getattr(self._details, 'extra', {}) or {}
        verify_checked = self._chk_verify_installer.isChecked() if self._chk_verify_installer is not None else False
        local_selected = [name for name, c in self._local_checks if c.isChecked()]
        other_selected = [name for name, c in self._other_checks if c.isChecked()]
        inno = build_inno_selection(self._inspected, redist=self._chk_redist.isChecked(), verify=verify_checked, local_children=local_selected, other_selected=other_selected)
        if self._inspected.get('available') and self._inspected.get('tasks'):
            chosen_tasks = []
            for task in self._inspected.get('tasks') or []:
                kind = task.get('kind')
                if kind == 'startmenu':
                    enabled = self._chk_sm.isChecked()
                elif kind == 'redist':
                    enabled = self._chk_redist.isChecked()
                elif kind == 'ram2gb':
                    enabled = self._chk_ram.isChecked()
                elif kind == 'desktopicon':
                    enabled = True
                else:
                    enabled = bool(task.get('default_checked', True))
                if enabled:
                    chosen_tasks.append(task['name'])
            inno['tasks'] = ','.join(chosen_tasks)
        language = self._lang_combo.currentData() if self._lang_combo is not None else ''
        return {'title': title, 'enabled': self._chk_auto.isChecked(), 'scan_before': self._chk_scan_before.isChecked(), 'scan_after': self._chk_scan_after.isChecked(), 'install_dir': os.path.join(root, _sanitize_dirname(title)), 'options': {'ram2gb': self._chk_ram.isChecked(), 'directx': self._chk_redist.isChecked(), 'vcredist': self._chk_redist.isChecked(), 'startmenu': self._chk_sm.isChecked(), 'verify_installer': verify_checked, 'language': language, 'inno': inno}, 'size_bytes': parse_size_bytes(getattr(self._details, 'size_info', '') or '') or parse_size_bytes(str(extra.get('repack_size', ''))), 'install_size_bytes': parse_size_bytes(str(extra.get('original_size', ''))) or 0, 'cover_url': getattr(self._details, 'cover_url', '') or '', 'description': (getattr(self._details, 'description', '') or '')[:2500], 'screenshots': list(getattr(self._details, 'screenshot_urls', []) or [])[:4], 'metadata': {k: extra.get(k) for k in ('genres', 'company', 'languages', 'original_size', 'repack_size') if extra.get(k)}}
