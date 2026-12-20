//! Downloads page: live HTTP queue with pause/resume/cancel, stats and folder access.

use crate::style;
use crate::widgets::{self, human_bytes, human_speed, hint};
use crate::{t, App};
use eframe::egui::{self, Align, RichText, Ui};
use pirachest_core::downloads::{DownloadItem, DownloadStatus};

#[derive(Default)]
pub struct DownloadsPage {
    pub filter: Filter,
}

#[derive(Default, PartialEq, Eq, Clone, Copy)]
pub enum Filter {
    #[default]
    All,
    Active,
    Finished,
}

#[derive(Clone)]
enum Action {
    Pause(String),
    Resume(String),
    Cancel(String),
    Remove(String),
    OpenFolder(String),
    ClearFinished,
    PauseAll,
    ResumeAll,
}

fn status_color(theme: &pirachest_core::theme::ResolvedTheme, status: &DownloadStatus) -> eframe::egui::Color32 {
    let role = match status {
        DownloadStatus::Queued => "state_queued",
        DownloadStatus::Downloading => "state_downloading",
        DownloadStatus::Paused => "state_paused",
        DownloadStatus::Completed => "state_completed",
        DownloadStatus::Failed => "state_error",
        DownloadStatus::Cancelled => "state_cancelled",
    };
    style::fill(theme, role)
}

fn eta(item: &DownloadItem) -> String {
    if item.speed_bps == 0 || item.total_bytes == 0 {
        return "--".to_string();
    }
    let left = item.total_bytes.saturating_sub(item.downloaded_bytes);
    let secs = left / item.speed_bps;
    if secs >= 3600 {
        format!("{}h {}m", secs / 3600, (secs % 3600) / 60)
    } else if secs >= 60 {
        format!("{}m {}s", secs / 60, secs % 60)
    } else {
        format!("{secs}s")
    }
}

