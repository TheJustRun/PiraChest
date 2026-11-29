from __future__ import annotations

import re as _re
import unicodedata as _ud
from collections import OrderedDict
from functools import lru_cache, partial

from PySide6.QtCore import QEasingCurve, QEvent, QObject, QPoint, QPointF, QRect, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QFontMetrics, QPainter, QPainterPath, QPixmap, QStaticText, QTextOption, QTransform
from PySide6.QtWidgets import QAbstractScrollArea, QScrollBar, QToolTip
from qfluentwidgets import FluentIcon, TransparentToolButton, isDarkTheme, qconfig

from src.core.theme import palette, animations_enabled
from .image_view import open_image

_GS_ROMAN = {'ii': '2', 'iii': '3', 'iv': '4', 'v': '5', 'vi': '6', 'vii': '7', 'viii': '8', 'ix': '9', 'x': '10', 'xi': '11', 'xii': '12'}
_GS_NUMBERS = {'one': '1', 'two': '2', 'three': '3', 'four': '4', 'five': '5', 'six': '6', 'seven': '7', 'eight': '8', 'nine': '9', 'ten': '10'}
_GS_WORDS = {**_GS_NUMBERS, **_GS_ROMAN}
_GS_ALIASES = {'gta': 'grand theft auto', 'rdr': 'red dead redemption', 'lotr': 'lord of the rings', 'nfs': 'need for speed', 'cod': 'call of duty', 'dbz': 'dragon ball z', 'aot': 'attack on titan', 'got': 'game of thrones'}
_GS_ALIAS_WORDS = {k: tuple(v.split()) for k, v in _GS_ALIASES.items()}
_GS_STOP = frozenset({'the', 'a', 'an', 'of', 'and', 'to', 'in', 'on', 'for'})
_GS_CACHE: dict[str, str] = {}
_GS_NOISE = _re.compile(r'[^0-9a-z\u0400-\u04ff\u3040-\u30ff\u4e00-\u9fff]+')
_GS_TABLE = {ord('&'): ' and ', ord('+'): ' and ', ord("'"): None, 0x2019: None, ord('`'): None}


def _fold(text: str) -> str:
    text = str(text or '')
    hit = _GS_CACHE.get(text)
    if hit is not None:
        return hit
    if text.isascii():
        plain = text.lower()
    else:
        plain = _ud.normalize('NFKD', _ud.normalize('NFKC', text).casefold())
        plain = ''.join(c for c in plain if not _ud.combining(c))
    plain = _GS_NOISE.sub(' ', plain.translate(_GS_TABLE))
    words = _GS_WORDS
    out = ' '.join([words.get(w, w) for w in plain.split()])
    if len(_GS_CACHE) > 6000:
        _GS_CACHE.clear()
    _GS_CACHE[text] = out
    return out


@lru_cache(maxsize=65536)
def _gs_stem(word: str) -> str:
    if len(word) > 3:
        if word.endswith('ies'):
            return word[:-3] + 'y'
        if word.endswith(('sses', 'shes', 'ches', 'xes')):
            return word[:-2]
        if word.endswith('s') and not word.endswith('ss'):
            return word[:-1]
    return word


def _within(a: str, b: str, limit: int) -> bool:
    la, lb = len(a), len(b)
    if abs(la - lb) > limit:
        return False
    big = limit + 1
    prev = [j if j <= limit else big for j in range(lb + 1)]
    for i in range(1, la + 1):
        cur = [big] * (lb + 1)
        best = cur[0] = i if i <= limit else big
        ca = a[i - 1]
        for j in range(max(1, i - limit), min(lb, i + limit) + 1):
            v = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != b[j - 1]))
            if v > big:
                v = big
            cur[j] = v
            if v < best:
                best = v
        if best > limit:
            return False
        prev = cur
    return prev[lb] <= limit


@lru_cache(maxsize=65536)
def _gs_close(a: str, b: str) -> bool:
    if len(a) < 4 or len(b) < 4:
        return False
    return _within(a, b, 2 if max(len(a), len(b)) >= 12 else 1)


def _gs_word_hit(term: str, words: list[str], fuzzy: bool = True) -> bool:
    stem = _gs_stem(term)
    long = len(term) >= 2
    for word in words:
        if word == term or _gs_stem(word) == stem or (long and word.startswith(term)):
            return True
    alias = _GS_ALIAS_WORDS.get(term)
    if alias:
        n = len(alias)
        for i in range(max(1, len(words) - n + 1)):
            if tuple(words[i:i + n]) == alias:
                return True
    if fuzzy and len(term) >= 4:
        for word in words:
            if _gs_close(term, word):
                return True
    return False


@lru_cache(maxsize=64)
def _prep(q: str) -> tuple[str, tuple[str, ...]]:
    words = [_gs_stem(w) for w in q.split()]
    return q.replace(' ', ''), tuple([w for w in words if w not in _GS_STOP] or words)


def _rank(q: str, t: str, extra: str = ''):
    if not q:
        return 0
    if not t:
        return None
    if t == q:
        return 0
    qc, terms = _prep(q)
    tc = t.replace(' ', '')
    if t.startswith(q) or tc.startswith(qc):
        return 1
    if q in t or (len(qc) >= 3 and qc in tc):
        return 2
    hay = t.split()
    if all([_gs_word_hit(x, hay, False) for x in terms]):
        return 3
    more = f'{t} {_fold(extra)}'.split() if extra else None
    if more is not None and all([_gs_word_hit(x, more, False) for x in terms]):
        return 4
    if all([_gs_word_hit(x, hay) for x in terms]):
        return 5
    if more is not None and all([_gs_word_hit(x, more) for x in terms]):
        return 6
    if 4 <= len(qc) <= 40 and 4 <= len(tc) <= 68 and _within(qc, tc, 1 if max(len(qc), len(tc)) < 12 else 2):
        return 5
    return None


@lru_cache(maxsize=8192)
def _score(query: str, title: str, extra: str = ''):
    return _rank(_fold(query), _fold(title), extra)


def _matches(query: str, text: str) -> bool:
    return not _fold(query) or _score(query, text) is not None


