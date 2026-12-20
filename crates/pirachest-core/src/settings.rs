//! Persistent user settings.
//!
//! Field-for-field port of upstream `Settings` (`src/core/config.py`, v1.1.3) including
//! defaults, value coercion, clamping ranges and load-time fixups, so an existing
//! PiraChest `pirachest_settings.json` can be read and written by this app.

use crate::config::Paths;
use crate::util::{now_secs, slug_id};
use serde::{Deserialize, Deserializer, Serialize};
use serde_json::{Map, Value};
use std::path::Path;

pub const THEME_MODE_DARK: &str = "Dark";
pub const THEME_MODE_LIGHT: &str = "Light";
pub const THEME_MODE_AUTO: &str = "Auto";

pub const NAV_SOURCE_KEYS: &[&str] = &["minerva", "pc_games", "music", "books", "youtube", "tv", "tbhb"];
pub const HOME_ROW_KEYS: &[&str] = &[
    "continue", "trending_games", "recent_games", "trending_tv", "trending_anime", "new_anime", "popular_manga",
    "new_manga", "new_music", "playlists",
];

macro_rules! setting_type {
    (string) => { String };
    (bool) => { bool };
    (int) => { i64 };
    (opt_string) => { Option<String> };
    (map) => { Map<String, Value> };
    (list) => { Vec<Value> };
}

macro_rules! set_typed {
    ($self:ident, $field:ident, string, $value:ident) => {
        if let Value::String(v) = $value { $self.$field = v.clone(); true } else { false }
    };
    ($self:ident, $field:ident, bool, $value:ident) => {
        match $value {
            Value::Bool(v) => { $self.$field = *v; true }
            Value::Number(n) if n.as_i64() == Some(0) || n.as_i64() == Some(1) => { $self.$field = n.as_i64() == Some(1); true }
            _ => false,
        }
    };
    ($self:ident, $field:ident, int, $value:ident) => {
        match $value {
            Value::Number(n) => {
                if let Some(v) = n.as_i64() { $self.$field = v; true }
                else if let Some(v) = n.as_f64() { $self.$field = v as i64; true }
                else { false }
            }
            _ => false,
        }
    };
    ($self:ident, $field:ident, opt_string, $value:ident) => {
        match $value {
            Value::Null => { $self.$field = None; true }
            Value::String(v) => { $self.$field = Some(v.clone()); true }
            _ => false,
        }
    };
    ($self:ident, $field:ident, map, $value:ident) => {
        if let Value::Object(v) = $value { $self.$field = v.clone(); true } else { false }
    };
    ($self:ident, $field:ident, list, $value:ident) => {
        if let Value::Array(v) = $value { $self.$field = v.clone(); true } else { false }
    };
}

macro_rules! clamp_if_int {
    ($self:ident, $field:ident, int) => {
        if let Some((lo, hi)) = range_for(stringify!($field)) {
            $self.$field = $self.$field.clamp(lo, hi);
        }
    };
    ($self:ident, $field:ident, $kind:ident) => {};
}

macro_rules! define_settings {
    ($( $field:ident : $kind:ident = $default:expr ),* $(,)?) => {
        #[derive(Debug, Clone, Serialize)]
        pub struct Settings {
            $( pub $field: setting_type!($kind), )*
        }

        impl Default for Settings {
            fn default() -> Self {
                Self { $( $field: $default, )* }
            }
        }

        impl Settings {
            pub fn known_keys() -> &'static [&'static str] {
                &[ $( stringify!($field), )* ]
            }

            /// Coerce and assign one value, mirroring upstream `Settings.from_dict` + `_coerce`.
            /// Returns `false` (leaving the field untouched) when the value is not acceptable.
            pub fn set_json(&mut self, key: &str, value: &Value) -> bool {
                match key {
                    $( stringify!($field) => set_typed!(self, $field, $kind, value), )*
                    _ => false,
                }
            }

            pub fn clamp_ranges(&mut self) {
                $( clamp_if_int!(self, $field, $kind); )*
            }
        }
    };
}

fn canary_accent() -> String {
    crate::version::app_accent_color().to_string()
}

