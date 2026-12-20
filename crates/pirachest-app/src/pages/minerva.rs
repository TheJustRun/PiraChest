//! Minerva page: the ROM index with filters, sorting, paging, index sync and
//! `.torrent` fetching into the HTTP download queue.

use crate::style;
use crate::widgets::{self, hint};
use crate::{t, tw, App};
use eframe::egui::{self, Align, RichText, Ui};
use pirachest_core::minerva::database::{RomQuery, RomRow, SortDir, SortField};
use pirachest_core::minerva::indexer::{sync_index, SyncOutcome};
use pirachest_core::minerva::Database;
use std::sync::mpsc::Receiver;
use std::time::Instant;

pub enum SyncEvent {
    Progress(usize),
    Done(Result<SyncOutcome, String>),
}

pub struct MinervaPage {
    pub query: String,
    pub console: Option<String>,
    pub source: Option<String>,
    pub variant: Option<String>,
    pub sort: SortField,
    pub dir: SortDir,
    pub page: usize,
    pub page_size: i64,
    pub consoles: Vec<String>,
    pub sources: Vec<String>,
    pub variants: Vec<String>,
    pub results: Vec<RomRow>,
    pub total: i64,
    pub last_query_key: String,
    pub selected: Option<RomRow>,
    pub syncing: Option<Receiver<SyncEvent>>,
    pub sync_progress: usize,
    pub sync_started: Option<Instant>,
    pub sync_message: Option<(bool, String)>,
}

impl Default for MinervaPage {
    fn default() -> Self {
        Self {
            query: String::new(),
            console: None,
            source: None,
            variant: None,
            sort: SortField::Title,
            dir: SortDir::Asc,
            page: 0,
            page_size: 50,
            consoles: Vec::new(),
            sources: Vec::new(),
            variants: Vec::new(),
            results: Vec::new(),
            total: 0,
            last_query_key: String::new(),
            selected: None,
            syncing: None,
            sync_progress: 0,
            sync_started: None,
            sync_message: None,
        }
    }
}

impl MinervaPage {
    pub fn to_query(&self) -> RomQuery {
        RomQuery {
            query: self.query.clone(),
            console: self.console.clone(),
            sources: self.source.iter().cloned().collect(),
            variant: self.variant.clone(),
            sort_field: self.sort,
            sort_dir: self.dir,
        }
    }

    fn key(&self) -> String {
        format!(
            "{}|{:?}|{:?}|{:?}|{:?}|{:?}|{}",
            self.query.trim(),
            self.console,
            self.source,
            self.variant,
            self.sort,
            self.dir,
            self.page
        )
    }
}

