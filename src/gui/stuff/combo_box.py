from __future__ import annotations

import sys
import time
import unicodedata
from contextlib import suppress

import shiboken6
from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QModelIndex,
    QPoint,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
)
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFrame,
    QGraphicsOpacityEffect,
    QListWidget,
    QListWidgetItem,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

_MENU_ROW = 32
_PALETTE: dict[str, str] = {}


def set_palette(**colors: str) -> None:
    _PALETTE.clear()
    _PALETTE.update(colors)


def _accent() -> QColor:
    from qfluentwidgets import themeColor
    return QColor(themeColor())


def _live(key: str) -> QColor:
    from src.core.theme import palette, to_color
    return to_color(palette()[key])


def _menu_radius():
    return 9


def _menu_text_pad(_anchor):
    return 11


_POPUP_GAP = 4
_POPUP_MAX_W = 260
_TEXT_PAD_RIGHT = 10


def _css_rgba(c: QColor) -> str:
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {c.alpha() / 255:.3f})"


def _combo_popup_qss(border: QColor, radius: int) -> str:
    return (
        "QFrame#comboPopup {"
        f" background: transparent; border: 1px solid {_css_rgba(border)};"
        f" border-radius: {radius}px; }}"
        "QListWidget#comboList { background: transparent; border: none; outline: none; }"
    )


def _is_rtl(text: str) -> bool:
    for ch in text:
        kind = unicodedata.bidirectional(ch)
        if kind in ("R", "AL"):
            return True
        if kind == "L":
            return False
    return False


