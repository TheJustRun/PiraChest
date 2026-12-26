from __future__ import annotations

import itertools
import re
import weakref
from contextlib import suppress
import shiboken6
from PySide6.QtCore import QEvent, QRect, Qt, QTimer
from PySide6.QtGui import QFontMetrics, QIcon, QPalette
from PySide6.QtWidgets import QApplication, QStyle, QStyledItemDelegate
from qfluentwidgets import isDarkTheme

from .stores import _fluent_icon_by_name
from .icons import fluent_qicon, image_icon

_TM_MARK = "/*tm*/"
_tm_seq = itertools.count()
_tm_touched: "weakref.WeakSet" = weakref.WeakSet()


def _class_chain(obj):
    mo = obj.metaObject()
    while mo is not None:
        yield mo.className()
        mo = mo.superClass()


def _match(w, sel: str) -> bool:
    parts = sel.split()
    if not parts or len(parts) > 2:
        return False

    def one(p, o):
        return o.objectName() == p[1:] if p.startswith("#") else p in _class_chain(o)
    if not one(parts[-1], w):
        return False
    if len(parts) == 1:
        return True
    a = w.parent()
    while a is not None:
        if one(parts[0], a):
            return True
        a = a.parent()
    return False


def _spec_icon(spec, size: int = 20) -> QIcon:
    from .theme_manager import manager
    if not spec:
        return QIcon()
    if spec.get("type") == "image":
        return image_icon(spec["value"], size, bool(spec.get("crop", True)))
    f = _fluent_icon_by_name(spec.get("value", ""))
    return fluent_qicon(f, manager.palette()["icon_color"]) if f is not None else QIcon()


class ScrollingTextDelegate(QStyledItemDelegate):

    def __init__(self, view, column: int = 0, padding: int = 16):
        super().__init__(view)
        self._view = view
        self._column = column
        self._padding = padding
        self._index = None
        self._offset = 0
        self._active = False
        self._delay = QTimer(self)
        self._delay.setSingleShot(True)
        self._delay.setInterval(600)
        self._delay.timeout.connect(self._begin)
        self._timer = QTimer(self)
        self._timer.setInterval(30)
        self._timer.timeout.connect(self._tick)
        view.viewport().setMouseTracking(True)
        view.viewport().installEventFilter(self)
        view.setItemDelegateForColumn(column, self)

    def _alive(self) -> bool:
        return shiboken6.isValid(self._view)

    def eventFilter(self, obj, event):
        if not self._alive():
            return False
        if obj is self._view.viewport():
            kind = event.type()
            if kind == QEvent.Type.MouseMove:
                index = self._view.indexAt(event.position().toPoint())
                if index.isValid() and index.column() == self._column:
                    if index != self._index:
                        self._stop()
                        self._index = index
                        self._delay.start()
                elif self._index is not None:
                    self._stop()
            elif kind in (QEvent.Type.Leave, QEvent.Type.Hide, QEvent.Type.Wheel):
                self._stop()
        return super().eventFilter(obj, event)

    def _stop(self) -> None:
        self._delay.stop()
        self._timer.stop()
        self._active = False
        index, self._index = self._index, None
        self._offset = 0
        if index is not None and index.isValid() and self._alive():
            self._view.viewport().update(self._view.visualRect(index))

    def _begin(self) -> None:
        if not self._alive():
            return
        if self._index is None or not self._index.isValid():
            return
        self._active = True
        self._offset = 0
        self._timer.start()
        self._view.viewport().update(self._view.visualRect(self._index))

    def _tick(self) -> None:
        if not self._alive():
            self._timer.stop()
            self._delay.stop()
            return
        index = self._index
        if index is None or not index.isValid():
            self._stop()
            return
        text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        rect = self._text_rect(index, self._view.visualRect(index))
        if rect.width() <= 0:
            self._stop()
            return
        font = index.data(Qt.ItemDataRole.FontRole) or self._view.font()
        overflow = QFontMetrics(font).horizontalAdvance(text) - rect.width()
        if overflow <= 0:
            self._stop()
            return
        self._offset += 2
        if self._offset > overflow + 32:
            self._timer.stop()
            self._delay.start()
        else:
            self._view.viewport().update(self._view.visualRect(index))

    def _text_rect(self, index, rect: QRect) -> QRect:
        rect = QRect(rect)
        left = self._padding
        if index.flags() & Qt.ItemFlag.ItemIsUserCheckable:
            width = QApplication.style().pixelMetric(QStyle.PixelMetric.PM_IndicatorWidth)
            left += width + 4
        rect.setLeft(rect.left() + left)
        rect.setRight(rect.right() - 6)
        return rect

    def paint(self, painter, option, index) -> None:
        if index.column() != self._column or index != self._index or not self._active:
            super().paint(painter, option, index)
            return
        text = option.text or str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        rect = self._text_rect(index, option.rect)
        if rect.width() <= 0 or option.fontMetrics.horizontalAdvance(text) <= rect.width():
            super().paint(painter, option, index)
            return
        original = option.text
        option.text = ""
        super().paint(painter, option, index)
        option.text = original
        painter.save()
        painter.setClipRect(rect)
        painter.setFont(option.font)
        painter.setPen(option.palette.color(QPalette.ColorRole.Text))
        y = rect.center().y() + (option.fontMetrics.ascent() - option.fontMetrics.descent()) // 2
        painter.drawText(rect.left() - self._offset, y, text)
        painter.restore()


