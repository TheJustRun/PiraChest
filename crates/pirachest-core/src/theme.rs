//! Theme palette resolution (port of the palette engine in upstream `core/theme.py`).
//!
//! Upstream stores themes as JSON palettes whose values may be hex colours, `rgb()/rgba()`,
//! `@role` references or `mix()/alpha()/lift()` expressions. Roles not specified by a theme
//! are derived through `_RULES` from the three "root" roles (`page_bg`, `card_bg`,
//! `primary_text`), then legibility (WCAG contrast) is enforced and text tiers are applied.
//! This module reproduces that pipeline so the built-in theme JSON files render identically.

use once_cell::sync::Lazy;
use regex::Regex;
use serde::Deserialize;
use std::collections::{BTreeMap, HashSet};

pub const PALETTE_ROLES: &[&str] = &[
    "page_bg", "card_bg", "card_hover", "card_border", "muted", "primary_text",
    "input_bg", "input_border", "input_border_hover", "input_border_focus",
    "btn_bg", "btn_border", "btn_hover", "btn_text", "accent",
    "detail_title", "detail_subtitle", "detail_meta", "detail_box_bg", "detail_box_border",
    "state_queued", "state_downloading", "state_verifying", "state_paused",
    "state_seeding", "state_completed", "state_error", "state_cancelled",
    "faint_text", "body_text", "surface_tint", "surface_tint_strong", "surface_border",
    "hover_tint", "inactive_dot", "poster_fallback_bg", "section_card_bg",
    "section_card_border", "scrollbar_handle", "scrollbar_handle_hover", "list_bg",
    "nav_bg", "nav_text", "nav_icon", "nav_selected_bg", "nav_selected_text",
    "nav_selected_icon", "nav_hover_bg",
    "dialog_bg", "dialog_border", "dialog_title_text", "dialog_body_text", "dialog_accent_text",
    "icon_color", "accent_text", "on_accent",
];

const ACCENT_ROLES: &[&str] = &[
    "nav_selected_icon", "nav_selected_text", "input_border_focus", "dialog_accent_text", "detail_subtitle",
];

/// `_RULES` from upstream, in declaration order.
const RULES: &[(&str, &str)] = &[
    ("card_bg", "lift(@page_bg,.035)"),
    ("muted", "mix(@primary_text,@page_bg,.4)"),
    ("accent_text", "@accent"),
    ("on_accent", "#ffffff"),
    ("card_hover", "mix(@card_bg,@primary_text,.06)"),
    ("card_border", "alpha(@primary_text,.08)"),
    ("input_bg", "@card_bg"),
    ("input_border", "alpha(@primary_text,.14)"),
    ("input_border_hover", "alpha(@primary_text,.22)"),
    ("input_border_focus", "@accent"),
    ("btn_bg", "mix(@card_bg,@primary_text,.04)"),
    ("btn_border", "@input_border"),
    ("btn_hover", "mix(@card_bg,@primary_text,.1)"),
    ("btn_text", "@primary_text"),
    ("detail_title", "@primary_text"),
    ("detail_subtitle", "@accent"),
    ("detail_meta", "@muted"),
    ("detail_box_bg", "@card_bg"),
    ("detail_box_border", "@card_border"),
    ("state_paused", "@state_queued"),
    ("state_cancelled", "@state_queued"),
    ("state_completed", "@state_seeding"),
    ("faint_text", "mix(@muted,@page_bg,.25)"),
    ("body_text", "mix(@primary_text,@page_bg,.15)"),
    ("surface_tint", "alpha(@primary_text,.05)"),
    ("surface_tint_strong", "alpha(@primary_text,.09)"),
    ("surface_border", "alpha(@primary_text,.1)"),
    ("hover_tint", "alpha(@primary_text,.06)"),
    ("inactive_dot", "alpha(@primary_text,.22)"),
    ("poster_fallback_bg", "@card_bg"),
    ("section_card_bg", "mix(@card_bg,@primary_text,.05)"),
    ("section_card_border", "@surface_border"),
    ("scrollbar_handle", "alpha(@primary_text,.16)"),
    ("scrollbar_handle_hover", "alpha(@primary_text,.26)"),
    ("list_bg", "alpha(@page_bg,.5)"),
    ("nav_bg", "@page_bg"),
    ("nav_text", "@primary_text"),
    ("nav_icon", "@primary_text"),
    ("nav_selected_bg", "alpha(@primary_text,.12)"),
    ("nav_selected_text", "@accent"),
    ("nav_selected_icon", "@accent"),
    ("nav_hover_bg", "alpha(@primary_text,.07)"),
    ("dialog_bg", "@page_bg"),
    ("dialog_border", "@card_border"),
    ("dialog_title_text", "@primary_text"),
    ("dialog_body_text", "@body_text"),
    ("dialog_accent_text", "@accent"),
    ("icon_color", "@primary_text"),
    ("state_queued", "@muted"),
    ("state_downloading", "@accent"),
    ("state_verifying", "@accent"),
    ("state_seeding", "@accent"),
    ("state_error", "#d13438"),
];

