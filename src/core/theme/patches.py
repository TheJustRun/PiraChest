from __future__ import annotations

import weakref
from contextlib import suppress
import shiboken6
from PySide6.QtCore import QEvent, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QPainterPath, QRegion
from qfluentwidgets import isDarkTheme, qconfig

from .motion import animations_enabled
from .color import to_color
from .rules import _restore_tm_rules
from .theme_manager import _layout, palette, register_theme_refresh, resolve_icon_color

_BORDERLESS_SHEET = None


def _patch_spin_box_layout() -> None:
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QAbstractSpinBox
    from qfluentwidgets.components.widgets import spin_box as _spin_box

    if getattr(_spin_box, "_pirachest_layout_fix", False):
        return

    def _sync_edit_width(widget) -> None:
        edit = widget.lineEdit()
        if edit is None:
            return
        rect = edit.geometry()
        width = widget.width() - rect.x()
        if rect.width() != width:
            edit.setGeometry(rect.x(), rect.y(), width, rect.height())

    def _resize_event(self, event) -> None:
        QAbstractSpinBox.resizeEvent(self, event)
        _sync_edit_width(self)

    def _change_event(self, event) -> None:
        QAbstractSpinBox.changeEvent(self, event)
        if event.type() == QEvent.Type.StyleChange:
            _sync_edit_width(self)

    for base, right_inset in ((_spin_box.InlineSpinBoxBase, 80),
                               (_spin_box.CompactSpinBoxBase, 26)):
        original_init = base.__init__

        def _initialized(self, parent=None, _init=original_init,
                         _right=right_inset) -> None:
            _init(self, parent)
            self.lineEdit().setTextMargins(0, 0, _right, 0)
            _sync_edit_width(self)

        base.__init__ = _initialized
        base.resizeEvent = _resize_event
        base.changeEvent = _change_event

    _spin_box._pirachest_layout_fix = True