impl App {
    pub(crate) fn ui_minerva(&mut self, ui: &mut Ui) {
        let theme = self.theme.clone();
        let lang = self.lang.clone();
        let text = style::fill(&theme, "primary_text");
        let muted = style::fill(&theme, "muted");
        let accent = style::c32(theme.rgba("accent"));

        style::heading(
            ui,
            &theme,
            &t(&lang, "nav.minerva"),
            "ROM index ported from upstream Minerva: search the SQLite catalogue and fetch .torrent files. Downloading/extracting ROM archives needs a torrent engine, which this build does not include.",
        );

        // Sync bar.
        ui.horizontal_wrapped(|ui| {
            if ui
                .add(widgets::accent_button(&theme, &t(&lang, "home.sync_database")))
                .clicked()
            {
                self.start_sync(false);
            }
            if ui.add(widgets::secondary_button(&theme, "Force rebuild")).clicked() {
                self.start_sync(true);
            }
            if let Some(started) = self.minerva.sync_started {
                ui.add(egui::Spinner::new().size(14.0));
                ui.label(
                    RichText::new(format!(
                        "{} ({} · {}s)",
                        t(&lang, "home.syncing"),
                        self.minerva.sync_progress,
                        started.elapsed().as_secs()
                    ))
                    .size(12.0)
                    .color(accent),
                );
            }
            if let Some((ok, message)) = &self.minerva.sync_message {
                let color = if *ok { style::fill(&theme, "state_completed") } else { style::fill(&theme, "state_error") };
                ui.label(RichText::new(message).size(12.5).color(color));
            }
            if self.minerva.syncing.is_some() {
                ui.ctx().request_repaint_after(std::time::Duration::from_millis(300));
            }
        });
        ui.add_space(8.0);

        if self.db.is_none() {
            if let Some(err) = &self.db_error {
                style::card(&theme).show(ui, |ui| {
                    ui.label(RichText::new("Index unavailable").strong().color(style::fill(&theme, "state_error")));
                    hint(ui, &theme, err);
                });
                ui.add_space(8.0);
            }
        }

        // Filters.
        style::card(&theme).show(ui, |ui| {
            ui.horizontal_wrapped(|ui| {
                let response = ui.add(
                    egui::TextEdit::singleline(&mut self.minerva.query)
                        .hint_text(t(&lang, "home.search_placeholder"))
                        .desired_width(320.0)
                        .margin(egui::Margin::symmetric(8, 6)),
                );
                if response.changed() {
                    self.minerva.page = 0;
                }

                let console_text = self
                    .minerva
                    .console
                    .clone()
                    .unwrap_or_else(|| t(&lang, "home.all_consoles"));
                egui::ComboBox::from_id_salt("minerva_console")
                    .selected_text(console_text)
                    .width(230.0)
                    .show_ui(ui, |ui| {
                        if ui
                            .selectable_label(self.minerva.console.is_none(), t(&lang, "home.all_consoles"))
                            .clicked()
                        {
                            self.minerva.console = None;
                            self.minerva.variant = None;
                            self.minerva.page = 0;
                            self.refresh_minerva_options();
                        }
                        for console in self.minerva.consoles.clone() {
                            if ui
                                .selectable_label(self.minerva.console.as_deref() == Some(console.as_str()), &console)
                                .clicked()
                            {
                                self.minerva.console = Some(console);
                                self.minerva.variant = None;
                                self.minerva.page = 0;
                                self.refresh_minerva_options();
                            }
                        }
                    });

                let source_text = self
                    .minerva
                    .source
                    .clone()
                    .unwrap_or_else(|| t(&lang, "home.all_sources"));
                egui::ComboBox::from_id_salt("minerva_source")
                    .selected_text(source_text)
                    .width(150.0)
                    .show_ui(ui, |ui| {
                        if ui
                            .selectable_label(self.minerva.source.is_none(), t(&lang, "home.all_sources"))
                            .clicked()
                        {
                            self.minerva.source = None;
                            self.minerva.page = 0;
                        }
                        for source in self.minerva.sources.clone() {
                            if ui
                                .selectable_label(self.minerva.source.as_deref() == Some(source.as_str()), &source)
                                .clicked()
                            {
                                self.minerva.source = Some(source);
                                self.minerva.page = 0;
                            }
                        }
                    });

                let variant_text = self
                    .minerva
                    .variant
                    .clone()
                    .unwrap_or_else(|| t(&lang, "home.all_variants"));
                egui::ComboBox::from_id_salt("minerva_variant")
                    .selected_text(variant_text)
                    .width(150.0)
                    .show_ui(ui, |ui| {
                        if ui
                            .selectable_label(self.minerva.variant.is_none(), t(&lang, "home.all_variants"))
                            .clicked()
                        {
                            self.minerva.variant = None;
                            self.minerva.page = 0;
                        }
                        for variant in self.minerva.variants.clone() {
                            if ui
                                .selectable_label(self.minerva.variant.as_deref() == Some(variant.as_str()), &variant)
                                .clicked()
                            {
                                self.minerva.variant = Some(variant);
                                self.minerva.page = 0;
                            }
                        }
                    });

                let sort_text = match self.minerva.sort {
                    SortField::Title => t(&lang, "rom_table.col_title"),
                    SortField::Console => t(&lang, "rom_table.col_console"),
                    SortField::Source => t(&lang, "rom_table.col_source"),
                    SortField::Variant => "Variant".to_string(),
                };
                egui::ComboBox::from_id_salt("minerva_sort")
                    .selected_text(sort_text)
                    .width(120.0)
                    .show_ui(ui, |ui| {
                        for (value, label) in [
                            (SortField::Title, t(&lang, "rom_table.col_title")),
                            (SortField::Console, t(&lang, "rom_table.col_console")),
                            (SortField::Source, t(&lang, "rom_table.col_source")),
                            (SortField::Variant, "Variant".to_string()),
                        ] {
                            ui.selectable_value(&mut self.minerva.sort, value, label);
                        }
                    });
                let dir_label = match self.minerva.dir {
                    SortDir::Asc => "A-Z",
                    SortDir::Desc => "Z-A",
                };
                if ui.add(widgets::secondary_button(&theme, dir_label)).clicked() {
                    self.minerva.dir = match self.minerva.dir {
                        SortDir::Asc => SortDir::Desc,
                        SortDir::Desc => SortDir::Asc,
                    };
                }
                if ui
                    .add(widgets::secondary_button(&theme, &t(&lang, "home.reset_filters")))
                    .clicked()
                {
                    self.minerva.query.clear();
                    self.minerva.console = None;
                    self.minerva.source = None;
                    self.minerva.variant = None;
                    self.minerva.sort = SortField::Title;
                    self.minerva.dir = SortDir::Asc;
                    self.minerva.page = 0;
                    self.refresh_minerva_options();
                }
            });
        });
        ui.add_space(8.0);

        self.minerva_refresh();

        // Table header.
        ui.horizontal(|ui| {
            ui.label(
                RichText::new(format!("{} ROMs", self.minerva.total))
                    .size(12.0)
                    .color(muted),
            );
            ui.with_layout(egui::Layout::right_to_left(Align::Center), |ui| {
                let pages = ((self.minerva.total.max(1) + self.minerva.page_size - 1) / self.minerva.page_size) as usize;
                ui.label(
                    RichText::new(format!("Page {} / {}", self.minerva.page + 1, pages.max(1)))
                        .size(12.0)
                        .color(muted),
                );
            });
        });
        ui.add_space(2.0);

        let column_header = style::fill(&theme, "muted");
        ui.horizontal(|ui| {
            let flex = flex_width(ui);
            column(ui, 26.0, |ui| { ui.label(RichText::new("#").size(11.5).color(column_header)); });
            column(ui, flex, |ui| { ui.label(RichText::new(t(&lang, "rom_table.col_title")).size(11.5).color(column_header)); });
            column(ui, 210.0, |ui| { ui.label(RichText::new(t(&lang, "rom_table.col_console")).size(11.5).color(column_header)); });
            column(ui, 110.0, |ui| { ui.label(RichText::new(t(&lang, "rom_table.col_source")).size(11.5).color(column_header)); });
            column(ui, 130.0, |ui| { ui.label(RichText::new("Variant").size(11.5).color(column_header)); });
            column(ui, 170.0, |ui| { ui.label(RichText::new("").size(11.5).color(column_header)); });
        });
        ui.separator();

        let mut fetch: Option<RomRow> = None;
        let reserved = if self.minerva.selected.is_some() { 330.0 } else { 190.0 };
        let list_height = (ui.available_height() - reserved).max(160.0);
        egui::ScrollArea::vertical()
            .id_salt("minerva_rows")
            .max_height(list_height)
            .auto_shrink([false, false])
            .show(ui, |ui| {
            for (index, row) in self.minerva.results.iter().enumerate() {
                let selected = self.minerva.selected.as_ref().map(|r| r.id == row.id).unwrap_or(false);
                let row_bg = if selected {
                    style::fill(&theme, "nav_selected_bg")
                } else {
                    eframe::egui::Color32::TRANSPARENT
                };
                egui::Frame::new()
                    .fill(row_bg)
                    .inner_margin(egui::Margin::symmetric(4, 5))
                    .corner_radius(6)
                    .show(ui, |ui| {
                        ui.horizontal(|ui| {
                            let flex = flex_width(ui);
                            column(ui, 26.0, |ui| {
                                ui.label(RichText::new((index + 1).to_string()).size(11.5).color(muted));
                            });
                            column(ui, flex, |ui| {
                                let title = ui.add(
                                    egui::Label::new(RichText::new(&row.title).size(13.0).color(text))
                                        .truncate()
                                        .sense(egui::Sense::click()),
                                );
                                if title.clicked() {
                                    self.minerva.selected = Some(row.clone());
                                }
                            });
                            column(ui, 210.0, |ui| {
                                ui.add(egui::Label::new(RichText::new(&row.console).size(12.0).color(muted)).truncate());
                            });
                            column(ui, 110.0, |ui| {
                                ui.add(egui::Label::new(RichText::new(&row.source).size(12.0).color(muted)).truncate());
                            });
                            column(ui, 130.0, |ui| {
                                ui.add(egui::Label::new(RichText::new(&row.variant).size(12.0).color(muted)).truncate());
                            });
                            column(ui, 170.0, |ui| {
                                ui.horizontal(|ui| {
                                    let enabled = row.torrent_file.is_some();
                                    let button = if enabled {
                                        widgets::accent_button(&theme, &t(&lang, "home.download"))
                                    } else {
                                        widgets::secondary_button(&theme, &t(&lang, "home.download"))
                                    };
                                    if ui.add_enabled(enabled, button).clicked() {
                                        fetch = Some(row.clone());
                                    }
                                    if ui
                                        .add(widgets::secondary_button(&theme, "Details"))
                                        .clicked()
                                    {
                                        self.minerva.selected = Some(row.clone());
                                    }
                                });
                            });
                        });
                    });
            }
            if self.minerva.results.is_empty() {
                ui.add_space(20.0);
                ui.vertical_centered(|ui| {
                    hint(ui, &theme, &t(&lang, "home.no_roms_found"));
                });
            }
        });

        // Selected ROM details.
        if let Some(row) = self.minerva.selected.clone() {
            ui.add_space(8.0);
            style::card(&theme).show(ui, |ui| {
                ui.horizontal(|ui| {
                    ui.label(RichText::new(&row.title).size(16.0).strong().color(text));
                    ui.with_layout(egui::Layout::right_to_left(Align::Center), |ui| {
                        if ui.add(widgets::secondary_button(&theme, "Close")).clicked() {
                            self.minerva.selected = None;
                        }
                        if ui
                            .add(widgets::secondary_button(&theme, &t(&lang, "home.copy_title")))
                            .clicked()
                        {
                            ui.ctx().copy_text(row.title.clone());
                        }
                    });
                });
                ui.horizontal_wrapped(|ui| {
                    meta(ui, &theme, &t(&lang, "rom_table.col_console"), &row.console);
                    meta(ui, &theme, &t(&lang, "rom_table.col_source"), &row.source);
                    meta(ui, &theme, "Variant", &row.variant);
                    meta(ui, &theme, "File id", &row.file_id.map(|v| v.to_string()).unwrap_or_else(|| "—".into()));
                });
                ui.horizontal_wrapped(|ui| {
                    match &row.torrent_file {
                        Some(file) => {
                            if ui
                                .add(widgets::accent_button(&theme, &t(&lang, "home.download_rom")))
                                .clicked()
                            {
                                fetch = Some(row.clone());
                            }
                            ui.label(RichText::new(file).size(11.5).color(muted));
                        }
                        None => {
                            hint(ui, &theme, &t(&lang, "download.no_torrent_content"));
                        }
                    }
                });
            });
        }

        // Paging footer.
        ui.add_space(8.0);
        let pages = ((self.minerva.total.max(1) + self.minerva.page_size - 1) / self.minerva.page_size) as usize;
        ui.horizontal(|ui| {
            if ui
                .add_enabled(self.minerva.page > 0, widgets::secondary_button(&theme, &t(&lang, "home.first_page")))
                .clicked()
            {
                self.minerva.page = 0;
            }
            if ui
                .add_enabled(self.minerva.page > 0, widgets::secondary_button(&theme, &t(&lang, "home.prev_page")))
                .clicked()
            {
                self.minerva.page = self.minerva.page.saturating_sub(1);
            }
            ui.label(
                RichText::new(tw(
                    &lang,
                    "home.page_label",
                    Some("Page {page}"),
                    &[("page", (self.minerva.page + 1).to_string())],
                ))
                .size(12.0)
                .color(muted),
            );
            if ui
                .add_enabled(
                    self.minerva.page + 1 < pages.max(1),
                    widgets::secondary_button(&theme, &t(&lang, "home.next_page")),
                )
                .clicked()
            {
                self.minerva.page += 1;
            }
            if ui
                .add_enabled(
                    self.minerva.page + 1 < pages.max(1),
                    widgets::secondary_button(&theme, &t(&lang, "home.last_page")),
                )
                .clicked()
            {
                self.minerva.page = pages.saturating_sub(1);
            }
        });

        if let Some(row) = fetch {
            match &row.torrent_file {
                Some(file) => {
                    self.downloads.add_minerva_torrent(file, &row.title, row.file_id);
                    let msg = pirachest_core::i18n::tr_with(
                        &self.lang,
                        "download.added_to_queue_single",
                        Some("{title} was added to the download queue."),
                        &[("title", row.title.clone())],
                    );
                    self.toast_ok(msg);
                }
                None => {
                    let msg = pirachest_core::i18n::tr_or(
                        &self.lang,
                        "download.no_torrent_content",
                        "This ROM doesn't have a torrent file available.",
                    );
                    self.toast_err(msg);
                }
            }
        }
    }

