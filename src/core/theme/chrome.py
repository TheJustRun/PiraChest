from __future__ import annotations

import weakref
from contextlib import suppress
from typing import Callable, Optional
from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QFontMetricsF, QIcon, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF, QRadialGradient
from PySide6.QtWidgets import QApplication, QLabel, QWidget
from qfluentwidgets import FluentIcon, isDarkTheme
from qfluentwidgets.window.fluent_window import FluentTitleBar
from src.core.config import IS_CANARY

from .presets import _DEFAULT_TITLEBAR, _dict, _layers, _num, _opt_str
from .icons import fluent_qicon, tinted_icon
from .color import IS_WIN, ensure_contrast, to_color
from .backdrop import DwmBackdrop, _build
from .nav import _NAV_ICON_CACHE, _register_nav_chrome
from .theme_manager import _transparent_window_enabled, active_preset_id, palette, resolve_icon_color, theme_backdrop, theme_titlebar, theme_win7_frame
from .widgets import themed_icon
from .qss import _palette_fingerprint

_CHIP_BASE_STYLE: dict = {
    "normal": {"fill": "@surface_tint_strong"},
    "hover": {"fill": "@surface_border"},
    "pressed": {"fill": "@surface_border"},
}


def _owned_active_dialog(window) -> bool:
    """True when a dialog owned by *window* is the active/modal window."""
    try:
        app = QApplication.instance()
        if app is None:
            return False
        for candidate in (app.activeWindow(), app.activeModalWidget()):
            if candidate is None or candidate is window:
                continue
            parent = candidate.parentWidget()
            if parent is None:
                continue
            try:
                if parent is window or parent.window() is window:
                    return True
            except RuntimeError:
                continue
    except Exception:
        return False
    return False


def _window_is_active(window) -> bool:
    try:
        if window.isActiveWindow():
            return True
    except Exception:
        return True
    return _owned_active_dialog(window)


def _round_shape(width: float, height: float, radius: float) -> Callable[[float, float], QPainterPath]:
    def shape(inset: float = 0.0, delta: float = 0.0) -> QPainterPath:
        r = max(radius + delta, 0.0)
        path = QPainterPath()
        path.addRoundedRect(QRectF(inset, inset, width - 2 * inset, height - 2 * inset), r, r)
        return path
    return shape


