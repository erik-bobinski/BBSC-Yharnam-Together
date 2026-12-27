//! The launcher's colours, text styles and drawn icons: a violet night over Yharnam, the orange moon for
//! PLAY alone, the lantern's pale light for what is chosen, gold for headings.

use gpui::{FontFeatures, Hsla, Rgba, rgba};
use std::sync::{Arc, LazyLock};

pub const fn hex(value: u32) -> Rgba {
    let [_, r, g, b] = value.to_be_bytes();
    Rgba { r: r as f32 / 255., g: g as f32 / 255., b: b as f32 / 255., a: 1. }
}

pub const INK: Rgba = hex(0x0a090f); // behind everything, and the bottom bar
pub const PAGE: Rgba = hex(0x100e17);
pub const CARD: Rgba = hex(0x16141f);
pub const CARD_HIGH: Rgba = hex(0x1f1c2c); // a menu, a dialog
pub const FIELD: Rgba = hex(0x0c0b12);
pub const TEXT: Rgba = hex(0xece6dc);
pub const BRIGHT: Rgba = hex(0xfbf7ef); // a title, a chosen entry
pub const SOFT: Rgba = hex(0xc8c1cf); // long text
pub const MUTED: Rgba = hex(0xa49db0);
pub const DIM: Rgba = hex(0x6c667a);
pub const GOLD: Rgba = hex(0xe3c088);
pub const LANTERN: Rgba = hex(0xa996ff); // chosen, on, focused
pub const LANTERN_DEEP: Rgba = hex(0x6a57c8);
pub const MOON: Rgba = hex(0xf28a4b);
pub const MOON_DEEP: Rgba = hex(0xb5402c);
pub const OK: Rgba = hex(0x86c7a0);
pub const CAUTION: Rgba = hex(0xe8b45c);
pub const BAD: Rgba = hex(0xe8756c);

/// A thin veil of the lantern's light: borders and the fills of quiet controls.
pub fn veil(alpha: f32) -> Hsla {
    fade(hex(0xd6ccff), alpha)
}

pub fn fade(colour: Rgba, alpha: f32) -> Hsla {
    Rgba { a: alpha, ..colour }.into()
}

pub fn scrim() -> Hsla {
    rgba(0x050409b8).into()
}

/// The colour a name from bbport_window.py stands for.
pub fn colour(name: &str) -> Rgba {
    match name {
        "muted" => MUTED,
        "dim" => DIM,
        "gold" => GOLD,
        "ok" => OK,
        "caution" => CAUTION,
        "bad" => BAD,
        _ => TEXT,
    }
}

pub const SERIF: &str = "Cormorant Garamond";
pub const SANS: &str = "Inter";

/// Digits as tall as capitals: the serif's own hang below the line, and 1.6.0 reads as letters.
pub fn level_digits() -> FontFeatures {
    static FEATURES: LazyLock<FontFeatures> = LazyLock::new(|| FontFeatures(Arc::new(vec![("lnum".into(), 1)])));
    FEATURES.clone()
}

pub struct TextStyle {
    pub family: &'static str,
    pub size: f32,
    pub line: f32,
    pub weight: f32,
}

/// The text styles by their names in bbport_launcher_win.py.
pub fn text_style(name: &str) -> TextStyle {
    let (family, size, line, weight) = match name {
        "h1" => (SERIF, 32., 36., 600.),
        "h2" => (SERIF, 22., 26., 600.),
        "banner" => (SERIF, 38., 42., 600.),
        "small" | "notice" => (SANS, 12.5, 18.5, 400.),
        "small_bold" => (SANS, 12., 18., 600.),
        "body_bold" => (SANS, 14., 21., 600.),
        "tab" => (SANS, 13.5, 20., 500.),
        "mono" => ("Consolas", 12.5, 18., 400.),
        _ => (SANS, 14., 21., 400.),
    };
    TextStyle { family, size, line, weight }
}

/// A line icon on a 24 x 24 field, drawn in the text's colour.
pub fn icon(name: &str) -> Vec<u8> {
    let path = match name {
        // the game: a disc
        "game" => r#"<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="2.6"/><path d="M5.8 12a6.2 6.2 0 0 1 6.2-6.2"/>"#,
        // the saves: a bound book
        "saves" => r#"<path d="M5 19.5V5.6A2.6 2.6 0 0 1 7.600 3H19v18H6.500A1.500 1.500 0 0 1 5 19.500 1.500 1.500 0 0 1 6.500 18H19"/><path d="M9 7h6"/>"#,
        "gpu" => r#"<rect x="6" y="6" width="12" height="12" rx="2"/><path d="M9.500 9.500h5v5h-5zM9 2.500V6M15 2.500V6M9 18v3.500M15 18v3.500M2.500 9H6M2.500 15H6M18 9h3.500M18 15h3.500"/>"#,
        // the FSR 4 files: a small picture made large
        "fsr4" => r#"<path d="M14 3h7v7M21 3l-8 8M10 13H3v8h8v-8zM14 21h7v-7"/>"#,
        "upscaler" | "caution" => r#"<path d="M12 3.500 21.500 20h-19zM12 10v4.500M12 17.300v.2"/>"#,
        "minimize" => r#"<path d="M6 12h12"/>"#,
        "maximize" => r#"<rect x="6.500" y="6.500" width="11" height="11" rx="1"/>"#,
        "restore" => r#"<path d="M9 9V6.500h8.500V15H15M6.500 9H15v8.500H6.500z"/>"#,
        "refresh" => r#"<path d="M20 11.500a8 8 0 1 0-1.800 5.600M20.500 6v5.500H15"/>"#,
        "close" => r#"<path d="m6.500 6.500 11 11M17.500 6.500l-11 11"/>"#,
        "down" => r#"<path d="m7 10 5 5 5-5"/>"#,
        "check" => r#"<path d="m5 12.500 4.500 4.500L19 7.500"/>"#,
        "ring" => r#"<path d="M12 3a9 9 0 1 1-9 9"/>"#,
        "info" | "question" => r#"<circle cx="12" cy="12" r="9"/><path d="M12 11v5.500M12 7.500v.2"/>"#,
        _ => r#"<path d="M12 5v14M5 12h14"/>"#,
    };
    format!(
        r#"<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="black" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">{path}</svg>"#
    )
    .into_bytes()
}
