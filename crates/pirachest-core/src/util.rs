//! Small shared helpers (formatting, time, percent-encoding, filename hygiene).

use std::time::{SystemTime, UNIX_EPOCH};

pub fn now_secs() -> i64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs() as i64).unwrap_or(0)
}

pub fn now_millis() -> i64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_millis() as i64).unwrap_or(0)
}

/// Port of `config.format_size` (`1.5 MB`, `2.0 GB`, ...).
pub fn format_size(n: f64) -> String {
    let mut n = n;
    for unit in ["B", "KB", "MB", "GB", "TB"] {
        if n.abs() < 1024.0 {
            return format!("{n:.1} {unit}");
        }
        n /= 1024.0;
    }
    format!("{n:.1} PB")
}

/// Compact `h:mm:ss` / `m:ss` formatting used across the UI.
pub fn format_duration(secs: u64) -> String {
    let h = secs / 3600;
    let m = (secs % 3600) / 60;
    let s = secs % 60;
    if h > 0 {
        format!("{h}:{m:02}:{s:02}")
    } else {
        format!("{m}:{s:02}")
    }
}

/// Percent-encode a URL path segment (RFC 3986 unreserved characters are kept).
pub fn percent_encode_segment(value: &str) -> String {
    let mut out = String::with_capacity(value.len());
    for b in value.bytes() {
        match b {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'-' | b'.' | b'_' | b'~' => out.push(b as char),
            _ => out.push_str(&format!("%{b:02X}")),
        }
    }
    out
}

/// Decode `%XX` sequences (used when reading torrent hrefs from the CDN listing).
pub fn percent_decode(value: &str) -> String {
    let bytes = value.as_bytes();
    let mut out: Vec<u8> = Vec::with_capacity(bytes.len());
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'%' && i + 2 < bytes.len() {
            let hi = (bytes[i + 1] as char).to_digit(16);
            let lo = (bytes[i + 2] as char).to_digit(16);
            if let (Some(hi), Some(lo)) = (hi, lo) {
                out.push((hi * 16 + lo) as u8);
                i += 3;
                continue;
            }
        }
        out.push(bytes[i]);
        i += 1;
    }
    String::from_utf8_lossy(&out).into_owned()
}

/// Make a string safe to use as a single file name on Windows, macOS and Linux.
pub fn sanitize_filename(name: &str, fallback: &str) -> String {
    let mut out: String = name
        .chars()
        .map(|c| match c {
            '<' | '>' | ':' | '"' | '/' | '\\' | '|' | '?' | '*' => '_',
            c if (c as u32) < 0x20 => '_',
            c => c,
        })
        .collect();
    out = out.trim().trim_end_matches(['.', ' ']).to_string();
    if out.is_empty() {
        out = fallback.to_string();
    }
    // Reserved DOS device names.
    let stem = out.split('.').next().unwrap_or("").to_ascii_uppercase();
    const RESERVED: &[&str] = &[
        "CON", "PRN", "AUX", "NUL", "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9", "LPT1",
        "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
    ];
    if RESERVED.contains(&stem.as_str()) {
        out.insert(0, '_');
    }
    out
}

/// File name from a URL path (query string and fragment stripped).
pub fn filename_from_url(url: &str) -> Option<String> {
    let without_frag = url.split('#').next().unwrap_or(url);
    let without_query = without_frag.split('?').next().unwrap_or(without_frag);
    // Only the URL path counts: "https://host/" has no file name.
    let after_scheme = match without_query.find("://") {
        Some(i) => &without_query[i + 3..],
        None => without_query,
    };
    let path = match after_scheme.find('/') {
        Some(i) => &after_scheme[i + 1..],
        None => "",
    };
    let trimmed = path.trim_end_matches('/');
    let last = trimmed.rsplit('/').next().unwrap_or("");
    if last.is_empty() {
        None
    } else {
        Some(percent_decode(last))
    }
}

/// Simple deterministic 64-bit FNV-1a hash (stable across runs and platforms).
pub fn fnv1a64(data: &[u8]) -> u64 {
    let mut hash: u64 = 0xcbf29ce484222325;
    for b in data {
        hash ^= *b as u64;
        hash = hash.wrapping_mul(0x100000001b3);
    }
    hash
}

pub fn hex64(value: u64) -> String {
    format!("{value:016x}")
}

pub fn slug_id(text: &str) -> String {
    let mut out = String::new();
    let mut last_dash = true;
    for c in text.chars() {
        if c.is_ascii_alphanumeric() {
            out.push(c.to_ascii_lowercase());
            last_dash = false;
        } else if !last_dash {
            out.push('-');
            last_dash = true;
        }
    }
    while out.ends_with('-') {
        out.pop();
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sizes_match_upstream_format() {
        assert_eq!(format_size(0.0), "0.0 B");
        assert_eq!(format_size(1536.0), "1.5 KB");
        assert_eq!(format_size(5.0 * 1024.0 * 1024.0 * 1024.0), "5.0 GB");
        assert_eq!(format_size(1024.0_f64.powi(6)), "1024.0 PB");
    }

    #[test]
    fn percent_roundtrip() {
        let encoded = percent_encode_segment("No-Intro - Nintendo DS (a+b).torrent");
        assert_eq!(encoded, "No-Intro%20-%20Nintendo%20DS%20%28a%2Bb%29.torrent");
        assert_eq!(percent_decode(&encoded), "No-Intro - Nintendo DS (a+b).torrent");
    }

    #[test]
    fn filename_extraction() {
        assert_eq!(filename_from_url("https://x.test/a/b/My%20File.zip?token=1#f").as_deref(), Some("My File.zip"));
        assert_eq!(filename_from_url("https://x.test/"), None);
    }

    #[test]
    fn filename_sanitising() {
        assert_eq!(sanitize_filename("a:b*c?.zip", "file"), "a_b_c_.zip");
        assert_eq!(sanitize_filename("CON.txt", "file"), "_CON.txt");
        assert_eq!(sanitize_filename("  ...  ", "file"), "file");
    }
}
