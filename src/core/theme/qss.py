from __future__ import annotations

import re
from contextlib import suppress
from typing import Optional
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication
from qfluentwidgets.common.style_sheet import styleSheetManager

from .palettes import _fmt, _parse_rgba, _ratio
from .presets import _log
from .registry import TEXT_COLOR_ROLE_GROUPS
from .nav import _ACTIVE_CHROME
from .theme_manager import manager, palette, register_theme_refresh, resolve_icon_color
from .patches import _patch_icon_ink, _patch_mask_dialog_overlay, _patch_message_box_theming, _patch_nav_indicator, _patch_qfluent_combo_menu_exec, _patch_qfluent_scrollbars, _patch_qfluent_text_tint, _patch_qfluent_theme_color, _patch_qfluent_tm_rules, _patch_spin_box_layout
from .widgets import _patch_infobar_theming, _patch_label_theming

_TOKEN = re.compile(r"@([a-z_]+)|\$([a-z_]+)")


_QSS_ROLE_BY_TOKEN = {
    "page_bg": "window",
    "primary_text": "text",
    "muted": "placeholder-text",
    "btn_bg": "button",
    "btn_text": "button-text",
    "btn_border": "link",
    "btn_hover": "link-visited",
    "card_bg": "alternate-base",
    "card_hover": "light",
    "dialog_bg": "tool-tip-base",
    "dialog_body_text": "tool-tip-text",
    "dialog_title_text": "bright-text",
    "dialog_border": "dark",
    "input_bg": "base",
    "input_border": "midlight",
    "input_border_hover": "mid",
    "input_border_focus": "highlight",
    "body_text": "window-text",
    "faint_text": "placeholder-text",
    "accent_text": "highlight",
    "on_accent": "highlighted-text",
    "nav_text": "text",
    "nav_selected_text": "shadow",
    "detail_title": "text",
    "detail_subtitle": "accent",
    "detail_meta": "placeholder-text",
    "dialog_accent_text": "accent",
}

_QPALETTE_ROLE_BY_NAME = {
    "window": QPalette.ColorRole.Window,
    "window-text": QPalette.ColorRole.WindowText,
    "text": QPalette.ColorRole.Text,
    "placeholder-text": QPalette.ColorRole.PlaceholderText,
    "base": QPalette.ColorRole.Base,
    "alternate-base": QPalette.ColorRole.AlternateBase,
    "tool-tip-base": QPalette.ColorRole.ToolTipBase,
    "tool-tip-text": QPalette.ColorRole.ToolTipText,
    "button": QPalette.ColorRole.Button,
    "button-text": QPalette.ColorRole.ButtonText,
    "bright-text": QPalette.ColorRole.BrightText,
    "link": QPalette.ColorRole.Link,
    "link-visited": QPalette.ColorRole.LinkVisited,
    "light": QPalette.ColorRole.Light,
    "midlight": QPalette.ColorRole.Midlight,
    "dark": QPalette.ColorRole.Dark,
    "mid": QPalette.ColorRole.Mid,
    "shadow": QPalette.ColorRole.Shadow,
    "highlight": QPalette.ColorRole.Highlight,
    "highlighted-text": QPalette.ColorRole.HighlightedText,
    "accent": getattr(QPalette.ColorRole, "Accent", QPalette.ColorRole.Highlight),
}


_QSS_ALPHA = re.compile(r"(rgba\(\s*\d+\s*,\s*\d+\s*,\s*\d+\s*,\s*)(\d*\.\d+)\s*\)")


def _render(tpl: str, pal: dict, layout: dict) -> str:
    def sub(m: re.Match) -> str:
        if not m.group(1):
            return str(layout.get(m.group(2), m.group(0)))
        role = _QSS_ROLE_BY_TOKEN.get(m.group(1))
        if role:
            return f"palette({role})"
        return str(pal.get(m.group(1), m.group(0)))
    return _QSS_ALPHA.sub(lambda m: f"{m.group(1)}{round(min(1.0, float(m.group(2))) * 255)})", _TOKEN.sub(sub, tpl))


