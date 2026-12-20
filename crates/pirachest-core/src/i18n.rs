//! Translations (port of upstream `core/translations.py`).
//!
//! The five upstream language files (en, de, es, ru, ar — 2216 keys each) are embedded in
//! the binary. Lookup falls back to English, and `{placeholder}` substitution mirrors
//! Python's `str.format(**kwargs)` (unsupported or missing fields return the raw string).

use once_cell::sync::Lazy;
use serde::Deserialize;
use std::collections::HashMap;

pub const FALLBACK_LANG: &str = "en";

macro_rules! lang_assets {
    ($( $code:literal => $file:literal ),* $(,)?) => {
        pub const LANG_FILES: &[(&str, &str)] = &[
            $( ($code, include_str!(concat!(env!("CARGO_MANIFEST_DIR"), "/../../assets/lang/", $file))), )*
        ];
    };
}

lang_assets! {
    "ar" => "ar.json",
    "de" => "de.json",
    "en" => "en.json",
    "es" => "es.json",
    "ru" => "ru.json",
}

#[derive(Debug, Deserialize)]
struct RawLang {
    #[serde(default)]
    _meta: Option<Meta>,
    #[serde(default)]
    strings: Option<HashMap<String, serde_json::Value>>,
    #[serde(flatten)]
    flat: HashMap<String, serde_json::Value>,
}

#[derive(Debug, Deserialize)]
struct Meta {
    #[serde(default)]
    display_name: Option<String>,
}

#[derive(Debug, Clone)]
pub struct LangTable {
    pub code: String,
    pub display_name: String,
    pub strings: HashMap<String, String>,
}

fn parse_lang(code: &str, raw: &str) -> LangTable {
    let parsed: RawLang = serde_json::from_str(raw).unwrap_or(RawLang { _meta: None, strings: None, flat: HashMap::new() });
    let mut strings: HashMap<String, String> = HashMap::new();
    let source = parsed.strings.unwrap_or(parsed.flat);
    for (k, v) in source {
        if let serde_json::Value::String(s) = v {
            if !s.trim().is_empty() {
                strings.insert(k, s);
            }
        }
    }
    let display_name = parsed
        ._meta
        .and_then(|m| m.display_name)
        .filter(|n| !n.trim().is_empty())
        .unwrap_or_else(|| code.to_string());
    LangTable { code: code.to_string(), display_name, strings }
}

static TABLES: Lazy<HashMap<String, LangTable>> = Lazy::new(|| {
    LANG_FILES.iter().map(|(code, raw)| ((*code).to_string(), parse_lang(code, raw))).collect()
});

/// Available languages as `(code, display_name)` sorted by code (upstream `available_languages`).
pub fn available_languages() -> Vec<(String, String)> {
    let mut list: Vec<(String, String)> = TABLES.iter().map(|(code, t)| (code.clone(), t.display_name.clone())).collect();
    list.sort_by(|a, b| a.0.cmp(&b.0));
    list
}

/// Map a configured language code onto an available language (unknown -> `en`).
pub fn resolve_language(requested: &str) -> String {
    if TABLES.contains_key(requested) { requested.to_string() } else { FALLBACK_LANG.to_string() }
}

/// Raw lookup with English fallback (upstream `_lookup`).
pub fn lookup(lang: &str, key: &str) -> Option<String> {
    let lang = resolve_language(lang);
    if let Some(v) = TABLES.get(&lang).and_then(|t| t.strings.get(key)) {
        return Some(v.clone());
    }
    if lang != FALLBACK_LANG {
        if let Some(v) = TABLES.get(FALLBACK_LANG).and_then(|t| t.strings.get(key)) {
            return Some(v.clone());
        }
    }
    None
}

/// `tr(key, default=None)` without format arguments.
pub fn tr(lang: &str, key: &str) -> String {
    lookup(lang, key).unwrap_or_else(|| key.to_string())
}

/// `tr(key, default=...)`.
pub fn tr_or(lang: &str, key: &str, default: &str) -> String {
    lookup(lang, key).unwrap_or_else(|| default.to_string())
}

/// `tr(key, **kwargs)`: missing keys fall back to `default` (or the key itself); format
/// failures return the unformatted text, like upstream's `_format`.
pub fn tr_with(lang: &str, key: &str, default: Option<&str>, kwargs: &[(&str, String)]) -> String {
    let text = match lookup(lang, key) {
        Some(t) => t,
        None => default.unwrap_or(key).to_string(),
    };
    format_text(&text, kwargs)
}

