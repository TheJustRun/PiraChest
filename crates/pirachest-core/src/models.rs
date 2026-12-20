//! File-safety classification and source assessment (port of upstream `core/models.py`).
//!
//! Upstream uses this to warn users about risky file types in torrents / repacks before
//! they download or open them. The logic and wording are kept identical.

use once_cell::sync::Lazy;
use regex::Regex;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct FileSafety {
    pub kind: &'static str,
    pub label: String,
    pub risk: &'static str,
    pub reason: &'static str,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SourceSafety {
    pub level: &'static str,
    pub summary: String,
    pub details: String,
    pub highlighted: Vec<String>,
}

/// `_FILE_KINDS` in upstream order.
const FILE_KINDS: &[(&str, &[&str])] = &[
    ("video", &[".mkv", ".mp4", ".avi", ".m4v", ".mov", ".webm", ".wmv", ".flv", ".mpg", ".mpeg", ".ts", ".m2ts", ".vob", ".3gp", ".ogv"]),
    ("audio", &[".mp3", ".flac", ".m4a", ".aac", ".ogg", ".opus", ".wav", ".wma", ".alac", ".ape", ".wv", ".tta", ".dsf", ".dff", ".m4b"]),
    ("subtitle", &[".srt", ".ass", ".ssa", ".vtt", ".sub", ".idx", ".sup"]),
    ("archive", &[".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".zst", ".tgz", ".tbz2", ".lz", ".lzma"]),
    ("disc", &[".iso", ".img", ".mdf", ".mds", ".nrg", ".cue", ".bin", ".cso", ".chd", ".gcm", ".wbfs", ".xci", ".nsp"]),
    ("rom", &[".nes", ".sfc", ".smc", ".gba", ".gbc", ".gb", ".nds", ".n64", ".z64", ".v64", ".gen", ".md", ".sms", ".gg", ".pce", ".a26", ".a78", ".ws", ".wsc", ".3ds", ".cia", ".rvz"]),
    ("installer", &[".exe", ".msi", ".msix", ".appx", ".dmg", ".pkg", ".apk", ".jar"]),
    ("document", &[".pdf", ".txt", ".rtf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".odt", ".ods", ".odp", ".nfo", ".md", ".csv", ".json", ".xml"]),
    ("ebook", &[".epub", ".mobi", ".azw", ".azw3", ".fb2", ".cbz", ".cbr", ".cb7", ".djvu"]),
    ("image", &[".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".tif", ".tiff", ".svg", ".ico", ".heic"]),
    ("stream", &[".m3u8", ".mpd"]),
];

const DANGEROUS_EXTENSIONS: &[&str] = &[
    ".bat", ".cmd", ".com", ".cpl", ".hta", ".js", ".jse", ".lnk", ".msc", ".pif", ".ps1", ".psm1", ".reg", ".scr",
    ".url", ".vbe", ".vbs", ".wsf", ".wsh",
];
const MACRO_EXTENSIONS: &[&str] = &[".docm", ".dotm", ".xlsm", ".xltm", ".xlam", ".pptm", ".potm", ".ppam"];
const INSTALLER_EXTENSIONS: &[&str] = &[".exe", ".msi", ".msix", ".appx", ".dmg", ".pkg", ".apk", ".jar"];

static DOUBLE_EXTENSION_RE: Lazy<Regex> = Lazy::new(|| {
    Regex::new(
        r"(?i)\.(?:jpe?g|png|gif|webp|bmp|mp4|mkv|avi|mov|webm|mp3|flac|wav|m4a|pdf|epub|docx?|xlsx?|pptx?|txt|nfo|zip|rar|7z|iso)\.(?:exe|scr|com|bat|cmd|ps1|vbs|js|jse|wsf|hta|lnk|pif|msi)$",
    )
    .expect("valid double-extension regex")
});

fn reason(kind: &str) -> &'static str {
    match kind {
        "video" => "Playable video file",
        "audio" => "Playable audio file",
        "subtitle" => "Subtitle file",
        "archive" => "Compressed archive; inspect before extracting",
        "disc" => "Disc or cartridge image",
        "rom" => "Game ROM image",
        "installer" => "Windows installer or executable program",
        "document" => "Document file",
        "ebook" => "E-book file",
        "image" => "Image file",
        "stream" => "Streaming playlist",
        "script" => "Script or shortcut that can run code when opened",
        "shortcut" => "Shortcut that can launch another program",
        "batch" => "Batch script that runs commands when opened",
        "macro" => "Document with macros; macros can run code",
        _ => "No executable extension detected",
    }
}

fn base_name(name: &str) -> String {
    let replaced = name.replace('\\', "/");
    replaced.rsplit('/').next().unwrap_or("").trim().to_string()
}

fn extension_of(base: &str) -> String {
    let lower = base.to_ascii_lowercase();
    match lower.rfind('.') {
        Some(idx) => lower[idx..].to_string(),
        None => String::new(),
    }
}

pub fn classify_file(name: &str) -> FileSafety {
    let base = base_name(name);
    let ext = extension_of(&base);
    let label = if ext.is_empty() { "no ext".to_string() } else { ext.trim_start_matches('.').to_string() };
    if base.is_empty() {
        return FileSafety { kind: "other", label: "no ext".into(), risk: "ok", reason: reason("other") };
    }
    if DOUBLE_EXTENSION_RE.is_match(&base) {
        return FileSafety {
            kind: "script",
            label,
            risk: "dangerous",
            reason: "A media or document name ends in an executable extension",
        };
    }
    if DANGEROUS_EXTENSIONS.contains(&ext.as_str()) {
        let kind = match ext.as_str() {
            ".bat" => "batch",
            ".lnk" | ".url" => "shortcut",
            _ => "script",
        };
        return FileSafety { kind, label, risk: "dangerous", reason: reason(kind) };
    }
    if MACRO_EXTENSIONS.contains(&ext.as_str()) {
        return FileSafety { kind: "macro", label, risk: "caution", reason: reason("macro") };
    }
    if INSTALLER_EXTENSIONS.contains(&ext.as_str()) {
        return FileSafety { kind: "installer", label, risk: "caution", reason: reason("installer") };
    }
    for (kind, extensions) in FILE_KINDS {
        if extensions.contains(&ext.as_str()) {
            return FileSafety { kind, label, risk: "ok", reason: reason(kind) };
        }
    }
    if ext.is_empty() {
        return FileSafety { kind: "other", label: "no ext".into(), risk: "ok", reason: reason("other") };
    }
    FileSafety { kind: "other", label, risk: "ok", reason: "Unrecognised file type" }
}

fn context_key(context: &str) -> &'static str {
    let text = context.trim().to_ascii_lowercase();
    if text.contains("repack") {
        return "repack";
    }
    if ["game", "console", "rom"].iter().any(|t| text.contains(t)) {
        return "game";
    }
    if ["movie", "tv", "video", "series", "anime", "stream"].iter().any(|t| text.contains(t)) {
        return "video";
    }
    if ["music", "audio", "album", "song"].iter().any(|t| text.contains(t)) {
        return "audio";
    }
    if ["book", "manga", "ebook", "comic"].iter().any(|t| text.contains(t)) {
        return "ebook";
    }
    if ["app", "software", "program", "tool"].iter().any(|t| text.contains(t)) {
        return "software";
    }
    "other"
}

fn expected_kinds(context: &str) -> &'static [&'static str] {
    match context_key(context) {
        "repack" => &["installer", "batch", "archive", "disc", "rom", "document", "image", "other"],
        "game" => &["installer", "archive", "disc", "rom", "document", "image", "other"],
        "software" => &["installer", "archive", "disc", "document", "image", "other"],
        "audio" => &["audio", "subtitle", "archive", "image", "document", "other"],
        "ebook" => &["ebook", "document", "archive", "image", "subtitle", "other"],
        // `video` is also the fallback for unrecognised contexts in upstream.
        _ => &["video", "subtitle", "stream", "archive", "image", "document", "other"],
    }
}

/// Port of `assess_source_files`. Accepts any file names / paths.
pub fn assess_source_files<S: AsRef<str>>(files: &[S], context: &str, title: &str) -> SourceSafety {
    let names: Vec<String> = files
        .iter()
        .map(|f| base_name(f.as_ref()))
        .filter(|n| !n.is_empty())
        .collect();
    let expected = expected_kinds(context);
    if names.is_empty() {
        if !title.is_empty() {
            let info = classify_file(title);
            if info.risk != "ok" && !(info.kind == "batch" && expected.contains(&info.kind)) {
                return SourceSafety {
                    level: info.risk,
                    summary: format!("{} file", info.label),
                    details: info.reason.to_string(),
                    highlighted: vec![title.to_string()],
                };
            }
        }
        return SourceSafety {
            level: "ok",
            summary: "File types look expected".into(),
            details: String::new(),
            highlighted: Vec::new(),
        };
    }
    let mut dangerous: Vec<String> = Vec::new();
    let mut caution: Vec<String> = Vec::new();
    for name in &names {
        let info = classify_file(name);
        if info.risk == "dangerous" {
            if info.kind == "batch" && expected.contains(&info.kind) {
                continue;
            }
            dangerous.push(name.clone());
        } else if info.risk == "caution" && !expected.contains(&info.kind) {
            caution.push(name.clone());
        } else if !expected.contains(&info.kind) {
            caution.push(name.clone());
        }
    }
    let details_for = |label: &str, list: &[String]| -> String {
        let mut details = format!("{label}: {}", list.iter().take(3).cloned().collect::<Vec<_>>().join(", "));
        if list.len() > 3 {
            details.push_str(&format!(" and {} more", list.len() - 3));
        }
        details
    };
    if !dangerous.is_empty() {
        return SourceSafety {
            level: "dangerous",
            summary: format!("{} risky file type(s)", dangerous.len()),
            details: details_for("Risky file types", &dangerous),
            highlighted: dangerous,
        };
    }
    if !caution.is_empty() {
        return SourceSafety {
            level: "caution",
            summary: "Review file types".into(),
            details: details_for("Review these files", &caution),
            highlighted: caution,
        };
    }
    SourceSafety {
        level: "ok",
        summary: "File types look expected".into(),
        details: String::new(),
        highlighted: Vec::new(),
    }
}

/// Port of `assess_title`.
pub fn assess_title(title: &str, context: &str) -> Option<SourceSafety> {
    let info = classify_file(title);
    if info.risk == "ok" {
        return None;
    }
    let expected = expected_kinds(context);
    if info.kind == "batch" && expected.contains(&info.kind) {
        return None;
    }
    if info.risk == "caution" && expected.contains(&info.kind) {
        return None;
    }
    Some(SourceSafety {
        level: info.risk,
        summary: format!("{} file", info.label),
        details: info.reason.to_string(),
        highlighted: vec![base_name(title)],
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ordinary_media_is_safe() {
        let f = classify_file("Game.Name.Part1.rar");
        assert_eq!(f.kind, "archive");
        assert_eq!(f.risk, "ok");
        assert_eq!(f.reason, "Compressed archive; inspect before extracting");
        assert_eq!(classify_file("song.FLAC").kind, "audio");
        assert_eq!(classify_file("clip.mkv").kind, "video");
        assert_eq!(classify_file("cover.jpg").kind, "image");
        assert_eq!(classify_file("manual.pdf").kind, "document");
        assert_eq!(classify_file("game.nes").kind, "rom");
        assert_eq!(classify_file("disc.iso").kind, "disc");
        assert_eq!(classify_file("playlist.m3u8").kind, "stream");
        assert_eq!(classify_file("readme").kind, "other");
        assert_eq!(classify_file("readme").reason, "No executable extension detected");
        assert_eq!(classify_file("data.xyz").reason, "Unrecognised file type");
    }

    #[test]
    fn dangerous_and_caution_types() {
        let bat = classify_file("C:\\Downloads\\install.bat");
        assert_eq!((bat.kind, bat.risk, bat.label.as_str()), ("batch", "dangerous", "bat"));
        assert_eq!(classify_file("run.cmd").kind, "script");
        assert_eq!(classify_file("thing.lnk").kind, "shortcut");
        assert_eq!(classify_file("photo.jpg.exe").kind, "script");
        assert_eq!(classify_file("photo.jpg.exe").reason, "A media or document name ends in an executable extension");
        let exe = classify_file("setup.exe");
        assert_eq!((exe.kind, exe.risk), ("installer", "caution"));
        let docm = classify_file("letter.docm");
        assert_eq!((docm.kind, docm.risk), ("macro", "caution"));
    }

    #[test]
    fn source_assessment_contexts() {
        let repack = assess_source_files(&["setup.exe", "data.bin", "readme.txt"], "repack", "");
        assert_eq!(repack.level, "ok", "installers are expected in a repack: {repack:?}");

        let sneaky = assess_source_files(&["setup.exe", "readme.txt.lnk", "run.bat"], "music", "");
        assert_eq!(sneaky.level, "dangerous");
        assert_eq!(sneaky.summary, "2 risky file type(s)");
        assert_eq!(sneaky.details, "Risky file types: readme.txt.lnk, run.bat");
        assert_eq!(sneaky.highlighted, vec!["readme.txt.lnk", "run.bat"]);

        let video = assess_source_files(&["episode.mkv", "episode.srt"], "tv", "");
        assert_eq!(video.level, "ok");
        let odd = assess_source_files(&["movie.mkv", "script.py", "thing.bin"], "anime", "");
        assert_eq!(odd.level, "caution");
        assert_eq!(odd.summary, "Review file types");
        // `other` is allowed for video contexts, so script.py passes; .bin is a disc image.
        assert_eq!(odd.details, "Review these files: thing.bin");
        assert_eq!(odd.highlighted, vec!["thing.bin"]);

        let many = assess_source_files(&["a.bat", "b.bat", "c.bat", "d.bat", "e.bat"], "video", "");
        assert_eq!(many.details, "Risky file types: a.bat, b.bat, c.bat and 2 more");
    }

    #[test]
    fn title_assessment() {
        assert!(assess_title("Some Game (2024)", "repack").is_none());
        assert!(assess_title("installer.exe", "repack").is_none(), "installers are expected for repacks");
        let risky = assess_title("Totally Legit Song.exe", "audio").unwrap();
        assert_eq!(risky.level, "caution");
        let link = assess_title("Album.zip.lnk", "music").unwrap();
        assert_eq!(link.level, "dangerous");
        let empty = assess_source_files::<&str>(&[], "video", "video.mp4.exe");
        assert_eq!(empty.level, "dangerous");
        let _ = (empty.highlighted.len(),);
    }
}