class _MarqueeItemDelegate(QStyledItemDelegate):

    _HOVER_DELAY_MS = 350
    _END_HOLD_MS = 900
    _SPEED_PX_S = 55.0
    _FRAME_MS = 16
    _INSET = 4

    def __init__(self, view, ink: QColor, accent: QColor, radius: int, selected_row: int = -1,
                 pad_left: int = 6, pad_right: int = 10):
        super().__init__(view)
        self._view = view
        self._ink = QColor(ink)
        self._sel, self._hov, self._press = (QColor(accent) for _ in range(3))
        self._sel.setAlphaF(0.30)
        self._hov.setAlphaF(0.16)
        self._press.setAlphaF(0.42)
        self._down = -1
        self._selected_row = selected_row
        self._radius = radius
        self._pad_left = pad_left
        self._pad_right = pad_right
        self._hover = -1
        self._row = -1
        self._running = False
        self._offset = 0.0
        self._overflow = 0.0
        self._t0 = 0.0
        self._delay = QTimer(self)
        self._delay.setSingleShot(True)
        self._delay.setInterval(self._HOVER_DELAY_MS)
        self._delay.timeout.connect(self._begin)
        self._frame = QTimer(self)
        self._frame.setTimerType(Qt.TimerType.PreciseTimer)
        self._frame.setInterval(self._FRAME_MS)
        self._frame.timeout.connect(self._tick)
        view.setMouseTracking(True)
        view.viewport().setMouseTracking(True)
        view.viewport().installEventFilter(self)

    def _alive(self) -> bool:
        return shiboken6.isValid(self._view)

    def _text_rect(self, rect: QRect) -> QRect:
        return rect.adjusted(self._INSET + self._pad_left, 0, -(self._INSET + self._pad_right), 0)

    def eventFilter(self, obj, event):
        if not self._alive():
            return False
        try:
            viewport = self._view.viewport()
        except RuntimeError:
            return False
        if obj is viewport:
            kind = event.type()
            if kind == QEvent.Type.MouseMove:
                pos = event.position().toPoint()
                index = self._view.indexAt(pos) if viewport.rect().contains(pos) else QModelIndex()
                row = index.row() if index.isValid() else -1
                self._set_hover(row)
                if row != self._row:
                    self._reset()
                    if row >= 0:
                        self._row = row
                        self._delay.start()
            elif kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
                old = self._down
                index = self._view.indexAt(event.position().toPoint())
                self._down = index.row() if kind == QEvent.Type.MouseButtonPress and index.isValid() else -1
                self._repaint_row(old)
                self._repaint_row(self._down)
            elif kind in (QEvent.Type.Leave, QEvent.Type.Hide):
                self._set_hover(-1)
                self._reset()
            elif kind == QEvent.Type.Wheel:
                self._reset()
        return False

    def _set_hover(self, row: int) -> None:
        old = self._hover
        if row == old:
            return
        self._hover = row
        self._repaint_row(old)
        self._repaint_row(row)

    def _repaint_row(self, row: int) -> None:
        if row >= 0 and self._alive():
            index = self._view.model().index(row, 0)
            self._view.viewport().update(self._view.visualRect(index))

    def _reset(self) -> None:
        self._delay.stop()
        self._frame.stop()
        row, self._row = self._row, -1
        was_running, self._running = self._running, False
        self._offset = 0.0
        if was_running:
            self._repaint_row(row)

    def _begin(self) -> None:
        if not self._alive() or self._row < 0:
            return
        index = self._view.model().index(self._row, 0)
        if not index.isValid() or not (index.flags() & Qt.ItemFlag.ItemIsEnabled):
            return
        text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        width = self._text_rect(self._view.visualRect(index)).width()
        overflow = self._view.fontMetrics().horizontalAdvance(text) - width
        if width <= 0 or overflow <= 0:
            return
        self._overflow = float(overflow)
        self._offset = 0.0
        self._running = True
        self._t0 = time.perf_counter()
        self._frame.start()
        self._repaint_row(self._row)

    def _tick(self) -> None:
        if not self._alive() or self._row < 0:
            self._frame.stop()
            return
        end = self._overflow + 2.0
        travel = end / self._SPEED_PX_S
        hold = self._END_HOLD_MS / 1000.0
        elapsed = time.perf_counter() - self._t0
        if elapsed < travel:
            progress = elapsed / travel
        elif elapsed < travel + hold:
            progress = 1.0
        elif elapsed < 2 * travel + hold:
            progress = 1.0 - (elapsed - travel - hold) / travel
        else:
            self._frame.stop()
            self._running = False
            self._offset = 0.0
            self._repaint_row(self._row)
            return
        offset = end * progress * progress * (3 - 2 * progress)
        if offset != self._offset:
            self._offset = offset
            self._repaint_row(self._row)

    def paint(self, painter, option, index) -> None:
        row = index.row()
        enabled = bool(index.flags() & Qt.ItemFlag.ItemIsEnabled)
        fill = None
        if enabled:
            if row == self._down:
                fill = self._press
            elif row == self._selected_row:
                fill = self._sel
            elif row == self._hover:
                fill = self._hov
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if fill is not None and fill.alpha() > 0:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(fill)
            painter.drawRoundedRect(
                QRectF(option.rect.adjusted(self._INSET, 1, -self._INSET, -1)), self._radius, self._radius)
        rect = self._text_rect(option.rect)
        text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        painter.setFont(self._view.font())
        metrics = painter.fontMetrics()
        ink = QColor(self._ink)
        if not enabled:
            ink.setAlphaF(0.43)
        painter.setPen(ink)
        painter.setClipRect(rect)
        rtl = _is_rtl(text)
        flags = int(Qt.AlignmentFlag.AlignVCenter | (
            Qt.AlignmentFlag.AlignRight | Qt.TextFlag.TextForceRightToLeft if rtl
            else Qt.AlignmentFlag.AlignLeft))
        if self._running and row == self._row:
            span = metrics.horizontalAdvance(text) + 4
            x = rect.right() + 1 - span + round(self._offset) if rtl else rect.left() - round(self._offset)
            painter.drawText(QRect(x, rect.top(), span, rect.height()), flags, text)
        else:
            painter.drawText(rect, flags, metrics.elidedText(text, Qt.TextElideMode.ElideRight, rect.width()))
        painter.restore()


class _Scrim(QWidget):

    def __init__(self, window, popup):
        super().__init__(window)
        self._popup = popup
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setGeometry(window.rect())

    def mousePressEvent(self, event) -> None:
        event.accept()
        self._popup.dismiss()


