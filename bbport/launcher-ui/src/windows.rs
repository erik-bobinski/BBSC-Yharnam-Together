//! The few things asked of Windows itself.

use std::{ffi::c_void, path::Path, process::Command};

type Handle = *mut c_void;

#[link(name = "user32")]
unsafe extern "system" {
    fn LoadImageW(module: Handle, name: *const u16, kind: u32, width: i32, height: i32, flags: u32) -> Handle;
    fn SendMessageW(window: Handle, message: u32, first: usize, second: isize) -> isize;
    fn MessageBoxW(owner: Handle, text: *const u16, title: *const u16, kind: u32) -> i32;
}

#[link(name = "kernel32")]
unsafe extern "system" {
    fn GetModuleHandleW(name: *const u16) -> Handle;
    fn GetCurrentProcess() -> Handle;
    fn GetProcessMitigationPolicy(process: Handle, policy: i32, buffer: *mut c_void, length: usize) -> i32;
}

fn wide(text: &str) -> Vec<u16> {
    text.encode_utf16().chain([0]).collect()
}

/// The launcher's icon for the taskbar at 64 pixels: a window's usual 32 are stretched, and blurred, by a
/// scaled display or a taskbar with larger icons.
pub fn sharp_icon(window: isize) {
    const IMAGE_ICON: u32 = 1;
    const WM_SETICON: u32 = 0x80;
    for (which, size) in [(0, 16), (1, 64)] {
        // SAFETY: the resource numbered 1 is this program's own icon (build.rs); Windows keeps what it is given.
        unsafe {
            let icon = LoadImageW(GetModuleHandleW(std::ptr::null()), 1 as *const u16, IMAGE_ICON, size, size, 0);
            if !icon.is_null() {
                SendMessageW(window as Handle, WM_SETICON, which, icon as isize);
            }
        }
    }
}

/// A message without a window of our own.
pub fn message_box(title: &str, text: &str) {
    const MB_ICONERROR: u32 = 0x10;
    // SAFETY: both texts are zero-terminated and outlive the call.
    unsafe { MessageBoxW(std::ptr::null_mut(), wide(text).as_ptr(), wide(title).as_ptr(), MB_ICONERROR) };
}

/// Whether Windows refuses this process any path through a link a user made (RedirectionGuard). What the
/// setup starts inherits it from the setup, and the game could then not be prepared (bbport_launcher_win.py).
pub fn guarded() -> bool {
    const REDIRECTION_TRUST_POLICY: i32 = 16;
    let mut policy = 0u32;
    // SAFETY: the policy is one DWORD, and that is the length given.
    let known = unsafe {
        GetProcessMitigationPolicy(GetCurrentProcess(), REDIRECTION_TRUST_POLICY, (&raw mut policy).cast(), size_of::<u32>())
    };
    known != 0 && policy & 1 != 0
}

/// No console window for a program that would open one.
pub fn hide_console(command: &mut Command) {
    use std::os::windows::process::CommandExt;
    const CREATE_NO_WINDOW: u32 = 0x0800_0000;
    command.creation_flags(CREATE_NO_WINDOW);
}

/// The logic's program in a release, given the folder of BLauncher.exe.
pub fn core(folder: &Path) -> std::path::PathBuf {
    folder.join("_internal").join("BLauncherCore.exe")
}
