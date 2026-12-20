//! Core services for the Rust rebuild of PiraChest.
//!
//! This crate is UI-agnostic and mirrors the behaviour of the upstream Python
//! modules (`src/core/*` in v1.1.3-stable-chads) wherever practical.

pub mod about;
pub mod backup;
pub mod config;
pub mod continue_store;
pub mod downloads;
pub mod i18n;
pub mod minerva;
pub mod models;
pub mod music;
pub mod sailseek;
pub mod settings;
pub mod theme;
pub mod util;

/// Upstream release metadata (see `VERSION` and `src/core/config.py`).
pub mod version {
    pub const VERSION: &str = "1.1.3";
    pub const NICKNAME: &str = "Chads";
    pub const COMPANY_NAME: &str = "JustRun";
    pub const UPSTREAM_TAG: &str = "v1.1.3-stable-chads";
    pub const UPSTREAM_COMMIT: &str = "ee463195c014b52a8cbeb1406f17863d32bc2384";
    pub const UPSTREAM_REPO: &str = "https://github.com/TheJustRun/PiraChest";

    /// `PIRACHEST_CANARY=1` switches the build identity to Canary, like upstream.
    pub fn is_canary() -> bool {
        matches!(
            std::env::var("PIRACHEST_CANARY").unwrap_or_default().trim().to_ascii_lowercase().as_str(),
            "1" | "true" | "yes" | "on"
        )
    }

    pub fn app_name() -> &'static str {
        if is_canary() { "PiraChest Canary" } else { "PiraChest" }
    }

    pub fn slug() -> &'static str {
        if is_canary() { "PiraChest-Canary" } else { "PiraChest" }
    }

    pub fn channel() -> &'static str {
        if is_canary() { "canary" } else { "stable" }
    }

    pub fn nickname_slug() -> &'static str {
        "chads"
    }

    pub fn version_tag() -> String {
        format!("{}-{}-{}", VERSION, channel(), nickname_slug())
    }

    pub fn version_label() -> String {
        format!("{}-{} ({})", VERSION, channel(), NICKNAME)
    }

    pub fn app_accent_color() -> &'static str {
        if is_canary() { "#F0D068" } else { "#0295fe" }
    }

    pub const STABLE_ACCENT_COLOR: &str = "#0295fe";
}
