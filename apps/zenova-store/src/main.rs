//! Launch the GTK Store interface installed with Zenova OS.
use std::os::unix::process::CommandExt;
use std::process::{exit, Command};

fn main() {
    let error = Command::new("/usr/bin/python3")
        .arg("/usr/lib/zenova/store_app.py")
        .args(std::env::args_os().skip(1))
        .exec();
    eprintln!("Could not open Zenova Store: {error}");
    exit(1);
}