@lru_cache(maxsize=4096)
def _highlight_spans(text: str, query: str) -> list[tuple[int, int]]:
    source = _ud.normalize('NFKD', str(text or '').casefold())
    chars: list[str] = []
    positions: list[int] = []
    for index, ch in enumerate(source):
        if _ud.combining(ch):
            continue
        if ch == '&':
            for part in ' and ':
                chars.append(part)
                positions.append(index)
        elif ch.isalnum() or ch.isspace() or '\u0400' <= ch <= '\u04ff' or '\u3040' <= ch <= '\u9fff':
            chars.append(' ' if ch.isspace() else ch)
            positions.append(index)
        else:
            chars.append(' ')
            positions.append(index)
    folded: list[str] = []
    kept: list[int] = []
    for ch, pos in zip(chars, positions):
        if ch == ' ' and (not folded or folded[-1] == ' '):
            continue
        folded.append(ch)
        kept.append(pos)
    packed = ''.join(ch for ch in folded if ch != ' ')
    packed_positions = [pos for ch, pos in zip(folded, kept) if ch != ' ']
    spans: list[tuple[int, int]] = []
    flat = ''.join(folded)
    for needle in _fold(query).split():
        if needle in _GS_STOP:
            continue
        for needle_text, mapping in ((flat, kept), (packed, packed_positions)):
            start = 0
            while needle:
                found = needle_text.find(needle, start)
                if found < 0:
                    break
                left = mapping[found]
                right = mapping[found + len(needle) - 1] + 1
                spans.append((left, max(left + 1, right)))
                start = found + len(needle)
    spans.sort()
    merged: list[tuple[int, int]] = []
    for left, right in spans:
        if merged and left <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], right))
        else:
            merged.append((left, right))
    return merged


@lru_cache(maxsize=16)
def _rounded_path(w: float, h: float) -> QPainterPath:
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, w, h), _RADIUS, _RADIUS)
    return path


class _LazyImages:
    __slots__ = ('_target',)

    def __init__(self):
        self._target = None

    def __getattr__(self, name):
        target = object.__getattribute__(self, '_target')
        if target is None:
            from src.core.artwork import images as target
            object.__setattr__(self, '_target', target)
        return getattr(target, name)

    def release(self, owner) -> None:
        target = object.__getattribute__(self, '_target')
        if target is not None:
            target.release(owner)

    def trim(self, limit: int) -> None:
        target = object.__getattribute__(self, '_target')
        if target is not None:
            target.trim(limit)


images = _LazyImages()
_FRAME = None
_PEEK = None
_PEEK_MODE = True


def _fit():
    global _FRAME
    if _FRAME is None:
        from src.core.artwork import FRAME
        _FRAME = FRAME
    return _FRAME


def _peek(src, size):
    global _PEEK, _PEEK_MODE
    if _PEEK is None:
        _PEEK = images.peek
    if _PEEK_MODE:
        try:
            return _PEEK(src, size, mode=_fit())
        except TypeError as exc:
            _PEEK_MODE = 'mode' not in str(exc)
    return _PEEK(src, size)


GRID, LIST = 'grid', 'list'


def play_sfx(name: str) -> None:
    try:
        from ..settings_page import get_sound_manager
        get_sound_manager().play(name)
    except Exception:
        pass

_SPACING = 14
_SIDE = 12
_TOP = 4
_HEADER_GAP = 20
_LIFT = 8
_PRESS_LIFT = 5
_RADIUS = 6
_BAR_W = 6
_CAPTION_H = 36
_CAPTION_GAP = 8
_WHEEL_PX = 120
_ROW_H, _ROW_GAP = 76, 4
_THUMB_W, _THUMB_H = 48, 68
_STRIP_GAP, _STRIP_PAD = 12, 2
_MARQ_BIG = 1000000

_BAR_CSS = (
    'QScrollBar:{o} {{ {dim}: 6px; background: transparent; margin: 0; border: none; }}'
    'QScrollBar::handle:{o} {{ background: {handle}; border-radius: 3px; min-{long}: 24px; }}'
    'QScrollBar::add-line:{o}, QScrollBar::sub-line:{o} {{ {long}: 0; border: none; }}'
    'QScrollBar::add-page:{o}, QScrollBar::sub-page:{o} {{ background: none; }}')

_AL_LT = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
_AL_LV = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
_AL_HT = int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
_AL_WRAP = int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap)
_COVER_BUDGET = 40 << 20


def attrs_subtitle(*attrs: str, labels: dict | None = None):
    labels = labels or {}

    def fn(entry) -> str:
        parts = []
        for attr in attrs:
            value = getattr(entry, attr, None)
            if value:
                parts.append(str(labels.get(value, value)) if isinstance(value, str) else str(value))
        return ' · '.join(parts)
    return fn


def default_colors() -> tuple[QColor, QColor, QColor]:
    r = g = b = 255 if isDarkTheme() else 0
    return QColor(r, g, b, 225), QColor(r, g, b, 150), QColor(r, g, b, 36)


def _strong() -> QColor:
    strong = QColor(str(palette().get('primary_text') or ('#ffffff' if isDarkTheme() else '#1a1a1a')))
    return strong if strong.isValid() else QColor(128, 128, 128)


def grid_colors() -> tuple[QColor, QColor, QColor]:
    p = palette()
    strong = QColor(str(p.get('primary_text') or ('#ffffff' if isDarkTheme() else '#1a1a1a')))
    if not strong.isValid():
        strong = QColor(128, 128, 128)
    muted = p.get('muted') or p.get('secondary_text') or p.get('primary_text')
    muted_color = QColor(str(muted)) if muted else QColor(128, 128, 128)
    if not muted_color.isValid():
        muted_color = QColor(128, 128, 128)
    base = 255 if isDarkTheme() else 0
    return strong, muted_color, QColor(base, base, base, 36)


_SHADOWS: dict = {}
_COVERS: OrderedDict = OrderedDict()
_COVER_BYTES = [0]
_HOVER_RESET_EVENTS = frozenset({QEvent.Type.Leave, QEvent.Type.Hide, QEvent.Type.WindowDeactivate})


def _cover_store(key, pm: QPixmap) -> QPixmap:
    _COVERS[key] = pm
    _COVER_BYTES[0] += pm.width() * pm.height() * 4
    while _COVER_BYTES[0] > _COVER_BUDGET and len(_COVERS) > 1:
        _COVER_BYTES[0] -= (lambda v: v.width() * v.height() * 4)(_COVERS.popitem(last=False)[1])
    return pm