class _EmbeddedComboPopup(QFrame):

    def __init__(self, anchor, parent, entries, current, limit, on_pick):
        super().__init__(parent)
        self._combo = anchor
        self._window = parent
        self._on_pick = on_pick
        self.setObjectName("comboPopup")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._bw = bw = 1
        self._tint = _live("dialog_bg")
        self._tint.setAlpha(190 if self._tint.lightness() > 127 else 165)  # light needs more to stay readable
        self._radius = float(_menu_radius())
        self._scrim = self._prev = None
        self.setStyleSheet(_combo_popup_qss(_live("dialog_border"), _menu_radius()))
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self._effect = QGraphicsOpacityEffect(self)
        self._effect.setOpacity(1.0)
        self.setGraphicsEffect(self._effect)
        self._fade = QPropertyAnimation(self._effect, b"opacity", self)
        self._fade.setDuration(140)
        self._fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade.finished.connect(self._settle)
        self._slide = QPropertyAnimation(self, b"pos", self)
        self._slide.setDuration(170)
        self._slide.setEasingCurve(QEasingCurve.Type.OutCubic)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(bw, 4 + bw, bw, 4 + bw)
        layout.setSpacing(0)

        font = anchor.font()
        self.view = QListWidget(self)
        self.view.setObjectName("comboList")
        self.view.setFrameShape(QFrame.Shape.NoFrame)
        self.view.setFont(font)
        self.view.ensurePolished()
        self.view.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.view.setAutoScroll(False)
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.view.setStyleSheet("background: transparent; border: none;")
        self.view.viewport().setAutoFillBackground(False)
        layout.addWidget(self.view)
        sfx = sys.modules.get("src.gui.pages.settings_page")
        if sfx is not None:
            self._sfx = sfx._MenuSfxFilter(self.view)
            self.view.viewport().installEventFilter(self._sfx)
        self.view.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        pad_left = max(0, _menu_text_pad(anchor) - 1)
        self.view.setItemDelegate(_MarqueeItemDelegate(
            self.view, _live("dialog_body_text"), _accent(),
            max(3, _menu_radius() - 2), current, pad_left, _TEXT_PAD_RIGHT))

        for text, enabled in entries:
            entry = QListWidgetItem(text)
            entry.setSizeHint(QSize(0, _MENU_ROW))
            if not enabled:
                entry.setFlags(entry.flags() & ~Qt.ItemFlag.ItemIsEnabled)
            self.view.addItem(entry)

        visible = len(entries)
        if limit > 0:
            visible = min(visible, limit)
        if visible >= len(entries):
            self.view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.view.setFixedHeight(visible * _MENU_ROW)
        else:
            self.view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        metrics = self.view.fontMetrics()
        widest = max(metrics.horizontalAdvance(text) for text, _ in entries)
        needed = widest + pad_left + _TEXT_PAD_RIGHT + 2 * _MarqueeItemDelegate._INSET + 2 + 2 * bw
        self.setFixedWidth(max(anchor.width(), min(needed, _POPUP_MAX_W)))
        self.setFixedHeight(visible * _MENU_ROW + 8 + 2 * bw)
        self.view.itemClicked.connect(self._choose)

    def _choose(self, item) -> None:
        index = self.view.row(item)
        self.dismiss()
        with suppress(RuntimeError):
            self._on_pick(index)

    def popup(self) -> None:
        combo = self._combo
        win = self._window
        top = combo.mapTo(win, QPoint(0, 0))
        x = max(2, min(top.x(), win.width() - self.width() - 2))
        y = top.y() + combo.height() + _POPUP_GAP
        if y + self.height() > win.height() - 2:
            y = top.y() - self.height() - _POPUP_GAP
        self.move(x, y)
        # cheap frost: grab what is behind, shrink to 1/8, stretch back (once per open)
        grab = win.grab(QRect(QPoint(x, y), self.size()))
        small = grab.toImage().scaled(grab.size() / 8, Qt.AspectRatioMode.IgnoreAspectRatio,
                                      Qt.TransformationMode.SmoothTransformation)
        self._backdrop = QPixmap.fromImage(small.scaled(grab.size(), Qt.AspectRatioMode.IgnoreAspectRatio,
                                                        Qt.TransformationMode.SmoothTransformation))
        self._backdrop.setDevicePixelRatio(grab.devicePixelRatio())
        self._scrim = _Scrim(win, self)
        self._scrim.show()
        self.show()
        self.raise_()
        self._prev = QApplication.focusWidget()
        self.setFocus(Qt.FocusReason.PopupFocusReason)
        win.installEventFilter(self)
        self._effect.setOpacity(0.0)
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)
        self._slide.setStartValue(QPoint(x, y - 8))
        self._slide.setEndValue(QPoint(x, y))
        self._fade.start()
        self._slide.start()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        shape = QPainterPath()
        shape.addRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), self._radius - 1, self._radius - 1)
        painter.setClipPath(shape)
        painter.drawPixmap(0, 0, self._backdrop)
        painter.fillPath(shape, self._tint)
        painter.end()
        super().paintEvent(event)

    def _settle(self) -> None:
        with suppress(RuntimeError):
            self.setGraphicsEffect(None)
        self._effect = None

    def _detach(self) -> None:
        with suppress(RuntimeError):
            self._window.removeEventFilter(self)
        scrim, self._scrim = self._scrim, None
        if scrim is not None:
            with suppress(RuntimeError):
                scrim.hide()
                scrim.deleteLater()
        with suppress(RuntimeError):
            if getattr(self._combo, "dropMenu", None) is self:
                self._combo.dropMenu = None
        prev, self._prev = self._prev, None
        with suppress(RuntimeError):
            if prev is not None and shiboken6.isValid(prev) and self.hasFocus():
                prev.setFocus(Qt.FocusReason.PopupFocusReason)

    def dismiss(self, animate: bool = True) -> None:
        self._detach()
        if not animate or not self.isVisible():
            self._finish()
            return

        self._fade.stop()
        self._slide.stop()
        if self._effect is None:
            self._effect = QGraphicsOpacityEffect(self)
            self._effect.setOpacity(1.0)
            self.setGraphicsEffect(self._effect)
        out = QPropertyAnimation(self._effect, b"opacity", self)
        out.setDuration(90)
        out.setStartValue(self._effect.opacity())
        out.setEndValue(0.0)
        out.setEasingCurve(QEasingCurve.Type.InCubic)
        out.finished.connect(self._finish)
        self._out = out
        out.start()

    def _finish(self) -> None:
        self._detach()
        self.hide()
        self.deleteLater()

    def closeEvent(self, event) -> None:
        self._finish()
        super().closeEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            event.accept()
            self.dismiss()
        else:
            super().keyPressEvent(event)

    def eventFilter(self, obj, event) -> bool:
        if obj is self._window and event.type() in (QEvent.Type.Resize, QEvent.Type.Move, QEvent.Type.WindowDeactivate):
            self.dismiss()
        return False