define_settings! {
    // Download folders
    download_dir: string = dirs("download_dir"),
    download_dir_repacks: string = dirs("download_dir_repacks"),
    download_dir_minerva: string = dirs("download_dir_minerva"),
    download_dir_music: string = dirs("download_dir_music"),
    download_dir_anime: string = dirs("download_dir_anime"),
    download_dir_youtube: string = dirs("download_dir_youtube"),
    download_dir_manga: string = dirs("download_dir_manga"),
    download_dir_books: string = dirs("download_dir_books"),
    download_dir_tbhb: string = dirs("download_dir_tbhb"),
    speed_limit: int = 0,
    upload_speed_limit: int = 0,
    torrent_port: int = 6881,
    max_active_downloads: int = 3,
    http_connections: int = 8,
    min_free_space_mb: int = 512,
    net: map = Map::new(),
    seed_time: int = 0,
    delete_torrent_after: bool = true,

    // Appearance
    theme_mode: string = THEME_MODE_DARK.to_string(),
    theme_preset: opt_string = None,
    animations_enabled: bool = true,

    // Music
    music_disc_because: bool = true,
    music_disc_mix: bool = true,
    music_disc_library: bool = true,
    music_disc_albums: bool = true,
    music_disc_artists: bool = true,
    music_disc_new_from: bool = true,
    music_disc_new_albums: bool = false,
    music_disc_popular: bool = false,
    music_disc_popular_artists: bool = false,
    music_synced_lyrics: bool = true,

    // Occasions / misc flags
    occasions_enabled: bool = true,
    occasions_ambient: bool = true,
    hide_vpn_disclaimer: bool = false,
    onboarding_completed: bool = false,
    sync_prompt_shown: bool = false,

    // PC games
    pc_games_enabled: bool = false,
    steam_enrichment_enabled: bool = false,
    steam_banner: bool = false,
    steam_logo: bool = false,
    steam_description: bool = false,
    steam_proxy_url: string = String::new(),
    repack_show_titles: bool = false,

    // Minerva
    minerva_enabled: bool = false,
    minerva_extract_roms: bool = false,

    // Books & manga
    music_enabled: bool = false,
    books_enabled: bool = false,
    books_languages: string = String::new(),
    books_formats: string = String::new(),
    annas_base_url: string = "https://annas-archive.is".to_string(),
    annas_mirrors: string = String::new(),
    annas_libgen_mirrors: string = String::new(),

    // TV / anime
    tv_enabled: bool = false,
    tv_stream_enabled: bool = true,
    tv_stream_addon_base: string = "https://torrentio.strem.fun".to_string(),
    tv_stream_addons: string = String::new(),
    tv_auto_pick: bool = false,
    tv_pick_quality: string = "auto".to_string(),
    tv_pick_provider: string = "auto".to_string(),
    tv_tbhb_enabled: bool = true,
    tv_pick_min_gb: int = 0,
    tv_pick_max_gb: int = 0,
    tv_stream_cache_limit_gb: int = 0,
    tv_stream_resume: bool = true,
    tv_stream_fallback: bool = true,
    tv_stream_connect_timeout: int = 60,
    tv_stream_prebuffer_mb: int = 4,
    tv_stream_clear_on_exit: bool = false,
    tv_external_enabled: bool = true,
    tv_vyla_enabled: bool = true,
    tv_vyla_auto_update: bool = false,
    tv_external_auto_setup: bool = true,
    tv_external_timeout: int = 30,
    tv_node_path: string = String::new(),
    tv_skip_intro: bool = false,
    tv_skip_credits: bool = false,
    tv_autonext: bool = false,
    tv_pip_always_on_top: bool = true,
    tv_player: string = String::new(),

    // Debrid
    debrid_enabled: bool = false,
    debrid_provider: string = "realdebrid".to_string(),
    debrid_auto_repacks: bool = true,
    debrid_auto_tv: bool = true,
    debrid_auto_tbhb: bool = true,
    debrid_auto_direct: bool = false,
    debrid_fallback: bool = true,
    debrid_stream: bool = true,
    debrid_delete_after: bool = false,
    debrid_timeout: int = 600,

    // SailSeek
    sailseek_enabled: bool = true,
    sailseek_translucent: bool = true,
    sailseek_show_artwork: bool = true,
    sailseek_show_filters: bool = true,
    sailseek_remember_position: bool = true,
    sailseek_delay_ms: int = 400,
    sailseek_max_results: int = 30,
    sailseek_categories: map = Map::new(),

    // Sources
    youtube_enabled: bool = false,
    tbhb_enabled: bool = false,
    tbhb_disclaimer_seen: bool = false,

    // General / system
    accent_color: string = canary_accent(),
    close_to_tray: bool = false,
    external_torrent_client: bool = false,
    admin_mode: bool = false,
    launch_at_startup: bool = false,
    show_console: bool = false,
    log_to_file: bool = true,
    efficiency_mode: bool = false,
    language: string = "en".to_string(),
    on_finish_action: string = "nothing".to_string(),
    associations_enabled: bool = false,
    associations_exe_path: string = String::new(),
    associations_user_disabled: bool = false,
    skip_update_tag: string = String::new(),
    auto_check_updates: bool = true,
    canary_updates: bool = false,
    notify_on_download_complete: bool = true,
    search_history_enabled: bool = true,
    sfx_volume: int = 25,
    ambiance_volume: int = 45,
    ui_scale: int = 100,
    nav_collapsed: bool = false,
    start_page: string = "home".to_string(),
    last_page: string = String::new(),
    last_route: map = Map::new(),
    background_image_enabled: bool = false,
    background_image_path: string = String::new(),
    background_image_blur: int = 12,
    background_image_darken: int = 45,
    console_structure: bool = true,

    // Tab visibility
    tabvis_repacks_fitgirl_enabled: bool = true,
    tabvis_repacks_gog_enabled: bool = true,
    tabvis_tv_movies_enabled: bool = true,
    tabvis_tv_series_enabled: bool = true,
    tabvis_tv_anime_enabled: bool = true,
    tabvis_tv_channels_enabled: bool = true,
    tabvis_books_manga_enabled: bool = true,

    // Installation
    auto_install_games: bool = false,
    experimental_acknowledged: bool = false,
    last_install_dir: string = String::new(),

    // Customisation storage
    keyboard_shortcuts: map = Map::new(),
    nav_order: list = Vec::new(),

    // Home
    home_enabled: bool = true,
    home_show_welcome: bool = true,
    home_show_splash: bool = true,
    home_show_featured: bool = true,
    home_featured_rotate: bool = true,
    home_rotate_seconds: int = 9,
    home_continue_limit: int = 12,
    home_show_continue: bool = true,
    home_show_trending_games: bool = true,
    home_show_recent_games: bool = true,
    home_show_trending_tv: bool = true,
    home_show_trending_anime: bool = true,
    home_show_new_anime: bool = true,
    home_show_popular_manga: bool = true,
    home_show_new_manga: bool = true,
    home_show_new_music: bool = true,
    home_show_playlists: bool = true,
    home_row_order: list = Vec::new(),
}

