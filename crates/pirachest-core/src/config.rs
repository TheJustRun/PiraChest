//! Application paths and network constants (port of the path/network parts of upstream `config.py`).

use std::path::{Path, PathBuf};

pub const CDN_BASE: &str = "https://cdn.minerva-archive.org";
pub const TMDB_PROXY_BASE: &str = "https://tmdb-proxy.justrun.workers.dev/3";
pub const TMDB_IMAGE_BASE: &str = "https://image.tmdb.org/t/p";

pub const EXE_NAME: &str = "PiraChest.exe";
pub const ICON_FILE: &str = "icon.ico";
pub const LOGO_FILE: &str = "logo.ico";

pub const DOWNLOAD_DIR_SUBFOLDERS: &[(&str, &str)] = &[
    ("download_dir_minerva", ""),
    ("download_dir_repacks", "repacks"),
    ("download_dir_music", "music"),
    ("download_dir_anime", "anime"),
    ("download_dir_youtube", "youtube"),
    ("download_dir_manga", "manga"),
    ("download_dir_books", "books"),
    ("download_dir_tbhb", "tbhb"),
];

pub const EXTRA_TRACKERS: &[&str] = &[
    "udp://tracker.opentrackr.org:1337/announce",
    "udp://open.stealth.si:80/announce",
    "udp://tracker.torrent.eu.org:451/announce",
    "udp://exodus.desync.com:6969/announce",
    "udp://tracker.openbittorrent.com:6969/announce",
];

/// Resolved on-disk locations. Mirrors upstream `Paths` and its dev-mode behaviour:
/// user data lives next to the app in `data/` unless `PIRACHEST_DATA_DIR` is set.
#[derive(Debug, Clone)]
pub struct Paths {
    pub app_data_dir: PathBuf,
}

impl Paths {
    pub fn detect() -> Self {
        let root = std::env::var("PIRACHEST_DATA_DIR")
            .ok()
            .filter(|v| !v.trim().is_empty())
            .map(|v| expand_home(v.trim()))
            .unwrap_or_else(|| {
                let cwd_data = std::env::current_dir()
                    .map(|d| d.join("data"))
                    .unwrap_or_else(|_| PathBuf::from("data"));
                if cfg!(windows) || cwd_data.exists() {
                    cwd_data
                } else {
                    std::env::var_os("XDG_DATA_HOME")
                        .filter(|v| !v.is_empty())
                        .map(PathBuf::from)
                        .or_else(|| std::env::var_os("HOME").map(|h| PathBuf::from(h).join(".local/share")))
                        .map(|d| d.join("pirachest-rs"))
                        .unwrap_or(cwd_data)
                }
            });
        Self { app_data_dir: root }
    }

    pub fn data_dir(&self) -> PathBuf {
        self.app_data_dir.join("index")
    }
    pub fn db_path(&self) -> PathBuf {
        self.data_dir().join("minerva_index.db")
    }
    pub fn download_root(&self) -> PathBuf {
        self.app_data_dir.join("downloads")
    }
    pub fn torrent_cache(&self) -> PathBuf {
        self.cache_dir().join("torrents")
    }
    pub fn cache_dir(&self) -> PathBuf {
        self.app_data_dir.join("cache")
    }
    pub fn stream_cache(&self) -> PathBuf {
        self.cache_dir().join("stream")
    }
    pub fn config_dir(&self) -> PathBuf {
        self.app_data_dir.join("config")
    }
    pub fn yt_dir(&self) -> PathBuf {
        self.app_data_dir.join("yt")
    }

    pub fn ensure_dirs(&self) {
        for dir in [
            self.app_data_dir.clone(),
            self.data_dir(),
            self.download_root(),
            self.torrent_cache(),
            self.cache_dir(),
            self.stream_cache(),
            self.config_dir(),
            self.yt_dir(),
        ] {
            let _ = std::fs::create_dir_all(dir);
        }
    }

    pub fn settings_file(&self) -> PathBuf {
        self.config_dir().join("pirachest_settings.json")
    }
    pub fn legacy_settings_file(&self) -> PathBuf {
        self.config_dir().join("minerva_settings.json")
    }
    pub fn continue_file(&self) -> PathBuf {
        self.config_dir().join("pirachest_continue.json")
    }
    pub fn music_library_file(&self) -> PathBuf {
        self.config_dir().join("pirachest_music_library.json")
    }
    pub fn playlists_file(&self) -> PathBuf {
        self.config_dir().join("pirachest_playlists.json")
    }
    pub fn download_queue_file(&self) -> PathBuf {
        self.config_dir().join("pirachest_downloads.json")
    }
    pub fn search_history_file(&self) -> PathBuf {
        self.config_dir().join("pirachest_search_history.json")
    }

    /// `default_download_dir` from upstream: root for Minerva, named subfolder for the rest.
    pub fn default_download_dir(&self, attr: &str) -> String {
        let sub = DOWNLOAD_DIR_SUBFOLDERS.iter().find(|(k, _)| *k == attr).map(|(_, v)| *v).unwrap_or("");
        if sub.is_empty() {
            self.download_root().to_string_lossy().into_owned()
        } else {
            self.download_root().join(sub).to_string_lossy().into_owned()
        }
    }

