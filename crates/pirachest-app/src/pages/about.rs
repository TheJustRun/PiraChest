//! About page: provenance, licence, third-party credits and an honest porting status.

use crate::style;
use crate::widgets;
use crate::{t, App, Page};
use eframe::egui::{self, RichText, Ui};

impl App {
    pub(crate) fn ui_about(&mut self, ui: &mut Ui) {
        let theme = self.theme.clone();
        let lang = self.lang.clone();
        let text = style::fill(&theme, "primary_text");
        let muted = style::fill(&theme, "muted");
        let accent = style::c32(theme.rgba("accent"));

        style::heading(ui, &theme, &t(&lang, "about.title"), &t(&lang, "about.description"));

        style::card(&theme).show(ui, |ui| {
            ui.horizontal_wrapped(|ui| {
                style::pill(ui, &theme, &pirachest_core::version::version_label());
                style::pill(ui, &theme, &pirachest_core::version::channel());
                style::pill(ui, &theme, "Rust rebuild");
                ui.label(
                    RichText::new(format!(
                        "Upstream tag {}  ·  commit {}",
                        pirachest_core::version::UPSTREAM_TAG,
                        &pirachest_core::version::UPSTREAM_COMMIT[..12]
                    ))
                    .size(12.0)
                    .color(muted),
                );
            });
            ui.add_space(6.0);
            ui.label(RichText::new(pirachest_core::about::upstream_license_note()).size(12.5).color(text));
            ui.add_space(4.0);
            ui.horizontal_wrapped(|ui| {
                if ui
                    .add(widgets::accent_button(&theme, &t(&lang, "about.open_github")))
                    .clicked()
                {
                    ui.ctx().open_url(egui::OpenUrl::new_tab(pirachest_core::about::upstream_url()));
                }
                if ui.add(widgets::secondary_button(&theme, "Upstream release")).clicked() {
                    ui.ctx()
                        .open_url(egui::OpenUrl::new_tab(pirachest_core::about::upstream_release_url()));
                }
                if ui.add(widgets::secondary_button(&theme, "Open project folder")).clicked() {
                    let root = std::path::PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..");
                    widgets::open_folder(&root);
                }
            });
        });
        ui.add_space(10.0);

        style::section(ui, &theme, "Porting status");
        ui.add_space(2.0);
        widgets::hint(
            ui,
            &theme,
            "This is a Rust rebuild of the upstream Python/PySide6 application, not a byte-for-byte port. Each area states what works here and what does not.",
        );
        ui.add_space(6.0);

        for item in pirachest_core::about::FEATURE_STATUS {
            style::card(&theme).show(ui, |ui| {
                ui.horizontal(|ui| {
                    ui.label(RichText::new(item.area).size(15.5).strong().color(text));
                });
                ui.add_space(2.0);
                ui.horizontal_top(|ui| {
                    widgets::state_badge(ui, style::fill(&theme, "state_completed"), "Ported");
                    ui.add(egui::Label::new(RichText::new(item.ported).size(12.5).color(text)).wrap());
                });
                ui.add_space(2.0);
                ui.horizontal_top(|ui| {
                    widgets::state_badge(ui, style::fill(&theme, "state_error"), "Not ported");
                    ui.add(egui::Label::new(RichText::new(item.not_ported).size(12.5).color(muted)).wrap());
                });
            });
            ui.add_space(6.0);
        }

        ui.add_space(6.0);
        style::card(&theme).show(ui, |ui| {
            style::section(ui, &theme, &t(&lang, "about.packages_title"));
            ui.add_space(4.0);
            for (name, note) in pirachest_core::about::THIRD_PARTY {
                ui.horizontal(|ui| {
                    ui.label(RichText::new(*name).strong().color(text));
                    ui.label(RichText::new(*note).size(12.0).color(muted));
                });
            }
            ui.add_space(6.0);
            widgets::hint(
                ui,
                &theme,
                "Upstream credits: PiraChest was created by JustRun. Theme presets, language files and banner/icon artwork are reused from the upstream tag under the PolyForm Noncommercial License 1.0.0 (see LICENSE-upstream.txt).",
            );
        });

        ui.add_space(8.0);
        if ui
            .add(widgets::secondary_button(&theme, &format!("← {}", t(&lang, "nav.home"))))
            .clicked()
        {
            self.navigate(Page::Home);
        }
        let _ = accent;
    }
}