def _palette_color(pal: dict, token: str) -> Optional[QColor]:
    parsed = _parse_rgba(str(pal.get(token) or ""))
    if not parsed:
        return None
    r, g, b, a = parsed
    return QColor(r, g, b, round(a * 255))


def _on_accent_text(accent: QColor) -> QColor:
    rgb = (accent.red(), accent.green(), accent.blue())
    dark, light = (17, 17, 17), (255, 255, 255)
    return QColor(*dark) if _ratio(dark, rgb) >= _ratio(light, rgb) else QColor(*light)


def _build_app_palette() -> QPalette:
    pal = palette()
    qp = QPalette()
    for token, role_name in _QSS_ROLE_BY_TOKEN.items():
        color = _palette_color(pal, token)
        role = _QPALETTE_ROLE_BY_NAME.get(role_name)
        if color is not None and role is not None:
            qp.setColor(QPalette.ColorGroup.All, role, color)

    text = _palette_color(pal, "body_text")
    if text is not None:
        qp.setColor(QPalette.ColorGroup.All, QPalette.ColorRole.WindowText, text)
    muted = _palette_color(pal, "muted")
    if muted is not None:
        qp.setColor(QPalette.ColorGroup.All, QPalette.ColorRole.PlaceholderText, muted)
    accent = _palette_color(pal, "accent")
    if accent is not None:
        qp.setColor(QPalette.ColorGroup.All, QPalette.ColorRole.Highlight, accent)
        on_accent = _palette_color(pal, "on_accent")
        qp.setColor(QPalette.ColorGroup.All, QPalette.ColorRole.HighlightedText,
                    on_accent if on_accent is not None else _on_accent_text(accent))
    return qp


def apply_app_palette() -> None:
    app = QApplication.instance()
    if app is None:
        return
    qp = _build_app_palette()
    if app.palette() != qp:
        app.setPalette(qp)


def _restyle_qfluent_widgets() -> None:
    from qfluentwidgets.common.style_sheet import getStyleSheet
    removes = []
    for widget, source in list(styleSheetManager.items()):
        try:
            if widget.isVisible():
                if widget.styleSheet() != getStyleSheet(source):
                    widget.setProperty('dirty-qss', True)
                widget.update()
            else:
                widget.setProperty('dirty-qss', True)
        except RuntimeError:
            removes.append(widget)
    for widget in removes:
        styleSheetManager.deregister(widget)


def _sels(prefixes, widgets, suffix="") -> str:
    return ", ".join(f"{p} {w}{suffix}" for p in prefixes for w in widgets)


def _fill(tpl: str, sub: dict) -> str:
    return re.sub(r"%(\w+)%", lambda m: sub[m.group(1)], tpl)


_PIVOT_TPL = """
PivotItem { color: @muted; }
PivotItem[isSelected=true], PivotItem[isSelected=true]:hover, PivotItem[isSelected=true]:pressed,
PivotItem[isSelected=false]:hover { color: @primary_text; }
PivotItem[isSelected=false]:pressed { color: @muted; }
"""
_BASE_TEXT_TPL = """
QWidget { color: @primary_text; }
MutedLabel, CaptionLabel { color: @muted; }
BodyLabel, ItalicBodyLabel { color: @body_text; }
StrongBodyLabel, SubtitleLabel, TitleLabel, LargeTitleLabel, DisplayLabel { color: @primary_text; }
PushButton, PrimaryPushButton, TransparentPushButton, ToolButton, TransparentToolButton { color: @btn_text; }
PrimaryPushButton, PrimaryToolButton, PrimaryDropDownPushButton, PrimarySplitPushButton { color: @on_accent; }
QLabel { color: @primary_text; }
QLabel:disabled { color: @muted; }
QAbstractItemView, QListView, QTreeView, QTableView, QColumnView { color: @primary_text; }
QAbstractItemView:disabled, QListView:disabled, QTreeView:disabled, QTableView:disabled { color: @muted; }
QHeaderView::section, QTableCornerButton::section { color: @body_text; }
QMenu, QMenuBar { color: @primary_text; }
QMenu::item:disabled, QMenuBar::item:disabled { color: @faint_text; }
QToolTip { color: @primary_text; }
QGroupBox { color: @primary_text; }
QTabBar::tab { color: @muted; }
QTabBar::tab:selected, QTabBar::tab:hover { color: @primary_text; }
QStatusBar { color: @muted; }
QLineEdit, QTextEdit, QPlainTextEdit, QTextBrowser, QComboBox,
QSpinBox, QDoubleSpinBox, QCheckBox, QRadioButton { color: @primary_text; }
QLineEdit:disabled, QTextEdit:disabled, QPlainTextEdit:disabled, QTextBrowser:disabled,
QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled,
QCheckBox:disabled, QRadioButton:disabled { color: @muted; }
""" + _PIVOT_TPL + """
SegmentedItem[isSelected=true], SegmentedToolItem[isSelected=true] { color: @primary_text; }
SegmentedItem[isSelected=false], SegmentedToolItem[isSelected=false] { color: @muted; }
QDialog QPushButton:default, QMessageBox QPushButton:default,
QDialogButtonBox QPushButton:default {
    background-color: @accent; color: @on_accent;
    border: none; }
QDialog QPushButton:default:hover, QMessageBox QPushButton:default:hover,
QDialogButtonBox QPushButton:default:hover {
    background-color: mix(@accent,@primary_text,.12); border-color: mix(@accent,@primary_text,.12); }
"""