fn dirs(attr: &str) -> String {
    Paths::detect().default_download_dir(attr)
}

/// `_RANGES` from upstream config.py.
pub fn range_for(key: &str) -> Option<(i64, i64)> {
    Some(match key {
        "speed_limit" => (0, 10_000_000),
        "upload_speed_limit" => (0, 10_000_000),
        "seed_time" => (0, 9999),
        "torrent_port" => (0, 65535),
        "max_active_downloads" => (1, 64),
        "http_connections" => (1, 64),
        "min_free_space_mb" => (0, 10_000_000),
        "sfx_volume" => (0, 100),
        "ambiance_volume" => (0, 100),
        "ui_scale" => (70, 150),
        "background_image_blur" => (0, 40),
        "background_image_darken" => (0, 90),
        "sailseek_max_results" => (5, 100),
        "sailseek_delay_ms" => (250, 2000),
        "debrid_timeout" => (60, 7200),
        "home_rotate_seconds" => (3, 60),
        "home_continue_limit" => (3, 30),
        _ => return None,
    })
}

const NET_PROXY_TYPES: &[&str] = &["none", "http", "socks5"];
const NET_BOOL_KEYS: &[&str] = &[
    "proxy_peers", "force_proxy", "anonymous", "require_encryption", "dht", "lsd", "upnp", "block_ipv6",
    "private_history",
];
const NET_TEXT_KEYS: &[&str] = &["proxy_host", "proxy_user", "proxy_pass", "bind", "dns", "dns2"];
const MAX_NET_TEXT: usize = 2048;

