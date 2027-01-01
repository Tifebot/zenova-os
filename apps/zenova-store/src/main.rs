//! Launch the GTK Store interface installed with Zenova OS.
use std::os::unix::process::CommandExt;
use std::path::PathBuf;
use std::process::{exit, Command};

fn main() {
    let lib = std::env::var_os("ZENOVA_STORE_LIBDIR")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("/usr/lib/zenova"));
    let error = Command::new("/usr/bin/python3")
        .arg(lib.join("store_app.py"))
        .args(std::env::args_os().skip(1))
        .exec();
    eprintln!("Could not open Zenova Store: {error}");
    exit(1);
}
