//! Port of upstream `core/minerva/console_mapper.py` (v1.1.3-stable-chads).
//!
//! The lookup tables are generated from the Python source by `tools/extract_data.mjs`
//! into `assets/data/*.json` and embedded here.

use once_cell::sync::Lazy;
use regex::Regex;
use std::collections::{BTreeMap, HashMap, HashSet};

const DATA_CANONICAL: &str = include_str!(concat!(env!("CARGO_MANIFEST_DIR"), "/../../assets/data/console_canonical.json"));
const DATA_PROVIDERS: &str = include_str!(concat!(env!("CARGO_MANIFEST_DIR"), "/../../assets/data/known_providers_pairs.json"));
const DATA_DB_MAPPERS: &str = include_str!(concat!(env!("CARGO_MANIFEST_DIR"), "/../../assets/data/db_console_mappers.json"));
const DATA_NON_GAME_PREFIXES: &str = include_str!(concat!(env!("CARGO_MANIFEST_DIR"), "/../../assets/data/non_game_prefixes.json"));
const DATA_NON_GAME_SUBSTRINGS: &str = include_str!(concat!(env!("CARGO_MANIFEST_DIR"), "/../../assets/data/non_game_substrings.json"));

static CONSOLE_CANONICAL: Lazy<HashMap<String, String>> = Lazy::new(|| {
    serde_json::from_str(DATA_CANONICAL).expect("console_canonical.json is valid")
});
static KNOWN_PROVIDERS: Lazy<Vec<(String, String)>> = Lazy::new(|| {
    serde_json::from_str(DATA_PROVIDERS).expect("known_providers_pairs.json is valid")
});
static DB_CONSOLE_MAPPERS: Lazy<HashMap<String, String>> = Lazy::new(|| {
    serde_json::from_str(DATA_DB_MAPPERS).expect("db_console_mappers.json is valid")
});
static NON_GAME_PREFIXES: Lazy<Vec<String>> = Lazy::new(|| {
    serde_json::from_str(DATA_NON_GAME_PREFIXES).expect("non_game_prefixes.json is valid")
});
static NON_GAME_SUBSTRINGS: Lazy<Vec<String>> = Lazy::new(|| {
    serde_json::from_str(DATA_NON_GAME_SUBSTRINGS).expect("non_game_substrings.json is valid")
});

static RE_DASH_SPACE: Lazy<Regex> = Lazy::new(|| Regex::new(r"[-\s]+").unwrap());
static RE_NON_TOKEN: Lazy<Regex> = Lazy::new(|| Regex::new(r"[^a-z0-9_]").unwrap());

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Classification {
    pub provider: String,
    pub console: String,
    pub variant_parts: Vec<String>,
}

fn normalize_token(token: &str) -> String {
    let lower = token.trim().to_lowercase();
    let underscored = RE_DASH_SPACE.replace_all(&lower, "_");
    RE_NON_TOKEN.replace_all(&underscored, "").into_owned()
}

fn extract_provider(raw: &str) -> String {
    let token = normalize_token(raw);
    for (key, value) in KNOWN_PROVIDERS.iter() {
        if *key == token {
            return value.clone();
        }
    }
    for (key, value) in KNOWN_PROVIDERS.iter() {
        if token.contains(key.as_str()) || key.contains(token.as_str()) {
            return value.clone();
        }
    }
    "Unknown".to_string()
}

/// Python's `str.title()`: uppercase letters that follow a non-cased character, lowercase the rest.
fn py_title(text: &str) -> String {
    let mut out = String::with_capacity(text.len());
    let mut prev_cased = false;
    for ch in text.chars() {
        if ch.is_alphabetic() {
            if prev_cased {
                for lc in ch.to_lowercase() {
                    out.push(lc);
                }
            } else {
                for uc in ch.to_uppercase() {
                    out.push(uc);
                }
            }
            prev_cased = true;
        } else {
            out.push(ch);
            prev_cased = false;
        }
    }
    out
}

fn looks_like_non_game(raw_parts: &[String]) -> bool {
    let combined = py_title(&raw_parts.join(" "));
    if NON_GAME_PREFIXES.iter().any(|p| combined.contains(p.as_str())) {
        return true;
    }
    let combined_lower = combined.to_lowercase();
    NON_GAME_SUBSTRINGS.iter().any(|s| combined_lower.contains(s.as_str()))
}