    /// Re-run the current query when its parameters changed.
    pub(crate) fn minerva_refresh(&mut self) {
        let key = self.minerva.key();
        if key == self.minerva.last_query_key {
            return;
        }
        self.minerva.last_query_key = key;
        let Some(db) = self.db.as_ref() else {
            self.minerva.results.clear();
            self.minerva.total = 0;
            return;
        };
        let query = self.minerva.to_query();
        let total = db.count_roms(&query);
        let pages = ((total.max(1) + self.minerva.page_size - 1) / self.minerva.page_size) as usize;
        if self.minerva.page >= pages {
            self.minerva.page = pages.saturating_sub(1);
        }
        let query = self.minerva.to_query();
        self.minerva.results = db.search_roms(
            &query,
            self.minerva.page as i64 * self.minerva.page_size,
            self.minerva.page_size,
        );
        self.minerva.total = total;
    }

    /// Reload console/source/variant lists after opening or rebuilding the index.
    pub(crate) fn refresh_minerva_options(&mut self) {
        if let Some(db) = self.db.as_ref() {
            self.minerva.consoles = db.get_all_consoles(None);
            self.minerva.sources = db.get_all_sources();
            if let Some(console) = self.minerva.console.clone() {
                if !self.minerva.consoles.contains(&console) {
                    self.minerva.console = None;
                }
            }
            self.minerva.variants = self
                .minerva
                .console
                .as_deref()
                .map(|console| db.get_variants_for_console(console))
                .unwrap_or_default();
            if let Some(variant) = self.minerva.variant.clone() {
                if !self.minerva.variants.contains(&variant) {
                    self.minerva.variant = None;
                }
            }
        } else {
            self.minerva.consoles.clear();
            self.minerva.sources.clear();
            self.minerva.variants.clear();
        }
    }