def show_dropdown(anchor, entries, on_pick, current: int = -1, limit: int = -1) -> None:
    window = anchor.window()
    if window is None or not entries:
        return
    old = getattr(anchor, "dropMenu", None)
    if old is not None and shiboken6.isValid(old):
        old.dismiss()
        return
    popup = _EmbeddedComboPopup(anchor, window, entries, current, limit, on_pick)
    anchor.dropMenu = popup
    popup.popup()


def patch_combobox_menu_embedded() -> None:
    try:
        from qfluentwidgets.components.widgets import combo_box as _cb
    except Exception:
        return

    _ComboBox = getattr(_cb, "ComboBox", None)
    if _ComboBox is None or getattr(_ComboBox, "_embedded_popup_patch", False):
        return

    def _show_combo_menu(self):
        show_dropdown(
            self, [(getattr(i, "text", str(i)), getattr(i, "isEnabled", True)) for i in self.items],
            self._onItemClicked, self.currentIndex(), self.maxVisibleItems())

    _ComboBox._showComboMenu = _show_combo_menu

    _ComboBox._embedded_popup_patch = True


def patch_arrow_animation() -> None:
    try:
        from qfluentwidgets.common.animation import TranslateYAnimation
    except Exception:
        return
    if getattr(TranslateYAnimation, "_pirachest_restart", False):
        return

    def _restart(self, end: float, duration: int, curve) -> None:
        self.ani.stop()
        self.ani.setEndValue(end)
        self.ani.setDuration(duration)
        self.ani.setEasingCurve(curve)
        self.ani.start()

    TranslateYAnimation._onPress = lambda self, e: _restart(
        self, self.maxOffset, 150, QEasingCurve.Type.OutQuad)
    TranslateYAnimation._onRelease = lambda self, e: _restart(
        self, 0, 500, QEasingCurve.Type.OutElastic)
    TranslateYAnimation._pirachest_restart = True


patch_combobox_menu_embedded()
patch_arrow_animation()