    /// `download_dir_changes` from upstream.
    pub fn download_dir_changes(&self, root: &str, subfolders: bool) -> Vec<(String, String)> {
        let root_norm = normalize_path(Path::new(root));
        let mut changes = vec![("download_dir".to_string(), root_norm.clone())];
        for (attr, sub) in DOWNLOAD_DIR_SUBFOLDERS {
            let value = if subfolders && !sub.is_empty() {
                Path::new(&root_norm).join(sub).to_string_lossy().into_owned()
            } else {
                root_norm.clone()
            };
            changes.push((attr.to_string(), value));
        }
        changes
    }
}

fn expand_home(value: &str) -> PathBuf {
    if let Some(rest) = value.strip_prefix("~/").or_else(|| value.strip_prefix("~\\")) {
        if let Some(home) = std::env::var_os("USERPROFILE").or_else(|| std::env::var_os("HOME")) {
            return PathBuf::from(home).join(rest);
        }
    }
    PathBuf::from(value)
}

/// Lexical normalisation (no filesystem access), like `os.path.normpath`.
pub fn normalize_path(path: &Path) -> String {
    use std::path::Component;
    let mut parts: Vec<String> = Vec::new();
    let mut prefix = String::new();
    let sep = if path.to_string_lossy().contains('\\') || cfg!(windows) {
        "\\"
    } else {
        "/"
    };
    for comp in path.components() {
        match comp {
            Component::Prefix(p) => prefix = p.as_os_str().to_string_lossy().into_owned(),
            Component::RootDir => prefix.push_str(sep),
            Component::CurDir => {}
            Component::ParentDir => {
                if parts.last().map(|s| s != "..").unwrap_or(false) {
                    parts.pop();
                } else if prefix.is_empty() {
                    parts.push("..".into());
                }
            }
            Component::Normal(n) => parts.push(n.to_string_lossy().into_owned()),
        }
    }
    if prefix.is_empty() {
        if parts.is_empty() { ".".into() } else { parts.join(sep) }
    } else {
        format!("{prefix}{}", parts.join(sep))
    }
}

/// Best-effort free-space probe. Returns `None` when it cannot be determined.
pub fn free_space_bytes(path: &Path) -> Option<u64> {
    let mut probe = path.to_path_buf();
    while !probe.exists() {
        if !probe.pop() {
            return None;
        }
    }
    fs2_free_space(&probe)
}

#[cfg(windows)]
fn fs2_free_space(path: &Path) -> Option<u64> {
    // Avoid pulling in a whole disk-usage crate for one call: use the Win32 API directly.
    #[repr(C)]
    #[allow(non_snake_case)]
    struct ULARGE_INTEGER {
        LowPart: u32,
        HighPart: u32,
    }
    extern "system" {
        fn GetDiskFreeSpaceExW(
            lpDirectoryName: *const u16,
            lpFreeBytesAvailable: *mut ULARGE_INTEGER,
            lpTotalNumberOfBytes: *mut ULARGE_INTEGER,
            lpTotalNumberOfFreeBytes: *mut ULARGE_INTEGER,
        ) -> i32;
    }
    let mut wide: Vec<u16> = path.as_os_str().encode_wide().collect();
    wide.push(0);
    let mut free = ULARGE_INTEGER { LowPart: 0, HighPart: 0 };
    let mut total = ULARGE_INTEGER { LowPart: 0, HighPart: 0 };
    let mut total_free = ULARGE_INTEGER { LowPart: 0, HighPart: 0 };
    let ok = unsafe { GetDiskFreeSpaceExW(wide.as_ptr(), &mut free, &mut total, &mut total_free) };
    if ok == 0 {
        None
    } else {
        Some(((free.HighPart as u64) << 32) | free.LowPart as u64)
    }
}

#[cfg(windows)]
use std::os::windows::ffi::OsStrExt;

#[cfg(not(windows))]
fn fs2_free_space(_path: &Path) -> Option<u64> {
    None
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn default_paths_follow_upstream_layout() {
        let p = Paths { app_data_dir: PathBuf::from("/tmp/pirachest-test") };
        assert!(p.db_path().ends_with("index/minerva_index.db") || p.db_path().ends_with("index\\minerva_index.db"));
        assert!(p.default_download_dir("download_dir_minerva").ends_with("downloads"));
        assert!(p.default_download_dir("download_dir_music").ends_with("music"));
        let changes = p.download_dir_changes("D:\\Games", true);
        assert_eq!(changes[0].1, "D:\\Games");
        assert!(changes.iter().any(|(k, v)| k == "download_dir_music" && v.ends_with("music")));
        let flat = p.download_dir_changes("D:\\Games", false);
        assert!(flat.iter().all(|(_, v)| v == "D:\\Games"));
    }
}
