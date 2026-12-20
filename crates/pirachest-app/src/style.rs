//! egui styling derived from a resolved PiraChest theme palette.
//!
//! The palette roles resolved by `pirachest_core::theme` (the same engine upstream uses to
//! build its Qt stylesheets) are mapped onto egui's `Visuals` and `Style`. Roles with alpha
//! are composited over the page / card backgrounds, because egui does not alpha-blend
//! widget fills against arbitrary parents.

use eframe::egui::{self, Color32, CornerRadius, FontFamily, FontId, Stroke, Visuals};
use pirachest_core::theme::{ResolvedTheme, Rgba};

/// Convert a palette colour to an egui colour (straight alpha).
pub fn c32(c: Rgba) -> Color32 {
    let a = (c.a.clamp(0.0, 1.0) * 255.0).round() as u8;
    Color32::from_rgba_unmultiplied(
        c.r.clamp(0, 255) as u8,
        c.g.clamp(0, 255) as u8,
        c.b.clamp(0, 255) as u8,
        a,
    )
}

/// Alpha-composite `fg` over an opaque `bg`.
pub fn over(fg: Color32, bg: Color32) -> Color32 {
    let a = fg.a() as f32 / 255.0;
    let mix = |f: u8, b: u8| (f as f32 * a + b as f32 * (1.0 - a)).round().clamp(0.0, 255.0) as u8;
    Color32::from_rgb(mix(fg.r(), bg.r()), mix(fg.g(), bg.g()), mix(fg.b(), bg.b()))
}

/// Opaque page background: `page_bg` composited over black or white.
pub fn page(theme: &ResolvedTheme) -> Color32 {
    let p = c32(theme.rgba("page_bg"));
    let base = if theme.rgba("page_bg").is_dark() { Color32::BLACK } else { Color32::WHITE };
    if p.a() == 255 {
        p
    } else {
        over(p, base)
    }
}

/// A palette role flattened onto the page background (safe for egui fills).
pub fn fill(theme: &ResolvedTheme, role: &str) -> Color32 {
    let bg = page(theme);
    let c = c32(theme.rgba(role));
    if c.a() == 255 {
        c
    } else {
        over(c, bg)
    }
}

/// Mix two opaque colours (`t` = share of `b`).
pub fn mix(a: Color32, b: Color32, t: f32) -> Color32 {
    let m = |x: u8, y: u8| (x as f32 * (1.0 - t) + y as f32 * t).round().clamp(0.0, 255.0) as u8;
    Color32::from_rgb(m(a.r(), b.r()), m(a.g(), b.g()), m(a.b(), b.b()))
}

fn luma(c: Color32) -> f32 {
    (0.2126 * c.r() as f32 + 0.7152 * c.g() as f32 + 0.0722 * c.b() as f32) / 255.0
}

/// Build egui `Visuals` from a resolved palette.
pub fn visuals(theme: &ResolvedTheme) -> Visuals {
    let page = page(theme);
    let dark = luma(page) < 0.45;
    let text = fill(theme, "primary_text");
    let accent = c32(theme.rgba("accent"));
    let card = fill(theme, "card_bg");
    let card_border = over(c32(theme.rgba("card_border")), card);
    let input_bg = over(c32(theme.rgba("input_bg")), page);
    let btn_bg = over(c32(theme.rgba("btn_bg")), page);
    let btn_hover = over(c32(theme.rgba("btn_hover")), page);
    let btn_border = over(c32(theme.rgba("btn_border")), btn_bg);
    let input_border = over(c32(theme.rgba("input_border")), input_bg);
    let input_border_hover = over(c32(theme.rgba("input_border_hover")), btn_hover);
    let radius = CornerRadius::same(8);

    let mut v = if dark { Visuals::dark() } else { Visuals::light() };
    v.dark_mode = dark;
    v.panel_fill = page;
    v.window_fill = card;
    v.window_stroke = Stroke::new(1.0, card_border);
    v.window_corner_radius = CornerRadius::same(10);
    v.menu_corner_radius = CornerRadius::same(8);
    v.extreme_bg_color = input_bg;
    v.faint_bg_color = over(c32(theme.rgba("surface_tint")), page);
    v.code.bg_color = input_bg;
    v.override_text_color = Some(text);
    v.hyperlink_color = accent;
    v.warn_fg_color = Color32::from_rgb(0xF2, 0xB1, 0x4B);
    v.error_fg_color = c32(theme.rgba("state_error"));
    v.selection.bg_fill = Color32::from_rgba_unmultiplied(accent.r(), accent.g(), accent.b(), 90);
    v.selection.stroke = Stroke::new(1.0, text);

    use egui::style::WidgetVisuals;
    v.widgets.noninteractive = WidgetVisuals {
        bg_fill: card,
        weak_bg_fill: card,
        bg_stroke: Stroke::new(1.0, card_border),
        fg_stroke: Stroke::new(1.0, text),
        corner_radius: radius,
        expansion: 0.0,
    };
    v.widgets.inactive = WidgetVisuals {
        bg_fill: input_bg,
        weak_bg_fill: btn_bg,
        bg_stroke: Stroke::new(1.0, btn_border),
        fg_stroke: Stroke::new(1.0, text),
        corner_radius: radius,
        expansion: 0.0,
    };
    v.widgets.hovered = WidgetVisuals {
        bg_fill: btn_hover,
        weak_bg_fill: btn_hover,
        bg_stroke: Stroke::new(1.0, input_border_hover),
        fg_stroke: Stroke::new(1.5, text),
        corner_radius: radius,
        expansion: 0.0,
    };
    v.widgets.active = WidgetVisuals {
        bg_fill: btn_hover,
        weak_bg_fill: btn_hover,
        bg_stroke: Stroke::new(1.0, accent),
        fg_stroke: Stroke::new(1.5, text),
        corner_radius: radius,
        expansion: 0.0,
    };
    v.widgets.open = WidgetVisuals {
        bg_fill: btn_bg,
        weak_bg_fill: btn_bg,
        bg_stroke: Stroke::new(1.0, btn_border),
        fg_stroke: Stroke::new(1.0, text),
        corner_radius: radius,
        expansion: 0.0,
    };
    let _ = (input_border, card_border);
    v
}

