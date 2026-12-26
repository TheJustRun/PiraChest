from __future__ import annotations

import ctypes
import sys
import time
from contextlib import suppress
from ctypes import byref, c_int
from PySide6.QtCore import QEasingCurve, QPropertyAnimation
from PySide6.QtWidgets import QGraphicsOpacityEffect, QWidget

_REDUCE_MOTION_SPI = 0x1042
_OS_MOTION_TTL = 1.0
_os_motion_cache: tuple[float, bool] = (0.0, True)


def _os_animations_allowed() -> bool:
    global _os_motion_cache
    now = time.monotonic()
    stamp, value = _os_motion_cache
    if now - stamp < _OS_MOTION_TTL:
        return value
    value = True
    if sys.platform == 'win32':
        try:
            flag = c_int(1)
            if ctypes.windll.user32.SystemParametersInfoW(
                    _REDUCE_MOTION_SPI, 0, byref(flag), 0):
                value = bool(flag.value)
        except Exception:
            pass
    _os_motion_cache = (now, value)
    return value


def animations_enabled() -> bool:
    try:
        from src.core.config import settings
        if not getattr(settings, 'animations_enabled', True):
            return False
    except Exception:
        pass
    return _os_animations_allowed()


def fade_in(widget: QWidget, duration: int = 140) -> None:
    if widget is None:
        return
    if not animations_enabled():
        previous = getattr(widget, '_pirachest_fade', None)
        if previous is not None:
            with suppress(Exception):
                previous.stop()
            try:
                if widget.graphicsEffect() is getattr(previous, '_pirachest_effect', None):
                    widget.setGraphicsEffect(None)
            except RuntimeError:
                pass
            widget._pirachest_fade = None
        return
    try:
        previous = getattr(widget, '_pirachest_fade', None)
        if previous is not None:
            previous.stop()
            if widget.graphicsEffect() is getattr(previous, '_pirachest_effect', None):
                widget.setGraphicsEffect(None)
        effect = QGraphicsOpacityEffect(widget)
        effect.setOpacity(0.0)
        widget.setGraphicsEffect(effect)
        anim = QPropertyAnimation(effect, b'opacity', widget)
        anim.setDuration(max(60, int(duration)))
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim._pirachest_effect = effect

        def _done() -> None:
            if getattr(widget, '_pirachest_fade', None) is anim:
                try:
                    if widget.graphicsEffect() is effect:
                        widget.setGraphicsEffect(None)
                except RuntimeError:
                    pass
                widget._pirachest_fade = None

        anim.finished.connect(_done)
        widget._pirachest_fade = anim
        anim.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)
    except (RuntimeError, TypeError):
        pass


def pop_in(widget: QWidget, duration: int = 220) -> None:
    if widget is None or not animations_enabled():
        return
    try:
        if not widget.isWindow():
            fade_in(widget, max(120, duration - 40))
            return
        final = widget.geometry()
        start = final.adjusted(
            final.width() // 40, final.height() // 40,
            -final.width() // 40, -final.height() // 40)
        widget.setWindowOpacity(0.0)
        widget.setGeometry(start)
        fade = QPropertyAnimation(widget, b'windowOpacity', widget)
        fade.setDuration(max(120, int(duration)))
        fade.setStartValue(0.0)
        fade.setEndValue(1.0)
        fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        grow = QPropertyAnimation(widget, b'geometry', widget)
        grow.setDuration(max(140, int(duration)))
        grow.setStartValue(start)
        grow.setEndValue(final)
        grow.setEasingCurve(QEasingCurve.Type.OutQuint)
        fade.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)
        grow.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)
    except (RuntimeError, TypeError):
        pass
