//! Settings page: every upstream settings field is editable here; the ones that only
//! exist for compatibility are grouped and labelled as such.

use crate::style;
use crate::widgets::{self, hint};
use crate::{t, tw, App};
use eframe::egui::{self, Color32, RichText, Ui};
use pirachest_core::backup::{self, BackupError};
use pirachest_core::i18n;
use pirachest_core::sailseek::SailseekCategories;
use pirachest_core::settings::{sanitize_net, Settings};
use pirachest_core::theme::{self, ResolvedTheme};
use serde_json::{Map, Value};

#[derive(Default, PartialEq, Eq, Clone, Copy)]
pub enum SettingsTab {
    #[default]
    General,
    Appearance,
    Downloads,
    Sources,
    Sailseek,
    Network,
    Backup,
}

pub struct NetForm {
    pub proxy_type: String,
    pub proxy_host: String,
    pub proxy_port: i64,
    pub proxy_user: String,
    pub proxy_pass: String,
    pub bind: String,
    pub dns: String,
    pub dns2: String,
    pub proxy_peers: bool,
    pub force_proxy: bool,
    pub anonymous: bool,
    pub require_encryption: bool,
    pub dht: bool,
    pub lsd: bool,
    pub upnp: bool,
    pub block_ipv6: bool,
    pub private_history: bool,
}

impl Default for NetForm {
    fn default() -> Self {
        Self {
            proxy_type: "none".into(),
            proxy_host: String::new(),
            proxy_port: 0,
            proxy_user: String::new(),
            proxy_pass: String::new(),
            bind: String::new(),
            dns: String::new(),
            dns2: String::new(),
            proxy_peers: true,
            force_proxy: false,
            anonymous: false,
            require_encryption: false,
            dht: true,
            lsd: true,
            upnp: true,
            block_ipv6: true,
            private_history: false,
        }
    }
}

impl NetForm {
    pub fn from_map(map: &Map<String, Value>) -> Self {
        let mut form = NetForm::default();
        if let Some(v) = map.get("proxy_type").and_then(|v| v.as_str()) {
            form.proxy_type = v.to_string();
        }
        if let Some(v) = map.get("proxy_host").and_then(|v| v.as_str()) {
            form.proxy_host = v.to_string();
        }
        if let Some(v) = map.get("proxy_port").and_then(|v| v.as_i64()) {
            form.proxy_port = v;
        }
        if let Some(v) = map.get("proxy_user").and_then(|v| v.as_str()) {
            form.proxy_user = v.to_string();
        }
        if let Some(v) = map.get("proxy_pass").and_then(|v| v.as_str()) {
            form.proxy_pass = v.to_string();
        }
        if let Some(v) = map.get("bind").and_then(|v| v.as_str()) {
            form.bind = v.to_string();
        }
        if let Some(v) = map.get("dns").and_then(|v| v.as_str()) {
            form.dns = v.to_string();
        }
        if let Some(v) = map.get("dns2").and_then(|v| v.as_str()) {
            form.dns2 = v.to_string();
        }
        let b = |key: &str, default: bool| map.get(key).and_then(|v| v.as_bool()).unwrap_or(default);
        form.proxy_peers = b("proxy_peers", true);
        form.force_proxy = b("force_proxy", false);
        form.anonymous = b("anonymous", false);
        form.require_encryption = b("require_encryption", false);
        form.dht = b("dht", true);
        form.lsd = b("lsd", true);
        form.upnp = b("upnp", true);
        form.block_ipv6 = b("block_ipv6", true);
        form.private_history = b("private_history", false);
        form
    }

    pub fn to_map(&self) -> Map<String, Value> {
        let mut m = Map::new();
        m.insert("proxy_type".into(), Value::String(self.proxy_type.clone()));
        m.insert("proxy_host".into(), Value::String(self.proxy_host.clone()));
        m.insert("proxy_port".into(), Value::from(self.proxy_port));
        m.insert("proxy_user".into(), Value::String(self.proxy_user.clone()));
        m.insert("proxy_pass".into(), Value::String(self.proxy_pass.clone()));
        m.insert("bind".into(), Value::String(self.bind.clone()));
        m.insert("dns".into(), Value::String(self.dns.clone()));
        m.insert("dns2".into(), Value::String(self.dns2.clone()));
        m.insert("proxy_peers".into(), Value::Bool(self.proxy_peers));
        m.insert("force_proxy".into(), Value::Bool(self.force_proxy));
        m.insert("anonymous".into(), Value::Bool(self.anonymous));
        m.insert("require_encryption".into(), Value::Bool(self.require_encryption));
        m.insert("dht".into(), Value::Bool(self.dht));
        m.insert("lsd".into(), Value::Bool(self.lsd));
        m.insert("upnp".into(), Value::Bool(self.upnp));
        m.insert("block_ipv6".into(), Value::Bool(self.block_ipv6));
        m.insert("private_history".into(), Value::Bool(self.private_history));
        m
    }
}

pub struct SettingsPage {
    pub tab: SettingsTab,
    pub accent_hex: String,
    pub accent_error: Option<String>,
    pub net: NetForm,
    pub backup_message: Option<(bool, String)>,
    pub clear_cache_confirm: bool,
}

