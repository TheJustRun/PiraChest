//! Index sync for Minerva (port of upstream `core/minerva/indexer.py`).
//!
//! Downloads the `Caprico1/Minerva-archive-ids` repository ZIP, streams the markdown ID
//! tables (`|file_id|path|`) through the console classifier and swaps the SQLite index.
//! A SHA check against the GitHub API makes repeat syncs a no-op when nothing changed.

use super::console_mapper::{canonical_console_names, classify_torrent_name, normalize_db_console};
use super::console_variants::guess_variant;
use super::database::{Database, RomRecord};
use crate::config::CDN_BASE;
use crate::util::percent_decode;
use anyhow::{anyhow, bail, Context, Result};
use once_cell::sync::Lazy;
use regex::Regex;
use std::collections::HashMap;
use std::io::{Cursor, Read};
use std::time::Duration;

pub const INDEX_ZIP_URL: &str = "https://github.com/Caprico1/Minerva-archive-ids/archive/refs/heads/main.zip";
pub const SHA_URL: &str = "https://api.github.com/repos/Caprico1/Minerva-archive-ids/commits/main";
const USER_AGENT: &str = "Mozilla/5.0";

/// Providers whose tables are not indexed (same list as upstream `_SKIP_PROVIDERS`).
pub const SKIP_PROVIDERS: &[&str] = &[
    "bitsavers", "Internet Archive", "Laserdisc Collection", "Hardware Target Game Database", "Total DOS Collection",
    "Touhou Project Collection", "eXo", "Exo", "Eggman's Arcade Repository", "Lost Level", "Outliers", "Miscellaneous",
    "T-En Collection", "RetroAchievements", "MAME", "HBMAME", "FinalBurn Neo",
];
const BARE_BRAND_PROVIDERS: &[&str] = &["TOSEC", "TOSEC-ISO", "TOSEC-PIX"];

