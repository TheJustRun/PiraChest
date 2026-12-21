//! "Continue watching" store (port of `ContinueStore` in upstream `config.py`).
//!
//! Stored as a JSON array in `config/pirachest_continue.json`: one entry per media item
//! with a playback position, capped at 30 entries, most recently updated first.

use crate::config::Paths;
use crate::util::now_millis;
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::path::PathBuf;

pub const CONTINUE_LIMIT: usize = 30;
pub const CONTINUE_COMPLETE_SLACK_MS: i64 = 5000;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct ContinueItem {
    pub id: String,
    pub kind: String,
    pub key: String,
    #[serde(default)]
    pub title: String,
    #[serde(default)]
    pub subtitle: String,
    #[serde(default)]
    pub poster: String,
    #[serde(default)]
    pub position_ms: i64,
    #[serde(default)]
    pub duration_ms: i64,
    #[serde(default)]
    pub payload: Value,
    #[serde(default)]
    pub updated_at: f64,
}

pub struct ContinueStore {
    path: PathBuf,
    items: Vec<ContinueItem>,
    loaded: bool,
}

impl ContinueStore {
    pub fn new(path: PathBuf) -> Self {
        Self { path, items: Vec::new(), loaded: false }
    }

    pub fn for_paths(paths: &Paths) -> Self {
        Self::new(paths.continue_file())
    }

    fn load(&mut self) {
        if self.loaded {
            return;
        }
        self.loaded = true;
        let Ok(text) = std::fs::read_to_string(&self.path) else { return };
        let Ok(entries) = serde_json::from_str::<Vec<Value>>(&text) else { return };
        for entry in entries {
            let Some(obj) = entry.as_object() else { continue };
            let id = obj.get("id").and_then(|v| v.as_str()).unwrap_or("");
            let kind = obj.get("kind").and_then(|v| v.as_str()).unwrap_or("");
            if id.is_empty() || kind.is_empty() {
                continue;
            }
            if let Ok(item) = serde_json::from_value::<ContinueItem>(entry.clone()) {
                self.upsert(item);
            }
        }
    }

    fn upsert(&mut self, item: ContinueItem) {
        if let Some(slot) = self.items.iter_mut().find(|i| i.id == item.id) {
            *slot = item;
        } else {
            self.items.push(item);
        }
    }

    /// Persist the list atomically (upstream debounces this by 2 s; we write immediately).
    pub fn flush(&mut self) -> std::io::Result<()> {
        self.load();
        if let Some(parent) = self.path.parent() {
            std::fs::create_dir_all(parent)?;
        }
        let mut sorted = self.items.clone();
        sorted.sort_by(|a, b| a.updated_at.partial_cmp(&b.updated_at).unwrap_or(std::cmp::Ordering::Equal));
        let payload = serde_json::to_string_pretty(&sorted).map_err(std::io::Error::other)?;
        let tmp = self.path.with_extension("json.tmp");
        std::fs::write(&tmp, payload)?;
        std::fs::rename(&tmp, &self.path)
    }

    /// Entries with a positive position, newest first, optionally limited to some kinds.
    pub fn items(&mut self, kinds: Option<&[&str]>) -> Vec<ContinueItem> {
        self.load();
        let mut rows: Vec<ContinueItem> = self
            .items
            .iter()
            .filter(|e| e.position_ms > 0 && kinds.map(|k| k.contains(&e.kind.as_str())).unwrap_or(true))
            .cloned()
            .collect();
        rows.sort_by(|a, b| b.updated_at.partial_cmp(&a.updated_at).unwrap_or(std::cmp::Ordering::Equal));
        rows
    }

    /// Stored position for `kind:key` (0 when absent).
    pub fn position(&mut self, item_id: &str) -> i64 {
        self.load();
        self.items.iter().find(|e| e.id == item_id).map(|e| e.position_ms.max(0)).unwrap_or(0)
    }

