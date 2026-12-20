//! Small shared egui widgets and helpers used across the pages.

use crate::style;
use eframe::egui::{self, Align2, Color32, CornerRadius, FontId, Response, RichText, Stroke, Ui, Vec2};
use pirachest_core::theme::ResolvedTheme;
use std::path::Path;

/// A left-aligned sidebar entry with an accent bar when selected and an optional badge.
pub fn nav_item(ui: &mut Ui, theme: &ResolvedTheme, label: &str, selected: bool, badge: Option<usize>) -> Response {
    let width = ui.available_width();
    let (rect, resp) = ui.allocate_exact_size(Vec2::new(width, 36.0), egui::Sense::click());
    let hovered = resp.hovered();
    let bg = if selected {
        style::fill(theme, "nav_selected_bg")
    } else if hovered {
        style::fill(theme, "nav_hover_bg")
    } else {
        Color32::TRANSPARENT
    };
    let painter = ui.painter();
    if bg != Color32::TRANSPARENT {
        painter.rect_filled(rect, CornerRadius::same(8), bg);
    }
    if selected {
        let bar = egui::Rect::from_min_size(
            egui::pos2(rect.left() + 2.0, rect.top() + 8.0),
            egui::vec2(3.0, rect.height() - 16.0),
        );
        painter.rect_filled(bar, CornerRadius::same(2), style::c32(theme.rgba("accent")));
    }
    let color = if selected {
        style::c32(theme.rgba("nav_selected_text"))
    } else {
        style::fill(theme, "nav_text")
    };
    painter.text(
        egui::pos2(rect.left() + 18.0, rect.center().y),
        Align2::LEFT_CENTER,
        label,
        FontId::proportional(14.0),
        color,
    );
    if let Some(n) = badge {
        if n > 0 {
            let accent = style::c32(theme.rgba("accent"));
            let br = egui::Rect::from_min_size(
                egui::pos2(rect.right() - 34.0, rect.center().y - 9.0),
                egui::vec2(26.0, 18.0),
            );
            painter.rect_filled(br, CornerRadius::same(9), accent);
            painter.text(
                br.center(),
                Align2::CENTER_CENTER,
                n.to_string(),
                FontId::proportional(11.0),
                Color32::WHITE,
            );
        }
    }
    resp.on_hover_cursor(egui::CursorIcon::PointingHand)
}

/// Filled accent button.
pub fn accent_button(theme: &ResolvedTheme, label: &str) -> egui::Button<'static> {
    let accent = style::c32(theme.rgba("accent"));
    let on = style::c32(theme.rgba("on_accent"));
    egui::Button::new(RichText::new(label.to_owned()).color(on).strong())
        .fill(accent)
        .stroke(Stroke::NONE)
        .corner_radius(8)
}

/// Neutral secondary button.
pub fn secondary_button(theme: &ResolvedTheme, label: &str) -> egui::Button<'static> {
    let text = style::fill(theme, "primary_text");
    let bg = style::fill(theme, "btn_bg");
    let border = style::over(style::c32(theme.rgba("btn_border")), bg);
    egui::Button::new(RichText::new(label.to_owned()).color(text))
        .fill(bg)
        .stroke(Stroke::new(1.0, border))
        .corner_radius(8)
}

/// A pill-shaped toggle chip.
pub fn chip(ui: &mut Ui, theme: &ResolvedTheme, label: &str, selected: bool) -> Response {
    let accent = style::c32(theme.rgba("accent"));
    let text = style::fill(theme, "primary_text");
    let bg = style::fill(theme, "card_bg");
    let border = style::over(style::c32(theme.rgba("card_border")), bg);
    let (fill, stroke, fg) = if selected {
        (accent, Stroke::NONE, style::c32(theme.rgba("on_accent")))
    } else {
        (bg, Stroke::new(1.0, border), text)
    };
    ui.add(
        egui::Button::new(RichText::new(label.to_owned()).size(12.5).color(fg).strong())
            .fill(fill)
            .stroke(stroke)
            .corner_radius(15)
            .min_size(Vec2::new(0.0, 26.0)),
    )
    .on_hover_cursor(egui::CursorIcon::PointingHand)
}

/// A checkbox row: title + description on the left, toggle on the right.
/// Returns `true` when the value changed.
pub fn setting_toggle(ui: &mut Ui, theme: &ResolvedTheme, title: &str, desc: &str, value: &mut bool) -> bool {
    let text = style::fill(theme, "primary_text");
    let muted = style::fill(theme, "muted");
    let mut changed = false;
    ui.horizontal(|ui| {
        let full = ui.available_width();
        ui.allocate_ui_with_layout(
            Vec2::new((full - 70.0).max(80.0), 0.0),
            egui::Layout::top_down(egui::Align::LEFT),
            |ui| {
                ui.set_max_width((full - 70.0).max(80.0));
                ui.label(RichText::new(title).strong().color(text));
                if !desc.is_empty() {
                    ui.label(RichText::new(desc).size(12.0).color(muted));
                }
            },
        );
        ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
            if ui.checkbox(value, "").changed() {
                changed = true;
            }
        });
    });
    ui.add_space(2.0);
    changed
}

