use crate::style;
use crate::widgets::{self, fmt_duration, hint};
use crate::{t, tw, App};
use eframe::egui::{self, Align, RichText, Ui};
use pirachest_core::music::{PlaybackState, Track, TrackSort};

#[derive(Default)]
pub struct MusicPage {
    pub search: String,
    pub sort: TrackSort,
}

#[derive(Clone)]
enum Action {
    Play(Track, Vec<Track>, usize),
    Remove(String),
    AddFolder,
    AddFiles,
    TogglePause,
    Next,
    Previous,
    Stop,
}

impl App {
    pub(crate) fn ui_music(&mut self, ui: &mut Ui) {
        let theme = self.theme.clone();
        let lang = self.lang.clone();
        let text = style::fill(&theme, "primary_text");
        let muted = style::fill(&theme, "muted");

        style::heading(
            ui,
            &theme,
            &t(&lang, "nav.music_title"),
            "Local files only: scan a folder or add files. Streaming, lyrics and playlists are not ported.",
        );

        let mut action: Option<Action> = None;

        // Now playing / transport.
        style::card(&theme).show(ui, |ui| {
            ui.horizontal(|ui| {
                ui.label(RichText::new(t(&lang, "music.now_playing")).size(13.0).color(muted));
                ui.with_layout(egui::Layout::right_to_left(Align::Center), |ui| {
                    let state = match self.player.state {
                        PlaybackState::Playing => t(&lang, "music.pause"),
                        _ => t(&lang, "music.play"),
                    };
                    if ui.add(widgets::accent_button(&theme, &state)).clicked() {
                        action = Some(Action::TogglePause);
                    }
                    if ui.add(widgets::secondary_button(&theme, &t(&lang, "music.next"))).clicked() {
                        action = Some(Action::Next);
                    }
                    if ui.add(widgets::secondary_button(&theme, &t(&lang, "music.previous"))).clicked() {
                        action = Some(Action::Previous);
                    }
                    if ui.add(widgets::secondary_button(&theme, "Stop")).clicked() {
                        action = Some(Action::Stop);
                    }
                });
            });
            match &self.player.current {
                Some(track) => {
                    ui.label(RichText::new(&track.title).size(20.0).strong().color(text));
                    ui.label(
                        RichText::new(format!("{} — {}", track.display_artist(), track.display_album()))
                            .size(12.5)
                            .color(muted),
                    );
                }
                None => {
                    hint(ui, &theme, "Nothing is playing.");
                }
            }
            ui.horizontal(|ui| {
                ui.label(RichText::new(t(&lang, "music.volume")).size(12.0).color(muted));
                let mut volume = self.player.volume;
                if ui
                    .add(egui::Slider::new(&mut volume, 0.0..=1.0).show_value(false).trailing_fill(true))
                    .changed()
                {
                    self.player.set_volume(volume);
                }
            });
            if let Some(err) = &self.player.last_error {
                ui.label(
                    RichText::new(err)
                        .size(12.0)
                        .color(style::fill(&theme, "state_error")),
                );
            }
        });
        ui.add_space(10.0);

        // Library toolbar.
        style::card(&theme).show(ui, |ui| {
            ui.horizontal_wrapped(|ui| {
                if ui.add(widgets::accent_button(&theme, &t(&lang, "music.add_folder"))).clicked() {
                    action = Some(Action::AddFolder);
                }
                if ui.add(widgets::secondary_button(&theme, &t(&lang, "music.add_files"))).clicked() {
                    action = Some(Action::AddFiles);
                }
                ui.separator();
                ui.add(
                    egui::TextEdit::singleline(&mut self.music_ui.search)
                        .hint_text(t(&lang, "music.search_placeholder"))
                        .desired_width(260.0)
                        .margin(egui::Margin::symmetric(8, 6)),
                );
                let sort_label = match self.music_ui.sort {
                    TrackSort::Title => "Title",
                    TrackSort::Artist => "Artist",
                    TrackSort::Album => "Album",
                    TrackSort::Duration => "Duration",
                    TrackSort::Added => "Added",
                };
                egui::ComboBox::from_id_salt("music_sort")
                    .selected_text(sort_label)
                    .width(130.0)
                    .show_ui(ui, |ui| {
                        for (value, label) in [
                            (TrackSort::Title, "Title"),
                            (TrackSort::Artist, "Artist"),
                            (TrackSort::Album, "Album"),
                            (TrackSort::Duration, "Duration"),
                            (TrackSort::Added, "Added"),
                        ] {
                            ui.selectable_value(&mut self.music_ui.sort, value, label);
                        }
                    });
                ui.with_layout(egui::Layout::right_to_left(Align::Center), |ui| {
                    ui.label(
                        RichText::new(format!(
                            "{} · {}",
                            tw(
                                &lang,
                                "home.dashboard_song_count",
                                Some("{count} songs"),
                                &[("count", self.music.tracks.len().to_string())]
                            ),
                            fmt_duration(self.music.total_duration_secs())
                        ))
                        .size(12.0)
                        .color(muted),
                    );
                });
            });
        });
        ui.add_space(10.0);

        let query = self.music_ui.search.trim().to_lowercase();
        let mut tracks: Vec<Track> = self
            .music
            .sorted(self.music_ui.sort)
            .into_iter()
            .filter(|track| {
                query.is_empty()
                    || track.title.to_lowercase().contains(&query)
                    || track.artist.to_lowercase().contains(&query)
                    || track.album.to_lowercase().contains(&query)
            })
            .cloned()
            .collect();
        if self.music_ui.sort != TrackSort::Added {
            // Ascending A-Z for text sorts; "Added" is reversed so newest is first.
        } else {
            tracks.reverse();
        }

        if tracks.is_empty() {
            style::card(&theme).show(ui, |ui| {
                ui.label(
                    RichText::new(t(&lang, "music.local_empty_title"))
                        .size(17.0)
                        .strong()
                        .color(text),
                );
                hint(ui, &theme, &t(&lang, "music.local_empty_hint"));
            });
            if let Some(action) = action {
                self.apply_music_action(action);
            }
            return;
        }

        egui::ScrollArea::vertical().id_salt("music_tracks").auto_shrink([false, false]).show(ui, |ui| {
            let queue: Vec<Track> = tracks.clone();
            for (index, track) in tracks.iter().enumerate() {
                style::card(&theme).show(ui, |ui| {
                    ui.horizontal(|ui| {
                        ui.vertical(|ui| {
                            ui.label(RichText::new(&track.title).strong().color(text));
                            ui.label(
                                RichText::new(format!("{} · {}", track.display_artist(), track.display_album()))
                                    .size(12.0)
                                    .color(muted),
                            );
                        });
                        ui.with_layout(egui::Layout::right_to_left(Align::Center), |ui| {
                            if ui.add(widgets::secondary_button(&theme, &t(&lang, "music.remove"))).clicked() {
                                action = Some(Action::Remove(track.id.clone()));
                            }
                            let playing = self
                                .player
                                .current
                                .as_ref()
                                .map(|c| c.id == track.id)
                                .unwrap_or(false);
                            let label = if playing {
                                t(&lang, "music.pause")
                            } else {
                                t(&lang, "music.play")
                            };
                            let button = if playing {
                                widgets::accent_button(&theme, &label)
                            } else {
                                widgets::secondary_button(&theme, &label)
                            };
                            if ui.add(button).clicked() {
                                action = Some(Action::Play(track.clone(), queue.clone(), index));
                            }
                            ui.label(
                                RichText::new(fmt_duration(track.duration_secs))
                                    .size(12.0)
                                    .color(muted),
                            );
                        });
                    });
                });
                ui.add_space(4.0);
            }
        });

        if let Some(action) = action {
            self.apply_music_action(action);
        }
    }

