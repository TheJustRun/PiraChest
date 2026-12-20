//! HTTP download manager: queue, pause, resume, cancel, persist.
//!
//! Upstream combines HTTP downloads with a libtorrent session (`core/downloader.py`, 2900
//! lines). This Rust rebuild ports the HTTP side: segmented-free direct downloads with
//! `.part` files, HTTP Range resume, a bounded concurrent queue (`max_active_downloads`),
//! progress/speed reporting and queue persistence in `config/pirachest_downloads.json`.
//! Torrent / magnet downloading is not implemented (Minerva `.torrent` files are fetched
//! to the torrent cache for use in an external client instead).

use crate::config::Paths;
use crate::util::{filename_from_url, now_millis, sanitize_filename};
use serde::{Deserialize, Serialize};
use std::collections::{HashMap, HashSet};
use std::fs::{File, OpenOptions};
use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum DownloadStatus {
    Queued,
    Downloading,
    Paused,
    Completed,
    Failed,
    Cancelled,
}

impl DownloadStatus {
    pub fn label(&self) -> &'static str {
        match self {
            DownloadStatus::Queued => "Queued",
            DownloadStatus::Downloading => "Downloading",
            DownloadStatus::Paused => "Paused",
            DownloadStatus::Completed => "Completed",
            DownloadStatus::Failed => "Failed",
            DownloadStatus::Cancelled => "Cancelled",
        }
    }
    pub fn is_active(&self) -> bool {
        matches!(self, DownloadStatus::Queued | DownloadStatus::Downloading)
    }
    pub fn is_finished(&self) -> bool {
        matches!(self, DownloadStatus::Completed | DownloadStatus::Cancelled | DownloadStatus::Failed)
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DownloadItem {
    pub id: String,
    pub url: String,
    pub filename: String,
    /// Final destination path (file). While downloading, data lives in `<dest_path>.part`.
    pub dest_path: String,
    pub category: String,
    pub status: DownloadStatus,
    #[serde(default)]
    pub total_bytes: u64,
    #[serde(default)]
    pub downloaded_bytes: u64,
    #[serde(default)]
    pub speed_bps: u64,
    #[serde(default)]
    pub error: Option<String>,
    #[serde(default)]
    pub created_at: i64,
    #[serde(default)]
    pub completed_at: Option<i64>,
    #[serde(default)]
    pub title: String,
    /// Informational: Minerva file id when the download came from the ROM browser.
    #[serde(default)]
    pub file_id: Option<i64>,
}

impl DownloadItem {
    pub fn progress(&self) -> f32 {
        if self.status == DownloadStatus::Completed {
            return 1.0;
        }
        if self.total_bytes == 0 {
            return 0.0;
        }
        (self.downloaded_bytes as f64 / self.total_bytes as f64).clamp(0.0, 1.0) as f32
    }

    pub fn part_path(&self) -> PathBuf {
        PathBuf::from(format!("{}.part", self.dest_path))
    }

    pub fn display_name(&self) -> &str {
        if self.title.is_empty() { &self.filename } else { &self.title }
    }
}

#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct DownloadStats {
    pub active: usize,
    pub queued: usize,
    pub paused: usize,
    pub completed: usize,
    pub failed: usize,
    pub total: usize,
    pub total_speed_bps: u64,
}

#[derive(Default)]
struct Control {
    pause: bool,
    cancel: bool,
}

struct State {
    items: Vec<DownloadItem>,
    running: HashSet<String>,
}

struct Shared {
    paths: Paths,
    state: Mutex<State>,
    controls: Mutex<HashMap<String, Control>>,
    client: reqwest::blocking::Client,
    counter: AtomicU64,
    max_active: AtomicUsize,
    persist_gate: Mutex<Instant>,
}

/// Cheap-to-clone handle to the download queue.
#[derive(Clone)]
pub struct DownloadManager {
    shared: Arc<Shared>,
}

