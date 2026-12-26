from __future__ import annotations


LAYOUT: dict[str, str] = {
    "card_padding": "12px 16px",
    "card_radius": "10px",
    "input_padding": "7px 10px",
    "input_radius": "6px",
    "btn_padding": "7px 16px",
    "btn_radius": "6px",
    "group_title_pad_top": "8px",
    "group_title_pad_bottom": "4px",
    "input_border_width": "1px",
    "input_border_width_focus": "2px",
    "dialog_radius": "12px",
}


PALETTE_ROLES: tuple[str, ...] = (
    "page_bg", "card_bg", "card_hover", "card_border", "muted", "primary_text",
    "input_bg", "input_border", "input_border_hover", "input_border_focus",
    "btn_bg", "btn_border", "btn_hover", "btn_text", "accent",
    "detail_title", "detail_subtitle", "detail_meta", "detail_box_bg", "detail_box_border",
    "state_queued", "state_downloading", "state_verifying", "state_paused",
    "state_seeding", "state_completed", "state_error", "state_cancelled",
    "faint_text", "body_text", "surface_tint", "surface_tint_strong", "surface_border",
    "hover_tint", "inactive_dot", "poster_fallback_bg", "section_card_bg",
    "section_card_border", "scrollbar_handle", "scrollbar_handle_hover", "list_bg",
    "nav_bg", "nav_text", "nav_icon", "nav_selected_bg", "nav_selected_text",
    "nav_selected_icon", "nav_hover_bg",
    "dialog_bg", "dialog_border", "dialog_title_text", "dialog_body_text", "dialog_accent_text",
    "icon_color", "accent_text", "on_accent",
)
