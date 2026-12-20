//! SailSeek: unified search across the app.
//!
//! Upstream's SailSeek (`gui/sailseek.py` + provider scrapers) queries online sources for
//! movies, TV, anime, manga, books, PC games and torrents. In this rebuild SailSeek is a
//! local federated search over the data the app actually has: the Minerva ROM index, the
//! local music library, the "Continue" list and the download queue. The result shape,
//! category toggles (`sailseek_categories`), result limit (`sailseek_max_results`) and
//! search history follow the upstream settings.

use crate::config::Paths;
use crate::continue_store::ContinueItem;
use crate::downloads::DownloadItem;
use crate::minerva::database::{Database, RomQuery};
use crate::music::{MusicLibrary, Track};
use crate::settings::Settings;
use serde_json::Value;
use std::collections::HashSet;

pub const CATEGORY_KEYS: &[&str] = &["movies", "tv", "anime", "manga", "books", "games", "roms", "music", "downloads"];
pub const HISTORY_LIMIT: usize = 20;

#[derive(Debug, Clone, PartialEq, Eq, Hash)]
pub enum SailseekTarget {
    Minerva { title: String, console: String, source: String },
    Music { track_id: String },
    Continue { id: String },
    Download { id: String },
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SailseekResult {
    pub category: &'static str,
    pub title: String,
    pub subtitle: String,
    pub detail: String,
    pub target: SailseekTarget,
}

/// Which categories are enabled (from `settings.sailseek_categories`, defaulting to on).
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SailseekCategories {
    pub flags: [bool; 9],
}

impl Default for SailseekCategories {
    fn default() -> Self {
        Self { flags: [true; 9] }
    }
}

impl SailseekCategories {
    pub fn from_settings(settings: &Settings) -> Self {
        let mut cats = Self::default();
        for (i, key) in CATEGORY_KEYS.iter().enumerate() {
            if let Some(v) = settings.sailseek_categories.get(*key) {
                cats.flags[i] = truthy(v);
            }
        }
        cats
    }

    pub fn enabled(&self, key: &str) -> bool {
        CATEGORY_KEYS.iter().position(|k| *k == key).map(|i| self.flags[i]).unwrap_or(false)
    }

    pub fn set(&mut self, key: &str, on: bool) {
        if let Some(i) = CATEGORY_KEYS.iter().position(|k| *k == key) {
            self.flags[i] = on;
        }
    }

    /// Serialise into the `settings.sailseek_categories` map shape.
    pub fn to_map(&self) -> serde_json::Map<String, Value> {
        let mut map = serde_json::Map::new();
        for (i, key) in CATEGORY_KEYS.iter().enumerate() {
            map.insert((*key).to_string(), Value::Bool(self.flags[i]));
        }
        map
    }
}

fn truthy(v: &Value) -> bool {
    match v {
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64().map(|f| f != 0.0).unwrap_or(false),
        Value::String(s) => matches!(s.trim().to_ascii_lowercase().as_str(), "1" | "true" | "yes" | "on"),
        _ => false,
    }
}

/// Clean a query the way upstream `_clean_query` does: collapse whitespace and strip
/// surrounding punctuation.
pub fn clean_query(text: &str) -> String {
    let collapsed = text.split_whitespace().collect::<Vec<_>>().join(" ");
    collapsed.trim_matches(|c: char| "\"'.,;:!?()[]{}<>".contains(c)).trim().to_string()
}

fn words_lower(query: &str) -> Vec<String> {
    query.split_whitespace().map(|w| w.to_lowercase()).collect()
}

fn matches_words(haystack: &str, words: &[String]) -> bool {
    let hay = haystack.to_lowercase();
    words.iter().all(|w| hay.contains(w.as_str()))
}

/// Sources available to the local SailSeek search.
pub struct LocalIndex<'a> {
    pub db: Option<&'a Database>,
    pub music: &'a MusicLibrary,
    pub continue_items: Vec<ContinueItem>,
    pub downloads: Vec<DownloadItem>,
}