static RGB_RE: Lazy<Regex> = Lazy::new(|| {
    Regex::new(r"(?i)^rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*(?:,\s*([\d.]+)\s*)?\)$").unwrap()
});
static FN_RE: Lazy<Regex> = Lazy::new(|| Regex::new(r"^(alpha|mix|lift)\((.*)\)$").unwrap());

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Rgba {
    pub r: i64,
    pub g: i64,
    pub b: i64,
    pub a: f64,
}

impl Rgba {
    pub fn new(r: i64, g: i64, b: i64, a: f64) -> Self {
        Self { r, g, b, a }
    }
    pub fn rgb(&self) -> [i64; 3] {
        [self.r, self.g, self.b]
    }
    pub fn is_dark(&self) -> bool {
        self.a < 0.5 || lum(self.rgb()) < 0.4
    }
}

fn py_round(x: f64) -> i64 {
    x.round_ties_even() as i64
}

fn clamp_u8(v: f64) -> i64 {
    py_round(v).clamp(0, 255)
}

/// `_parse_rgba`.
pub fn parse_rgba(text: &str) -> Option<Rgba> {
    let t = text.trim();
    if let Some(c) = RGB_RE.captures(t) {
        let r = clamp_u8(c[1].parse::<f64>().ok()?);
        let g = clamp_u8(c[2].parse::<f64>().ok()?);
        let b = clamp_u8(c[3].parse::<f64>().ok()?);
        let a = match c.get(4) {
            None => 1.0,
            Some(m) => {
                let v = m.as_str().parse::<f64>().ok()?;
                if v > 1.0 { (v / 255.0).clamp(0.0, 1.0) } else { v.clamp(0.0, 1.0) }
            }
        };
        return Some(Rgba::new(r, g, b, a));
    }
    if let Some(hex) = t.strip_prefix('#') {
        let mut h: String = hex.to_string();
        if h.len() == 3 || h.len() == 4 {
            h = h.chars().flat_map(|ch| [ch, ch]).collect();
        }
        if h.len() == 6 || h.len() == 8 {
            let mut vals = Vec::new();
            for i in (0..h.len()).step_by(2) {
                vals.push(i64::from_str_radix(&h[i..i + 2], 16).ok()?);
            }
            let a = if vals.len() == 4 { vals[3] as f64 / 255.0 } else { 1.0 };
            return Some(Rgba::new(vals[0], vals[1], vals[2], a));
        }
    }
    None
}

/// `_fmt`.
pub fn fmt(c: Rgba) -> String {
    if c.a >= 0.999 {
        format!("#{:02x}{:02x}{:02x}", c.r, c.g, c.b)
    } else {
        let raw = format!("{:.3}", c.a);
        let trimmed = raw.trim_end_matches('0').trim_end_matches('.');
        let a = if trimmed.is_empty() { "0" } else { trimmed };
        format!("rgba({}, {}, {}, {})", c.r, c.g, c.b, a)
    }
}

fn lin(v: i64) -> f64 {
    let v = v as f64 / 255.0;
    if v <= 0.03928 { v / 12.92 } else { ((v + 0.055) / 1.055).powf(2.4) }
}

fn lum(rgb: [i64; 3]) -> f64 {
    0.2126 * lin(rgb[0]) + 0.7152 * lin(rgb[1]) + 0.0722 * lin(rgb[2])
}

fn ratio(a: [i64; 3], b: [i64; 3]) -> f64 {
    let (mut la, mut lb) = (lum(a), lum(b));
    if la < lb {
        std::mem::swap(&mut la, &mut lb);
    }
    (la + 0.05) / (lb + 0.05)
}

fn flat(c: Rgba, under: [i64; 3]) -> [i64; 3] {
    let a = c.a;
    [
        py_round(c.r as f64 * a + under[0] as f64 * (1.0 - a)),
        py_round(c.g as f64 * a + under[1] as f64 * (1.0 - a)),
        py_round(c.b as f64 * a + under[2] as f64 * (1.0 - a)),
    ]
}

fn toward(rgb: [i64; 3], pole: i64, t: f64) -> [i64; 3] {
    let end = if pole > 0 { 255.0 } else { 0.0 };
    [
        py_round(rgb[0] as f64 + (end - rgb[0] as f64) * t),
        py_round(rgb[1] as f64 + (end - rgb[1] as f64) * t),
        py_round(rgb[2] as f64 + (end - rgb[2] as f64) * t),
    ]
}