impl SettingsPage {
    pub fn new(settings: &Settings) -> Self {
        Self {
            tab: SettingsTab::General,
            accent_hex: settings.accent_color.clone(),
            accent_error: None,
            net: NetForm::from_map(&settings.net),
            backup_message: None,
            clear_cache_confirm: false,
        }
    }
}

impl App {
    pub(crate) fn ui_settings(&mut self, ui: &mut Ui) {
        let theme = self.theme.clone();
        let lang = self.lang.clone();
        let text = style::fill(&theme, "primary_text");
        let muted = style::fill(&theme, "muted");
        let accent = style::c32(theme.rgba("accent"));

        style::heading(
            ui,
            &theme,
            &t(&lang, "nav.settings"),
            "All upstream settings are stored in the same file (config/pirachest_settings.json). Controls marked \"stored only\" are kept for compatibility but have no effect in this rebuild.",
        );

        ui.horizontal_wrapped(|ui| {
            for (tab, label) in [
                (SettingsTab::General, t(&lang, "settings.group_general")),
                (SettingsTab::Appearance, t(&lang, "settings.group_appearance")),
                (SettingsTab::Downloads, t(&lang, "settings.group_downloads_network")),
                (SettingsTab::Sources, t(&lang, "settings.group_sections")),
                (SettingsTab::Sailseek, t(&lang, "settings.group_sailseek")),
                (SettingsTab::Network, t(&lang, "settings.group_network")),
                (SettingsTab::Backup, t(&lang, "settings.backup_title")),
            ] {
                if widgets::chip(ui, &theme, &label, self.settings_ui.tab == tab).clicked() {
                    self.settings_ui.tab = tab;
                }
            }
        });
        ui.add_space(10.0);

        let changed = match self.settings_ui.tab {
            SettingsTab::General => self.settings_tab_general(ui, &theme, &lang, text, muted),
            SettingsTab::Appearance => self.settings_tab_appearance(ui, &theme, &lang, text, muted, accent),
            SettingsTab::Downloads => self.settings_tab_downloads(ui, &theme, &lang, text, muted),
            SettingsTab::Sources => self.settings_tab_sources(ui, &theme, &lang, text, muted),
            SettingsTab::Sailseek => self.settings_tab_sailseek(ui, &theme, &lang, text, muted),
            SettingsTab::Network => self.settings_tab_network(ui, &theme, &lang, text, muted),
            SettingsTab::Backup => self.settings_tab_backup(ui, &theme, &lang, text, muted),
        };
        if changed {
            self.settings_changed();
        }
    }

