//! What windows.rs does, where there is no Windows: a launcher built from its source on Linux.

use std::{path::Path, process::Command};

pub fn sharp_icon(_window: isize) {}

pub fn message_box(title: &str, text: &str) {
    eprintln!("{title}: {text}");
}

pub fn guarded() -> bool {
    false
}

pub fn hide_console(_command: &mut Command) {}

pub fn core(folder: &Path) -> std::path::PathBuf {
    folder.join("_internal").join("BLauncherCore")
}