fn smooth(lo: f64, hi: f64, x: f64) -> f64 {
    let t = ((x - lo) / (hi - lo)).clamp(0.0, 1.0);
    t * t * (3.0 - 2.0 * t)
}

fn worst(rgb: [i64; 3], a: f64, surfaces: &[[i64; 3]]) -> f64 {
    surfaces
        .iter()
        .map(|s| ratio(flat(Rgba::new(rgb[0], rgb[1], rgb[2], a), *s), *s))
        .fold(f64::INFINITY, f64::min)
}

/// `_legible`: nudges a foreground colour toward white/black until it meets a contrast target.
fn legible(fg: Rgba, surfaces: &[[i64; 3]], target: f64, pole: Option<i64>, flip: bool, floor: f64) -> Rgba {
    let rgb = fg.rgb();
    let a = fg.a;
    if worst(rgb, a, surfaces) >= target {
        return fg;
    }
    let pole = pole.unwrap_or_else(|| {
        let avg = surfaces.iter().map(|s| lum(*s)).sum::<f64>() / surfaces.len() as f64;
        if lum(rgb) >= avg { 1 } else { -1 }
    });
    let search = |p: i64, level: f64| -> Option<[i64; 3]> {
        let best = worst(toward(rgb, p, 1.0), a, surfaces);
        if best < level {
            return None;
        }
        let (mut lo, mut hi) = (0.0_f64, 1.0_f64);
        for _ in 0..18 {
            let mid = (lo + hi) / 2.0;
            if worst(toward(rgb, p, mid), a, surfaces) >= level {
                hi = mid;
            } else {
                lo = mid;
            }
        }
        Some(toward(rgb, p, hi))
    };
    let mut got = search(pole, target);
    if got.is_none() && floor > 0.0 {
        let best = worst(toward(rgb, pole, 1.0), a, surfaces);
        if best >= floor {
            got = search(pole, floor.max(target.min(best * 0.92)));
        }
    }
    if got.is_none() && flip {
        got = search(-pole, target);
    }
    let rgb = got.unwrap_or_else(|| {
        let poles: &[i64] = if flip { &[pole, -pole] } else { &[pole] };
        poles
            .iter()
            .map(|p| toward(rgb, *p, 1.0))
            .max_by(|x, y| worst(*x, a, surfaces).partial_cmp(&worst(*y, a, surfaces)).unwrap_or(std::cmp::Ordering::Equal))
            .unwrap_or(rgb)
    });
    Rgba::new(rgb[0], rgb[1], rgb[2], a)
}

const SURF: &[&str] = &["page_bg", "card_bg", "section_card_bg"];
const SURF2: &[&str] = &["page_bg", "card_bg"];
const NAV_SURF: &[&str] = &["page_bg", "nav_hover_bg", "nav_selected_bg"];
const STATE_ROLES: &[&str] = &[
    "state_queued", "state_downloading", "state_verifying", "state_paused", "state_seeding", "state_completed",
    "state_error", "state_cancelled",
];

/// `_LEGIBILITY`: (role, surfaces, target ratio, follows ink pole, floor).
fn legibility_rules() -> Vec<(&'static str, Vec<&'static str>, f64, bool, f64)> {
    let mut rules: Vec<(&'static str, Vec<&'static str>, f64, bool, f64)> = vec![
        ("primary_text", SURF.to_vec(), 4.5, true, 0.0),
        ("body_text", SURF.to_vec(), 4.5, true, 0.0),
        ("detail_title", SURF.to_vec(), 4.5, true, 0.0),
        ("muted", SURF.to_vec(), 4.0, true, 3.5),
        ("detail_meta", SURF.to_vec(), 4.0, true, 3.5),
        ("faint_text", SURF.to_vec(), 3.0, true, 2.8),
        ("btn_text", vec!["btn_bg"], 4.5, true, 0.0),
        ("nav_text", NAV_SURF.to_vec(), 4.5, true, 0.0),
        ("nav_icon", NAV_SURF.to_vec(), 3.0, true, 0.0),
        ("icon_color", SURF2.to_vec(), 3.0, true, 0.0),
        ("dialog_title_text", vec!["dialog_bg"], 4.5, true, 0.0),
        ("dialog_body_text", vec!["dialog_bg"], 4.5, true, 0.0),
        ("accent_text", SURF.to_vec(), 4.5, false, 3.0),
        ("detail_subtitle", vec!["page_bg", "card_bg", "section_card_bg", "detail_box_bg"], 4.0, false, 3.0),
        ("dialog_accent_text", vec!["dialog_bg"], 4.5, false, 3.0),
        ("nav_selected_text", vec!["page_bg", "nav_selected_bg"], 3.5, false, 2.8),
        ("nav_selected_icon", vec!["page_bg", "nav_selected_bg"], 3.0, false, 2.5),
    ];
    for role in STATE_ROLES {
        rules.push((role, SURF2.to_vec(), 2.5, false, 2.0));
    }
    rules
}

