from __future__ import annotations

import re as _re
import unicodedata as _ud
from collections import OrderedDict
from contextlib import contextmanager
from functools import lru_cache, partial

from rapidfuzz.distance import Levenshtein

from PySide6.QtCore import QEasingCurve, QEvent, QObject, QPoint, QRect, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QFontMetrics, QPainter, QPainterPath, QPixmap, QStaticText, QTextOption, QTransform
from PySide6.QtWidgets import QAbstractScrollArea, QScrollBar, QWidget
from qfluentwidgets import FluentIcon, IndeterminateProgressRing, TransparentToolButton, isDarkTheme, qconfig, themeColor

from src.core.theme import palette, animations_enabled
from .image_view import open_image

_GS_WORDS = {
    'one': '1', 'two': '2', 'three': '3', 'four': '4', 'five': '5', 'six': '6', 'seven': '7', 'eight': '8',
    'nine': '9', 'ten': '10', 'ii': '2', 'iii': '3', 'iv': '4', 'v': '5', 'vi': '6', 'vii': '7', 'viii': '8',
    'ix': '9', 'x': '10', 'xi': '11', 'xii': '12'}
_GS_ALIAS_WORDS = {k: tuple(v.split()) for k, v in {
    'gta': 'grand theft auto', 'rdr': 'red dead redemption', 'lotr': 'lord of the rings', 'nfs': 'need for speed',
    'cod': 'call of duty', 'dbz': 'dragon ball z', 'aot': 'attack on titan', 'got': 'game of thrones'}.items()}
_GS_STOP = frozenset({'the', 'a', 'an', 'of', 'and', 'to', 'in', 'on', 'for'})
_GS_NOISE = _re.compile(r'[\W_]+')
_GS_TOKEN = _re.compile(r'[^\W_]+|[&+]')
_GS_TABLE = {ord('&'): ' and ', ord('+'): ' and ', ord("'"): None, 0x2019: None, ord('`'): None}
_FUZZY_BELOW = 8


def _put(cache: dict, key, value, limit: int):
    if len(cache) >= limit:
        del cache[next(iter(cache))]
    cache[key] = value
    return value


def _fold(text: str) -> str:
    text = str(text or '')
    if text.isascii():
        plain = text.lower()
    else:
        plain = ''.join(c for c in _ud.normalize('NFKD', _ud.normalize('NFKC', text).casefold()) if not _ud.combining(c))
    return ' '.join([_GS_WORDS.get(w, w) for w in _GS_NOISE.sub(' ', plain.translate(_GS_TABLE)).split()])


_fold_q = lru_cache(maxsize=256)(_fold)


@lru_cache(maxsize=32768)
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
    return Levenshtein.distance(a, b, score_cutoff=limit) <= limit


def _gs_close(a: str, b: str) -> bool:
    la, lb = len(a), len(b)
    if la < 4 or lb < 4:
        return False
    limit = 2 if max(la, lb) >= 12 else 1
    return abs(la - lb) <= limit and _within(a, b, limit)


def _hit_word(term: str, words: tuple, stems: tuple, fuzzy: bool) -> bool:
    long = len(term) >= 2
    for word, stem in zip(words, stems):
        if word == term or stem == term or (long and word.startswith(term)):
            return True
    alias = _GS_ALIAS_WORDS.get(term)
    if alias:
        n = len(alias)
        if any(words[i:i + n] == alias for i in range(len(words) - n + 1)):
            return True
    return fuzzy and len(term) >= 4 and any(_gs_close(term, w) for w in words)


@lru_cache(maxsize=64)
def _prep(q: str) -> tuple[str, str, tuple[str, ...]]:
    stems = [_gs_stem(w) for w in q.split()]
    return q, q.replace(' ', ''), tuple([w for w in stems if w not in _GS_STOP] or stems)


def _doc(text: str) -> tuple:
    t = _fold(text)
    words = tuple(t.split())
    return t, t.replace(' ', ''), words, tuple(map(_gs_stem, words))


def _rank(qq: tuple, doc: tuple):
    q, qc, terms = qq
    t, tc, words, stems = doc
    if t == q:
        return 0
    if t.startswith(q) or tc.startswith(qc):
        return 1
    if q in t or (len(qc) >= 3 and qc in tc):
        return 2
    if all(_hit_word(x, words, stems, False) for x in terms):
        return 3
    return None


def _fuzzy(qq: tuple, doc: tuple) -> bool:
    _, qc, terms = qq
    _, tc, words, stems = doc
    if all(_hit_word(x, words, stems, True) for x in terms):
        return True
    return 4 <= len(qc) <= 40 and 4 <= len(tc) <= 68 and _within(qc, tc, 1 if max(len(qc), len(tc)) < 12 else 2)


def _match(qq: tuple, doc: tuple) -> bool:
    return _rank(qq, doc) is not None or _fuzzy(qq, doc)