fn unique_dest(dir: &Path, filename: &str) -> PathBuf {
    let base = sanitize_filename(filename, "download.bin");
    let path = dir.join(&base);
    if !path.exists() {
        return path;
    }
    let (stem, ext) = match base.rfind('.') {
        Some(idx) if idx > 0 => (&base[..idx], &base[idx..]),
        _ => (base.as_str(), ""),
    };
    for n in 1..10_000 {
        let candidate = dir.join(format!("{stem} ({n}){ext}"));
        if !candidate.exists() {
            return candidate;
        }
    }
    dir.join(format!("{stem} (overflow){ext}"))
}

impl DownloadManager {
    pub fn new(paths: &Paths, max_active: usize) -> Self {
        let client = reqwest::blocking::Client::builder()
            .user_agent(format!("{}/{} (Rust rebuild)", crate::version::app_name(), crate::version::VERSION))
            .connect_timeout(Duration::from_secs(20))
            .build()
            .expect("HTTP client");
        let manager = Self {
            shared: Arc::new(Shared {
                paths: paths.clone(),
                state: Mutex::new(State { items: Vec::new(), running: HashSet::new() }),
                controls: Mutex::new(HashMap::new()),
                client,
                counter: AtomicU64::new(1),
                max_active: AtomicUsize::new(max_active.max(1)),
                persist_gate: Mutex::new(Instant::now() - Duration::from_secs(10)),
            }),
        };
        manager.load_queue();
        manager
    }

    fn queue_file(&self) -> PathBuf {
        self.shared.paths.download_queue_file()
    }

    fn load_queue(&self) {
        let Ok(text) = std::fs::read_to_string(self.queue_file()) else { return };
        let Ok(mut items) = serde_json::from_str::<Vec<DownloadItem>>(&text) else { return };
        for item in &mut items {
            if item.status == DownloadStatus::Downloading {
                item.status = DownloadStatus::Paused;
            }
            item.speed_bps = 0;
            // Recompute the bytes already on disk so resume continues where it stopped.
            if matches!(item.status, DownloadStatus::Paused | DownloadStatus::Failed | DownloadStatus::Queued) {
                item.downloaded_bytes = std::fs::metadata(item.part_path()).map(|m| m.len()).unwrap_or(0);
            }
        }
        {
            let mut st = self.shared.state.lock().unwrap();
            st.items = items;
        }
        self.pump();
    }

    /// Persist the queue (throttled unless `force`).
    pub fn persist(&self, force: bool) {
        {
            let mut gate = self.shared.persist_gate.lock().unwrap();
            if !force && gate.elapsed() < Duration::from_millis(800) {
                return;
            }
            *gate = Instant::now();
        }
        let items: Vec<DownloadItem> = { self.shared.state.lock().unwrap().items.clone() };
        let file = self.queue_file();
        if let Some(parent) = file.parent() {
            let _ = std::fs::create_dir_all(parent);
        }
        if let Ok(payload) = serde_json::to_string_pretty(&items) {
            let tmp = file.with_extension("json.tmp");
            if std::fs::write(&tmp, payload).is_ok() {
                let _ = std::fs::rename(&tmp, &file);
            }
        }
    }

    pub fn set_max_active(&self, max_active: usize) {
        self.shared.max_active.store(max_active.max(1), Ordering::Relaxed);
        self.pump();
    }

    pub fn max_active(&self) -> usize {
        self.shared.max_active.load(Ordering::Relaxed)
    }

    fn next_id(&self) -> String {
        let n = self.shared.counter.fetch_add(1, Ordering::Relaxed);
        format!("dl-{:x}-{:04x}", now_millis(), n)
    }

    fn dest_taken(&self, dest: &Path) -> bool {
        let st = self.shared.state.lock().unwrap();
        st.items.iter().any(|i| Path::new(&i.dest_path) == dest && !i.status.is_finished())
    }