fn parse_opt(out: &BTreeMap<String, String>, role: &str) -> Option<Rgba> {
    parse_rgba(out.get(role).map(|s| s.as_str()).unwrap_or(""))
}

fn enforce_legibility(out: &mut BTreeMap<String, String>, src: &BTreeMap<String, String>) {
    let (Some(page), Some(prim)) = (parse_opt(out, "page_bg"), parse_opt(out, "primary_text")) else {
        return;
    };
    let ink_light = lum(prim.rgb()) >= lum(page.rgb());
    let page_op = flat(page, if ink_light { [0, 0, 0] } else { [255, 255, 255] });
    let mut cache: BTreeMap<String, Option<[i64; 3]>> = BTreeMap::new();
    cache.insert("page_bg".into(), Some(page_op));
    let parse = |out: &BTreeMap<String, String>, role: &str| parse_rgba(out.get(role).map(|s| s.as_str()).unwrap_or(""));
    for (role, roles, target, ink, floor) in legibility_rules() {
        let Some(fg) = parse(out, role) else { continue };
        let mut surfaces: Vec<[i64; 3]> = Vec::new();
        for r in &roles {
            let entry = cache.entry((*r).to_string()).or_insert_with(|| parse(out, r).map(|c| flat(c, page_op)));
            if let Some(s) = entry {
                surfaces.push(*s);
            }
        }
        if surfaces.is_empty() {
            continue;
        }
        let new = legible(fg, &surfaces, target, Some(if ink_light { 1 } else { -1 }), !ink, floor);
        if new != fg {
            out.insert(role.to_string(), fmt(new));
        }
    }
    if !src.contains_key("on_accent") {
        if let Some(acc) = parse(out, "accent") {
            let a = flat(acc, page_op);
            let white = ratio([255, 255, 255], a);
            let black = ratio([17, 17, 17], a);
            out.insert("on_accent".into(), if white >= black { "#ffffff" } else { "#111111" }.into());
        }
    }
}

struct Resolver<'a> {
    expr: BTreeMap<String, String>,
    out: BTreeMap<String, String>,
    busy: HashSet<String>,
    errors: &'a mut Vec<String>,
}

impl<'a> Resolver<'a> {
    fn color(&mut self, arg: &str) -> Option<Rgba> {
        let a = arg.trim();
        if let Some(rest) = a.strip_prefix('@') {
            let v = self.val(rest);
            parse_rgba(&v)
        } else {
            parse_rgba(a)
        }
    }

    fn val(&mut self, role: &str) -> String {
        if let Some(v) = self.out.get(role) {
            return v.clone();
        }
        let raw = match self.expr.get(role) {
            Some(r) => r.clone(),
            None => {
                self.errors.push(format!("{role}: undefined role"));
                self.out.insert(role.to_string(), "#ff00ff".into());
                return "#ff00ff".into();
            }
        };
        if self.busy.contains(role) {
            self.errors.push(format!("{role}: circular reference"));
            self.out.insert(role.to_string(), "#ff00ff".into());
            return "#ff00ff".into();
        }
        self.busy.insert(role.to_string());
        let text = raw.trim().to_string();
        let res = if let Some(rest) = text.strip_prefix('@') {
            self.val(rest)
        } else {
            let caps = FN_RE.captures(&text).map(|c| {
                let name = c.get(1).unwrap().as_str().to_string();
                let args = c.get(2).unwrap().as_str().to_string();
                (name, args)
            });
            let mut res: Option<String> = None;
            if let Some((name, args)) = &caps {
                let args: Vec<String> = args.split(',').map(|a| a.trim().to_string()).collect();
                res = self.apply_fn_text(name, &args);
            }
            match res {
                Some(r) => r,
                None => {
                    if let Some(parsed) = parse_rgba(&text) {
                        fmt(parsed)
                    } else {
                        if caps.is_some() {
                            self.errors.push(format!("{role}: cannot evaluate '{text}'"));
                        }
                        text.clone()
                    }
                }
            }
        };
        self.busy.remove(role);
        self.out.insert(role.to_string(), res.clone());
        res
    }