static RE_TORRENT_HREF: Lazy<Regex> = Lazy::new(|| Regex::new(r#"(?i)href="([^"]+\.torrent)""#).unwrap());
static RE_NON_ALNUM: Lazy<Regex> = Lazy::new(|| Regex::new(r"[\W_]+").unwrap());

/// `network.cdn_base.rstrip("/") + "/"`.
pub fn torrents_url() -> String {
    format!("{}/", CDN_BASE.trim_end_matches('/'))
}

/// Direct CDN URL for a torrent file name (as stored in the index).
pub fn torrent_url(torrent_file: &str) -> String {
    format!("{}/{}", CDN_BASE.trim_end_matches('/'), crate::util::percent_encode_segment(torrent_file))
}

/// `_torrent_key`: lower-cased alphanumeric-only key used to match index spellings to CDN names.
pub fn torrent_key(name: &str) -> String {
    let base = name.strip_suffix(".torrent").unwrap_or(name);
    RE_NON_ALNUM.replace_all(&base.to_lowercase(), "").into_owned()
}

/// Parse the CDN directory listing HTML into `torrent_key -> real file name`.
pub fn parse_torrent_listing(html: &str) -> HashMap<String, String> {
    let mut out = HashMap::new();
    for cap in RE_TORRENT_HREF.captures_iter(html) {
        let href = &cap[1];
        let decoded = percent_decode(href);
        let name = decoded.rsplit('/').next().unwrap_or("").to_string();
        if !name.is_empty() {
            out.insert(torrent_key(&name), name);
        }
    }
    out
}

fn http_client() -> Result<reqwest::blocking::Client> {
    reqwest::blocking::Client::builder()
        .user_agent(USER_AGENT)
        .connect_timeout(Duration::from_secs(15))
        .build()
        .context("building HTTP client")
}

/// `_is_valid_console`.
pub fn is_valid_console(name: &str) -> bool {
    let prefixes = canonical_console_names();
    if prefixes.iter().any(|p| name.starts_with(p.as_str())) {
        return true;
    }
    let words: Vec<&str> = name.split_whitespace().collect();
    if words.len() >= 2 {
        return words.iter().all(|w| w.chars().all(|c| c.is_alphabetic()) || w.chars().all(|c| c.is_numeric()));
    }
    words.len() == 1 && words[0].chars().count() >= 3 && words[0].chars().all(|c| c.is_alphabetic())
}

/// Parse one markdown ID table (the contents of a `*-ids.md` member).
///
/// The first line is the header (`# <torrent name>` or derived from the member name),
/// every table line looks like `|file_id|path/inside/torrent|`.
pub fn parse_table(text: &str, member: &str, torrents: &HashMap<String, String>, skipped: &mut Vec<String>) -> Vec<RomRecord> {
    let mut lines = text.lines();
    let Some(first) = lines.next() else { return Vec::new() };
    let header = first.trim();
    let torrent_name = if let Some(rest) = header.strip_prefix("# ") {
        rest.trim().to_string()
    } else {
        let base = member.rsplit('/').next().unwrap_or(member);
        base.replace("-ids.md", "")
    };
    let cls = classify_torrent_name(&torrent_name);
    let provider = cls.provider.clone();
    let console = cls.console.clone();
    if SKIP_PROVIDERS.contains(&provider.as_str()) {
        return Vec::new();
    }
    if !is_valid_console(&console) {
        skipped.push(format!("{torrent_name} -> '{console}'"));
        return Vec::new();
    }
    let canonical = normalize_db_console(&console);
    let variant = guess_variant(&canonical, &cls.variant_parts);

    let mut torrent_file = if torrent_name.ends_with(".torrent") { torrent_name.clone() } else { format!("{torrent_name}.torrent") };
    if !torrents.is_empty() {
        if let Some(real) = torrents.get(&torrent_key(&torrent_file)) {
            torrent_file = real.clone();
        }
    }
    let bare_brand = BARE_BRAND_PROVIDERS.contains(&provider.as_str()) && console.split_whitespace().count() <= 1;

    let mut rows = Vec::new();
    for line in lines {
        if !line.starts_with('|') {
            continue;
        }
        let rest = &line[1..];
        let Some((cell, path)) = rest.split_once('|') else { continue };
        let Ok(file_id) = cell.trim().parse::<i64>() else { continue };
        let path = path.trim();
        let path = path.strip_suffix('|').unwrap_or(path).trim_end();
        let trimmed = path.trim_end_matches('/');
        let title = trimmed.rsplit('/').next().unwrap_or("");
        if title.is_empty() {
            continue;
        }
        let mut row_console = canonical.clone();
        if bare_brand {
            let bits: Vec<&str> = path.split('/').collect();
            if bits.len() > 4 && !bits[4].trim().is_empty() {
                row_console = normalize_db_console(&format!("{console} {}", bits[4].trim()));
            }
        }
        rows.push(RomRecord {
            title: title.to_string(),
            console: row_console,
            source: provider.clone(),
            variant: variant.clone(),
            torrent_file: torrent_file.clone(),
            file_id,
        });
    }
    rows
}

/// Statistics collected while streaming the index ZIP.
#[derive(Debug, Clone, Default)]
pub struct ParseStats {
    pub members_parsed: usize,
    pub members_failed: usize,
    pub skipped_torrents: Vec<String>,
}

/// Streaming iterator over the ROM records inside an index ZIP archive.
pub struct ZipRomIter {
    archive: zip::ZipArchive<Cursor<Vec<u8>>>,
    members: Vec<String>,
    next_member: usize,
    torrents: HashMap<String, String>,
    current: std::vec::IntoIter<RomRecord>,
    pub stats: ParseStats,
}

impl ZipRomIter {
    pub fn new(zip_bytes: Vec<u8>, torrents: HashMap<String, String>) -> Result<Self> {
        let archive = zip::ZipArchive::new(Cursor::new(zip_bytes)).context("opening index ZIP")?;
        let mut members: Vec<String> = archive
            .file_names()
            .filter(|n| n.ends_with(".md") && n.rsplit('/').next().unwrap_or(n) != "README.md")
            .map(|n| n.to_string())
            .collect();
        members.sort();
        Ok(Self {
            archive,
            members,
            next_member: 0,
            torrents,
            current: Vec::new().into_iter(),
            stats: ParseStats::default(),
        })
    }

    pub fn member_count(&self) -> usize {
        self.members.len()
    }

    fn load_next(&mut self) -> bool {
        while self.next_member < self.members.len() {
            let member = self.members[self.next_member].clone();
            self.next_member += 1;
            let mut buf = Vec::new();
            match self.archive.by_name(&member) {
                Ok(mut file) => match file.read_to_end(&mut buf) {
                    Ok(_) => {
                        let text = String::from_utf8_lossy(&buf);
                        let rows = parse_table(&text, &member, &self.torrents, &mut self.stats.skipped_torrents);
                        self.stats.members_parsed += 1;
                        self.current = rows.into_iter();
                        return true;
                    }
                    Err(_) => {
                        self.stats.members_failed += 1;
                        continue;
                    }
                },
                Err(_) => {
                    self.stats.members_failed += 1;
                    continue;
                }
            }
        }
        false
    }
}

impl Iterator for ZipRomIter {
    type Item = RomRecord;

    fn next(&mut self) -> Option<RomRecord> {
        loop {
            if let Some(rec) = self.current.next() {
                return Some(rec);
            }
            if !self.load_next() {
                return None;
            }
        }
    }
}

/// Parse a whole ZIP archive into records (used by tests and offline tooling).
pub fn parse_zip(zip_bytes: Vec<u8>, torrents: HashMap<String, String>) -> Result<(Vec<RomRecord>, ParseStats)> {
    let mut iter = ZipRomIter::new(zip_bytes, torrents)?;
    let rows: Vec<RomRecord> = iter.by_ref().collect();
    let stats = iter.stats.clone();
    Ok((rows, stats))
}

fn fetch_torrent_names(client: &reqwest::blocking::Client) -> HashMap<String, String> {
    match client.get(torrents_url()).timeout(Duration::from_secs(30)).send().and_then(|r| r.error_for_status()).and_then(|r| r.text()) {
        Ok(html) => parse_torrent_listing(&html),
        Err(_) => HashMap::new(),
    }
}

fn remote_sha(client: &reqwest::blocking::Client) -> Option<String> {
    let resp = client
        .get(SHA_URL)
        .header("Accept", "application/vnd.github.sha")
        .timeout(Duration::from_secs(10))
        .send()
        .and_then(|r| r.error_for_status())
        .ok()?;
    let text = resp.text().ok()?;
    let trimmed = text.trim().to_string();
    if trimmed.is_empty() { None } else { Some(trimmed) }
}

fn download_index(client: &reqwest::blocking::Client) -> Result<Vec<u8>> {
    let mut last_err: Option<String> = None;
    for _ in 0..3 {
        let attempt = (|| -> Result<Vec<u8>> {
            let resp = client.get(INDEX_ZIP_URL).timeout(Duration::from_secs(120)).send()?.error_for_status()?;
            let bytes = resp.bytes()?.to_vec();
            zip::ZipArchive::new(Cursor::new(bytes.clone())).map_err(|_| anyhow!("downloaded file is not a valid ZIP"))?;
            Ok(bytes)
        })();
        match attempt {
            Ok(bytes) => return Ok(bytes),
            Err(err) => last_err = Some(err.to_string()),
        }
    }
    bail!("Failed to download index ZIP: {}", last_err.unwrap_or_else(|| "unknown error".into()))
}

/// Result of [`sync_index`].
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SyncOutcome {
    /// Upstream SHA matches the stored one and the index is non-empty.
    Unchanged { total: usize, sha: Option<String> },
    /// The index was rebuilt.
    Synced { total: usize, sha: Option<String>, streamed: usize, members: usize, skipped: usize },
}

impl SyncOutcome {
    pub fn total(&self) -> usize {
        match self {
            SyncOutcome::Unchanged { total, .. } => *total,
            SyncOutcome::Synced { total, .. } => *total,
        }
    }
}

/// Port of `sync_index`. `on_progress` receives the number of streamed records so far.
pub fn sync_index(
    db: &mut Database,
    force: bool,
    mut on_progress: Option<&mut dyn FnMut(usize)>,
) -> Result<SyncOutcome> {
    let client = http_client()?;
    let sha = remote_sha(&client);
    if let Some(sha) = &sha {
        if !force && db.get_meta("index_sha").as_deref() == Some(sha.as_str()) {
            let total = db.total_roms();
            if total > 0 {
                return Ok(SyncOutcome::Unchanged { total: total as usize, sha: Some(sha.clone()) });
            }
        }
    }
    let names = fetch_torrent_names(&client);
    let bytes = download_index(&client)?;
    let mut iter = ZipRomIter::new(bytes, names)?;
    let members = iter.member_count();
    let mut progress = |n: usize| {
        if let Some(cb) = on_progress.as_deref_mut() {
            cb(n);
        }
    };
    let total = db.replace_roms(iter.by_ref(), 20_000, Some(&mut progress))?;
    let skipped = iter.stats.skipped_torrents.len();
    if let Some(sha) = &sha {
        db.set_meta("index_sha", sha)?;
    }
    Ok(SyncOutcome::Synced { total, sha, streamed: total, members, skipped })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::minerva::database::RomQuery;
    use std::io::Write;

    fn make_zip(files: &[(&str, &str)]) -> Vec<u8> {
        let mut writer = zip::ZipWriter::new(Cursor::new(Vec::new()));
        let opts = zip::write::SimpleFileOptions::default().compression_method(zip::CompressionMethod::Deflated);
        for (name, content) in files {
            writer.start_file(*name, opts).unwrap();
            writer.write_all(content.as_bytes()).unwrap();
        }
        let cursor = writer.finish().unwrap();
        cursor.into_inner()
    }

    const DS_TABLE: &str = "# No-Intro_-_Nintendo DS (NDS)_-_(Decrypted).torrent\n|10|Pokemon - White Version (USA, Europe) (NDSi Enhanced).nds|\n|11|Zelda - Phantom Hourglass (USA).nds|\nnot a row\n";

    #[test]
    fn table_parsing_uses_header_and_maps_names() {
        let torrents: HashMap<String, String> =
            parse_torrent_listing(r#"<a href="No-Intro%20-%20Nintendo%20DS%20(NDS)%20-%20(Decrypted).torrent">x</a>"#).into_iter().collect();
        assert!(torrents.contains_key(&torrent_key("No-Intro_-_Nintendo DS (NDS)_-_(Decrypted).torrent")));

        let mut skipped = Vec::new();
        let rows = parse_table(DS_TABLE, "repo/whatever-ids.md", &HashMap::new(), &mut skipped);
        assert!(skipped.is_empty());
        assert_eq!(rows.len(), 2);
        let r = &rows[0];
        assert_eq!(r.title, "Pokemon - White Version (USA, Europe) (NDSi Enhanced).nds");
        assert_eq!(r.console, "Nintendo DS");
        assert_eq!(r.source, "No-Intro");
        assert_eq!(r.variant, "Decrypted");
        assert_eq!(r.torrent_file, "No-Intro_-_Nintendo DS (NDS)_-_(Decrypted).torrent");
        assert_eq!(r.file_id, 10);
    }

    #[test]
    fn member_name_is_used_without_header() {
        let mut skipped = Vec::new();
        // No "# " header: the first line is still consumed as the header (upstream reads
        // one header line unconditionally), so the torrent name falls back to the member.
        let text = "\n|1|Super Mario 64 (USA).z64|\n";
        let rows = parse_table(text, "Minerva-archive-ids-main/No-Intro_-_Nintendo 64-ids.md", &HashMap::new(), &mut skipped);
        assert_eq!(rows.len(), 1);
        assert_eq!(rows[0].console, "Nintendo 64");
        assert_eq!(rows[0].torrent_file, "No-Intro_-_Nintendo 64.torrent");
    }

    #[test]
    fn skipped_providers_and_invalid_consoles() {
        let mut skipped = Vec::new();
        let text = "# MAME_-_Arcade.torrent\n|1|pacman.zip|\n";
        assert!(parse_table(text, "x-ids.md", &HashMap::new(), &mut skipped).is_empty());
        assert!(skipped.is_empty());
        let text = "# No-Intro_-_X.torrent\n|1|Game.bin|\n";
        assert!(parse_table(text, "x-ids.md", &HashMap::new(), &mut skipped).is_empty());
        assert_eq!(skipped.len(), 1);
    }

    #[test]
    fn bare_brand_consoles_use_subfolder() {
        let mut skipped = Vec::new();
        let text = "# TOSEC_-_Sinclair_-_ZX Spectrum.torrent\n|5|Games/Utilities/Cartridges/ZX/foo.tzx|\n";
        // path bits: ["Games","Utilities","Cartridges","ZX","foo.tzx"] -> bits[4] = foo.tzx (not empty)
        let rows = parse_table(text, "x-ids.md", &HashMap::new(), &mut skipped);
        assert_eq!(rows.len(), 1);
        assert_eq!(rows[0].source, "TOSEC");
    }

    #[test]
    fn zip_iteration_and_database_swap() {
        let zip_bytes = make_zip(&[
            ("Minerva-archive-ids-main/README.md", "# readme\n|1|x|\n"),
            ("Minerva-archive-ids-main/No-Intro_-_Nintendo DS (NDS)_-_(Decrypted)-ids.md", DS_TABLE),
            (
                "Minerva-archive-ids-main/No-Intro_-_Nintendo 64-ids.md",
                "# No-Intro_-_Nintendo 64.torrent\n|1|Super Mario 64 (USA).z64|\n|2|GoldenEye 007 (USA).z64|\n",
            ),
            ("Minerva-archive-ids-main/other.txt", "ignored"),
        ]);
        let (rows, stats) = parse_zip(zip_bytes.clone(), HashMap::new()).unwrap();
        assert_eq!(rows.len(), 4);
        assert_eq!(stats.members_parsed, 2);
        assert_eq!(stats.members_failed, 0);

        let mut db = Database::open_in_memory().unwrap();
        let iter = ZipRomIter::new(zip_bytes, HashMap::new()).unwrap();
        let total = db.replace_roms(iter, 3, None).unwrap();
        assert_eq!(total, 4);
        assert_eq!(db.total_roms(), 4);
        let hit = db.search_roms(&RomQuery { query: "zelda".into(), ..Default::default() }, 0, 5);
        assert_eq!(hit.len(), 1);
        assert_eq!(hit[0].variant, "Decrypted");
        assert_eq!(hit[0].console, "Nintendo DS");
        assert_eq!(db.get_all_sources(), vec!["No-Intro".to_string()]);
    }

    #[test]
    fn torrent_urls_are_percent_encoded() {
        assert_eq!(
            torrent_url("No-Intro - Nintendo DS (a+b).torrent"),
            "https://cdn.minerva-archive.org/No-Intro%20-%20Nintendo%20DS%20%28a%2Bb%29.torrent"
        );
        assert_eq!(torrents_url(), "https://cdn.minerva-archive.org/");
    }

    #[test]
    fn console_validity_rules() {
        assert!(is_valid_console("Nintendo DS"));
        assert!(is_valid_console("Some Unknown Console"));
        assert!(is_valid_console("NEC PC-8801"));
        assert!(!is_valid_console("X"));
        // Starts with the canonical prefix "Sega Mega-CD", so it is accepted.
        assert!(is_valid_console("Sega Mega-CD"));
        assert!(!is_valid_console("Game-Boy"));
    }
}