    fn settings_tab_general(&mut self, ui: &mut Ui, theme: &ResolvedTheme, lang: &str, text: Color32, muted: Color32) -> bool {
        let mut changed = false;
        let s = &mut self.store.settings;

        card(ui, theme, &t(lang, "settings.group_general"), |ui| {
            widgets::setting_block(ui, theme, &t(lang, "settings.language_title"), &t(lang, "settings.language_content"), |ui| {
                let current_name = i18n::available_languages()
                    .into_iter()
                    .find(|(code, _)| *code == i18n::resolve_language(&s.language))
                    .map(|(_, name)| name)
                    .unwrap_or_else(|| "English".to_string());
                egui::ComboBox::from_id_salt("set_language")
                    .selected_text(current_name)
                    .width(220.0)
                    .show_ui(ui, |ui| {
                        for (code, name) in i18n::available_languages() {
                            if ui.selectable_value(&mut s.language, code.clone(), name).changed() {
                                changed = true;
                            }
                        }
                    });
            });
            ui.separator();

            widgets::setting_block(ui, theme, &t(lang, "settings.start_page_title"), &t(lang, "settings.start_page_content"), |ui| {
                let options = [
                    ("home", t(lang, "nav.home")),
                    ("sailseek", t(lang, "nav.sailseek")),
                    ("minerva", t(lang, "nav.minerva")),
                    ("pc_games", t(lang, "nav.pc_games")),
                    ("music", t(lang, "nav.music")),
                    ("books", t(lang, "nav.books")),
                    ("youtube", t(lang, "nav.youtube")),
                    ("tv", t(lang, "nav.tv")),
                    ("tbhb", t(lang, "nav.tbhb")),
                    ("downloads", t(lang, "nav.downloads")),
                    ("settings", t(lang, "nav.settings")),
                ];
                let current = options
                    .iter()
                    .find(|(k, _)| *k == s.start_page)
                    .map(|(_, l)| l.clone())
                    .unwrap_or_else(|| t(lang, "nav.home"));
                egui::ComboBox::from_id_salt("set_start_page")
                    .selected_text(current)
                    .width(220.0)
                    .show_ui(ui, |ui| {
                        for (key, label) in options {
                            if ui.selectable_value(&mut s.start_page, key.to_string(), label).changed() {
                                changed = true;
                            }
                        }
                    });
            });
            ui.separator();

            widgets::setting_block(ui, theme, &t(lang, "settings.ui_scale_title"), &t(lang, "settings.ui_scale_content"), |ui| {
                let mut scale = s.ui_scale;
                if ui
                    .add(egui::Slider::new(&mut scale, 70..=150).suffix("%"))
                    .changed()
                {
                    s.ui_scale = scale;
                    changed = true;
                }
            });
            ui.separator();

            changed |= widgets::setting_toggle(
                ui,
                theme,
                &t(lang, "settings.animations_title"),
                &t(lang, "settings.animations_content"),
                &mut s.animations_enabled,
            );
            ui.separator();
            changed |= widgets::setting_toggle(
                ui,
                theme,
                &t(lang, "settings.sailseek_enabled_title"),
                &t(lang, "settings.sailseek_enabled_content"),
                &mut s.sailseek_enabled,
            );
        });

        card(ui, theme, &t(lang, "settings.group_sections_general"), |ui| {
            changed |= widgets::setting_toggle(
                ui,
                theme,
                &t(lang, "settings.home_title"),
                &t(lang, "settings.home_content"),
                &mut s.home_enabled,
            );
            ui.separator();
            changed |= widgets::setting_toggle(
                ui,
                theme,
                &t(lang, "home.dashboard_continue_title"),
                "Show the Continue row on the Home page.",
                &mut s.home_show_continue,
            );
            ui.separator();
            widgets::setting_block(ui, theme, &t(lang, "settings.home_continue_limit_title"), "", |ui| {
                let mut limit = s.home_continue_limit;
                if ui.add(egui::Slider::new(&mut limit, 3..=30)).changed() {
                    s.home_continue_limit = limit;
                    changed = true;
                }
            });
            ui.separator();
            changed |= widgets::setting_toggle(
                ui,
                theme,
                &t(lang, "home.dashboard_new_music"),
                "Show recently added local music on the Home page.",
                &mut s.home_show_new_music,
            );
        });

        card(ui, theme, &t(lang, "settings.group_advanced"), |ui| {
            hint(
                ui,
                theme,
                "Stored only — these flags are written to settings for compatibility with upstream; the related OS integration is not implemented in the Rust rebuild.",
            );
            for (title_key, content_key, value) in [
                ("settings.close_to_tray_title", "", &mut s.close_to_tray as &mut bool),
                ("settings.launch_at_startup_title", "", &mut s.launch_at_startup),
                ("settings.admin_mode_title", "", &mut s.admin_mode),
                ("settings.show_console_title", "", &mut s.show_console),
                ("settings.log_to_file_title", "settings.log_to_file_content", &mut s.log_to_file),
                ("settings.efficiency_mode_title", "", &mut s.efficiency_mode),
                ("settings.external_client_title", "settings.external_client_content", &mut s.external_torrent_client),
                ("settings.auto_install_games_title", "", &mut s.auto_install_games),
            ] {
                let desc = if content_key.is_empty() { String::new() } else { t(lang, content_key) };
                let title = t(lang, title_key);
                changed |= widgets::setting_toggle(ui, theme, &title, &desc, value);
            }
            changed |= widgets::setting_toggle(
                ui,
                theme,
                "Check for updates automatically",
                "Stored only: this build does not ship an auto-updater.",
                &mut s.auto_check_updates,
            );
            changed |= widgets::setting_toggle(
                ui,
                theme,
                &t(lang, "settings.notify_download_title"),
                "Stored only: no system tray notifications yet.",
                &mut s.notify_on_download_complete,
            );
            changed |= widgets::setting_toggle(
                ui,
                theme,
                "Remember search history",
                "Stored only: SailSeek keeps local search history regardless.",
                &mut s.search_history_enabled,
            );
        });
        let _ = (text, muted);
        changed
    }