    /// Queue a direct HTTP download. If `filename` is `None` it is derived from the URL.
    /// Returns the new item id.
    pub fn add(&self, url: &str, dest_dir: &Path, filename: Option<&str>, category: &str, title: &str, file_id: Option<i64>) -> String {
        let name = match filename.map(|f| f.trim()).filter(|f| !f.is_empty()) {
            Some(f) => sanitize_filename(f, "download.bin"),
            None => filename_from_url(url).map(|f| sanitize_filename(&f, "download.bin")).unwrap_or_else(|| "download.bin".to_string()),
        };
        let _ = std::fs::create_dir_all(dest_dir);
        // Avoid clobbering an existing file or another pending download with the same name.
        let mut dest = unique_dest(dest_dir, &name);
        let mut n = 1;
        let (stem, ext) = match name.rfind('.') {
            Some(idx) if idx > 0 => (name[..idx].to_string(), name[idx..].to_string()),
            _ => (name.clone(), String::new()),
        };
        while self.dest_taken(&dest) {
            dest = dest_dir.join(format!("{stem} ({n}){ext}"));
            n += 1;
        }
        let id = self.next_id();
        let item = DownloadItem {
            id: id.clone(),
            url: url.to_string(),
            filename: dest.file_name().map(|f| f.to_string_lossy().into_owned()).unwrap_or(name),
            dest_path: dest.to_string_lossy().into_owned(),
            category: category.to_string(),
            status: DownloadStatus::Queued,
            total_bytes: 0,
            downloaded_bytes: std::fs::metadata(format!("{}.part", dest.to_string_lossy())).map(|m| m.len()).unwrap_or(0),
            speed_bps: 0,
            error: None,
            created_at: now_millis(),
            completed_at: None,
            title: title.to_string(),
            file_id,
        };
        self.shared.state.lock().unwrap().items.push(item);
        self.persist(true);
        self.pump();
        id
    }

    /// Convenience for the Minerva browser: fetch the `.torrent` file into the torrent cache.
    pub fn add_minerva_torrent(&self, torrent_file: &str, title: &str, file_id: Option<i64>) -> String {
        let url = crate::minerva::indexer::torrent_url(torrent_file);
        let name = if torrent_file.to_ascii_lowercase().ends_with(".torrent") {
            torrent_file.to_string()
        } else {
            format!("{torrent_file}.torrent")
        };
        let dir = self.shared.paths.torrent_cache();
        self.add(&url, &dir, Some(&name), "minerva_torrent", title, file_id)
    }

    pub fn items(&self) -> Vec<DownloadItem> {
        let mut items = self.shared.state.lock().unwrap().items.clone();
        items.sort_by(|a, b| b.created_at.cmp(&a.created_at).then(b.id.cmp(&a.id)));
        items
    }

    pub fn get(&self, id: &str) -> Option<DownloadItem> {
        self.shared.state.lock().unwrap().items.iter().find(|i| i.id == id).cloned()
    }

    pub fn stats(&self) -> DownloadStats {
        let st = self.shared.state.lock().unwrap();
        let mut s = DownloadStats { total: st.items.len(), ..Default::default() };
        for i in &st.items {
            match i.status {
                DownloadStatus::Queued => s.queued += 1,
                DownloadStatus::Downloading => {
                    s.active += 1;
                    s.total_speed_bps += i.speed_bps;
                }
                DownloadStatus::Paused => s.paused += 1,
                DownloadStatus::Completed => s.completed += 1,
                DownloadStatus::Failed => s.failed += 1,
                DownloadStatus::Cancelled => {}
            }
        }
        s
    }