impl App {
    pub(crate) fn ui_downloads(&mut self, ui: &mut Ui) {
        let theme = self.theme.clone();
        let lang = self.lang.clone();
        let text = style::fill(&theme, "primary_text");
        let muted = style::fill(&theme, "muted");

        style::heading(
            ui,
            &theme,
            &t(&lang, "nav.downloads"),
            "HTTP downloads are handled by the Rust port. BitTorrent, magnet links and seeding are not part of it.",
        );

        let stats = self.downloads.stats();
        ui.horizontal_wrapped(|ui| {
            widgets::stat_tile(ui, &theme, &t(&lang, "download.stats_active"), &stats.active.to_string());
            widgets::stat_tile(ui, &theme, &t(&lang, "download.stats_queued"), &stats.queued.to_string());
            widgets::stat_tile(
                ui,
                &theme,
                &t(&lang, "download.stats_completed"),
                &stats.completed.to_string(),
            );
            widgets::stat_tile(
                ui,
                &theme,
                &t(&lang, "download.stats_download_speed"),
                &human_speed(stats.total_speed_bps),
            );
        });
        ui.add_space(10.0);

        let mut action: Option<Action> = None;
        ui.horizontal_wrapped(|ui| {
            if ui
                .add(widgets::secondary_button(&theme, &t(&lang, "download.open_downloads_folder")))
                .clicked()
            {
                widgets::open_folder(&self.paths.download_root());
            }
            if ui.add(widgets::secondary_button(&theme, &t(&lang, "download.pause_all"))).clicked() {
                action = Some(Action::PauseAll);
            }
            if ui.add(widgets::secondary_button(&theme, &t(&lang, "download.resume_all"))).clicked() {
                action = Some(Action::ResumeAll);
            }
            if ui
                .add(widgets::secondary_button(&theme, "Clear finished"))
                .clicked()
            {
                action = Some(Action::ClearFinished);
            }
            ui.separator();
            for (value, label) in [
                (Filter::All, t(&lang, "download.filter_all")),
                (Filter::Active, t(&lang, "download.stats_active")),
                (Filter::Finished, t(&lang, "download.stats_completed")),
            ] {
                if widgets::chip(ui, &theme, &label, self.downloads_ui.filter == value).clicked() {
                    self.downloads_ui.filter = value;
                }
            }
        });
        ui.add_space(10.0);

        let items = self.downloads.items();
        let visible: Vec<DownloadItem> = items
            .into_iter()
            .filter(|item| match self.downloads_ui.filter {
                Filter::All => true,
                Filter::Active => item.status.is_active() || item.status == DownloadStatus::Paused,
                Filter::Finished => item.status.is_finished(),
            })
            .collect();

        if visible.is_empty() {
            style::card(&theme).show(ui, |ui| {
                ui.label(RichText::new(t(&lang, "download.no_downloads_yet")).size(17.0).strong().color(text));
                hint(ui, &theme, &t(&lang, "download.empty_hint"));
            });
            return;
        }

        egui::ScrollArea::vertical().id_salt("downloads_list").auto_shrink([false, false]).show(ui, |ui| {
            for item in &visible {
                let color = status_color(&theme, &item.status);
                style::card(&theme).show(ui, |ui| {
                    ui.horizontal(|ui| {
                        ui.label(
                            RichText::new(item.display_name())
                                .size(15.0)
                                .strong()
                                .color(text),
                        );
                        widgets::state_badge(ui, color, item.status.label());
                        if item.status.is_active() && item.speed_bps > 0 {
                            ui.label(
                                RichText::new(human_speed(item.speed_bps))
                                    .size(12.0)
                                    .color(style::c32(theme.rgba("accent"))),
                            );
                        }
                        ui.with_layout(egui::Layout::right_to_left(Align::Center), |ui| {
                            match item.status {
                                DownloadStatus::Downloading | DownloadStatus::Queued => {
                                    if ui
                                        .add(widgets::secondary_button(&theme, &t(&lang, "download.pause")))
                                        .clicked()
                                    {
                                        action = Some(Action::Pause(item.id.clone()));
                                    }
                                    if ui
                                        .add(widgets::secondary_button(&theme, &t(&lang, "download.cancel")))
                                        .clicked()
                                    {
                                        action = Some(Action::Cancel(item.id.clone()));
                                    }
                                }
                                DownloadStatus::Paused => {
                                    if ui
                                        .add(widgets::accent_button(&theme, &t(&lang, "download.resume")))
                                        .clicked()
                                    {
                                        action = Some(Action::Resume(item.id.clone()));
                                    }
                                    if ui
                                        .add(widgets::secondary_button(&theme, &t(&lang, "download.cancel")))
                                        .clicked()
                                    {
                                        action = Some(Action::Cancel(item.id.clone()));
                                    }
                                }
                                DownloadStatus::Completed => {
                                    if ui
                                        .add(widgets::secondary_button(&theme, &t(&lang, "download.open_folder")))
                                        .clicked()
                                    {
                                        action = Some(Action::OpenFolder(item.id.clone()));
                                    }
                                    if ui
                                        .add(widgets::secondary_button(&theme, &t(&lang, "download.remove")))
                                        .clicked()
                                    {
                                        action = Some(Action::Remove(item.id.clone()));
                                    }
                                }
                                DownloadStatus::Failed | DownloadStatus::Cancelled => {
                                    if ui
                                        .add(widgets::secondary_button(&theme, &t(&lang, "download.remove")))
                                        .clicked()
                                    {
                                        action = Some(Action::Remove(item.id.clone()));
                                    }
                                }
                            }
                        });
                    });

                    if item.status != DownloadStatus::Completed {
                        let fraction = item.progress();
                        let bar_width = (ui.available_width() - 10.0).max(100.0);
                        widgets::progress_bar(ui, &theme, fraction, bar_width, 8.0, color);
                        ui.horizontal(|ui| {
                            let total = if item.total_bytes > 0 {
                                human_bytes(item.total_bytes)
                            } else {
                                t(&lang, "download.unknown")
                            };
                            ui.label(
                                RichText::new(format!(
                                    "{} / {}  ·  {:.0}%",
                                    human_bytes(item.downloaded_bytes),
                                    total,
                                    fraction * 100.0
                                ))
                                .size(11.5)
                                .color(muted),
                            );
                            if item.status == DownloadStatus::Downloading {
                                ui.label(
                                    RichText::new(pirachest_core::i18n::tr_with(
                                        &lang,
                                        "download.eta_left",
                                        Some("{eta} left"),
                                        &[("eta", eta(item))],
                                    ))
                                    .size(11.5)
                                    .color(muted),
                                );
                            }
                        });
                    }

                    if !item.dest_path.is_empty() {
                        ui.label(RichText::new(&item.dest_path).size(11.0).color(muted));
                    }
                    if let Some(err) = &item.error {
                        ui.label(
                            RichText::new(err)
                                .size(12.0)
                                .color(style::fill(&theme, "state_error")),
                        );
                    }
                });
                ui.add_space(6.0);
            }
        });

        if let Some(action) = action {
            self.apply_download_action(action);
        }
    }

    fn apply_download_action(&mut self, action: Action) {
        match action {
            Action::Pause(id) => {
                self.downloads.pause(&id);
            }
            Action::Resume(id) => {
                self.downloads.resume(&id);
            }
            Action::Cancel(id) => {
                self.downloads.cancel(&id);
            }
            Action::Remove(id) => {
                self.downloads.remove(&id);
            }
            Action::OpenFolder(id) => {
                if let Some(item) = self.downloads.get(&id) {
                    let path = std::path::PathBuf::from(&item.dest_path);
                    if let Some(parent) = path.parent() {
                        widgets::open_folder(parent);
                    }
                }
            }
            Action::ClearFinished => {
                self.downloads.clear_finished();
                self.downloads.clear_failed();
            }
            Action::PauseAll => {
                for item in self.downloads.items() {
                    if item.status.is_active() {
                        self.downloads.pause(&item.id);
                    }
                }
            }
            Action::ResumeAll => {
                for item in self.downloads.items() {
                    if item.status == DownloadStatus::Paused {
                        self.downloads.resume(&item.id);
                    }
                }
            }
        }
    }
}