const STRIPPABLE_PREFIXES: &[&str] = &["Non Redump", "Unofficial", "Source Code"];

fn leftover_variant_parts(console_parts: &[String], indices: &HashSet<usize>, min_idx: usize, console_display: &str) -> Vec<String> {
    let console_words: HashSet<String> = console_display.to_lowercase().split_whitespace().map(String::from).collect();
    let mut leftover = Vec::new();
    for (i, p) in console_parts.iter().enumerate() {
        if indices.contains(&i) {
            continue;
        }
        if i < min_idx {
            continue;
        }
        let all_match = p
            .to_lowercase()
            .split_whitespace()
            .filter(|w| w.chars().all(|c| c.is_alphabetic()))
            .all(|w| console_words.contains(w));
        if all_match {
            continue;
        }
        leftover.push(p.clone());
    }
    leftover
}

/// Port of `classify_torrent_name`.
pub fn classify_torrent_name(torrent_name: &str) -> Classification {
    let mut name = torrent_name;
    if let Some(stripped) = name.strip_suffix(".torrent") {
        name = stripped;
    }
    let mut parts: Vec<String> = name.split("_-_").map(|p| p.trim().to_string()).collect();
    if let Some(first) = parts.first() {
        let lower = first.to_lowercase();
        if lower.contains("minerva") && lower.contains("myrient") {
            parts.remove(0);
        }
    }
    if parts.is_empty() {
        return Classification { provider: "Unknown".into(), console: "Unknown".into(), variant_parts: Vec::new() };
    }
    let provider = extract_provider(&parts[0]);
    let mut console_parts: Vec<String> = parts[1..].to_vec();
    while let Some(first) = console_parts.first() {
        if STRIPPABLE_PREFIXES.contains(&first.as_str()) {
            console_parts.remove(0);
        } else {
            break;
        }
    }
    if console_parts.is_empty() {
        let console = if provider != "Unknown" { provider.clone() } else { "Unknown".into() };
        return Classification { provider, console, variant_parts: Vec::new() };
    }
    if looks_like_non_game(&console_parts) {
        let combined = py_title(&console_parts.join(" "));
        return Classification { provider, console: combined, variant_parts: console_parts };
    }

    // (original part index, subtoken)
    let mut expanded: Vec<(usize, String)> = Vec::new();
    for (orig_idx, part) in console_parts.iter().enumerate() {
        for subtoken in normalize_token(part).split('_') {
            if !subtoken.is_empty() {
                expanded.push((orig_idx, subtoken.to_string()));
            }
        }
    }

    let match_from_expanded = |min_start: usize, max_end: usize| -> (Option<String>, HashSet<usize>) {
        let mut candidates: Vec<(usize, usize, String, HashSet<usize>)> = Vec::new();
        if max_end <= min_start {
            return (None, HashSet::new());
        }
        let max_len = (max_end - min_start).min(3);
        for length in (2..=max_len).rev() {
            for start in min_start..=(max_end - length) {
                let slice = &expanded[start..start + length];
                let candidate = slice.iter().map(|t| t.1.as_str()).collect::<Vec<_>>().join("_");
                if CONSOLE_CANONICAL.contains_key(&candidate) {
                    let indices: HashSet<usize> = slice.iter().map(|t| t.0).collect();
                    candidates.push((length, start, candidate, indices));
                }
            }
        }
        for start in min_start..max_end {
            let tok = &expanded[start].1;
            if CONSOLE_CANONICAL.contains_key(tok) {
                candidates.push((1, start, tok.clone(), HashSet::from([expanded[start].0])));
            }
        }
        match candidates.into_iter().max_by_key(|c| (c.0, c.1)) {
            Some((_, _, key, indices)) => (Some(key), indices),
            None => (None, HashSet::new()),
        }
    };

    let (mut key, mut indices) = match_from_expanded(0, expanded.len());
    if key.is_none() {
        for strip_count in 1..expanded.len() {
            let (k, idx) = match_from_expanded(0, expanded.len() - strip_count);
            if k.is_some() {
                key = k;
                indices = idx;
                break;
            }
        }
    }
    if let Some(key) = key {
        let console_display = CONSOLE_CANONICAL.get(&key).cloned().unwrap_or(key);
        let min_idx = indices.iter().copied().min().unwrap_or(0);
        let variant_parts = leftover_variant_parts(&console_parts, &indices, min_idx, &console_display);
        return Classification { provider, console: console_display, variant_parts };
    }

    let combined = console_parts.iter().map(|p| normalize_token(p)).collect::<Vec<_>>().join("_");
    let console = py_title(&combined.replace('_', " "));
    let variant_parts = if console_parts.len() > 1 { console_parts[1..].to_vec() } else { Vec::new() };
    Classification { provider, console, variant_parts }
}