/// `_sanitize_net` from upstream.
pub fn sanitize_net(value: &Map<String, Value>) -> Map<String, Value> {
    let mut clean = Map::new();
    if let Some(Value::String(t)) = value.get("proxy_type") {
        if NET_PROXY_TYPES.contains(&t.as_str()) {
            clean.insert("proxy_type".into(), Value::String(t.clone()));
        }
    }
    if let Some(v) = value.get("proxy_port") {
        if let Some(p) = v.as_i64() {
            clean.insert("proxy_port".into(), Value::from(p.clamp(0, 65535)));
        }
    }
    for key in NET_TEXT_KEYS {
        if let Some(Value::String(t)) = value.get(*key) {
            let truncated: String = t.chars().take(MAX_NET_TEXT).collect();
            clean.insert((*key).into(), Value::String(truncated));
        }
    }
    for key in NET_BOOL_KEYS {
        if let Some(Value::Bool(b)) = value.get(*key) {
            clean.insert((*key).into(), Value::Bool(*b));
        }
    }
    clean
}

impl Settings {
    /// Port of `Settings.from_dict`.
    pub fn from_value(data: &Map<String, Value>) -> Self {
        let mut s = Settings::default();
        for (key, value) in data {
            if !s.set_json(key, value) && Self::known_keys().contains(&key.as_str()) {
                // Invalid value for a known key: keep the default, like upstream.
            }
        }
        if let Some(net) = data.get("net") {
            let cleaned = match net {
                Value::Object(map) => sanitize_net(map),
                _ => Map::new(),
            };
            s.net = cleaned;
        }
        s.clamp_ranges();
        s
    }

    pub fn to_json(&self) -> Value {
        serde_json::to_value(self).unwrap_or_else(|_| Value::Object(Map::new()))
    }

    pub fn get_str<'a>(&'a self, key: &str) -> Option<&'a str> {
        match key {
            "start_page" => Some(&self.start_page),
            "theme_mode" => Some(&self.theme_mode),
            "accent_color" => Some(&self.accent_color),
            "language" => Some(&self.language),
            "background_image_path" => Some(&self.background_image_path),
            _ => None,
        }
    }

    pub fn is_tab_enabled(&self, scope: &str, key: &str) -> bool {
        match format!("tabvis_{scope}_{key}_enabled").as_str() {
            "tabvis_repacks_fitgirl_enabled" => self.tabvis_repacks_fitgirl_enabled,
            "tabvis_repacks_gog_enabled" => self.tabvis_repacks_gog_enabled,
            "tabvis_tv_movies_enabled" => self.tabvis_tv_movies_enabled,
            "tabvis_tv_series_enabled" => self.tabvis_tv_series_enabled,
            "tabvis_tv_anime_enabled" => self.tabvis_tv_anime_enabled,
            "tabvis_tv_channels_enabled" => self.tabvis_tv_channels_enabled,
            "tabvis_books_manga_enabled" => self.tabvis_books_manga_enabled,
            _ => true,
        }
    }

    pub fn set_tab_enabled(&mut self, scope: &str, key: &str, value: bool) -> bool {
        let attr = format!("tabvis_{scope}_{key}_enabled");
        match attr.as_str() {
            "tabvis_repacks_fitgirl_enabled" => {
                if !value && !self.tabvis_repacks_gog_enabled { return false; }
                self.tabvis_repacks_fitgirl_enabled = value;
            }
            "tabvis_repacks_gog_enabled" => {
                if !value && !self.tabvis_repacks_fitgirl_enabled { return false; }
                self.tabvis_repacks_gog_enabled = value;
            }
            "tabvis_tv_movies_enabled" => self.tabvis_tv_movies_enabled = value,
            "tabvis_tv_series_enabled" => self.tabvis_tv_series_enabled = value,
            "tabvis_tv_anime_enabled" => self.tabvis_tv_anime_enabled = value,
            "tabvis_tv_channels_enabled" => self.tabvis_tv_channels_enabled = value,
            "tabvis_books_manga_enabled" => self.tabvis_books_manga_enabled = value,
            _ => return false,
        }
        true
    }

    /// Configured nav order: saved keys first (valid ones only), then the remaining defaults.
    pub fn nav_order(&self) -> Vec<String> {
        ordered(&self.nav_order, NAV_SOURCE_KEYS)
    }

    pub fn home_row_order(&self) -> Vec<String> {
        ordered(&self.home_row_order, HOME_ROW_KEYS)
    }

    pub fn enabled_source(&self, key: &str) -> bool {
        match key {
            "minerva" => self.minerva_enabled,
            "pc_games" => self.pc_games_enabled,
            "music" => self.music_enabled,
            "books" => self.books_enabled,
            "youtube" => self.youtube_enabled,
            "tv" => self.tv_enabled,
            "tbhb" => self.tbhb_enabled,
            _ => false,
        }
    }
}

