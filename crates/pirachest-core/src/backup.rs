//! Settings backup / restore (port of the settings-backup half of upstream `config.py`).
//!
//! Upstream also implements whole-app ZIP backups (`write_app_backup` with categories
//! settings/credentials/themes/library/youtube/other/downloads). This module ports the
//! settings snapshot format so backups written by either app can be restored by the other.

use crate::settings::{settings_backup_payload, Settings};
use crate::util::now_secs;
use serde_json::{Map, Value};
use std::path::Path;

pub const SETTINGS_BACKUP_FORMAT: &str = "pirachest-settings-backup";
pub const SETTINGS_BACKUP_VERSION: i64 = 1;
pub const MAX_BACKUP_BYTES: u64 = 4 * 1024 * 1024;
/// `_BACKUP_LOCAL_ONLY`: never exported to, or overwritten from, a backup.
pub const BACKUP_LOCAL_ONLY: &[&str] = &["experimental_acknowledged"];

#[derive(Debug, Clone, PartialEq, Eq, thiserror::Error)]
pub enum BackupError {
    #[error("could not read the backup file: {0}")]
    CannotRead(String),
    #[error("backup file is too large")]
    TooLarge,
    #[error("backup file is not valid JSON: {0}")]
    Invalid(String),
    #[error("backup file does not contain a JSON object")]
    NotObject,
    #[error("backup file does not contain any recognised settings")]
    NoSettings,
}

/// Build the snapshot written to a settings backup file.
pub fn backup_payload(settings: &Settings) -> Value {
    settings_backup_payload(settings)
}

/// Write a settings backup JSON file.
pub fn write_settings_backup(path: &Path, settings: &Settings) -> std::io::Result<()> {
    let payload = backup_payload(settings);
    let text = serde_json::to_string_pretty(&payload).map_err(std::io::Error::other)?;
    if let Some(parent) = path.parent() {
        if !parent.as_os_str().is_empty() {
            std::fs::create_dir_all(parent)?;
        }
    }
    std::fs::write(path, text)
}

/// Port of `load_settings_backup`. `current` supplies defaults for fields missing in the backup.
pub fn load_settings_backup(path: &Path, current: &Settings) -> Result<Settings, BackupError> {
    let meta = std::fs::metadata(path).map_err(|e| BackupError::CannotRead(e.to_string()))?;
    if meta.len() > MAX_BACKUP_BYTES {
        return Err(BackupError::TooLarge);
    }
    let text = std::fs::read_to_string(path).map_err(|e| BackupError::CannotRead(e.to_string()))?;
    let data: Value = serde_json::from_str(&text).map_err(|e| BackupError::Invalid(e.to_string()))?;
    let Value::Object(data) = data else { return Err(BackupError::NotObject) };
    let raw: Map<String, Value> = match data.get("settings") {
        Some(Value::Object(inner)) => inner.clone(),
        _ => data.clone(),
    };
    let known: Vec<&str> = Settings::known_keys().iter().copied().filter(|k| !BACKUP_LOCAL_ONLY.contains(k)).collect();
    let mut base: Map<String, Value> = match current.to_json() {
        Value::Object(m) => m,
        _ => Map::new(),
    };
    let mut recognised = 0usize;
    let mut probe = current.clone();
    for (key, value) in &raw {
        if !known.contains(&key.as_str()) {
            continue;
        }
        recognised += 1;
        // Only accept values that coerce to the field's type.
        if probe.set_json(key, value) {
            base.insert(key.clone(), value.clone());
        }
    }
    if recognised == 0 {
        return Err(BackupError::NoSettings);
    }
    Ok(Settings::from_value(&base))
}