/// Port of `_normalize_db_console`.
pub fn normalize_db_console(raw: &str) -> String {
    if raw.is_empty() {
        return "Unknown".into();
    }
    if let Some(mapped) = DB_CONSOLE_MAPPERS.get(raw) {
        return mapped.clone();
    }
    if raw.starts_with("Nintendo Wii_(Digital)") || raw.starts_with("Nintendo Wii Nkit") {
        return "Nintendo Wii".into();
    }
    if raw.starts_with("Nintendo Wii_U_Wux") || raw == "Nintendo Wii_U Wux" || raw.starts_with("Nintendo Wii_U_(Digital)") {
        return "Nintendo Wii U".into();
    }
    if raw.starts_with("Nintendo Wii_(Split_Dlc)") || raw.starts_with("Nintendo Wii") {
        return "Nintendo Wii".into();
    }
    if raw.starts_with("Nintendo Nintendo ") {
        // Upstream inspects the remainder (music tracks / sdks / misc / wallpapers / kiosk
        // video / courses / warc) but every branch returns "Nintendo Wii".
        return "Nintendo Wii".into();
    }
    if raw == "Atari" || raw == "Sega" || raw.starts_with("Non Redump Sega") || raw.contains("Sega Prologue") {
        return if raw == "Atari" { "Atari".into() } else { "Sega".into() };
    }
    if raw.contains("Namco Sega Nintendo") {
        return "Multi".into();
    }
    match raw {
        "Nec" => return "NEC PC Engine and TurboGrafx-16".into(),
        "Sharp" => return "Sharp X68000".into(),
        "Sony" => return "Sony PlayStation".into(),
        "Commodore" => return "Commodore Amiga".into(),
        "Ibm" => return "IBM PC Compatible".into(),
        "Watara" => return "Watara Supervision".into(),
        "Microsoft" => return "Microsoft Xbox".into(),
        "Sinclair" => return "Sinclair".into(),
        "Snk" => return "SNK Neo Geo".into(),
        "Bandai" => return "Bandai WonderSwan".into(),
        "Texas Instruments" => return "TI-99/4A".into(),
        _ => {}
    }
    if raw.starts_with("Apple ") && raw != "Apple Macintosh" && !raw.contains("Ii") && !raw.contains("Iigs") {
        return "Apple II".into();
    }
    if raw.starts_with("NEC PC-FX") {
        return "NEC PC-FX".into();
    }
    if raw.starts_with("NEC PC-E") {
        return "NEC PC-E".into();
    }
    if raw.starts_with("NEC PC-") {
        return "NEC PC-9801".into();
    }
    if raw.contains("Sega Mega-CD") && !raw.contains('3') {
        return "Sega Mega-CD".into();
    }
    if raw.contains("Sega Naomi") {
        return "Sega NAOMI Arcade System".into();
    }
    if raw.contains("Sega SG-1000 and SC-3000") {
        return "Sega SG-1000 and SC-3000".into();
    }
    if raw.contains("Casio Loopy") {
        return "Casio Loopy".into();
    }
    if raw.contains("Commodore Amiga_(") {
        return "Commodore Amiga".into();
    }
    if raw.contains("Sharp X68000_(") || raw.contains("Sharp X1_(") {
        return "Sharp X68000".into();
    }
    if raw.starts_with("IBM PC Compatible ") && raw != "IBM PC Compatible" {
        return "IBM PC Compatible".into();
    }
    raw.to_string()
}

/// Canonical console names (values of `_CONSOLE_CANONICAL`), used by the indexer.
pub fn canonical_console_names() -> Vec<String> {
    let mut set: BTreeMap<String, ()> = BTreeMap::new();
    for v in CONSOLE_CANONICAL.values() {
        set.insert(v.clone(), ());
    }
    set.into_keys().collect()
}

