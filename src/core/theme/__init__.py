from __future__ import annotations

from .gfx import GL_VERSION, _GL_CHOSEN, _GL_LINUX, _GL_PROFILES, _probe_gl, gl_surface_format, opengl_available
from .motion import _OS_MOTION_TTL, _REDUCE_MOTION_SPI, _os_animations_allowed, _os_motion_cache, animations_enabled, fade_in, pop_in
from .layout import LAYOUT, PALETTE_ROLES
from .palettes import _ACCENT_ROLES, _BACKDROP_ACCENT_ROLES, _FN_RE, _LEGIBILITY, _NAV_SURF, _REF_RE, _RGB_RE, _ROLE_SET, _RULES, _SURF, _SURFACE_ROOTS, _TEXT_TIERS, _apply_fn, _apply_text_tiers, _brighten_for_backdrop, _enforce_legibility, _flat, _fmt, _legible, _lin, _lum, _parse_rgba, _ratio, _rederive_stale, _smooth, _toward, resolve_palette
from .presets import APP_SERIES, APP_VERSION, APP_VERSION_TUPLE, ThemePreset, TitleBarSpec, _BACKDROPS, _BASE, _BUILTINS, _BUILTIN_DIR, _CORNERS, _DARK, _DEFAULT_TITLEBAR, _LIGHT, _MAX_BUILD, _POPOUT_SFX_HOOK, _TITLEBAR_DEFAULTS, _accent_src, _clamp_int, _deep_merge, _dict, _float, _format_accepts, _format_bounds, _format_spec, _int, _layers, _log, _next_base, _num, _opt_str, _pair, _parse_backdrop, _prev_end, _read_builtins, _version_tuple, set_popout_sfx_hook
from .registry import BUILTIN_PRESETS, FONT_COLOR_ROLE_GROUPS, ICON_COLOR_ROLE_GROUPS, PresetRegistry, TEXT_COLOR_ROLE_GROUPS, _FONT_ROLES, _SFX_KEYS, _builtin_preset, _load_json, _parse_background, _parse_icon_spec, _read_json, _resolve_asset, _resolve_icon_image, _resolve_sfx, _roles_of, _themes_dir, _user_accent_color, _write_json, font_color_roles
from .stores import ICON_SLOTS, IconOverrideStore, OverrideStore, _Debounced, _FLUENT_ICON_BY_NAME, _fluent_icon_by_name, icon_slot_default_name
from .icons import _LRU, _ScaleToFillIconEngine, _autocropped_pixmap, _filled, _fluent_qicons, _pix_cache, _tinted, _tinted_key, filled_icon, fluent_qicon, image_icon, tinted_icon, trimmed_icon
from .color import IS_WIN, _RGBA, _linear_channel, _luminance, _surface_rgb, contrast_ratio, ensure_contrast, legible_text, text_on, to_color
from .backdrop import DwmBackdrop, _Accent, _BlurBehind, _CORNER_PREF, _CompAttr, _Margins, _build
from .rules import ScrollingTextDelegate, _STATES, _TM_MARK, _WIDGET_RULES_KEY, _apply_tm_rules, _class_chain, _css_to_dict, _match, _restore_tm_rules, _slug, _spec_icon, _tm_css, _tm_hits, _tm_seq, _tm_touched, apply_widget_rules
from .nav import _ACTIVE_CHROME, _NAV_ICON_CACHE, _NAV_PAINT_PATCHED, _nav_indicator_color, _patch_nav_paint, _register_nav_chrome, clear_nav_icon_cache
from .theme_manager import ThemeManager, _LOADED_FONT_FAMILIES, _RefreshBus, _eased_stops, _flat_surfaces, _layout, _meta_if, _set_dialog_gradient, _transparent_window_enabled, _xmb_dialog, accent_locked, activate_theme, active_preset_id, all_preset_ids, all_presets, clear_all_icon_overrides, clear_font_color_overrides, clear_icon_override, clear_tr_color_overrides, dialog_gradient, go_live_theme, manager, notify_accent_changed, palette, preset_label, preset_meta, register_theme_refresh, reload_custom_themes, resolve_font_families, resolve_icon_color, resolve_text_color, set_active_preset, set_font_color_override, set_icon_color_for_id, set_icon_override, set_text_color_for_id, set_theme_format, theme_backdrop, theme_background, theme_background_info, theme_background_scope, theme_format_ok, theme_format_state, theme_format_version, theme_sfx_path, theme_shader_aa, theme_shader_fps, theme_shader_image_path, theme_shader_path, theme_shader_scale, theme_titlebar, theme_transparent_window, theme_win7_frame
from .patches import _BORDERLESS_SHEET, _apply_rounded_mask, _patch_icon_ink, _patch_message_box_theming, _patch_nav_indicator, _patch_qfluent_combo_menu_exec, _patch_qfluent_text_tint, _patch_qfluent_theme_color, _patch_qfluent_tm_rules, _patch_spin_box_layout, _theme_dialog_class, apply_tool_button_theme
from .widgets import ThemedSlider, _INFOBAR_KIND_BY_ICON_VALUE, _LABEL_ROLE_BY_CLASS, _patch_infobar_theming, _patch_label_theming, accent_icon, apply_label_theme, apply_slot_icon_theme, branded_icon, count_badge_qss, icon_override_pixmap, themed_icon, themed_nav_icon
from .qss import _BASE_TEXT_TPL, _DIALOG_TPL, _INTEGRATED, _PIVOT_TPL, _POPUP_TPL, _QPALETTE_ROLE_BY_NAME, _QSS_ALPHA, _QSS_BORDER_DECL, _QSS_COLOR_DECL, _QSS_ROLE_BY_TOKEN, _SCROLL_TPL, _SELECTION_TPL, _SETTINGS_TPL, _TEXT_TINT_TPL, _TOKEN, _build_app_palette, _fill, _install_integration, _nav_ink, _on_accent_text, _palette_color, _palette_fingerprint, _qhex, _render, _restyle_qfluent_widgets, _sels, _tooltip_qss, apply_app_palette, apply_pivot_theme, base_text_qss, custom_theme_qss, dialog_qss, global_app_qss, nav_icon_color, popup_qss, qfluent_text_tint_qss, scroll_area_qss, selection_qss, settings_qss, surface_qss
from .menus import _HOVER_SOFTEN, _MENU_ROW, _menu_font_qss, _menu_opaque, _menu_radius, _menu_surface_base, _menu_surface_qss, _menu_text_pad, _nav_state_css, _over_opaque, _patch_native_menu_theming, _patch_qfluent_switch_and_menus, _round_menu_surface
from .chrome import ChromeChip, ChromeTitleBar, ChromeTitleLabel, WindowChrome, _CANARY_LABEL, _CANARY_SUFFIX, _CHIP_BASE_STYLE, _draw_text, _round_shape, _title_parts


def open_theme_maker(parent=None):
    from src.gui.stuff.theme_maker import open_theme_maker as _open
    return _open(parent)


def __getattr__(name):
    if name in {'ThemeMaker', 'ThemeMaker', '_ask_color', '_IconPicker', '_PickOverlay', '_ColorButton', '_PropRow', '_card', '_scrolled', '_QUICK', '_GROUPS', '_PROP_GROUPS', '_TABS', '_EXAMPLE_SHADER', '_group_of', '_valid_color', '_valid_expr'}:
        from src.gui.stuff import theme_maker
        return getattr(theme_maker, name)
    raise AttributeError(name)


import src.gui.stuff.combo_box
