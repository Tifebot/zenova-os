//! Zenova's built-in archive viewer and extractor (ZIP, TAR, 7z, RAR) using bsdtar.
//! bsdtar refuses paths that escape the destination; -k keeps existing files.
use gtk::{gio, glib, prelude::*};

pub fn supported(path: &std::path::Path) -> bool {
    let name = path.file_name().unwrap_or_default().to_string_lossy().to_ascii_lowercase();
    [".zip", ".tar", ".tar.gz", ".tgz", ".tar.xz", ".txz", ".tar.bz2", ".tbz2", ".tar.zst", ".7z", ".rar"]
        .iter().any(|end| name.ends_with(end))
}
use std::{path::PathBuf, process::Command};

fn alert(parent: &gtk::ApplicationWindow, message: &str) {
    gtk::AlertDialog::builder().message(message).build().show(Some(parent));
}

pub fn open(parent: &gtk::ApplicationWindow, file: &gio::File) {
    let Some(path) = file.path() else {
        alert(parent, "This archive must be available as a local file.");
        return;
    };
    let inspected = Command::new("bsdtar").arg("-tvf").arg(&path).env("LC_ALL", "C.UTF-8").output();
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
        // permissions links owner group size month day time name
        let mut rest = line;
        let mut size = 0;
        for column in 0..8 {
            rest = rest.trim_start();
            let end = rest.find(char::is_whitespace)?;
            if column == 4 {
                size = rest[..end].parse().ok()?;
            }
            rest = &rest[end..];
        }
        Some((size, rest.trim_start().to_string()))
    }).collect();
    let total: u64 = entries.iter().map(|entry| entry.0).sum();
    let title = path.file_name().and_then(|name| name.to_str()).unwrap_or("Archive");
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
            .label(glib::format_size(*size))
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
            let result = Command::new("bsdtar").arg("-xkf").arg(&source).arg("-C").arg(&destination)
                .env("LC_ALL", "C.UTF-8").output();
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