    /// Pause a downloading item (the worker stops after the current chunk) or a queued one.
    pub fn pause(&self, id: &str) -> bool {
        let mut st = self.shared.state.lock().unwrap();
        let Some(item) = st.items.iter_mut().find(|i| i.id == id) else { return false };
        match item.status {
            DownloadStatus::Downloading => {
                let mut c = self.shared.controls.lock().unwrap();
                c.entry(id.to_string()).or_default().pause = true;
                item.speed_bps = 0;
                true
            }
            DownloadStatus::Queued => {
                item.status = DownloadStatus::Paused;
                drop(st);
                self.persist(true);
                true
            }
            _ => false,
        }
    }

    /// Resume a paused/failed/cancelled item (continues from the `.part` file when present).
    pub fn resume(&self, id: &str) -> bool {
        {
            let mut st = self.shared.state.lock().unwrap();
            if st.running.contains(id) {
                // A pause may still be pending; clear it so the worker keeps going.
                if let Some(c) = self.shared.controls.lock().unwrap().get_mut(id) {
                    c.pause = false;
                    return true;
                }
                return false;
            }
            let Some(item) = st.items.iter_mut().find(|i| i.id == id) else { return false };
            if !matches!(item.status, DownloadStatus::Paused | DownloadStatus::Failed | DownloadStatus::Cancelled) {
                return false;
            }
            item.status = DownloadStatus::Queued;
            item.error = None;
            item.speed_bps = 0;
        }
        self.persist(true);
        self.pump();
        true
    }

    /// Cancel an item. Running transfers stop and their `.part` file is deleted.
    pub fn cancel(&self, id: &str) -> bool {
        let mut st = self.shared.state.lock().unwrap();
        let Some(item) = st.items.iter_mut().find(|i| i.id == id) else { return false };
        match item.status {
            DownloadStatus::Downloading => {
                self.shared.controls.lock().unwrap().entry(id.to_string()).or_default().cancel = true;
                true
            }
            DownloadStatus::Queued | DownloadStatus::Paused | DownloadStatus::Failed => {
                item.status = DownloadStatus::Cancelled;
                item.speed_bps = 0;
                let part = item.part_path();
                drop(st);
                let _ = std::fs::remove_file(part);
                self.persist(true);
                true
            }
            _ => false,
        }
    }

    /// Remove an entry from the list. Incomplete `.part` files are deleted; completed files stay.
    pub fn remove(&self, id: &str) -> bool {
        let mut st = self.shared.state.lock().unwrap();
        let Some(pos) = st.items.iter().position(|i| i.id == id) else { return false };
        let item = st.items[pos].clone();
        if st.running.contains(id) {
            self.shared.controls.lock().unwrap().entry(id.to_string()).or_default().cancel = true;
            // The worker will notice the cancel flag, clean up and see the item is gone.
            st.items.remove(pos);
            drop(st);
            self.persist(true);
            return true;
        }
        st.items.remove(pos);
        drop(st);
        if item.status != DownloadStatus::Completed {
            let _ = std::fs::remove_file(item.part_path());
        }
        self.persist(true);
        true
    }

    /// Remove finished/failed/cancelled entries (files on disk are kept).
    pub fn clear_finished(&self) {
        {
            let mut st = self.shared.state.lock().unwrap();
            st.items.retain(|i| !matches!(i.status, DownloadStatus::Completed | DownloadStatus::Cancelled | DownloadStatus::Failed));
        }
        self.persist(true);
    }

    /// Delete only failed/cancelled entries.
    pub fn clear_failed(&self) {
        {
            let mut st = self.shared.state.lock().unwrap();
            st.items.retain(|i| !matches!(i.status, DownloadStatus::Failed | DownloadStatus::Cancelled));
        }
        self.persist(true);
    }