/// A labelled block: title, description, then the control underneath.
pub fn setting_block(ui: &mut Ui, theme: &ResolvedTheme, title: &str, desc: &str, add: impl FnOnce(&mut Ui)) {
    let text = style::fill(theme, "primary_text");
    let muted = style::fill(theme, "muted");
    ui.vertical(|ui| {
        if !title.is_empty() {
            ui.label(RichText::new(title).strong().color(text));
        }
        if !desc.is_empty() {
            ui.label(RichText::new(desc).size(12.0).color(muted));
        }
        ui.add_space(2.0);
        add(ui);
    });
    ui.add_space(6.0);
}

/// Muted helper text.
pub fn hint(ui: &mut Ui, theme: &ResolvedTheme, text: &str) {
    ui.label(RichText::new(text).size(12.0).color(style::fill(theme, "muted")));
}

/// A small colour swatch with rounded corners.
pub fn swatch(ui: &mut Ui, color: Color32, size: f32) -> Response {
    let (rect, resp) = ui.allocate_exact_size(Vec2::splat(size), egui::Sense::hover());
    ui.painter().rect_filled(rect, CornerRadius::same(5), color);
    ui.painter()
        .rect_stroke(rect, CornerRadius::same(5), Stroke::new(1.0, Color32::from_black_alpha(90)), egui::StrokeKind::Inside);
    resp
}

/// Thin horizontal divider using the palette's border colour.
pub fn divider(ui: &mut Ui, theme: &ResolvedTheme) {
    let card = style::fill(theme, "card_bg");
    let border = style::over(style::c32(theme.rgba("card_border")), card);
    ui.add_space(4.0);
    ui.separator();
    let _ = border;
}

/// Human readable byte count (decimal-free, IEC-ish like upstream download page).
pub fn human_bytes(n: u64) -> String {
    const UNITS: [&str; 5] = ["B", "KB", "MB", "GB", "TB"];
    let mut value = n as f64;
    let mut unit = 0;
    while value >= 1024.0 && unit < UNITS.len() - 1 {
        value /= 1024.0;
        unit += 1;
    }
    if unit == 0 {
        format!("{n} B")
    } else {
        format!("{value:.1} {}", UNITS[unit])
    }
}

/// Human readable transfer speed.
pub fn human_speed(bps: u64) -> String {
    if bps == 0 {
        "0 KB/s".to_string()
    } else {
        format!("{}/s", human_bytes(bps))
    }
}

/// Format seconds as `H:MM:SS` or `M:SS`.
pub fn fmt_duration(secs: f64) -> String {
    if !secs.is_finite() || secs < 0.0 {
        return "--:--".to_string();
    }
    let total = secs.round() as u64;
    let h = total / 3600;
    let m = (total % 3600) / 60;
    let s = total % 60;
    if h > 0 {
        format!("{h}:{m:02}:{s:02}")
    } else {
        format!("{m}:{s:02}")
    }
}

/// Open a folder in the operating system's file manager.
pub fn open_folder(path: &Path) {
    let _ = std::fs::create_dir_all(path);
    #[cfg(target_os = "windows")]
    {
        let _ = std::process::Command::new("explorer").arg(path).spawn();
    }
    #[cfg(target_os = "macos")]
    {
        let _ = std::process::Command::new("open").arg(path).spawn();
    }
    #[cfg(all(unix, not(target_os = "macos")))]
    {
        let _ = std::process::Command::new("xdg-open").arg(path).spawn();
    }
}

/// Rounded progress bar drawn manually so it always honours the palette.
pub fn progress_bar(ui: &mut Ui, theme: &ResolvedTheme, fraction: f32, width: f32, height: f32, color: Color32) {
    let (rect, _) = ui.allocate_exact_size(Vec2::new(width.max(40.0), height), egui::Sense::hover());
    let track = style::fill(theme, "input_bg");
    let painter = ui.painter();
    painter.rect_filled(rect, CornerRadius::same(10), track);
    let f = fraction.clamp(0.0, 1.0);
    if f > 0.0 {
        let fill = egui::Rect::from_min_size(rect.min, Vec2::new((rect.width() * f).max(height.min(rect.width())), rect.height()));
        painter.rect_filled(fill, CornerRadius::same(10), color);
    }
}

/// A row of stat tiles: `(label, value)` pairs.
pub fn stat_tile(ui: &mut Ui, theme: &ResolvedTheme, label: &str, value: &str) {
    style::tile(theme).show(ui, |ui| {
        ui.set_min_width(120.0);
        ui.label(RichText::new(value).size(20.0).strong().color(style::fill(theme, "primary_text")));
        ui.label(RichText::new(label).size(11.5).color(style::fill(theme, "muted")));
    });
}

/// A card-styled clickable row. Returns the full-frame response.
pub fn card_frame(theme: &ResolvedTheme) -> egui::Frame {
    style::card(theme)
}

/// Text edit with a fixed width that looks consistent in settings rows.
pub fn text_edit(ui: &mut Ui, value: &mut String, hint_text: &str, width: f32) -> Response {
    ui.add(
        egui::TextEdit::singleline(value)
            .hint_text(hint_text)
            .desired_width(width)
            .margin(egui::Margin::symmetric(8, 6)),
    )
}

/// Small coloured state badge.
pub fn state_badge(ui: &mut Ui, color: Color32, label: &str) {
    style::badge(ui, color, label);
}