impl<'a> LocalIndex<'a> {
    /// Run the search. Results are grouped by category priority and capped at `max_results`.
    pub fn search(&self, raw_query: &str, max_results: usize, cats: &SailseekCategories) -> Vec<SailseekResult> {
        let query = clean_query(raw_query);
        if query.is_empty() || max_results == 0 {
            return Vec::new();
        }
        let words = words_lower(&query);
        let mut out: Vec<SailseekResult> = Vec::new();
        let push = |r: SailseekResult, out: &mut Vec<SailseekResult>| -> bool {
            if out.len() >= max_results {
                return false;
            }
            out.push(r);
            true
        };

        // 1) Continue list (movies / series / anime / music playback positions).
        if cats.enabled("movies") || cats.enabled("tv") || cats.enabled("anime") {
            for item in &self.continue_items {
                let allowed = match item.kind.as_str() {
                    "movie" => cats.enabled("movies"),
                    "episode" | "series" | "tv" => cats.enabled("tv") || cats.enabled("anime"),
                    _ => cats.enabled("movies") || cats.enabled("tv"),
                };
                if !allowed {
                    continue;
                }
                if matches_words(&format!("{} {}", item.title, item.subtitle), &words) {
                    let category = match item.kind.as_str() {
                        "movie" => "movies",
                        "episode" | "series" | "tv" => "tv",
                        _ => "movies",
                    };
                    let mins = item.position_ms / 60_000;
                    if !push(
                        SailseekResult {
                            category,
                            title: item.title.clone(),
                            subtitle: item.subtitle.clone(),
                            detail: format!("Continue watching · {mins} min in"),
                            target: SailseekTarget::Continue { id: item.id.clone() },
                        },
                        &mut out,
                    ) {
                        return out;
                    }
                }
            }
        }

        // 2) Minerva ROM index.
        if cats.enabled("roms") {
            if let Some(db) = self.db {
                let q = RomQuery { query: query.clone(), ..Default::default() };
                let remaining = max_results.saturating_sub(out.len());
                for row in db.search_roms(&q, 0, remaining as i64) {
                    if !push(
                        SailseekResult {
                            category: "roms",
                            title: row.title.clone(),
                            subtitle: format!("{} · {} · {}", row.console, row.source, row.variant),
                            detail: row.torrent_file.clone().unwrap_or_default(),
                            target: SailseekTarget::Minerva { title: row.title, console: row.console, source: row.source },
                        },
                        &mut out,
                    ) {
                        return out;
                    }
                }
            }
        }

        // 3) Local music library.
        if cats.enabled("music") {
            for t in self.music.search(&query) {
                if !push(
                    SailseekResult {
                        category: "music",
                        title: t.title.clone(),
                        subtitle: format!("{} · {}", t.display_artist(), t.display_album()),
                        detail: crate::util::format_duration(t.duration_secs.max(0.0) as u64),
                        target: SailseekTarget::Music { track_id: t.id.clone() },
                    },
                    &mut out,
                ) {
                    return out;
                }
            }
        }

        // 4) Downloads / fetched torrents.
        if cats.enabled("downloads") {
            for d in &self.downloads {
                if matches_words(&format!("{} {}", d.display_name(), d.filename), &words) {
                    let category = "downloads";
                    if !push(
                        SailseekResult {
                            category,
                            title: d.display_name().to_string(),
                            subtitle: format!("{} · {}", d.category, d.status.label()),
                            detail: d.filename.clone(),
                            target: SailseekTarget::Download { id: d.id.clone() },
                        },
                        &mut out,
                    ) {
                        return out;
                    }
                }
            }
        }
        out
    }
}

/// Search history persistence (`config/pirachest_search_history.json`).
pub fn load_search_history(paths: &Paths) -> Vec<String> {
    std::fs::read_to_string(paths.search_history_file())
        .ok()
        .and_then(|t| serde_json::from_str::<Vec<String>>(&t).ok())
        .map(|mut list| {
            let mut seen = HashSet::new();
            list.retain(|s| !s.trim().is_empty() && seen.insert(s.to_lowercase()));
            list.truncate(HISTORY_LIMIT);
            list
        })
        .unwrap_or_default()
}

pub fn push_search_history(paths: &Paths, query: &str) -> Vec<String> {
    let q = clean_query(query);
    let mut list = load_search_history(paths);
    if q.is_empty() {
        return list;
    }
    list.retain(|s| !s.eq_ignore_ascii_case(&q));
    list.insert(0, q);
    list.truncate(HISTORY_LIMIT);
    if let Some(parent) = paths.search_history_file().parent() {
        let _ = std::fs::create_dir_all(parent);
    }
    if let Ok(payload) = serde_json::to_string_pretty(&list) {
        let _ = std::fs::write(paths.search_history_file(), payload);
    }
    list
}

pub fn clear_search_history(paths: &Paths) {
    let _ = std::fs::remove_file(paths.search_history_file());
}

