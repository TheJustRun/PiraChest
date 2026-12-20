//! SailSeek: federated local search over the ROM index, local music, Continue and downloads.

use crate::style;
use crate::widgets::{self, hint};
use crate::{t, tw, App, Page};
use eframe::egui::{self, Align, RichText, Ui};
use pirachest_core::music::Track;
use pirachest_core::sailseek::{self, LocalIndex, SailseekCategories, SailseekResult, SailseekTarget};

pub struct SailseekPage {
    pub query: String,
    pub category: Option<&'static str>,
    pub results: Vec<SailseekResult>,
    pub history: Vec<String>,
    pub last_query: String,
    pub searched: bool,
}

impl Default for SailseekPage {
    fn default() -> Self {
        Self {
            query: String::new(),
            category: None,
            results: Vec::new(),
            history: Vec::new(),
            last_query: String::new(),
            searched: false,
        }
    }
}

fn category_color(theme: &pirachest_core::theme::ResolvedTheme, category: &str) -> eframe::egui::Color32 {
    let role = match category {
        "movies" => "state_queued",
        "tv" => "state_downloading",
        "anime" => "state_verifying",
        "manga" => "state_paused",
        "books" => "state_seeding",
        "games" => "state_completed",
        "roms" => "accent",
        "music" => "state_downloading",
        "downloads" => "state_completed",
        _ => "accent",
    };
    style::fill(theme, role)
}