    fn apply_music_action(&mut self, action: Action) {
        match action {
            Action::Play(track, queue, index) => {
                if self.player.play_track(track, queue, index) {
                    self.toast_info("Playing");
                }
            }
            Action::Remove(id) => {
                if self.music.remove(&id) {
                    let _ = self.music.save();
                }
            }
            Action::AddFolder => {
                if let Some(dir) = rfd::FileDialog::new().pick_folder() {
                    let summary = self.music.scan_dir(&dir);
                    let _ = self.music.save();
                    if summary.added > 0 {
                        let msg = pirachest_core::i18n::tr_with(
                            &self.lang,
                            "music.local_added",
                            Some("Added {n} tracks"),
                            &[("n", summary.added.to_string())],
                        );
                        self.toast_ok(msg);
                    } else {
                        let msg = pirachest_core::i18n::tr_or(
                            &self.lang,
                            "music.local_none",
                            "No playable audio found.",
                        );
                        self.toast_info(msg);
                    }
                }
            }
            Action::AddFiles => {
                let files = rfd::FileDialog::new()
                    .add_filter("Audio", &["mp3", "flac", "m4a", "ogg", "opus", "wav", "aac", "wma", "aiff", "ape", "alac"])
                    .pick_files();
                if let Some(files) = files {
                    let added = self.music.add_files(&files);
                    let _ = self.music.save();
                    if added > 0 {
                        let msg = pirachest_core::i18n::tr_with(
                            &self.lang,
                            "music.local_added",
                            Some("Added {n} tracks"),
                            &[("n", added.to_string())],
                        );
                        self.toast_ok(msg);
                    } else {
                        let msg = pirachest_core::i18n::tr_or(
                            &self.lang,
                            "music.local_none",
                            "No playable audio found.",
                        );
                        self.toast_info(msg);
                    }
                }
            }
            Action::TogglePause => {
                if self.player.state == PlaybackState::Stopped {
                    if let Some(track) = self.music.sorted(TrackSort::Title).first().cloned().cloned() {
                        let queue = pirachest_core::music::single_queue(&track);
                        self.player.play_track(track, queue, 0);
                    }
                } else {
                    self.player.toggle_pause();
                }
            }
            Action::Next => {
                self.player.next();
            }
            Action::Previous => {
                self.player.previous();
            }
            Action::Stop => {
                self.player.stop();
            }
        }
    }
}