    fn settings_tab_appearance(
        &mut self,
        ui: &mut Ui,
        theme: &ResolvedTheme,
        lang: &str,
        text: Color32,
        muted: Color32,
        _accent: Color32,
    ) -> bool {
        let mut changed = false;
        let s = &mut self.store.settings;

        card(ui, theme, &t(lang, "settings.group_appearance"), |ui| {
            widgets::setting_block(ui, theme, &t(lang, "settings.theme_mode_title"), &t(lang, "settings.theme_mode_content"), |ui| {
                let current = match s.theme_mode.as_str() {
                    "Light" => t(lang, "settings.theme_light"),
                    "Auto" => "Auto".to_string(),
                    _ => t(lang, "settings.theme_dark"),
                };
                egui::ComboBox::from_id_salt("set_theme_mode")
                    .selected_text(current)
                    .width(180.0)
                    .show_ui(ui, |ui| {
                        for (value, label) in [
                            ("Dark", t(lang, "settings.theme_dark")),
                            ("Light", t(lang, "settings.theme_light")),
                            ("Auto", "Auto".to_string()),
                        ] {
                            if ui.selectable_value(&mut s.theme_mode, value.to_string(), label).changed() {
                                changed = true;
                            }
                        }
                    });
            });
            ui.separator();

            // Accent colour: picker + hex entry.
            widgets::setting_block(ui, theme, &t(lang, "settings.accent_color_title"), &t(lang, "settings.accent_color_content"), |ui| {
                ui.horizontal(|ui| {
                    let parsed = theme::parse_rgba(&s.accent_color).unwrap_or(theme::Rgba::new(2, 149, 254, 1.0));
                    let mut color = Color32::from_rgb(parsed.r as u8, parsed.g as u8, parsed.b as u8);
                    if ui
                        .color_edit_button_srgba(&mut color)
                        .changed()
                    {
                        s.accent_color = format!("#{:02x}{:02x}{:02x}", color.r(), color.g(), color.b());
                        self.settings_ui.accent_hex = s.accent_color.clone();
                        self.settings_ui.accent_error = None;
                        changed = true;
                    }
                    ui.add(
                        egui::TextEdit::singleline(&mut self.settings_ui.accent_hex)
                            .desired_width(110.0)
                            .hint_text("#0295fe"),
                    );
                    if ui.add(widgets::secondary_button(theme, "Apply")).clicked() {
                        let candidate = self.settings_ui.accent_hex.trim().to_string();
                        if theme::parse_rgba(&candidate).is_some() {
                            s.accent_color = candidate;
                            self.settings_ui.accent_error = None;
                            changed = true;
                        } else {
                            self.settings_ui.accent_error = Some("Enter a hex (#rrggbb) or rgb()/rgba() colour.".into());
                        }
                    }
                    if let Some(err) = &self.settings_ui.accent_error {
                        ui.label(RichText::new(err).size(12.0).color(style::fill(theme, "state_error")));
                    }
                });
                hint(
                    ui,
                    theme,
                    "The accent applies live to themes that do not lock their accent colour.",
                );
            });
            ui.separator();

            // Built-in theme presets.
            widgets::setting_block(ui, theme, &t(lang, "settings.theme_custom_header"), "Built-in themes from upstream v1.1.3-stable-chads. Importing custom theme folders is not ported.", |ui| {
                let picker = theme::picker_presets(&self.presets);
                let mut choice: Option<Option<String>> = None;
                ui.horizontal_wrapped(|ui| {
                    let is_default = s.theme_preset.is_none();
                    if widgets::chip(ui, theme, "Default", is_default).clicked() && !is_default {
                        choice = Some(None);
                    }
                    for preset in &picker {
                        let selected = s.theme_preset.as_deref() == Some(preset.id.as_str());
                        let accent_color = preset
                            .palette
                            .get("accent")
                            .and_then(|c| theme::parse_rgba(c))
                            .map(style::c32)
                            .unwrap_or(Color32::GRAY);
                        let label = if preset.locked_accent {
                            format!("{} (locked)", preset.label)
                        } else {
                            preset.label.clone()
                        };
                        let before = ui.available_width();
                        let _ = before;
                        ui.horizontal(|ui| {
                            widgets::swatch(ui, accent_color, 14.0);
                            if widgets::chip(ui, theme, &label, selected).clicked() && !selected {
                                choice = Some(Some(preset.id.clone()));
                            }
                        });
                    }
                });
                if let Some(value) = choice {
                    s.theme_preset = value;
                    changed = true;
                }
            });
            ui.separator();

            // Palette preview.
            widgets::setting_block(ui, theme, "Resolved palette preview", "Colours resolved by the ported upstream palette engine for the active settings.", |ui| {
                ui.horizontal_wrapped(|ui| {
                    for role in [
                        "page_bg", "card_bg", "accent", "primary_text", "muted", "state_completed", "state_error", "state_queued",
                    ] {
                        let c = style::fill(theme, role);
                        ui.vertical(|ui| {
                            widgets::swatch(ui, c, 26.0);
                            ui.label(RichText::new(role).size(10.0).color(muted));
                        });
                    }
                });
            });
            ui.separator();
            changed |= widgets::setting_toggle(
                ui,
                theme,
                &t(lang, "settings.animations_title"),
                &t(lang, "settings.animations_content"),
                &mut s.animations_enabled,
            );
        });
        let _ = text;

        card(ui, theme, "Home rows", |ui| {
            hint(ui, theme, "Choose which rows the Home dashboard shows. Online catalogue rows stay empty until their providers are ported.");
            for (key, value) in [
                ("home.dashboard_continue_title", &mut s.home_show_continue as &mut bool),
                ("home.dashboard_trending_games", &mut s.home_show_trending_games),
                ("home.dashboard_recent_games", &mut s.home_show_recent_games),
                ("home.dashboard_trending_tv", &mut s.home_show_trending_tv),
                ("home.dashboard_trending_anime", &mut s.home_show_trending_anime),
                ("home.dashboard_new_anime", &mut s.home_show_new_anime),
                ("home.dashboard_popular_manga", &mut s.home_show_popular_manga),
                ("home.dashboard_new_manga", &mut s.home_show_new_manga),
                ("home.dashboard_new_music", &mut s.home_show_new_music),
                ("home.dashboard_playlists_title", &mut s.home_show_playlists),
                ("settings.home_featured_title", &mut s.home_show_featured),
            ] {
                let label = t(lang, key);
                changed |= widgets::setting_toggle(ui, theme, &label, "", value);
            }
        });
        changed
    }