    pub(crate) fn reopen_db(&mut self) {
        let path = self.paths.db_path();
        match Database::open(&path) {
            Ok(db) => {
                self.db = Some(db);
                self.db_error = None;
            }
            Err(err) => {
                self.db = None;
                self.db_error = Some(err.to_string());
            }
        }
        self.refresh_minerva_options();
    }

    /// Start the Minerva index sync on a background thread.
    pub(crate) fn start_sync(&mut self, force: bool) {
        if self.minerva.syncing.is_some() {
            return;
        }
        let paths = self.paths.clone();
        let (tx, rx) = std::sync::mpsc::channel::<SyncEvent>();
        self.minerva.syncing = Some(rx);
        self.minerva.sync_progress = 0;
        self.minerva.sync_message = None;
        self.minerva.sync_started = Some(Instant::now());
        self.db = None;
        std::thread::spawn(move || {
            let result = (|| -> Result<SyncOutcome, String> {
                let mut db = Database::open(&paths.db_path()).map_err(|e| e.to_string())?;
                let progress_tx = tx.clone();
                let mut progress = move |n: usize| {
                    let _ = progress_tx.send(SyncEvent::Progress(n));
                };
                sync_index(&mut db, force, Some(&mut progress)).map_err(|e| e.to_string())
            })();
            let _ = tx.send(SyncEvent::Done(result));
        });
    }