_TEXT_TINT_TPL = """
PushButton, ToolButton, ToggleButton, ToggleToolButton,
DropDownPushButton, DropDownToolButton, SplitDropButton,
TransparentPushButton, TransparentToolButton, TransparentTogglePushButton,
TransparentDropDownPushButton, TransparentToggleToolButton, TransparentDropDownToolButton,
PillPushButton, PillToolButton, CommandButton { color: @btn_text; }
PushButton[isPlaceholderText=true] { color: @muted; }
PushButton:pressed, ToolButton:pressed, ToggleButton:pressed, ToggleToolButton:pressed,
DropDownPushButton:pressed, DropDownToolButton:pressed, SplitDropButton:pressed { color: @btn_text; }
PushButton:disabled, ToolButton:disabled, ToggleButton:disabled, ToggleToolButton:disabled,
DropDownPushButton:disabled, DropDownToolButton:disabled, SplitDropButton:disabled { color: @muted; }
PrimaryPushButton, PrimaryToolButton, PrimaryDropDownPushButton, PrimaryDropDownToolButton,
PrimarySplitPushButton, PrimarySplitToolButton, ToggleButton:checked, ToggleToolButton:checked,
PillPushButton:checked, PillToolButton:checked { color: @on_accent; }
PrimaryPushButton:pressed, PrimaryToolButton:pressed, PrimaryDropDownPushButton:pressed,
PrimaryDropDownToolButton:pressed, PrimarySplitPushButton:pressed, PrimarySplitToolButton:pressed,
ToggleButton:checked:pressed, ToggleToolButton:checked:pressed { color: @on_accent; }
PrimaryPushButton:disabled, PrimaryToolButton:disabled, PrimaryDropDownPushButton:disabled,
PrimaryDropDownToolButton:disabled, PrimarySplitPushButton:disabled, PrimarySplitToolButton:disabled,
ToggleButton:checked:disabled, ToggleToolButton:checked:disabled { color: @on_accent; }
HyperlinkButton, HyperlinkLabel { color: @accent_text; }
HyperlinkButton:hover, HyperlinkLabel:hover, HyperlinkButton:pressed, HyperlinkLabel:pressed { color: @accent_text; }
HyperlinkButton:disabled, HyperlinkLabel:disabled { color: @muted; }
RadioButton, CheckBox { color: @primary_text; }
RadioButton:disabled, CheckBox:disabled { color: @muted; }
ComboBox, ModelComboBox, LineEdit, TextEdit, PlainTextEdit, TextBrowser,
SpinBox, DoubleSpinBox, DateEdit, DateTimeEdit, TimeEdit,
CompactSpinBox, CompactDoubleSpinBox, CompactDateEdit, CompactDateTimeEdit, CompactTimeEdit,
CalendarPicker, PickerBase { color: @primary_text; }
ComboBox[isPlaceholderText=true], ModelComboBox[isPlaceholderText=true] { color: @muted; }
ComboBox:pressed, ModelComboBox:pressed { color: @primary_text; }
ComboBox:disabled, ModelComboBox:disabled, LineEdit:disabled, TextEdit:disabled,
PlainTextEdit:disabled, TextBrowser:disabled, SpinBox:disabled, DoubleSpinBox:disabled,
DateEdit:disabled, DateTimeEdit:disabled, TimeEdit:disabled, CompactSpinBox:disabled,
CompactDoubleSpinBox:disabled, CompactDateEdit:disabled, CompactDateTimeEdit:disabled,
CompactTimeEdit:disabled, CalendarPicker:disabled { color: @muted; }
SwitchButton>QLabel { color: @primary_text; }
SwitchButton>QLabel:disabled { color: @muted; }
MenuActionListWidget::item { color: @primary_text; }
MenuActionListWidget::item:disabled { color: @faint_text; }
MenuActionListWidget::item:selected, MenuActionListWidget::item:selected:active { color: @primary_text; }
PivotItem { color: @muted; }
PivotItem[isSelected=true], PivotItem[isSelected=true]:hover, PivotItem[isSelected=true]:pressed,
PivotItem[isSelected=false]:hover { color: @primary_text; }
PivotItem[isSelected=false]:pressed { color: @muted; }
SegmentedItem[isSelected=true], SegmentedToolItem[isSelected=true] { color: @primary_text; }
SegmentedItem[isSelected=false], SegmentedToolItem[isSelected=false] { color: @muted; }
SettingCardGroup>QLabel, HeaderCardWidget #headerLabel { color: @primary_text; }
QLabel#titleLabel, ExpandSettingCard QLabel#titleLabel { color: @primary_text; }
QLabel#contentLabel, ExpandSettingCard QLabel#contentLabel, RangeSettingCard>QLabel#valueLabel { color: @muted; }
QLabel:disabled, ExpandSettingCard QLabel#titleLabel:disabled,
ExpandSettingCard QLabel#contentLabel:disabled, RangeSettingCard>QLabel#valueLabel:disabled { color: @faint_text; }
SettingCard QPushButton, ExpandSettingCard QPushButton { color: @btn_text; }
SettingCard PrimaryPushButton, ExpandSettingCard PrimaryPushButton,
SettingCard PrimaryToolButton, ExpandSettingCard PrimaryToolButton { color: @on_accent; }
SettingCard #primaryButton { color: @on_accent; }
QHeaderView::section { color: @body_text; }
QTreeView:disabled { color: @muted; }
FluentTitleBar>QLabel#titleLabel, SplitTitleBar>QLabel#titleLabel { color: @primary_text; }
InfoBar #titleLabel { color: @primary_text; }
InfoBar #contentLabel { color: @body_text; }
TeachingTip #titleLabel { color: @primary_text; }
TeachingTip #contentLabel { color: @body_text; }
InfoBadge, StateToolTip QLabel, ToastToolTip QLabel { color: @on_accent; }
ToolTip QLabel { color: @primary_text; }
QDialog QLabel, MessageBoxBase QLabel, Dialog QLabel, MessageDialog QLabel { color: @dialog_body_text; }
QDialog QLabel#titleLabel, MessageBoxBase QLabel#titleLabel, Dialog QLabel#titleLabel,
MessageDialog QLabel#titleLabel { color: @dialog_title_text; }
QDialog QLabel#windowTitleLabel { color: @muted; }
QDialog QPushButton, MessageBoxBase QPushButton, Dialog QPushButton, MessageDialog QPushButton,
ColorDialog QPushButton, FolderListDialog QPushButton { color: @btn_text; }
QDialog QPushButton:disabled, MessageBoxBase QPushButton:disabled, Dialog QPushButton:disabled,
MessageDialog QPushButton:disabled, ColorDialog QPushButton:disabled,
FolderListDialog QPushButton:disabled { color: @muted; }
QDialog PrimaryPushButton:!disabled, MessageBoxBase PrimaryPushButton:!disabled, Dialog PrimaryPushButton:!disabled,
MessageDialog PrimaryPushButton:!disabled, ColorDialog PrimaryPushButton:!disabled,
FolderListDialog PrimaryPushButton:!disabled { color: @on_accent; }
ColorDialog QLabel, FolderListDialog QLabel { color: @dialog_body_text; }
FluentLabelBase { color: @primary_text; }
MutedLabel, CaptionLabel { color: @muted; }
BodyLabel, ItalicBodyLabel { color: @body_text; }
StrongBodyLabel, SubtitleLabel, TitleLabel, LargeTitleLabel, DisplayLabel { color: @primary_text; }
HyperlinkLabel { color: @accent_text; }
""" + "\n".join(
    f'FluentLabelBase[pirachestRole="{role}"] {{ color: @{role}; }}'
    for _group, _roles in TEXT_COLOR_ROLE_GROUPS
    for role, _label in _roles
)
_QSS_COLOR_DECL = re.compile(r"(?<![-\w])color\s*:\s*[^;{}]+;")
# border / border-top|bottom|left|right declarations (not border-radius, border-color, border-width).
_QSS_BORDER_DECL = re.compile(r"(?<![-\w])border(?:-(?:top|bottom|left|right))?\s*:\s*[^;{}]+;")
_SCROLL_TPL = """
QScrollBar:vertical { background: transparent; width: 10px; margin: 0; }
QScrollBar::handle:vertical {
    background: @scrollbar_handle; border-radius: 3px; min-height: 24px; margin: 0 4px 0 0;
}
QScrollBar::handle:vertical:hover, QScrollBar::handle:vertical:pressed {
    background: @scrollbar_handle_hover;
}
QScrollBar:horizontal { background: transparent; height: 10px; margin: 0; }
QScrollBar::handle:horizontal {
    background: @scrollbar_handle; border-radius: 3px; min-width: 24px; margin: 0 0 4px 0;
}
QScrollBar::handle:horizontal:hover, QScrollBar::handle:horizontal:pressed {
    background: @scrollbar_handle_hover;
}
QScrollBar::add-line, QScrollBar::sub-line {
    width: 0; height: 0; background: transparent; border: none;
}
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QScrollBar::up-arrow, QScrollBar::down-arrow,
QScrollBar::left-arrow, QScrollBar::right-arrow { width: 0; height: 0; background: none; }
QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget > QWidget { background: transparent; }
"""
_POPUP_TPL = """
QToolTip {
    background-color: @dialog_bg; color: @primary_text;
    border: 1px solid @dialog_border; border-radius: 6px; padding: 5px 9px;
}
QMenu[piraNativeMenu="true"] {
    background-color: @dialog_bg; color: @primary_text;
    border: 1px solid @dialog_border; border-radius: 8px; padding: 5px;
}
QMenu[piraNativeMenu="true"]::item {
    background: transparent; color: @primary_text;
    padding: 6px 26px 6px 12px; margin: 1px 2px; border-radius: 5px;
}
QMenu[piraNativeMenu="true"]::item:selected { background-color: @surface_tint_strong; color: @primary_text; }
QMenu[piraNativeMenu="true"]::item:disabled { color: @faint_text; }
QMenu[piraNativeMenu="true"]::separator { height: 1px; background: @dialog_border; margin: 4px 8px; }
QMenu[piraNativeMenu="true"]::indicator { width: 14px; height: 14px; }
QMenuBar { background: transparent; color: @primary_text; }
QMenuBar::item { background: transparent; padding: 4px 9px; border-radius: 4px; }
QMenuBar::item:selected { background: @surface_tint_strong; }
"""
def _tooltip_qss() -> str:
    p = palette()
    bg, fg = _parse_rgba(p["card_bg"]), _parse_rgba(p["primary_text"])
    fill = _fmt(tuple(round(a * .9 + b * .1) for a, b in zip(bg[:3], fg[:3])) + (1.0,)) if bg and fg else p["card_bg"]
    family = QApplication.font().family().replace('"', "")
    return (f"ToolTip {{ border-radius: 4px; }}"
            f"ToolTip > #container {{ background-color: {fill}; border: 1px solid {p['card_border']}; border-radius: 4px; }}"
            f'QLabel {{ background-color: transparent; font: 12px "{family}"; color: {p["body_text"]}; border: none; }}')