    fn settings_tab_downloads(&mut self, ui: &mut Ui, theme: &ResolvedTheme, lang: &str, _text: Color32, _muted: Color32) -> bool {
        let mut changed = false;
        let max_active = self.store.settings.max_active_downloads;
        let s = &mut self.store.settings;

        card(ui, theme, &t(lang, "settings.group_downloads_network"), |ui| {
            hint(ui, theme, "Applies to the Rust HTTP download engine.");
            for (title_key, value) in [
                ("settings.download_folder_minerva_title", &mut s.download_dir_minerva as &mut String),
                ("settings.download_folder_repacks_title", &mut s.download_dir_repacks),
                ("settings.download_folder_music_title", &mut s.download_dir_music),
                ("settings.download_folder_anime_title", &mut s.download_dir_anime),
                ("settings.download_folder_youtube_title", &mut s.download_dir_youtube),
                ("settings.download_folder_manga_title", &mut s.download_dir_manga),
                ("settings.download_folder_books_title", &mut s.download_dir_books),
                ("settings.download_folder_tbhb_title", &mut s.download_dir_tbhb),
            ] {
                let label = t(lang, title_key);
                if folder_row(ui, theme, lang, &label, value) {
                    changed = true;
                }
                ui.add_space(4.0);
            }
        });

        card(ui, theme, "HTTP download engine", |ui| {
            widgets::setting_block(ui, theme, "Maximum active downloads", "How many files download at the same time (1-64). Applied to the running queue immediately.", |ui| {
                let mut v = s.max_active_downloads;
                if ui.add(egui::DragValue::new(&mut v).range(1..=64)).changed() {
                    s.max_active_downloads = v;
                    changed = true;
                }
            });
            ui.separator();
            widgets::setting_block(ui, theme, "HTTP connections", "Parallel connections per download (stored for compatibility; the HTTP engine uses one resumed connection per file).", |ui| {
                let mut v = s.http_connections;
                if ui.add(egui::DragValue::new(&mut v).range(1..=64)).changed() {
                    s.http_connections = v;
                    changed = true;
                }
            });
            ui.separator();
            widgets::setting_block(ui, theme, &t(lang, "settings.min_free_space_title"), &t(lang, "settings.min_free_space_content"), |ui| {
                let mut v = s.min_free_space_mb;
                if ui.add(egui::DragValue::new(&mut v).range(0..=10_000_000).suffix(" MB")).changed() {
                    s.min_free_space_mb = v;
                    changed = true;
                }
            });
            ui.separator();
            widgets::setting_block(ui, theme, &t(lang, "settings.download_limit_title"), "Stored only: HTTP downloads are not throttled in this rebuild.", |ui| {
                let mut v = s.speed_limit;
                if ui.add(egui::DragValue::new(&mut v).range(0..=10_000_000).suffix(" KB/s")).changed() {
                    s.speed_limit = v;
                    changed = true;
                }
            });
            ui.separator();
            widgets::setting_block(ui, theme, &t(lang, "settings.upload_limit_title"), "Stored only: there is no torrent engine to upload from.", |ui| {
                let mut v = s.upload_speed_limit;
                if ui.add(egui::DragValue::new(&mut v).range(0..=10_000_000).suffix(" KB/s")).changed() {
                    s.upload_speed_limit = v;
                    changed = true;
                }
            });
            ui.separator();
            widgets::setting_block(ui, theme, &t(lang, "settings.torrent_port_title"), "Stored only: the HTTP engine does not listen for peers.", |ui| {
                let mut v = s.torrent_port;
                if ui.add(egui::DragValue::new(&mut v).range(0..=65535)).changed() {
                    s.torrent_port = v;
                    changed = true;
                }
            });
            ui.separator();
            changed |= widgets::setting_toggle(ui, theme, &t(lang, "settings.delete_torrent_title"), "Stored only.", &mut s.delete_torrent_after);
            ui.separator();
            widgets::setting_block(ui, theme, &t(lang, "settings.seed_time_title"), "Stored only: seeding needs a torrent engine.", |ui| {
                let mut v = s.seed_time;
                if ui.add(egui::DragValue::new(&mut v).range(0..=9999).suffix(" min")).changed() {
                    s.seed_time = v;
                    changed = true;
                }
            });
        });

        if max_active != self.store.settings.max_active_downloads {
            self.downloads.set_max_active(self.store.settings.max_active_downloads.clamp(1, 64) as usize);
        }
        changed
    }

