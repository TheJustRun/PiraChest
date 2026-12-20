//! Home dashboard: welcome banner, local stats, Continue row, recently added music,
//! active downloads and a notice about the online catalogue rows.

use crate::style;
use crate::widgets::{self, fmt_duration, hint};
use crate::{t, t_or, tw, App, Page};
use eframe::egui::{self, Align, RichText, Ui};
use pirachest_core::music::{Track, TrackSort};

impl App {
    pub(crate) fn ui_home(&mut self, ui: &mut Ui) {
        let theme = self.theme.clone();
        let lang = self.lang.clone();
        let text = style::fill(&theme, "primary_text");
        let muted = style::fill(&theme, "muted");
        let accent = style::c32(theme.rgba("accent"));

        // Banner (embedded upstream artwork).
        if let Some(banner) = &self.banner {
            let width = ui.available_width().min(1200.0);
            let height = (width / 4.0).clamp(80.0, 220.0);
            ui.add(
                egui::Image::new(egui::load::SizedTexture::new(banner.id(), egui::vec2(width, height)))
                    .corner_radius(12),
            );
            ui.add_space(10.0);
        }

        ui.horizontal(|ui| {
            ui.vertical(|ui| {
                ui.label(RichText::new(t(&lang, "home.dashboard_welcome")).size(26.0).strong().color(text));
                ui.label(
                    RichText::new(format!(
                        "{} · {}",
                        t(&lang, "app.name"),
                        pirachest_core::version::version_label()
                    ))
                    .size(12.5)
                    .color(muted),
                );
            });
            ui.with_layout(egui::Layout::right_to_left(Align::Center), |ui| {
                style::pill(ui, &theme, pirachest_core::version::channel());
            });
        });
        ui.add_space(12.0);

        // Local stats.
        let roms = self.db.as_ref().map(|db| db.total_roms()).unwrap_or(0);
        let stats = self.downloads.stats();
        let continue_items = self.continue_store.items(None);
        let recent: Vec<Track> = {
            let mut list: Vec<Track> = self.music.sorted(TrackSort::Added).into_iter().cloned().collect();
            list.reverse();
            list.truncate(10);
            list
        };
        ui.horizontal_wrapped(|ui| {
            widgets::stat_tile(ui, &theme, &t(&lang, "nav.minerva"), &roms.to_string());
            widgets::stat_tile(ui, &theme, &t(&lang, "nav.music"), &self.music.tracks.len().to_string());
            widgets::stat_tile(
                ui,
                &theme,
                &t(&lang, "download.stats_active"),
                &stats.active.to_string(),
            );
            widgets::stat_tile(ui, &theme, &t(&lang, "home.dashboard_continue_title"), &continue_items.len().to_string());
        });
        ui.add_space(12.0);

        let mut navigate: Option<Page> = None;
        let mut play: Option<(Track, Vec<Track>, usize)> = None;
        let mut remove_continue: Option<String> = None;
        let mut start_sync = false;

        // Continue row.
        if self.store.settings.home_show_continue && !continue_items.is_empty() {
            ui.horizontal(|ui| {
                ui.label(RichText::new(t(&lang, "home.dashboard_continue_title")).size(17.0).strong().color(text));
                ui.with_layout(egui::Layout::right_to_left(Align::Center), |ui| {
                    if ui.add(widgets::secondary_button(&theme, &t(&lang, "home.dashboard_see_all"))).clicked() {
                        // Nothing beyond this page in the local build.
                    }
                });
            });
            ui.add_space(4.0);
            egui::ScrollArea::horizontal().id_salt("home_continue").max_height(150.0).show(ui, |ui| {
                ui.horizontal(|ui| {
                    let limit = self.store.settings.home_continue_limit.max(1) as usize;
                    for item in continue_items.iter().take(limit) {
                        style::card(&theme).show(ui, |ui| {
                            ui.set_width(230.0);
                            ui.label(RichText::new(&item.title).strong().color(text));
                            if !item.subtitle.is_empty() {
                                ui.label(RichText::new(&item.subtitle).size(12.0).color(muted));
                            }
                            let fraction = if item.duration_ms > 0 {
                                (item.position_ms as f32 / item.duration_ms as f32).clamp(0.0, 1.0)
                            } else {
                                0.0
                            };
                            widgets::progress_bar(ui, &theme, fraction, 200.0, 6.0, accent);
                            ui.horizontal(|ui| {
                                ui.label(
                                    RichText::new(format!(
                                        "{} / {}",
                                        fmt_duration(item.position_ms as f64 / 1000.0),
                                        fmt_duration(item.duration_ms as f64 / 1000.0)
                                    ))
                                    .size(11.0)
                                    .color(muted),
                                );
                                if ui
                                    .add(widgets::secondary_button(&theme, &t(&lang, "download.remove")))
                                    .clicked()
                                {
                                    remove_continue = Some(item.id.clone());
                                }
                            });
                        });
                    }
                });
            });
            ui.add_space(12.0);
        }

        // Recently added local music.
        if self.store.settings.home_show_new_music && !recent.is_empty() {
            ui.horizontal(|ui| {
                ui.label(RichText::new(t(&lang, "home.dashboard_recently_added_title")).size(17.0).strong().color(text));
                ui.with_layout(egui::Layout::right_to_left(Align::Center), |ui| {
                    if ui
                        .add(widgets::secondary_button(&theme, &t(&lang, "nav.music")))
                        .clicked()
                    {
                        navigate = Some(Page::Music);
                    }
                });
            });
            ui.add_space(4.0);
            egui::ScrollArea::horizontal().id_salt("home_music").max_height(140.0).show(ui, |ui| {
                ui.horizontal(|ui| {
                    let queue: Vec<Track> = recent.clone();
                    for (index, track) in recent.iter().enumerate() {
                        style::card(&theme).show(ui, |ui| {
                            ui.set_width(200.0);
                            ui.label(RichText::new(&track.title).strong().color(text));
                            ui.label(RichText::new(track.display_artist()).size(12.0).color(muted));
                            ui.label(
                                RichText::new(fmt_duration(track.duration_secs))
                                    .size(11.0)
                                    .color(muted),
                            );
                            if ui
                                .add(widgets::accent_button(&theme, &t(&lang, "music.play")))
                                .clicked()
                            {
                                play = Some((track.clone(), queue.clone(), index));
                            }
                        });
                    }
                });
            });
            ui.add_space(12.0);
        }

        // Active downloads summary.
        if stats.total > 0 {
            style::card(&theme).show(ui, |ui| {
                ui.horizontal(|ui| {
                    ui.label(
                        RichText::new(tw(
                            &lang,
                            "home.dashboard_active_downloads",
                            Some("{count} downloads active"),
                            &[("count", stats.active.to_string())],
                        ))
                        .strong()
                        .color(text),
                    );
                    ui.label(
                        RichText::new(widgets::human_speed(stats.total_speed_bps))
                            .size(12.0)
                            .color(accent),
                    );
                    ui.with_layout(egui::Layout::right_to_left(Align::Center), |ui| {
                        if ui
                            .add(widgets::secondary_button(&theme, &t(&lang, "home.dashboard_open_item")))
                            .clicked()
                        {
                            navigate = Some(Page::Downloads);
                        }
                    });
                });
            });
            ui.add_space(12.0);
        }

        // Empty index call to action.
        if roms == 0 {
            style::card(&theme).show(ui, |ui| {
                ui.label(RichText::new(t(&lang, "rom_index.empty_title")).size(17.0).strong().color(text));
                ui.label(RichText::new(t(&lang, "rom_index.empty_content")).size(12.5).color(muted));
                ui.add_space(4.0);
                ui.horizontal(|ui| {
                    if ui
                        .add(widgets::accent_button(&theme, &t(&lang, "rom_index.sync_now")))
                        .clicked()
                    {
                        start_sync = true;
                    }
                    if ui
                        .add(widgets::secondary_button(&theme, &t(&lang, "nav.minerva")))
                        .clicked()
                    {
                        navigate = Some(Page::Minerva);
                    }
                });
            });
            ui.add_space(12.0);
        }

        // Honest note about the online rows.
        style::card(&theme).show(ui, |ui| {
            ui.label(
                RichText::new(t_or(
                    &lang,
                    "home.dashboard_all_empty",
                    "Nothing to show here, have some fun around first!",
                ))
                .strong()
                .color(text),
            );
            hint(
                ui,
                &theme,
                "Trending games, TV, anime, manga, books and playlist feeds come from online providers that are not part of this Rust rebuild yet.",
            );
            ui.add_space(4.0);
            if ui
                .add(widgets::secondary_button(&theme, &t(&lang, "nav.about")))
                .clicked()
            {
                navigate = Some(Page::About);
            }
        });

        // Apply deferred actions.
        if let Some((track, queue, index)) = play {
            self.play_track(track, queue, index);
            navigate = Some(Page::Music);
        }
        if let Some(id) = remove_continue {
            self.continue_store.remove(&id);
        }
        if start_sync {
            self.start_sync(false);
            navigate = Some(Page::Minerva);
        }
        if let Some(page) = navigate {
            self.navigate(page);
        }
    }
}
