//! Static "About" information: provenance, licence and an honest porting status.
//!
//! The feature list is deliberately explicit about what this Rust rebuild covers and what
//! it does not, so the About page never overstates parity with the upstream Python app.

pub struct FeatureStatus {
    pub area: &'static str,
    pub ported: &'static str,
    pub not_ported: &'static str,
}

pub const FEATURE_STATUS: &[FeatureStatus] = &[
    FeatureStatus {
        area: "Settings",
        ported: "All ~140 settings fields with upstream defaults, coercion, clamps, fixups and file layout (data/config/pirachest_settings.json); theme mode/preset/accent, language, folders, network sanitising.",
        not_ported: "Registry integration (file associations, launch at startup), admin relaunch, single-instance IPC.",
    },
    FeatureStatus {
        area: "Themes",
        ported: "All 20 built-in theme JSONs with upstream's palette expression engine (mix/alpha/lift, @role refs), WCAG legibility enforcement, text tiers, user accent on unlocked presets, live theme switching.",
        not_ported: "User-imported theme folders, custom QSS, shader backdrops, per-widget font overrides, theme editor.",
    },
    FeatureStatus {
        area: "Translations",
        ported: "All 5 upstream language files (en, de, es, ru, ar; 2216 keys each) with English fallback and Python-style {placeholder} formatting; live language switching.",
        not_ported: "Right-to-left layout mirroring for Arabic.",
    },
    FeatureStatus {
        area: "Minerva (ROMs)",
        ported: "Torrent-name classifier (217 console aliases, 23 providers, non-game filters), 137 console variant configs, variant guessing, SQLite index (schema v2), streaming ZIP index sync with SHA no-op check, CDN torrent-listing name matching, search with filters/sort/paging, fetching .torrent files to the torrent cache.",
        not_ported: "Built-in torrent engine (no downloading/seeding/extraction of ROM archives), ROM extraction, save-state/emulator launch.",
    },
    FeatureStatus {
        area: "Downloads",
        ported: "HTTP(S) queue with pause/resume via Range requests, cancel, retry, bounded concurrency, live speed/ETA, persistence across restarts.",
        not_ported: "BitTorrent/magnet downloads (libtorrent), selective file add, seeding, speed limits, proxy/VPN binding, debrid services, repack installers.",
    },
    FeatureStatus {
        area: "Music",
        ported: "Local library scan (same 20 audio extensions), tag reading, search/sort, persistent library, gapless-ish playback queue with pause/next/previous/volume via rodio.",
        not_ported: "YouTube Music streaming, Soulseek, synced lyrics, downloads/transcoding, cover art pipeline, equaliser.",
    },
    FeatureStatus {
        area: "SailSeek",
        ported: "Federated local search over the Minerva index, local music, Continue list and downloads; category toggles, result cap, search history.",
        not_ported: "Online provider scrapers (movies, TV, anime, manga, books, PC games, torrent indexers).",
    },
    FeatureStatus {
        area: "Home / Continue",
        ported: "Continue-watching store compatible with pirachest_continue.json (30 entries, finished-item pruning), Home dashboard with configurable rows backed by local data.",
        not_ported: "TMDB trending rows, anime/manga discovery feeds, featured rotation and splash art from online sources.",
    },
    FeatureStatus {
        area: "PC Games, TV/Movies/Anime, Books/Manga, YouTube, TBHB",
        ported: "Pages are present with their enable toggles and a clear status notice; data-folder links; safety classifier (models.py) available as a core API.",
        not_ported: "FitGirl/GOG repacks, Steam enrichment, TMDB/IPTV/anime scrapers, Vyla/Node streaming, libmpv player, Anna's Archive / manga sources, yt-dlp downloads, TBHB torrent index.",
    },
    FeatureStatus {
        area: "Backups",
        ported: "Settings backup export/import (pirachest-settings-backup v1, secrets stripped).",
        not_ported: "Whole-app ZIP backup/restore with category selection and pending-restore relaunch.",
    },
];

pub const THIRD_PARTY: &[(&str, &str)] = &[
    ("egui / eframe", "MIT OR Apache-2.0 — immediate-mode GUI"),
    ("rusqlite (bundled SQLite)", "MIT — embedded database"),
    ("reqwest / rustls", "MIT OR Apache-2.0 — HTTP client"),
    ("rodio", "MIT OR Apache-2.0 — audio playback"),
    ("lofty", "MIT — audio tag parsing"),
    ("zip", "MIT — index archive reading"),
    ("image", "MIT OR Apache-2.0 — icon decoding"),
];

pub fn upstream_url() -> &'static str {
    crate::version::UPSTREAM_REPO
}

pub fn upstream_release_url() -> String {
    format!("{}/releases/tag/{}", crate::version::UPSTREAM_REPO, crate::version::UPSTREAM_TAG)
}

pub fn upstream_license_note() -> &'static str {
    "PiraChest is released by JustRun under the PolyForm Noncommercial License 1.0.0. \
     This Rust rebuild is a derivative work distributed under the same licence; theme, \
     language and image assets are reused from the upstream v1.1.3-stable-chads tag."
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn about_metadata_is_consistent() {
        assert_eq!(upstream_url(), "https://github.com/TheJustRun/PiraChest");
        assert!(upstream_release_url().ends_with("/releases/tag/v1.1.3-stable-chads"));
        assert!(FEATURE_STATUS.len() >= 8);
        assert!(FEATURE_STATUS.iter().any(|f| f.area.starts_with("Minerva")));
        assert!(upstream_license_note().contains("PolyForm Noncommercial"));
    }
}