fn ordered(saved: &[Value], keys: &[&str]) -> Vec<String> {
    let mut order: Vec<String> = Vec::new();
    for item in saved {
        if let Value::String(s) = item {
            if keys.contains(&s.as_str()) && !order.contains(s) {
                order.push(s.clone());
            }
        }
    }
    for key in keys {
        if !order.iter().any(|s| s == key) {
            order.push((*key).to_string());
        }
    }
    order
}

impl<'de> Deserialize<'de> for Settings {
    fn deserialize<D: Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        let value = Value::deserialize(deserializer)?;
        Ok(match value {
            Value::Object(map) => Settings::from_value(&map),
            _ => Settings::default(),
        })
    }
}

fn backup_corrupt(path: &Path) {
    let corrupt = path.with_file_name(format!(
        "{}.corrupt",
        path.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default()
    ));
    let _ = std::fs::rename(path, corrupt);
}

/// Resolve which settings file to read: current, then legacy names (port of `load_settings`).
pub fn settings_file_to_load(paths: &Paths) -> Option<std::path::PathBuf> {
    let candidates = [paths.settings_file(), paths.legacy_settings_file(), Paths::detect().app_data_dir.join(".config").join("pirachest_settings.json")];
    candidates.into_iter().find(|p| p.is_file())
}

/// Port of `load_settings`.
pub fn load_settings_from(paths: &Paths) -> Settings {
    let Some(path) = settings_file_to_load(paths) else {
        return Settings::default();
    };
    let parsed: Result<Value, _> = std::fs::read_to_string(&path)
        .map_err(|e| e.to_string())
        .and_then(|text| serde_json::from_str::<Value>(&text).map_err(|e| e.to_string()));
    let data = match parsed {
        Ok(Value::Object(map)) => map,
        _ => {
            backup_corrupt(&path);
            let mut s = Settings::default();
            s.onboarding_completed = true;
            return s;
        }
    };
    let paths = Paths::detect();
    let mut loaded = Settings::from_value(&data);
    if crate::version::is_canary() && loaded.accent_color.trim().eq_ignore_ascii_case(crate::version::STABLE_ACCENT_COLOR) {
        loaded.accent_color = crate::version::app_accent_color().to_string();
    }
    if !data.contains_key("onboarding_completed") {
        loaded.onboarding_completed = true;
    }
    for attr in ["download_dir_repacks", "download_dir_minerva"] {
        if !data.contains_key(attr) {
            if let Some(Value::String(root)) = data.get("download_dir") {
                match attr {
                    "download_dir_repacks" => loaded.download_dir_repacks = root.clone(),
                    _ => loaded.download_dir_minerva = root.clone(),
                }
            }
        }
    }
    // Empty folder settings fall back to their defaults.
    let defaults = Settings::default();
    if loaded.download_dir.is_empty() { loaded.download_dir = paths.download_root().to_string_lossy().into_owned(); }
    for (attr, _) in crate::config::DOWNLOAD_DIR_SUBFOLDERS {
        let empty = match *attr {
            "download_dir_minerva" => loaded.download_dir_minerva.is_empty(),
            "download_dir_repacks" => loaded.download_dir_repacks.is_empty(),
            "download_dir_music" => loaded.download_dir_music.is_empty(),
            "download_dir_anime" => loaded.download_dir_anime.is_empty(),
            "download_dir_youtube" => loaded.download_dir_youtube.is_empty(),
            "download_dir_manga" => loaded.download_dir_manga.is_empty(),
            "download_dir_books" => loaded.download_dir_books.is_empty(),
            "download_dir_tbhb" => loaded.download_dir_tbhb.is_empty(),
            _ => false,
        };
        if empty {
            let value = paths.default_download_dir(attr);
            match *attr {
                "download_dir_minerva" => loaded.download_dir_minerva = value,
                "download_dir_repacks" => loaded.download_dir_repacks = value,
                "download_dir_music" => loaded.download_dir_music = value,
                "download_dir_anime" => loaded.download_dir_anime = value,
                "download_dir_youtube" => loaded.download_dir_youtube = value,
                "download_dir_manga" => loaded.download_dir_manga = value,
                "download_dir_books" => loaded.download_dir_books = value,
                "download_dir_tbhb" => loaded.download_dir_tbhb = value,
                _ => {}
            }
        }
    }
    let _ = defaults;
    if loaded.auto_install_games && !loaded.experimental_acknowledged {
        loaded.auto_install_games = false;
    }
    loaded
}