    fn apply_fn_text(&mut self, name: &str, args: &[String]) -> Option<String> {
        if name == "lift" {
            let c = self.color(args.first()?)?;
            let t: f64 = args.get(1)?.parse().ok()?;
            let l = lum(c.rgb());
            let f = 1.0 + 1.2 * (1.0 - (l - 0.25).abs() / 0.25).max(0.0) + 11.0 * smooth(0.25, 0.6, l);
            let rgb = toward(c.rgb(), 1, (t * f).min(1.0));
            return Some(fmt(Rgba::new(rgb[0], rgb[1], rgb[2], c.a)));
        }
        if name == "alpha" {
            let c = self.color(args.first()?)?;
            let t: f64 = args.get(1)?.parse().ok()?;
            return Some(fmt(Rgba::new(c.r, c.g, c.b, c.a * t)));
        }
        let c1 = self.color(args.first()?)?;
        let c2 = self.color(args.get(1)?)?;
        let t: f64 = args.get(2)?.parse().ok()?;
        let rgb = [
            py_round(c1.r as f64 * (1.0 - t) + c2.r as f64 * t),
            py_round(c1.g as f64 * (1.0 - t) + c2.g as f64 * t),
            py_round(c1.b as f64 * (1.0 - t) + c2.b as f64 * t),
        ];
        Some(fmt(Rgba::new(rgb[0], rgb[1], rgb[2], c1.a * (1.0 - t) + c2.a * t)))
    }
}

fn apply_text_tiers(pal: &mut BTreeMap<String, String>) {
    const TIERS: &[(&str, f64)] = &[
        ("body_text", 0.95),
        ("muted", 0.84),
        ("detail_meta", 0.84),
        ("faint_text", 0.70),
        ("dialog_body_text", 0.92),
    ];
    for (role, alpha) in TIERS {
        let dialog = role.starts_with("dialog_");
        let source = if dialog { "dialog_title_text" } else { "primary_text" };
        let bg = if dialog { "dialog_bg" } else { "page_bg" };
        if let (Some(ink), Some(page)) = (parse_opt(pal, source), parse_opt(pal, bg)) {
            let under = if lum(ink.rgb()) >= lum(page.rgb()) { [0, 0, 0] } else { [255, 255, 255] };
            let rgb = flat(Rgba::new(ink.r, ink.g, ink.b, ink.a * alpha), under);
            pal.insert((*role).to_string(), fmt(Rgba::new(rgb[0], rgb[1], rgb[2], 1.0)));
        }
    }
}

fn brighten_for_backdrop(pal: &mut BTreeMap<String, String>, amount: f64) {
    let Some(ink) = parse_opt(pal, "primary_text") else { return };
    for role in ["accent_text", "detail_subtitle"] {
        if let Some(color) = parse_opt(pal, role) {
            let rgb = [
                py_round(color.r as f64 * (1.0 - amount) + ink.r as f64 * amount),
                py_round(color.g as f64 * (1.0 - amount) + ink.g as f64 * amount),
                py_round(color.b as f64 * (1.0 - amount) + ink.b as f64 * amount),
            ];
            pal.insert(role.to_string(), fmt(Rgba::new(rgb[0], rgb[1], rgb[2], color.a)));
        }
    }
}

fn accent_src(accent: &str) -> BTreeMap<String, String> {
    let mut m = BTreeMap::new();
    m.insert("accent".to_string(), accent.to_string());
    m.insert("nav_selected_bg".to_string(), "mix(@card_bg,@accent,.24)".to_string());
    for role in ACCENT_ROLES {
        m.insert((*role).to_string(), "@accent".to_string());
    }
    m
}

/// `resolve_palette`: resolves every role in [`PALETTE_ROLES`] plus the error notes upstream records.
#[allow(unused_assignments)]
pub fn resolve_palette(src: &BTreeMap<String, String>) -> (BTreeMap<String, String>, Vec<String>) {
    let mut expr: BTreeMap<String, String> = RULES.iter().map(|(k, v)| (k.to_string(), v.to_string())).collect();
    for (k, v) in src {
        expr.insert(k.clone(), v.clone());
    }
    let mut errors = Vec::new();
    let mut out = BTreeMap::new();
    {
        let mut r = Resolver { expr: expr.clone(), out: BTreeMap::new(), busy: HashSet::new(), errors: &mut errors };
        let pg = r.color("@page_bg");
        let pt = r.color("@primary_text");
        if let (Some(pg), Some(pt)) = (pg, pt) {
            let under = if pg.a >= 0.999 || lum(pg.rgb()) < 0.5 { [0, 0, 0] } else { [255, 255, 255] };
            let page_op = flat(pg, under);
            if ratio(flat(pt, page_op), page_op) < 2.0 {
                expr.insert(
                    "primary_text".into(),
                    if ratio([244, 244, 245], page_op) >= ratio([17, 19, 24], page_op) { "#f4f4f5" } else { "#111318" }.into(),
                );
                r.expr = expr.clone();
                r.out.clear();
            }
        }
        for role in PALETTE_ROLES {
            r.val(role);
        }
        out = std::mem::take(&mut r.out);
    }
    enforce_legibility(&mut out, src);
    apply_text_tiers(&mut out);
    (out, errors)
}

