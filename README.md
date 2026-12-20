# PiraChest — Rust rebuild

A Rust rebuild of the desktop application [PiraChest](https://github.com/TheJustRun/PiraChest),
targeting release tag **`v1.1.3-stable-chads`** (commit `ee463195c014b52a8cbeb1406f17863d32bc2384`).

> **Scope, honestly:** upstream is a ~96,500-line Python/PySide6 "all-in-one" app covering ROM
> search, torrent downloading, PC game repacks, music, movies/TV/anime streaming, books/manga,
> YouTube and more. A 1:1 reimplementation of all of that in one pass is not realistic. This
> repository is a working, tested **partial rebuild**: the parts below are genuinely ported
> (using the same data tables, file formats and algorithms as upstream), and everything else
> is clearly labelled as not ported in the app and on this page. Nothing is faked with stub
> network calls.

## Running

Requires a recent stable Rust toolchain (built and tested with rustc/cargo 1.100.1, Windows).

```powershell
cargo run --release -p pirachest
```

- The binary is `pirachest` (`crates/pirachest-app`), GUI built with `egui`/`eframe` 0.38.
- User data lives in `data/` under the current working directory, matching the upstream
  portable layout (`data/config/pirachest_settings.json`, `data/index/minerva_index.db`, …).
  Set `PIRACHEST_DATA_DIR` to use another folder.
- `pirachest-upstream/` is a shallow reference checkout of the upstream tag. It is **not**
  part of the Cargo workspace and is not needed to build or run the app. To regenerate the
  extracted data tables:

  ```powershell
  git clone --depth 1 --branch v1.1.3-stable-chads https://github.com/TheJustRun/PiraChest.git pirachest-upstream
  node tools/extract_data.mjs pirachest-upstream
  ```

- This fork's `main` branch tracks upstream. The Rust rebuild lives on the `rust-rebuild`
  branch (branched from the `v1.1.3-stable-chads` tag), so the diff against that tag is just
  this rebuild. The original Python README is preserved as `README-upstream.md`.

## What is ported

| Area | Ported behaviour |
| --- | --- |
| **Settings** | The full `Settings` struct (~140 fields) with upstream defaults, coercion, clamps and fixups, stored in the same JSON file as upstream. Editable from the Settings page. Network preferences use the same `net` map and sanitiser. |
| **Themes** | All 20 upstream theme presets and the upstream palette engine: `mix()`/`alpha()`/`lift()`, `@role` references, WCAG legibility enforcement, text tiers, user accent applied to unlocked presets, locked accents, `Dark`/`Light`/`Auto` modes. Live switching in the UI. |
| **Languages** | All 5 upstream language files (`en`, `de`, `es`, `ru`, `ar`, 2,216 keys each) with English fallback and `{placeholder}` formatting. A system font is loaded as a fallback so Arabic/Cyrillic render. |
| **Minerva (ROM index)** | The torrent-name classifier (console aliases, providers, non-game filters), console variants, the SQLite index (same schema), streaming ZIP index sync with SHA no-op check, CDN listing name matching, search with console/source/variant filters, sorting and paging, and `.torrent` fetching into the download queue. |
| **Downloads** | HTTP(S) download queue with pause/resume via `Range` requests, cancel, remove, bounded concurrency, live progress/speed/ETA and JSON persistence. |
| **Music** | Local library scanning (same audio extensions as upstream), tag reading via `lofty`, search/sort, persistent library and playback (play/pause/next/previous/volume/auto-advance) via `rodio`. |
| **SailSeek** | Federated **local** search over the Minerva index, local music, Continue list and downloads, with category chips, result cap and search history. |
| **Home / Continue** | Continue store compatible with `pirachest_continue.json` and a Home dashboard (banner, local stats, Continue row, recently added music, active downloads). |
| **Backup** | Settings export/import (`pirachest-settings-backup`, v1) with secrets stripped. |
| **File safety classifier** | Ported `models.py` classification (archive/file type categories, safety checks) available as a core API. |

## What is not ported (shown in-app as "Not ported")

- **Torrent engine** (libtorrent binding): magnet/`.torrent` data transfer, seeding, selective
  files, speed limits, proxy/VPN binding. Minerva downloads therefore stop at fetching the
  `.torrent` file into `data/cache/torrents/`.
- **Online providers and scrapers**: FitGirl/GOG repacks and Steam enrichment, TMDB/IPTV/anime
  sources, Vyla/Node streaming, debrid services, Anna's Archive / Library Genesis / MangaDex,
  TBHB torrent index, online SailSeek providers.
- **PC Games, Books, TV/Movies/Anime, YouTube, TBHB pages**: present in the sidebar with their
  enable toggles and a clear status page; their backends are not implemented.
- **yt-dlp** integration, **libmpv** playback, repack installers.
- **OS integration**: tray icon, launch at startup, registry file associations, single-instance
  IPC, admin relaunch. Those settings are still stored for compatibility and marked "stored only".
- Custom user theme import, whole-app ZIP backup/restore, RTL layout mirroring for Arabic,
  synced lyrics, equaliser, playlist management, cover-art pipeline.

The About page contains the same status table (`pirachest_core::about::FEATURE_STATUS`), so the
app itself always states which capabilities exist.

## Workspace layout

```
Cargo.toml                  Cargo workspace (pirachest-core, pirachest-app)
crates/pirachest-core/      UI-agnostic logic; no egui dependency
  src/settings.rs           settings model, defaults and persistence
  src/theme.rs              upstream palette engine + preset loading
  src/i18n.rs               language loading, fallback, formatting
  src/models.rs             file-safety classifier
  src/minerva/              console_mapper, console_variants, database, indexer
  src/downloads.rs          HTTP download manager
  src/music.rs              library scanner, tags, rodio player
  src/sailseek.rs           local federated search
  src/continue_store.rs     continue-watching store
  src/backup.rs             settings backup export/import
  src/about.rs              feature-status table, credits, upstream URLs
  src/config.rs, util.rs    paths and helpers
crates/pirachest-app/       egui/eframe GUI (binary `pirachest`)
  src/style.rs, widgets.rs  theme → egui visuals, shared widgets
  src/pages/                home, sailseek, minerva, music, downloads, settings, about, placeholder
assets/                     reused upstream data (see attribution below)
  data/*.json               tables extracted from the upstream Python source
  lang/, themes/, banners/, photos/
tools/extract_data.mjs      regenerates assets/data/*.json from pirachest-upstream/
pirachest-upstream/         shallow checkout of the upstream tag (reference only)
```

`assets/data/*.json` is generated by:

```powershell
node tools/extract_data.mjs pirachest-upstream
```

The extractor reads the upstream Python modules directly, so the console alias tables, variant
configs, theme presets, classifier rules and defaults stay in sync with the tagged release.

## Tests

```powershell
cargo test --workspace
```

- `pirachest-core`: 62 unit tests (theme resolution, settings coercion, classifier, console
  mapping, database queries, index sync against a generated archive, download manager against
  a local HTTP server, music library, SailSeek, Continue store, backup, i18n).
- `pirachest-app`: 2 headless egui tests that render every page and every Settings tab across
  dark/light/locked-accent themes and all 5 languages through `egui::Context::run_ui`.

## Attribution and licence

Upstream PiraChest is created by **JustRun** and distributed under the
**PolyForm Noncommercial License 1.0.0**. This rebuild is a derivative work and is provided
under the same licence: you may use, modify and share it for **noncommercial** purposes only.

Reused from the upstream tag: language files (`assets/lang`), theme presets
(`assets/themes`), banner and icon artwork (`assets/banners`, `assets/photos`), the extracted
data tables (`assets/data`), and the algorithms/structures translated into Rust. The upstream
licence text is kept in [`assets/LICENSE-upstream.txt`](assets/LICENSE-upstream.txt).