/// Atomic save to `pirachest_settings.json` (port of `save_settings`).
pub fn save_settings_to(paths: &Paths, settings: &Settings) -> std::io::Result<()> {
    let target = paths.settings_file();
    if let Some(parent) = target.parent() {
        std::fs::create_dir_all(parent)?;
    }
    let payload = serde_json::to_string(settings).map_err(std::io::Error::other)?;
    let tmp = target.with_extension("json.tmp");
    std::fs::write(&tmp, payload.as_bytes())?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let _ = std::fs::set_permissions(&tmp, std::fs::Permissions::from_mode(0o600));
    }
    if let Err(err) = std::fs::rename(&tmp, &target) {
        let _ = std::fs::remove_file(&tmp);
        return Err(err);
    }
    Ok(())
}

/// Runtime wrapper around the settings that also remembers where it was loaded from.
#[derive(Debug, Clone)]
pub struct SettingsStore {
    pub paths: Paths,
    pub settings: Settings,
    last_saved: String,
}

impl SettingsStore {
    pub fn load() -> Self {
        let paths = Paths::detect();
        paths.ensure_dirs();
        let settings = load_settings_from(&paths);
        let last_saved = serde_json::to_string(&settings).unwrap_or_default();
        Self { paths, settings, last_saved }
    }

    pub fn save(&mut self) -> bool {
        let payload = serde_json::to_string(&self.settings).unwrap_or_default();
        if payload == self.last_saved {
            return true;
        }
        match save_settings_to(&self.paths, &self.settings) {
            Ok(()) => {
                self.last_saved = payload;
                true
            }
            Err(err) => {
                eprintln!("[pirachest] failed to save settings: {err}");
                false
            }
        }
    }

    pub fn data_folder_label(&self) -> String {
        self.paths.app_data_dir.to_string_lossy().into_owned()
    }
}

/// Settings snapshot used by backups (`settings_backup_payload` in upstream).
pub fn settings_backup_payload(settings: &Settings) -> Value {
    let mut data = match settings.to_json() {
        Value::Object(map) => map,
        _ => Map::new(),
    };
    data.remove("experimental_acknowledged");
    if let Some(Value::Object(net)) = data.get_mut("net") {
        net.remove("proxy_user");
        net.remove("proxy_pass");
    }
    serde_json::json!({
        "app": crate::version::app_name(),
        "format": "pirachest-settings-backup",
        "format_version": 1,
        "created_at": format!("{}Z", now_secs()),
        "settings": Value::Object(data),
    })
}