def _patch_qfluent_scrollbars() -> None:
    from qfluentwidgets.components.widgets import scroll_bar as _sb

    if getattr(_sb, "_pirachest_slim_scrollbars", False):
        return
    from PySide6.QtGui import QPainter

    width, min_len, edge_gap = 6, 24, 4

    def _adjust_pos(self, size):
        vertical = self.orientation() == Qt.Orientation.Vertical
        if vertical:
            self.resize(width, size.height())
            self.move(size.width() - width - edge_gap, 0)
        else:
            self.resize(size.width(), width)
            self.move(0, size.height() - width - edge_gap)
        self._padding = 0
        for button in (getattr(self.groove, "upButton", None), getattr(self.groove, "downButton", None)):
            if button is not None:
                button.hide()
        self._adjustHandleSize()
        self._adjustHandlePos()

    def _adjust_handle_size(self):
        p = self.parent()
        if p is None:
            return
        if self.orientation() == Qt.Orientation.Vertical:
            total = self.maximum() - self.minimum() + p.height()
            length = int(self._grooveLength() * p.height() / max(total, 1))
            self.handle.setFixedWidth(width)
            self.handle.setFixedHeight(max(min_len, length))
        else:
            total = self.maximum() - self.minimum() + p.width()
            length = int(self._grooveLength() * p.width() / max(total, 1))
            self.handle.setFixedHeight(width)
            self.handle.setFixedWidth(max(min_len, length))

    def _adjust_handle_pos(self):
        total = max(self.maximum() - self.minimum(), 1)
        delta = int(self.value() / total * self._slideLength())
        if self.orientation() == Qt.Orientation.Vertical:
            self.handle.move(0, delta)
        else:
            self.handle.move(delta, 0)

    def _opacity_layout(self):
        if self.orientation() == Qt.Orientation.Vertical:
            self.handle.setFixedWidth(width)
        else:
            self.handle.setFixedHeight(width)
        self._adjustHandlePos()

    def _groove_paint(self, event):
        return

    def _handle_paint(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        bar = self.parent()
        color = QColor(self.darkColor if isDarkTheme() else self.lightColor)
        active = bool(getattr(bar, "_isEnter", False) or getattr(bar, "_isPressed", False))
        color.setAlpha(190 if active else 120)
        painter.setOpacity(self.opacity)
        painter.setBrush(color)
        radius = self.width() / 2 if self.orient == Qt.Orientation.Vertical else self.height() / 2
        painter.drawRoundedRect(QRectF(self.rect()), radius, radius)
        painter.end()

    _orig_bar_enter = _sb.ScrollBar.enterEvent
    _orig_bar_leave = _sb.ScrollBar.leaveEvent

    def _bar_enter(self, event):
        _orig_bar_enter(self, event)
        self.handle.update()

    def _bar_leave(self, event):
        _orig_bar_leave(self, event)
        self.handle.update()

    _sb.ScrollBar.enterEvent = _bar_enter
    _sb.ScrollBar.leaveEvent = _bar_leave
    _sb.ScrollBar._adjustPos = _adjust_pos
    _sb.ScrollBar._adjustHandleSize = _adjust_handle_size
    _sb.ScrollBar._adjustHandlePos = _adjust_handle_pos
    _sb.ScrollBar._onOpacityAniValueChanged = _opacity_layout
    _sb.ScrollBarGroove.paintEvent = _groove_paint
    _sb.ScrollBarHandle.paintEvent = _handle_paint
    _sb._pirachest_slim_scrollbars = True


def _patch_qfluent_combo_menu_exec() -> None:
    from PySide6.QtWidgets import QMenu
    if getattr(QMenu, "_pirachest_exec_patched", False):
        return
    original_exec = QMenu.exec

    def _compatible_exec(self, *args, **kwargs):
        kwargs.pop("aniType", None)
        kwargs.pop("ani", None)
        return original_exec(self, *args, **kwargs)

    QMenu.exec = _compatible_exec
    QMenu._pirachest_exec_patched = True


def _patch_qfluent_text_tint() -> None:
    from qfluentwidgets.common import style_sheet as _ss
    cls = _ss.FluentStyleSheet
    if getattr(cls, "_pirachest_text_tint", False):
        return
    original = cls.content
    cache = {}
    global _BORDERLESS_SHEET
    _BORDERLESS_SHEET = getattr(cls, "BUTTON", None)

    def _content(self, theme=_ss.Theme.AUTO):
        from .qss import _QSS_BORDER_DECL, _QSS_COLOR_DECL, _tooltip_qss
        if self is cls.TOOL_TIP:
            return _tooltip_qss()
        key = (self, _ss.qconfig.theme if theme == _ss.Theme.AUTO else theme)
        out = cache.get(key)
        if out is None:
            if len(cache) > 128:
                cache.clear()
            out = _QSS_COLOR_DECL.sub("", original(self, theme))
            if self is _BORDERLESS_SHEET:
                # Buttons have no outline: drop qfluentwidgets' own button borders (the lighter
                # edge on primary buttons, the faint edge on normal ones).
                out = _QSS_BORDER_DECL.sub("border: none;", out)
            cache[key] = out
        return out

    cls.content = _content
    cls._pirachest_text_tint = True


def _patch_qfluent_tm_rules() -> None:
    from qfluentwidgets.common import style_sheet as _ss
    if getattr(_ss, "_pirachest_tm_rules", False):
        return

    original_set = _ss.setStyleSheet

    def _set(widget, source, *args, **kwargs):
        original_set(widget, source, *args, **kwargs)
        with suppress(Exception):
            _restore_tm_rules(widget)

    original_add = _ss.addStyleSheet

    def _add(widget, source, *args, **kwargs):
        original_add(widget, source, *args, **kwargs)
        with suppress(Exception):
            _restore_tm_rules(widget)

    original_event = _ss.DirtyStyleSheetWatcher.eventFilter
    pending = weakref.WeakSet()

    def _queue_restyle(w) -> None:
        if w in pending:
            return
        pending.add(w)

        def _run():
            pending.discard(w)
            if not shiboken6.isValid(w):
                return
            with suppress(Exception):
                w.setProperty("dirty-qss", False)
                w.setStyleSheet(_ss.getStyleSheet(_ss.styleSheetManager.source(w)))
                _restore_tm_rules(w)

        QTimer.singleShot(0, w, _run)

    def _event(self, obj, event):
        if event.type() != QEvent.Type.Paint or not obj.property("dirty-qss"):
            return original_event(self, obj, event)
        with suppress(Exception):
            _queue_restyle(obj)
        return False

    _ss.setStyleSheet = _set
    _ss.addStyleSheet = _add
    _ss.DirtyStyleSheetWatcher.eventFilter = _event
    _ss._pirachest_tm_rules = True


def _patch_qfluent_theme_color() -> None:
    from qfluentwidgets.common import style_sheet as _ss
    cls = _ss.ThemeColor
    if getattr(cls, "_pirachest_exact_accent", False):
        return
    original = cls.color

    def _color(self):
        color = qconfig.get(qconfig._cfg.themeColor)
        if self == cls.PRIMARY:
            return QColor(color)
        if not isDarkTheme():
            return original(self)
        h, s, v, _ = color.getHsvF()
        v = max(0.0, min(1.0, v))
        if self == cls.DARK_1:
            v = min(1.0, v * 1.16)
        elif self == cls.DARK_2:
            s *= 0.977
            v *= 0.84
        elif self == cls.DARK_3:
            s *= 0.95
            v *= 0.7
        elif self == cls.LIGHT_1:
            s *= 0.92
            v = min(1.0, v * 1.2)
        elif self == cls.LIGHT_2:
            s *= 0.78
            v = min(1.0, v * 1.3)
        elif self == cls.LIGHT_3:
            s *= 0.65
            v = min(1.0, v * 1.45)
        return QColor.fromHsvF(h, max(0.0, min(s, 1.0)), v)

    cls.color = _color
    cls._pirachest_exact_accent = True


def _patch_icon_ink() -> None:
    from qfluentwidgets.common import icon as _icon
    from qfluentwidgets.components.widgets import button as _button, icon_widget as _iw
    if getattr(_button, "_pirachest_ink", False):
        return
    _write_svg = _icon.writeSvg
    _svg_cache: dict = {}

    def _cached_svg(iconPath, indexes=None, **attributes):
        key = (iconPath, tuple(indexes) if indexes else None, tuple(sorted(attributes.items())))
        out = _svg_cache.get(key)
        if out is None:
            if len(_svg_cache) > 1024:
                _svg_cache.clear()
            out = _svg_cache[key] = _write_svg(iconPath, indexes, **attributes)
        return out

    _icon.writeSvg = _cached_svg

    def _ink() -> str:
        return to_color(resolve_icon_color(), "#ffffff").name()

    def _draw(icon, painter, rect, state=QIcon.State.Off, **kw):
        if isinstance(icon, _icon.FluentIconBase):
            icon.render(painter, rect, **{"fill": _ink(), **kw})
        else:
            _icon.drawIcon(icon, painter, rect, state, **kw)

    _button.drawIcon = _iw.drawIcon = _draw
    engine_paint = _icon.FluentIconEngine.paint

    def _engine_paint(self, painter, rect, mode, state):
        base = getattr(self.icon, "fluentIcon", self.icon)
        if self.isThemeReversed or not isinstance(base, _icon.FluentIconBase):
            return engine_paint(self, painter, rect, mode, state)
        painter.save()
        if mode == QIcon.Mode.Disabled:
            painter.setOpacity(0.5)
        elif mode == QIcon.Mode.Selected:
            painter.setOpacity(0.7)
        base.render(painter, QRectF(rect.adjusted(-1, 0, 0, 0) if rect.x() == 19 else rect), fill=_ink())
        painter.restore()

    _icon.FluentIconEngine.paint = _engine_paint
    _button._pirachest_ink = True


def _patch_nav_indicator() -> None:
    from qfluentwidgets.components.navigation.navigation_widget import NavigationIndicator
    if getattr(NavigationIndicator, "_pirachest_top", False):
        return
    start = NavigationIndicator.startAnimation

    def _start(self, *args, **kwargs):
        self.raise_()
        start(self, *args, **kwargs)
        self.raise_()

    NavigationIndicator.startAnimation = _start
    from qfluentwidgets.components.navigation.navigation_panel import NavigationPanel
    NavigationPanel.isIndicatorAnimationEnabled = lambda self: animations_enabled()
    NavigationIndicator._pirachest_top = True


def apply_tool_button_theme(button) -> None:
    base_qss = button.styleSheet()

    def _apply(*_args) -> None:
        p = palette()
        qss = f"""
            ToolButton, TransparentToolButton {{
                color: {p['btn_text']};
            }}
            ToolButton:disabled, TransparentToolButton:disabled {{
                color: {p['muted']};
            }}
        """
        button.setStyleSheet(base_qss + qss)

    register_theme_refresh(button, _apply)


def _apply_rounded_mask(widget, radius: int = 12) -> None:
    path = QPainterPath()
    path.addRoundedRect(QRectF(widget.rect()), radius, radius)
    widget.setMask(QRegion(path.toFillPolygon().toPolygon()))


def _patch_mask_dialog_overlay() -> None:
    from qfluentwidgets import MaskDialogBase

    if MaskDialogBase.__dict__.get("_pirachest_overlay_fix"):
        return

    original_init = MaskDialogBase.__init__
    original_show = MaskDialogBase.showEvent
    original_filter = MaskDialogBase.eventFilter

    def _sync(self) -> None:
        if not shiboken6.isValid(self):
            return
        parent = self.parentWidget()
        if parent is None or not shiboken6.isValid(parent):
            return
        target = parent.window()
        if target is None or not shiboken6.isValid(target) or target.isMinimized():
            return
        # MaskDialogBase uses FramelessWindowHint without a window type, so Qt
        # embeds it as a child overlay inside its parent window.  Its geometry is
        # therefore in parent coordinates (0, 0, w, h) - never screen coordinates
        # from target.geometry(), which shifted the whole overlay whenever the
        # main window was not at the top-left of the screen.
        if target is not self.parentWidget():
            self.setParent(target)
            parent = target
        rect = target.rect()
        if rect.isValid() and self.geometry() != rect:
            self.setGeometry(rect)
        if self.isVisible():
            self.raise_()
            self.update()

    def _schedule(self) -> None:
        QTimer.singleShot(0, self._pira_sync_overlay)

    def _init(self, *args, **kwargs) -> None:
        original_init(self, *args, **kwargs)
        parent = self.parentWidget()
        if parent is not None:
            target = parent.window()
            if target is not None and target is not self:
                self._pira_overlay_parent = target
                target.installEventFilter(self)
        _sync(self)

    def _show(self, event) -> None:
        original_show(self, event)
        _sync(self)

    def _filter(self, obj, event):
        if obj is getattr(self, "_pira_overlay_parent", None):
            if event.type() in (QEvent.Type.Resize, QEvent.Type.Move,
                                QEvent.Type.WindowStateChange, QEvent.Type.Show,
                                QEvent.Type.ActivationChange):
                _schedule(self)
        return original_filter(self, obj, event)

    MaskDialogBase._pira_sync_overlay = lambda self: _sync(self)
    MaskDialogBase.__init__ = _init
    MaskDialogBase.showEvent = _show
    MaskDialogBase.eventFilter = _filter
    MaskDialogBase._pirachest_overlay_fix = True


def _patch_message_box_theming() -> None:
    from qfluentwidgets import MessageBox, MessageBoxBase
    for cls in (MessageBoxBase, MessageBox):
        _theme_dialog_class(cls)


def _theme_dialog_class(cls) -> None:
    if cls.__dict__.get("_pirachest_themed"):
        return

    original_init = cls.__init__
    original_resize_event = cls.resizeEvent

    def _themed_init(self, *args, **kwargs) -> None:
        original_init(self, *args, **kwargs)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        base_qss = self.widget.styleSheet()
        self.widget.setObjectName("pirachestDialogBody")

        button_bar = None
        for attr_name in ("buttonGroup", "buttonBar"):
            candidate = getattr(self, attr_name, None)
            if candidate is not None:
                button_bar = candidate
                break
        if button_bar is None:
            for attr_name in ("yesButton", "cancelButton"):
                btn = getattr(self, attr_name, None)
                if btn is not None and btn.parentWidget() is not None:
                    button_bar = btn.parentWidget()
                    break

        import shiboken6

        def _disconnect() -> None:
            with suppress(RuntimeError, TypeError):
                qconfig.themeChanged.disconnect(_restyle)

        def _restyle(*_args) -> None:
            if not shiboken6.isValid(self) or not shiboken6.isValid(self.widget):
                _disconnect()
                return
            if not self.isVisible():
                self._pira_restyle_pending = True
                return
            self._pira_restyle_pending = False
            c = palette()
            self.widget.setStyleSheet(
                f"{base_qss}\n#pirachestDialogBody {{ background-color: {c['dialog_bg_gradient']}; "
                f"border-radius: {_layout()['dialog_radius']}; }}"
            )
            if button_bar is not None and shiboken6.isValid(button_bar):
                button_bar.setObjectName("pirachestButtonBar")
                button_bar.setStyleSheet(
                    f"#pirachestButtonBar {{ background-color: transparent; border: none; "
                    f"border-bottom-left-radius: {_layout()['dialog_radius']}; "
                    f"border-bottom-right-radius: {_layout()['dialog_radius']}; }}"
                )
            _apply_rounded_mask(self.widget)
            for name in ("yesButton", "cancelButton"):
                btn = getattr(self, name, None)
                if btn is not None and shiboken6.isValid(btn):
                    btn.update()

        self._pira_restyle = _restyle
        _restyle()
        qconfig.themeChanged.connect(_restyle)
        self.destroyed.connect(_disconnect)

    def _themed_resize(self, event) -> None:
        original_resize_event(self, event)
        widget = getattr(self, "widget", None)
        if widget is not None:
            _apply_rounded_mask(widget)

    original_show = cls.showEvent

    def _themed_show(self, event) -> None:
        if getattr(self, "_pira_restyle_pending", False):
            self._pira_restyle()
        original_show(self, event)

    cls.showEvent = _themed_show
    cls.__init__ = _themed_init
    cls.resizeEvent = _themed_resize
    cls._pirachest_themed = True