_SETTINGS_TPL = """
%page% { background-color: @page_bg_gradient; border: none; }
%group% { color: @primary_text; font-weight: 600; font-size: 16px;
          padding-top: $group_title_pad_top; padding-bottom: $group_title_pad_bottom; }
%card% { background-color: @card_bg_gradient; border: none; border-radius: $card_radius; padding: $card_padding; }
%card_hover% { background-color: @card_hover_gradient; border: none; }
%title% { color: @primary_text; font-weight: 600; }
%content%, %caption% { color: @muted; }
%input% { background-color: @input_bg; border: $input_border_width solid @input_border;
          border-radius: $input_radius; color: @primary_text; padding: $input_padding; }
%input_hover% { border: $input_border_width solid @input_border_hover; }
%input_focus% { border: $input_border_width_focus solid @input_border_focus; }
%btn% { background-color: @btn_bg; border: none;
        border-radius: $btn_radius; color: @btn_text; padding: $btn_padding; }
%btn_hover% { background-color: @btn_hover; border: none; }
%subtitle% { color: @primary_text; }
%body% { color: @muted; }
"""
_DIALOG_TPL = """
%root% { background-color: @dialog_bg_gradient; border: 1px solid @dialog_border;
         border-radius: $dialog_radius; color: @dialog_body_text; }
%label% { color: @dialog_body_text; background: transparent; }
%titles% { color: @dialog_title_text; background: transparent; }
%caption% { color: @dialog_body_text; background: transparent; }
%btns% { border-radius: $btn_radius; padding: $btn_padding; }
%btn% { background-color: @btn_bg; border: none; color: @btn_text; }
%btn_hover% { background-color: @btn_hover; }
%primary% { color: @on_accent; }
%inputs% { background-color: @input_bg; border: $input_border_width solid @input_border;
           border-radius: $input_radius; color: @primary_text; padding: $input_padding; }
%cardw% { background-color: @card_bg_gradient; border: none; border-radius: $card_radius; }
%bar% { background-color: transparent; border: none;
        border-bottom-left-radius: $dialog_radius; border-bottom-right-radius: $dialog_radius; }
#pirachestDialogBody { border-radius: $dialog_radius; }
"""

