from __future__ import annotations

import ctypes
import sys
from ctypes import byref, c_int, c_long, c_size_t, c_uint, c_void_p, POINTER, sizeof, Structure
from typing import Optional
from PySide6.QtGui import QColor

from .color import IS_WIN

def _build() -> int:
    return sys.getwindowsversion().build if IS_WIN else 0


class _Accent(Structure):
    _fields_ = [("state", c_int), ("flags", c_int), ("color", c_uint), ("anim", c_int)]


class _CompAttr(Structure):
    _fields_ = [("attr", c_int), ("data", c_void_p), ("size", c_size_t)]


class _Margins(Structure):
    _fields_ = [("left", c_int), ("right", c_int), ("top", c_int), ("bottom", c_int)]


class _BlurBehind(Structure):
    _fields_ = [("flags", c_uint), ("enable", c_int), ("region", c_void_p), ("transition", c_int)]


_CORNER_PREF = {"default": 2, "square": 1, "round": 2, "small": 3}


class DwmBackdrop:

    def __init__(self) -> None:
        self._ready = False
        self._last_kind = None
        self._last_frame = None
        self._last_dark = None
        self._last_corner = None
        self._last_border = None
        if not IS_WIN:
            return
        try:
            user32 = ctypes.WinDLL("user32")
            dwm = ctypes.WinDLL("dwmapi")
            self._set_comp = user32.SetWindowCompositionAttribute
            self._set_comp.argtypes = [c_void_p, POINTER(_CompAttr)]
            self._set_comp.restype = c_int
            self._set_attr = dwm.DwmSetWindowAttribute
            self._set_attr.argtypes = [c_void_p, c_uint, c_void_p, c_uint]
            self._set_attr.restype = c_long
            self._extend = dwm.DwmExtendFrameIntoClientArea
            self._extend.argtypes = [c_void_p, POINTER(_Margins)]
            self._extend.restype = c_long
            self._blur = dwm.DwmEnableBlurBehindWindow
            self._blur.argtypes = [c_void_p, POINTER(_BlurBehind)]
            self._blur.restype = c_long
            self._pos = user32.SetWindowPos
            self._pos.argtypes = [c_void_p, c_void_p, c_int, c_int, c_int, c_int, c_uint]
            self._pos.restype = c_int
            self._redraw = user32.RedrawWindow
            self._redraw.argtypes = [c_void_p, c_void_p, c_void_p, c_uint]
            self._redraw.restype = c_int
            self._ready = True
        except (OSError, AttributeError):
            self._ready = False

    @staticmethod
    def supports(kind: str) -> bool:
        if kind == "none":
            return True
        if not IS_WIN:
            return False
        build = _build()
        if kind == "acrylic":
            return build >= 17134
        if kind == "blur":
            return build >= 6000
        return False

    def refresh(self, hwnd: int) -> None:
        if not self._ready or not hwnd:
            return
        self._pos(int(hwnd), None, 0, 0, 0, 0, 0x37)
        self._redraw(int(hwnd), None, None, 0x585)

    def _attr(self, hwnd: int, attr: int, value: int) -> int:
        number = c_uint(value & 0xFFFFFFFF)
        return self._set_attr(hwnd, attr, byref(number), sizeof(number))

    def _accent(self, hwnd: int, state: int, color: int = 0, flags: int = 0) -> None:
        accent = _Accent(state, flags, color, 0)
        data = _CompAttr(19, ctypes.addressof(accent), sizeof(accent))
        self._set_comp(hwnd, byref(data))

    def _blur_behind(self, hwnd: int, enable: bool) -> None:
        blur = _BlurBehind(1, 1 if enable else 0, None, 0)
        self._blur(hwnd, byref(blur))

    @staticmethod
    def _abgr(color: QColor) -> int:
        return (color.alpha() << 24) | (color.blue() << 16) | (color.green() << 8) | color.red()

    def apply(
        self,
        hwnd: int,
        kind: str,
        dark: bool,
        tint: Optional[QColor] = None,
        corner: Optional[str] = None,
        border: Optional[QColor] = None,
        frame: bool = False,
    ) -> None:
        if not self._ready or not hwnd:
            return
        build = _build()
        h = int(hwnd)
        kind_changed = kind != self._last_kind

        replaced = (kind == "acrylic" and build >= 17134) or (kind == "blur" and build >= 6000)
        if kind_changed and not replaced:
            self._accent(h, 0)
        if kind_changed and build < 10240 and kind != "blur":
            self._blur_behind(h, False)
        if build >= 22621:
            self._attr(h, 38, 1)
        elif build >= 22000:
            self._attr(h, 1029, 0)

        if build >= 17763 and dark != self._last_dark:
            if self._attr(h, 20, int(dark)) != 0:
                self._attr(h, 19, int(dark))

        if build >= 22000:
            corner_value = _CORNER_PREF.get(corner or "default", 0)
            if corner_value != self._last_corner:
                self._attr(h, 33, corner_value)
            border_value = (0xFFFFFFFF if border is None
                            else border.red() | (border.green() << 8) | (border.blue() << 16))
            if border_value != self._last_border:
                self._attr(h, 34, border_value)

        if build >= 6000 and frame != self._last_frame:

            self._extend(h, byref(_Margins(-1, -1, -1, -1) if frame else _Margins(0, 0, 0, 0)))

        if kind == "acrylic" and build >= 17134:
            color = tint if tint is not None else QColor(242, 242, 242, 153)
            self._accent(h, 4, self._abgr(color), 2)
        elif kind == "blur":
            if build >= 10240:
                self._accent(h, 3, 0, 0)
            elif build >= 6000:
                self._blur_behind(h, True)

        self._last_kind = kind
        self._last_frame = frame
        self._last_dark = dark
        if build >= 22000:
            self._last_corner = _CORNER_PREF.get(corner or "default", 0)
            self._last_border = (0xFFFFFFFF if border is None
                                 else border.red() | (border.green() << 8) | (border.blue() << 16))