class _SlimBar(QScrollBar):

    def __init__(self, orientation, color_fn, parent=None):
        super().__init__(orientation, parent)
        self._color_fn = color_fn
        self._hover = False
        self._drag_off = None
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, False)

    def _vert(self) -> bool:
        return self.orientation() == Qt.Orientation.Vertical

    def _geom(self) -> tuple[int, int]:
        length = self.height() if self._vert() else self.width()
        span = self.maximum() - self.minimum()
        if span <= 0 or length <= 0:
            return 0, 0
        handle = max(24, min(length, int(length * self.pageStep() / (span + self.pageStep()))))
        pos = int((length - handle) * (self.value() - self.minimum()) / span)
        return pos, handle

    def paintEvent(self, event) -> None:
        pos, handle = self._geom()
        if handle <= 0:
            return
        color = QColor(self._color_fn())
        color.setAlpha(190 if (self._hover or self._drag_off is not None) else 120)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        w, h = self.width(), self.height()
        rect = QRectF(0, pos, w, handle) if self._vert() else QRectF(pos, 0, handle, h)
        r = (w if self._vert() else h) / 2
        p.drawRoundedRect(rect, r, r)

    def _coord(self, event) -> int:
        point = event.position().toPoint()
        return point.y() if self._vert() else point.x()

    def mousePressEvent(self, event) -> None:
        pos, handle = self._geom()
        c = self._coord(event)
        if pos <= c <= pos + handle:
            self._drag_off = c - pos
        else:
            self.setValue(self.value() + (self.pageStep() if c > pos else -self.pageStep()))
        self.update()
        event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._drag_off is None:
            return
        length = self.height() if self._vert() else self.width()
        _pos, handle = self._geom()
        room = max(1, length - handle)
        frac = min(1.0, max(0.0, (self._coord(event) - self._drag_off) / room))
        self.setValue(round(self.minimum() + frac * (self.maximum() - self.minimum())))
        event.accept()

    def mouseReleaseEvent(self, event) -> None:
        self._drag_off = None
        self.update()
        event.accept()

    def enterEvent(self, event) -> None:
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover = False
        self.update()
        super().leaveEvent(event)