    fn settings_tab_sources(&mut self, ui: &mut Ui, theme: &ResolvedTheme, lang: &str, _text: Color32, _muted: Color32) -> bool {
        let mut changed = false;
        let s = &mut self.store.settings;

        card(ui, theme, &t(lang, "settings.group_sections"), |ui| {
            hint(ui, theme, "Enabled sources appear in the sidebar. Only Minerva, Music and SailSeek have working pages in this rebuild; the others show a status page.");
            for (title_key, content_key, value) in [
                ("settings.minerva_title", "settings.minerva_content", &mut s.minerva_enabled as &mut bool),
                ("settings.pc_games_title", "settings.pc_games_content", &mut s.pc_games_enabled),
                ("settings.music_title", "settings.music_content", &mut s.music_enabled),
                ("settings.books_title", "settings.books_content", &mut s.books_enabled),
                ("settings.tv_title", "settings.tv_content", &mut s.tv_enabled),
                ("settings.youtube_title", "settings.youtube_content", &mut s.youtube_enabled),
                ("settings.tbhb_title", "settings.tbhb_content", &mut s.tbhb_enabled),
            ] {
                let title = t(lang, title_key);
                let desc = t(lang, content_key);
                changed |= widgets::setting_toggle(ui, theme, &title, &desc, value);
            }
        });

        card(ui, theme, "Source options", |ui| {
            hint(ui, theme, "Stored for compatibility with upstream; these options only affect features that are not ported yet.");
            changed |= widgets::setting_toggle(ui, theme, &t(lang, "settings.minerva_extract_title"), "Stored only: extracting ROM archives needs the torrent engine.", &mut s.minerva_extract_roms);
            changed |= widgets::setting_toggle(ui, theme, &t(lang, "settings.steam_enrichment_title"), "Stored only: Steam metadata is not fetched.", &mut s.steam_enrichment_enabled);
            changed |= widgets::setting_toggle(ui, theme, &t(lang, "settings.repack_show_titles_title"), "Stored only.", &mut s.repack_show_titles);
            changed |= widgets::setting_toggle(ui, theme, &t(lang, "settings.music_synced_lyrics_title"), "Stored only: local playback has no lyrics view.", &mut s.music_synced_lyrics);
            changed |= widgets::setting_toggle(ui, theme, "TV stream addons", "Stored only: streaming providers are not ported.", &mut s.tv_stream_enabled);
            changed |= widgets::setting_toggle(ui, theme, "TV via TBHB", "Stored only.", &mut s.tv_tbhb_enabled);
            changed |= widgets::setting_toggle(ui, theme, &t(lang, "settings.vyla_enabled_title"), "Stored only.", &mut s.tv_vyla_enabled);
            changed |= widgets::setting_toggle(ui, theme, "Books: manga tab", "Stored only.", &mut s.tabvis_books_manga_enabled);
            changed |= widgets::setting_toggle(ui, theme, "Repacks: FitGirl tab", "Stored only.", &mut s.tabvis_repacks_fitgirl_enabled);
            changed |= widgets::setting_toggle(ui, theme, "Repacks: GOG tab", "Stored only.", &mut s.tabvis_repacks_gog_enabled);
            changed |= widgets::setting_toggle(ui, theme, &t(lang, "settings.tbhb_title"), "Mark the TBHB disclaimer as seen.", &mut s.tbhb_disclaimer_seen);
            ui.separator();
            widgets::setting_block(ui, theme, &t(lang, "settings.annas_base_url_title"), "Stored only.", |ui| {
                if ui.add(egui::TextEdit::singleline(&mut s.annas_base_url).desired_width(360.0)).changed() {
                    changed = true;
                }
            });
            widgets::setting_block(ui, theme, "Books languages", "Comma-separated language codes (stored only).", |ui| {
                if ui.add(egui::TextEdit::singleline(&mut s.books_languages).desired_width(360.0).hint_text("en, de, …")).changed() {
                    changed = true;
                }
            });
            widgets::setting_block(ui, theme, "Books formats", "Comma-separated formats (stored only).", |ui| {
                if ui.add(egui::TextEdit::singleline(&mut s.books_formats).desired_width(360.0).hint_text("pdf, epub, …")).changed() {
                    changed = true;
                }
            });
        });
        changed
    }

    fn settings_tab_sailseek(&mut self, ui: &mut Ui, theme: &ResolvedTheme, lang: &str, _text: Color32, _muted: Color32) -> bool {
        let mut changed = false;
        let s = &mut self.store.settings;

        card(ui, theme, &t(lang, "settings.group_sailseek"), |ui| {
            hint(ui, theme, "SailSeek in this rebuild searches local data only: the Minerva index, local music, Continue and downloads.");
            changed |= widgets::setting_toggle(ui, theme, &t(lang, "settings.sailseek_enabled_title"), "Show SailSeek in the sidebar.", &mut s.sailseek_enabled);
            ui.separator();
            widgets::setting_block(ui, theme, &t(lang, "settings.sailseek_limit_title"), "Maximum number of results returned (5-100).", |ui| {
                let mut v = s.sailseek_max_results;
                if ui.add(egui::Slider::new(&mut v, 5..=100)).changed() {
                    s.sailseek_max_results = v;
                    changed = true;
                }
            });
            ui.separator();
            widgets::setting_block(ui, theme, &t(lang, "settings.sailseek_delay_title"), "Debounce used by the upstream online search (250-2000 ms); local search updates instantly.", |ui| {
                let mut v = s.sailseek_delay_ms;
                if ui.add(egui::Slider::new(&mut v, 250..=2000).suffix(" ms")).changed() {
                    s.sailseek_delay_ms = v;
                    changed = true;
                }
            });
            ui.separator();
            changed |= widgets::setting_toggle(ui, theme, &t(lang, "settings.sailseek_translucent_title"), "Stored only.", &mut s.sailseek_translucent);
            changed |= widgets::setting_toggle(ui, theme, &t(lang, "settings.sailseek_artwork_title"), "Stored only.", &mut s.sailseek_show_artwork);
            changed |= widgets::setting_toggle(ui, theme, &t(lang, "settings.sailseek_filters_title"), "Stored only.", &mut s.sailseek_show_filters);
            changed |= widgets::setting_toggle(ui, theme, &t(lang, "settings.sailseek_remember_title"), "Stored only.", &mut s.sailseek_remember_position);
            ui.separator();
            widgets::setting_block(ui, theme, &t(lang, "settings.sailseek_categories_title"), "Categories SailSeek searches in.", |ui| {
                let mut cats = SailseekCategories::from_settings(s);
                let mut cats_changed = false;
                ui.horizontal_wrapped(|ui| {
                    for (index, key) in pirachest_core::sailseek::CATEGORY_KEYS.iter().enumerate() {
                        let label = t(lang, &format!("sailseek.category_{key}"));
                        let on = cats.flags[index];
                        if widgets::chip(ui, theme, &label, on).clicked() {
                            cats.set(key, !on);
                            cats_changed = true;
                        }
                    }
                });
                if cats_changed {
                    s.sailseek_categories = cats.to_map();
                    changed = true;
                }
            });
        });
        changed
    }

