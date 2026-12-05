from __future__ import annotations

import logging
import os
import sqlite3
from itertools import islice
from typing import Optional

from ..config import paths as _paths

logger = logging.getLogger(__name__)

_DATA_DIR = _paths.data_dir
_DB_PATH = _paths.db_path
_SCHEMA_VERSION = 2

_TABLES = (
    "CREATE TABLE IF NOT EXISTS names (kind INTEGER NOT NULL, id INTEGER NOT NULL, name TEXT NOT NULL,"
    " PRIMARY KEY (kind, id)) WITHOUT ROWID",
    "CREATE TABLE IF NOT EXISTS torrents (tid INTEGER PRIMARY KEY, name TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS roms (id INTEGER PRIMARY KEY, title TEXT NOT NULL, console INTEGER NOT NULL,"
    " source INTEGER NOT NULL, variant INTEGER NOT NULL, torrent_id INTEGER, file_id INTEGER)",
    "CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT) WITHOUT ROWID",
)
_INDEX = "CREATE INDEX IF NOT EXISTS idx_roms_console_variant ON roms(console, variant)"
_BUILD = """
INSERT INTO roms (title, console, source, variant, torrent_id, file_id)
SELECT title, ci, si, vi, t, f FROM (
    SELECT x.title AS title, cm.new AS ci, sm.new AS si, vm.new AS vi, x.t AS t, x.f AS f, MIN(x.rowid)
    FROM stage.s AS x
    JOIN stage.m AS cm ON cm.k = 0 AND cm.old = x.c
    JOIN stage.m AS sm ON sm.k = 1 AND sm.old = x.s
    JOIN stage.m AS vm ON vm.k = 2 AND vm.old = x.v
    GROUP BY x.title, cm.new, sm.new
)
"""
_SORT = {"title": ("id",), "console": ("console", "id"), "source": ("source", "id"), "variant": ("variant", "id")}

_stats_cache: dict[str, dict] = {}
_conn_cache: dict[str, sqlite3.Connection] = {}


def _invalidate_stats_cache(db_path: Optional[str] = None) -> None:
    _stats_cache.pop(db_path or _DB_PATH, None)


def _memo(db_path: Optional[str], key, make):
    cache = _stats_cache.setdefault(db_path or _DB_PATH, {})
    if key not in cache:
        value = make()
        if len(cache) >= 256:
            del cache[next(iter(cache))]
        cache[key] = value
    return cache[key]


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def get_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    db_path = db_path or _DB_PATH
    cached = _conn_cache.get(db_path)
    if cached is not None:
        try:
            cached.execute("SELECT 1")
            return cached
        except sqlite3.Error:
            _conn_cache.pop(db_path, None)
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA temp_store=MEMORY")
    conn.execute("PRAGMA cache_size=-16384")
    conn.execute("PRAGMA mmap_size=268435456")
    _conn_cache[db_path] = conn
    return conn


def close_connection(db_path: Optional[str] = None) -> None:
    conn = _conn_cache.pop(db_path or _DB_PATH, None)
    if conn is not None:
        try:
            conn.close()
        except sqlite3.Error:
            pass


def init_db(db_path: Optional[str] = None) -> None:
    conn = get_connection(db_path)
    if conn.execute("PRAGMA user_version").fetchone()[0] != _SCHEMA_VERSION:
        for table in ("roms", "torrents", "names", "meta", "roms_fts"):
            conn.execute(f"DROP TABLE IF EXISTS {table}")
        conn.commit()
        conn.execute("PRAGMA auto_vacuum=FULL")
        conn.execute("VACUUM")
        conn.execute(f"PRAGMA user_version={_SCHEMA_VERSION}")
    for stmt in _TABLES:
        conn.execute(stmt)
    conn.execute(_INDEX)
    conn.commit()
    _invalidate_stats_cache(db_path)
    logger.info("Database initialised at %s", db_path)


def replace_roms_streaming(rom_iter, db_path: Optional[str] = None, batch_size: int = 20000, on_batch=None) -> int:
    path = db_path or _DB_PATH
    os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = sqlite3.connect(path, timeout=30, isolation_level=None)
    kinds = ({}, {}, {}, {})
    consoles, sources, variants, tids = kinds
    processed = 0
    try:
        conn.execute("PRAGMA temp_store=FILE")
        conn.execute("ATTACH DATABASE '' AS stage")
        conn.execute("PRAGMA stage.journal_mode=OFF")
        conn.execute("PRAGMA stage.synchronous=OFF")
        conn.execute("PRAGMA stage.cache_size=-131072")
        conn.execute("CREATE TABLE stage.s (title TEXT, c INTEGER, s INTEGER, v INTEGER, t INTEGER, f INTEGER)")
        rows = (
            (t, consoles.setdefault(c, len(consoles)), sources.setdefault(s, len(sources)),
             variants.setdefault(v, len(variants)), tids.setdefault(f, len(tids)), i)
            for t, c, s, f, i, v in rom_iter
        )
        conn.execute("BEGIN")
        while batch := list(islice(rows, batch_size)):
            conn.executemany("INSERT INTO stage.s VALUES (?, ?, ?, ?, ?, ?)", batch)
            processed += len(batch)
            if on_batch is not None:
                try:
                    on_batch(processed)
                except Exception:
                    logger.exception("on_batch progress callback raised — continuing sync")
        conn.execute("COMMIT")
        if not processed:
            raise RuntimeError("Index sync produced no records — keeping the existing index")

        conn.execute("CREATE TABLE stage.m (k INTEGER, old INTEGER, new INTEGER, name TEXT,"
                     " PRIMARY KEY (k, old)) WITHOUT ROWID")
        conn.executemany(
            "INSERT INTO stage.m VALUES (?, ?, ?, ?)",
            ((k, kinds[k][name], new, name) for k in range(3) for new, name in enumerate(sorted(kinds[k]))),
        )
        conn.execute("BEGIN IMMEDIATE")
        for table in ("roms", "torrents", "names"):
            conn.execute(f"DROP TABLE IF EXISTS {table}")
        for stmt in _TABLES:
            conn.execute(stmt)
        conn.execute("INSERT INTO names SELECT k, new, name FROM stage.m")
        conn.executemany("INSERT INTO torrents VALUES (?, ?)", ((i, n) for n, i in tids.items()))
        conn.execute(_BUILD)
        conn.execute(_INDEX)
        conn.execute("COMMIT")
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        conn.execute("ANALYZE")
        total = conn.execute("SELECT COALESCE(MAX(id), 0) FROM roms").fetchone()[0]
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()

    _invalidate_stats_cache(db_path)
    logger.info("Rebuilt ROM index — %d rows in DB (%d records streamed)", total, processed)
    return total