_SELECTION_TPL = """
QLineEdit, QTextEdit, QPlainTextEdit, QTextBrowser, QAbstractItemView {
    selection-background-color: @accent;
    selection-color: @on_accent;
}
QLabel { selection-background-color: @accent; selection-color: @on_accent; }
"""


def base_text_qss() -> str:
    return manager.qss(("base_text",), _BASE_TEXT_TPL)


def qfluent_text_tint_qss() -> str:
    return manager.qss(("qfluent_text",), _TEXT_TINT_TPL)


def scroll_area_qss() -> str:
    return manager.qss(("scroll",), _SCROLL_TPL)


def popup_qss() -> str:
    return manager.qss(("popup",), _POPUP_TPL)


def selection_qss() -> str:
    return manager.qss(("selection",), _SELECTION_TPL)


def settings_qss(page_object_names: tuple = ("#settingsPage", "#aboutPage")) -> str:
    pages = tuple(page_object_names)

    def build() -> str:
        cards = ("SettingCard", "SwitchSettingCard", "CardWidget")
        labels = ("SettingCard", "SwitchSettingCard")
        inputs = ("LineEdit", "ComboBox", "SpinBox", "CompactSpinBox", "DoubleSpinBox")
        return _fill(_SETTINGS_TPL, {
            "page": ", ".join(pages), "group": _sels(pages, ("SettingCardGroup > QLabel",)),
            "card": _sels(pages, cards), "card_hover": _sels(pages, cards, ":hover"),
            "title": _sels(pages, labels, " QLabel#titleLabel"), "content": _sels(pages, labels, " QLabel#contentLabel"),
            "caption": _sels(pages, ("CaptionLabel",)), "input": _sels(pages, inputs),
            "input_hover": _sels(pages, inputs, ":hover"), "input_focus": _sels(pages, ("LineEdit", "ComboBox"), ":focus"),
            "btn": _sels(pages, ("PushButton",)), "btn_hover": _sels(pages, ("PushButton",), ":hover"),
            "subtitle": _sels(pages, ("SubtitleLabel",)), "body": _sels(pages, ("BodyLabel",)),
        })
    return manager.qss(("settings", pages), build)