/// Helper for the GUI: find a track by id in a library.
pub fn find_track<'a>(library: &'a MusicLibrary, track_id: &str) -> Option<&'a Track> {
    library.tracks.iter().find(|t| t.id == track_id)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::downloads::{DownloadItem, DownloadStatus};
    use crate::minerva::database::RomRecord;

    fn library() -> MusicLibrary {
        MusicLibrary {
            tracks: vec![Track {
                id: "t1".into(),
                path: "C:/music/a.mp3".into(),
                title: "Blue Monday".into(),
                artist: "New Order".into(),
                album: "Power, Corruption & Lies".into(),
                duration_secs: 450.0,
                track_no: None,
                year: None,
                genre: None,
                added_at: 0,
            }],
            file: std::env::temp_dir().join("pirachest-sailseek-test.json"),
        }
    }

    fn db() -> Database {
        let mut db = Database::open_in_memory().unwrap();
        db.replace_roms(
            vec![
                RomRecord {
                    title: "Super Mario 64 (USA).z64".into(),
                    console: "Nintendo 64".into(),
                    source: "No-Intro".into(),
                    variant: "Retail".into(),
                    torrent_file: "No-Intro_-_Nintendo 64.torrent".into(),
                    file_id: 1,
                },
                RomRecord {
                    title: "Mario Kart 64 (USA).z64".into(),
                    console: "Nintendo 64".into(),
                    source: "No-Intro".into(),
                    variant: "Retail".into(),
                    torrent_file: "No-Intro_-_Nintendo 64.torrent".into(),
                    file_id: 2,
                },
            ],
            10,
            None,
        )
        .unwrap();
        db
    }

    fn continue_item() -> ContinueItem {
        ContinueItem {
            id: "movie:1".into(),
            kind: "movie".into(),
            key: "1".into(),
            title: "The Mario Movie".into(),
            subtitle: "2023".into(),
            poster: String::new(),
            position_ms: 600_000,
            duration_ms: 5_400_000,
            payload: serde_json::json!({}),
            updated_at: 1.0,
        }
    }

    fn download() -> DownloadItem {
        DownloadItem {
            id: "dl-1".into(),
            url: "https://example.test/mario.nsp".into(),
            filename: "mario.nsp".into(),
            dest_path: "C:/dl/mario.nsp".into(),
            category: "minerva_torrent".into(),
            status: DownloadStatus::Completed,
            total_bytes: 10,
            downloaded_bytes: 10,
            speed_bps: 0,
            error: None,
            created_at: 1,
            completed_at: Some(2),
            title: "Mario Tennis".into(),
            file_id: None,
        }
    }

    #[test]
    fn clean_query_matches_upstream_behaviour() {
        assert_eq!(clean_query("  \"super   mario 64\". "), "super mario 64");
        assert_eq!(clean_query("   "), "");
        assert_eq!(clean_query("(zelda)"), "zelda");
    }

    #[test]
    fn federated_search_groups_and_respects_categories() {
        let db = db();
        let lib = library();
        let index = LocalIndex { db: Some(&db), music: &lib, continue_items: vec![continue_item()], downloads: vec![download()] };
        let cats = SailseekCategories::default();
        let hits = index.search("mario", 30, &cats);
        assert_eq!(hits.iter().map(|h| h.category).collect::<Vec<_>>(), vec!["movies", "roms", "roms", "downloads"]);
        assert_eq!(hits[0].title, "The Mario Movie");
        // ROM rows are ordered by insertion id, which the build SQL produces in title order.
        assert_eq!(hits[1].target, SailseekTarget::Minerva { title: "Mario Kart 64 (USA).z64".into(), console: "Nintendo 64".into(), source: "No-Intro".into() });
        assert!(hits[1].subtitle.contains("Nintendo 64"));
        assert_eq!(hits[2].title, "Super Mario 64 (USA).z64");

        // Limit is honoured across categories.
        let limited = index.search("mario", 2, &cats);
        assert_eq!(limited.len(), 2);

        // Disabling categories removes their results.
        let mut cats = SailseekCategories::default();
        cats.set("roms", false);
        cats.set("downloads", false);
        let hits = index.search("mario", 30, &cats);
        assert_eq!(hits.iter().map(|h| h.category).collect::<Vec<_>>(), vec!["movies"]);

        // Music search.
        let hits = index.search("blue monday", 30, &SailseekCategories::default());
        assert_eq!(hits.len(), 1);
        assert_eq!(hits[0].category, "music");
        assert!(hits[0].subtitle.contains("New Order"));

        assert!(index.search("  ", 30, &cats).is_empty());
        assert!(index.search("no such thing", 30, &SailseekCategories::default()).is_empty());
    }

    #[test]
    fn categories_map_roundtrips_through_settings() {
        let mut settings = Settings::default();
        let mut cats = SailseekCategories::from_settings(&settings);
        assert!(cats.enabled("roms") && cats.enabled("music") && cats.enabled("downloads"));
        cats.set("books", false);
        cats.set("roms", false);
        settings.sailseek_categories = cats.to_map();
        let restored = SailseekCategories::from_settings(&settings);
        assert_eq!(restored, cats);
        assert!(!restored.enabled("books"));
        assert!(!restored.enabled("roms"));
        assert!(restored.enabled("tv"));
    }

    #[test]
    fn search_history_dedupes_and_caps() {
        let dir = std::env::temp_dir().join(format!("pirachest-history-{}", std::process::id()));
        let paths = Paths { app_data_dir: dir.clone() };
        clear_search_history(&paths);
        for i in 0..25 {
            push_search_history(&paths, &format!("query {i}"));
        }
        push_search_history(&paths, "QUERY 10");
        let list = load_search_history(&paths);
        assert_eq!(list.len(), HISTORY_LIMIT);
        assert_eq!(list[0], "QUERY 10");
        assert_eq!(list.iter().filter(|s| s.eq_ignore_ascii_case("query 10")).count(), 1);
        clear_search_history(&paths);
        assert!(load_search_history(&paths).is_empty());
        let _ = std::fs::remove_dir_all(&dir);
    }
}