    fn settings_tab_network(&mut self, ui: &mut Ui, theme: &ResolvedTheme, lang: &str, _text: Color32, _muted: Color32) -> bool {
        let mut changed = false;
        let net = &mut self.settings_ui.net;

        card(ui, theme, &t(lang, "settings.group_network"), |ui| {
            hint(
                ui,
                theme,
                "Stored only. These preferences (the same `net` map upstream uses) are sanitised and saved, but the HTTP engine in this rebuild ignores proxies and interface binding.",
            );
            widgets::setting_block(ui, theme, &t(lang, "settings.privacy_proxy_title"), &t(lang, "settings.privacy_proxy_address_title"), |ui| {
                let current = net.proxy_type.clone();
                egui::ComboBox::from_id_salt("net_proxy_type")
                    .selected_text(match current.as_str() {
                        "http" => "HTTP",
                        "socks5" => "SOCKS5",
                        _ => "None",
                    })
                    .width(120.0)
                    .show_ui(ui, |ui| {
                        for (value, label) in [("none", "None"), ("http", "HTTP"), ("socks5", "SOCKS5")] {
                            if ui.selectable_value(&mut net.proxy_type, value.to_string(), label).changed() {
                                changed = true;
                            }
                        }
                    });
                ui.add(egui::TextEdit::singleline(&mut net.proxy_host).hint_text("host").desired_width(160.0));
                if ui.add(egui::DragValue::new(&mut net.proxy_port).range(0..=65535).prefix(":")).changed() {
                    changed = true;
                }
            });
            ui.separator();
            widgets::setting_block(ui, theme, &t(lang, "settings.privacy_proxy_login_title"), "", |ui| {
                ui.horizontal(|ui| {
                    ui.add(egui::TextEdit::singleline(&mut net.proxy_user).hint_text("user").desired_width(160.0));
                    ui.add(egui::TextEdit::singleline(&mut net.proxy_pass).hint_text("password").password(true).desired_width(160.0));
                });
            });
            ui.separator();
            for (key, value) in [
                ("proxy_peers", &mut net.proxy_peers as &mut bool),
                ("force_proxy", &mut net.force_proxy),
                ("anonymous", &mut net.anonymous),
                ("require_encryption", &mut net.require_encryption),
                ("dht", &mut net.dht),
                ("lsd", &mut net.lsd),
                ("upnp", &mut net.upnp),
                ("block_ipv6", &mut net.block_ipv6),
                ("private_history", &mut net.private_history),
            ] {
                let label = t(lang, &format!("settings.privacy_{key}_title"));
                changed |= widgets::setting_toggle(ui, theme, &label, "", value);
            }
            ui.separator();
            widgets::setting_block(ui, theme, &t(lang, "settings.privacy_bind_title"), "", |ui| {
                if ui.add(egui::TextEdit::singleline(&mut net.bind).desired_width(220.0)).changed() {
                    changed = true;
                }
            });
            widgets::setting_block(ui, theme, &t(lang, "settings.privacy_dns_title"), "", |ui| {
                if ui.add(egui::TextEdit::singleline(&mut net.dns).desired_width(220.0)).changed() {
                    changed = true;
                }
            });
            widgets::setting_block(ui, theme, &t(lang, "settings.privacy_dns2_title"), "", |ui| {
                if ui.add(egui::TextEdit::singleline(&mut net.dns2).desired_width(220.0)).changed() {
                    changed = true;
                }
            });
        });

        if changed {
            self.store.settings.net = sanitize_net(&self.settings_ui.net.to_map());
        }
        changed
    }