impl App {
    pub(crate) fn ui_sailseek(&mut self, ui: &mut Ui) {
        let theme = self.theme.clone();
        let lang = self.lang.clone();
        let text = style::fill(&theme, "primary_text");
        let muted = style::fill(&theme, "muted");

        style::heading(ui, &theme, &t(&lang, "nav.sailseek"), &t(&lang, "sailseek.hint"));

        let mut run_search = false;
        let mut submit = false;
        let mut navigate: Option<Page> = None;
        let mut play: Option<(Track, Vec<Track>, usize)> = None;

        // Search bar.
        style::card(&theme).show(ui, |ui| {
            ui.horizontal(|ui| {
                let response = ui.add(
                    egui::TextEdit::singleline(&mut self.sailseek_ui.query)
                        .hint_text(t(&lang, "sailseek.placeholder"))
                        .desired_width(ui.available_width() - 130.0)
                        .margin(egui::Margin::symmetric(10, 8))
                        .font(egui::TextStyle::Body),
                );
                if response.changed() {
                    run_search = true;
                }
                if response.lost_focus() && ui.input(|i| i.key_pressed(egui::Key::Enter)) {
                    submit = true;
                }
                if ui.add(widgets::accent_button(&theme, "Search")).clicked() {
                    submit = true;
                }
            });
            ui.add_space(6.0);
            ui.horizontal_wrapped(|ui| {
                if widgets::chip(ui, &theme, &t(&lang, "sailseek.category_all"), self.sailseek_ui.category.is_none()).clicked() {
                    self.sailseek_ui.category = None;
                }
                for key in sailseek::CATEGORY_KEYS {
                    let label = t(&lang, &format!("sailseek.category_{key}"));
                    let selected = self.sailseek_ui.category == Some(*key);
                    if widgets::chip(ui, &theme, &label, selected).clicked() {
                        self.sailseek_ui.category = Some(*key);
                    }
                }
                ui.with_layout(egui::Layout::right_to_left(Align::Center), |ui| {
                    style::pill(ui, &theme, &t(&lang, "sailseek.local_only"));
                });
            });
        });
        ui.add_space(10.0);

        if run_search || submit {
            self.run_sailseek();
        }
        if submit {
            let query = self.sailseek_ui.query.trim().to_string();
            if !query.is_empty() {
                self.sailseek_ui.history = sailseek::push_search_history(&self.paths, &query);
            }
        }

        // History when the field is empty.
        if self.sailseek_ui.query.trim().is_empty() {
            if !self.sailseek_ui.history.is_empty() {
                style::card(&theme).show(ui, |ui| {
                    ui.horizontal(|ui| {
                        ui.label(RichText::new(t(&lang, "search.recent")).size(15.0).strong().color(text));
                        ui.with_layout(egui::Layout::right_to_left(Align::Center), |ui| {
                            if ui.add(widgets::secondary_button(&theme, &t(&lang, "search.clear_all"))).clicked() {
                                sailseek::clear_search_history(&self.paths);
                                self.sailseek_ui.history.clear();
                            }
                        });
                    });
                    ui.horizontal_wrapped(|ui| {
                        for entry in self.sailseek_ui.history.clone() {
                            if widgets::chip(ui, &theme, &entry, false).clicked() {
                                self.sailseek_ui.query = entry.clone();
                                self.run_sailseek();
                            }
                        }
                    });
                });
            } else {
                style::card(&theme).show(ui, |ui| {
                    hint(ui, &theme, &t(&lang, "sailseek.hint"));
                });
            }
            return;
        }

        let shown: Vec<SailseekResult> = self
            .sailseek_ui
            .results
            .iter()
            .filter(|r| self.sailseek_ui.category.map(|c| c == r.category).unwrap_or(true))
            .cloned()
            .collect();

        if shown.is_empty() {
            style::card(&theme).show(ui, |ui| {
                ui.label(
                    RichText::new(tw(
                        &lang,
                        "sailseek.no_results",
                        Some("No matches for \"{query}\""),
                        &[("query", self.sailseek_ui.query.trim().to_string())],
                    ))
                    .strong()
                    .color(text),
                );
                hint(ui, &theme, &t(&lang, "sailseek.local_only"));
            });
            return;
        }

        ui.label(
            RichText::new(tw(
                &lang,
                "sailseek.results",
                Some("{count} results"),
                &[("count", shown.len().to_string())],
            ))
            .size(12.0)
            .color(muted),
        );
        ui.add_space(4.0);

        {
            for result in &shown {
                let color = category_color(&theme, result.category);
                style::card(&theme).show(ui, |ui| {
                    ui.horizontal(|ui| {
                        ui.vertical(|ui| {
                            ui.horizontal(|ui| {
                                widgets::state_badge(ui, color, &t(&lang, &format!("sailseek.category_{}", result.category)));
                                ui.label(RichText::new(&result.title).size(15.0).strong().color(text));
                            });
                            if !result.subtitle.is_empty() {
                                ui.label(RichText::new(&result.subtitle).size(12.0).color(muted));
                            }
                            if !result.detail.is_empty() {
                                ui.label(RichText::new(&result.detail).size(11.5).color(muted));
                            }
                        });
                        ui.with_layout(egui::Layout::right_to_left(Align::Center), |ui| {
                            if ui.add(widgets::secondary_button(&theme, &t(&lang, "sailseek.open"))).clicked() {
                                match &result.target {
                                    SailseekTarget::Minerva { title, console, .. } => {
                                        self.minerva.query = title.clone();
                                        self.minerva.console = if console.is_empty() { None } else { Some(console.clone()) };
                                        self.minerva.page = 0;
                                        self.minerva.last_query_key.clear();
                                        navigate = Some(Page::Minerva);
                                    }
                                    SailseekTarget::Music { track_id } => {
                                        if let Some(track) = sailseek::find_track(&self.music, track_id).cloned() {
                                            let queue = pirachest_core::music::single_queue(&track);
                                            play = Some((track, queue, 0));
                                            navigate = Some(Page::Music);
                                        }
                                    }
                                    SailseekTarget::Continue { .. } => {
                                        navigate = Some(Page::Home);
                                    }
                                    SailseekTarget::Download { .. } => {
                                        navigate = Some(Page::Downloads);
                                    }
                                }
                            }
                        });
                    });
                });
                ui.add_space(4.0);
            }
        }

        if let Some((track, queue, index)) = play {
            self.play_track(track, queue, index);
        }
        if let Some(page) = navigate {
            self.navigate(page);
        }
    }

    pub(crate) fn run_sailseek(&mut self) {
        let query = self.sailseek_ui.query.trim().to_string();
        self.sailseek_ui.searched = true;
        if query.is_empty() {
            self.sailseek_ui.results.clear();
            self.sailseek_ui.last_query.clear();
            return;
        }
        let cats = SailseekCategories::from_settings(&self.store.settings);
        let continue_items = self.continue_store.items(None);
        let downloads = self.downloads.items();
        let index = LocalIndex {
            db: self.db.as_ref(),
            music: &self.music,
            continue_items,
            downloads,
        };
        let max = self.store.settings.sailseek_max_results.clamp(5, 100) as usize;
        self.sailseek_ui.results = index.search(&query, max, &cats);
        self.sailseek_ui.last_query = query;
    }
}