    /// Start queued items while there is spare capacity (FIFO by creation time).
    fn pump(&self) {
        loop {
            let next_id = {
                let mut st = self.shared.state.lock().unwrap();
                if st.running.len() >= self.shared.max_active.load(Ordering::Relaxed) {
                    return;
                }
                let candidate = st
                    .items
                    .iter()
                    .filter(|i| i.status == DownloadStatus::Queued && !st.running.contains(&i.id))
                    .min_by(|a, b| a.created_at.cmp(&b.created_at).then(a.id.cmp(&b.id)))
                    .map(|i| i.id.clone());
                let Some(id) = candidate else { return };
                st.running.insert(id.clone());
                if let Some(item) = st.items.iter_mut().find(|i| i.id == id) {
                    item.status = DownloadStatus::Downloading;
                    item.error = None;
                    item.speed_bps = 0;
                }
                id
            };
            let shared = self.shared.clone();
            let thread_id = next_id.clone();
            let res = std::thread::Builder::new()
                .name(format!("pirachest-dl-{thread_id}"))
                .spawn(move || run_worker(shared, thread_id));
            if let Err(err) = res {
                let mut st = self.shared.state.lock().unwrap();
                st.running.remove(&next_id);
                if let Some(item) = st.items.iter_mut().find(|i| i.id == next_id) {
                    item.status = DownloadStatus::Failed;
                    item.error = Some(format!("Could not start worker thread: {err}"));
                }
            }
        }
    }
}

enum Outcome {
    Completed { downloaded: u64, total: u64 },
    Paused { downloaded: u64, total: u64 },
    Cancelled,
}

fn with_item<F: FnOnce(&mut DownloadItem)>(shared: &Arc<Shared>, id: &str, f: F) {
    let mut st = shared.state.lock().unwrap();
    if let Some(item) = st.items.iter_mut().find(|i| i.id == id) {
        f(item);
    }
}

fn run_worker(shared: Arc<Shared>, id: String) {
    let item = { shared.state.lock().unwrap().items.iter().find(|i| i.id == id).cloned() };
    let Some(item) = item else {
        shared.state.lock().unwrap().running.remove(&id);
        return;
    };
    let result = download_loop(&shared, &item);
    match result {
        Ok(Outcome::Completed { downloaded, total }) => {
            with_item(&shared, &id, |it| {
                it.status = DownloadStatus::Completed;
                it.downloaded_bytes = downloaded;
                it.total_bytes = total.max(it.total_bytes).max(downloaded);
                it.speed_bps = 0;
                it.error = None;
                it.completed_at = Some(now_millis());
            });
        }
        Ok(Outcome::Paused { downloaded, total }) => {
            with_item(&shared, &id, |it| {
                if it.status == DownloadStatus::Downloading {
                    it.status = DownloadStatus::Paused;
                }
                it.downloaded_bytes = downloaded;
                if total > 0 {
                    it.total_bytes = total;
                }
                it.speed_bps = 0;
            });
        }
        Ok(Outcome::Cancelled) => {
            with_item(&shared, &id, |it| {
                it.status = DownloadStatus::Cancelled;
                it.downloaded_bytes = 0;
                it.speed_bps = 0;
            });
        }
        Err(message) => {
            let requested = shared.controls.lock().unwrap().get(&id).map(|c| (c.pause, c.cancel)).unwrap_or((false, false));
            with_item(&shared, &id, |it| {
                it.speed_bps = 0;
                if requested.1 {
                    it.status = DownloadStatus::Cancelled;
                    it.downloaded_bytes = 0;
                } else if requested.0 {
                    it.status = DownloadStatus::Paused;
                } else if it.status == DownloadStatus::Downloading {
                    it.status = DownloadStatus::Failed;
                    it.error = Some(message);
                } else {
                    it.error = Some(message);
                }
            });
            if requested.1 {
                let _ = std::fs::remove_file(item.part_path());
            }
        }
    }
    shared.controls.lock().unwrap().remove(&id);
    shared.state.lock().unwrap().running.remove(&id);
    // Persist and let the queue refill.
    // (`pump` and `persist` are cheap; reconstruct a handle around the shared state.)
    let manager = DownloadManager { shared: shared.clone() };
    manager.persist(true);
    manager.pump();
}