def dialog_qss(selectors: tuple = ("MessageBoxBase", "QDialog", "Ui_MessageBox")) -> str:
    sel = tuple(selectors)
    return manager.qss(("dialog", sel), lambda: _fill(_DIALOG_TPL, {
        "root": ", ".join(sel), "label": _sels(sel, ("QLabel",)),
        "titles": _sels(sel, ("SubtitleLabel", "TitleLabel", "StrongBodyLabel")),
        "caption": _sels(sel, ("CaptionLabel",)), "btns": _sels(sel, ("PushButton", "PrimaryPushButton")),
        "primary": _sels(sel, ("PrimaryPushButton",), ":!disabled"), "btn": _sels(sel, ("PushButton",)), "btn_hover": _sels(sel, ("PushButton",), ":hover"),
        "inputs": _sels(sel, ("LineEdit", "ComboBox")),
        "cardw": _sels(sel, ("CardWidget",)),
        "bar": _sels(sel, ("#pirachestButtonBar",)),
    }))


def custom_theme_qss() -> str:
    meta = manager._meta
    return manager.qss(("custom", meta.id), meta.custom_qss) if meta is not None and meta.custom_qss else ""


_INTEGRATED = False


def _install_integration() -> None:
    from .menus import _patch_native_menu_theming, _patch_qfluent_switch_and_menus
    global _INTEGRATED
    if _INTEGRATED:
        return
    _INTEGRATED = True
    for step in (_patch_qfluent_combo_menu_exec, _patch_mask_dialog_overlay, _patch_message_box_theming,
                 _patch_infobar_theming, _patch_label_theming, _patch_spin_box_layout,
                 _patch_qfluent_scrollbars,
                 _patch_qfluent_text_tint, _patch_qfluent_tm_rules,
                 _patch_qfluent_theme_color, _patch_nav_indicator, _patch_icon_ink,
                 _patch_native_menu_theming, _patch_qfluent_switch_and_menus):
        try:
            step()
        except Exception:
            _log.exception("qfluentwidgets integration step %s failed", step.__name__)