    /// Drain background sync events. Called once per frame.
    pub(crate) fn poll_sync(&mut self) {
        if self.minerva.syncing.is_none() {
            return;
        }
        let mut events = Vec::new();
        if let Some(rx) = self.minerva.syncing.as_ref() {
            while let Ok(event) = rx.try_recv() {
                events.push(event);
            }
        }
        let mut finished = false;
        for event in events {
            match event {
                SyncEvent::Progress(n) => self.minerva.sync_progress = n,
                SyncEvent::Done(result) => {
                    finished = true;
                    match result {
                        Ok(SyncOutcome::Unchanged { total, .. }) => {
                            self.minerva.sync_message =
                                Some((true, format!("Index is up to date ({total} ROMs).")));
                        }
                        Ok(SyncOutcome::Synced { total, members, skipped, .. }) => {
                            let message = pirachest_core::i18n::tr_with(
                                &self.lang,
                                "home.sync_done",
                                Some("Indexed {count} ROMs"),
                                &[("count", total.to_string())],
                            );
                            self.minerva.sync_message =
                                Some((true, format!("{message} ({members} tables, {skipped} skipped).")));
                        }
                        Err(err) => {
                            let message = pirachest_core::i18n::tr_or(
                                &self.lang,
                                "home.sync_failed",
                                "Sync failed — check your connection and try again",
                            );
                            self.minerva.sync_message = Some((false, format!("{message}: {err}")));
                        }
                    }
                }
            }
        }
        if finished {
            self.minerva.syncing = None;
            self.minerva.sync_started = None;
            self.reopen_db();
            self.minerva.last_query_key.clear();
            self.minerva_refresh();
        }
    }
}

/// Space left for the flexible title column after the fixed columns and spacing.
fn flex_width(ui: &Ui) -> f32 {
    (ui.available_width() - 26.0 - 210.0 - 110.0 - 130.0 - 170.0 - 60.0).max(140.0)
}

/// Fixed-width column helper.
fn column(ui: &mut Ui, width: f32, add: impl FnOnce(&mut Ui)) {
    let width = if width <= 0.0 { ui.available_width() } else { width };
    ui.allocate_ui_with_layout(
        egui::vec2(width, 24.0),
        egui::Layout::left_to_right(egui::Align::Center),
        |ui| {
            ui.set_max_width(width);
            ui.set_min_width(width);
            add(ui);
        },
    );
}

fn meta(ui: &mut Ui, theme: &pirachest_core::theme::ResolvedTheme, label: &str, value: &str) {
    let muted = style::fill(theme, "muted");
    let text = style::fill(theme, "primary_text");
    ui.label(RichText::new(format!("{label}:")).size(11.5).color(muted));
    ui.label(RichText::new(value).size(12.0).color(text));
    ui.add_space(8.0);
}