pub fn canonical_console_count() -> usize {
    CONSOLE_CANONICAL.len()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn tables_were_extracted() {
        assert_eq!(CONSOLE_CANONICAL.len(), 217);
        assert_eq!(KNOWN_PROVIDERS.len(), 23);
        assert_eq!(DB_CONSOLE_MAPPERS.len(), 133);
        assert_eq!(NON_GAME_PREFIXES.len(), 70);
        assert_eq!(NON_GAME_SUBSTRINGS.len(), 46);
    }

    #[test]
    fn title_casing_matches_python() {
        assert_eq!(py_title("source code"), "Source Code");
        assert_eq!(py_title("hello WORLD-foo"), "Hello World-Foo");
        assert_eq!(py_title("don't stop"), "Don'T Stop");
    }

    #[test]
    fn classifies_typical_torrent_names() {
        let c = classify_torrent_name("No-Intro_-_Nintendo DS (NDS)_-_(Decrypted).torrent");
        assert_eq!(c.provider, "No-Intro");
        assert_eq!(c.console, "Nintendo DS");
        // Upstream's leftover rule ignores parenthesised parts (no alphabetic words), so
        // the variant descriptor is dropped here; "Nintendo DS" defaults to "Decrypted".
        assert!(c.variant_parts.is_empty());

        let c = classify_torrent_name("Minerva - Myrient_-_Redump_-_Sony PlayStation_-_USA");
        assert_eq!(c.provider, "Redump");
        assert_eq!(c.console, "Sony PlayStation");

        let c = classify_torrent_name("No-Intro_-_Nintendo Entertainment System (NES)_-_(USA)");
        assert_eq!(c.console, "Nintendo Entertainment System");

        let c = classify_torrent_name("Redump_-_Sega_-_Saturn");
        assert_eq!(c.console, "Sega Saturn");

        let c = classify_torrent_name("No-Intro_-_Nintendo Game Boy Advance (GBA)");
        // Longest match of up to 3 subtokens wins; "game_boy_advance" maps to the
        // canonical display name "Nintendo Game Boy Advance".
        assert_eq!(c.console, "Nintendo Game Boy Advance");
    }

    #[test]
    fn strips_minerva_myrient_prefix_and_non_game() {
        let c = classify_torrent_name("Minerva - Myrient_-_No-Intro_-_Source Code_-_Nintendo DS");
        // "Source Code" is stripped before matching, then "Nintendo DS" matches.
        assert_eq!(c.console, "Nintendo DS");
        assert!(c.provider == "No-Intro");

        // Non-game torrents keep the title-cased joined parts as their "console".
        let c = classify_torrent_name("Redump_-_Sony PlayStation_-_Manuals");
        assert_eq!(c.console, "Sony Playstation Manuals");
        assert_eq!(c.variant_parts, vec!["Sony PlayStation", "Manuals"]);
    }

    #[test]
    fn providers_are_normalised() {
        assert_eq!(extract_provider("no-intro"), "No-Intro");
        assert_eq!(extract_provider("No Intro"), "No-Intro");
        assert_eq!(extract_provider("TOSEC-ISO"), "TOSEC-ISO");
        assert_eq!(extract_provider("TOSEC"), "TOSEC");
        assert_eq!(extract_provider("Some Random Group"), "Unknown");
    }

    #[test]
    fn db_console_mapping() {
        assert_eq!(normalize_db_console("Nintendo Wii_(Digital)"), "Nintendo Wii");
        assert_eq!(normalize_db_console("Nintendo Wii_U_Wux"), "Nintendo Wii U");
        assert_eq!(normalize_db_console("Nintendo Wii Nkit Rvz"), "Nintendo Wii");
        assert_eq!(normalize_db_console("Nec"), "NEC PC Engine and TurboGrafx-16");
        assert_eq!(normalize_db_console("Sony"), "Sony PlayStation");
        assert_eq!(normalize_db_console("Namco Sega Nintendo"), "Multi");
        assert_eq!(normalize_db_console("Apple II"), "Apple II");
        assert_eq!(normalize_db_console("NEC PC-8801"), "NEC PC-8801");
        assert_eq!(normalize_db_console("Sega Mega-CD 32X"), "Sega Mega-CD 32X");
        assert_eq!(normalize_db_console("Sega Mega-CD"), "Sega Mega-CD");
        assert_eq!(normalize_db_console("Nintendo DS"), "Nintendo DS");
        assert_eq!(normalize_db_console(""), "Unknown");
        assert_eq!(normalize_db_console("Some New Console"), "Some New Console");
    }
}
