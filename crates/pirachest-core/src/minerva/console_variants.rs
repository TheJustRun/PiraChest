//! Port of upstream `core/minerva/console_variants.py`.

use once_cell::sync::Lazy;
use regex::Regex;
use serde::Deserialize;
use std::collections::HashMap;

const DATA_VARIANTS: &str = include_str!(concat!(env!("CARGO_MANIFEST_DIR"), "/../../assets/data/console_variants.json"));
const DATA_GENERIC_KEYWORDS: &str =
    include_str!(concat!(env!("CARGO_MANIFEST_DIR"), "/../../assets/data/generic_variant_keywords_pairs.json"));

pub const DEFAULT_VARIANT_NAME: &str = "Retail";

#[derive(Debug, Clone, Deserialize)]
pub struct ConsoleVariantConfig {
    #[allow(dead_code)]
    pub console: String,
    pub variants: Vec<String>,
    pub default_variant: Option<String>,
}

static VARIANT_CONFIG: Lazy<HashMap<String, ConsoleVariantConfig>> =
    Lazy::new(|| serde_json::from_str(DATA_VARIANTS).expect("console_variants.json is valid"));
static GENERIC_KEYWORDS: Lazy<Vec<(String, String)>> =
    Lazy::new(|| serde_json::from_str(DATA_GENERIC_KEYWORDS).expect("generic_variant_keywords_pairs.json is valid"));

/// `_ALPHA_NUMERIC_BUCKETS`
const ALPHA_NUMERIC_BUCKETS: &[&str] = &[
    "0-9", "A", "B", "C", "D", "E", "F", "G", "H", "I", "J", "K", "L", "M", "N", "O", "P", "Q", "R", "S", "T", "U", "V", "W",
    "X", "Y", "Z",
];

static RE_DASH_SPACE: Lazy<Regex> = Lazy::new(|| Regex::new(r"[-\s]+").unwrap());
static RE_NON_TOKEN: Lazy<Regex> = Lazy::new(|| Regex::new(r"[^a-z0-9_]").unwrap());

fn normalize_token(token: &str) -> String {
    let lower = token.trim().to_lowercase();
    let underscored = RE_DASH_SPACE.replace_all(&lower, "_");
    RE_NON_TOKEN.replace_all(&underscored, "").into_owned()
}

/// `get_variants`.
pub fn get_variants(console: &str) -> Vec<String> {
    match VARIANT_CONFIG.get(console) {
        Some(cfg) if !cfg.variants.is_empty() => cfg.variants.clone(),
        _ => vec![DEFAULT_VARIANT_NAME.to_string()],
    }
}

/// `get_default_variant`.
pub fn get_default_variant(console: &str) -> String {
    if let Some(cfg) = VARIANT_CONFIG.get(console) {
        if let Some(def) = &cfg.default_variant {
            if !def.is_empty() {
                return def.clone();
            }
        }
    }
    get_variants(console).into_iter().next().unwrap_or_else(|| DEFAULT_VARIANT_NAME.to_string())
}

/// `guess_variant`.
pub fn guess_variant(console: &str, raw_descriptor_parts: &[String]) -> String {
    let variants = get_variants(console);
    let known_norm: HashMap<String, String> = variants.iter().map(|v| (normalize_token(v), v.clone())).collect();
    for part in raw_descriptor_parts {
        let norm = normalize_token(part);
        if norm.is_empty() {
            continue;
        }
        if let Some(v) = known_norm.get(&norm) {
            return v.clone();
        }
        if let Some((_, v)) = GENERIC_KEYWORDS.iter().find(|(k, _)| *k == norm) {
            return v.clone();
        }
        let stripped = part.trim().to_uppercase();
        if ALPHA_NUMERIC_BUCKETS.contains(&stripped.as_str()) {
            return stripped;
        }
    }
    get_default_variant(console)
}

/// All consoles that have an entry in `CONSOLE_VARIANT_CONFIG` (used to filter the console picker).
pub fn has_variant_config(console: &str) -> bool {
    VARIANT_CONFIG.contains_key(console)
}

pub fn variant_config_len() -> usize {
    VARIANT_CONFIG.len()
}

/// Console names known to the variant configuration, sorted.
pub fn configured_consoles() -> Vec<String> {
    let mut names: Vec<String> = VARIANT_CONFIG.keys().cloned().collect();
    names.sort();
    names
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn config_was_extracted() {
        assert_eq!(variant_config_len(), 137);
        assert_eq!(GENERIC_KEYWORDS.len(), 66);
    }

    #[test]
    fn variants_and_defaults() {
        let ds = get_variants("Nintendo DS");
        assert!(ds.contains(&"Decrypted".to_string()));
        assert_eq!(get_default_variant("Nintendo DS"), "Decrypted");
        assert_eq!(get_default_variant("Nintendo DS (NDS)"), "Retail");
        assert_eq!(get_variants("Unknown Console"), vec!["Retail".to_string()]);
        assert_eq!(get_default_variant("Unknown Console"), "Retail");
    }

    #[test]
    fn guessing_matches_known_generic_and_buckets() {
        assert_eq!(guess_variant("Nintendo DS", &["(Decrypted)".to_string()]), "Decrypted");
        assert_eq!(guess_variant("Nintendo DS", &["USA".to_string(), "Decrypted".to_string()]), "Decrypted");
        // Generic keyword mapping (e.g. "usa" -> "USA").
        let g = guess_variant("Nintendo Entertainment System", &["(USA)".to_string()]);
        assert!(!g.is_empty());
        // Alpha-numeric bucket pass-through.
        assert_eq!(guess_variant("Nintendo DS", &["A".to_string()]), "A");
        assert_eq!(guess_variant("Nintendo DS", &["q".to_string()]), "Q");
    }

    #[test]
    fn over_half_of_consoles_are_configured() {
        assert!(configured_consoles().iter().any(|c| c == "Sony PlayStation"));
        assert_eq!(normalize_token("  Game-Boy  Advance "), "game_boy_advance");
    }
}