/// Port of `apply_settings_backup`: copy non-local fields from `snapshot` into `current`.
/// Returns the number of changed fields. Caller is responsible for saving.
pub fn apply_settings_backup(current: &mut Settings, snapshot: &Settings) -> usize {
    let mut merged: Map<String, Value> = match current.to_json() {
        Value::Object(m) => m,
        _ => Map::new(),
    };
    let loaded: Map<String, Value> = match snapshot.to_json() {
        Value::Object(m) => m,
        _ => Map::new(),
    };
    let mut changed = 0usize;
    for (key, value) in &loaded {
        if BACKUP_LOCAL_ONLY.contains(&key.as_str()) {
            continue;
        }
        if merged.get(key) != Some(value) {
            merged.insert(key.clone(), value.clone());
            changed += 1;
        }
    }
    let mut next = Settings::from_value(&merged);
    next.experimental_acknowledged = current.experimental_acknowledged;
    if next.auto_install_games && !next.experimental_acknowledged {
        if next.auto_install_games != current.auto_install_games {
            changed += 1;
        }
        next.auto_install_games = false;
    }
    // Empty folder settings fall back to the defaults, like upstream.
    let paths = crate::config::Paths::detect();
    let defaults = Settings::default();
    macro_rules! fix_empty {
        ($($field:ident),*) => { $( if next.$field.trim().is_empty() { next.$field = defaults.$field.clone(); } )* };
    }
    fix_empty!(
        download_dir,
        download_dir_repacks,
        download_dir_minerva,
        download_dir_music,
        download_dir_anime,
        download_dir_youtube,
        download_dir_manga,
        download_dir_books,
        download_dir_tbhb
    );
    if next.download_dir.trim().is_empty() {
        next.download_dir = paths.download_root().to_string_lossy().into_owned();
    }
    next.experimental_acknowledged = current.experimental_acknowledged;
    *current = next;
    changed
}

/// Filename suggestion for a new backup.
pub fn suggested_backup_filename() -> String {
    format!("pirachest-settings-backup-{}.json", now_secs())
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn tmp(tag: &str) -> std::path::PathBuf {
        let dir = std::env::temp_dir().join(format!("pirachest-backup-{tag}-{}-{}", std::process::id(), now_secs()));
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn backup_roundtrip_restores_changed_fields_only() {
        let dir = tmp("roundtrip");
        let file = dir.join("backup.json");
        let mut original = Settings::default();
        original.theme_preset = Some("nord".into());
        original.http_connections = 12;
        original.background_image_blur = 20;
        original.experimental_acknowledged = true;
        original.auto_install_games = true;
        original.net.insert("proxy_host".into(), json!("127.0.0.1"));
        original.net.insert("proxy_pass".into(), json!("secret"));
        write_settings_backup(&file, &original).unwrap();

        let text: Value = serde_json::from_str(&std::fs::read_to_string(&file).unwrap()).unwrap();
        assert_eq!(text["format"], SETTINGS_BACKUP_FORMAT);
        assert_eq!(text["format_version"], SETTINGS_BACKUP_VERSION);
        assert_eq!(text["app"], "PiraChest");
        assert!(text["settings"]["net"].get("proxy_pass").is_none(), "secrets are stripped");
        assert!(text["settings"].get("experimental_acknowledged").is_none());

        let mut current = Settings::default();
        let snapshot = load_settings_backup(&file, &current).unwrap();
        assert_eq!(snapshot.theme_preset.as_deref(), Some("nord"));
        assert_eq!(snapshot.http_connections, 12);
        assert!(!snapshot.experimental_acknowledged, "local-only field never comes from the backup");

        current.http_connections = 4;
        let changed = apply_settings_backup(&mut current, &snapshot);
        assert!(changed >= 3, "changed={changed}");
        assert_eq!(current.theme_preset.as_deref(), Some("nord"));
        assert_eq!(current.http_connections, 12);
        assert_eq!(current.background_image_blur, 20);
        assert!(!current.auto_install_games, "auto install disabled without acknowledgement");
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn rejects_bad_backups() {
        let dir = tmp("bad");
        let current = Settings::default();
        // Not JSON
        let p = dir.join("bad.json");
        std::fs::write(&p, "{oops").unwrap();
        assert!(matches!(load_settings_backup(&p, &current), Err(BackupError::Invalid(_))));
        // Not an object
        let p = dir.join("array.json");
        std::fs::write(&p, "[1,2,3]").unwrap();
        assert!(matches!(load_settings_backup(&p, &current), Err(BackupError::NotObject)));
        // No recognised settings
        let p = dir.join("unknown.json");
        std::fs::write(&p, r#"{"settings":{"not_a_setting":1}}"#).unwrap();
        assert!(matches!(load_settings_backup(&p, &current), Err(BackupError::NoSettings)));
        // Unwrapped object without the settings envelope is accepted (upstream behaviour).
        let p = dir.join("flat.json");
        std::fs::write(&p, r#"{"http_connections": 7, "invalid_typed": "x", "torrent_port": "nope"}"#).unwrap();
        let snap = load_settings_backup(&p, &current).unwrap();
        assert_eq!(snap.http_connections, 7);
        assert_eq!(snap.torrent_port, 6881, "invalid value keeps the current default");
        // Missing file
        assert!(matches!(load_settings_backup(&dir.join("missing.json"), &current), Err(BackupError::CannotRead(_))));
        let _ = std::fs::remove_dir_all(&dir);
    }
}
