//! PiraChest — Rust rebuild. Desktop shell built with egui/eframe.

// Release builds are GUI-subsystem executables so Windows does not open a console window
// alongside the app. Debug builds keep the console for logging.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

fn load_icon() -> Option<egui::IconData> {
    for bytes in [
        &include_bytes!("../../../assets/photos/icon.ico")[..],
        &include_bytes!("../../../assets/photos/logo.ico")[..],
    ] {
        if let Ok(image) = image::load_from_memory(bytes) {
            let rgba = image.to_rgba8();
            let (width, height) = rgba.dimensions();
            if width >= 4 && height >= 4 {
                // egui's IconData wants dimensions divisible by 4; pad if the ICO entry is odd.
                let (w, h) = ((width + 3) / 4 * 4, (height + 3) / 4 * 4);
                let data = if (w, h) == (width, height) {
                    rgba.into_raw()
                } else {
                    let mut padded = vec![0u8; (w * h * 4) as usize];
                    let src = rgba.into_raw();
                    for y in 0..height {
                        let dst_off = (y * w * 4) as usize;
                        let src_off = (y * width * 4) as usize;
                        padded[dst_off..dst_off + (width * 4) as usize]
                            .copy_from_slice(&src[src_off..src_off + (width * 4) as usize]);
                    }
                    padded
                };
                return Some(egui::IconData { rgba: data, width: w, height: h });
            }
        }
    }
    None
}

fn main() -> eframe::Result<()> {
    let title = format!("PiraChest {}", pirachest_core::version::version_label());
    let mut viewport = egui::ViewportBuilder::default()
        .with_inner_size([1360.0, 860.0])
        .with_min_inner_size([980.0, 620.0])
        .with_title(&title);
    if let Some(icon) = load_icon() {
        viewport = viewport.with_icon(icon);
    }
    let options = eframe::NativeOptions {
        viewport,
        ..Default::default()
    };
    eframe::run_native(
        "PiraChest",
        options,
        Box::new(|cc| Ok(Box::new(pirachest::App::new(cc)))),
    )
}
