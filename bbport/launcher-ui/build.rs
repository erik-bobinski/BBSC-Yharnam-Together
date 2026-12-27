//! The icon and the version details of BLauncher.exe (what it is, whose it is): unsigned and without them,
//! Windows Defender took an earlier launcher for a trojan (docs/ANTIVIRUS.md).

use std::{env, fs, path::PathBuf};

const PRODUCT: &str = "syan's Better Co-op";
const COPYRIGHT: &str = "GPL-3.0-or-later, https://github.com/erik-bobinski/syans-Better-Co-op";

fn main() {
    println!("cargo:rerun-if-env-changed=BB_RELEASE_VERSION");
    println!("cargo:rerun-if-changed=../launcher/bloodborne.ico");
    if env::var("CARGO_CFG_TARGET_OS").as_deref() != Ok("windows") {
        return;
    }
    let version = env::var("BB_RELEASE_VERSION").unwrap_or_else(|_| "0.0.0".into());
    let mut numbers: Vec<u16> = version.split('-').next().unwrap_or("").split('.').filter_map(|part| part.parse().ok()).collect();
    numbers.resize(4, 0);
    let four = numbers.iter().map(u16::to_string).collect::<Vec<_>>().join(",");
    let icon = env::current_dir().unwrap().join("../launcher/bloodborne.ico");
    let icon = icon.display().to_string().replace('\\', "/");
    let strings: String = [
        ("CompanyName", PRODUCT),
        ("FileDescription", PRODUCT),
        ("FileVersion", &version),
        ("InternalName", "BLauncher"),
        ("LegalCopyright", COPYRIGHT),
        ("OriginalFilename", "BLauncher.exe"),
        ("ProductName", PRODUCT),
        ("ProductVersion", &version),
    ]
    .iter()
    .map(|(name, value)| format!("      VALUE \"{name}\", \"{value}\"\n"))
    .collect();
    let script = format!(
        "1 ICON \"{icon}\"\n\
         1 VERSIONINFO\nFILEVERSION {four}\nPRODUCTVERSION {four}\nFILEOS 0x40004\nFILETYPE 0x1\nBEGIN\n  \
         BLOCK \"StringFileInfo\"\n  BEGIN\n    BLOCK \"040904B0\"\n    BEGIN\n{strings}    END\n  END\n  \
         BLOCK \"VarFileInfo\"\n  BEGIN\n    VALUE \"Translation\", 0x409, 1200\n  END\nEND\n"
    );
    let file = PathBuf::from(env::var("OUT_DIR").unwrap()).join("launcher.rc");
    fs::write(&file, script).unwrap();
    embed_resource::compile(&file, embed_resource::NONE).manifest_required().unwrap();
}