def _draw_text(p: QPainter, font: QFont, rect: QRectF, text: str, color: QColor,
               glow: Optional[QColor] = None, radius: int = 0, elide: bool = True) -> None:
    metrics = QFontMetrics(font)
    if elide:
        text = metrics.elidedText(text, Qt.TextElideMode.ElideRight, max(0, int(rect.width())))
    if not text:
        return
    p.save()
    p.setFont(font)
    if glow is None or radius <= 0:
        p.setPen(color)
        p.drawText(rect, int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), text)
        p.restore()
        return
    path = QPainterPath()
    path.addText(rect.x(), rect.y() + (rect.height() - metrics.height()) / 2.0 + metrics.ascent(), font, text)
    for width in range(radius * 2 + 1, 2, -2):
        p.strokePath(path, QPen(glow, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.fillPath(path, color)
    p.restore()


_CANARY_SUFFIX = " Canary"
_CANARY_LABEL = "CANARY"


def _title_parts(text: str) -> tuple[str, str]:
    if IS_CANARY and text.endswith(_CANARY_SUFFIX):
        return text[: -len(_CANARY_SUFFIX)], _CANARY_LABEL
    return text, ""


class ChromeTitleLabel(QLabel):

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("titleLabel")
        self._font = QFont(QApplication.font())
        self._color = QColor(0, 0, 0)
        self._glow: Optional[QColor] = None
        self._glow_radius = 0
        self._pad = 4

    def setChromeStyle(self, font: QFont, color: QColor, glow: Optional[QColor], glow_radius: int, pad: int) -> None:
        self._font = QFont(font)
        self._color = QColor(color)
        self._glow = QColor(glow) if glow is not None and glow_radius > 0 else None
        self._glow_radius = glow_radius if self._glow is not None else 0
        self._pad = pad
        self.updateGeometry()
        self.adjustSize()
        self.update()

    def _padding(self) -> int:
        return self._pad + self._glow_radius

    def _badge_font(self) -> QFont:
        font = QFont(self._font)
        font.setBold(True)
        base = self._font.pixelSize()
        if base <= 0:
            base = round(self._font.pointSizeF() * 96.0 / 72.0)
        font.setPixelSize(max(11, round(base * 0.86)))
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.2)
        return font

    def sizeHint(self) -> QSize:
        metrics = QFontMetrics(self._font)
        pad = self._padding()
        name, badge = _title_parts(self.text())
        width = metrics.horizontalAdvance(name)
        if badge:
            width += 8 + QFontMetrics(self._badge_font()).horizontalAdvance(badge)
        return QSize(width + pad * 2, metrics.height() + pad)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def setText(self, text: str) -> None:
        super().setText(text)
        self.updateGeometry()
        self.adjustSize()

    def paintEvent(self, event) -> None:
        text = self.text()
        if not text:
            return
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        pad = self._padding()
        name, badge = _title_parts(text)
        metrics = QFontMetrics(self._font)
        name_width = metrics.horizontalAdvance(name)
        _draw_text(p, self._font, QRectF(pad, 0, name_width + 1, self.height()), name,
                   self._color, self._glow, self._glow_radius, elide=False)
        if badge:
            p.setFont(self._badge_font())
            p.setPen(QColor("#F0D068") if self._color.lightness() > 128 else QColor("#9A6B00"))
            baseline = (self.height() - metrics.height()) / 2.0 + metrics.ascent()
            p.drawText(QPointF(pad + name_width + 8, baseline), badge)


class ChromeChip(QWidget):

    clicked = Signal()

    def __init__(self, text: str = "", icon=None, parent=None) -> None:
        super().__init__(parent)
        self._text = text
        self._icon_source = icon
        self._chrome: Optional["WindowChrome"] = None
        self._hover = False
        self._down = False
        self._font = QFont(QApplication.font())
        self._icon_px = 13
        self._icon_boost = 0
        self._pad = 10
        self._spacing = 5
        self._gap = 8
        self._height = 22
        self._radius = 11.0
        self._pixmap: Optional[QPixmap] = None
        self._glyphs: dict = {}
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def setText(self, text: str) -> None:
        self._text = text
        self._relayout()

    def text(self) -> str:
        return self._text

    def setIconSource(self, icon) -> None:
        self._icon_source = icon
        self._pixmap = None
        self._glyphs.clear()
        self._relayout()

    def setPixmap(self, pixmap: QPixmap) -> None:
        self._icon_source = None
        self._pixmap = QPixmap(pixmap) if pixmap is not None else None
        self._glyphs.clear()
        self._relayout()

    def _icon(self, color: QColor) -> Optional[QIcon]:
        if self._pixmap is not None and not self._pixmap.isNull():
            return QIcon(self._pixmap)
        source = self._icon_source
        if source is None:
            return None
        if callable(source):
            try:
                return source(color.name(QColor.NameFormat.HexArgb))
            except Exception:
                return None
        if isinstance(source, QPixmap):
            return QIcon(source)
        if isinstance(source, QIcon):


            try:
                return tinted_icon(source, color.name(), self._icon_px)
            except Exception:
                return source
        if hasattr(source, "icon"):
            with suppress(Exception):
                return fluent_qicon(source, color)
        return source if isinstance(source, QIcon) else QIcon(source)

    def _glyph(self, color: QColor):
        dpr = self.devicePixelRatioF()
        side = max(1, round(self._icon_px * dpr))
        key = (color.rgba(), side)
        hit = self._glyphs.get(key)
        if hit is not None:
            return hit
        icon = self._icon(color)
        if icon is None or icon.isNull():
            return None
        pm = QPixmap(side, side)
        pm.fill(Qt.GlobalColor.transparent)
        qp = QPainter(pm)
        qp.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        icon.paint(qp, QRect(0, 0, side, side))
        qp.end()
        alpha = pm.toImage().convertToFormat(QImage.Format.Format_Alpha8)
        bpl, data = alpha.bytesPerLine(), bytes(alpha.constBits())
        rows = [y for y in range(side) if max(data[y * bpl:y * bpl + side]) > 8]
        cols = [x for x in range(side) if max(data[x:side * bpl:bpl]) > 8]
        dx = dy = 0.0
        if rows and cols:
            dx = side / 2.0 - (cols[0] + cols[-1] + 1) / 2.0
            dy = side / 2.0 - (rows[0] + rows[-1] + 1) / 2.0
        pm.setDevicePixelRatio(dpr)
        hit = (pm, dx / dpr, dy / dpr, side / dpr)
        if len(self._glyphs) > 8:
            self._glyphs.clear()
        self._glyphs[key] = hit
        return hit

    def _has_icon(self) -> bool:
        return self._icon_source is not None or (
            self._pixmap is not None and not self._pixmap.isNull()
        )

    def configure(self, chrome: "WindowChrome") -> None:
        self._chrome = chrome
        spec = chrome.current
        chips = spec.chips
        title = spec.title
        bar = chrome.metrics_height()
        self._height = max(12, min(int(_num(chips.get("height"), 22)), max(12, bar - 3)))
        self._radius = float(_num(chips.get("radius"), self._height / 2.0))
        self._pad = int(_num(chips.get("padding"), 10))
        self._spacing = int(_num(chips.get("spacing"), 5))
        self._gap = int(_num(chips.get("gap"), 8))
        self._icon_px = max(12, round(self._height * 0.78)) + self._icon_boost
        self._glyphs.clear()
        font = QFont(QApplication.font())
        family = _opt_str(title.get("family"))
        if family:
            font.setFamily(family)
        font.setPixelSize(max(6, int(_num(chips.get("size"), 12))))
        font.setBold(bool(chips.get("bold", False)))
        self._font = font
        self._relayout()

    def _wanted_width(self) -> int:
        metrics = QFontMetrics(self._font)


        text_w = max(metrics.horizontalAdvance(self._text), metrics.boundingRect(self._text).width()) + 2
        width = self._gap + self._pad * 2 + text_w
        if self._has_icon():
            width += self._icon_px + self._spacing
        return max(8, int(width))

    def _relayout(self) -> None:
        self.setFixedSize(self._wanted_width(), self._height)
        self.update()

    def event(self, event) -> bool:

        if event.type() in (QEvent.Type.FontChange, QEvent.Type.ApplicationFontChange,
                            QEvent.Type.DevicePixelRatioChange):
            QTimer.singleShot(0, self._relayout)
        return super().event(event)

    def _state(self) -> str:
        if self._down:
            return "pressed"
        return "hover" if self._hover else "normal"

    def enterEvent(self, event) -> None:
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover = False
        self._down = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._down = True
            self.update()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        was_down = self._down
        self._down = False
        self.update()
        try:
            inside = self.rect().contains(event.position().toPoint())
        except Exception:
            inside = False
        if was_down and event.button() == Qt.MouseButton.LeftButton and inside:
            self.clicked.emit()
        event.accept()

    def paintEvent(self, event) -> None:
        chrome = self._chrome
        if chrome is None:
            return
        state = self._state()
        try:
            res = chrome._res or {}
            style = (res.get("chips") or {}).get(state) or chrome.chip_style(state)
            color = (res.get("chip_text") or {}).get(state) or chrome.chip_text_color(style)
            glow = res.get("title_glow")
            glow_radius = min(int(res.get("title_glow_radius", 0)), 3)
            if glow is None or glow_radius <= 0:
                glow, glow_radius = chrome.title_glow(cap=3)
        except Exception:
            style = chrome.chip_style(state)
            color = chrome.chip_text_color(style)
            glow, glow_radius = chrome.title_glow(cap=3)
        if self._wanted_width() != self.width():
            QTimer.singleShot(0, self._relayout)
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        body_x = float(self._gap)
        w, h = float(self.width()) - body_x, float(self.height())
        p.translate(body_x, 0)
        chrome.paint_surface(p, style, _round_shape(w, h, self._radius), w, h)
        p.translate(-body_x, 0)
        x = body_x + self._pad
        if self._has_icon():
            glyph = self._glyph(to_color(resolve_icon_color()))
            if glyph is not None:
                pm, dx, dy, logical = glyph
                fm = QFontMetricsF(self._font)
                cap_mid = h / 2.0 - fm.height() / 2.0 + fm.ascent() - fm.capHeight() / 2.0
                p.drawPixmap(QPointF(x + self._icon_px / 2.0 - logical / 2.0 + dx, cap_mid - logical / 2.0 + dy), pm)
            x += self._icon_px + self._spacing
        _draw_text(p, self._font, QRectF(x, 0, self.width() - x - self._pad, h), self._text, color, glow, glow_radius)


class ChromeTitleBar(FluentTitleBar):

    def __init__(self, parent) -> None:
        super().__init__(parent)
        self._chrome: Optional["WindowChrome"] = None
        self._chips: list = []
        label = ChromeTitleLabel(self)
        old = self.titleLabel
        self.hBoxLayout.insertWidget(max(self.hBoxLayout.indexOf(old), 0), label, 0,
                                     Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.hBoxLayout.removeWidget(old)
        old.hide()
        old.deleteLater()
        self.titleLabel = label
        label.setText(self.window().windowTitle())

    def addChip(self, chip: "ChromeChip") -> None:
        anchor = self._chips[-1] if self._chips else self.titleLabel
        index = self.hBoxLayout.indexOf(anchor)
        self.hBoxLayout.insertWidget(index + 1 if index >= 0 else 2, chip, 0,
                                     Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self._chips.append(chip)
        if self._chrome is not None:
            chip.configure(self._chrome)

    def chips(self) -> tuple:
        return tuple(self._chips)

    def setIcon(self, icon) -> None:
        size = self.iconLabel.width()
        self.iconLabel.setPixmap(QIcon(icon).pixmap(size, size))

    def configure(self, chrome: "WindowChrome") -> None:
        self._chrome = chrome
        spec = chrome.current
        self.iconLabel.setFixedSize(spec.icon, spec.icon)
        self.setIcon(self.window().windowIcon())
        for chip in self._chips:
            chip.configure(chrome)
        self.restyle()

    def restyle(self) -> None:
        chrome = self._chrome
        if chrome is None:
            return
        spec = chrome.current.title
        font = QFont(QApplication.font())
        family = _opt_str(spec.get("family"))
        if family:
            font.setFamily(family)
        font.setPixelSize(max(6, int(_num(spec.get("size"), 14))))
        font.setBold(bool(spec.get("bold", False)))
        glow = _dict(spec.get("glow"))
        color = chrome.color(spec.get("color"))
        glow_color = chrome.color(glow.get("color"))
        alpha = chrome.resolve(glow.get("alpha"))
        if glow_color is not None and isinstance(alpha, (int, float)):
            glow_color.setAlpha(max(0, min(255, int(alpha))))
        self.titleLabel.setChromeStyle(
            font, color if color is not None else QColor(0, 0, 0), glow_color,
            int(_num(glow.get("radius"), 0)), int(_num(spec.get("padding"), 4)),
        )
        for chip in self._chips:
            chip.update()
        self.update()

    def syncMaxState(self, is_max: bool) -> None:
        self.maxBtn.setMaxState(is_max)

    def raise_(self) -> None:
        # MaskDialogBase / MessageBoxBase overlays are child widgets of the
        # window.  Raising the title bar (resize, nav mode, activation) must
        # never lift its buttons above a visible modal mask.
        QWidget.raise_(self)
        window = self.window()
        if window is None or window is self:
            return
        try:
            from qfluentwidgets import MaskDialogBase
        except Exception:
            return
        for overlay in window.findChildren(MaskDialogBase):
            try:
                if overlay.isVisible():
                    QWidget.raise_(overlay)
            except RuntimeError:
                continue

    def paintEvent(self, event) -> None:
        chrome = self._chrome
        if chrome is not None and chrome.current.mode != "frame" and chrome.current.layers:
            p = QPainter(self)
            chrome.paint_layers(p, QRectF(self.rect()), float(self.height()), chrome.current.layers)
            p.end()


class WindowChrome(QObject):

    applied = Signal()

    def __init__(self, window) -> None:
        super().__init__(window)
        self._window = window
        self._backdrop = DwmBackdrop()
        self._kind = "none"
        self._spec = _DEFAULT_TITLEBAR
        self._native = False
        self._radius = 0.0
        self._shown = False
        self._active = True
        self._nav_sheet = ""
        self._stack_sheet = ""
        self._nav_slots: dict[str, tuple[str, object]] = {}
        self._transparent = False


        self._res: dict = {}
        self._res_key: tuple = ()

        self._frame_pixmap: Optional[QPixmap] = None
        self._frame_key: tuple = ()

        self._backdrop_last: tuple = ()
        self._nav_last = weakref.WeakKeyDictionary()
        self._last_spec_id: tuple = ()
        self._laid_spec = None
        self._settle_gen = 0

    @property
    def current(self) -> TitleBarSpec:
        return self._spec

    def native_window_recreated(self) -> None:
        self._backdrop_last = ()
        self._last_spec_id = ()
        self._frame_pixmap = None
        self._frame_key = ()
        self.settle()

    def install(self) -> None:
        window = self._window
        if IS_WIN:
            before = int(window.winId())
            window.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            if int(window.winId()) != before and hasattr(window, "updateFrameless"):
                window.updateFrameless()
        window.setTitleBar(ChromeTitleBar(window))
        nav = getattr(window, "navigationInterface", None)
        if nav is not None:
            nav.displayModeChanged.connect(window.titleBar.raise_)
        window.installEventFilter(self)
        _register_nav_chrome(self)


    def spec(self) -> TitleBarSpec:
        return theme_titlebar(active_preset_id()) or _DEFAULT_TITLEBAR

    def resolve(self, value):
        if isinstance(value, dict):
            value = value.get("active" if self._active else "inactive")
        if isinstance(value, str) and value.startswith("@"):
            value = palette().get(value[1:])
        return value

    def color(self, value) -> Optional[QColor]:
        value = self.resolve(value)
        return None if value is None else to_color(value)

    def _stops(self, gradient: QLinearGradient, stops) -> None:
        for stop in stops or ():
            if isinstance(stop, (list, tuple)) and len(stop) == 2:
                gradient.setColorAt(max(0.0, min(1.0, float(_num(stop[0], 0)))), self.color(stop[1]) or QColor(0, 0, 0, 0))

    def brush(self, value, height: float) -> Optional[QBrush]:
        value = self.resolve(value)
        if isinstance(value, (list, tuple)):
            gradient = QLinearGradient(0, 0, 0, height)
            self._stops(gradient, value)
            return QBrush(gradient)
        return None if value is None else QBrush(to_color(value))

    def glyph(self, name: str) -> tuple:
        return _layers(_dict(self._spec.buttons.get("glyphs")).get(name))

    def button_style(self, kind: str, state: str) -> dict:
        buttons = self._spec.buttons
        out: dict = {}
        for part in (_dict(buttons.get("style")), _dict(_dict(_dict(buttons.get("kinds")).get(kind)).get("style"))):
            out.update(_dict(part.get("normal")))
            if state != "normal":
                out.update(_dict(part.get(state)))
        return out

    def paint_surface(self, p: QPainter, style: dict, shape: Callable[[float, float], QPainterPath], w: float, h: float) -> None:
        body = shape(0.0, 0.0)
        brush = self.brush(style.get("fill"), h)
        if brush is not None:
            p.fillPath(body, brush)
        glow = _dict(style.get("glow"))
        color = self.color(glow.get("color"))
        if color is not None:
            cx, cy = glow.get("center") or (0.5, 1.0)
            gradient = QRadialGradient(QPointF(w * cx, h * cy), w * float(_num(glow.get("radius"), 0.5)))
            edge = QColor(color)
            edge.setAlpha(0)
            gradient.setColorAt(0.0, color)
            gradient.setColorAt(1.0, edge)
            p.save()
            p.setClipPath(body)
            p.fillRect(QRectF(0, 0, w, h), gradient)
            p.restore()
        p.setBrush(Qt.BrushStyle.NoBrush)
        for line in style.get("border") or ():
            line = _dict(line)
            color = self.color(line.get("color"))
            if color is not None:
                p.setPen(QPen(color, float(_num(line.get("width"), 1))))
                p.drawPath(shape(float(_num(line.get("inset"), 0.5)), float(_num(line.get("radius_delta"), 0))))

    def metrics_height(self) -> int:
        return self._metrics()[1]

    def title_glow(self, cap: int = 99) -> tuple:
        glow = _dict(self._spec.title.get("glow"))
        color = self.color(glow.get("color"))
        alpha = self.resolve(glow.get("alpha"))
        if color is not None and isinstance(alpha, (int, float)):
            color.setAlpha(max(0, min(255, int(alpha))))
        radius = min(int(_num(glow.get("radius"), 0)), cap)
        return (color, radius) if color is not None and radius > 0 else (None, 0)

    def chip_style(self, state: str) -> dict:
        chips = self._spec.chips
        base = _dict(self._spec.buttons.get("style")) if chips.get("inherit_buttons") else _CHIP_BASE_STYLE
        out: dict = {}
        for part in (base, _dict(chips.get("style"))):
            out.update(_dict(part.get("normal")))
            if state != "normal":
                out.update(_dict(part.get(state)))
        return out

    def chrome_background(self) -> QColor:
        def _opaque(color: QColor) -> QColor:
            if color.alpha() >= 250:
                out = QColor(color)
                out.setAlpha(255)
                return out
            try:
                base = to_color(palette().get("page_bg", "#202020"))
            except Exception:
                base = QColor("#202020")
            if base.alpha() < 255:
                base = QColor(18, 18, 18) if isDarkTheme() else QColor(255, 255, 255)
            a = color.alpha() / 255.0
            return QColor(
                int(round(color.red() * a + base.red() * (1 - a))),
                int(round(color.green() * a + base.green() * (1 - a))),
                int(round(color.blue() * a + base.blue() * (1 - a))),
            )
        with suppress(Exception):
            for layer in list(self._spec.layers) + list(self._spec.fallback):
                if not isinstance(layer, dict) or layer.get("type") != "fill":
                    continue

                if layer.get("target") in ("content", "client"):
                    continue
                color = self.color(layer.get("color"))
                if color is not None:
                    return _opaque(QColor(color))
        try:
            return _opaque(to_color(palette().get("page_bg", "#202020")))
        except Exception:
            return QColor("#202020")

    def chip_text_color(self, style: Optional[dict] = None) -> QColor:
        style = style if isinstance(style, dict) else self.chip_style("normal")
        color = self.color(style.get("text"))
        if color is None:
            color = self.color(self._spec.title.get("color"))
        if color is None:
            color = self.color(self._spec.nav.get("text"))
        if color is None:
            color = QColor(0, 0, 0)

        try:
            fill = self.brush(style.get("fill"), 22)
            bg = self.chrome_background()
            if fill is not None and isinstance(fill, QBrush) and fill.style() != Qt.BrushStyle.NoBrush:

                fill_color = fill.color() if hasattr(fill, "color") else None
                if isinstance(fill_color, QColor) and fill_color.isValid():
                    a = fill_color.alpha() / 255.0
                    if a >= 0.99:
                        bg = fill_color
                    elif a > 0.01:
                        bg = QColor(
                            int(round(fill_color.red() * a + bg.red() * (1 - a))),
                            int(round(fill_color.green() * a + bg.green() * (1 - a))),
                            int(round(fill_color.blue() * a + bg.blue() * (1 - a))),
                        )
            return ensure_contrast(QColor(color), bg)
        except Exception:
            return QColor(color)

    def nav_style(self) -> dict:
        nav = self._spec.nav
        hover, selected = _dict(nav.get("hover")), _dict(nav.get("selected"))
        bg = self.chrome_background()

        text = self.color(nav.get("text")) or QColor(0, 0, 0)
        selected_text = self.color(nav.get("selected_text")) or self.color(nav.get("text")) or QColor(0, 0, 0)
        icon = self.color(nav.get("icon")) or QColor(0, 0, 0)
        selected_icon = self.color(nav.get("selected_icon")) or self.color(nav.get("icon")) or QColor(0, 0, 0)
        with suppress(Exception):

            if self.is_nav_transparent():
                text = ensure_contrast(QColor(text), bg)
                selected_text = ensure_contrast(QColor(selected_text), bg)
                icon = ensure_contrast(QColor(icon), bg)
                selected_icon = ensure_contrast(QColor(selected_icon), bg)
        return {
            "radius": float(_num(nav.get("radius"), 5)),
            "text": text,
            "selected_text": selected_text,
            "icon": icon,
            "selected_icon": selected_icon,
            "indicator": self.color(nav.get("indicator")),
            "separator": self.color(nav.get("separator")),
            "hover": hover,
            "selected": selected,
        }

    def nav_glow(self) -> tuple:
        glow = _dict(_dict(self._spec.nav).get("text_glow"))
        color = self.color(glow.get("color"))
        alpha = self.resolve(glow.get("alpha"))
        if color is not None and isinstance(alpha, (int, float)):
            color.setAlpha(max(0, min(255, int(alpha))))
        radius = int(_num(glow.get("radius"), 0))
        return (color, radius) if color is not None and radius > 0 else (None, 0)

    def is_nav_transparent(self) -> bool:
        bg = (self._spec.nav_background or "").strip().lower()
        if bg in ("", "transparent", "none"):
            return True
        return False

    def resolved_nav_background(self) -> Optional[QColor]:
        if self.is_nav_transparent():
            return None
        color = self.color(self._spec.nav_background)
        if color is not None:
            return color
        try:
            return to_color(palette().get("nav_bg"))
        except Exception:
            return None

    def note_nav_item(self, route_key: str, slot_id: str, default_icon) -> None:
        if not route_key or not slot_id:
            return
        with suppress(Exception):
            self._nav_slots[str(route_key)] = (str(slot_id), default_icon)

    def themed_nav_icon(self, slot_id: str, default_icon, size: int = 20) -> QIcon:
        try:
            style = self._ensure_resolved(False).get("nav") or self.nav_style()
        except Exception:
            style = {}
        color = style.get("icon")
        if isinstance(color, QColor):
            tint = color.name(QColor.NameFormat.HexArgb) if color.alpha() < 255 else color.name()
        else:
            try:
                tint = resolve_icon_color()
            except Exception:
                tint = "#ffffff"
        key = (str(slot_id), str(tint), int(size))
        cached = _NAV_ICON_CACHE.get(key)
        if cached is not None:
            return QIcon(cached) if isinstance(cached, QIcon) else cached
        icon = themed_icon(slot_id, default_icon, size=size, color=tint)
        with suppress(Exception):
            _NAV_ICON_CACHE[key] = icon
            if len(_NAV_ICON_CACHE) > 256:
                _NAV_ICON_CACHE.pop(next(iter(_NAV_ICON_CACHE)))
        return icon

    def refresh_nav(self) -> None:
        nav_iface = getattr(self._window, "navigationInterface", None)
        panel = getattr(nav_iface, "panel", None)
        if panel is None:
            return
        try:
            res = self._ensure_resolved(False)
            style = res.get("nav") or self.nav_style()
        except Exception:
            try:
                style = self.nav_style()
            except Exception:
                style = {}
        text = style.get("text")
        indicator = style.get("indicator")
        try:
            text_rgba = text.rgba() if isinstance(text, QColor) else None
            ind_rgba = indicator.rgba() if isinstance(indicator, QColor) else None
        except Exception:
            text_rgba = ind_rgba = None
        try:
            widgets = panel.findChildren(NavigationWidget)
        except Exception:
            widgets = []

        route_of: dict[int, str] = {}
        with suppress(Exception):
            items = getattr(panel, "items", {}) or {}
            for key, item in items.items():
                w = getattr(item, "widget", None)
                if w is not None:
                    route_of[id(w)] = key
        for widget in widgets:
            try:
                wid = widget
                last = self._nav_last.get(wid)
                route = route_of.get(id(widget))
                slot = self._nav_slots.get(route) if route else None
                slot_key = slot[0] if slot else None
                if last == (text_rgba, ind_rgba, slot_key):
                    continue
                self._nav_last[wid] = (text_rgba, ind_rgba, slot_key)
                if isinstance(text, QColor) and hasattr(widget, "setTextColor"):
                    widget.setTextColor(text, text)
                elif isinstance(text, QColor):
                    if hasattr(widget, "lightTextColor"):
                        widget.lightTextColor = QColor(text)
                    if hasattr(widget, "darkTextColor"):
                        widget.darkTextColor = QColor(text)
                if indicator is not None and hasattr(widget, "setIndicatorColor"):
                    with suppress(Exception):
                        widget.setIndicatorColor(indicator, indicator)
                if slot is not None:
                    slot_id, default_icon = slot
                    with suppress(Exception):
                        widget.setIcon(self.themed_nav_icon(slot_id, default_icon))
            except Exception:
                continue
            with suppress(Exception):
                widget.update()
        btn = getattr(panel, "menuButton", None)
        if btn is not None:
            with suppress(Exception):
                btn.setIcon(self.themed_nav_icon("nav.toggle", FluentIcon.MENU))
            with suppress(Exception):
                if isinstance(text, QColor) and hasattr(btn, "setTextColor"):
                    btn.setTextColor(text, text)
            with suppress(Exception):
                btn.update()

    def text_color(self) -> str:
        color = self.color(self._spec.title.get("color")) or QColor(0, 0, 0)
        if color.alpha() == 255:
            return color.name()
        return f"rgba({color.red()}, {color.green()}, {color.blue()}, {color.alpha()})"

    def window_background(self, default: QColor) -> QColor:
        if _transparent_window_enabled():
            return QColor(0, 0, 0, 0)
        out = QColor(default)
        if out.alpha() < 255:
            try:
                base = to_color(palette().get("page_bg", "#202020"))
            except Exception:
                base = QColor("#202020")
            out = QColor(base.red(), base.green(), base.blue())
        out.setAlpha(255)
        return out

    def _maximized(self) -> bool:
        return self._window.isMaximized() or self._window.isFullScreen()

    def _metrics(self) -> tuple[int, int]:
        spec = self._spec
        if self._maximized():
            return spec.frame_maximized, spec.height_maximized or spec.height
        return spec.frame, spec.height

    def client_rect(self) -> QRect:
        window = self._window
        if self._spec.mode != "frame":
            return window.rect()
        frame, height = self._metrics()
        return QRect(frame, height, max(0, window.width() - 2 * frame), max(0, window.height() - height - frame))

    def apply(self) -> None:
        window = self._window
        title = window.windowTitle()
        title_bar = getattr(window, "titleBar", None)
        title_label = getattr(title_bar, "titleLabel", None)
        if title_label is not None and title_label.text() != title:
            with suppress(Exception):
                title_label.setText(title)
        spec = self.spec()
        pal = palette()
        try:
            pal_fp = _palette_fingerprint(pal)
        except Exception:
            pal_fp = 0
        spec_id = (id(spec), self._active, pal_fp)
        spec_changed = spec_id != self._last_spec_id
        self._spec = spec
        self._last_spec_id = spec_id
        kind = theme_backdrop(active_preset_id()) or "none"


        self._transparent = _transparent_window_enabled()
        self._kind = kind if DwmBackdrop.supports(kind) else "none"
        try:
            translucent = window.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        except Exception:
            translucent = True
        self._native = IS_WIN and translucent and not spec.force_fallback and self._kind != "none"
        try:
            self._radius = {"square": 0.0, "small": 4.0}.get(spec.corner or "", 8.0) if _build() >= 22000 else 0.0
        except Exception:
            self._radius = 0.0
        try:
            self._active = _window_is_active(window) or not window.isVisible()
        except Exception:
            self._active = True


        self._ensure_resolved(spec_changed)

        with suppress(Exception):
            window._isMicaEnabled = False
            window.setBackgroundColor(window._normalBackgroundColor())

        if IS_WIN:
            with suppress(Exception):
                tint = to_color(spec.backdrop_tint) if spec.backdrop_tint else to_color(pal.get("page_bg", "#202020"))
                if not spec.backdrop_tint:
                    tint.setAlpha(153)
                dark = isDarkTheme() if spec.dark is None else spec.dark
                frame = theme_win7_frame(active_preset_id())
                tint_key = tint.rgba() if self._kind == "acrylic" else 0
                key = (self._kind, dark, tint_key, spec.corner, frame)
                if key != self._backdrop_last:
                    last = self._backdrop_last
                    structural = not last or (last[0], last[3], last[4]) != (key[0], key[3], key[4])
                    self._backdrop.apply(int(window.winId()), self._kind, dark, tint=tint, corner=spec.corner, frame=frame)
                    if structural:
                        self._backdrop.refresh(int(window.winId()))
                    self._backdrop_last = key


        relayout = spec is not self._laid_spec
        with suppress(Exception):
            window.titleBar.configure(self) if relayout else window.titleBar.restyle()
        self._style_nav()
        self.refresh_nav()
        if relayout:
            self._laid_spec = spec
            self._relayout()
            with suppress(Exception):
                window.titleBar.syncMaxState(self._maximized())
        self._refresh()
        with suppress(Exception):
            self.applied.emit()


    def _ensure_resolved(self, force: bool = False) -> dict:
        key = self._last_spec_id
        if not force and self._res and self._res_key == key:
            return self._res
        spec = self._spec
        try:
            pal = palette()
        except Exception:
            pal = {}
        res: dict = {"palette": dict(pal) if isinstance(pal, dict) else {}}

        try:
            res["nav"] = self._build_nav_resolved()
        except Exception:
            res["nav"] = {}

        try:
            res["chips"] = {s: self.chip_style(s) for s in ("normal", "hover", "pressed")}
            res["chip_text"] = {s: self.chip_text_color(res["chips"][s]) for s in res["chips"]}
        except Exception:
            res["chips"] = {}
            res["chip_text"] = {}

        with suppress(Exception):
            from PySide6.QtGui import QFont as _QF
            from PySide6.QtWidgets import QApplication as _QA
            font = _QF(_QA.font())
            title = _dict(spec.title)
            fam = _opt_str(title.get("family"))
            if fam:
                font.setFamily(fam)
            font.setPixelSize(max(6, int(_num(title.get("size"), 14))))
            font.setBold(bool(title.get("bold", False)))
            res["title_font"] = font
            res["title_color"] = self.color(title.get("color")) or QColor(0, 0, 0)
            glow = _dict(title.get("glow"))
            gc = self.color(glow.get("color"))
            ga = self.resolve(glow.get("alpha"))
            if gc is not None and isinstance(ga, (int, float)):
                gc.setAlpha(max(0, min(255, int(ga))))
            res["title_glow"] = gc
            res["title_glow_radius"] = int(_num(glow.get("radius"), 0))
            res["title_pad"] = int(_num(title.get("padding"), 4))


        with suppress(Exception):
            nav = res.get("nav", {})
            sep = nav.get("separator")
            res["nav_separator"] = sep if isinstance(sep, QColor) else None
            res["nav_glow_holder"] = self.nav_glow()

        try:
            res["sidebar_split"] = spec.chrome == "split"
            side = _dict(getattr(spec, "sidebar", {}))
            res["sidebar_fill"] = self.color(side.get("fill")) if side.get("fill") else None
            res["sidebar_layers"] = _layers(side.get("layers"))
        except Exception:
            res["sidebar_split"] = False
            res["sidebar_fill"] = None
            res["sidebar_layers"] = ()
        self._res = res
        self._res_key = key

        return res

    def _build_nav_resolved(self) -> dict:

        return self.nav_style()

    def _style_nav(self) -> None:
        nav_iface = getattr(self._window, "navigationInterface", None)
        panel = getattr(nav_iface, "panel", None)
        if panel is None:
            return
        try:
            sheet = panel.styleSheet() or ""
        except Exception:
            sheet = ""
        if self._nav_sheet and self._nav_sheet in sheet:
            sheet = sheet.replace(self._nav_sheet, "")
        solid = self.resolved_nav_background()
        if solid is None:
            self._nav_sheet = (
                "NavigationPanel { background: transparent; border: none; }"
                "NavigationPanel QScrollArea, NavigationPanel #scrollWidget {"
                " background: transparent; border: none; }"
            )
        else:
            try:
                bg_text = solid.name(QColor.NameFormat.HexArgb) if solid.alpha() < 255 else solid.name()
            except Exception:
                bg_text = palette().get("nav_bg", "#202020")
            self._nav_sheet = (
                f"NavigationPanel {{ background: {bg_text}; border: none; }}"
                f"NavigationPanel QScrollArea, NavigationPanel #scrollWidget {{"
                f" background: {bg_text}; border: none; }}"
            )
        with suppress(Exception):
            if panel.styleSheet() != sheet + self._nav_sheet:
                panel.setStyleSheet(sheet + self._nav_sheet)

        for obj in (getattr(panel, "scrollArea", None), getattr(panel, "scrollWidget", None)):
            if obj is None:
                continue
            with suppress(Exception):
                obj.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
                extra = "background: transparent; border: none;" if solid is None else f"background: {bg_text}; border: none;"
                base_ss = obj.styleSheet() or ""
                if getattr(obj, "_chrome_extra", None) and obj._chrome_extra in base_ss:
                    base_ss = base_ss.replace(obj._chrome_extra, "")
                obj._chrome_extra = extra
                if obj.styleSheet() != base_ss + extra:
                    obj.setStyleSheet(base_ss + extra)


        stacked = getattr(self._window, "stackedWidget", None)
        if stacked is not None:
            with suppress(Exception):
                base = stacked.styleSheet() or ""
                if self._stack_sheet and self._stack_sheet in base:
                    base = base.replace(self._stack_sheet, "")
                if self._spec.mode == "frame":
                    self._stack_sheet = (
                        "StackedWidget { background: transparent; border: none;"
                        " border-top-left-radius: 0px; }"
                        "StackedWidget[isTransparent=true] { background: transparent; border: none; }"
                    )
                else:
                    self._stack_sheet = ""
                if self._stack_sheet:
                    stacked.setStyleSheet(base + self._stack_sheet)
                elif base != stacked.styleSheet():
                    stacked.setStyleSheet(base)

    def _refresh(self) -> None:
        window = self._window


        with suppress(Exception):
            window.update()
            window.titleBar.update()

    def _relayout(self) -> None:
        window = self._window
        titlebar = window.titleBar
        spec = self._spec
        frame, height = self._metrics()
        left, right = spec.padding_maximized if self._maximized() else spec.padding
        titlebar.setFixedHeight(height)
        titlebar.hBoxLayout.setContentsMargins(left, 0, right, 0)
        if spec.mode == "frame":
            window.hBoxLayout.setContentsMargins(frame, height, frame, frame)
            window.widgetLayout.setContentsMargins(0, 0, 0, 0)
        else:
            window.hBoxLayout.setContentsMargins(0, 0, 0, 0)
            window.widgetLayout.setContentsMargins(0, height, 0, 0)
        window.widgetLayout.activate()
        window.hBoxLayout.activate()
        self.sync_geometry()

    def sync_geometry(self) -> None:
        window = self._window
        titlebar = getattr(window, "titleBar", None)
        if titlebar is None:
            return
        left = min(max(0, int(self._spec.inset_left)), max(0, window.width()))
        width = max(0, window.width() - left)
        height = titlebar.height() or self._metrics()[1]
        if titlebar.geometry() != QRect(left, 0, width, height):
            titlebar.setGeometry(left, 0, width, height)
        titlebar.raise_()

    def refresh(self) -> None:
        self._relayout()
        titlebar = getattr(self._window, "titleBar", None)
        if titlebar is not None:
            titlebar.syncMaxState(self._maximized())
            titlebar.raise_()
        self._window.update()

    def settle(self, delays=(0, 60, 180, 360, 700)) -> None:
        self._settle_gen += 1
        gen = self._settle_gen
        for delay in delays:
            QTimer.singleShot(delay, lambda g=gen: self._settle_pass(g))

    def _settle_pass(self, gen: int) -> None:
        if gen != self._settle_gen:
            return
        window = self._window
        try:
            if not window.isVisible():
                return
            self.refresh()
        except (RuntimeError, TypeError, AttributeError):
            return

    def eventFilter(self, obj, event) -> bool:
        if obj is self._window:
            kind = event.type()
            if kind == QEvent.Type.ActivationChange:
                active = _window_is_active(self._window)
                if active != self._active:
                    self._active = active
                    if self._last_spec_id:
                        self._last_spec_id = (self._last_spec_id[0], active, self._last_spec_id[2])
                    self._window.titleBar.restyle()
                    self.refresh_nav()
                    self._window.update()
                QTimer.singleShot(0, self.sync_geometry)
            elif kind == QEvent.Type.WindowStateChange:
                QTimer.singleShot(0, self._on_state)
                self.settle()
            elif kind == QEvent.Type.Show and not self._shown:
                self._shown = True
                QTimer.singleShot(0, self.apply)
        return False

    def _on_state(self) -> None:
        try:
            self.refresh()
        except (RuntimeError, TypeError, AttributeError):
            return
        self.settle()

    def paint_layers(self, p: QPainter, rect: QRectF, bar: float, layers, ring=None, outer=None, client=None, content=None) -> None:
        clips = {"chrome": ring, "window": outer}
        maximized = self._maximized()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        for layer in layers:
            kind = layer.get("type")
            target = layer.get("target", "chrome")
            geom = {"client": client, "content": content}.get(target, rect)
            if geom is None or (layer.get("skip_maximized") and maximized):
                continue
            color = None if kind == "gradient" else self.color(layer.get("color"))
            if kind != "gradient" and color is None:
                continue
            clip = clips.get(target)
            p.save()
            if clip is not None and kind != "border":
                p.setClipPath(clip)
            if kind == "fill":
                p.fillRect(geom, color)
            elif kind == "gradient":
                horizontal = layer.get("direction") == "horizontal"
                span = float(_num(layer.get("span"), 0))
                area = QRectF(geom.x(), geom.y(), geom.width(), bar * span if span and not horizontal else geom.height())
                gradient = QLinearGradient(area.topLeft(), area.topRight() if horizontal else area.bottomLeft())
                self._stops(gradient, layer.get("stops"))
                p.fillRect(area, gradient)
            elif kind == "band":
                x = geom.x() + geom.width() * float(_num(layer.get("x"), 0))
                width = geom.width() * float(_num(layer.get("w"), 0.2))
                skew = bar * float(_num(layer.get("skew"), 0))
                top, bottom = geom.y(), geom.y() + bar + float(_num(layer.get("extra"), 0))
                fade = QLinearGradient(x, 0, x + width + skew, 0)
                edge = QColor(color)
                edge.setAlpha(0)
                fade.setColorAt(0.0, edge)
                fade.setColorAt(0.5, color)
                fade.setColorAt(1.0, edge)
                path = QPainterPath()
                path.addPolygon(QPolygonF([QPointF(x + skew, top), QPointF(x + width + skew, top), QPointF(x + width, bottom), QPointF(x, bottom)]))
                path.closeSubpath()
                p.fillPath(path, fade)
            elif kind == "border":
                inset = float(_num(layer.get("inset"), 0.5))
                radius = 0.0 if target in ("client", "content") else max((0.0 if maximized else self._radius) + float(_num(layer.get("radius_delta"), 0)), 0.0)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(color, float(_num(layer.get("width"), 1))))
                p.drawRoundedRect(geom.adjusted(inset, inset, -inset, -inset), radius, radius)
            p.restore()

    def sidebar_rect(self) -> Optional[QRect]:
        try:
            nav = getattr(self._window, "navigationInterface", None)
            if nav is None:
                return None
            geo = nav.geometry()


            return QRect(geo.x(), geo.y(), geo.width(), geo.height())
        except Exception:
            return None

    def paint_frame(self, window) -> bool:
        spec = self._spec
        if spec.mode != "frame":
            return False
        size = window.size()
        w, h = max(1, size.width()), max(1, size.height())
        maximized = self._maximized()
        try:
            pal_fp = self._res_key
        except Exception:
            pal_fp = ()
        try:
            side_w = int(getattr(getattr(window, "navigationInterface", None), "width", lambda: 0)())
        except Exception:
            side_w = 0
        key = (w, h, pal_fp, bool(maximized), bool(self._native), float(self._radius),
               str(spec.hole), int(side_w), bool(getattr(self, "_transparent", False)))
        cached = self._frame_pixmap
        if cached is not None and self._frame_key == key and not cached.isNull():
            p = QPainter(window)
            p.drawPixmap(0, 0, cached)
            p.end()
            return True
        if cached is not None and not cached.isNull() and getattr(window, '_resize_in_progress', False):
            p = QPainter(window)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
            p.drawPixmap(window.rect(), cached)
            p.end()
            return True


        pix = QPixmap(w, h)
        if getattr(self, "_transparent", False):
            pix.fill(Qt.GlobalColor.transparent)
        else:
            try:
                pix.fill(to_color(palette().get("page_bg", "#202020")))
            except Exception:
                pix.fill(QColor("#202020"))
        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(0, 0, w, h)
        if not getattr(self, "_transparent", False):
            base = to_color(palette().get("page_bg", "#202020"))
            shade = QLinearGradient(rect.topLeft(), rect.bottomLeft())
            shade.setColorAt(0.0, base.lighter(107))
            shade.setColorAt(0.42, base)
            shade.setColorAt(1.0, base.darker(106))
            p.fillRect(rect, shade)
        radius = 0.0 if maximized else self._radius
        client = QRectF(self.client_rect())
        try:
            stacked = getattr(window, "stackedWidget", None)
            content = QRectF(stacked.geometry()) if stacked is not None else client

            if stacked is not None:
                with suppress(Exception):
                    top_left = stacked.mapTo(window, QPoint(0, 0))
                    content = QRectF(top_left.x(), top_left.y(), stacked.width(), stacked.height())
        except Exception:
            content = client
        hole = content if spec.hole == "content" else client
        outer = QPainterPath()
        outer.addRoundedRect(rect, radius, radius)
        cut = QPainterPath()
        cut.addRect(hole)
        ring = outer.subtracted(cut)
        bar = float(self._metrics()[1])
        if not self._native:
            self.paint_layers(p, rect, bar, spec.fallback, ring, outer, client, content)
        self.paint_layers(p, rect, bar, spec.layers, ring, outer, client, content)

        with suppress(Exception):
            res = self._res or {}
            if res.get("sidebar_split"):
                fill = res.get("sidebar_fill")
                side_rect = self.sidebar_rect()
                if side_rect is not None and fill is not None and isinstance(fill, QColor):
                    p.save()
                    p.setClipPath(outer)
                    p.fillRect(QRectF(side_rect), fill)
                    p.restore()
                layers = res.get("sidebar_layers") or ()
                if layers and side_rect is not None:
                    p.save()
                    p.setClipPath(outer)

                    self.paint_layers(p, QRectF(side_rect), bar, layers, None, None, None, None)
                    p.restore()
        p.end()
        self._frame_pixmap = pix
        self._frame_key = key

        pw = QPainter(window)
        pw.drawPixmap(0, 0, pix)
        pw.end()
        return True