fn download_loop(shared: &Arc<Shared>, item: &DownloadItem) -> Result<Outcome, String> {
    let dest = PathBuf::from(&item.dest_path);
    if let Some(parent) = dest.parent() {
        std::fs::create_dir_all(parent).map_err(|e| format!("Cannot create folder: {e}"))?;
    }
    let part = item.part_path();
    let mut existing = std::fs::metadata(&part).map(|m| m.len()).unwrap_or(0);

    let mut req = shared.client.get(&item.url);
    if existing > 0 {
        req = req.header(reqwest::header::RANGE, format!("bytes={existing}-"));
    }
    let mut resp = req.send().map_err(|e| format!("Request failed: {e}"))?;
    let status = resp.status();
    if status == reqwest::StatusCode::RANGE_NOT_SATISFIABLE && existing > 0 {
        // The partial file is already as large as the remote resource.
        if dest.exists() {
            let _ = std::fs::remove_file(&dest);
        }
        std::fs::rename(&part, &dest).map_err(|e| format!("Cannot finalise file: {e}"))?;
        return Ok(Outcome::Completed { downloaded: existing, total: existing });
    }
    if !status.is_success() {
        return Err(format!("HTTP {}", status.as_u16()));
    }
    let content_len = resp.content_length().unwrap_or(0);
    let total: u64;
    let mut file: File;
    if existing > 0 && status == reqwest::StatusCode::PARTIAL_CONTENT {
        total = resp
            .headers()
            .get(reqwest::header::CONTENT_RANGE)
            .and_then(|v| v.to_str().ok())
            .and_then(|s| s.rsplit('/').next())
            .and_then(|t| t.parse::<u64>().ok())
            .unwrap_or(existing + content_len);
        file = OpenOptions::new().append(true).open(&part).map_err(|e| format!("Cannot open partial file: {e}"))?;
    } else {
        // Fresh download or the server ignored Range: start from zero.
        existing = 0;
        total = content_len;
        file = File::create(&part).map_err(|e| format!("Cannot create file: {e}"))?;
    }
    let mut downloaded = existing;
    with_item(shared, &item.id, |it| {
        it.downloaded_bytes = downloaded;
        it.total_bytes = total;
    });

    let mut buf = vec![0u8; 64 * 1024];
    let mut last_tick = Instant::now();
    let mut last_bytes = downloaded;
    loop {
        let (pause, cancel) = {
            let c = shared.controls.lock().unwrap();
            match c.get(&item.id) {
                Some(c) => (c.pause, c.cancel),
                None => (false, false),
            }
        };
        if cancel {
            let _ = file.flush();
            drop(file);
            let _ = std::fs::remove_file(&part);
            return Ok(Outcome::Cancelled);
        }
        if pause {
            let _ = file.flush();
            return Ok(Outcome::Paused { downloaded, total });
        }
        let n = match resp.read(&mut buf) {
            Ok(n) => n,
            Err(e) => {
                let _ = file.flush();
                return Err(format!("Transfer interrupted: {e}"));
            }
        };
        if n == 0 {
            break;
        }
        file.write_all(&buf[..n]).map_err(|e| format!("Write failed: {e}"))?;
        downloaded += n as u64;
        let now = Instant::now();
        let elapsed = now.duration_since(last_tick);
        if elapsed >= Duration::from_millis(400) {
            let speed = ((downloaded - last_bytes) as f64 / elapsed.as_secs_f64()) as u64;
            last_tick = now;
            last_bytes = downloaded;
            with_item(shared, &item.id, |it| {
                it.downloaded_bytes = downloaded;
                it.total_bytes = total.max(downloaded);
                it.speed_bps = speed;
            });
        }
    }
    file.flush().map_err(|e| format!("Flush failed: {e}"))?;
    drop(file);
    if dest.exists() {
        let _ = std::fs::remove_file(&dest);
    }
    std::fs::rename(&part, &dest).map_err(|e| format!("Cannot finalise file: {e}"))?;
    Ok(Outcome::Completed { downloaded, total: total.max(downloaded) })
}

