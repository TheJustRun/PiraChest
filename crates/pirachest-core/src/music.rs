//! Local music library and audio player.
//!
//! Upstream's music page (`core/music/*`, ~3600 lines) streams from YouTube Music and
//! Soulseek and plays through libmpv. This rebuild ports the local-library half: folder
//! scanning for the same audio extensions, tag reading via `lofty`, a JSON library at
//! `config/pirachest_music_local.json`, and playback of local files through `rodio`.

use crate::config::Paths;
use crate::util::{fnv1a64, hex64, now_millis};
use serde::{Deserialize, Serialize};
use std::path::{Path, PathBuf};
use std::time::Duration;

/// Upstream `_LOCAL_EXTS`.
pub const LOCAL_EXTS: &[&str] = &[
    ".mp3", ".m4a", ".m4b", ".aac", ".flac", ".opus", ".ogg", ".oga", ".wav", ".webm", ".mp4", ".mkv", ".mka", ".aiff",
    ".aif", ".ape", ".wv", ".tta", ".dsf", ".dff",
];

pub fn is_audio_path(path: &Path) -> bool {
    match path.extension().and_then(|e| e.to_str()) {
        Some(ext) => {
            let lower = format!(".{}", ext.to_ascii_lowercase());
            LOCAL_EXTS.contains(&lower.as_str())
        }
        None => false,
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct Track {
    pub id: String,
    pub path: String,
    pub title: String,
    #[serde(default)]
    pub artist: String,
    #[serde(default)]
    pub album: String,
    #[serde(default)]
    pub duration_secs: f64,
    #[serde(default)]
    pub track_no: Option<u32>,
    #[serde(default)]
    pub year: Option<u32>,
    #[serde(default)]
    pub genre: Option<String>,
    #[serde(default)]
    pub added_at: i64,
}

impl Track {
    pub fn display_artist(&self) -> &str {
        if self.artist.trim().is_empty() { "Unknown Artist" } else { &self.artist }
    }
    pub fn display_album(&self) -> &str {
        if self.album.trim().is_empty() { "Unknown Album" } else { &self.album }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub enum TrackSort {
    #[default]
    Title,
    Artist,
    Album,
    Duration,
    Added,
}

struct RawTags {
    title: Option<String>,
    artist: Option<String>,
    album: Option<String>,
    duration_secs: Option<f64>,
    track_no: Option<u32>,
    year: Option<u32>,
    genre: Option<String>,
}

fn non_empty(value: Option<std::borrow::Cow<'_, str>>) -> Option<String> {
    value.map(|v| v.trim().to_string()).filter(|v| !v.is_empty())
}

fn read_tags(path: &Path) -> RawTags {
    let mut out = RawTags { title: None, artist: None, album: None, duration_secs: None, track_no: None, year: None, genre: None };
    let tagged = match lofty::read_from_path(path) {
        Ok(t) => t,
        Err(_) => return out,
    };
    {
        use lofty::file::AudioFile;
        let props = tagged.properties();
        let dur = props.duration();
        if dur > Duration::from_millis(0) {
            out.duration_secs = Some(dur.as_secs_f64());
        }
    }
    {
        use lofty::tag::Accessor;
        use lofty::prelude::TaggedFileExt;
        if let Some(tag) = tagged.primary_tag().or_else(|| tagged.first_tag()) {
            out.title = non_empty(tag.title());
            out.artist = non_empty(tag.artist());
            out.album = non_empty(tag.album());
            out.track_no = tag.track();
            out.year = tag.year();
            out.genre = non_empty(tag.genre());
        }
    }
    out
}

/// Extract `(artist, title)` from a file stem such as `Artist - Title`.
fn split_stem(stem: &str) -> (Option<String>, Option<String>) {
    if let Some((left, right)) = stem.split_once(" - ") {
        let a = left.trim();
        let t = right.trim();
        (if a.is_empty() { None } else { Some(a.to_string()) }, if t.is_empty() { None } else { Some(t.to_string()) })
    } else {
        (None, if stem.trim().is_empty() { None } else { Some(stem.trim().to_string()) })
    }
}

/// Read metadata for one audio file. Never fails: missing tags fall back to the file name.
pub fn read_track(path: &Path) -> Track {
    let path_str = path.to_string_lossy().into_owned();
    let id = hex64(fnv1a64(path_str.to_ascii_lowercase().as_bytes()));
    let stem = path.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default();
    let (fs_artist, fs_title) = split_stem(&stem);
    let folder = path.parent().and_then(|p| p.file_name()).map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
    let tags = read_tags(path);
    Track {
        id,
        path: path_str,
        title: tags.title.or(fs_title).unwrap_or_else(|| stem.clone()),
        artist: tags.artist.or(fs_artist).unwrap_or_default(),
        album: tags.album.unwrap_or(folder),
        duration_secs: tags.duration_secs.unwrap_or(0.0),
        track_no: tags.track_no,
        year: tags.year,
        genre: tags.genre,
        added_at: now_millis(),
    }
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct ScanSummary {
    pub added: usize,
    pub skipped_existing: usize,
    pub already_library: usize,
    pub files_seen: usize,
}

/// Local music library persisted in `config/pirachest_music_local.json` (upstream `_LOCAL_FILE`).
pub struct MusicLibrary {
    pub tracks: Vec<Track>,
    pub file: PathBuf,
}

impl MusicLibrary {
    pub fn load(paths: &Paths) -> Self {
        let file = paths.config_dir().join("pirachest_music_local.json");
        let mut tracks: Vec<Track> = std::fs::read_to_string(&file)
            .ok()
            .and_then(|t| serde_json::from_str::<Vec<Track>>(&t).ok())
            .unwrap_or_default();
        // Drop entries whose file disappeared.
        tracks.retain(|t| Path::new(&t.path).is_file());
        Self { tracks, file }
    }

    pub fn save(&self) -> std::io::Result<()> {
        if let Some(parent) = self.file.parent() {
            std::fs::create_dir_all(parent)?;
        }
        let payload = serde_json::to_string_pretty(&self.tracks).map_err(std::io::Error::other)?;
        let tmp = self.file.with_extension("json.tmp");
        std::fs::write(&tmp, payload)?;
        std::fs::rename(&tmp, &self.file)
    }

    fn contains_path(&self, path: &str) -> bool {
        self.tracks.iter().any(|t| t.path.eq_ignore_ascii_case(path))
    }

    /// Add one audio file (any extension is checked). Returns true when added.
    pub fn add_file(&mut self, path: &Path) -> bool {
        if !is_audio_path(path) || !path.is_file() {
            return false;
        }
        let path_str = path.to_string_lossy().into_owned();
        if self.contains_path(&path_str) {
            return false;
        }
        self.tracks.push(read_track(path));
        true
    }

    pub fn add_files(&mut self, files: &[PathBuf]) -> usize {
        let mut added = 0;
        for f in files {
            if self.add_file(f) {
                added += 1;
            }
        }
        if added > 0 {
            let _ = self.save();
        }
        added
    }

    /// Recursively scan a folder for audio files (upstream supports folders and individual files).
    pub fn scan_dir(&mut self, dir: &Path) -> ScanSummary {
        let mut summary = ScanSummary::default();
        for entry in walkdir::WalkDir::new(dir).follow_links(false).into_iter().filter_map(|e| e.ok()) {
            if !entry.file_type().is_file() {
                continue;
            }
            let path = entry.path();
            if !is_audio_path(path) {
                continue;
            }
            summary.files_seen += 1;
            let path_str = path.to_string_lossy().into_owned();
            if self.contains_path(&path_str) {
                summary.already_library += 1;
                continue;
            }
            if self.add_file(path) {
                summary.added += 1;
            } else {
                summary.skipped_existing += 1;
            }
        }
        if summary.added > 0 {
            let _ = self.save();
        }
        summary
    }

    pub fn remove(&mut self, id: &str) -> bool {
        let before = self.tracks.len();
        self.tracks.retain(|t| t.id != id);
        if self.tracks.len() != before {
            let _ = self.save();
            true
        } else {
            false
        }
    }

    /// Case-insensitive substring search across title, artist and album.
    pub fn search(&self, query: &str) -> Vec<&Track> {
        let words: Vec<String> = query.split_whitespace().map(|w| w.to_lowercase()).collect();
        if words.is_empty() {
            return self.sorted(TrackSort::Title);
        }
        let mut hits: Vec<&Track> = self
            .tracks
            .iter()
            .filter(|t| {
                let hay = format!("{} {} {}", t.title, t.artist, t.album).to_lowercase();
                words.iter().all(|w| hay.contains(w.as_str()))
            })
            .collect();
        hits.sort_by(|a, b| a.title.to_lowercase().cmp(&b.title.to_lowercase()));
        hits
    }

    pub fn sorted(&self, sort: TrackSort) -> Vec<&Track> {
        let mut list: Vec<&Track> = self.tracks.iter().collect();
        match sort {
            TrackSort::Title => list.sort_by(|a, b| a.title.to_lowercase().cmp(&b.title.to_lowercase())),
            TrackSort::Artist => list.sort_by(|a, b| {
                a.display_artist().to_lowercase().cmp(&b.display_artist().to_lowercase()).then(a.album.to_lowercase().cmp(&b.album.to_lowercase())).then(a.track_no.cmp(&b.track_no))
            }),
            TrackSort::Album => list.sort_by(|a, b| {
                a.display_album().to_lowercase().cmp(&b.display_album().to_lowercase()).then(a.track_no.cmp(&b.track_no)).then(a.title.to_lowercase().cmp(&b.title.to_lowercase()))
            }),
            TrackSort::Duration => list.sort_by(|a, b| b.duration_secs.partial_cmp(&a.duration_secs).unwrap_or(std::cmp::Ordering::Equal)),
            TrackSort::Added => list.sort_by(|a, b| b.added_at.cmp(&a.added_at).then(a.title.to_lowercase().cmp(&b.title.to_lowercase()))),
        }
        list
    }

    pub fn total_duration_secs(&self) -> f64 {
        self.tracks.iter().map(|t| t.duration_secs).sum()
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PlaybackState {
    Stopped,
    Playing,
    Paused,
}

/// Local audio player backed by `rodio`. Audio device errors are surfaced via `last_error`
/// instead of panicking (e.g. on machines without an output device).
pub struct Player {
    // `OutputStream` must stay alive for playback to continue.
    _stream: Option<rodio::OutputStream>,
    handle: Option<rodio::OutputStreamHandle>,
    sink: Option<rodio::Sink>,
    pub state: PlaybackState,
    pub current: Option<Track>,
    pub queue: Vec<Track>,
    pub queue_index: Option<usize>,
    pub volume: f32,
    pub last_error: Option<String>,
}

impl Default for Player {
    fn default() -> Self {
        Self::new()
    }
}

impl Player {
    pub fn new() -> Self {
        Self {
            _stream: None,
            handle: None,
            sink: None,
            state: PlaybackState::Stopped,
            current: None,
            queue: Vec::new(),
            queue_index: None,
            volume: 0.8,
            last_error: None,
        }
    }

    fn ensure_stream(&mut self) -> Result<(), String> {
        if self.handle.is_some() {
            return Ok(());
        }
        match rodio::OutputStream::try_default() {
            Ok((stream, handle)) => {
                self._stream = Some(stream);
                self.handle = Some(handle);
                Ok(())
            }
            Err(err) => {
                let msg = format!("No audio output device available: {err}");
                self.last_error = Some(msg.clone());
                Err(msg)
            }
        }
    }

    fn start_current(&mut self) -> bool {
        let Some(track) = self.current.clone() else { return false };
        if let Err(err) = self.ensure_stream() {
            self.last_error = Some(err);
            self.state = PlaybackState::Stopped;
            return false;
        }
        let handle = self.handle.as_ref().expect("stream handle");
        match rodio::Sink::try_new(handle) {
            Ok(sink) => {
                let file = match std::fs::File::open(&track.path) {
                    Ok(f) => f,
                    Err(err) => {
                        self.last_error = Some(format!("Cannot open {}: {err}", track.path));
                        self.state = PlaybackState::Stopped;
                        return false;
                    }
                };
                match rodio::Decoder::new(std::io::BufReader::new(file)) {
                    Ok(source) => {
                        sink.set_volume(self.volume);
                        sink.append(source);
                        sink.play();
                        self.sink = Some(sink);
                        self.state = PlaybackState::Playing;
                        self.last_error = None;
                        true
                    }
                    Err(err) => {
                        self.last_error = Some(format!("Unsupported or corrupt audio file: {err}"));
                        self.state = PlaybackState::Stopped;
                        false
                    }
                }
            }
            Err(err) => {
                self.last_error = Some(format!("Could not open audio output: {err}"));
                self.state = PlaybackState::Stopped;
                false
            }
        }
    }

    /// Play a track and remember `queue`/`index` so Next/Previous work.
    pub fn play_track(&mut self, track: Track, queue: Vec<Track>, index: usize) -> bool {
        if let Some(sink) = self.sink.take() {
            sink.stop();
        }
        self.current = Some(track);
        self.queue = queue;
        self.queue_index = Some(index);
        self.start_current()
    }

    pub fn toggle_pause(&mut self) {
        match (&self.sink, self.state) {
            (Some(sink), PlaybackState::Playing) => {
                sink.pause();
                self.state = PlaybackState::Paused;
            }
            (Some(sink), PlaybackState::Paused) => {
                sink.play();
                self.state = PlaybackState::Playing;
            }
            _ => {}
        }
    }

    pub fn stop(&mut self) {
        if let Some(sink) = self.sink.take() {
            sink.stop();
        }
        self.state = PlaybackState::Stopped;
        self.current = None;
        self.queue_index = None;
    }

    pub fn set_volume(&mut self, volume: f32) {
        self.volume = volume.clamp(0.0, 1.0);
        if let Some(sink) = &self.sink {
            sink.set_volume(self.volume);
        }
    }

    /// Advance to the next track in the queue (wraps around). Returns false when the queue is empty.
    pub fn next(&mut self) -> bool {
        let Some(len) = Some(self.queue.len()).filter(|n| *n > 0) else {
            self.stop();
            return false;
        };
        let next_index = match self.queue_index {
            Some(i) => (i + 1) % len,
            None => 0,
        };
        if let Some(sink) = self.sink.take() {
            sink.stop();
        }
        self.current = Some(self.queue[next_index].clone());
        self.queue_index = Some(next_index);
        self.start_current()
    }

    /// Go back to the previous track in the queue (wraps around).
    pub fn previous(&mut self) -> bool {
        let Some(len) = Some(self.queue.len()).filter(|n| *n > 0) else {
            self.stop();
            return false;
        };
        let prev_index = match self.queue_index {
            Some(i) => (i + len - 1) % len,
            None => 0,
        };
        if let Some(sink) = self.sink.take() {
            sink.stop();
        }
        self.current = Some(self.queue[prev_index].clone());
        self.queue_index = Some(prev_index);
        self.start_current()
    }

    /// Call regularly from the UI loop: advances to the next queued track when one finishes.
    pub fn tick(&mut self) {
        if self.state == PlaybackState::Playing {
            if let Some(sink) = &self.sink {
                if sink.empty() {
                    let _ = self.next();
                }
            }
        }
    }
}

/// Convenience used by SailSeek / Home: play a single track without a surrounding queue.
pub fn single_queue(track: &Track) -> Vec<Track> {
    vec![track.clone()]
}

#[cfg(test)]
mod tests {
    use super::*;

    fn temp_dir(tag: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!("pirachest-music-{tag}-{}-{}", std::process::id(), now_millis()));
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn recognises_upstream_extensions() {
        for ext in [".mp3", ".FLAC", ".m4a", ".opus", ".ogg", ".wav", ".mkv", ".dsf"] {
            assert!(is_audio_path(Path::new(&format!("song{ext}"))), "{ext}");
        }
        for ext in [".txt", ".jpg", ".zip", ".torrent", ""] {
            assert!(!is_audio_path(Path::new(&format!("file{ext}"))), "{ext}");
        }
        assert!(!is_audio_path(Path::new("noext")));
    }

    #[test]
    fn reads_metadata_and_falls_back_to_filename() {
        let dir = temp_dir("meta");
        let a = dir.join("Artist Name - Some Song.mp3");
        let b = dir.join("Untagged.flac");
        std::fs::write(&a, b"not really audio").unwrap();
        std::fs::write(&b, b"not really audio").unwrap();
        let ta = read_track(&a);
        assert_eq!(ta.title, "Some Song");
        assert_eq!(ta.artist, "Artist Name");
        assert_eq!(ta.album, dir.file_name().unwrap().to_string_lossy());
        assert_eq!(ta.id.len(), 16);
        let tb = read_track(&b);
        assert_eq!(tb.title, "Untagged");
        assert!(tb.artist.is_empty());
        assert_eq!(tb.display_artist(), "Unknown Artist");
        // Deterministic id for the same path.
        assert_eq!(read_track(&a).id, ta.id);
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn library_scan_search_sort_and_persist() {
        let dir = temp_dir("lib");
        let music_dir = dir.join("Artist - Album");
        std::fs::create_dir_all(&music_dir).unwrap();
        for name in ["01 - Alpha.mp3", "02 - Beta.mp3", "notes.txt"] {
            std::fs::write(music_dir.join(name), b"x").unwrap();
        }
        let paths = Paths { app_data_dir: dir.join("data") };
        paths.ensure_dirs();
        let mut lib = MusicLibrary::load(&paths);
        let summary = lib.scan_dir(&dir);
        assert_eq!(summary.files_seen, 2);
        assert_eq!(summary.added, 2);
        assert_eq!(lib.tracks.len(), 2);
        // Rescanning adds nothing.
        let again = lib.scan_dir(&dir);
        assert_eq!(again.added, 0);
        assert_eq!(again.already_library, 2);

        // "Artist - Album" is the folder -> album; "01 - Alpha" -> artist "01", title "Alpha".
        let hits = lib.search("artist album alpha");
        assert_eq!(hits.len(), 1);
        assert_eq!(hits[0].title, "Alpha");
        assert_eq!(hits[0].display_album(), "Artist - Album");
        assert!(lib.search("beta").len() == 1);
        assert!(lib.search("nothing-like-this").is_empty());

        // Sorting is stable and case-insensitive.
        let titles: Vec<&str> = lib.sorted(TrackSort::Title).iter().map(|t| t.title.as_str()).collect();
        assert_eq!(titles, vec!["Alpha", "Beta"]);

        // Persisted library reloads from disk; missing files are dropped.
        let reloaded = MusicLibrary::load(&paths);
        assert_eq!(reloaded.tracks.len(), 2);
        assert_eq!(reloaded.search("alpha").len(), 1);
        let beta_path = reloaded.tracks.iter().find(|t| t.title == "Beta").unwrap().path.clone();
        std::fs::remove_file(&beta_path).unwrap();
        let mut reloaded = MusicLibrary::load(&paths);
        assert_eq!(reloaded.tracks.len(), 1);
        let only_id = reloaded.tracks[0].id.clone();
        assert!(reloaded.remove(&only_id));
        assert!(reloaded.tracks.is_empty());
        let _ = std::fs::remove_dir_all(&dir);
    }
}