    /// Port of `ContinueStore.record`. Returns `true` when the stored state changed.
    pub fn record(&mut self, item: ContinueItem) -> bool {
        self.load();
        if item.kind.is_empty() || item.key.is_empty() {
            return false;
        }
        let position = item.position_ms.max(0);
        let duration = item.duration_ms.max(0);
        if position == 0 {
            return false;
        }
        let id = format!("{}:{}", item.kind, item.key);
        if duration > 0 && position >= duration - CONTINUE_COMPLETE_SLACK_MS {
            return self.remove(&id);
        }
        if let Some(prev) = self.items.iter().find(|e| e.id == id) {
            if prev.title == item.title
                && prev.subtitle == item.subtitle
                && prev.poster == item.poster
                && prev.position_ms == position
                && prev.duration_ms == duration
            {
                return false;
            }
        }
        let mut ts = now_millis() as f64 / 1000.0;
        let max_prev = self.items.iter().map(|e| e.updated_at).fold(f64::NEG_INFINITY, f64::max);
        if ts <= max_prev {
            // Preserve strict newest-first ordering when two records happen in the same millisecond.
            ts = max_prev + 0.001;
        }
        let entry = ContinueItem {
            id,
            kind: item.kind,
            key: item.key,
            title: item.title,
            subtitle: item.subtitle,
            poster: item.poster,
            position_ms: position,
            duration_ms: duration,
            payload: if item.payload.is_null() { Value::Object(Default::default()) } else { item.payload },
            updated_at: ts,
        };
        let entry_id = entry.id.clone();
        self.upsert(entry);
        if self.items.len() > CONTINUE_LIMIT {
            self.items.sort_by(|a, b| b.updated_at.partial_cmp(&a.updated_at).unwrap_or(std::cmp::Ordering::Equal));
            self.items.truncate(CONTINUE_LIMIT);
        }
        let _ = self.flush();
        let _ = entry_id;
        true
    }

    /// Port of `ContinueStore.remove`.
    pub fn remove(&mut self, item_id: &str) -> bool {
        self.load();
        let before = self.items.len();
        self.items.retain(|e| e.id != item_id);
        if self.items.len() == before {
            return false;
        }
        let _ = self.flush();
        true
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tmp_path(tag: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!("pirachest-continue-{tag}-{}", now_millis()));
        std::fs::create_dir_all(&dir).unwrap();
        dir.join("pirachest_continue.json")
    }

    fn item(kind: &str, key: &str, pos: i64, dur: i64) -> ContinueItem {
        ContinueItem {
            id: String::new(),
            kind: kind.into(),
            key: key.into(),
            title: format!("Title {key}"),
            subtitle: "Sub".into(),
            poster: String::new(),
            position_ms: pos,
            duration_ms: dur,
            payload: Value::Null,
            updated_at: 0.0,
        }
    }

    #[test]
    fn record_sort_cap_and_persistence() {
        let path = tmp_path("basic");
        let mut store = ContinueStore::new(path.clone());
        assert!(store.record(item("movie", "1", 60_000, 7_200_000)));
        assert!(store.record(item("episode", "2", 30_000, 2_700_000)));
        // identical record -> no change
        assert!(!store.record(item("episode", "2", 30_000, 2_700_000)));
        // zero position ignored
        assert!(!store.record(item("movie", "3", 0, 1000)));
        let rows = store.items(None);
        assert_eq!(rows.len(), 2);
        assert_eq!(rows[0].id, "episode:2", "most recently updated first");
        assert_eq!(rows[0].position_ms, 30_000);
        assert_eq!(rows[0].payload, serde_json::json!({}));
        assert_eq!(store.position("episode:2"), 30_000);
        assert_eq!(store.position("nope"), 0);

        // Finished items are removed (within 5 s of the end).
        assert!(store.record(item("movie", "1", 7_196_000, 7_200_000)));
        assert_eq!(store.position("movie:1"), 0);
        assert_eq!(store.items(Some(&["episode"])).len(), 1);

        // Reload from disk.
        let mut reloaded = ContinueStore::new(path.clone());
        assert_eq!(reloaded.items(None).len(), 1);
        assert_eq!(reloaded.items(None)[0].title, "Title 2");
        let _ = std::fs::remove_dir_all(path.parent().unwrap());
    }

    #[test]
    fn caps_at_thirty_entries() {
        let path = tmp_path("cap");
        let mut store = ContinueStore::new(path.clone());
        for i in 0..35 {
            assert!(store.record(item("movie", &i.to_string(), 1000, 0)));
        }
        assert_eq!(store.items(None).len(), CONTINUE_LIMIT);
        let _ = std::fs::remove_dir_all(path.parent().unwrap());
    }

    #[test]
    fn ignores_corrupt_file_and_keeps_working() {
        let path = tmp_path("corrupt");
        std::fs::write(&path, "{not a list").unwrap();
        let mut store = ContinueStore::new(path.clone());
        assert!(store.items(None).is_empty());
        assert!(store.record(item("movie", "x", 5000, 0)));
        assert_eq!(store.items(None).len(), 1);
        let _ = std::fs::remove_dir_all(path.parent().unwrap());
    }
}
