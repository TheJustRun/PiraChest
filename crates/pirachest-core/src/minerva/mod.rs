//! Minerva: the ROM archive index (port of upstream `core/minerva/*`).
//!
//! * [`console_mapper`]: torrent-name classification into provider / console / variant parts.
//! * [`console_variants`]: per-console variant lists and variant guessing.
//! * [`database`]: SQLite index (schema v2, same tables as upstream).
//! * [`indexer`]: sync from the Minerva-archive-ids markdown tables + CDN torrent listing.

pub mod console_mapper;
pub mod console_variants;
pub mod database;
pub mod indexer;

pub use console_mapper::{classify_torrent_name, normalize_db_console, Classification};
pub use console_variants::{get_default_variant, get_variants, guess_variant};
pub use database::{Database, RomQuery, RomRow, SortField};
pub use indexer::{sync_index, SyncOutcome};