// ---------------------------------------------------------------------------------------------
// Built-in theme presets (the 20 folders from upstream `src/gui/stuff/themes`)
// ---------------------------------------------------------------------------------------------

fn default_true() -> bool {
    true
}

#[derive(Debug, Clone, Deserialize)]
struct RawTheme {
    id: String,
    #[serde(default)]
    label: Option<String>,
    #[serde(default)]
    order: Option<i64>,
    #[serde(default = "default_true")]
    base_dark: bool,
    #[serde(default = "default_true")]
    locked_accent: bool,
    #[serde(default)]
    accent: Option<String>,
    #[serde(default)]
    palette: BTreeMap<String, String>,
    #[serde(default)]
    background: Option<serde_json::Value>,
}

#[derive(Debug, Clone)]
pub struct ThemePreset {
    pub id: String,
    pub label: String,
    pub order: Option<i64>,
    pub base_dark: bool,
    pub locked_accent: bool,
    /// Effective source palette (used to re-resolve when a user accent is applied).
    pub src: BTreeMap<String, String>,
    pub palette: BTreeMap<String, String>,
    pub has_background: bool,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum BaseKind {
    Dark,
    Light,
}

macro_rules! theme_assets {
    ($( $name:literal => $file:literal ),* $(,)?) => {
        pub const BUILTIN_THEME_FILES: &[(&str, &str)] = &[
            $( ($name, include_str!(concat!(env!("CARGO_MANIFEST_DIR"), "/../../assets/themes/", $file))), )*
        ];
    };
}

theme_assets! {
    "amoled" => "amoled/theme.json",
    "aurora_sky" => "aurora_sky/theme.json",
    "bloodstone" => "bloodstone/theme.json",
    "catppuccin_rose" => "catppuccin_rose/theme.json",
    "cyberpunk" => "cyberpunk/theme.json",
    "dark" => "dark/theme.json",
    "dracula" => "dracula/theme.json",
    "everforest" => "everforest/theme.json",
    "golden_wind" => "golden_wind/theme.json",
    "gruvbox_dark" => "gruvbox_dark/theme.json",
    "light" => "light/theme.json",
    "nord" => "nord/theme.json",
    "ocean" => "ocean/theme.json",
    "rose_pine" => "rose_pine/theme.json",
    "solarized_dark" => "solarized_dark/theme.json",
    "synthwave_sunset" => "synthwave_sunset/theme.json",
    "tokyo_night" => "tokyo_night/theme.json",
    "vgui" => "vgui/theme.json",
    "white_bloom" => "white_bloom/theme.json",
    "xmb" => "xmb/theme.json",
}

fn raw_theme(folder: &str, json: &str) -> RawTheme {
    serde_json::from_str::<RawTheme>(json).unwrap_or_else(|err| {
        panic!("built-in theme '{folder}' is invalid: {err}");
    })
}

fn base_src(kind: BaseKind) -> BTreeMap<String, String> {
    let folder = match kind {
        BaseKind::Dark => "dark",
        BaseKind::Light => "light",
    };
    let (_, json) = BUILTIN_THEME_FILES.iter().find(|(n, _)| *n == folder).expect("base theme present");
    raw_theme(folder, json).palette
}

fn build_preset(raw: &RawTheme) -> ThemePreset {
    let kind = if raw.base_dark { BaseKind::Dark } else { BaseKind::Light };
    let mut src = raw.palette.clone();
    if let Some(accent) = &raw.accent {
        let mut merged = base_src(kind);
        for (k, v) in &raw.palette {
            merged.insert(k.clone(), v.clone());
        }
        for (k, v) in accent_src(accent) {
            merged.insert(k, v);
        }
        merged.remove("on_accent");
        src = merged;
    }
    let (palette, _errors) = resolve_palette(&src);
    let label = raw.label.clone().filter(|l| !l.trim().is_empty()).unwrap_or_else(|| {
        match raw.id.as_str() {
            "dark" => "Dark".to_string(),
            "light" => "Light".to_string(),
            other => other.to_string(),
        }
    });
    ThemePreset {
        id: raw.id.clone(),
        label,
        order: raw.order,
        base_dark: raw.base_dark,
        locked_accent: raw.locked_accent,
        src,
        palette,
        has_background: raw.background.is_some(),
    }
}

/// All built-in presets, in embedded (alphabetical) order.
pub fn builtin_presets() -> Vec<ThemePreset> {
    BUILTIN_THEME_FILES.iter().map(|(folder, json)| build_preset(&raw_theme(folder, json))).collect()
}

pub fn find_preset<'a>(presets: &'a [ThemePreset], id: &str) -> Option<&'a ThemePreset> {
    presets.iter().find(|p| p.id == id)
}

