//! SQLite ROM index (port of upstream `core/minerva/database.py`, schema version 2).
//!
//! The table layout, index and queries are the same as upstream so the database file is
//! interchangeable with the Python app's `index/minerva_index.db`.

use super::console_mapper::normalize_db_console;
use super::console_variants::{configured_consoles, has_variant_config};
use anyhow::{bail, Context, Result};
use rusqlite::types::Value as SqlValue;
use rusqlite::{params_from_iter, Connection};
use serde::Serialize;
use std::collections::{HashMap, HashSet};
use std::path::Path;

pub const SCHEMA_VERSION: i64 = 2;

const TABLES: &[&str] = &[
    "CREATE TABLE IF NOT EXISTS names (kind INTEGER NOT NULL, id INTEGER NOT NULL, name TEXT NOT NULL, PRIMARY KEY (kind, id)) WITHOUT ROWID",
    "CREATE TABLE IF NOT EXISTS torrents (tid INTEGER PRIMARY KEY, name TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS roms (id INTEGER PRIMARY KEY, title TEXT NOT NULL, console INTEGER NOT NULL, source INTEGER NOT NULL, variant INTEGER NOT NULL, torrent_id INTEGER, file_id INTEGER)",
    "CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT) WITHOUT ROWID",
];
const INDEX_SQL: &str = "CREATE INDEX IF NOT EXISTS idx_roms_console_variant ON roms(console, variant)";
const BUILD_SQL: &str = "INSERT INTO roms (title, console, source, variant, torrent_id, file_id)
SELECT title, ci, si, vi, t, f FROM (
    SELECT x.title AS title, cm.new AS ci, sm.new AS si, vm.new AS vi, x.t AS t, x.f AS f, MIN(x.rowid)
    FROM temp.s AS x
    JOIN temp.m AS cm ON cm.k = 0 AND cm.old = x.c
    JOIN temp.m AS sm ON sm.k = 1 AND sm.old = x.s
    JOIN temp.m AS vm ON vm.k = 2 AND vm.old = x.v
    GROUP BY x.title, cm.new, sm.new
)";

/// One indexed ROM file. Produced by the indexer for every markdown table row.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RomRecord {
    pub title: String,
    pub console: String,
    pub source: String,
    pub variant: String,
    pub torrent_file: String,
    pub file_id: i64,
}