def _search(qq: tuple, docs: list, base: list | None = None) -> list[int]:
    ids = range(len(docs)) if base is None else base
    hits = [(r, i) for i in ids if (r := _rank(qq, docs[i])) is not None]
    if len(hits) < _FUZZY_BELOW:
        seen = {i for _, i in hits}
        hits += [(5, i) for i in ids if i not in seen and _fuzzy(qq, docs[i])]
    hits.sort()
    return [i for _, i in hits]


def _matches(query: str, text: str) -> bool:
    q = _fold_q(query)
    return not q or _match(_prep(q), _doc(text))


@lru_cache(maxsize=4096)
def _highlight_spans(text: str, query: str) -> tuple[tuple[int, int], ...]:
    needles = [n for n in _fold_q(query).split() if n not in _GS_STOP]
    packed: list[str] = []
    owner: list[tuple[int, int]] = []
    for m in _GS_TOKEN.finditer(text):
        folded = _fold(m[0]).replace(' ', '')
        same = len(folded) == len(m[0])
        for i, ch in enumerate(folded):
            packed.append(ch)
            owner.append((m.start() + i, m.start() + i + 1) if same else m.span())
    flat = ''.join(packed)
    spans = []
    for needle in needles:
        at = flat.find(needle)
        while at >= 0:
            spans.append((owner[at][0], owner[at + len(needle) - 1][1]))
            at = flat.find(needle, at + len(needle))
    merged: list[tuple[int, int]] = []
    for left, right in sorted(spans):
        if merged and left <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], right))
        else:
            merged.append((left, right))
    return tuple(merged)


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
        if self._target is None:
            from src.core.artwork import images as target
            self._target = target
        return getattr(self._target, name)

    def release(self, owner) -> None:
        if self._target is not None:
            self._target.release(owner)

    def trim(self, limit: int) -> None:
        if self._target is not None:
            self._target.trim(limit)


images = _LazyImages()


@lru_cache(maxsize=None)
def _fit():
    from src.core.artwork import FRAME
    return FRAME


def _peek(src, size):
    return images.peek(src, size, mode=_fit())


GRID, LIST = 'grid', 'list'


def play_sfx(name: str) -> None:
    try:
        from ..pages.settings_page import get_sound_manager
        get_sound_manager().play(name)
    except Exception:
        pass


_SPACING = 14
_SIDE = 12
_TOP = 4
_HEADER_GAP = 20
_LIFT = 8
_RISE = 8
_ENTER_MS = 220
_FADE_MS = 140
_PRESS_LIFT = 5
_RADIUS = 6
_BAR_W = 10
_BAR_HANDLE = 6
_CAPTION_H = 36
_CAPTION_GAP = 8
_WHEEL_PX = 120
_ROW_H, _ROW_GAP = 76, 4
_THUMB_W, _THUMB_H = 48, 68
_STRIP_GAP, _STRIP_PAD = 12, 2
_MARQ_BIG = 1000000

_AL_LT = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
_AL_LV = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
_AL_HT = int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
_AL_WRAP = int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap)
_HINTS = QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform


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
    muted = p.get('muted') or p.get('secondary_text') or p.get('primary_text')
    muted_color = QColor(str(muted)) if muted else QColor(128, 128, 128)
    if not muted_color.isValid():
        muted_color = QColor(128, 128, 128)
    base = 255 if isDarkTheme() else 0
    return _strong(), muted_color, QColor(base, base, base, 36)


_SHADOWS: dict = {}
_COVERS: OrderedDict = OrderedDict()
_COVER_BYTES = [0]
_COVER_LIMIT = [40 << 20]
_HOVER_RESET_EVENTS = frozenset({QEvent.Type.Leave, QEvent.Type.Hide, QEvent.Type.WindowDeactivate})


def _lookup(key):
    hit = _COVERS.get(key)
    if hit is not None:
        _COVERS.move_to_end(key)
    return hit


def _cover_store(key, pm: QPixmap) -> QPixmap:
    _COVERS[key] = pm
    _COVER_BYTES[0] += pm.width() * pm.height() * 4
    while _COVER_BYTES[0] > _COVER_LIMIT[0] and len(_COVERS) > 1:
        old = _COVERS.popitem(last=False)[1]
        _COVER_BYTES[0] -= old.width() * old.height() * 4
    return pm


def _shadow(pix: QPixmap) -> QPixmap:
    key = pix.cacheKey()
    sh = _SHADOWS.get(key)
    if sh is None:
        sh = pix.copy()
        q = QPainter(sh)
        try:
            q.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
            q.fillRect(sh.rect(), QColor(0, 0, 0, 150))
        finally:
            q.end()
        _put(_SHADOWS, key, sh, 256)
    return sh


def _text_of(value) -> str:
    return str(value or '')


def _pixes(value):
    return [p for p in (value or ()) if p is not None and not p.isNull()] or None


