//! Zenova's built-in ZIP archive viewer and extractor.
use gtk::{gio, glib, prelude::*};
use std::{path::PathBuf, process::Command};

const INSPECT: &str = r#"
import stat, sys, zipfile
try:
    with zipfile.ZipFile(sys.argv[1]) as archive:
        for item in archive.infolist():
            name = item.filename.replace("\\", "/")
            if name.startswith("/") or any(part == ".." for part in name.split("/")):
                raise SystemExit("Unsafe path in archive: " + item.filename)
            if stat.S_ISLNK(item.external_attr >> 16):
                raise SystemExit("Symbolic links are not extracted: " + item.filename)
            print(str(item.file_size) + "\t" + item.filename)
except (OSError, zipfile.BadZipFile) as error:
    raise SystemExit(str(error))
"#;

const EXTRACT: &str = r#"
import os, stat, sys, zipfile
source, destination = sys.argv[1], sys.argv[2]
os.makedirs(destination, exist_ok=True)
try:
    with zipfile.ZipFile(source) as archive:
        for item in archive.infolist():
            name = item.filename.replace("\\", "/")
            if name.startswith("/") or any(part == ".." for part in name.split("/")):
                raise SystemExit("Unsafe path in archive: " + item.filename)
            if stat.S_ISLNK(item.external_attr >> 16):
                raise SystemExit("Symbolic links are not extracted: " + item.filename)
        archive.extractall(destination)
except (OSError, zipfile.BadZipFile) as error:
    raise SystemExit(str(error))
"#;

fn alert(parent: &gtk::ApplicationWindow, message: &str) {
    gtk::AlertDialog::builder().message(message).build().show(Some(parent));
}

pub fn open(parent: &gtk::ApplicationWindow, file: &gio::File) {
    let Some(path) = file.path() else {
        alert(parent, "This ZIP archive must be available as a local file.");
        return;
    };
    let inspected = Command::new("python3")
        .arg("-c").arg(INSPECT)
        .arg(&path)
        .output();
    let output = match inspected {
        Ok(output) if output.status.success() => String::from_utf8_lossy(&output.stdout).into_owned(),
        Ok(output) => {
            let reason = String::from_utf8_lossy(&output.stderr);
            alert(parent, reason.trim());
            return;
        }
        Err(error) => {
            alert(parent, &format!("Could not inspect this archive: {error}"));
            return;
        }
    };

    let entries: Vec<(u64, String)> = output.lines().filter_map(|line| {
        let (size, name) = line.split_once('\t')?;
        Some((size.parse().ok()?, name.to_string()))
    }).collect();
    let total: u64 = entries.iter().map(|entry| entry.0).sum();
    let title = path.file_name().and_then(|name| name.to_str()).unwrap_or("ZIP Archive");
    let window = gtk::Window::builder()
        .title(title)
        .transient_for(parent)
        .modal(true)
        .default_width(620)
        .default_height(520)
        .build();

    let root = gtk::Box::new(gtk::Orientation::Vertical, 12);
    root.set_margin_top(18);
    root.set_margin_bottom(18);
    root.set_margin_start(18);
    root.set_margin_end(18);

    let heading = gtk::Label::builder()
        .label(title)
        .xalign(0.0)
        .css_classes(["za-title"])
        .build();
    root.append(&heading);
    let summary = gtk::Label::builder()
        .label(&format!("{} items · {}", entries.len(), glib::format_size(total)))
        .xalign(0.0)
        .css_classes(["za-muted"])
        .build();
    root.append(&summary);

    let list = gtk::ListBox::builder()
        .selection_mode(gtk::SelectionMode::None)
        .css_classes(["za-list"])
        .build();
    for (size, name) in &entries {
        let row = gtk::Box::new(gtk::Orientation::Horizontal, 10);
        let icon = gtk::Image::from_icon_name(if name.ends_with('/') { "folder-symbolic" } else { "text-x-generic-symbolic" });
        icon.set_pixel_size(18);
        row.append(&icon);
        let label = gtk::Label::builder()
            .label(name)
            .xalign(0.0)
            .hexpand(true)
            .ellipsize(gtk::pango::EllipsizeMode::Middle)
            .build();
        row.append(&label);
        let size = gtk::Label::builder()
            .label(&glib::format_size(*size))
            .css_classes(["za-muted"])
            .build();
        row.append(&size);
        list.append(&row);
    }
    let scroll = gtk::ScrolledWindow::builder()
        .child(&list)
        .vexpand(true)
        .build();
    root.append(&scroll);

    let actions = gtk::Box::new(gtk::Orientation::Horizontal, 8);
    actions.set_halign(gtk::Align::End);
    let cancel = gtk::Button::with_label("Close");
    let extract = gtk::Button::with_label("Extract All…");
    extract.add_css_class("suggested-action");
    actions.append(&cancel);
    actions.append(&extract);
    root.append(&actions);
    window.set_child(Some(&root));

    let close_window = window.clone();
    cancel.connect_clicked(move |_| close_window.close());

    let archive_path: PathBuf = path;
    let owner = parent.clone();
    extract.connect_clicked(move |_| {
        let chooser = gtk::FileChooserNative::new(
            Some("Choose extraction folder"),
            Some(&owner),
            gtk::FileChooserAction::SelectFolder,
            Some("Extract Here"),
            Some("Cancel"),
        );
        let source = archive_path.clone();
        let owner_for_result = owner.clone();
        chooser.connect_response(move |dialog, response| {
            if response != gtk::ResponseType::Accept {
                return;
            }
            let Some(destination) = dialog.file().and_then(|f| f.path()) else {
                alert(&owner_for_result, "The selected destination is not a local folder.");
                return;
            };
            let result = Command::new("python3")
                .arg("-c").arg(EXTRACT)
                .arg(&source)
                .arg(&destination)
                .output();
            match result {
                Ok(output) if output.status.success() => {
                    alert(&owner_for_result, &format!("Archive extracted to {}.", destination.display()));
                }
                Ok(output) => {
                    let reason = String::from_utf8_lossy(&output.stderr);
                    alert(&owner_for_result, reason.trim());
                }
                Err(error) => alert(&owner_for_result, &format!("Extraction failed: {error}")),
            }
        });
        chooser.show();
    });

    let css = gtk::CssProvider::new();
    css.load_from_string(r#"
        .za-title { font-size: 18px; font-weight: 700; }
        .za-muted { color: alpha(currentColor, 0.65); font-size: 11px; }
        .za-list row { padding: 5px 8px; }
        .za-list row:nth-child(even) { background: alpha(currentColor, 0.035); }
    "#);
    gtk::style_context_add_provider_for_display(
        &gtk::gdk::Display::default().unwrap(),
        &css,
        gtk::STYLE_PROVIDER_PRIORITY_APPLICATION,
    );
    window.present();
}