class _WheelPump(QObject):
    def __init__(self, area, parent=None):
        super().__init__(parent or area)
        self._area = area
        self._anim = QVariantAnimation(self, duration=160, easingCurve=QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(lambda v: area.verticalScrollBar().setValue(round(v)))

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Type.Wheel:
            bar = self._area.verticalScrollBar()
            pixels = event.pixelDelta().y()
            delta = pixels if pixels else -event.angleDelta().y() / 120 * _WHEEL_PX
            self._anim.stop()
            if pixels or not animations_enabled():
                bar.setValue(round(max(0, min(bar.maximum(), bar.value() + delta))))
            else:
                base = self._anim.endValue() if self._anim.state() == QVariantAnimation.State.Running else bar.value()
                self._anim.setStartValue(float(bar.value()))
                self._anim.setEndValue(float(max(0, min(bar.maximum(), base + delta))))
                self._anim.start()
            return True
        return super().eventFilter(obj, event)


def slim_scroll_bar(area: QAbstractScrollArea) -> None:
    bar = _SlimBar(Qt.Orientation.Vertical, _strong, area)
    area.setVerticalScrollBar(bar)
    bar.setFixedWidth(_BAR_W)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    area.viewport().installEventFilter(_WheelPump(area))


class _PosterView(QAbstractScrollArea):
    poster_clicked = Signal(object)
    context_requested = Signal(object, QPoint)
    hovered = Signal(object)
    visible_changed = Signal(list)

    _MARGIN_PX = 600
    _SNAP = False
    _HOVER_CURSOR = Qt.CursorShape.PointingHandCursor

    def __init__(self, parent, *, vertical, cell_w, poster_h, cover_attrs, key_attr, title_attr,
                 tooltip_fn, subtitle_fn, show_caption, fallback_icon_fn, colors_fn,
                 img_size=None, cell_h=None, meta_fn=None, search_fn=None, badge_fn=None):
        super().__init__(parent)
        self._badge_fn = badge_fn
        self._vertical = vertical
        self._cw, self._ph, self._caption = cell_w, poster_h, show_caption
        self._fixed_cell_h = cell_h is not None
        self._cell_h = cell_h if cell_h is not None else (
            _LIFT + poster_h + ((_CAPTION_GAP + _CAPTION_H) if show_caption else 0))
        self._img = tuple(img_size) if img_size else (cell_w, poster_h)
        self._cover_attrs, self._key_attr, self._title_attr = cover_attrs, key_attr, title_attr
        self._tooltip_fn, self._subtitle_fn, self._icon_fn = tooltip_fn, subtitle_fn, fallback_icon_fn
        self._meta_fn = meta_fn
        self._search_fn = search_fn
        self._colors_fn = colors_fn or default_colors
        self._rowmode = False

        self._entries: list = []
        self._lower: list[str] = []
        self._keys: set = set()
        self._rows: list[int] = []
        self._query = ''
        self._fq = ''
        self._pending: dict[int, int] = {}
        self._failed: set[int] = set()
        self._synced_span: tuple[int, int] | None = None
        self._lift: dict[int, float] = {}
        self._marq: dict[int, list] = {}
        self._hover: int | None = None
        self._pressed: int | None = None
        self._icons: dict[int, object] = {}
        self._elide: dict[tuple, str] = {}
        self._static: dict[tuple, QStaticText] = {}
        self._hot = QColor(0, 0, 0)
        self._ready_queue: list = []
        self._ready_gen = 0
        self._img_retries: dict[str, int] = {}
        self.is_scrolling = False

        self._settle = QTimer(self, singleShot=True, interval=120)
        self._ticker = QTimer(self, interval=16)
        self._wheel = QVariantAnimation(self, duration=160, easingCurve=QEasingCurve.Type.OutCubic)
        base = QFont(self.font())
        self._f_title, self._f_small = QFont(base), QFont(base)
        self._f_title.setPixelSize(13)
        self._f_title.setWeight(QFont.Weight.DemiBold)
        self._f_small.setPixelSize(12)
        self._fm_title = QFontMetrics(self._f_title)
        self._fm_small = QFontMetrics(self._f_small)
        self._text, self._muted, self._tint = self._colors_fn()

        self.setFrameShape(QAbstractScrollArea.Shape.NoFrame)
        self.viewport().setAutoFillBackground(False)
        self.viewport().setMouseTracking(True)
        (self.setHorizontalScrollBarPolicy if vertical else self.setVerticalScrollBarPolicy)(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        slim = _SlimBar(Qt.Orientation.Vertical if vertical else Qt.Orientation.Horizontal, _strong, self)
        (self.setVerticalScrollBar if vertical else self.setHorizontalScrollBar)(slim)
        bar = self._bar()
        (bar.setFixedWidth if vertical else bar.setFixedHeight)(_BAR_W)
        bar.valueChanged.connect(self._on_scroll)
        self._settle.timeout.connect(self._on_settled)
        self._ticker.timeout.connect(self._step_lift)
        self._wheel.valueChanged.connect(lambda v: self._bar().setValue(round(v)))
        qconfig.themeChanged.connect(self._on_theme)

    def set_entries(self, entries) -> None:
        self.clear()
        self.append_entries(entries)

    def append_entries(self, entries) -> None:
        keys, items, lower, rows = self._keys, self._entries, self._lower, self._rows
        key_attr, fq = self._key_attr, self._fq
        added = False
        for entry in entries:
            key = getattr(entry, key_attr, None)
            key = id(entry) if key is None else key
            if key in keys:
                continue
            keys.add(key)
            items.append(entry)
            text = self._entry_search_text(entry)
            lower.append(text)
            if not fq or _rank(fq, text) is not None:
                rows.append(len(items) - 1)
            added = True
        if added:
            self._layout()

    def append_entries_ready(self, entries, on_done=None, preload: int = 24, timeout_ms: int = 2500) -> None:
        entries = list(entries)
        size = self._img_size()
        batch = {'entries': entries, 'ready': [True] * len(entries), 'ptr': 0, 'on_done': on_done}
        waiting: dict = {}
        for i, entry in enumerate(entries[:preload]):
            src = next((str(v) for v in (getattr(entry, a, None) for a in self._cover_attrs) if v), '')
            if src and _peek(src, size) is None:
                batch['ready'][i] = False
                waiting.setdefault(src, []).append(i)
        self._ready_queue.append(batch)
        epoch = self._ready_gen

        def arrived(src, _pixmap=None) -> None:
            for i in waiting.get(src, ()):
                batch['ready'][i] = True
            self._pump_ready(epoch)

        def expire() -> None:
            batch['ready'][:] = [True] * len(batch['ready'])
            self._pump_ready(epoch)

        for src in waiting:
            images.get(src, size, partial(arrived, src), mode=_fit(), owner=self)
        if waiting:
            QTimer.singleShot(timeout_ms, expire)
        self._pump_ready(epoch)

    def _pump_ready(self, epoch: int) -> None:
        if epoch != self._ready_gen:
            return
        queue = self._ready_queue
        while queue:
            batch = queue[0]
            items, ready = batch['entries'], batch['ready']
            end = batch['ptr']
            while end < len(items) and ready[end]:
                end += 1
            if end > batch['ptr']:
                self.append_entries(items[batch['ptr']:end])
                batch['ptr'] = end
            if batch['ptr'] < len(items):
                return
            queue.pop(0)
            if batch['on_done'] is not None:
                batch['on_done']()

    def refresh_covers(self) -> None:
        self._failed.clear()
        self._sync(True)
        self.viewport().update()

    def clear(self) -> None:
        self._ready_gen += 1
        self._ready_queue = []
        self._entries, self._lower, self._keys = [], [], set()
        self._query = self._fq = ''
        self._rebuild_rows()

    def count_entries(self) -> int:
        return len(self._entries)

    def _set_query(self, query: str) -> None:
        self._query = str(query or '').strip()
        self._fq = _fold(self._query)

    def filter_by_title(self, query: str) -> None:
        self._set_query(query)
        self._rebuild_rows()

    def set_highlight(self, query: str) -> None:
        self._set_query(query)
        self.viewport().update()

    def refresh(self) -> None:
        self._layout()

    def set_show_caption(self, on: bool) -> None:
        on = bool(on)
        if on == self._caption:
            return
        self._caption = on
        if not self._fixed_cell_h:
            self._cell_h = _LIFT + self._ph + ((_CAPTION_GAP + _CAPTION_H) if on else 0)
        self._reset_requests()
        self._layout()
        self.viewport().update()

    def _layout(self) -> None:
        raise NotImplementedError

    def _span(self, margin: int) -> tuple[int, int]:
        raise NotImplementedError

    def _cell_rect(self, pos: int) -> QRect:
        raise NotImplementedError

    def _hit(self, point: QPoint) -> int | None:
        raise NotImplementedError

    def _on_offset_changed(self) -> None:
        pass

    def _bar(self):
        return self.verticalScrollBar() if self._vertical else self.horizontalScrollBar()

    def _rebuild_rows(self) -> None:
        fq = self._fq
        if fq:
            scored = []
            for index, text in enumerate(self._lower):
                value = _rank(fq, text)
                if value is not None:
                    scored.append((value, index))
            scored.sort()
            self._rows = [index for _value, index in scored]
        else:
            self._rows = list(range(len(self._entries)))
        self._reset_requests()
        self._layout()

    def _reset_requests(self) -> None:
        images.release(self)
        self._synced_span = None
        self._pending.clear()
        self._failed.clear()
        self._lift.clear()
        self._marq.clear()
        self._elide.clear()
        self._hover = self._pressed = None

    def _entry(self, pos: int):
        return self._entries[self._rows[pos]]

    def _entry_search_text(self, entry) -> str:
        if self._search_fn is not None:
            try:
                value = self._search_fn(entry)
                if value:
                    return _fold(value)
            except Exception:
                pass
        return _fold(getattr(entry, self._title_attr, '') or '')

    def _title(self, pos: int) -> str:
        return getattr(self._entries[self._rows[pos]], self._title_attr, '') or ''

    def _meta(self, pos: int) -> str:
        if self._meta_fn is None:
            return ''
        try:
            return str(self._meta_fn(self._entries[self._rows[pos]]) or '')
        except Exception:
            return ''

    def _src(self, pos: int) -> str:
        entry = self._entries[self._rows[pos]]
        for attr in self._cover_attrs:
            value = getattr(entry, attr, None)
            if value:
                return str(value)
        return ''

    def _img_size(self) -> tuple[int, int]:
        return (_THUMB_W, _THUMB_H) if self._rowmode else self._img

    def _sync(self, force: bool = True) -> None:
        lo, hi = self._span(self._MARGIN_PX)
        if not force and self._synced_span == (lo, hi):
            return
        self._synced_span = (lo, hi)
        vlo, vhi = self._span(0)
        if vhi >= vlo:
            entries, rows = self._entries, self._rows
            self.visible_changed.emit([entries[rows[p]] for p in range(vlo, vhi + 1)])
        pending, failed = self._pending, self._failed
        for pos in [p for p in pending if not lo <= p <= hi]:
            images.cancel(pending.pop(pos))
        if failed:
            self._failed = failed = {p for p in failed if lo <= p <= hi}
        size = self._img_size()
        src_of = self._src
        for pos in range(lo, hi + 1):
            if pos in pending or pos in failed:
                continue
            src = src_of(pos)
            if not src or _peek(src, size) is not None:
                continue
            token = images.get(src, size, partial(self._on_image, pos, src), mode=_fit(), owner=self)
            if token:
                pending[pos] = token

    def _on_image(self, pos: int, src: str, pixmap) -> None:
        self._pending.pop(pos, None)
        if pos >= len(self._rows) or self._src(pos) != src:
            return
        if pixmap.isNull():
            self._failed.add(pos)
            retries = self._img_retries
            if retries.get(src, 0) < 3:
                retries[src] = retries.get(src, 0) + 1
                QTimer.singleShot(2000 * retries[src], self.refresh_covers)
        lo, hi = self._span(0)
        if lo <= pos <= hi:
            self.viewport().update(self._cell_rect(pos))

    def _on_scroll(self, _value=0) -> None:
        self.is_scrolling = True
        self._settle.start()
        self._on_offset_changed()
        self._sync(force=False)
        self.viewport().update()

    def _hit_under_cursor(self) -> int | None:
        vp = self.viewport()
        if not vp.underMouse():
            return None
        point = vp.mapFromGlobal(QCursor.pos())
        return self._hit(point) if vp.rect().contains(point) else None

    def _on_settled(self) -> None:
        self.is_scrolling = False
        self._set_hover(self._hit_under_cursor())

    def _smooth_scroll(self, delta: float) -> None:
        bar = self._bar()
        if not animations_enabled():
            self._wheel.stop()
            bar.setValue(round(max(0, min(bar.maximum(), bar.value() + delta))))
            return
        running = self._wheel.state() == QVariantAnimation.State.Running
        base = self._wheel.endValue() if running else bar.value()
        self._wheel.stop()
        self._wheel.setStartValue(float(bar.value()))
        self._wheel.setEndValue(float(max(0, min(bar.maximum(), base + delta))))
        self._wheel.start()

    def _on_theme(self, *_args) -> None:
        QTimer.singleShot(0, self._apply_colors)

    def _style_bar(self) -> None:
        self._bar().update()

    def _apply_colors(self) -> None:
        self._style_bar()
        self._text, self._muted, self._tint = self._colors_fn()
        self._icons.clear()
        self.viewport().update()

    def _target(self, pos: int) -> float:
        if pos != self._hover or self.is_scrolling:
            return 0.0
        return _PRESS_LIFT if self._pressed == pos else _LIFT

    def _set_hover(self, pos: int | None) -> None:
        if pos != self._hover:
            old, self._hover = self._hover, pos
            if old is not None:
                self._marq.pop(old, None)
            self.viewport().setCursor(self._HOVER_CURSOR if pos is not None else Qt.CursorShape.ArrowCursor)
            for p in (old, pos):
                if p is not None and p < len(self._rows):
                    goal = self._target(p)
                    if not animations_enabled() or self._SNAP:
                        if goal:
                            self._lift[p] = goal
                        else:
                            self._lift.pop(p, None)
                    self.viewport().update(self._cell_rect(p))
            self.hovered.emit(self._entry(pos) if pos is not None and pos < len(self._rows) else None)
        if not animations_enabled():
            return
        if not self._ticker.isActive():
            self._ticker.start()

    def _marquee_dims(self, pos: int) -> tuple[int, int]:
        title = self._title(pos)
        if self._rowmode:
            cell = self._cell_rect(pos)
            x = cell.x() + 12 + _THUMB_W + 14
            width = max(0, cell.right() - x - 12)
            badge = self._badge(pos)
            return self._fm_title.horizontalAdvance(title), (width - 24 * len(badge)) if badge else width
        fm = self._fm_title if self._meta(pos) else self._fm_small
        return fm.horizontalAdvance(title), self._cw

    def _marquee_tick(self) -> bool:
        pos = self._hover
        if pos is None or self.is_scrolling or pos >= len(self._rows):
            return False
        state = self._marq.get(pos)
        if state is None:
            text_w, box_w = self._marquee_dims(pos)
            if text_w <= box_w:
                return False
            state = self._marq[pos] = [0.0, 1, 45, float(text_w - box_w)]
            self.viewport().update(self._cell_rect(pos))
            return True
        if state[2]:
            state[2] -= 1
            return True
        state[0] += state[1] * 1.2
        if state[0] >= state[3]:
            state[0] = state[3]
            state[1] = -1
            state[2] = 75
        elif state[0] <= 0:
            state[0] = 0.0
            state[1] = 1
            state[2] = 30
        self.viewport().update(self._cell_rect(pos))
        return True

    def _step_lift(self) -> None:
        moving = self._marquee_tick()
        lift, hover = self._lift, self._hover
        for pos in set(lift) | ({hover} - {None}):
            now, goal = lift.get(pos, 0.0), self._target(pos)
            now += (goal - now) * 0.35
            if abs(goal - now) < 0.4:
                now = goal
            if now:
                lift[pos] = now
            else:
                lift.pop(pos, None)
            moving = moving or now != goal
            if pos < len(self._rows):
                self.viewport().update(self._cell_rect(pos))
        if not moving:
            self._ticker.stop()

    def mouseMoveEvent(self, event) -> None:
        point = event.position().toPoint()
        pos = None if self.is_scrolling or not self.viewport().rect().contains(point) else self._hit(point)
        if pos is not None and pos != self._hover:
            play_sfx('hover')
        self._set_hover(pos)

    def leaveEvent(self, event) -> None:
        self._pressed = None
        self._set_hover(None)

    def mousePressEvent(self, event) -> None:
        pos = self._hit(event.position().toPoint())
        if pos is None:
            return
        if event.button() == Qt.MouseButton.RightButton:
            self.context_requested.emit(self._entry(pos), event.globalPosition().toPoint())
        elif event.button() == Qt.MouseButton.LeftButton:
            self._pressed = pos
            self._set_hover(pos)

    def _on_middle(self, pos: int) -> None:
        src = self._src(pos)
        if src:
            open_image(src, self.window(), self._title(pos), _peek(src, self._img_size()))

    def mouseReleaseEvent(self, event) -> None:
        pressed, self._pressed = self._pressed, None
        if event.button() == Qt.MouseButton.MiddleButton:
            pos = self._hit(event.position().toPoint())
            if pos is not None:
                self._on_middle(pos)
            return
        if event.button() != Qt.MouseButton.LeftButton or pressed is None:
            return
        if self._hit(event.position().toPoint()) == pressed:
            play_sfx('click')
            self.poster_clicked.emit(self._entry(pressed))
        self._set_hover(self._hover)

    def viewportEvent(self, event) -> bool:
        kind = event.type()
        if kind in _HOVER_RESET_EVENTS:
            self._pressed = None
            self._set_hover(None)
        if kind == QEvent.Type.ToolTip:
            pos = self._hit(event.pos())
            if pos is None:
                QToolTip.hideText()
            else:
                entry = self._entry(pos)
                tip = self._tooltip_fn(entry) if self._tooltip_fn else self._title(pos)
                QToolTip.showText(event.globalPos(), tip, self.viewport())
            return True
        return super().viewportEvent(event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._layout()

    def paintEvent(self, event) -> None:
        lo, hi = self._span(0)
        if hi < lo:
            return
        p = QPainter(self.viewport())
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        dirty = event.rect()
        paint = self._paint_row if self._rowmode else self._paint_card
        if self._query:
            self._hot = QColor(palette().get('accent', '#4f7cff'))
        rect_of = self._cell_rect
        for pos in range(lo, hi + 1):
            cell = rect_of(pos)
            if cell.intersects(dirty):
                paint(p, pos, cell)
        p.end()

    def _clip(self, fm, text: str, width: int) -> str:
        key = (fm is self._fm_title, width, text)
        out = self._elide.get(key)
        if out is None:
            if len(self._elide) > 4096:
                self._elide.clear()
            out = self._elide[key] = fm.elidedText(text, Qt.TextElideMode.ElideRight, width)
        return out

    def _centered(self, p: QPainter, text: str, x: int, y: int, width: int) -> None:
        key = (text, width, p.font().pixelSize(), p.font().weight())
        st = self._static.get(key)
        if st is None:
            if len(self._static) > 2048:
                self._static.clear()
            st = self._static[key] = QStaticText(text)
            st.setTextWidth(width)
            st.setTextOption(QTextOption(Qt.AlignmentFlag.AlignHCenter))
            st.setPerformanceHint(QStaticText.PerformanceHint.AggressiveCaching)
            st.prepare(QTransform(), p.font())
        p.drawStaticText(x, y, st)

    def _runs(self, p: QPainter, text: str, spans, x: int, y: int, w: int, h: int, flags: int, base, fm) -> None:
        cursor, at, hot = x, 0, self._hot
        draw = p.drawText
        for left, right in spans:
            if left > at:
                part = text[at:left]
                p.setPen(base)
                draw(QRect(cursor, y, w, h), flags, part)
                cursor += fm.horizontalAdvance(part)
            part = text[left:right]
            p.setPen(hot)
            draw(QRect(cursor, y, w, h), flags, part)
            cursor += fm.horizontalAdvance(part)
            at = right
        if at < len(text):
            p.setPen(base)
            draw(QRect(cursor, y, w, h), flags, text[at:])

    def _paint_card(self, p: QPainter, pos: int, cell: QRect) -> None:
        cx, cy = cell.x(), cell.y()
        poster = QRectF(cx, cy + _LIFT - self._lift.get(pos, 0.0), self._cw, self._ph)
        titled = not self._caption
        self._paint_cover(p, pos, poster, 36 if titled else 48, titled)
        badge = self._badge(pos)
        if badge is not None:
            self._paint_badge(p, badge, poster)
        if titled:
            return
        bx, by, bw = cx, cy + _LIFT + self._ph + _CAPTION_GAP, self._cw
        title, meta = self._title(pos), self._meta(pos)
        title_h = 18 if meta else _CAPTION_H
        fm = self._fm_title if meta else self._fm_small
        base = self._text if meta else self._muted
        p.setFont(self._f_title if meta else self._f_small)
        p.setPen(base)
        scroll = self._marq.get(pos) if pos == self._hover else None
        text = title if scroll else self._clip(fm, title, bw)
        spans = _highlight_spans(text, self._query) if self._query else None
        if scroll:
            p.save()
            p.setClipRect(QRect(bx, by, bw, _CAPTION_H))
            if spans:
                self._runs(p, text, spans, bx - round(scroll[0]), by, _MARQ_BIG, title_h, _AL_LT, base, fm)
            else:
                p.drawText(QRect(bx - round(scroll[0]), by, _MARQ_BIG, title_h), _AL_LT, text)
            if meta:
                self._paint_meta(p, meta, bx, by, bw)
            p.restore()
            return
        if spans:
            start = bx + max(0, (bw - fm.horizontalAdvance(text)) // 2)
            self._runs(p, text, spans, start, by, bw, title_h, _AL_LT, base, fm)
        else:
            self._centered(p, text, bx, by, bw)
        if meta:
            self._paint_meta(p, meta, bx, by, bw)

    def _paint_meta(self, p: QPainter, meta: str, bx: int, by: int, bw: int) -> None:
        p.setFont(self._f_small)
        p.setPen(self._muted)
        p.drawText(QRect(bx, by + 18, bw, _CAPTION_H - 18), _AL_HT, self._clip(self._fm_small, meta, bw))

    def _paint_row(self, p: QPainter, pos: int, cell: QRect) -> None:
        glow = self._lift.get(pos, 0.0) / _LIFT
        if glow:
            shade = QColor(self._tint)
            shade.setAlpha(round(self._tint.alpha() * glow))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(shade)
            p.drawRoundedRect(cell, 8, 8)
        thumb = QRectF(cell.x() + 12, cell.y() + (cell.height() - _THUMB_H) / 2, _THUMB_W, _THUMB_H)
        self._paint_cover(p, pos, thumb, 24, False)
        x = cell.x() + 12 + _THUMB_W + 14
        width = max(0, cell.right() - x - 12)
        sub = self._subtitle_fn(self._entry(pos)) if self._subtitle_fn else ''
        top = cell.y() + (cell.height() - 42) // 2 if sub else cell.y()
        fm = self._fm_title
        p.setFont(self._f_title)
        p.setPen(self._text)
        badge = self._badge(pos)
        title_w = max(0, width - 24 * len(badge)) if badge else width
        scroll = self._marq.get(pos) if pos == self._hover else None
        title = self._title(pos)
        if not scroll:
            title = self._clip(fm, title, title_w)
        line_h = 20 if sub else cell.height()
        start_x = x - round(scroll[0]) if scroll else x
        if scroll:
            p.save()
            p.setClipRect(QRect(x, cell.y(), width, cell.height()))
        span_w = _MARQ_BIG if scroll else width
        spans = _highlight_spans(title, self._query) if self._query else None
        if spans:
            self._runs(p, title, spans, start_x, top, span_w, line_h, _AL_LV, self._text, fm)
        else:
            p.drawText(QRect(start_x, top, span_w, line_h), _AL_LV, title)
        if badge:
            bx = x + fm.horizontalAdvance(title) + 6
            for pix in badge:
                d = pix.devicePixelRatio() or 1.0
                w, h = pix.width() / d, pix.height() / d
                k = min(1.0, 16 / max(w, h))
                p.drawPixmap(QRectF(bx, top + line_h / 2 - h * k / 2, w * k, h * k), pix, QRectF(pix.rect()))
                bx += w * k + 4
        if sub:
            p.setFont(self._f_small)
            p.setPen(self._muted)
            sub = self._clip(self._fm_small, sub, width)
            p.drawText(QRect(x, top + 24, width, 18), _AL_LV, sub)
        if scroll:
            p.restore()

    def _cover(self, pixmap: QPixmap, w: float, h: float) -> QPixmap:
        dpr = self.devicePixelRatioF()
        key = (pixmap.cacheKey(), w, h, dpr)
        hit = _COVERS.get(key)
        if hit is not None:
            _COVERS.move_to_end(key)
            return hit
        out = QPixmap(max(1, round(w * dpr)), max(1, round(h * dpr)))
        out.setDevicePixelRatio(dpr)
        out.fill(Qt.GlobalColor.transparent)
        q = QPainter(out)
        q.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        q.setClipPath(_rounded_path(w, h))
        src = pixmap.devicePixelRatio() or 1
        pw, ph = pixmap.width() / src, pixmap.height() / src
        scale = min(w / pw, h / ph)
        tw, th = pw * scale, ph * scale
        q.drawPixmap(QRectF((w - tw) / 2, (h - th) / 2, tw, th), pixmap, QRectF(pixmap.rect()))
        q.end()
        return _cover_store(key, out)

    def _blank(self, w: float, h: float, icon_px: int) -> QPixmap:
        icon = self._icon(icon_px)
        dpr = self.devicePixelRatioF()
        key = ('blank', w, h, dpr, self._tint.rgba(), icon_px, icon.cacheKey() if icon is not None else 0)
        hit = _COVERS.get(key)
        if hit is not None:
            _COVERS.move_to_end(key)
            return hit
        out = QPixmap(max(1, round(w * dpr)), max(1, round(h * dpr)))
        out.setDevicePixelRatio(dpr)
        out.fill(Qt.GlobalColor.transparent)
        q = QPainter(out)
        q.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        q.setClipPath(_rounded_path(w, h))
        q.fillRect(QRectF(0, 0, w, h), self._tint)
        if icon is not None:
            q.drawPixmap(int(w / 2 - icon_px / 2), int(h / 2 - icon_px / 2), icon)
        q.end()
        return _cover_store(key, out)

    def _paint_cover(self, p: QPainter, pos: int, rect: QRectF, icon_px: int, titled: bool) -> None:
        src = self._src(pos)
        pixmap = _peek(src, self._img_size()) if src else None
        w, h = rect.width(), rect.height()
        if pixmap is not None and not pixmap.isNull():
            p.drawPixmap(rect.topLeft(), self._cover(pixmap, w, h))
            return
        if not titled:
            p.drawPixmap(rect.topLeft(), self._blank(w, h, icon_px))
            return
        p.save()
        p.translate(rect.x(), rect.y())
        p.setClipPath(_rounded_path(w, h))
        p.fillRect(QRectF(0, 0, w, h), self._tint)
        icon = self._icon(icon_px)
        if icon is not None:
            p.drawPixmap(int(w / 2 - icon_px / 2), int(h / 2 - icon_px), icon)
        p.setFont(self._f_small)
        p.setPen(self._text)
        p.drawText(QRectF(10, h / 2 + 4, w - 20, 60), _AL_WRAP, self._title(pos))
        p.restore()

    def _badge(self, pos: int):
        fn = self._badge_fn
        if fn is None:
            return None
        try:
            pixes = fn(self._entries[self._rows[pos]])
        except Exception:
            return None
        return [p for p in (pixes or ()) if p is not None and not p.isNull()] or None

    def _badge_shadow(self, pix):
        key = pix.cacheKey()
        sh = _SHADOWS.get(key)
        if sh is None:
            if len(_SHADOWS) > 256:
                _SHADOWS.clear()
            sh = QPixmap(pix)
            q = QPainter(sh)
            q.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
            q.fillRect(sh.rect(), QColor(0, 0, 0, 150))
            q.end()
            _SHADOWS[key] = sh
        return sh

    def _paint_badge(self, p: QPainter, pixes, rect: QRectF) -> None:
        p.save()
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        x = rect.right() - 8
        for pix in pixes:
            d = pix.devicePixelRatio() or 1.0
            w, h = pix.width() / d, pix.height() / d
            x -= w
            pt = QPointF(x, rect.top() + 8)
            p.drawPixmap(pt + QPointF(0, 1), self._badge_shadow(pix))
            p.drawPixmap(pt, pix)
            x -= 6
        p.restore()

    def _icon(self, size: int):
        if self._icon_fn is None:
            return None
        if size not in self._icons:
            self._icons[size] = self._icon_fn().pixmap(size, size)
        return self._icons[size]


class PosterGrid(_PosterView):
    download_requested = Signal(object)
    near_bottom = Signal()
    view_mode_changed = Signal(str)

    _NEAR_BOTTOM_THRESHOLD_PX = 2000

    def __init__(self, parent=None, *, header=None, cell_w=150, poster_h=210,
                 cover_attrs=('poster_path', 'poster_url'), key_attr='url', title_attr='title',
                 tooltip_fn=None, subtitle_fn=None, show_caption=False, fallback_icon_fn=None, colors_fn=None,
                 img_size=None, cell_h=None, side=_SIDE, top=_TOP, meta_fn=None, search_fn=None, badge_fn=None):
        self._header = header
        self._header_state = (True, 0)
        self._side, self._pad_top = side, top
        self._cols, self._gap, self._left, self._top = 1, _SPACING, side, top
        self._m_w, self._m_h, self._row_h = cell_w, _LIFT + poster_h, _LIFT + poster_h + _SPACING
        super().__init__(parent, vertical=True, cell_w=cell_w, poster_h=poster_h, cover_attrs=cover_attrs,
                         key_attr=key_attr, title_attr=title_attr, tooltip_fn=tooltip_fn, subtitle_fn=subtitle_fn,
                         show_caption=show_caption, fallback_icon_fn=fallback_icon_fn, colors_fn=colors_fn,
                         img_size=img_size, cell_h=cell_h, meta_fn=meta_fn, search_fn=search_fn, badge_fn=badge_fn)
        if header is not None:
            header.setParent(self.viewport())
            header.installEventFilter(self)
            self._header_state = (header.isHidden(), header.height())
            for name in ('poster_clicked', 'download_requested'):
                if hasattr(header, name):
                    getattr(header, name).connect(getattr(self, name).emit)

    @property
    def view_mode(self) -> str:
        return LIST if self._rowmode else GRID

    def set_view_mode(self, mode: str) -> None:
        if (mode == LIST) == self._rowmode:
            return
        first = self._span(0)[0]
        self._rowmode = mode == LIST
        self._reset_requests()
        self._layout()
        self._bar().setValue(0 if first == 0 else self._top + (first // self._cols) * self._row_h)
        self.view_mode_changed.emit(self.view_mode)

    def set_latest_entries(self, entries) -> None:
        if self._header is not None:
            self._header.set_entries(entries)

    def set_latest_section_visible(self, visible: bool) -> None:
        if self._header is not None:
            self._header.set_section_visible(visible)

    def eventFilter(self, obj, event) -> bool:
        if obj is self._header and event.type() in (QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.Hide):
            state = (obj.isHidden(), obj.height())
            if state != self._header_state:
                self._header_state = state
                self._layout()
        return super().eventFilter(obj, event)

    def _layout(self) -> None:
        vp = self.viewport()
        side = self._side
        avail = max(0, self.width() - _BAR_W) - 2 * side
        if self._rowmode:
            self._cols, self._gap, self._left = 1, 0, side
            self._m_w, self._m_h, self._row_h = avail, _ROW_H, _ROW_H + _ROW_GAP
        else:
            (self._cols, self._gap, self._left,
             self._m_w, self._m_h, self._row_h) = self._grid_metrics(avail)
        header_h = 0
        if self._header is not None and not self._header.isHidden():
            header_h = self._header.height() + _HEADER_GAP
            self._header.setFixedWidth(max(0, avail))
        self._top = self._pad_top + header_h
        rows = -(-len(self._rows) // self._cols)
        content_h = self._top + rows * self._row_h - (self._row_h - self._m_h if rows else 0)
        bar = self._bar()
        bar.setRange(0, max(0, content_h - vp.height()))
        bar.setPageStep(vp.height())
        bar.setSingleStep(self._row_h // 2)
        self._place_header()
        self._sync()
        vp.update()
        self._check_bottom()

    def _grid_metrics(self, avail: int) -> tuple:
        cols = max(1, (avail + _SPACING) // (self._cw + _SPACING))
        gap = _SPACING if cols == 1 else max(_SPACING, min(_SPACING * 4, (avail - cols * self._cw) // (cols - 1)))
        grid_w = cols * self._cw + (cols - 1) * gap
        return (cols, gap, self._side + max(0, (avail - grid_w) // 2),
                self._cw, self._cell_h, self._cell_h + _SPACING)

    def _place_header(self) -> None:
        if self._header is not None:
            self._header.move(self._side, self._pad_top - self._bar().value())

    def _check_bottom(self) -> None:
        bar = self._bar()
        if self._rows and bar.maximum() - bar.value() <= self._NEAR_BOTTOM_THRESHOLD_PX:
            self.near_bottom.emit()

    def _on_offset_changed(self) -> None:
        self._place_header()
        self._check_bottom()

    def _span(self, margin: int) -> tuple[int, int]:
        n = len(self._rows)
        value = self._bar().value()
        top = value - margin - self._top
        bottom = value + self.viewport().height() + margin - self._top
        if n == 0 or bottom <= 0:
            return 0, -1
        first_row = max(0, top) // self._row_h
        last_row = (bottom - 1) // self._row_h
        return first_row * self._cols, min(n - 1, (last_row + 1) * self._cols - 1)

    def _cell_rect(self, pos: int) -> QRect:
        row, col = divmod(pos, self._cols)
        return QRect(self._left + col * (self._m_w + self._gap),
                     self._top + row * self._row_h - self._bar().value(), self._m_w, self._m_h)

    def _hit(self, point: QPoint) -> int | None:
        col, dx = divmod(point.x() - self._left, self._m_w + self._gap)
        row, dy = divmod(point.y() + self._bar().value() - self._top, self._row_h)
        if not 0 <= col < self._cols or dx >= self._m_w or dy >= self._m_h or row < 0:
            return None
        pos = row * self._cols + col
        return pos if pos < len(self._rows) else None

    def wheelEvent(self, event) -> None:
        pixels = event.pixelDelta().y()
        if pixels:
            self._wheel.stop()
            self._bar().setValue(self._bar().value() - pixels)
        else:
            self._smooth_scroll(-event.angleDelta().y() / 120 * _WHEEL_PX)
        event.accept()


class PosterStrip(_PosterView):
    def __init__(self, parent=None, *, cell_w=138, poster_h=207, cover_attrs=('poster_url',), key_attr='id',
                 title_attr='title', tooltip_fn=None, show_caption=True, fallback_icon_fn=None, colors_fn=None,
                 img_size=None, cell_h=None, meta_fn=None, gap=_STRIP_GAP, pad=_STRIP_PAD, top=0, height=None):
        self._sgap, self._spad, self._stop = gap, pad, top
        super().__init__(parent, vertical=False, cell_w=cell_w, poster_h=poster_h, cover_attrs=cover_attrs,
                         key_attr=key_attr, title_attr=title_attr, tooltip_fn=tooltip_fn, subtitle_fn=None,
                         show_caption=show_caption, fallback_icon_fn=fallback_icon_fn, colors_fn=colors_fn,
                         img_size=img_size, cell_h=cell_h, meta_fn=meta_fn)
        self.setFixedHeight(height if height is not None else self._cell_h + top + _BAR_W + 8)

    def _layout(self) -> None:
        stride = self._cw + self._sgap
        content_w = 2 * self._spad + max(0, len(self._rows) * stride - self._sgap)
        bar = self._bar()
        bar.setRange(0, max(0, content_w - self.viewport().width()))
        bar.setPageStep(self.viewport().width())
        bar.setSingleStep(stride)
        self._sync()
        self.viewport().update()

    def _span(self, margin: int) -> tuple[int, int]:
        n = len(self._rows)
        if not n:
            return 0, -1
        stride = self._cw + self._sgap
        value = self._bar().value()
        lo = max(0, (value - margin - self._spad) // stride)
        hi = min(n - 1, (value + self.viewport().width() + margin - self._spad) // stride)
        return (lo, hi) if hi >= lo else (0, -1)

    def _cell_rect(self, pos: int) -> QRect:
        return QRect(self._spad + pos * (self._cw + self._sgap) - self._bar().value(), self._stop, self._cw, self._cell_h)

    def _hit(self, point: QPoint) -> int | None:
        x = point.x() + self._bar().value() - self._spad
        pos, dx = divmod(x, self._cw + self._sgap)
        if x < 0 or dx >= self._cw or not self._stop <= point.y() < self._stop + self._cell_h or pos >= len(self._rows):
            return None
        return pos

    def wheelEvent(self, event) -> None:
        pixels = event.pixelDelta().x()
        notches = event.angleDelta().x() / 120
        if not notches and not pixels and event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            notches = event.angleDelta().y() / 120
        if pixels:
            self._wheel.stop()
            self._bar().setValue(self._bar().value() - pixels)
        elif notches:
            self._smooth_scroll(-notches * _WHEEL_PX)
        else:
            event.ignore()
            return
        event.accept()


class ViewModeButton(TransparentToolButton):
    def __init__(self, *grids: PosterGrid, parent=None, list_tip: str = 'List view', grid_tip: str = 'Grid view'):
        super().__init__(parent)
        self._tips = {GRID: list_tip, LIST: grid_tip}
        self._grids: list[PosterGrid] = []
        self._mode = grids[0].view_mode if grids else GRID
        self.setFixedSize(32, 32)
        self.clicked.connect(lambda: self.set_mode(GRID if self._mode == LIST else LIST))
        for grid in grids:
            self.bind(grid)
        self._sync()

    def bind(self, grid: PosterGrid) -> None:
        self._grids.append(grid)
        grid.set_view_mode(self._mode)

    def set_mode(self, mode: str) -> None:
        self._mode = mode
        for grid in self._grids:
            grid.set_view_mode(mode)
        self._sync()

    def _sync(self) -> None:
        names = ('MENU', 'ALIGNMENT', 'VIEW') if self._mode == GRID else ('APPLICATION', 'TILES', 'VIEW')
        self.setIcon(next(getattr(FluentIcon, n) for n in names if hasattr(FluentIcon, n)))
        self.setToolTip(self._tips[self._mode])