/// Default per-category destination folders from the user's settings.
pub fn destination_for_category(paths: &Paths, settings: &crate::settings::Settings, category: &str) -> PathBuf {
    let dir = match category {
        "minerva_torrent" => return paths.torrent_cache(),
        "repacks" => &settings.download_dir_repacks,
        "music" => &settings.download_dir_music,
        "anime" => &settings.download_dir_anime,
        "youtube" => &settings.download_dir_youtube,
        "manga" => &settings.download_dir_manga,
        "books" => &settings.download_dir_books,
        "tbhb" => &settings.download_dir_tbhb,
        _ => &settings.download_dir_minerva,
    };
    if dir.trim().is_empty() { paths.download_root() } else { PathBuf::from(dir) }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::net::TcpListener;

    fn temp_paths(tag: &str) -> Paths {
        let dir = std::env::temp_dir().join(format!("pirachest-dl-{tag}-{}-{}", std::process::id(), now_millis()));
        let p = Paths { app_data_dir: dir };
        p.ensure_dirs();
        p
    }

    /// Tiny single-purpose HTTP server: serves a fixed payload, honouring Range requests.
    fn serve(payload: Vec<u8>) -> (String, Arc<std::sync::atomic::AtomicUsize>, std::thread::JoinHandle<()>) {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let addr = listener.local_addr().unwrap();
        let hits = Arc::new(std::sync::atomic::AtomicUsize::new(0));
        let hits2 = hits.clone();
        let handle = std::thread::spawn(move || {
            for stream in listener.incoming().take(8) {
                let Ok(mut stream) = stream else { break };
                let mut buf = [0u8; 4096];
                let n = stream.read(&mut buf).unwrap_or(0);
                let req = String::from_utf8_lossy(&buf[..n]).to_string();
                hits2.fetch_add(1, Ordering::SeqCst);
                let range_start: usize = req
                    .lines()
                    .find_map(|l| l.to_ascii_lowercase().strip_prefix("range: bytes=").map(|r| r.split('-').next().unwrap_or("0").parse().unwrap_or(0)))
                    .unwrap_or(0);
                let body = &payload[range_start.min(payload.len())..];
                let mut head = String::new();
                if range_start > 0 {
                    head.push_str("HTTP/1.1 206 Partial Content\r\n");
                    head.push_str(&format!("Content-Range: bytes {}-{}/{}\r\n", range_start, payload.len().saturating_sub(1), payload.len()));
                } else {
                    head.push_str("HTTP/1.1 200 OK\r\n");
                }
                head.push_str(&format!("Content-Length: {}\r\nConnection: close\r\n\r\n", body.len()));
                let _ = stream.write_all(head.as_bytes());
                let _ = stream.write_all(body);
                let _ = stream.flush();
            }
        });
        (format!("http://{addr}/file.bin"), hits, handle)
    }

    fn wait_until(mut cond: impl FnMut() -> bool, timeout_ms: u64) -> bool {
        let start = Instant::now();
        while start.elapsed() < Duration::from_millis(timeout_ms) {
            if cond() {
                return true;
            }
            std::thread::sleep(Duration::from_millis(25));
        }
        cond()
    }

    #[test]
    fn downloads_and_persists_queue() {
        let payload: Vec<u8> = (0..200_000u32).map(|i| (i % 251) as u8).collect();
        let (url, _hits, _server) = serve(payload.clone());
        let paths = temp_paths("basic");
        let mgr = DownloadManager::new(&paths, 2);
        let id = mgr.add(&url, &paths.download_root(), Some("payload.bin"), "other", "Payload", None);
        assert!(wait_until(|| mgr.get(&id).map(|i| i.status == DownloadStatus::Completed).unwrap_or(false), 10_000), "download did not complete: {:?}", mgr.get(&id));
        let item = mgr.get(&id).unwrap();
        assert_eq!(item.downloaded_bytes, payload.len() as u64);
        assert_eq!(item.total_bytes, payload.len() as u64);
        assert_eq!(item.progress(), 1.0);
        assert_eq!(std::fs::read(&item.dest_path).unwrap(), payload);
        assert!(!item.part_path().exists());

        // Queue is persisted and reloads as completed.
        let mgr2 = DownloadManager::new(&paths, 2);
        let reloaded = mgr2.get(&id).unwrap();
        assert_eq!(reloaded.status, DownloadStatus::Completed);
        let _ = std::fs::remove_dir_all(&paths.app_data_dir);
    }

    #[test]
    fn pause_then_resume_uses_range() {
        let payload: Vec<u8> = (0..3_000_000u32).map(|i| (i % 253) as u8).collect();
        let (url, hits, _server) = serve(payload.clone());
        let paths = temp_paths("pause");
        let mgr = DownloadManager::new(&paths, 1);
        let id = mgr.add(&url, &paths.download_root(), Some("big.bin"), "other", "", None);
        // Wait for some bytes, then pause.
        let started = wait_until(|| mgr.get(&id).map(|i| i.downloaded_bytes > 0 || i.status == DownloadStatus::Completed).unwrap_or(false), 10_000);
        assert!(started);
        mgr.pause(&id);
        let paused = wait_until(|| mgr.get(&id).map(|i| i.status != DownloadStatus::Downloading).unwrap_or(false), 10_000);
        assert!(paused);
        let mid = mgr.get(&id).unwrap();
        assert!(matches!(mid.status, DownloadStatus::Paused | DownloadStatus::Completed), "{mid:?}");
        if mid.status == DownloadStatus::Paused {
            // Resume and finish.
            assert!(mgr.resume(&id));
            assert!(wait_until(|| mgr.get(&id).map(|i| i.status == DownloadStatus::Completed).unwrap_or(false), 20_000), "{:?}", mgr.get(&id));
            let done = mgr.get(&id).unwrap();
            assert_eq!(std::fs::read(&done.dest_path).unwrap(), payload);
            assert!(hits.load(Ordering::SeqCst) >= 2, "resume should issue a second request");
        }
        let _ = std::fs::remove_dir_all(&paths.app_data_dir);
    }

    #[test]
    fn failed_download_reports_error_and_removes() {
        let paths = temp_paths("fail");
        let mgr = DownloadManager::new(&paths, 1);
        // Port 9 (discard) on localhost is closed -> connection refused quickly.
        let id = mgr.add("http://127.0.0.1:9/nothing.bin", &paths.download_root(), Some("nothing.bin"), "other", "", None);
        assert!(wait_until(|| mgr.get(&id).map(|i| i.status == DownloadStatus::Failed).unwrap_or(false), 15_000), "{:?}", mgr.get(&id));
        let item = mgr.get(&id).unwrap();
        assert!(item.error.as_deref().unwrap_or("").starts_with("Request failed"), "{item:?}");
        let stats = mgr.stats();
        assert_eq!(stats.failed, 1);
        mgr.clear_failed();
        assert!(mgr.get(&id).is_none());
        let _ = std::fs::remove_dir_all(&paths.app_data_dir);
    }

    #[test]
    fn destination_helpers_and_filenames() {
        let paths = temp_paths("dest");
        let settings = crate::settings::Settings::default();
        assert_eq!(destination_for_category(&paths, &settings, "minerva_torrent"), paths.torrent_cache());
        assert!(destination_for_category(&paths, &settings, "music").ends_with("music"));
        let mgr = DownloadManager::new(&paths, 1);
        let a = unique_dest(&paths.download_root(), "a:b?.zip");
        assert!(a.ends_with("a_b_.zip"));
        let _ = mgr;
        let _ = std::fs::remove_dir_all(&paths.app_data_dir);
    }
}
