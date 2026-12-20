//! Status pages for upstream sections whose backends are not part of the Rust rebuild.

use crate::style;
use crate::widgets::{self, hint};
use crate::{t, App, Page};
use eframe::egui::{self, RichText, Ui};

struct Info {
    title_key: &'static str,
    summary: &'static str,
    upstream: &'static str,
    toggle_key: &'static str,
}

fn info_for(page: Page) -> Info {
    match page {
        Page::PcGames => Info {
            title_key: "nav.pc_games",
            summary: "The PC Games page (FitGirl / GOG repacks, Steam metadata, installer automation) is not implemented in the Rust rebuild.",
            upstream: "Upstream searches repack providers, enriches entries through Steam, queues torrents or debrid downloads and runs installers. Those scrapers, the torrent engine, debrid clients and installers are not ported.",
            toggle_key: "settings.pc_games_title",
        },
        Page::Books => Info {
            title_key: "nav.books",
            summary: "The Books & Manga page (Anna's Archive, Library Genesis and MangaDex sources) is not implemented in the Rust rebuild.",
            upstream: "Upstream queries Anna's Archive / Library Genesis for books and MangaDex for manga, then downloads through the HTTP or torrent engine. Those providers and readers are not ported.",
            toggle_key: "settings.books_title",
        },
        Page::Tv => Info {
            title_key: "nav.tv",
            summary: "The TV / Movies / Anime section is not implemented in the Rust rebuild.",
            upstream: "Upstream resolves streams from addons, torrent indexers, Vyla/Node and debrid services and plays them through libmpv. None of those streaming backends are ported.",
            toggle_key: "settings.tv_title",
        },
        Page::YouTube => Info {
            title_key: "nav.youtube",
            summary: "The YouTube downloader is not implemented in the Rust rebuild.",
            upstream: "Upstream shells out to yt-dlp for search, metadata and downloads. yt-dlp integration is not ported.",
            toggle_key: "settings.youtube_title",
        },
        Page::Tbhb => Info {
            title_key: "nav.tbhb",
            summary: "The Black Hole Bay torrent search is not implemented in the Rust rebuild.",
            upstream: "Upstream queries the TBHB index and sends results to its built-in torrent engine. Both are outside the scope of this port.",
            toggle_key: "settings.tbhb_title",
        },
        _ => Info {
            title_key: "nav.home",
            summary: "This section is not implemented in the Rust rebuild.",
            upstream: "",
            toggle_key: "settings.home_title",
        },
    }
}

impl App {
    pub(crate) fn ui_placeholder(&mut self, ui: &mut Ui, page: Page) {
        let theme = self.theme.clone();
        let lang = self.lang.clone();
        let info = info_for(page);
        let text = style::fill(&theme, "primary_text");
        let muted = style::fill(&theme, "muted");

        style::heading(ui, &theme, &t(&lang, info.title_key), info.summary);

        style::card(&theme).show(ui, |ui| {
            ui.horizontal(|ui| {
                ui.label(RichText::new(t(&lang, info.toggle_key)).size(15.5).strong().color(text));
                ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                    widgets::state_badge(ui, style::fill(&theme, "state_error"), "Not ported");
                });
            });
            ui.add_space(2.0);
            hint(ui, &theme, info.upstream);
            ui.add_space(6.0);
            if ui
                .add(widgets::accent_button(&theme, &t(&lang, "nav.about")))
                .clicked()
            {
                self.navigate(Page::About);
            }
            ui.add_space(4.0);
            hint(
                ui,
                &theme,
                "You can hide this section from the sidebar in Settings → Content Sources, or use SailSeek to search the local ROM index, music library and downloads.",
            );
        });
        ui.add_space(10.0);

        style::card(&theme).show(ui, |ui| {
            style::section(ui, &theme, "What does work in this build");
            ui.add_space(4.0);
            for line in [
                "Minerva: sync the ROM archive index and search it; fetch .torrent files to the torrent cache.",
                "Downloads: HTTP(S) queue with pause/resume (Range requests), cancel, retry-by-readding, and persistence.",
                "Music: scan local folders, read tags, search/sort and play through rodio.",
                "SailSeek: federated local search over the index, music, Continue list and downloads.",
                "Settings, themes (20 built-in presets with the upstream palette engine), 5 languages, settings backup/restore.",
            ] {
                ui.horizontal_top(|ui| {
                    ui.label(RichText::new("•").color(style::c32(theme.rgba("accent"))));
                    ui.add(egui::Label::new(RichText::new(line).size(12.5).color(muted)).wrap());
                });
            }
        });
    }
}