def _tm_hits(w) -> list:
    from .theme_manager import manager
    meta = manager._meta
    rules = meta.rules if meta is not None else ()
    return [r for r in rules if _match(w, r["selector"])]


def _tm_css(w, tag: str, hits: list) -> str:
    selectors = [f'*[tmRule="{tag}"]']
    name = w.objectName()
    if name and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        selectors.append(f'#{name}[tmRule="{tag}"]')
    lines = []
    for rule in hits:
        state = rule.get("state", "")
        for sel in selectors:
            lines.append(f'{sel}{state} {{ {rule["css"]} }}')
        color = _css_to_dict(rule["css"]).get("color")
        if color and not state:
            for pseudo in (":hover", ":pressed", ":checked", ":focus", ":selected"):
                for sel in selectors:
                    lines.append(f"{sel}{pseudo} {{ color: {color}; }}")
    return "\n".join(lines)


def _apply_tm_rules(w) -> None:
    if not shiboken6.isValid(w):
        return
    ss = w.styleSheet()
    base = ss.split(_TM_MARK)[0] if _TM_MARK in ss else ss
    hits = _tm_hits(w)
    from src.gui.stuff.combo_box import combo_state_css, is_combo_button
    combo = is_combo_button(w)
    new = base
    if hits or combo:
        tag = w.property("tmRule") or f"w{next(_tm_seq)}"
        w.setProperty("tmRule", tag)
        extra = combo_state_css(tag) if combo else ""
        new = base + _TM_MARK + "\n" + _tm_css(w, tag, hits) + ("\n" + extra if extra else "")
        _tm_touched.add(w)
    if new != ss:
        w.setStyleSheet(new)


def _restore_tm_rules(w) -> None:
    if shiboken6.isValid(w) and w.property("tmRule"):
        _apply_tm_rules(w)


_WIDGET_RULES_KEY = None


def apply_widget_rules() -> None:
    from .theme_manager import manager
    global _WIDGET_RULES_KEY
    meta = manager._meta
    rules, icons = (meta.rules, meta.widget_icons) if meta is not None else ((), ())
    app = QApplication.instance()
    if app is None or not (rules or icons or _tm_touched):
        return
    if rules or icons:
        key = (id(meta), isDarkTheme())
        if key == _WIDGET_RULES_KEY:
            if not _tm_touched:
                return
            targets = list(_tm_touched)
        else:
            _WIDGET_RULES_KEY = key
            targets = app.allWidgets()
    else:
        targets = list(_tm_touched)
    for w in targets:
        if not shiboken6.isValid(w):
            continue
        _apply_tm_rules(w)
        if icons and hasattr(w, "setIcon"):
            for ic in icons:
                if _match(w, ic["match"]):
                    with suppress(Exception):
                        w.setIcon(_spec_icon(ic["spec"]))


_STATES = ("", ":hover", ":pressed", ":checked", ":focus", ":disabled", ":selected")


def _css_to_dict(css: str) -> dict:
    out = {}
    for part in css.replace("\n", ";").split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            if k.strip():
                out[k.strip()] = v.strip()
    return out


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9_-]+", "-", text.strip().lower()).strip("-") or "my-theme"