/// A search hit with resolved names, mirroring `search_roms`'s row shape.
#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
pub struct RomRow {
    pub id: i64,
    pub title: String,
    pub console: String,
    pub source: String,
    pub torrent_file: Option<String>,
    pub file_id: Option<i64>,
    pub variant: String,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SortField {
    Title,
    Console,
    Source,
    Variant,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SortDir {
    Asc,
    Desc,
}

/// Query parameters for [`Database::search_roms`] / [`Database::count_roms`].
#[derive(Debug, Clone)]
pub struct RomQuery {
    pub query: String,
    pub console: Option<String>,
    pub sources: Vec<String>,
    pub variant: Option<String>,
    pub sort_field: SortField,
    pub sort_dir: SortDir,
}

impl Default for RomQuery {
    fn default() -> Self {
        Self {
            query: String::new(),
            console: None,
            sources: Vec::new(),
            variant: None,
            sort_field: SortField::Title,
            sort_dir: SortDir::Asc,
        }
    }
}

pub struct Database {
    conn: Connection,
    #[allow(dead_code)]
    path: Option<std::path::PathBuf>,
}

fn escape_like(value: &str) -> String {
    value.replace('\\', "\\\\").replace('%', "\\%").replace('_', "\\_")
}

fn where_clause(q: &RomQuery) -> (String, Vec<SqlValue>) {
    let mut clauses: Vec<String> = Vec::new();
    let mut params: Vec<SqlValue> = Vec::new();
    if let Some(console) = q.console.as_deref().filter(|c| !c.is_empty()) {
        clauses.push("console = (SELECT id FROM names WHERE kind = 0 AND name = ?)".into());
        params.push(SqlValue::Text(normalize_db_console(console)));
    }
    if !q.sources.is_empty() {
        let marks = vec!["?"; q.sources.len()].join(", ");
        clauses.push(format!("source IN (SELECT id FROM names WHERE kind = 1 AND name IN ({marks}))"));
        for s in &q.sources {
            params.push(SqlValue::Text(s.clone()));
        }
    }
    if let Some(variant) = q.variant.as_deref().filter(|v| !v.is_empty()) {
        clauses.push("variant = (SELECT id FROM names WHERE kind = 2 AND name = ?)".into());
        params.push(SqlValue::Text(variant.to_string()));
    }
    for word in q.query.split_whitespace() {
        clauses.push("title LIKE ? ESCAPE '\\'".into());
        params.push(SqlValue::Text(format!("%{}%", escape_like(word))));
    }
    let sql = if clauses.is_empty() { String::new() } else { format!("WHERE {}", clauses.join(" AND ")) };
    (sql, params)
}

impl Database {
    /// Open (creating if needed) the index at `path`, initialising the schema.
    pub fn open(path: &Path) -> Result<Self> {
        if let Some(parent) = path.parent() {
            std::fs::create_dir_all(parent).with_context(|| format!("creating {}", parent.display()))?;
        }
        let conn = Connection::open(path).with_context(|| format!("opening {}", path.display()))?;
        let _mode: String = conn.query_row("PRAGMA journal_mode=WAL", [], |r| r.get(0)).unwrap_or_default();
        conn.execute_batch("PRAGMA synchronous=NORMAL; PRAGMA temp_store=MEMORY; PRAGMA cache_size=-16384; PRAGMA mmap_size=268435456;")?;
        let mut db = Self { conn, path: Some(path.to_path_buf()) };
        db.init()?;
        Ok(db)
    }

    /// In-memory database (tests).
    pub fn open_in_memory() -> Result<Self> {
        let conn = Connection::open_in_memory()?;
        let mut db = Self { conn, path: None };
        db.init()?;
        Ok(db)
    }

    /// Port of `init_db`: wipes data when the schema version differs from upstream's v2.
    fn init(&mut self) -> Result<()> {
        let version: i64 = self.conn.query_row("PRAGMA user_version", [], |r| r.get(0))?;
        if version != SCHEMA_VERSION {
            for table in ["roms", "torrents", "names", "meta", "roms_fts"] {
                self.conn.execute_batch(&format!("DROP TABLE IF EXISTS {table}"))?;
            }
            self.conn.execute_batch("PRAGMA auto_vacuum=FULL; VACUUM;")?;
            self.conn.execute_batch(&format!("PRAGMA user_version={SCHEMA_VERSION}"))?;
        }
        for stmt in TABLES {
            self.conn.execute_batch(stmt)?;
        }
        self.conn.execute_batch(INDEX_SQL)?;
        Ok(())
    }

    /// Port of `replace_roms_streaming`: stages all records, then atomically swaps the
    /// `roms` / `names` / `torrents` tables. Returns the number of ROM rows in the new index.
    /// An empty iterator is an error and leaves the existing index untouched.
    pub fn replace_roms<I>(&mut self, rom_iter: I, batch_size: usize, mut on_batch: Option<&mut dyn FnMut(usize)>) -> Result<usize>
    where
        I: IntoIterator<Item = RomRecord>,
    {
        let batch_size = batch_size.max(1);
        let conn = &mut self.conn;
        conn.execute_batch(
            "PRAGMA temp_store=FILE;
             DROP TABLE IF EXISTS temp.s;
             DROP TABLE IF EXISTS temp.m;
             CREATE TEMP TABLE s (title TEXT, c INTEGER, s INTEGER, v INTEGER, t INTEGER, f INTEGER);
             CREATE TEMP TABLE m (k INTEGER, old INTEGER, new INTEGER, name TEXT, PRIMARY KEY (k, old)) WITHOUT ROWID;",
        )?;

        let mut kinds: [HashMap<String, i64>; 4] = [HashMap::new(), HashMap::new(), HashMap::new(), HashMap::new()];
        let mut processed: usize = 0;
        {
            let mut insert = conn.prepare("INSERT INTO temp.s (title, c, s, v, t, f) VALUES (?, ?, ?, ?, ?, ?)")?;
            let mut batch: Vec<(String, i64, i64, i64, i64, i64)> = Vec::with_capacity(batch_size);
            for rec in rom_iter {
                let next_id = |m: &HashMap<String, i64>| m.len() as i64;
                let c = match kinds[0].get(&rec.console) { Some(id) => *id, None => { let id = next_id(&kinds[0]); kinds[0].insert(rec.console.clone(), id); id } };
                let s = match kinds[1].get(&rec.source) { Some(id) => *id, None => { let id = next_id(&kinds[1]); kinds[1].insert(rec.source.clone(), id); id } };
                let v = match kinds[2].get(&rec.variant) { Some(id) => *id, None => { let id = next_id(&kinds[2]); kinds[2].insert(rec.variant.clone(), id); id } };
                let t = match kinds[3].get(&rec.torrent_file) { Some(id) => *id, None => { let id = next_id(&kinds[3]); kinds[3].insert(rec.torrent_file.clone(), id); id } };
                batch.push((rec.title, c, s, v, t, rec.file_id));
                if batch.len() >= batch_size {
                    for row in batch.drain(..) {
                        insert.execute(rusqlite::params![row.0, row.1, row.2, row.3, row.4, row.5])?;
                        processed += 1;
                    }
                    if let Some(cb) = on_batch.as_deref_mut() {
                        cb(processed);
                    }
                }
            }
            if !batch.is_empty() {
                for row in batch.drain(..) {
                    insert.execute(rusqlite::params![row.0, row.1, row.2, row.3, row.4, row.5])?;
                    processed += 1;
                }
                if let Some(cb) = on_batch.as_deref_mut() {
                    cb(processed);
                }
            }
        }
        if processed == 0 {
            let _ = conn.execute_batch("DROP TABLE IF EXISTS temp.s; DROP TABLE IF EXISTS temp.m;");
            bail!("Index sync produced no records - keeping the existing index");
        }

        // Build the id remapping table (old insertion id -> new id from sorted name order).
        {
            let mut insert = conn.prepare("INSERT INTO temp.m (k, old, new, name) VALUES (?, ?, ?, ?)")?;
            for k in 0..3 {
                let mut names: Vec<(&String, &i64)> = kinds[k].iter().collect();
                names.sort_by(|a, b| a.0.cmp(b.0));
                for (new_id, (name, old_id)) in names.into_iter().enumerate() {
                    insert.execute(rusqlite::params![k as i64, *old_id, new_id as i64, name])?;
                }
            }
        }

        let tx = conn.transaction()?;
        for table in ["roms", "torrents", "names"] {
            tx.execute_batch(&format!("DROP TABLE IF EXISTS {table}"))?;
        }
        for stmt in TABLES {
            tx.execute_batch(stmt)?;
        }
        tx.execute_batch("INSERT INTO names SELECT k, new, name FROM temp.m")?;
        {
            let mut insert = tx.prepare("INSERT INTO torrents (tid, name) VALUES (?, ?)")?;
            for (name, id) in kinds[3].iter() {
                insert.execute(rusqlite::params![*id, name])?;
            }
        }
        tx.execute_batch(BUILD_SQL)?;
        tx.execute_batch(INDEX_SQL)?;
        tx.commit()?;

        let _ = conn.query_row("PRAGMA wal_checkpoint(TRUNCATE)", [], |_| Ok(()));
        conn.execute_batch("ANALYZE; DROP TABLE IF EXISTS temp.s; DROP TABLE IF EXISTS temp.m;")?;
        let total: i64 = conn.query_row("SELECT COALESCE(MAX(id), 0) FROM roms", [], |r| r.get(0))?;
        Ok(total as usize)
    }

    /// Port of `count_roms`.
    pub fn count_roms(&self, q: &RomQuery) -> i64 {
        let (where_sql, params) = where_clause(q);
        let sql = format!("SELECT COUNT(*) FROM roms {where_sql}");
        self.conn
            .query_row(&sql, params_from_iter(params.iter()), |r| r.get::<_, i64>(0))
            .unwrap_or(0)
    }

    /// Total number of indexed ROMs.
    pub fn total_roms(&self) -> i64 {
        self.count_roms(&RomQuery::default())
    }

    /// Port of `search_roms` (paged, sorted).
    pub fn search_roms(&self, q: &RomQuery, offset: i64, limit: i64) -> Vec<RomRow> {
        let (where_sql, mut params) = where_clause(q);
        let direction = match q.sort_dir {
            SortDir::Desc => "DESC",
            SortDir::Asc => "ASC",
        };
        let cols: &[&str] = match q.sort_field {
            SortField::Title => &["id"],
            SortField::Console => &["console", "id"],
            SortField::Source => &["source", "id"],
            SortField::Variant => &["variant", "id"],
        };
        let inner = cols.iter().map(|c| format!("{c} {direction}")).collect::<Vec<_>>().join(", ");
        let outer = cols.iter().map(|c| format!("r.{c} {direction}")).collect::<Vec<_>>().join(", ");
        let sql = format!(
            "SELECT r.id, r.title, c.name AS console, s.name AS source, t.name AS torrent_file,
                    r.file_id, v.name AS variant
             FROM (SELECT * FROM roms {where_sql} ORDER BY {inner} LIMIT ? OFFSET ?) AS r
             JOIN names AS c ON c.kind = 0 AND c.id = r.console
             JOIN names AS s ON s.kind = 1 AND s.id = r.source
             JOIN names AS v ON v.kind = 2 AND v.id = r.variant
             LEFT JOIN torrents AS t ON t.tid = r.torrent_id
             ORDER BY {outer}"
        );
        params.push(SqlValue::Integer(limit));
        params.push(SqlValue::Integer(offset));
        let mut stmt = match self.conn.prepare(&sql) {
            Ok(s) => s,
            Err(_) => return Vec::new(),
        };
        let rows = stmt
            .query_map(params_from_iter(params.iter()), |row| {
                Ok(RomRow {
                    id: row.get(0)?,
                    title: row.get(1)?,
                    console: row.get(2)?,
                    source: row.get(3)?,
                    torrent_file: row.get(4)?,
                    file_id: row.get(5)?,
                    variant: row.get(6)?,
                })
            })
            .ok();
        match rows {
            Some(iter) => iter.filter_map(|r| r.ok()).collect(),
            None => Vec::new(),
        }
    }

    /// Port of `get_all_consoles`: only consoles known to the variant config (sorted).
    pub fn get_all_consoles(&self, sources: Option<&[String]>) -> Vec<String> {
        let rows: Vec<String> = match sources.filter(|s| !s.is_empty()) {
            Some(sources) => {
                let marks = vec!["?"; sources.len()].join(", ");
                let sql = format!(
                    "SELECT name FROM names WHERE kind = 0 AND id IN (SELECT DISTINCT console FROM roms WHERE source IN (SELECT id FROM names WHERE kind = 1 AND name IN ({marks})))"
                );
                let params: Vec<SqlValue> = sources.iter().map(|s| SqlValue::Text(s.clone())).collect();
                let Ok(mut stmt) = self.conn.prepare(&sql) else { return Vec::new() };
                let mapped = stmt.query_map(params_from_iter(params.iter()), |r| r.get::<_, String>(0));
                match mapped {
                    Ok(iter) => iter.filter_map(|r| r.ok()).collect(),
                    Err(_) => Vec::new(),
                }
            }
            None => {
                let Ok(mut stmt) = self.conn.prepare("SELECT name FROM names WHERE kind = 0") else { return Vec::new() };
                let mapped = stmt.query_map([], |r| r.get::<_, String>(0));
                match mapped {
                    Ok(iter) => iter.filter_map(|r| r.ok()).collect(),
                    Err(_) => Vec::new(),
                }
            }
        };
        let mut filtered: Vec<String> = rows.into_iter().filter(|n| has_variant_config(n)).collect();
        filtered.sort();
        filtered.dedup();
        filtered
    }

    /// Port of `get_all_sources`.
    pub fn get_all_sources(&self) -> Vec<String> {
        let Ok(mut stmt) = self.conn.prepare("SELECT name FROM names WHERE kind = 1 AND name != '' ORDER BY name") else {
            return Vec::new();
        };
        let mapped = stmt.query_map([], |r| r.get::<_, String>(0));
        match mapped {
            Ok(iter) => iter.filter_map(|r| r.ok()).collect(),
            Err(_) => Vec::new(),
        }
    }

    /// Variants that actually occur for a console in the current index (in config order when known).
    pub fn get_variants_for_console(&self, console: &str) -> Vec<String> {
        let Ok(mut stmt) = self.conn.prepare(
            "SELECT DISTINCT v.name FROM roms r JOIN names v ON v.kind = 2 AND v.id = r.variant JOIN names c ON c.kind = 0 AND c.id = r.console WHERE c.name = ?",
        ) else {
            return Vec::new();
        };
        let mapped = stmt.query_map(rusqlite::params![console], |r| r.get::<_, String>(0));
        let present: HashSet<String> = match mapped {
            Ok(iter) => iter.filter_map(|r| r.ok()).collect(),
            Err(_) => return Vec::new(),
        };
        let configured = super::console_variants::get_variants(console);
        let mut out: Vec<String> = configured.into_iter().filter(|v| present.contains(v)).collect();
        let mut extra: Vec<String> = present.into_iter().filter(|v| !out.contains(v)).collect();
        extra.sort();
        out.extend(extra);
        out
    }

    /// Port of `get_meta`.
    pub fn get_meta(&self, key: &str) -> Option<String> {
        self.conn.query_row("SELECT v FROM meta WHERE k = ?", rusqlite::params![key], |r| r.get::<_, Option<String>>(0)).ok().flatten()
    }

    /// Port of `set_meta`.
    pub fn set_meta(&self, key: &str, value: &str) -> Result<()> {
        self.conn.execute("INSERT OR REPLACE INTO meta (k, v) VALUES (?, ?)", rusqlite::params![key, value])?;
        Ok(())
    }

    /// Number of console names known to the variant configuration (for diagnostics).
    pub fn configured_console_count() -> usize {
        configured_consoles().len()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::minerva::console_variants::guess_variant;
    use crate::minerva::{classify_torrent_name, normalize_db_console};

    fn rec(title: &str, console: &str, source: &str, variant: &str, torrent: &str, file_id: i64) -> RomRecord {
        RomRecord {
            title: title.into(),
            console: console.into(),
            source: source.into(),
            variant: variant.into(),
            torrent_file: torrent.into(),
            file_id,
        }
    }

    fn sample() -> Vec<RomRecord> {
        vec![
            rec("Super Mario 64 (USA).z64", "Nintendo 64", "No-Intro", "Retail", "No-Intro_-_Nintendo 64.torrent", 1),
            rec("Mario Kart 64 (USA).z64", "Nintendo 64", "No-Intro", "Retail", "No-Intro_-_Nintendo 64.torrent", 2),
            rec("Mario & Luigi - Partners in Time (USA).nds", "Nintendo DS", "No-Intro", "Decrypted", "No-Intro_-_Nintendo DS.torrent", 10),
            rec("Mario & Luigi - Partners in Time (USA).nds", "Nintendo DS", "No-Intro", "Encrypted", "No-Intro_-_Nintendo DS.torrent", 11),
            rec("100% Orange Juice (Japan).nes", "Nintendo Entertainment System", "No-Intro", "Retail", "No-Intro_-_NES.torrent", 5),
            rec("Some_Underscore Game.bin", "Sony PlayStation", "Redump", "Retail", "Redump_-_Sony PlayStation.torrent", 7),
        ]
    }

    #[test]
    fn replace_and_query_roundtrip() {
        let mut db = Database::open_in_memory().unwrap();
        let mut progress = Vec::new();
        let total = db.replace_roms(sample(), 2, Some(&mut |n| progress.push(n))).unwrap();
        // Upstream's build SQL groups by (title, console, source): the two DS copies of
        // "Mario & Luigi" (Decrypted + Encrypted) collapse into one row (first one wins).
        assert_eq!(total, 5);
        // Progress counts streamed records (6), while the table holds 5 de-duplicated rows.
        assert_eq!(progress, vec![2, 4, 6]);
        assert_eq!(db.total_roms(), 5);
        assert_eq!(db.get_meta("index_sha"), None);
        db.set_meta("index_sha", "abc123").unwrap();
        assert_eq!(db.get_meta("index_sha").as_deref(), Some("abc123"));

        assert_eq!(db.get_all_sources(), vec!["No-Intro".to_string(), "Redump".to_string()]);
        let consoles = db.get_all_consoles(None);
        assert_eq!(
            consoles,
            vec![
                "Nintendo 64".to_string(),
                "Nintendo DS".to_string(),
                "Nintendo Entertainment System".to_string(),
                "Sony PlayStation".to_string()
            ]
        );
        // All four consoles have variant configs, so filtering to a source that covers
        // them all (No-Intro covers N64, DS, NES) drops only the Redump PlayStation row.
        let no_intro = db.get_all_consoles(Some(&["No-Intro".to_string()]));
        assert_eq!(no_intro, vec!["Nintendo 64".to_string(), "Nintendo DS".to_string(), "Nintendo Entertainment System".to_string()]);
        let redump = db.get_all_consoles(Some(&["Redump".to_string()]));
        assert_eq!(redump, vec!["Sony PlayStation".to_string()]);

        // Text search is AND over words.
        let q = RomQuery { query: "mario usa".into(), ..Default::default() };
        assert_eq!(db.count_roms(&q), 3);
        let hits = db.search_roms(&q, 0, 10);
        assert_eq!(hits.len(), 3);
        assert!(hits.iter().all(|h| h.title.to_lowercase().contains("mario")));
        assert!(hits[0].title < hits[1].title);

        // LIKE wildcards are escaped.
        let q = RomQuery { query: "100%".into(), ..Default::default() };
        assert_eq!(db.count_roms(&q), 1);
        let q = RomQuery { query: "_".into(), ..Default::default() };
        assert_eq!(db.count_roms(&q), 1);
        assert_eq!(db.search_roms(&q, 0, 10)[0].title, "Some_Underscore Game.bin");

        // Console filter goes through _normalize_db_console and then matches the stored
        // console name exactly (the UI passes names returned by get_all_consoles).
        let q = RomQuery { console: Some("Nintendo DS".into()), ..Default::default() };
        assert_eq!(db.count_roms(&q), 1);
        let q = RomQuery { console: Some("nintendo ds".into()), ..Default::default() };
        assert_eq!(db.count_roms(&q), 0, "normalisation is case-sensitive like upstream");
        let q = RomQuery { console: Some("Nintendo DS (NDS)".into()), ..Default::default() };
        assert_eq!(db.count_roms(&q), 0, "the (NDS) alias maps to itself and is not stored under that name");

        // Source + variant filters.
        let q = RomQuery { variant: Some("Decrypted".into()), ..Default::default() };
        assert_eq!(db.count_roms(&q), 1);
        let q = RomQuery {
            sources: vec!["Redump".into()],
            sort_field: SortField::Title,
            sort_dir: SortDir::Desc,
            ..Default::default()
        };
        let hits = db.search_roms(&q, 0, 10);
        assert_eq!(hits.len(), 1);
        assert_eq!(hits[0].torrent_file.as_deref(), Some("Redump_-_Sony PlayStation.torrent"));
        assert_eq!(hits[0].file_id, Some(7));

        // Paging.
        let all = db.search_roms(&RomQuery::default(), 0, 100);
        assert_eq!(all.len(), 5);
        let page = db.search_roms(&RomQuery::default(), 2, 2);
        assert_eq!(page.len(), 2);
        assert_eq!(page[0].title, all[2].title);

        // Only the variant that survived the de-duplication is present.
        assert_eq!(db.get_variants_for_console("Nintendo DS"), vec!["Decrypted".to_string()]);
    }

    #[test]
    fn empty_sync_keeps_existing_index() {
        let mut db = Database::open_in_memory().unwrap();
        db.replace_roms(sample(), 100, None).unwrap();
        let err = db.replace_roms(Vec::<RomRecord>::new(), 100, None).unwrap_err();
        assert!(err.to_string().contains("no records"));
        assert_eq!(db.total_roms(), 5);
    }

    #[test]
    fn end_to_end_from_torrent_name_to_index_row() {
        // Mimics what the indexer does with a markdown table header + rows.
        let name = "No-Intro_-_Nintendo DS (NDS)_-_(Decrypted).torrent";
        let cls = classify_torrent_name(name);
        let canonical = normalize_db_console(&cls.console);
        let variant = guess_variant(&canonical, &cls.variant_parts);
        let mut db = Database::open_in_memory().unwrap();
        db.replace_roms(
            vec![rec("Pokemon - White Version (USA, Europe) (NDSi Enhanced).nds", &canonical, &cls.provider, &variant, name, 42)],
            10,
            None,
        )
        .unwrap();
        let hits = db.search_roms(&RomQuery { query: "pokemon white".into(), ..Default::default() }, 0, 10);
        assert_eq!(hits.len(), 1);
        assert_eq!(hits[0].console, "Nintendo DS");
        assert_eq!(hits[0].variant, "Decrypted");
        assert_eq!(hits[0].source, "No-Intro");
    }
}