pub fn audio_css_slug(name: &str) -> String {
    slug_id(name)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn defaults_match_upstream() {
        let s = Settings::default();
        assert_eq!(s.theme_mode, "Dark");
        assert_eq!(s.accent_color, "#0295fe");
        assert_eq!(s.language, "en");
        assert_eq!(s.http_connections, 8);
        assert_eq!(s.max_active_downloads, 3);
        assert_eq!(s.torrent_port, 6881);
        assert_eq!(s.annas_base_url, "https://annas-archive.is");
        assert_eq!(s.tv_stream_addon_base, "https://torrentio.strem.fun");
        assert_eq!(s.background_image_blur, 12);
        assert_eq!(s.theme_preset, None);
        assert!(s.home_show_continue);
        assert!(s.sailseek_enabled);
        assert_eq!(s.nav_order(), vec!["minerva", "pc_games", "music", "books", "youtube", "tv", "tbhb"]);
        assert_eq!(s.home_row_order().len(), HOME_ROW_KEYS.len());
    }

    #[test]
    fn coercion_and_ranges() {
        let mut s = Settings::default();
        s.set_json("http_connections", &json!(999));
        s.set_json("speed_limit", &json!("fast")); // invalid, ignored
        s.set_json("theme_mode", &json!("Light"));
        s.set_json("minerva_enabled", &json!(1));
        s.set_json("min_free_space_mb", &json!(-5));
        s.set_json("theme_preset", &json!("nord"));
        s.clamp_ranges();
        assert_eq!(s.http_connections, 64);
        assert_eq!(s.speed_limit, 0);
        assert_eq!(s.theme_mode, "Light");
        assert!(s.minerva_enabled);
        assert_eq!(s.min_free_space_mb, 0);
        assert_eq!(s.theme_preset.as_deref(), Some("nord"));
        // bool is not accepted for integer fields
        let mut t = Settings::default();
        assert!(!t.set_json("torrent_port", &json!(true)));
        assert_eq!(t.torrent_port, 6881);
    }

    #[test]
    fn net_is_sanitised() {
        let data = json!({
            "net": {
                "proxy_type": "socks5",
                "proxy_port": 99999,
                "proxy_host": "127.0.0.1",
                "proxy_pass": "secret",
                "dht": false,
                "junk": "dropped",
                "bind": 42
            }
        });
        let s = Settings::from_value(data.as_object().unwrap());
        assert_eq!(s.net.get("proxy_port"), Some(&json!(65535)));
        assert_eq!(s.net.get("proxy_type"), Some(&json!("socks5")));
        assert_eq!(s.net.get("dht"), Some(&json!(false)));
        assert!(s.net.get("junk").is_none());
        assert!(s.net.get("bind").is_none());
    }

    #[test]
    fn roundtrip_and_fixups() {
        let tmp = std::env::temp_dir().join(format!("pirachest-settings-test-{}", now_secs()));
        let paths = Paths { app_data_dir: tmp.clone() };
        paths.ensure_dirs();
        // Legacy-style file: missing onboarding flag, old folder keys, invalid value.
        let legacy = json!({
            "download_dir": "D:\\PC",
            "http_connections": 4,
            "minerva_enabled": true,
            "speed_limit": "nope",
            "unknown_future_key": 123
        });
        std::fs::write(paths.settings_file(), legacy.to_string()).unwrap();
        let loaded = load_settings_from(&paths);
        assert!(loaded.onboarding_completed, "missing onboarding_completed should be treated as complete");
        assert_eq!(loaded.download_dir_repacks, "D:\\PC");
        assert_eq!(loaded.download_dir_minerva, "D:\\PC");
        assert_eq!(loaded.http_connections, 4);
        assert!(loaded.minerva_enabled);
        assert_eq!(loaded.speed_limit, 0);
        assert!(loaded.download_dir_music.ends_with("music"));

        let mut store = SettingsStore { paths: paths.clone(), settings: loaded, last_saved: String::new() };
        store.settings.http_connections = 12;
        assert!(store.save());
        let text = std::fs::read_to_string(paths.settings_file()).unwrap();
        let reread: Value = serde_json::from_str(&text).unwrap();
        assert_eq!(reread["http_connections"], json!(12));
        assert!(reread.get("unknown_future_key").is_none());
        let _ = std::fs::remove_dir_all(&tmp);
    }

    #[test]
    fn corrupt_file_is_backed_up() {
        let tmp = std::env::temp_dir().join(format!("pirachest-settings-corrupt-{}", now_secs()));
        let paths = Paths { app_data_dir: tmp.clone() };
        paths.ensure_dirs();
        std::fs::write(paths.settings_file(), "{not json").unwrap();
        let loaded = load_settings_from(&paths);
        assert!(loaded.onboarding_completed);
        assert!(paths.config_dir().join("pirachest_settings.json.corrupt").is_file());
        let _ = std::fs::remove_dir_all(&tmp);
    }

    #[test]
    fn backup_payload_strips_secrets() {
        let mut s = Settings::default();
        s.net.insert("proxy_user".into(), json!("u"));
        s.net.insert("proxy_pass".into(), json!("p"));
        s.net.insert("proxy_host".into(), json!("h"));
        let payload = settings_backup_payload(&s);
        assert_eq!(payload["format"], "pirachest-settings-backup");
        assert!(payload["settings"]["net"].get("proxy_pass").is_none());
        assert_eq!(payload["settings"]["net"]["proxy_host"], "h");
        assert!(payload["settings"].get("experimental_acknowledged").is_none());
    }
}