class _SlimBar(QScrollBar):

    def __init__(self, orientation, color_fn, parent=None):
        super().__init__(orientation, parent)
        self._color_fn = color_fn
        self._shade = None
        self._hover = False
        self._drag_off = None
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, False)
        qconfig.themeChanged.connect(self._on_theme)

    def _on_theme(self, *_args) -> None:
        QTimer.singleShot(0, self._refresh)

    def _refresh(self) -> None:
        self._shade = None
        self.update()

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
        if self._shade is None:
            hi = QColor(self._color_fn())
            lo = QColor(hi)
            hi.setAlpha(190)
            lo.setAlpha(120)
            self._shade = (lo, hi)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._shade[self._hover or self._drag_off is not None])
        rect = (QRectF(0, pos, _BAR_HANDLE, handle) if self._vert()
                else QRectF(pos, 0, handle, _BAR_HANDLE))
        r = _BAR_HANDLE / 2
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
        room = max(1, length - self._geom()[1])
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


class _Smooth(QObject):
    def __init__(self, owner, bar_fn):
        super().__init__(owner)
        self._bar = bar_fn
        self._anim = QVariantAnimation(self, duration=160, easingCurve=QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(lambda v: bar_fn().setValue(round(v)))

    def scroll(self, delta: float, instant: bool = False) -> None:
        bar, anim = self._bar(), self._anim
        base = anim.endValue() if anim.state() == QVariantAnimation.State.Running else bar.value()
        anim.stop()
        if instant or not animations_enabled():
            bar.setValue(round(max(0, min(bar.maximum(), bar.value() + delta))))
        else:
            anim.setStartValue(float(bar.value()))
            anim.setEndValue(float(max(0, min(bar.maximum(), base + delta))))
            anim.start()


class _WheelPump(_Smooth):
    def eventFilter(self, obj, event) -> bool:
        if event.type() != QEvent.Type.Wheel:
            return super().eventFilter(obj, event)
        pixels = event.pixelDelta().y()
        self.scroll(-pixels if pixels else -event.angleDelta().y() / 120 * _WHEEL_PX, bool(pixels))
        return True


def slim_scroll_bar(area: QAbstractScrollArea) -> None:
    bar = _SlimBar(Qt.Orientation.Vertical, _strong, area)
    area.setVerticalScrollBar(bar)
    bar.setFixedWidth(_BAR_W)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    area.viewport().installEventFilter(_WheelPump(area, area.verticalScrollBar))


class Wave:
    _wave = None
    _wave_anim = None

    def play_wave(self, entering: bool, done=None, ms: int = 170) -> None:
        anim = self._wave_anim
        if anim is None:
            anim = self._wave_anim = QVariantAnimation(self, startValue=0.0, endValue=1.0,
                                                       easingCurve=QEasingCurve.Type.OutCubic)
            anim.valueChanged.connect(self._wave_step)
            anim.finished.connect(self._wave_end)
        anim.stop()
        anim.setDuration(ms)
        self._wave = (0.0, entering)
        self._wave_done = done
        anim.start()

    def _wave_step(self, value) -> None:
        if self._wave is None:
            return
        self._wave = (value, self._wave[1])
        self.viewport().update()

    def _wave_end(self) -> None:
        done, self._wave_done = self._wave_done, None
        if done:
            done()
        if self._wave_anim.state() != QVariantAnimation.State.Running:
            self._wave = None
            self.viewport().update()

    def wave_look(self, index: int) -> tuple[float, int] | None:
        if self._wave is None:
            return None
        p, entering = self._wave
        t = min(1.0, max(0.0, (p - 0.5 * min(index, 10) / 10) / 0.5))
        a = t if entering else 1 - t
        return a, round((1 - a) * _RISE)


class BusyRing(IndeterminateProgressRing):
    def __init__(self, host, size: int = 84, stroke: int = 6):
        super().__init__(host, start=False)
        self._host = host
        self.setFixedSize(size, size)
        self.setStrokeWidth(stroke)
        self.hide()
        host.installEventFilter(self)
        bar = getattr(host, 'verticalScrollBar', None)
        if bar is not None:
            bar().valueChanged.connect(self._place)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.start()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self.stop()

    def eventFilter(self, obj, event) -> bool:
        if obj is self._host and event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            QTimer.singleShot(0, self._place)
        return False

    def _place(self, *_) -> None:
        if self.isHidden():
            return
        host = self._host
        header = getattr(host, '_header', None)
        if header is not None and header.isVisible() and header.height() > 0:
            top = max(0, header.mapTo(host, QPoint(0, header.height())).y())
            y = top + max(12, (max(self.height(), host.height() - top) - self.height()) // 2 - 20)
        else:
            y = max(0, (host.height() - self.height()) // 2)
        self.move((host.width() - self.width()) // 2, y)

    def set_active(self, on: bool) -> None:
        if not on:
            self.hide()
            return
        color = themeColor()
        self.setCustomBarColor(color, color)
        self.show()
        self._place()
        QTimer.singleShot(0, self._place)
        self.raise_()


class _PosterView(Wave, QAbstractScrollArea):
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
        self._docs: list[tuple] = []
        self._keys: set = set()
        self._rows: list[int] = []
        self._query = ''
        self._qq: tuple | None = None
        self._rows_q = ''
        self._filter_q = ''
        self._pending: dict[str, int] = {}
        self._failed: set[str] = set()
        self._synced_span: tuple[int, int] | None = None
        self._vis: tuple[int, int] | None = None
        self._lift: dict[int, float] = {}
        self._marq: dict[int, list] = {}
        self._hover: int | None = None
        self._pressed: int | None = None
        self._icons: dict[int, object] = {}
        self._elide: dict[tuple, str] = {}
        self._static: dict[tuple, QStaticText] = {}
        self._memo: dict[tuple, object] = {}
        self._seen: set[int] = set()
        self._enter: dict[int, float] = {}
        self._fade: dict[str, float] = {}
        self._blanks: set[str] = set()
        self._img_retries: dict[str, int] = {}
        self._dt = 1.0
        self._off = 0
        self._dpr = 1.0
        self.is_scrolling = False

        self._settle = QTimer(self, singleShot=True, interval=120)
        self._retry = QTimer(self, singleShot=True)
        self._filter_timer = QTimer(self, singleShot=True, interval=120)
        self._ticker = QTimer(self, timerType=Qt.TimerType.PreciseTimer)
        self._wheel = _Smooth(self, self._bar)
        base = QFont(self.font())
        self._f_title, self._f_small = QFont(base), QFont(base)
        self._f_title.setPixelSize(13)
        self._f_title.setWeight(QFont.Weight.DemiBold)
        self._f_small.setPixelSize(12)
        self._fm_title = QFontMetrics(self._f_title)
        self._fm_small = QFontMetrics(self._f_small)
        self._load_colors()

        self.setFrameShape(QAbstractScrollArea.Shape.NoFrame)
        self.viewport().setAutoFillBackground(False)
        self.viewport().setMouseTracking(True)
        # covers the hovered card so the global tooltip anchors to it; mouse events fall through to the viewport
        self._anchor = QWidget(self.viewport())
        self._anchor.setMouseTracking(True)
        self._anchor.hide()
        (self.setHorizontalScrollBarPolicy if vertical else self.setVerticalScrollBarPolicy)(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        slim = _SlimBar(Qt.Orientation.Vertical if vertical else Qt.Orientation.Horizontal, _strong, self)
        (self.setVerticalScrollBar if vertical else self.setHorizontalScrollBar)(slim)
        bar = self._bar()
        (bar.setFixedWidth if vertical else bar.setFixedHeight)(_BAR_W)
        bar.valueChanged.connect(self._on_scroll)
        self._settle.timeout.connect(self._on_settled)
        self._retry.timeout.connect(self.refresh_covers)
        self._filter_timer.timeout.connect(self._apply_filter)
        self._ticker.timeout.connect(self._step_lift)
        qconfig.themeChanged.connect(self._on_theme)

    def set_entries(self, entries) -> None:
        self.clear()
        self.append_entries(entries)

    def _index(self, entry) -> tuple:
        if self._search_fn is not None:
            try:
                value = self._search_fn(entry)
                if value:
                    return _doc(value)
            except Exception:
                pass
        return _doc(getattr(entry, self._title_attr, '') or '')

    def append_entries(self, entries) -> None:
        keys, items, docs, rows = self._keys, self._entries, self._docs, self._rows
        key_attr, qq = self._key_attr, self._qq
        added = False
        for entry in entries:
            key = getattr(entry, key_attr, None)
            key = id(entry) if key is None else key
            if key in keys:
                continue
            keys.add(key)
            items.append(entry)
            doc = self._index(entry)
            docs.append(doc)
            if not qq or _match(qq, doc):
                rows.append(len(items) - 1)
            added = True
        if added:
            self._layout()

    def append_entries_ready(self, entries, on_done=None, **_) -> None:
        self.append_entries(entries)
        if on_done is not None:
            on_done()

    def refresh_covers(self) -> None:
        self._failed.clear()
        self._sync(True)
        self.viewport().update()

    def clear(self) -> None:
        self._filter_timer.stop()
        self._entries, self._docs, self._keys = [], [], set()
        self._memo.clear()
        self._seen.clear()
        self._enter.clear()
        self._fade.clear()
        self._blanks.clear()
        self._query = ''
        self._qq = None
        self._rebuild_rows()

    def count_entries(self) -> int:
        return len(self._entries)

    def _set_query(self, query: str) -> None:
        self._query = str(query or '').strip()
        fq = _fold_q(self._query)
        self._qq = _prep(fq) if fq else None

    def filter_by_title(self, query: str) -> None:
        self._filter_q = query
        if str(query or '').strip():
            self._filter_timer.start()
        else:
            self._apply_filter()

    def _apply_filter(self) -> None:
        self._filter_timer.stop()
        self._set_query(self._filter_q)
        self._rebuild_rows()

    def set_highlight(self, query: str) -> None:
        self._set_query(query)
        self.viewport().update()

    def refresh(self) -> None:
        self._memo.clear()
        self._layout()

    def set_show_caption(self, on: bool) -> None:
        on = bool(on)
        if on == self._caption:
            return
        self._caption = on
        if not self._fixed_cell_h:
            self._cell_h = _LIFT + self._ph + ((_CAPTION_GAP + _CAPTION_H) if on else 0)
        self._reset_view()
        self._layout()
        self.viewport().update()

    def _on_offset_changed(self) -> None:
        pass

    def _bar(self):
        return self.verticalScrollBar() if self._vertical else self.horizontalScrollBar()

    def _rebuild_rows(self) -> None:
        qq, prev = self._qq, self._rows_q
        if qq is None:
            self._rows = list(range(len(self._entries)))
        else:
            self._rows = _search(qq, self._docs, self._rows if prev and qq[0].startswith(prev) else None)
        self._rows_q = qq[0] if qq else ''
        self._reset_view()
        self._layout()

    def _reset_view(self) -> None:
        self._lift.clear()
        self._marq.clear()
        self._hover = self._pressed = None

    def _entry(self, pos: int):
        return self._entries[self._rows[pos]]

    def _title(self, pos: int) -> str:
        return getattr(self._entries[self._rows[pos]], self._title_attr, '') or ''

    def _cached(self, slot: str, fn, pos: int, post):
        if fn is None:
            return post(None)
        i = self._rows[pos]
        key = (slot, i)
        try:
            return self._memo[key]
        except KeyError:
            pass
        try:
            value = post(fn(self._entries[i]))
        except Exception:
            value = post(None)
        self._memo[key] = value
        return value

    def _meta(self, pos: int) -> str:
        return self._cached('m', self._meta_fn, pos, _text_of)

    def _sub(self, pos: int) -> str:
        return self._cached('s', self._subtitle_fn, pos, _text_of)

    def _badge(self, pos: int):
        return self._cached('b', self._badge_fn, pos, _pixes)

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
        vis = self._span(0)
        if force or vis != self._vis:
            self._vis = vis
            if vis[1] >= vis[0]:
                entries, rows = self._entries, self._rows
                self.visible_changed.emit([entries[rows[p]] for p in range(vis[0], vis[1] + 1)])
        span = self._span(self._MARGIN_PX)
        if not force and span == self._synced_span:
            return
        self._synced_span = span
        want = dict.fromkeys(s for s in map(self._src, range(span[0], span[1] + 1)) if s)
        pending = self._pending
        for src in [s for s in pending if s not in want]:
            images.cancel(pending.pop(src))
        self._failed = self._failed.intersection(want)
        size = self._img_size()
        for src in want:
            if src in pending or src in self._failed or _peek(src, size) is not None:
                continue
            token = images.get(src, size, partial(self._on_image, src), mode=_fit(), owner=self)
            if token:
                pending[src] = token

    def _on_image(self, src: str, pixmap) -> None:
        self._pending.pop(src, None)
        if pixmap.isNull():
            self._failed.add(src)
            n = self._img_retries.get(src, 0)
            if n < 3:
                self._img_retries[src] = n + 1
                if not self._retry.isActive():
                    self._retry.start(2000 * (n + 1))
        lo, hi = self._span(0)
        for pos in range(lo, hi + 1):
            if self._src(pos) == src:
                self.viewport().update(self._cell_rect(pos))

    def _on_scroll(self, value: int = 0) -> None:
        self._off = value
        self._anchor.hide()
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
        self._kick()

    def _on_theme(self, *_args) -> None:
        QTimer.singleShot(0, self._apply_colors)

    def _load_colors(self) -> None:
        self._text, self._muted, self._tint = self._colors_fn()
        self._hot = QColor(palette().get('accent', '#4f7cff'))

    def _apply_colors(self) -> None:
        self._load_colors()
        self._icons.clear()
        self._memo.clear()
        self._bar().update()
        self.viewport().update()

    def _target(self, pos: int) -> float:
        if pos != self._hover or self.is_scrolling:
            return 0.0
        return _PRESS_LIFT if self._pressed == pos else _LIFT

    def _kick(self) -> None:
        if not animations_enabled() or self._ticker.isActive():
            return
        screen = self.screen()
        rate = screen.refreshRate() if screen else 0
        ms = max(16, round(1000 / rate)) if rate > 0 else 16
        self._dt = ms / 16
        self._ticker.start(ms)

    def _set_hover(self, pos: int | None) -> None:
        if pos == self._hover:
            return
        old, self._hover = self._hover, pos
        self._anchor.hide()
        if old is not None:
            self._marq.pop(old, None)
        self.viewport().setCursor(self._HOVER_CURSOR if pos is not None else Qt.CursorShape.ArrowCursor)
        n = len(self._rows)
        for p in (old, pos):
            if p is not None and p < n:
                if not animations_enabled() or self._SNAP:
                    goal = self._target(p)
                    if goal:
                        self._lift[p] = goal
                    else:
                        self._lift.pop(p, None)
                self.viewport().update(self._cell_rect(p))
        self.hovered.emit(self._entry(pos) if pos is not None and pos < n else None)
        self._kick()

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
            self._marq[pos] = [0.0, 1, 45.0, float(text_w - box_w)]
            self.viewport().update(self._cell_rect(pos))
            return True
        dt = self._dt
        if state[2] > 0:
            state[2] -= dt
            return True
        state[0] += state[1] * 1.2 * dt
        if state[0] >= state[3]:
            state[0], state[1], state[2] = state[3], -1, 75
        elif state[0] <= 0:
            state[0], state[1], state[2] = 0.0, 1, 30
        self.viewport().update(self._cell_rect(pos))
        return True

    def _advance(self, table: dict, ms: int) -> set:
        step = 16 * self._dt / ms
        done = {k for k, v in table.items() if v + step >= 1}
        for k in done:
            del table[k]
        for k in table:
            table[k] += step
        return done

    def _step_lift(self) -> None:
        moving = self._marquee_tick()
        lift, hover, k = self._lift, self._hover, 1 - 0.65 ** self._dt
        active = set(lift)
        if hover is not None:
            active.add(hover)
        n = len(self._rows)
        for pos in active:
            now, goal = lift.get(pos, 0.0), self._target(pos)
            now += (goal - now) * k
            if abs(goal - now) < 0.4:
                now = goal
            if now:
                lift[pos] = now
            else:
                lift.pop(pos, None)
            moving = moving or now != goal
            if pos < n:
                self.viewport().update(self._cell_rect(pos))
        if self._enter or self._fade:
            enter, fade, rows = self._enter, self._fade, self._rows
            done_e = self._advance(enter, _ENTER_MS)
            done_f = self._advance(fade, _FADE_MS)
            lo, hi = self._span(0)
            for pos in range(lo, hi + 1):
                src = self._src(pos)
                if rows[pos] in enter or rows[pos] in done_e or src in fade or src in done_f:
                    self.viewport().update(self._cell_rect(pos).adjusted(0, 0, 0, _RISE))
            moving = True
        if not moving:
            self._ticker.stop()

    def _tip(self, pos: int, point: QPoint) -> str:
        return self._tooltip_fn(self._entry(pos)) if self._tooltip_fn else self._title(pos)

    def mouseMoveEvent(self, event) -> None:
        point = event.position().toPoint()
        pos = None if self.is_scrolling or not self.viewport().rect().contains(point) else self._hit(point)
        if pos is not None and pos != self._hover:
            play_sfx('hover')
        self._set_hover(pos)
        tip = self._tip(pos, point) if pos is not None else ''
        self._anchor.setToolTip(tip)
        if tip:
            self._anchor.setGeometry(self._cell_rect(pos))
            self._anchor.show()
            self._anchor.raise_()
        else:
            self._anchor.hide()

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
            self._kick()

    def mouseReleaseEvent(self, event) -> None:
        pressed, self._pressed = self._pressed, None
        point = event.position().toPoint()
        if event.button() == Qt.MouseButton.MiddleButton:
            pos = self._hit(point)
            src = self._src(pos) if pos is not None else ''
            if src:
                open_image(src, self.window(), self._title(pos), _peek(src, self._img_size()))
            return
        if event.button() != Qt.MouseButton.LeftButton or pressed is None:
            return
        if self._hit(point) == pressed:
            play_sfx('click')
            self.poster_clicked.emit(self._entry(pressed))
        self._kick()

    def viewportEvent(self, event) -> bool:
        kind = event.type()
        if kind in _HOVER_RESET_EVENTS:
            self._pressed = None
            self._set_hover(None)
        return super().viewportEvent(event)

    def showEvent(self, event) -> None:
        self._dpr = self.devicePixelRatioF()
        super().showEvent(event)
        if self._entries:
            self._sync(True)
            self.viewport().update()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        vp = self.viewport()
        dpr = self._dpr = self.devicePixelRatioF()
        _COVER_LIMIT[0] = max(_COVER_LIMIT[0], min(256 << 20, int(24 * vp.width() * vp.height() * dpr * dpr)))
        self._layout()

    def paintEvent(self, event) -> None:
        lo, hi = self._span(0)
        if hi < lo:
            return
        p = QPainter(self.viewport())
        try:
            p.setRenderHints(_HINTS)
            dirty = event.rect()
            paint = self._paint_row if self._rowmode else self._paint_card
            look = self.wave_look
            rect_of = self._cell_rect
            born = [0]
            for pos in range(lo, hi + 1):
                cell = rect_of(pos)
                if not cell.adjusted(0, 0, 0, _RISE).intersects(dirty):
                    continue
                wave = look(pos - lo)
                if wave is not None:
                    key = self._rows[pos]
                    self._seen.add(key)
                    self._enter.pop(key, None)
                    p.save()
                    p.setOpacity(wave[0])
                    p.translate(0, wave[1])
                    try:
                        paint(p, pos, cell)
                    finally:
                        p.restore()
                elif (t := self._enter_t(pos, born)) >= 1:
                    paint(p, pos, cell)
                elif t > 0:
                    p.save()
                    p.setOpacity(t)
                    p.translate(0, round((1 - t) * _RISE))
                    try:
                        paint(p, pos, cell)
                    finally:
                        p.restore()
        finally:
            p.end()

    def _enter_t(self, pos: int, born: list) -> float:
        i = self._rows[pos]
        v = self._enter.get(i)
        if v is None:
            if i in self._seen:
                return 1.0
            self._seen.add(i)
            if self.is_scrolling or not animations_enabled():
                return 1.0
            v = self._enter[i] = -0.07 * min(born[0], 10)
            born[0] += 1
            self._kick()
        return 1 - (1 - v) ** 3 if v > 0 else 0.0

    def _clip(self, fm, text: str, width: int) -> str:
        key = (fm is self._fm_title, width, text)
        out = self._elide.get(key)
        if out is None:
            out = _put(self._elide, key, fm.elidedText(text, Qt.TextElideMode.ElideRight, width), 4096)
        return out

    def _centered(self, p: QPainter, text: str, x: int, y: int, width: int, big: bool) -> None:
        key = (text, width, big)
        st = self._static.get(key)
        if st is None:
            st = QStaticText(text)
            st.setTextWidth(width)
            st.setTextOption(QTextOption(Qt.AlignmentFlag.AlignHCenter))
            st.setPerformanceHint(QStaticText.PerformanceHint.AggressiveCaching)
            st.prepare(QTransform(), self._f_title if big else self._f_small)
            _put(self._static, key, st, 2048)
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
        poster = QRect(cx, cy + _LIFT - round(self._lift.get(pos, 0.0)), self._cw, self._ph)
        titled = not self._caption
        self._paint_cover(p, pos, poster, 36 if titled else 48, titled)
        badge = self._badge(pos)
        if badge:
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
            self._centered(p, text, bx, by, bw, bool(meta))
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
        thumb = QRect(cell.x() + 12, cell.y() + (cell.height() - _THUMB_H) // 2, _THUMB_W, _THUMB_H)
        self._paint_cover(p, pos, thumb, 24, False)
        x = cell.x() + 12 + _THUMB_W + 14
        width = max(0, cell.right() - x - 12)
        sub = self._sub(pos)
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
            p.drawText(QRect(x, top + 24, width, 18), _AL_LV, self._clip(self._fm_small, sub, width))
        if scroll:
            p.restore()

    @contextmanager
    def _canvas(self, w: float, h: float):
        dpr = self._dpr
        out = QPixmap(max(1, round(w * dpr)), max(1, round(h * dpr)))
        out.setDevicePixelRatio(dpr)
        out.fill(Qt.GlobalColor.transparent)
        q = QPainter(out)
        try:
            q.setRenderHints(_HINTS)
            q.setClipPath(_rounded_path(w, h))
            yield out, q
        finally:
            q.end()

    def _cover(self, pixmap: QPixmap, w: float, h: float) -> QPixmap:
        key = (pixmap.cacheKey(), w, h, self._dpr)
        hit = _lookup(key)
        if hit is not None:
            return hit
        with self._canvas(w, h) as (out, q):
            src = pixmap.devicePixelRatio() or 1
            pw, ph = pixmap.width() / src, pixmap.height() / src
            scale = min(w / pw, h / ph)
            tw, th = pw * scale, ph * scale
            q.drawPixmap(QRectF((w - tw) / 2, (h - th) / 2, tw, th), pixmap, QRectF(pixmap.rect()))
        return _cover_store(key, out)

    def _blank(self, w: float, h: float, icon_px: int) -> QPixmap:
        icon = self._icon(icon_px)
        key = ('blank', w, h, self._dpr, self._tint.rgba(), icon_px, icon.cacheKey() if icon is not None else 0)
        hit = _lookup(key)
        if hit is not None:
            return hit
        with self._canvas(w, h) as (out, q):
            q.fillRect(QRectF(0, 0, w, h), self._tint)
            if icon is not None:
                q.drawPixmap(int(w / 2 - icon_px / 2), int(h / 2 - icon_px / 2), icon)
        return _cover_store(key, out)

    def _paint_cover(self, p: QPainter, pos: int, rect: QRect, icon_px: int, titled: bool) -> None:
        src = self._src(pos)
        pixmap = _peek(src, self._img_size()) if src else None
        w, h = rect.width(), rect.height()
        if pixmap is not None and not pixmap.isNull():
            t = self._fade_t(src, True)
            cover = self._cover(pixmap, w, h)
            if t is None:
                p.drawPixmap(rect.topLeft(), cover)
                return
            self._paint_blank(p, pos, rect, icon_px, titled)
            base = p.opacity()
            p.setOpacity(base * t)
            p.drawPixmap(rect.topLeft(), cover)
            p.setOpacity(base)
            return
        self._fade_t(src, False)
        self._paint_blank(p, pos, rect, icon_px, titled)

    def _fade_t(self, src: str, loaded: bool):
        if not src:
            return None
        if not loaded:
            self._blanks.add(src)
            return None
        t = self._fade.get(src)
        if t is None and src in self._blanks:
            self._blanks.discard(src)
            t = self._fade[src] = 0.0
            self._kick()
        return None if t is None else 1 - (1 - t) ** 3

    def _paint_blank(self, p: QPainter, pos: int, rect: QRect, icon_px: int, titled: bool) -> None:
        w, h = rect.width(), rect.height()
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

    def _paint_badge(self, p: QPainter, pixes, rect: QRect) -> None:
        x = rect.x() + rect.width() - 8
        for pix in pixes:
            x -= pix.width() / (pix.devicePixelRatio() or 1.0)
            pt = QPoint(round(x), rect.y() + 8)
            p.drawPixmap(pt + QPoint(0, 1), _shadow(pix))
            p.drawPixmap(pt, pix)
            x -= 6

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
        self._bottom_sent = -1
        self._target_mode = GRID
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
        self._target_mode = mode
        if (mode == LIST) == self._rowmode or self._wave is not None and not self._wave[1]:
            return
        if self.isVisible() and self._rows and animations_enabled():
            self.play_wave(False, self._swap_mode, 130)
        else:
            self._swap_mode()

    def _swap_mode(self) -> None:
        mode = self._target_mode
        if (mode == LIST) == self._rowmode:
            return
        first = self._span(0)[0]
        self._rowmode = mode == LIST
        images.release(self)
        self._pending.clear()
        self._failed.clear()
        self._reset_view()
        self._layout()
        self._bar().setValue(0 if first == 0 else self._top + (first // self._cols) * self._row_h)
        self.view_mode_changed.emit(self.view_mode)
        if self.isVisible() and self._rows and animations_enabled():
            self.play_wave(True)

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
            cols = max(1, (avail + _SPACING) // (self._cw + _SPACING))
            gap = _SPACING if cols == 1 else max(_SPACING, min(_SPACING * 4, (avail - cols * self._cw) // (cols - 1)))
            grid_w = cols * self._cw + (cols - 1) * gap
            self._cols, self._gap, self._left = cols, gap, side + max(0, (avail - grid_w) // 2)
            self._m_w, self._m_h, self._row_h = self._cw, self._cell_h, self._cell_h + _SPACING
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

    def _place_header(self) -> None:
        if self._header is not None:
            self._header.move(self._side, self._pad_top - self._off)

    def _check_bottom(self) -> None:
        bar, n = self._bar(), len(self._rows)
        if not n or bar.maximum() - self._off > self._NEAR_BOTTOM_THRESHOLD_PX:
            self._bottom_sent = -1
        elif self._bottom_sent != n:
            self._bottom_sent = n
            self.near_bottom.emit()

    def _on_offset_changed(self) -> None:
        self._place_header()
        self._check_bottom()

    def _span(self, margin: int) -> tuple[int, int]:
        n = len(self._rows)
        value = self._off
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
                     self._top + row * self._row_h - self._off, self._m_w, self._m_h)

    def _hit(self, point: QPoint) -> int | None:
        col, dx = divmod(point.x() - self._left, self._m_w + self._gap)
        row, dy = divmod(point.y() + self._off - self._top, self._row_h)
        if not 0 <= col < self._cols or dx >= self._m_w or dy >= self._m_h or row < 0:
            return None
        pos = row * self._cols + col
        return pos if pos < len(self._rows) else None

    def wheelEvent(self, event) -> None:
        pixels = event.pixelDelta().y()
        self._wheel.scroll(-pixels if pixels else -event.angleDelta().y() / 120 * _WHEEL_PX, bool(pixels))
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
        value = self._off
        lo = max(0, (value - margin - self._spad) // stride)
        hi = min(n - 1, (value + self.viewport().width() + margin - self._spad) // stride)
        return (lo, hi) if hi >= lo else (0, -1)

    def _cell_rect(self, pos: int) -> QRect:
        return QRect(self._spad + pos * (self._cw + self._sgap) - self._off, self._stop, self._cw, self._cell_h)

    def _hit(self, point: QPoint) -> int | None:
        x = point.x() + self._off - self._spad
        pos, dx = divmod(x, self._cw + self._sgap)
        if x < 0 or dx >= self._cw or not self._stop <= point.y() < self._stop + self._cell_h or pos >= len(self._rows):
            return None
        return pos

    def wheelEvent(self, event) -> None:
        pixels = event.pixelDelta().x()
        notches = event.angleDelta().x() / 120
        if not notches and not pixels and event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            notches = event.angleDelta().y() / 120
        if not pixels and not notches:
            event.ignore()
            return
        self._wheel.scroll(-pixels if pixels else -notches * _WHEEL_PX, bool(pixels))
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
        self.setIcon(FluentIcon.MENU if self._mode == GRID else FluentIcon.APPLICATION)