/// Presets offered in the theme picker (everything except the unlabelled `dark`/`light` bases),
/// sorted by upstream `order` then label.
pub fn picker_presets(presets: &[ThemePreset]) -> Vec<&ThemePreset> {
    let mut list: Vec<&ThemePreset> = presets.iter().filter(|p| p.id != "dark" && p.id != "light").collect();
    list.sort_by(|a, b| a.order.unwrap_or(i64::MAX).cmp(&b.order.unwrap_or(i64::MAX)).then(a.label.cmp(&b.label)));
    list
}

/// The fully resolved palette for the active settings (mirrors `ThemeManager._compute`).
#[derive(Debug, Clone)]
pub struct ResolvedTheme {
    pub preset_id: Option<String>,
    pub palette: BTreeMap<String, String>,
    pub base_dark: bool,
}

impl ResolvedTheme {
    /// Port of `ThemeManager._compute` (without the Qt-specific gradient generation).
    pub fn compute(presets: &[ThemePreset], preset_id: Option<&str>, dark_mode: bool, user_accent: Option<&str>) -> Self {
        let accent = user_accent.map(str::trim).filter(|a| parse_rgba(a).is_some());
        if let Some(id) = preset_id {
            if let Some(meta) = find_preset(presets, id) {
                let mut palette = if !meta.locked_accent {
                    if let Some(acc) = accent {
                        let mut src = meta.src.clone();
                        for (k, v) in accent_src(acc) {
                            src.insert(k, v);
                        }
                        resolve_palette(&src).0
                    } else {
                        meta.palette.clone()
                    }
                } else {
                    meta.palette.clone()
                };
                if meta.has_background {
                    brighten_for_backdrop(&mut palette, 0.4);
                }
                return Self { preset_id: Some(meta.id.clone()), palette, base_dark: meta.base_dark };
            }
        }
        let kind = if dark_mode { BaseKind::Dark } else { BaseKind::Light };
        let palette = match accent {
            Some(acc) => {
                let mut src = base_src(kind);
                for (k, v) in accent_src(acc) {
                    src.insert(k, v);
                }
                resolve_palette(&src).0
            }
            None => {
                let key = match kind {
                    BaseKind::Dark => "dark",
                    BaseKind::Light => "light",
                };
                let (_, json) = BUILTIN_THEME_FILES.iter().find(|(n, _)| *n == key).unwrap();
                build_preset(&raw_theme(key, json)).palette
            }
        };
        Self { preset_id: None, palette, base_dark: dark_mode }
    }

    pub fn get(&self, role: &str) -> &str {
        self.palette.get(role).map(|s| s.as_str()).unwrap_or("#ff00ff")
    }

    pub fn rgba(&self, role: &str) -> Rgba {
        parse_rgba(self.get(role)).unwrap_or(Rgba::new(255, 0, 255, 1.0))
    }
}