    fn settings_tab_backup(&mut self, ui: &mut Ui, theme: &ResolvedTheme, lang: &str, text: Color32, muted: Color32) -> bool {
        let accent = style::c32(theme.rgba("accent"));
        let mut changed = false;

        card(ui, theme, &t(lang, "settings.backup_title"), |ui| {
            ui.label(
                RichText::new(&t(lang, "settings.backup_content"))
                    .size(12.5)
                    .color(muted),
            );
            ui.add_space(4.0);
            ui.horizontal(|ui| {
                if ui.add(widgets::accent_button(theme, &t(lang, "settings.backup_export"))).clicked() {
                    if let Some(path) = rfd::FileDialog::new()
                        .set_file_name(backup::suggested_backup_filename())
                        .add_filter("JSON", &["json"])
                        .save_file()
                    {
                        match backup::write_settings_backup(&path, &self.store.settings) {
                            Ok(()) => {
                                self.settings_ui.backup_message = Some((
                                    true,
                                    format!("{} ({})", t(lang, "settings.backup_export_done_title"), path.display()),
                                ));
                            }
                            Err(err) => {
                                self.settings_ui.backup_message = Some((
                                    false,
                                    format!("{}: {err}", t(lang, "settings.backup_export_failed_title")),
                                ));
                            }
                        }
                    }
                }
                if ui.add(widgets::secondary_button(theme, &t(lang, "settings.backup_import"))).clicked() {
                    if let Some(path) = rfd::FileDialog::new().add_filter("JSON", &["json"]).pick_file() {
                        match backup::load_settings_backup(&path, &self.store.settings) {
                            Ok(snapshot) => {
                                let count = backup::apply_settings_backup(&mut self.store.settings, &snapshot);
                                self.settings_ui.net = NetForm::from_map(&self.store.settings.net);
                                self.settings_ui.accent_hex = self.store.settings.accent_color.clone();
                                let _ = self.store.save();
                                changed = true;
                                let message = tw(
                                    lang,
                                    "settings.backup_import_done_content",
                                    Some("{count} setting(s) updated. Restart PiraChest to apply everything."),
                                    &[("count", count.to_string())],
                                );
                                self.settings_ui.backup_message =
                                    Some((true, format!("{}: {message}", t(lang, "settings.backup_import_done_title"))));
                            }
                            Err(err) => {
                                let detail = match err {
                                    BackupError::NoSettings => "no recognised settings in file".to_string(),
                                    other => other.to_string(),
                                };
                                self.settings_ui.backup_message = Some((
                                    false,
                                    format!("{}: {detail}", t(lang, "settings.backup_import_failed_title")),
                                ));
                            }
                        }
                    }
                }
            });
            if let Some((ok, message)) = &self.settings_ui.backup_message {
                let color = if *ok { style::fill(theme, "state_completed") } else { style::fill(theme, "state_error") };
                ui.label(RichText::new(message).size(12.5).color(color));
                if *ok {
                    hint(ui, theme, "A restart is recommended so every restored option takes effect.");
                }
            }
        });

        card(ui, theme, "Data folder & maintenance", |ui| {
            ui.label(RichText::new("Data folder").strong().color(text));
            ui.label(RichText::new(self.paths.app_data_dir.to_string_lossy()).size(12.0).color(muted));
            ui.horizontal(|ui| {
                if ui.add(widgets::secondary_button(theme, &t(lang, "nav.open_data_folder"))).clicked() {
                    widgets::open_folder(&self.paths.app_data_dir);
                }
                if ui.add(widgets::secondary_button(theme, &t(lang, "download.open_downloads_folder"))).clicked() {
                    widgets::open_folder(&self.paths.download_root());
                }
            });
            ui.separator();
            ui.label(RichText::new(&t(lang, "settings.clear_cache_title")).strong().color(text));
            hint(ui, theme, "Removes cached files and partial (.part) HTTP downloads. Your library, index and settings are kept.");
            if self.settings_ui.clear_cache_confirm {
                ui.horizontal(|ui| {
                    ui.label(RichText::new(&t(lang, "settings.clear_cache_confirm_title")).color(accent));
                    if ui.add(widgets::accent_button(theme, &t(lang, "download.yes"))).clicked() {
                        let _ = std::fs::remove_dir_all(self.paths.cache_dir());
                        self.paths.ensure_dirs();
                        self.settings_ui.clear_cache_confirm = false;
                        self.toast_ok(t(lang, "settings.clear_cache_done_title"));
                    }
                    if ui.add(widgets::secondary_button(theme, &t(lang, "download.no"))).clicked() {
                        self.settings_ui.clear_cache_confirm = false;
                    }
                });
            } else if ui.add(widgets::secondary_button(theme, &t(lang, "settings.clear_cache_title"))).clicked() {
                self.settings_ui.clear_cache_confirm = true;
            }
            ui.separator();
            ui.label(RichText::new("Files written by this app").strong().color(text));
            for path in [
                self.paths.settings_file(),
                self.paths.db_path(),
                self.paths.download_queue_file(),
                self.paths.music_library_file(),
                self.paths.continue_file(),
                self.paths.search_history_file(),
            ] {
                ui.label(RichText::new(path.to_string_lossy()).size(11.5).color(muted));
            }
        });
        changed
    }
}

fn card(ui: &mut Ui, theme: &ResolvedTheme, title: &str, add: impl FnOnce(&mut Ui)) {
    style::card(theme).show(ui, |ui| {
        style::section(ui, theme, title);
        ui.add_space(6.0);
        add(ui);
    });
    ui.add_space(10.0);
}

/// Folder path field with a Browse button. Returns true when the path changed.
fn folder_row(ui: &mut Ui, theme: &ResolvedTheme, lang: &str, label: &str, value: &mut String) -> bool {
    let mut changed = false;
    let mut browse = false;
    let text = style::fill(theme, "primary_text");
    ui.horizontal(|ui| {
        ui.vertical(|ui| {
            ui.label(RichText::new(label).size(13.0).strong().color(text));
            if ui
                .add(
                    egui::TextEdit::singleline(value)
                        .desired_width(420.0)
                        .margin(egui::Margin::symmetric(8, 5)),
                )
                .changed()
            {
                changed = true;
            }
        });
        if ui.add(widgets::secondary_button(theme, &t(lang, "settings.browse"))).clicked() {
            browse = true;
        }
    });
    if browse {
        if let Some(dir) = rfd::FileDialog::new().pick_folder() {
            *value = dir.to_string_lossy().into_owned();
            changed = true;
        }
    }
    changed
}