def surface_qss() -> str:
    p = palette()
    return ("SettingCard, SwitchSettingCard, ExpandSettingCard, CardWidget, SimpleCardWidget, HeaderCardWidget "
            f"{{ background-color: {p['card_bg_gradient']}; border: none; border-radius: 10px; }}")


def global_app_qss() -> str:
    _install_integration()
    return "\n".join(s for s in (base_text_qss(), qfluent_text_tint_qss(),
                                 scroll_area_qss(), popup_qss(), dialog_qss(),
                                 selection_qss(), surface_qss(), custom_theme_qss()) if s)


def _qhex(c: QColor) -> str:
    return c.name(QColor.NameFormat.HexArgb) if c.alpha() < 255 else c.name()


def _nav_ink(key: str, fallback) -> str:
    chrome = _ACTIVE_CHROME.get("chrome")
    if chrome is not None:
        with suppress(Exception):
            color = (chrome._ensure_resolved().get("nav") or {}).get(key)
            if isinstance(color, QColor):
                return _qhex(color)
    return fallback()


def nav_icon_color() -> str:
    return _nav_ink("icon", resolve_icon_color)


def _palette_fingerprint(_palette_dict=None) -> int:
    return manager.version


def apply_pivot_theme(pivot) -> None:
    base = pivot.styleSheet()

    def _apply() -> None:
        qss = manager.qss(("pivot",), _PIVOT_TPL)
        pivot.setStyleSheet(base + qss)
        for item in pivot.items.values():
            item.setStyleSheet(qss)
    register_theme_refresh(pivot, _apply)