/// Apply the palette's visuals and typography to the egui context.
pub fn apply(ctx: &egui::Context, theme: &ResolvedTheme) {
    let v = visuals(theme);
    ctx.set_visuals_of(egui::Theme::Dark, v.clone());
    ctx.set_visuals_of(egui::Theme::Light, v);

    let mut style = (*ctx.style_of(egui::Theme::Dark)).clone();
    style.spacing.item_spacing = egui::vec2(8.0, 8.0);
    style.spacing.button_padding = egui::vec2(10.0, 6.0);
    style.spacing.interact_size = egui::vec2(36.0, 28.0);
    style.spacing.indent = 18.0;
    style.text_styles.insert(egui::TextStyle::Heading, FontId::new(24.0, FontFamily::Proportional));
    style.text_styles.insert(egui::TextStyle::Body, FontId::new(14.5, FontFamily::Proportional));
    style.text_styles.insert(egui::TextStyle::Button, FontId::new(14.0, FontFamily::Proportional));
    style.text_styles.insert(egui::TextStyle::Small, FontId::new(11.5, FontFamily::Proportional));
    style.text_styles.insert(egui::TextStyle::Monospace, FontId::new(13.0, FontFamily::Monospace));
    ctx.set_style_of(egui::Theme::Dark, style.clone());
    ctx.set_style_of(egui::Theme::Light, style);
}

/// Card container frame.
pub fn card(theme: &ResolvedTheme) -> egui::Frame {
    let bg = fill(theme, "card_bg");
    let border = over(c32(theme.rgba("card_border")), bg);
    egui::Frame::new()
        .fill(bg)
        .stroke(Stroke::new(1.0, border))
        .corner_radius(12)
        .inner_margin(egui::Margin::same(14))
}

/// Smaller "tile" frame used for stat cards.
pub fn tile(theme: &ResolvedTheme) -> egui::Frame {
    let bg = fill(theme, "section_card_bg");
    let border = over(c32(theme.rgba("section_card_border")), bg);
    egui::Frame::new()
        .fill(bg)
        .stroke(Stroke::new(1.0, border))
        .corner_radius(10)
        .inner_margin(egui::Margin::symmetric(14, 10))
}

/// Page heading with an optional subtitle.
pub fn heading(ui: &mut egui::Ui, theme: &ResolvedTheme, title: &str, subtitle: &str) {
    let text = fill(theme, "primary_text");
    let muted = fill(theme, "muted");
    ui.label(egui::RichText::new(title).size(24.0).strong().color(text));
    if !subtitle.is_empty() {
        ui.label(egui::RichText::new(subtitle).size(13.0).color(muted));
    }
    ui.add_space(4.0);
}

/// Small section label inside a page.
pub fn section(ui: &mut egui::Ui, theme: &ResolvedTheme, title: &str) {
    let text = fill(theme, "primary_text");
    ui.label(egui::RichText::new(title).size(15.5).strong().color(text));
}

/// A rounded pill label with the accent colour.
pub fn pill(ui: &mut egui::Ui, theme: &ResolvedTheme, label: &str) {
    let accent = c32(theme.rgba("accent"));
    let bg = Color32::from_rgba_unmultiplied(accent.r(), accent.g(), accent.b(), 38);
    egui::Frame::new()
        .fill(bg)
        .corner_radius(20)
        .inner_margin(egui::Margin::symmetric(8, 2))
        .show(ui, |ui| {
            ui.label(egui::RichText::new(label).size(11.5).strong().color(accent));
        });
}

/// Status pill with an arbitrary colour.
pub fn badge(ui: &mut egui::Ui, color: Color32, label: &str) {
    let bg = Color32::from_rgba_unmultiplied(color.r(), color.g(), color.b(), 40);
    egui::Frame::new()
        .fill(bg)
        .corner_radius(20)
        .inner_margin(egui::Margin::symmetric(8, 2))
        .show(ui, |ui| {
            ui.label(egui::RichText::new(label).size(11.5).strong().color(color));
        });
}

/// Panel frame for the central page area.
pub fn central_frame(theme: &ResolvedTheme) -> egui::Frame {
    egui::Frame::new()
        .fill(page(theme))
        .inner_margin(egui::Margin::symmetric(22, 18))
}
