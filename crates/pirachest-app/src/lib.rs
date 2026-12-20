//! PiraChest desktop application (egui/eframe).
//!
//! A Rust rebuild of the PiraChest v1.1.3-stable-chads desktop shell. The pages are
//! thin egui layers over `pirachest-core`; anything upstream has that is not ported is
//! shown as such instead of being faked.

pub mod pages;
pub mod style;
pub mod widgets;

use eframe::egui;
use pirachest_core::config::Paths;
use pirachest_core::continue_store::ContinueStore;
use pirachest_core::downloads::DownloadManager;
use pirachest_core::minerva::Database;
use pirachest_core::music::{MusicLibrary, Player, Track};
use pirachest_core::sailseek;
use pirachest_core::settings::SettingsStore;
use pirachest_core::theme::{self, ResolvedTheme, ThemePreset};
use pages::downloads::DownloadsPage;
use pages::minerva::MinervaPage;
use pages::music::MusicPage;
use pages::sailseek::SailseekPage;
use pages::settings::SettingsPage;
use std::sync::Arc;
use std::time::{Duration, Instant};

/// i18n lookup that falls back to the key itself, like upstream `tr(key)`.
pub(crate) fn t(lang: &str, key: &str) -> String {
    pirachest_core::i18n::tr(lang, key)
}

/// i18n lookup with an English default used when a key is missing from the language files.
pub(crate) fn t_or(lang: &str, key: &str, default: &str) -> String {
    pirachest_core::i18n::tr_or(lang, key, default)
}