/// Resolve the effective `dark` flag for the `Auto` theme mode.
pub fn auto_dark_from_mode(theme_mode: &str, system_dark: bool) -> bool {
    match theme_mode {
        "Dark" => true,
        "Light" => false,
        _ => system_dark,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn src(pairs: &[(&str, &str)]) -> BTreeMap<String, String> {
        pairs.iter().map(|(k, v)| (k.to_string(), v.to_string())).collect()
    }

    #[test]
    fn parses_hex_and_rgba_like_upstream() {
        assert_eq!(parse_rgba("#abc"), Some(Rgba::new(170, 187, 204, 1.0)));
        assert_eq!(parse_rgba("#11223380"), Some(Rgba::new(17, 34, 51, 128.0 / 255.0)));
        assert_eq!(parse_rgba("rgba(0, 0, 0, 0.30)"), Some(Rgba::new(0, 0, 0, 0.30)));
        assert_eq!(parse_rgba("rgb(10, 20, 30)"), Some(Rgba::new(10, 20, 30, 1.0)));
        assert_eq!(parse_rgba("rgba(10,20,30,128)"), Some(Rgba::new(10, 20, 30, 128.0 / 255.0)));
        assert_eq!(parse_rgba("rgba(10,20,30,64)"), Some(Rgba::new(10, 20, 30, 64.0 / 255.0)));
        assert_eq!(parse_rgba("nope"), None);
        assert_eq!(fmt(Rgba::new(0, 0, 0, 0.30)), "rgba(0, 0, 0, 0.3)");
        assert_eq!(fmt(Rgba::new(255, 255, 255, 0.0)), "rgba(255, 255, 255, 0)");
        assert_eq!(fmt(Rgba::new(1, 2, 3, 1.0)), "#010203");
    }

    #[test]
    fn functions_match_python_rounding() {
        // lift(#121212, .035): lum(#121212) = 0.00605 -> f = 1 + 1.2*(1 - |l-.25|/.25) = 1.0290,
        // step = .035*f = .036015 -> 18 + (255-18)*.036015 = 26.536 -> 27 = 0x1b.
        let rules: BTreeMap<String, String> = RULES.iter().map(|(k, v)| (k.to_string(), v.to_string())).collect();
        assert_eq!(rules["card_bg"], "lift(@page_bg,.035)");
        let (pal, errors) = resolve_palette(&src(&[("page_bg", "#121212"), ("primary_text", "#eaeaea"), ("accent", "#3B9DF3")]));
        assert!(errors.is_empty(), "{errors:?}");
        assert_eq!(pal["card_bg"], "#1b1b1b");
        // mix(#1b1b1b, #eaeaea, .06): 27*.94 + 234*.06 = 39.42 -> 39 = 0x27
        assert_eq!(pal["card_hover"], "#272727");
        // alpha(#eaeaea, .08)
        assert_eq!(pal["card_border"], "rgba(234, 234, 234, 0.08)");
        for role in PALETTE_ROLES {
            assert!(pal.contains_key(*role), "missing role {role}");
        }
    }

    #[test]
    fn legibility_enforced_for_low_contrast_text() {
        // Dark grey text on black page must be lifted toward white.
        let (pal, _) = resolve_palette(&src(&[
            ("page_bg", "#000000"),
            ("primary_text", "#222222"),
            ("accent", "#101010"),
        ]));
        let page = parse_rgba(&pal["page_bg"]).unwrap();
        let prim = parse_rgba(&pal["primary_text"]).unwrap();
        let bg = flat(page, [0, 0, 0]);
        assert!(ratio(flat(prim, bg), bg) >= 4.5, "primary_text contrast too low: {pal:?}");
        // Text tiers are flattened on top of the page background.
        let body = parse_rgba(&pal["body_text"]).unwrap();
        assert_eq!(body.a, 1.0);
    }

    #[test]
    fn accent_override_flows_into_accent_roles() {
        let presets = builtin_presets();
        let r = ResolvedTheme::compute(&presets, Some("amoled"), true, Some("#ff0000"));
        assert_eq!(r.get("accent"), "#ff0000");
        let locked = ResolvedTheme::compute(&presets, Some("dracula"), true, Some("#ff0000"));
        assert_ne!(locked.get("accent"), "#ff0000", "locked presets ignore the user accent");
        let base = ResolvedTheme::compute(&presets, None, true, Some("#ff0000"));
        assert_eq!(base.get("accent"), "#ff0000");
        assert_eq!(base.get("nav_selected_text"), "#ff0000");
    }

    #[test]
    fn all_builtin_themes_resolve_cleanly() {
        let presets = builtin_presets();
        assert_eq!(presets.len(), 20);
        for p in &presets {
            let mut errors = Vec::new();
            let (pal, errs) = resolve_palette(&p.src);
            errors.extend(errs);
            assert!(errors.is_empty(), "theme {}: {errors:?}", p.id);
            for role in PALETTE_ROLES {
                let v = pal.get(*role).unwrap_or_else(|| panic!("{} missing {role}", p.id));
                assert!(parse_rgba(v).is_some(), "{} role {role} is not a colour: {v}", p.id);
            }
            // page_bg/primary_text must be legible together after enforcement.
            let page = parse_rgba(&pal["page_bg"]).unwrap();
            let prim = parse_rgba(&pal["primary_text"]).unwrap();
            let page_op = flat(page, if lum(prim.rgb()) >= lum(page.rgb()) { [0, 0, 0] } else { [255, 255, 255] });
            assert!(ratio(flat(prim, page_op), page_op) >= 4.5, "theme {} primary contrast", p.id);
        }
        assert_eq!(picker_presets(&presets).len(), 18);
        assert_eq!(picker_presets(&presets)[0].id, "amoled");
    }

    #[test]
    fn dark_and_light_bases_differ() {
        let presets = builtin_presets();
        let dark = ResolvedTheme::compute(&presets, None, true, None);
        let light = ResolvedTheme::compute(&presets, None, false, None);
        assert!(dark.rgba("page_bg").is_dark());
        assert!(!light.rgba("page_bg").is_dark());
        let amoled = ResolvedTheme::compute(&presets, Some("amoled"), true, None);
        assert_eq!(amoled.get("page_bg"), "#000000");
    }
}