/// Python `str.format(**kwargs)` subset used by the language files.
pub fn format_text(text: &str, kwargs: &[(&str, String)]) -> String {
    if !text.contains('{') {
        return text.to_string();
    }
    let mut out = String::with_capacity(text.len());
    let chars: Vec<char> = text.chars().collect();
    let mut i = 0;
    while i < chars.len() {
        match chars[i] {
            '{' => {
                if i + 1 < chars.len() && chars[i + 1] == '{' {
                    out.push('{');
                    i += 2;
                    continue;
                }
                let Some(end_rel) = chars[i + 1..].iter().position(|c| *c == '}') else {
                    return text.to_string();
                };
                let field: String = chars[i + 1..i + 1 + end_rel].iter().collect();
                // Conversion / format spec / attribute / index access: upstream's safe
                // formatter rejects these, so keep the raw string.
                if field.contains('.') || field.contains('[') || field.contains(':') || field.contains('!') {
                    return text.to_string();
                }
                match kwargs.iter().find(|(k, _)| *k == field) {
                    Some((_, v)) => out.push_str(v),
                    None => return text.to_string(),
                }
                i = i + 1 + end_rel + 1;
            }
            '}' => {
                if i + 1 < chars.len() && chars[i + 1] == '}' {
                    out.push('}');
                    i += 2;
                    continue;
                }
                return text.to_string();
            }
            c => {
                out.push(c);
                i += 1;
            }
        }
    }
    out
}

/// Number of keys in a language table (diagnostics/tests).
pub fn key_count(lang: &str) -> usize {
    TABLES.get(lang).map(|t| t.strings.len()).unwrap_or(0)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn loads_all_five_upstream_languages() {
        let langs = available_languages();
        assert_eq!(
            langs,
            vec![
                ("ar".to_string(), "العربية".to_string()),
                ("de".to_string(), "Deutsch".to_string()),
                ("en".to_string(), "English".to_string()),
                ("es".to_string(), "Español".to_string()),
                ("ru".to_string(), "Русский".to_string()),
            ]
        );
        for (code, _) in &langs {
            assert_eq!(key_count(code), 2216, "{code} key count");
        }
    }

    #[test]
    fn lookups_fall_back_to_english_and_key() {
        assert_eq!(tr("en", "nav.home"), "Home");
        assert_eq!(tr("de", "nav.home"), "Startseite");
        assert_eq!(tr("xx", "nav.home"), "Home");
        assert_eq!(tr("en", "does.not.exist"), "does.not.exist");
        assert_eq!(tr_or("en", "does.not.exist", "Fallback"), "Fallback");
        assert_eq!(resolve_language("fr"), "en");
        assert_eq!(resolve_language("ru"), "ru");
    }

    #[test]
    fn formatting_matches_python_semantics() {
        let kw = [("name", "World".to_string()), ("n", "3".to_string())];
        assert_eq!(format_text("Hello {name}!", &kw), "Hello World!");
        assert_eq!(format_text("{{literal}} {n}", &kw), "{literal} 3");
        assert_eq!(format_text("Missing {other}", &kw), "Missing {other}");
        assert_eq!(format_text("Broken {name", &kw), "Broken {name");
        assert_eq!(format_text("Attribute {a.b}", &[("a", "x".to_string())]), "Attribute {a.b}");
        assert_eq!(format_text("plain", &kw), "plain");
    }

    #[test]
    fn placeholder_keys_really_substitute() {
        // Every key whose placeholders are all plain names must substitute completely when
        // those names are supplied. (Keys with format specs, attribute access or escaped
        // braces are intentionally left untouched by the safe formatter.)
        let table = TABLES.get("en").unwrap();
        let mut tested = 0;
        for (key, value) in table.strings.iter() {
            if !value.contains('{') {
                continue;
            }
            let chars: Vec<char> = value.chars().collect();
            let mut names: Vec<String> = Vec::new();
            let mut i = 0;
            let mut plain = true;
            let mut has_placeholder = false;
            while i < chars.len() {
                match chars[i] {
                    '{' => {
                        if i + 1 < chars.len() && chars[i + 1] == '{' {
                            plain = false;
                            break;
                        }
                        let Some(end_rel) = chars[i + 1..].iter().position(|c| *c == '}') else {
                            plain = false;
                            break;
                        };
                        let field: String = chars[i + 1..i + 1 + end_rel].iter().collect();
                        if field.is_empty()
                            || field.contains('.')
                            || field.contains('[')
                            || field.contains(':')
                            || field.contains('!')
                            || field.contains('{')
                        {
                            plain = false;
                            break;
                        }
                        has_placeholder = true;
                        if !names.contains(&field) {
                            names.push(field);
                        }
                        i = i + 1 + end_rel + 1;
                    }
                    '}' => {
                        // Escaped or stray closing braces are not plain placeholders.
                        plain = false;
                        break;
                    }
                    _ => i += 1,
                }
            }
            if !plain || !has_placeholder {
                continue;
            }
            let args: Vec<(&str, String)> = names.iter().map(|n| (n.as_str(), "X".to_string())).collect();
            let rendered = tr_with("en", key, None, &args);
            assert!(!rendered.contains('{') && !rendered.contains('}'), "{key} -> {rendered}");
            assert_ne!(rendered, *value, "{key} should have substituted: {value}");
            tested += 1;
        }
        assert!(tested > 20, "expected many fully-substitutable keys, got {tested}");
    }
}