/// Formatting i18n lookup (`tr(key, **kwargs)`).
pub(crate) fn tw(lang: &str, key: &str, default: Option<&str>, kwargs: &[(&str, String)]) -> String {
    pirachest_core::i18n::tr_with(lang, key, default, kwargs)
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Page {
    Home,
    Sailseek,
    Minerva,
    Music,
    PcGames,
    Books,
    Tv,
    YouTube,
    Tbhb,
    Downloads,
    Settings,
    About,
}

impl Page {
    pub fn key(&self) -> &'static str {
        match self {
            Page::Home => "home",
            Page::Sailseek => "sailseek",
            Page::Minerva => "minerva",
            Page::Music => "music",
            Page::PcGames => "pc_games",
            Page::Books => "books",
            Page::Tv => "tv",
            Page::YouTube => "youtube",
            Page::Tbhb => "tbhb",
            Page::Downloads => "downloads",
            Page::Settings => "settings",
            Page::About => "about",
        }
    }

    pub fn from_key(key: &str) -> Page {
        match key.trim().to_ascii_lowercase().as_str() {
            "sailseek" => Page::Sailseek,
            "minerva" => Page::Minerva,
            "music" => Page::Music,
            "pc_games" | "pcgames" | "pc-games" => Page::PcGames,
            "books" => Page::Books,
            "tv" | "anime" => Page::Tv,
            "youtube" | "yt" => Page::YouTube,
            "tbhb" => Page::Tbhb,
            "downloads" => Page::Downloads,
            "settings" => Page::Settings,
            "about" => Page::About,
            _ => Page::Home,
        }
    }

    pub fn label(&self, lang: &str) -> String {
        t(lang, &format!("nav.{}", self.key()))
    }

    /// Source key for pages that only exist when their source toggle is enabled.
    fn source_key(&self) -> Option<&'static str> {
        match self {
            Page::Minerva => Some("minerva"),
            Page::Music => Some("music"),
            Page::PcGames => Some("pc_games"),
            Page::Books => Some("books"),
            Page::Tv => Some("tv"),
            Page::YouTube => Some("youtube"),
            Page::Tbhb => Some("tbhb"),
            _ => None,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum ToastKind {
    Ok,
    Err,
    Info,
}

pub(crate) struct Toast {
    pub text: String,
    pub kind: ToastKind,
    pub at: Instant,
}

pub struct App {
    pub(crate) store: SettingsStore,
    pub(crate) paths: Paths,
    pub(crate) presets: Vec<ThemePreset>,
    pub(crate) theme: ResolvedTheme,
    pub(crate) theme_key: String,
    pub(crate) lang: String,
    pub(crate) page: Page,
    pub(crate) nav_history: Vec<Page>,
    pub(crate) db: Option<Database>,
    pub(crate) db_error: Option<String>,
    pub(crate) downloads: DownloadManager,
    pub(crate) music: MusicLibrary,
    pub(crate) player: Player,
    pub(crate) continue_store: ContinueStore,
    pub(crate) banner: Option<egui::TextureHandle>,
    pub(crate) sailseek_ui: SailseekPage,
    pub(crate) minerva: MinervaPage,
    pub(crate) music_ui: MusicPage,
    pub(crate) downloads_ui: DownloadsPage,
    pub(crate) settings_ui: SettingsPage,
    pub(crate) toast: Option<Toast>,
    pub(crate) settings_dirty: bool,
    pub(crate) last_change: Instant,
    pub(crate) applied_ui_scale: i64,
}

impl App {
    pub fn new(cc: &eframe::CreationContext<'_>) -> Self {
        Self::new_with_ctx(&cc.egui_ctx)
    }

    /// Build the application for an existing egui context (also used by headless UI tests).
    pub fn new_with_ctx(ctx: &egui::Context) -> Self {
        install_fonts(ctx);
        let store = SettingsStore::load();
        let paths = store.paths.clone();
        paths.ensure_dirs();
        let lang = pirachest_core::i18n::resolve_language(&store.settings.language);
        let presets = theme::builtin_presets();
        let settings = &store.settings;

        let downloads = DownloadManager::new(&paths, settings.max_active_downloads.clamp(1, 64) as usize);
        let music = MusicLibrary::load(&paths);
        let continue_store = ContinueStore::for_paths(&paths);
        let mut sailseek_ui = SailseekPage::default();
        sailseek_ui.history = sailseek::load_search_history(&paths);

        let placeholder_theme = ResolvedTheme::compute(&presets, None, true, None);
        let ui_scale = store.settings.ui_scale;
        let mut app = App {
            banner: load_banner(ctx),
            settings_ui: SettingsPage::new(&store.settings),
            store,
            paths,
            presets,
            theme: placeholder_theme,
            theme_key: String::new(),
            lang,
            page: Page::Home,
            nav_history: Vec::new(),
            db: None,
            db_error: None,
            downloads,
            music,
            player: Player::new(),
            continue_store,
            sailseek_ui,
            minerva: MinervaPage::default(),
            music_ui: MusicPage::default(),
            downloads_ui: DownloadsPage::default(),
            toast: None,
            settings_dirty: false,
            last_change: Instant::now(),
            applied_ui_scale: ui_scale,
        };
        ctx.set_zoom_factor(app.applied_ui_scale as f32 / 100.0);
        app.refresh_theme(ctx);

        // Initial page from settings (falling back to Home when its source is disabled).
        let start = Page::from_key(&app.store.settings.start_page);
        let start_allowed = match start.source_key() {
            Some(key) => app.store.settings.enabled_source(key),
            None => start != Page::Sailseek || app.store.settings.sailseek_enabled,
        };
        app.page = if start_allowed { start } else { Page::Home };
        app.reopen_db();
        app
    }

    /// Mark settings as modified; they are flushed to disk shortly after the last change.
    pub(crate) fn settings_changed(&mut self) {
        self.settings_dirty = true;
        self.last_change = Instant::now();
    }

    pub(crate) fn toast_ok(&mut self, text: impl Into<String>) {
        self.toast = Some(Toast { text: text.into(), kind: ToastKind::Ok, at: Instant::now() });
    }

    pub(crate) fn toast_err(&mut self, text: impl Into<String>) {
        self.toast = Some(Toast { text: text.into(), kind: ToastKind::Err, at: Instant::now() });
    }

    pub(crate) fn toast_info(&mut self, text: impl Into<String>) {
        self.toast = Some(Toast { text: text.into(), kind: ToastKind::Info, at: Instant::now() });
    }

    pub(crate) fn navigate(&mut self, page: Page) {
        if self.page == page {
            return;
        }
        self.nav_history.push(self.page);
        if self.nav_history.len() > 64 {
            self.nav_history.remove(0);
        }
        self.page = page;
        self.store.settings.last_page = page.key().to_string();
        let _ = self.store.save();
        self.settings_dirty = false;
    }

    /// Play a track and refresh the UI; failures are surfaced via the player's `last_error`.
    pub(crate) fn play_track(&mut self, track: Track, queue: Vec<Track>, index: usize) {
        let title = track.title.clone();
        if self.player.play_track(track, queue, index) {
            self.toast_info(format!("Playing: {title}"));
        } else if let Some(err) = &self.player.last_error {
            let err = err.clone();
            self.toast_err(err);
        }
    }

    /// Recompute the resolved palette from settings and apply it to egui.
    pub(crate) fn refresh_theme(&mut self, ctx: &egui::Context) {
        let system_dark = ctx.theme() == egui::Theme::Dark;
        let dark = theme::auto_dark_from_mode(&self.store.settings.theme_mode, system_dark);
        let preset = self.store.settings.theme_preset.clone();
        let accent = self.store.settings.accent_color.clone();
        self.theme = ResolvedTheme::compute(&self.presets, preset.as_deref(), dark, Some(&accent));
        self.theme_key = theme_key(&self.store.settings.theme_mode, &preset, &accent, system_dark);
        style::apply(ctx, &self.theme);
    }

    fn sidebar(&mut self, root: &mut egui::Ui) {
        let theme = self.theme.clone();
        let lang = self.lang.clone();
        let text = style::fill(&theme, "primary_text");
        let muted = style::fill(&theme, "muted");
        let active = self.downloads.stats().active;

        egui::Panel::left("pirachest_nav")
            .resizable(false)
            .exact_size(216.0)
            .frame(
                egui::Frame::new()
                    .fill(style::fill(&theme, "nav_bg"))
                    .inner_margin(egui::Margin::symmetric(10, 14)),
            )
            .show(root, |ui| {
                // Brand.
                ui.horizontal(|ui| {
                    ui.label(
                        egui::RichText::new("PiraChest")
                            .size(20.0)
                            .strong()
                            .color(style::c32(theme.rgba("accent"))),
                    );
                });
                ui.label(
                    egui::RichText::new(pirachest_core::version::version_label())
                        .size(11.0)
                        .color(muted),
                );
                ui.add_space(12.0);

                let mut go: Option<Page> = None;
                let mut open_data = false;

                // Top: Home, SailSeek, then enabled sources in the user's nav order.
                if widgets::nav_item(ui, &theme, &t(&lang, "nav.home"), self.page == Page::Home, None).clicked() {
                    go = Some(Page::Home);
                }
                if self.store.settings.sailseek_enabled
                    && widgets::nav_item(ui, &theme, &t(&lang, "nav.sailseek"), self.page == Page::Sailseek, None).clicked()
                {
                    go = Some(Page::Sailseek);
                }
                for key in self.store.settings.nav_order() {
                    if !self.store.settings.enabled_source(&key) {
                        continue;
                    }
                    let page = Page::from_key(&key);
                    if page == Page::Home {
                        continue;
                    }
                    let label = t(&lang, &format!("nav.{key}"));
                    if widgets::nav_item(ui, &theme, &label, self.page == page, None).clicked() {
                        go = Some(page);
                    }
                }

                // Bottom: Downloads, Data Folder, Settings, About.
                ui.with_layout(egui::Layout::bottom_up(egui::Align::LEFT), |ui| {
                    if widgets::nav_item(ui, &theme, &t(&lang, "nav.about"), self.page == Page::About, None).clicked() {
                        go = Some(Page::About);
                    }
                    if widgets::nav_item(ui, &theme, &t(&lang, "nav.settings"), self.page == Page::Settings, None).clicked() {
                        go = Some(Page::Settings);
                    }
                    if widgets::nav_item(ui, &theme, &t(&lang, "nav.open_data_folder"), false, None).clicked() {
                        open_data = true;
                    }
                    if widgets::nav_item(
                        ui,
                        &theme,
                        &t(&lang, "nav.downloads"),
                        self.page == Page::Downloads,
                        if active > 0 { Some(active) } else { None },
                    )
                    .clicked()
                    {
                        go = Some(Page::Downloads);
                    }
                    ui.add_space(6.0);
                    let stats = self.downloads.stats();
                    ui.label(
                        egui::RichText::new(format!(
                            "{}: {} Â· {}",
                            t(&lang, "download.stats_active"),
                            stats.active,
                            widgets::human_speed(stats.total_speed_bps)
                        ))
                        .size(10.5)
                        .color(muted),
                    );
                    let _ = text;
                });

                if open_data {
                    widgets::open_folder(&self.paths.app_data_dir);
                }
                if let Some(page) = go {
                    self.navigate(page);
                }
            });
    }

    fn show_toast(&mut self, ctx: &egui::Context) {
        let Some(toast) = &self.toast else { return };
        if toast.at.elapsed() >= Duration::from_secs(4) {
            self.toast = None;
            return;
        }
        let theme = &self.theme;
        let (role, color) = match toast.kind {
            ToastKind::Ok => ("state_completed", style::fill(theme, "state_completed")),
            ToastKind::Err => ("state_error", style::fill(theme, "state_error")),
            ToastKind::Info => ("accent", style::c32(theme.rgba("accent"))),
        };
        let _ = role;
        let bg = style::fill(theme, "dialog_bg");
        let border = style::over(style::c32(theme.rgba("dialog_border")), bg);
        let text_color = style::fill(theme, "dialog_body_text");
        let text = toast.text.clone();
        egui::Area::new(egui::Id::unique("pirachest_toast"))
            .anchor(egui::Align2::RIGHT_BOTTOM, [-18.0, -18.0])
            .order(egui::Order::Foreground)
            .interactable(false)
            .show(ctx, |ui| {
                egui::Frame::new()
                    .fill(bg)
                    .stroke(egui::Stroke::new(1.0, border))
                    .corner_radius(10)
                    .inner_margin(egui::Margin::symmetric(14, 10))
                    .show(ui, |ui| {
                        ui.set_max_width(420.0);
                        ui.horizontal(|ui| {
                            let (rect, _) = ui.allocate_exact_size(egui::vec2(6.0, 18.0), egui::Sense::hover());
                            ui.painter().rect_filled(rect, egui::CornerRadius::same(3), color);
                            ui.add(egui::Label::new(egui::RichText::new(text).size(13.0).color(text_color)).wrap());
                        });
                    });
            });
        ctx.request_repaint_after(Duration::from_millis(250));
    }
}

impl eframe::App for App {
    fn ui(&mut self, root: &mut egui::Ui, _frame: &mut eframe::Frame) {
        self.draw(root);
    }

    fn on_exit(&mut self) {
        let _ = self.store.save();
        self.downloads.persist(true);
        self.player.stop();
    }
}

impl App {
    /// One frame of the whole application. Kept separate from `eframe::App::ui` so the UI
    /// can be driven headlessly in tests.
    pub(crate) fn draw(&mut self, root: &mut egui::Ui) {
        let ctx = root.ctx().clone();
        let ctx = &ctx;
        // Keep the player advancing between tracks.
        self.player.tick();
        if self.player.state == pirachest_core::music::PlaybackState::Playing {
            ctx.request_repaint_after(Duration::from_millis(500));
        }

        // Theme reacts live to settings and to OS dark/light changes ("Auto").
        let system_dark = ctx.theme() == egui::Theme::Dark;
        let key = theme_key(
            &self.store.settings.theme_mode,
            &self.store.settings.theme_preset,
            &self.store.settings.accent_color,
            system_dark,
        );
        if key != self.theme_key {
            self.refresh_theme(ctx);
        }

        // Language.
        let resolved_lang = pirachest_core::i18n::resolve_language(&self.store.settings.language);
        if resolved_lang != self.lang {
            self.lang = resolved_lang;
        }

        // Interface scale.
        if self.applied_ui_scale != self.store.settings.ui_scale {
            self.applied_ui_scale = self.store.settings.ui_scale;
            ctx.set_zoom_factor(self.applied_ui_scale as f32 / 100.0);
        }

        // Background Minerva sync.
        self.poll_sync();

        self.sidebar(root);

        egui::CentralPanel::default()
            .frame(style::central_frame(&self.theme))
            .show(root, |ui| {
                let page = self.page;
                match page {
                    // Pages with their own full-height lists.
                    Page::Minerva => self.ui_minerva(ui),
                    Page::Music => self.ui_music(ui),
                    Page::Downloads => self.ui_downloads(ui),
                    Page::Home | Page::Sailseek | Page::Settings | Page::About => {
                        egui::ScrollArea::vertical()
                            .id_salt(("pirachest_scroll", page.key()))
                            .auto_shrink([false, false])
                            .show(ui, |ui| match page {
                                Page::Home => self.ui_home(ui),
                                Page::Sailseek => self.ui_sailseek(ui),
                                Page::Settings => self.ui_settings(ui),
                                Page::About => self.ui_about(ui),
                                _ => {}
                            });
                    }
                    other => {
                        egui::ScrollArea::vertical()
                            .id_salt(("pirachest_scroll", page.key()))
                            .auto_shrink([false, false])
                            .show(ui, |ui| self.ui_placeholder(ui, other));
                    }
                }
            });

        self.show_toast(ctx);

        // Debounced settings save.
        if self.settings_dirty {
            let elapsed = self.last_change.elapsed();
            if elapsed >= Duration::from_millis(400) {
                self.store.save();
                self.settings_dirty = false;
            } else {
                ctx.request_repaint_after(Duration::from_millis(400) - elapsed);
            }
        }

        // Live download progress.
        let stats = self.downloads.stats();
        if stats.active > 0 || stats.queued > 0 {
            ctx.request_repaint_after(Duration::from_millis(250));
        }
    }
}

fn theme_key(mode: &str, preset: &Option<String>, accent: &str, system_dark: bool) -> String {
    format!(
        "{mode}|{}|{}|{}",
        preset.clone().unwrap_or_default(),
        accent.trim().to_ascii_lowercase(),
        system_dark
    )
}

fn install_fonts(ctx: &egui::Context) {
    // egui's bundled fonts have no Arabic (and limited Cyrillic) coverage. Use the OS UI
    // font as a fallback when it is available so every shipped language renders.
    let mut candidates: Vec<&str> = Vec::new();
    #[cfg(target_os = "windows")]
    {
        candidates.extend(["C:\\Windows\\Fonts\\segoeui.ttf", "C:\\Windows\\Fonts\\arial.ttf"]);
    }
    #[cfg(target_os = "macos")]
    {
        candidates.extend(["/System/Library/Fonts/SFNS.ttf", "/Library/Fonts/Arial.ttf"]);
    }
    #[cfg(all(unix, not(target_os = "macos")))]
    {
        candidates.extend([
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        ]);
    }
    let Some(bytes) = candidates.iter().find_map(|p| std::fs::read(p).ok()) else {
        return;
    };
    let mut fonts = egui::FontDefinitions::default();
    fonts.font_data.insert("pirachest_system".to_owned(), Arc::new(egui::FontData::from_owned(bytes)));
    fonts
        .families
        .entry(egui::FontFamily::Proportional)
        .or_default()
        .push("pirachest_system".to_owned());
    fonts
        .families
        .entry(egui::FontFamily::Monospace)
        .or_default()
        .push("pirachest_system".to_owned());
    ctx.set_fonts(fonts);
}

fn load_banner(ctx: &egui::Context) -> Option<egui::TextureHandle> {
    let bytes: &[u8] = if pirachest_core::version::is_canary() {
        include_bytes!("../../../assets/banners/banner-canary.png")
    } else {
        include_bytes!("../../../assets/banners/banner-stable.png")
    };
    let image = image::load_from_memory(bytes).ok()?.to_rgba8();
    let size = [image.width() as usize, image.height() as usize];
    let color = egui::ColorImage::from_rgba_unmultiplied(size, &image.into_raw());
    Some(ctx.load_texture("pirachest_banner", color, egui::TextureOptions::LINEAR))
}

#[cfg(test)]
mod tests {
    use super::*;
    use pages::settings::SettingsTab;

    fn smoke_app(name: &str) -> (egui::Context, App, std::path::PathBuf) {
        // Use an isolated data directory so the test never touches real user data.
        let dir = std::env::temp_dir().join(format!("pirachest-ui-smoke-{}-{name}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::env::set_var("PIRACHEST_DATA_DIR", &dir);
        let ctx = egui::Context::default();
        let app = App::new_with_ctx(&ctx);
        (ctx, app, dir)
    }

    fn frame(ctx: &egui::Context, app: &mut App) {
        for _ in 0..2 {
            let mut input = egui::RawInput::default();
            input.screen_rect = Some(egui::Rect::from_min_size(
                egui::Pos2::ZERO,
                egui::vec2(1360.0, 860.0),
            ));
            let mut output = ctx.run_ui(input, |ui| app.draw(ui));
            // Headless frames have no renderer to upload textures to; discard the delta.
            output.textures_delta.clear();
        }
    }

    #[test]
    fn every_page_renders() {
        let (ctx, mut app, dir) = smoke_app("pages");
        {
            let s = &mut app.store.settings;
            s.minerva_enabled = true;
            s.music_enabled = true;
            s.pc_games_enabled = true;
            s.books_enabled = true;
            s.tv_enabled = true;
            s.youtube_enabled = true;
            s.tbhb_enabled = true;
            s.sailseek_enabled = true;
        }
        let pages = [
            Page::Home,
            Page::Sailseek,
            Page::Minerva,
            Page::Music,
            Page::PcGames,
            Page::Books,
            Page::Tv,
            Page::YouTube,
            Page::Tbhb,
            Page::Downloads,
            Page::About,
        ];
        for page in pages {
            app.page = page;
            frame(&ctx, &mut app);
        }
        // Minerva details panel with a synthetic selected row.
        app.page = Page::Minerva;
        app.minerva.selected = Some(pirachest_core::minerva::database::RomRow {
            id: 1,
            title: "Super Mario World".into(),
            console: "Super Nintendo".into(),
            source: "archive".into(),
            variant: "USA".into(),
            file_id: Some(42),
            torrent_file: Some("abc123.torrent".into()),
        });
        frame(&ctx, &mut app);
        // SailSeek over the (empty) local index.
        app.page = Page::Sailseek;
        app.sailseek_ui.query = "mario".into();
        app.run_sailseek();
        frame(&ctx, &mut app);
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn every_settings_tab_renders_in_every_theme_and_language() {
        let (ctx, mut app, dir) = smoke_app("settings");
        app.page = Page::Settings;
        let dark_locked = app
            .presets
            .iter()
            .find(|p| p.base_dark && p.locked_accent)
            .map(|p| p.id.clone());
        let light = app.presets.iter().find(|p| !p.base_dark).map(|p| p.id.clone());
        let langs = ["en", "ar", "de", "es", "fr"];
        let tabs = [
            SettingsTab::General,
            SettingsTab::Appearance,
            SettingsTab::Downloads,
            SettingsTab::Sources,
            SettingsTab::Sailseek,
            SettingsTab::Network,
            SettingsTab::Backup,
        ];
        let themes: [Option<String>; 3] = [None, dark_locked, light];
        for theme in &themes {
            app.store.settings.theme_preset = theme.clone();
            for (index, lang) in langs.iter().enumerate() {
                app.store.settings.language = (*lang).to_string();
                let tab = tabs[index % tabs.len()];
                app.settings_ui.tab = tab;
                frame(&ctx, &mut app);
            }
            // Every tab under this theme.
            app.store.settings.language = "en".into();
            for tab in tabs {
                app.settings_ui.tab = tab;
                frame(&ctx, &mut app);
            }
        }
        // Accent colour changes flow through the theme refresh.
        app.store.settings.accent_color = "#ff5500".into();
        app.store.settings.theme_mode = "Auto".into();
        frame(&ctx, &mut app);
        assert!(!app.theme.get("accent").is_empty());
        let _ = std::fs::remove_dir_all(&dir);
    }
}
