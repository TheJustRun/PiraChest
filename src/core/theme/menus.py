from __future__ import annotations

from contextlib import suppress
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor

from .layout import LAYOUT
from .theme_manager import manager, palette
from .qss import _palette_color

def _menu_opaque(token: str, fallback: str) -> QColor:
    color = _palette_color(manager.palette(), token)
    color = QColor(color) if color is not None else QColor(fallback)
    color.setAlpha(255)
    return color


def _over_opaque(fg: QColor, bg: QColor) -> QColor:
    a = fg.alphaF()
    return QColor(round(fg.red() * a + bg.red() * (1 - a)),
                  round(fg.green() * a + bg.green() * (1 - a)),
                  round(fg.blue() * a + bg.blue() * (1 - a)))


def _menu_surface_base() -> QColor:
    pal = manager.palette()
    page = _palette_color(pal, "page_bg") or QColor("#202020")
    page.setAlpha(255)
    card = _palette_color(pal, "card_bg")
    under = _over_opaque(card, page) if card is not None else page
    fill = _palette_color(pal, "input_bg")
    return _over_opaque(fill, under) if fill is not None else under


def _menu_text_pad(combo) -> int:
    try:
        left = LAYOUT.get("input_padding", "7px 10px").split()[-1]
        return max(0, int(float(left.replace("px", ""))) - 4)
    except (ValueError, IndexError):
        return 6


def _menu_radius() -> int:
    try:
        return int(float(LAYOUT.get("input_radius", "6px").replace("px", "")))
    except ValueError:
        return 6


def _menu_font_qss(combo) -> str:
    if combo is None:
        return ""
    font = combo.font()
    size = f"{font.pixelSize()}px" if font.pixelSize() > 0 else f"{font.pointSizeF():g}pt"
    family = font.family().replace('"', "")
    weight = font.weight().value if hasattr(font.weight(), "value") else int(font.weight())
    return f' font-family: "{family}"; font-size: {size}; font-weight: {weight};'


_HOVER_SOFTEN = 0.5
_MENU_ROW = 33


def _nav_state_css(token: str, fallback: str, scale: float = 1.0) -> str:
    c = _palette_color(manager.palette(), token)
    if c is None:
        c = QColor(fallback)
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {c.alpha() / 255 * scale:.3f})"


def _menu_surface_qss(combo=None) -> str:
    p = palette()
    base = _menu_surface_base()
    ink = _menu_opaque("primary_text", "#f2f2f2")
    dim = QColor(ink)
    dim.setAlpha(110)
    dim_css = f"rgba({dim.red()}, {dim.green()}, {dim.blue()}, 0.43)"
    return (
        "MenuActionListWidget, #comboListWidget {"
        f" background-color: {base.name()}; background: {base.name()};"
        f" border: 1px solid {p['dialog_border']}; border-radius: {_menu_radius()}px;"
        f" padding: 0px; outline: none;{_menu_font_qss(combo)} }}"
        "MenuActionListWidget::item, #comboListWidget::item {"
        f" background: transparent; color: {ink.name()};"
        f" border: none; border-radius: {max(3, _menu_radius() - 2)}px; margin: 1px 4px; padding: 0px 10px 0px {_menu_text_pad(combo)}px; }}"
        "MenuActionListWidget::item:hover, #comboListWidget::item:hover {"
        f" background-color: {_nav_state_css('nav_selected_bg', '#333333', _HOVER_SOFTEN)}; color: {ink.name()}; }}"
        "MenuActionListWidget::item:selected, #comboListWidget::item:selected,"
        "MenuActionListWidget::item:selected:active, #comboListWidget::item:selected:active {"
        f" background-color: {_nav_state_css('nav_selected_bg', '#333333')}; color: {ink.name()}; }}"
        "MenuActionListWidget::item:disabled, #comboListWidget::item:disabled {"
        f" background: transparent; color: {dim_css}; }}"
    )


def _round_menu_surface(menu, combo=None) -> None:
    view = getattr(menu, "view", None)
    if view is None:
        return
    if combo is None:
        with suppress(Exception):
            menu.setItemHeight(_MENU_ROW)
    else:
        with suppress(Exception):
            menu.setItemHeight(max(24, combo.height()))
            view.setFont(combo.font())
            view.setMinimumWidth(combo.width())
            view.setMaximumWidth(combo.width())
    base = _menu_opaque("dialog_bg", "#202020")
    menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
    menu.setAutoFillBackground(False)
    with suppress(Exception):
        menu.setStyleSheet("RoundMenu, ComboBoxMenu { background: transparent; border: none; }")
        view.setProperty("transparent", False)
        view.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        view.setStyleSheet(_menu_surface_qss(combo))
        pal = view.palette()
        for role in (pal.ColorRole.Base, pal.ColorRole.Window, pal.ColorRole.AlternateBase):
            pal.setColor(role, base)
        view.setPalette(pal)
        view.setAutoFillBackground(False)
        viewport = view.viewport()
        viewport.setAutoFillBackground(False)
        viewport.setStyleSheet("background: transparent; border: none;")
        view.setViewportMargins(0, 4, 0, 4)
        if not getattr(view, "_pirachest_h", False):
            measured = view.itemsHeight
            view.itemsHeight = lambda: measured() + 2
            view._pirachest_h = True


def _patch_qfluent_switch_and_menus() -> None:
    from qfluentwidgets.components.widgets.menu import RoundMenu
    if not getattr(RoundMenu, "_pirachest_themed", False):
        original_init = RoundMenu.__init__

        def _init(self, *args, **kwargs):
            original_init(self, *args, **kwargs)
            _round_menu_surface(self)

        RoundMenu.__init__ = _init
        RoundMenu._pirachest_themed = True


def _patch_native_menu_theming() -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QMenu
    if getattr(QMenu, '_pirachest_native_theming', False):
        return
    original_init = QMenu.__init__

    def _init(menu, *args, **kwargs):
        original_init(menu, *args, **kwargs)
        if type(menu) is QMenu:
            menu.setProperty('piraNativeMenu', True)
            menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            menu.setWindowFlag(Qt.WindowType.NoDropShadowWindowHint, True)

    QMenu.__init__ = _init
    QMenu._pirachest_native_theming = True