def _where(query: str, console: Optional[str], sources: Optional[list[str]], variant: Optional[str]) -> tuple[str, list]:
    clauses: list[str] = []
    params: list = []
    if console:
        from .console_mapper import _normalize_db_console
        clauses.append("console = (SELECT id FROM names WHERE kind = 0 AND name = ?)")
        params.append(_normalize_db_console(console))
    if sources:
        clauses.append(f"source IN (SELECT id FROM names WHERE kind = 1 AND name IN ({', '.join('?' * len(sources))}))")
        params.extend(sources)
    if variant:
        clauses.append("variant = (SELECT id FROM names WHERE kind = 2 AND name = ?)")
        params.append(variant)
    for word in query.split():
        clauses.append("title LIKE ? ESCAPE '\\'")
        params.append(f"%{_escape_like(word)}%")
    return ("WHERE " + " AND ".join(clauses) if clauses else ""), params


def count_roms(
    query: str = "",
    console: Optional[str] = None,
    sources: Optional[list[str]] = None,
    variant: Optional[str] = None,
    db_path: Optional[str] = None,
) -> int:
    where, params = _where(query, console, sources, variant)
    conn = get_connection(db_path)
    try:
        return _memo(db_path, (query, console, tuple(sources or ()), variant),
                     lambda: conn.execute(f"SELECT COUNT(*) FROM roms {where}", params).fetchone()[0])
    except sqlite3.OperationalError:
        return 0


def get_meta(key: str, db_path: Optional[str] = None) -> Optional[str]:
    try:
        row = get_connection(db_path).execute("SELECT v FROM meta WHERE k = ?", (key,)).fetchone()
    except sqlite3.OperationalError:
        return None
    return row[0] if row else None


def set_meta(key: str, value: str, db_path: Optional[str] = None) -> None:
    conn = get_connection(db_path)
    conn.execute("INSERT OR REPLACE INTO meta (k, v) VALUES (?, ?)", (key, value))
    conn.commit()


def search_roms(
    query: str = "",
    console: Optional[str] = None,
    sources: Optional[list[str]] = None,
    variant: Optional[str] = None,
    offset: int = 0,
    limit: int = 20,
    sort_field: str = "title",
    sort_dir: str = "ASC",
    db_path: Optional[str] = None,
) -> list[dict]:
    where, params = _where(query, console, sources, variant)
    direction = "DESC" if sort_dir.upper() == "DESC" else "ASC"
    cols = _SORT.get(sort_field, _SORT["title"])
    inner = ", ".join(f"{c} {direction}" for c in cols)
    outer = ", ".join(f"r.{c} {direction}" for c in cols)
    try:
        rows = get_connection(db_path).execute(
            f"""
            SELECT r.id, r.title, c.name AS console, s.name AS source, t.name AS torrent_file,
                   r.file_id, v.name AS variant
            FROM (SELECT * FROM roms {where} ORDER BY {inner} LIMIT ? OFFSET ?) AS r
            JOIN names AS c ON c.kind = 0 AND c.id = r.console
            JOIN names AS s ON s.kind = 1 AND s.id = r.source
            JOIN names AS v ON v.kind = 2 AND v.id = r.variant
            LEFT JOIN torrents AS t ON t.tid = r.torrent_id
            ORDER BY {outer}
            """,
            params + [limit, offset],
        ).fetchall()
    except sqlite3.OperationalError:
        return []
    return [dict(r) for r in rows]


def get_all_consoles(db_path: Optional[str] = None, sources: Optional[list[str]] = None) -> list[str]:
    from . import console_variants as _cv

    conn = get_connection(db_path)
    if sources:
        sql = ("SELECT name FROM names WHERE kind = 0 AND id IN (SELECT DISTINCT console FROM roms WHERE source IN"
               f" (SELECT id FROM names WHERE kind = 1 AND name IN ({', '.join('?' * len(sources))})))")
    else:
        sql = "SELECT name FROM names WHERE kind = 0"
    try:
        names = _memo(db_path, ("consoles", tuple(sources or ())), lambda: [r[0] for r in conn.execute(sql, sources or ())])
    except sqlite3.OperationalError:
        return []
    return sorted(n for n in names if n in _cv.CONSOLE_VARIANT_CONFIG)


def get_all_sources(db_path: Optional[str] = None) -> list[str]:
    try:
        rows = get_connection(db_path).execute(
            "SELECT name FROM names WHERE kind = 1 AND name != '' ORDER BY name").fetchall()
    except sqlite3.OperationalError:
        return []
    return [r[0] for r in rows]
