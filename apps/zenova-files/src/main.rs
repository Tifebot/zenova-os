//! Zenova Files: Finder-style file manager in Rust + GTK 4.
#[path = "../../zenova-ui/frame.rs"]
mod frame;
mod archive;
use gtk::{gdk, gio, glib, pango, prelude::*};
use std::{
    cell::{Cell, RefCell},
    collections::{HashMap, HashSet},
    path::PathBuf,
    rc::Rc,
    sync::{
        atomic::{AtomicU64, Ordering},
        Arc,
    },
};

const ATTRS: &str = "standard::*,time::modified";

struct App {
    window: gtk::ApplicationWindow,
    dir: gtk::DirectoryList,
    filter: gtk::CustomFilter,
    selection: gtk::MultiSelection,
    places: gtk::Box,
    search: gtk::SearchEntry,
    title_label: gtk::Label,
    breadcrumb: gtk::Box,
    status_label: gtk::Label,
    volumes: gio::VolumeMonitor,
    hidden: Cell<bool>,
    list: Cell<bool>,
    active_tag: RefCell<Option<String>>,
    tags: RefCell<HashMap<String, HashSet<String>>>,
    progress: gtk::ProgressBar,
    jobs: Cell<u32>,
    back: RefCell<Vec<gio::File>>,
    forward: RefCell<Vec<gio::File>>,
    clipboard: RefCell<(Vec<gio::File>, bool)>,
    icon_btn: gtk::ToggleButton,
    list_btn: gtk::ToggleButton,
}

fn tree_size(file: &gio::File) -> u64 {
    let (none, links) = (gio::Cancellable::NONE, gio::FileQueryInfoFlags::NOFOLLOW_SYMLINKS);
    let Ok(info) = file.query_info("standard::type,standard::size", links, none) else {
        return 0;
    };
    if info.file_type() != gio::FileType::Directory {
        return info.size().max(0) as u64;
    }
    let Ok(children) = file.enumerate_children("standard::name", links, none) else {
        return 0;
    };
    children.flatten().map(|c| tree_size(&file.child(c.name()))).sum()
}

fn file_of(info: &gio::FileInfo) -> Option<gio::File> {
    info.attribute_object("standard::file").and_downcast::<gio::File>()
}

fn free_name(folder: &gio::File, name: &str) -> gio::File {
    let (stem, ext) = match name.rfind('.') {
        Some(i) if i > 0 => name.split_at(i),
        _ => (name, ""),
    };
    let mut target = folder.child(name);
    let mut n = 2;
    while target.query_exists(gio::Cancellable::NONE) {
        target = folder.child(format!("{stem} {n}{ext}"));
        n += 1;
    }
    target
}

fn copy_tree(from: &gio::File, to: &gio::File, done: &AtomicU64) -> Result<(), glib::Error> {
    let none = gio::Cancellable::NONE;
    let links = gio::FileQueryInfoFlags::NOFOLLOW_SYMLINKS;
    if from.query_file_type(links, none) != gio::FileType::Directory {
        let size = tree_size(from);
        from.copy(to, gio::FileCopyFlags::NOFOLLOW_SYMLINKS, none, None)?;
        done.fetch_add(size, Ordering::Relaxed);
        return Ok(());
    }
    to.make_directory(none)?;
    for info in from.enumerate_children("standard::name", links, none)? {
        let name = info?.name();
        copy_tree(&from.child(&name), &to.child(&name), done)?;
    }
    Ok(())
}

fn tags_path() -> PathBuf {
    glib::user_data_dir().join("zenova").join("file-tags.tsv")
}

fn load_tags() -> HashMap<String, HashSet<String>> {
    let mut map: HashMap<String, HashSet<String>> = HashMap::new();
    let Ok(text) = std::fs::read_to_string(tags_path()) else {
        return map;
    };
    for line in text.lines() {
        let mut parts = line.splitn(2, '\t');
        if let (Some(tag), Some(uri)) = (parts.next(), parts.next()) {
            if !tag.is_empty() && !uri.is_empty() {
                map.entry(tag.to_string()).or_default().insert(uri.to_string());
            }
        }
    }
    map
}

fn save_tags(map: &HashMap<String, HashSet<String>>) {
    let path = tags_path();
    if let Some(parent) = path.parent() {
        let _ = std::fs::create_dir_all(parent);
    }
    let mut out = String::new();
    for (tag, uris) in map {
        for uri in uris {
            out.push_str(tag);
            out.push('\t');
            out.push_str(uri);
            out.push('\n');
        }
    }
    let _ = std::fs::write(path, out);
}

fn icon_accent(info: &gio::FileInfo) -> (&'static str, &'static str) {
    if info.file_type() == gio::FileType::Directory {
        return ("zf-blue", "folder-symbolic");
    }
    let name = info.display_name().to_lowercase();
    if name.ends_with(".sh") || name.ends_with(".py") || name.ends_with(".rs") || name.ends_with(".js") {
        ("zf-green", "utilities-terminal-symbolic")
    } else if name.ends_with(".iso") || name.ends_with(".img") {
        ("zf-amber", "media-optical-symbolic")
    } else if name.ends_with(".png") || name.ends_with(".jpg") || name.ends_with(".jpeg") || name.ends_with(".svg") || name.ends_with(".webp") {
        ("zf-purple", "image-x-generic-symbolic")
    } else if name.ends_with(".mp3") || name.ends_with(".flac") || name.ends_with(".ogg") || name.ends_with(".wav") {
        ("zf-rose", "audio-x-generic-symbolic")
    } else if name.ends_with(".zip") || name.ends_with(".tar") || name.ends_with(".gz") || name.ends_with(".xz") || name.ends_with(".deb") {
        ("zf-amber", "package-x-generic-symbolic")
    } else {
        ("zf-slate", "text-x-generic-symbolic")
    }
}

fn sync_theme(window: &gtk::ApplicationWindow) {
    let settings = gio::Settings::new("org.gnome.desktop.interface");
    let apply = |win: &gtk::ApplicationWindow, s: &gio::Settings| {
        if s.string("color-scheme") == "prefer-dark" {
            win.add_css_class("zenova-dark");
        } else {
            win.remove_css_class("zenova-dark");
        }
    };
    apply(window, &settings);
    let win = window.clone();
    settings.connect_changed(Some("color-scheme"), move |s, _| apply(&win, s));
}

impl App {
    fn error(&self, message: &str) {
        gtk::AlertDialog::builder().message(message).build().show(Some(&self.window));
    }

    fn here(&self) -> gio::File {
        self.dir.file().unwrap_or_else(|| gio::File::for_path(glib::home_dir()))
    }

    fn update_status(&self) {
        let count = self.selection.n_items();
        let noun = if count == 1 { "item" } else { "items" };
        let free = self
            .here()
            .query_filesystem_info("filesystem::free", gio::Cancellable::NONE)
            .ok()
            .map(|i| i.attribute_uint64("filesystem::free"))
            .filter(|&b| b > 0)
            .map(|b| format!(" · {} available", glib::format_size(b)))
            .unwrap_or_default();
        self.status_label.set_text(&format!("{count} {noun}{free}"));
    }

    fn update_breadcrumb(self: &Rc<Self>, folder: &gio::File) {
        while let Some(child) = self.breadcrumb.first_child() {
            self.breadcrumb.remove(&child);
        }
        let icon = gtk::Image::from_icon_name("drive-harddisk-symbolic");
        icon.set_pixel_size(13);
        icon.set_opacity(0.65);
        self.breadcrumb.append(&icon);

        if let Some(path) = folder.path() {
            let mut acc = PathBuf::new();
            let mut first = true;
            for comp in path.components() {
                let s = comp.as_os_str().to_string_lossy().to_string();
                acc.push(comp.as_os_str());
                let label_text = if s == "/" { "Computer".to_string() } else { s };
                if !first {
                    let sep = gtk::Label::builder().label(">").css_classes(["zf-crumb-sep"]).build();
                    self.breadcrumb.append(&sep);
                }
                first = false;
                let btn = gtk::Button::builder()
                    .label(&label_text)
                    .has_frame(false)
                    .css_classes(["zf-crumb"])
                    .build();
                let target = gio::File::for_path(acc.clone());
                let app = self.clone();
                btn.connect_clicked(move |_| app.go(&target));
                self.breadcrumb.append(&btn);
            }
        } else {
            let lbl = gtk::Label::builder()
                .label(folder.uri().as_str())
                .ellipsize(pango::EllipsizeMode::Middle)
                .css_classes(["zf-crumb"])
                .build();
            self.breadcrumb.append(&lbl);
        }
    }

    fn show(self: &Rc<Self>, folder: &gio::File) {
        self.active_tag.replace(None);
        self.search.set_text("");
        self.dir.set_file(Some(folder));
        let title = folder
            .basename()
            .map(|b| b.to_string_lossy().to_string())
            .filter(|s| !s.is_empty())
            .unwrap_or_else(|| "Computer".to_string());
        self.title_label.set_text(&title);
        self.update_breadcrumb(folder);
        self.update_status();
    }

    fn go(self: &Rc<Self>, folder: &gio::File) {
        self.back.borrow_mut().push(self.here());
        self.forward.borrow_mut().clear();
        self.show(folder);
    }

    fn step(self: &Rc<Self>, backwards: bool) {
        let (from, to) = if backwards { (&self.back, &self.forward) } else { (&self.forward, &self.back) };
        let next = from.borrow_mut().pop();
        if let Some(folder) = next {
            to.borrow_mut().push(self.here());
            self.show(&folder);
        }
    }

    fn selected(&self) -> Vec<gio::FileInfo> {
        (0..self.selection.n_items())
            .filter(|i| self.selection.is_selected(*i))
            .filter_map(|i| self.selection.item(i).and_downcast())
            .collect()
    }

    fn open(self: &Rc<Self>, info: &gio::FileInfo) {
        let Some(file) = file_of(info) else { return };
        if info.file_type() == gio::FileType::Directory {
            self.go(&file);
        } else if file.path().as_deref().is_some_and(|path| {
            path.extension().is_some_and(|extension| extension.to_string_lossy().eq_ignore_ascii_case("zip"))
        }) {
            archive::open(&self.window, &file);
        } else if let Err(e) = gio::AppInfo::launch_default_for_uri(&file.uri(), gio::AppLaunchContext::NONE) {
            self.error(e.message());
        }
    }

    fn paste(self: &Rc<Self>) {
        let app = self.clone();
        if let Some(display) = gdk::Display::default() {
            display.clipboard().read_text_async(gio::Cancellable::NONE, move |result| {
                if let Ok(Some(text)) = result {
                    let mut lines = text.lines();
                    let mode = lines.next().unwrap_or("");
                    let files: Vec<_> = lines.filter(|s| s.starts_with("file://"))
                        .map(gio::File::for_uri).collect();
                    if (mode == "copy" || mode == "cut") && !files.is_empty() {
                        app.transfer(files, app.here(), mode == "cut");
                        return;
                    }
                }
                let (files, cut) = app.clipboard.borrow().clone();
                app.transfer(files, app.here(), cut);
                if cut { app.clipboard.borrow_mut().0.clear(); }
            });
        }
    }

    fn transfer(self: &Rc<Self>, files: Vec<gio::File>, folder: gio::File, cut: bool) {
        for from in files {
            let Some(name) = from.basename() else { continue };
            if folder.equal(&from) || folder.has_prefix(&from) {
                self.error("A folder can’t be put into itself.");
                continue;
            }
            if cut && from.parent().is_some_and(|p| p.equal(&folder)) {
                continue;
            }
            let to = free_name(&folder, &name.to_string_lossy());
            let (from_uri, to_uri, app) = (from.uri(), to.uri(), self.clone());
            let (done, total) = (Arc::new(AtomicU64::new(0)), Arc::new(AtomicU64::new(0)));
            let (d, t) = (done.clone(), total.clone());
            self.jobs.set(self.jobs.get() + 1);
            self.progress.set_visible(true);
            self.progress.set_text(Some(if cut { "Moving…" } else { "Copying…" }));
            let bar = self.progress.clone();
            let timer = glib::timeout_add_local(std::time::Duration::from_millis(200), move || {
                let all = total.load(Ordering::Relaxed);
                if all > 0 {
                    bar.set_fraction((done.load(Ordering::Relaxed) as f64 / all as f64).min(1.0));
                }
                glib::ControlFlow::Continue
            });
            glib::spawn_future_local(async move {
                let job = gio::spawn_blocking(move || {
                    let (from, to) = (gio::File::for_uri(&from_uri), gio::File::for_uri(&to_uri));
                    let none = gio::Cancellable::NONE;
                    if cut {
                        return from.move_(&to, gio::FileCopyFlags::NOFOLLOW_SYMLINKS, none, None);
                    }
                    t.store(tree_size(&from), Ordering::Relaxed);
                    copy_tree(&from, &to, &d)
                });
                if let Ok(Err(e)) = job.await {
                    app.error(e.message());
                }
                timer.remove();
                app.jobs.set(app.jobs.get() - 1);
                app.progress.set_visible(app.jobs.get() > 0);
                app.update_status();
            });
        }
    }

    fn toggle_tag(&self, tag: &str) {
        let mut map = self.tags.borrow_mut();
        for info in self.selected() {
            if let Some(file) = file_of(&info) {
                let uri = file.uri().to_string();
                let set = map.entry(tag.to_string()).or_default();
                if !set.remove(&uri) {
                    set.insert(uri);
                }
            }
        }
        save_tags(&map);
    }

    fn ask(self: &Rc<Self>, title: &str, initial: &str, done: impl Fn(&App, &str) + 'static) {
        let entry = gtk::Entry::builder()
            .text(initial)
            .margin_top(16)
            .margin_bottom(16)
            .margin_start(16)
            .margin_end(16)
            .width_chars(28)
            .build();
        let dialog = gtk::Window::builder()
            .title(title)
            .modal(true)
            .resizable(false)
            .transient_for(&self.window)
            .child(&entry)
            .build();
        let (app, window) = (self.clone(), dialog.clone());
        entry.connect_activate(move |e| {
            let name = e.text();
            if !name.is_empty() && !name.contains('/') {
                done(&app, &name);
                window.close();
            }
        });
        dialog.present();
    }

    fn preview(&self) {
        let Some(info) = self.selected().into_iter().next() else { return };
        let Some(file) = file_of(&info) else { return };
        let kind = info.content_type().unwrap_or_default();
        let child: gtk::Widget = if kind.starts_with("image/") {
            gtk::Picture::for_file(&file).upcast()
        } else if kind.starts_with("video/") || kind.starts_with("audio/") {
            gtk::Video::for_file(Some(&file)).upcast()
        } else {
            let size = glib::format_size(info.size().max(0) as u64);
            let text = format!("{}\n{}\n{size}", info.display_name(), gio::content_type_get_description(&kind));
            gtk::Label::builder().label(text).justify(gtk::Justification::Center).wrap(true).build().upcast()
        };
        let window = gtk::Window::builder()
            .title(info.display_name())
            .transient_for(&self.window)
            .default_width(640)
            .default_height(480)
            .child(&child)
            .build();
        let keys = gtk::EventControllerKey::new();
        let w = window.clone();
        keys.connect_key_pressed(move |_, key, _, _| {
            if key == gdk::Key::space || key == gdk::Key::Escape {
                w.close();
                return glib::Propagation::Stop;
            }
            glib::Propagation::Proceed
        });
        window.add_controller(keys);
        window.present();
    }

    fn place(self: &Rc<Self>, name: &str, icon: &gio::Icon, css_class: &str, action: impl Fn(&Rc<App>) + 'static) -> gtk::Box {
        let inner = gtk::Box::new(gtk::Orientation::Horizontal, 8);
        let img = gtk::Image::from_gicon(icon);
        img.set_pixel_size(15);
        if !css_class.is_empty() {
            img.add_css_class(css_class);
        }
        inner.append(&img);
        inner.append(&gtk::Label::builder().label(name).ellipsize(pango::EllipsizeMode::End).xalign(0.0).hexpand(true).build());
        let button = gtk::Button::builder().child(&inner).has_frame(false).hexpand(true).css_classes(["zf-place"]).build();
        let app = self.clone();
        button.connect_clicked(move |_| action(&app));
        let row = gtk::Box::new(gtk::Orientation::Horizontal, 0);
        row.append(&button);
        self.places.append(&row);
        row
    }

    fn heading(&self, text: &str) {
        let label = gtk::Label::builder().label(text).xalign(0.0).css_classes(["zf-heading"]).build();
        self.places.append(&label);
    }

    fn tag_row(self: &Rc<Self>, name: &str, dot_class: &str) {
        let inner = gtk::Box::new(gtk::Orientation::Horizontal, 8);
        let dot = gtk::Box::builder().valign(gtk::Align::Center).css_classes(["zf-dot", dot_class]).build();
        dot.set_size_request(10, 10);
        inner.append(&dot);
        inner.append(&gtk::Label::builder().label(name).xalign(0.0).build());
        let btn = gtk::Button::builder().child(&inner).has_frame(false).hexpand(true).css_classes(["zf-place"]).build();
        let tag = name.to_string();
        let app = self.clone();
        btn.connect_clicked(move |_| {
            let current = app.active_tag.borrow().clone();
            if current.as_deref() == Some(tag.as_str()) {
                app.active_tag.replace(None);
                app.title_label.set_text(
                    &app.here().basename().map(|b| b.to_string_lossy().to_string()).unwrap_or_else(|| "Files".to_string()),
                );
            } else {
                app.active_tag.replace(Some(tag.clone()));
                app.title_label.set_text(&format!("Tag: {tag}"));
            }
            app.filter.changed(gtk::FilterChange::Different);
            app.update_status();
        });
        self.places.append(&btn);
    }

    fn sidebar(self: &Rc<Self>) {
        while let Some(child) = self.places.first_child() {
            self.places.remove(&child);
        }
        self.heading("Favorites");
        self.place("Recents", gio::ThemedIcon::new("document-open-recent-symbolic").upcast_ref(), "zf-side-icon", |a| {
            a.go(&gio::File::for_uri("recent:///"));
        });
        use glib::UserDirectory as D;
        let home = glib::home_dir();
        let folders = [
            ("Home", "user-home-symbolic", Some(home.clone())),
            ("Desktop", "user-desktop-symbolic", glib::user_special_dir(D::Desktop)),
            ("Documents", "folder-documents-symbolic", glib::user_special_dir(D::Documents)),
            ("Downloads", "folder-download-symbolic", glib::user_special_dir(D::Downloads)),
            ("Pictures", "folder-pictures-symbolic", glib::user_special_dir(D::Pictures)),
            ("Music", "folder-music-symbolic", glib::user_special_dir(D::Music)),
            ("Videos", "folder-videos-symbolic", glib::user_special_dir(D::Videos)),
        ];
        for (name, icon, path) in folders {
            if let Some(path) = path {
                self.place(name, gio::ThemedIcon::new(icon).upcast_ref(), "zf-side-icon", move |a| {
                    a.go(&gio::File::for_path(&path));
                });
            }
        }
        let projects = home.join("Projects");
        if projects.is_dir() {
            self.place("Projects", gio::ThemedIcon::new("folder-symbolic").upcast_ref(), "zf-side-icon", move |a| {
                a.go(&gio::File::for_path(&projects));
            });
        }
        self.heading("Locations");
        self.place("Computer", gio::ThemedIcon::new("drive-harddisk-symbolic").upcast_ref(), "zf-side-icon", |a| {
            a.go(&gio::File::for_uri("file:///"));
        });
        // Plugged in but not mounted yet (USB sticks, other partitions, locked phones).
        for volume in self.volumes.volumes() {
            if volume.get_mount().is_none() {
                let v = volume.clone();
                self.place(&volume.name(), &volume.symbolic_icon(), "zf-side-icon", move |a| {
                    let (app, v2) = (a.clone(), v.clone());
                    let operation = gtk::MountOperation::new(Some(&a.window));
                    v.mount(gio::MountMountFlags::NONE, Some(&operation), gio::Cancellable::NONE, move |r| match r {
                        Ok(()) => {
                            if let Some(m) = v2.get_mount() {
                                app.go(&m.default_location());
                            }
                        }
                        Err(e) => app.error(e.message()),
                    });
                });
            }
        }
        for mount in self.volumes.mounts().into_iter().filter(|m| !m.is_shadowed()) {
            let root = mount.default_location();
            let row = self.place(&mount.name(), &mount.symbolic_icon(), "zf-side-icon", move |a| a.go(&root));
            if mount.can_eject() || mount.can_unmount() {
                let eject = gtk::Button::builder()
                    .icon_name("media-eject-symbolic")
                    .has_frame(false)
                    .tooltip_text("Eject")
                    .build();
                let app = self.clone();
                eject.connect_clicked(move |_| {
                    if app.here().equal(&mount.root()) || app.here().has_prefix(&mount.root()) {
                        app.show(&gio::File::for_path(glib::home_dir()));
                    }
                    let a = app.clone();
                    let done = move |r: Result<(), glib::Error>| match r {
                        Ok(()) => a.sidebar(),
                        Err(e) => a.error(e.message()),
                    };
                    let flags = gio::MountUnmountFlags::NONE;
                    if mount.can_eject() {
                        mount.eject_with_operation(flags, gio::MountOperation::NONE, gio::Cancellable::NONE, done);
                    } else {
                        mount.unmount_with_operation(flags, gio::MountOperation::NONE, gio::Cancellable::NONE, done);
                    }
                });
                row.append(&eject);
            }
        }
        self.place("Network", gio::ThemedIcon::new("network-server-symbolic").upcast_ref(), "zf-side-icon", |a| {
            a.go(&gio::File::for_uri("network:///"));
        });
        self.place("Trash", gio::ThemedIcon::new("user-trash-symbolic").upcast_ref(), "zf-side-icon", |a| {
            a.go(&gio::File::for_uri("trash:///"));
        });

        self.heading("Tags");
        self.tag_row("Work", "zf-dot-blue");
        self.tag_row("Debian", "zf-dot-red");
        self.tag_row("Personal", "zf-dot-green");
    }

    fn key(self: &Rc<Self>, key: gdk::Key, ctrl: bool, alt: bool) -> bool {
        let pick = |cut| {
            let files: Vec<gio::File> = self.selected().iter().filter_map(file_of).collect();
            if let Some(display) = gdk::Display::default() {
                let mut text = if cut { "cut\n".to_string() } else { "copy\n".to_string() };
                text.push_str(&files.iter().map(|f| f.uri().to_string()).collect::<Vec<_>>().join("\n"));
                display.clipboard().set_text(&text);
            }
            *self.clipboard.borrow_mut() = (files, cut);
        };
        match key {
            gdk::Key::space => self.preview(),
            gdk::Key::Left if alt => self.step(true),
            gdk::Key::Right if alt => self.step(false),
            gdk::Key::BackSpace => {
                if let Some(p) = self.here().parent() {
                    self.go(&p);
                }
            }
            gdk::Key::c if ctrl => pick(false),
            gdk::Key::x if ctrl => pick(true),
            gdk::Key::v if ctrl => self.paste(),
            gdk::Key::h if ctrl => {
                self.hidden.set(!self.hidden.get());
                self.filter.changed(gtk::FilterChange::Different);
                self.update_status();
            }
            gdk::Key::n if ctrl => self.ask("New Folder", "untitled folder", |a, name| {
                if let Err(e) = free_name(&a.here(), name).make_directory(gio::Cancellable::NONE) {
                    a.error(e.message());
                }
            }),
            gdk::Key::F2 => {
                if let Some(info) = self.selected().into_iter().next() {
                    let name = info.display_name();
                    self.ask("Rename", &name, move |a, new| {
                        if let Some(f) = file_of(&info) {
                            if let Err(e) = f.set_display_name(new, gio::Cancellable::NONE) {
                                a.error(e.message());
                            }
                        }
                    });
                }
            }
            gdk::Key::Delete => {
                for f in self.selected().iter().filter_map(file_of) {
                    if let Err(e) = f.trash(gio::Cancellable::NONE) {
                        self.error(e.message());
                    }
                }
            }
            _ => return false,
        }
        true
    }
}

const CSS: &str = r#"
window.zf-win { background: #ffffff; color: #1d1d1f; }
.zf-sidebar { background: #f2f2f5; border-right: 1px solid #e1e1e6; padding: 10px 8px; }
.zf-heading { color: #86868b; font-size: 11px; font-weight: 700; margin: 12px 10px 4px; }
.zf-place { background: transparent; background-image: none; border: none; box-shadow: none; padding: 5px 10px; border-radius: 7px; font-size: 12.5px; color: #242428; }
.zf-place:hover { background: rgba(0,0,0,0.055); }
.zf-side-icon { color: #0a74da; }
.zf-dot { border-radius: 99px; }
.zf-dot-blue { background: #0a74da; }
.zf-dot-red { background: #e03a3e; }
.zf-dot-green { background: #26a244; }
.zf-toolbar { background: #f6f6f8; border-bottom: 1px solid #e4e4e8; padding: 6px 12px; }
.zf-title { font-size: 14px; font-weight: 700; margin-left: 8px; }
.zf-seg { background: #e7e7ec; border-radius: 7px; padding: 2px; }
.zf-seg button { min-height: 24px; min-width: 28px; padding: 2px 6px; border: none; border-radius: 5px; background: transparent; }
.zf-seg button:checked { background: #ffffff; box-shadow: 0 1px 2px rgba(0,0,0,0.12); }
.zf-search { min-width: 170px; border-radius: 7px; }
.zf-grid { background: #ffffff; padding: 16px; }
.zf-grid > child { border-radius: 10px; padding: 8px; }
.zf-grid > child:selected { background: rgba(10,116,218,0.14); }
.zf-tile { padding: 8px 6px; }
.zf-icon-card { min-width: 68px; min-height: 60px; border-radius: 12px; border: 1px solid #e5e5ea; background: #f7f7fa; }
.zf-icon-card.zf-blue { background: #e8f1fd; border-color: #c5dcf9; color: #0a74da; }
.zf-icon-card.zf-green { background: #eaf7ee; border-color: #bde6c8; color: #1f8d3f; }
.zf-icon-card.zf-purple { background: #f2ecfb; border-color: #d9c7f5; color: #6e44b5; }
.zf-icon-card.zf-amber { background: #fdf3e7; border-color: #f4d6b0; color: #b56510; }
.zf-icon-card.zf-rose { background: #fdecef; border-color: #f6c4cc; color: #c42b47; }
.zf-icon-card.zf-slate { background: #f3f3f6; border-color: #dedee4; color: #4f5560; }
.zf-name { font-size: 12px; font-weight: 550; }
.zf-meta { font-size: 10.5px; color: #7a7a82; }
.zf-status { background: #f6f6f8; border-top: 1px solid #e4e4e8; padding: 4px 12px; font-size: 11px; color: #5f5f66; }
.zf-crumb { font-size: 11px; padding: 2px 4px; color: #5f5f66; }
.zf-crumb:hover { color: #111114; }
.zf-crumb-sep { font-size: 11px; opacity: 0.45; }

window.zf-win.zenova-dark { background: #1e1e22; color: #f0f0f3; }
.zenova-dark .zf-sidebar { background: #26262b; border-right-color: #38383f; }
.zenova-dark .zf-place { color: #e4e4ea; }
.zenova-dark .zf-place:hover { background: rgba(255,255,255,0.08); }
.zenova-dark .zf-toolbar, .zenova-dark .zf-status { background: #2a2a30; border-color: #38383f; color: #c4c4cc; }
.zenova-dark .zf-seg { background: #36363d; }
.zenova-dark .zf-seg button:checked { background: #4a4a53; color: #ffffff; }
.zenova-dark .zf-grid { background: #1e1e22; }
.zenova-dark .zf-icon-card { background: #2b2b31; border-color: #3c3c44; }
.zenova-dark .zf-icon-card.zf-blue { background: #1d3554; border-color: #2c4f7a; color: #6ab0ff; }
.zenova-dark .zf-icon-card.zf-green { background: #1c3a27; border-color: #2a5a3c; color: #5ad17a; }
.zenova-dark .zf-icon-card.zf-purple { background: #312548; border-color: #49366b; color: #b794f6; }
.zenova-dark .zf-icon-card.zf-amber { background: #3d2c1b; border-color: #5c4227; color: #f6ad55; }
.zenova-dark .zf-icon-card.zf-rose { background: #42222a; border-color: #63333e; color: #fc8196; }
.zenova-dark .zf-icon-card.zf-slate { background: #2d2d34; border-color: #3f3f48; color: #c4c4cc; }
.zenova-dark .zf-meta, .zenova-dark .zf-crumb { color: #a0a0aa; }
"#;

fn build(application: &gtk::Application, start: Option<gio::File>) {
    let dir = gtk::DirectoryList::new(Some(ATTRS), gio::File::NONE);
    let filter = gtk::CustomFilter::new(|_| true);
    let sorter = gtk::CustomSorter::new(|a, b| {
        let key = |o: &glib::Object| {
            let i = o.downcast_ref::<gio::FileInfo>().unwrap();
            (i.file_type() != gio::FileType::Directory, i.display_name().to_lowercase())
        };
        key(a).cmp(&key(b)).into()
    });
    let sorted = gtk::SortListModel::new(Some(dir.clone()), Some(sorter));
    let shown = gtk::FilterListModel::new(Some(sorted), Some(filter.clone()));
    let selection = gtk::MultiSelection::new(Some(shown));

    let slot: Rc<RefCell<Option<Rc<App>>>> = Default::default();
    let factory = gtk::SignalListItemFactory::new();
    let shared = slot.clone();
    factory.connect_setup(move |_, item| {
        let cell = gtk::Box::builder()
            .orientation(gtk::Orientation::Vertical)
            .spacing(6)
            .halign(gtk::Align::Center)
            .valign(gtk::Align::Start)
            .css_classes(["zf-tile"])
            .width_request(116)
            .build();
        let card = gtk::Box::builder()
            .halign(gtk::Align::Center)
            .valign(gtk::Align::Center)
            .css_classes(["zf-icon-card"])
            .build();
        let img = gtk::Image::builder()
            .pixel_size(28)
            .halign(gtk::Align::Center)
            .valign(gtk::Align::Center)
            .hexpand(true)
            .vexpand(true)
            .build();
        card.append(&img);
        let texts = gtk::Box::builder().orientation(gtk::Orientation::Vertical).spacing(1).build();
        let name = gtk::Label::builder()
            .wrap(true)
            .wrap_mode(pango::WrapMode::WordChar)
            .lines(2)
            .ellipsize(pango::EllipsizeMode::Middle)
            .max_width_chars(16)
            .justify(gtk::Justification::Center)
            .css_classes(["zf-name"])
            .build();
        let meta = gtk::Label::builder().css_classes(["zf-meta"]).build();
        texts.append(&name);
        texts.append(&meta);
        cell.append(&card);
        cell.append(&texts);

        let item = item.downcast_ref::<gtk::ListItem>().unwrap();
        item.set_child(Some(&cell));

        let drag = gtk::DragSource::builder().actions(gdk::DragAction::MOVE | gdk::DragAction::COPY).build();
        let (li, app) = (item.clone(), shared.clone());
        drag.connect_prepare(move |_, _, _| {
            let app = app.borrow().clone()?;
            if !app.selection.is_selected(li.position()) {
                app.selection.select_item(li.position(), true);
            }
            let files: Vec<gio::File> = app.selected().iter().filter_map(file_of).collect();
            Some(gdk::ContentProvider::for_value(&gdk::FileList::from_array(&files).to_value()))
        });
        cell.add_controller(drag);

        let drop = gtk::DropTarget::new(gdk::FileList::static_type(), gdk::DragAction::MOVE | gdk::DragAction::COPY);
        let (li, app) = (item.clone(), shared.clone());
        drop.connect_drop(move |_, value, _, _| {
            let Some(app) = app.borrow().clone() else { return false };
            let folder = li
                .item()
                .and_downcast::<gio::FileInfo>()
                .filter(|i| i.file_type() == gio::FileType::Directory)
                .and_then(|i| file_of(&i));
            let (Some(folder), Ok(files)) = (folder, value.get::<gdk::FileList>()) else {
                return false;
            };
            app.transfer(files.files(), folder, true);
            true
        });
        cell.add_controller(drop);
    });

    let shared = slot.clone();
    factory.connect_bind(move |_, item| {
        let item = item.downcast_ref::<gtk::ListItem>().unwrap();
        let info = item.item().and_downcast::<gio::FileInfo>().unwrap();
        let cell = item.child().and_downcast::<gtk::Box>().unwrap();
        let card = cell.first_child().and_downcast::<gtk::Box>().unwrap();
        let img = card.first_child().and_downcast::<gtk::Image>().unwrap();
        let texts = cell.last_child().and_downcast::<gtk::Box>().unwrap();
        let name = texts.first_child().and_downcast::<gtk::Label>().unwrap();
        let meta = texts.last_child().and_downcast::<gtk::Label>().unwrap();

        let list = shared.borrow().as_ref().is_some_and(|a| a.list.get());
        cell.set_orientation(if list { gtk::Orientation::Horizontal } else { gtk::Orientation::Vertical });
        cell.set_halign(if list { gtk::Align::Fill } else { gtk::Align::Center });
        card.set_size_request(if list { 32 } else { 68 }, if list { 32 } else { 60 });
        img.set_pixel_size(if list { 18 } else { 28 });
        name.set_xalign(if list { 0.0 } else { 0.5 });
        meta.set_xalign(if list { 0.0 } else { 0.5 });
        texts.set_hexpand(list);

        for c in ["zf-blue", "zf-green", "zf-purple", "zf-amber", "zf-rose", "zf-slate"] {
            card.remove_css_class(c);
        }
        let (accent, icon_name) = icon_accent(&info);
        card.add_css_class(accent);
        img.set_icon_name(Some(icon_name));
        name.set_text(&info.display_name());
        if info.file_type() == gio::FileType::Directory {
            meta.set_text("Folder");
        } else {
            meta.set_text(&glib::format_size(info.size().max(0) as u64));
        }
    });

    let grid = gtk::GridView::new(Some(selection.clone()), Some(factory));
    grid.add_css_class("zf-grid");
    grid.set_max_columns(8);
    grid.set_enable_rubberband(true);

    let places = gtk::Box::builder().orientation(gtk::Orientation::Vertical).spacing(2).css_classes(["zf-sidebar"]).build();
    let search = gtk::SearchEntry::builder().placeholder_text("Search").css_classes(["zf-search"]).build();
    let title_label = gtk::Label::builder().label("Home").css_classes(["zf-title"]).build();
    let back = gtk::Button::builder().icon_name("go-previous-symbolic").has_frame(false).build();
    let forward = gtk::Button::builder().icon_name("go-next-symbolic").has_frame(false).build();

    let icon_btn = gtk::ToggleButton::builder().icon_name("view-grid-symbolic").active(true).tooltip_text("Icon view").build();
    let list_btn = gtk::ToggleButton::builder().icon_name("view-list-symbolic").group(&icon_btn).tooltip_text("List view").build();
    let seg = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).spacing(2).css_classes(["zf-seg"]).build();
    seg.append(&icon_btn);
    seg.append(&list_btn);

    let toolbar = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).spacing(6).css_classes(["zf-toolbar"]).build();
    toolbar.append(&back);
    toolbar.append(&forward);
    toolbar.append(&title_label);
    let spacer = gtk::Box::builder().hexpand(true).build();
    toolbar.append(&spacer);
    toolbar.append(&seg);
    toolbar.append(&search);

    let breadcrumb = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).spacing(4).hexpand(true).build();
    let status_label = gtk::Label::builder().label("").xalign(1.0).build();
    let statusbar = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).spacing(8).css_classes(["zf-status"]).build();
    statusbar.append(&breadcrumb);
    statusbar.append(&status_label);

    let main = gtk::Box::new(gtk::Orientation::Vertical, 0);
    main.append(&toolbar);
    main.append(&gtk::ScrolledWindow::builder().child(&grid).vexpand(true).build());
    let progress = gtk::ProgressBar::builder().show_text(true).visible(false).build();
    main.append(&progress);
    main.append(&statusbar);

        let side = gtk::ScrolledWindow::builder()
        .child(&places)
        .hscrollbar_policy(gtk::PolicyType::Never)
        .width_request(210)
        .build();
    let split = gtk::Paned::builder()
        .start_child(&side)
        .end_child(&main)
        .position(210)
        .shrink_start_child(false)
        .resize_start_child(false)
        .build();
    let window = gtk::ApplicationWindow::builder()
        .application(application)
        .title("Files")
        .default_width(1020)
        .default_height(640)
        .css_classes(["zf-win"])
        .child(&split)
        .build();
    let column = gtk::Box::new(gtk::Orientation::Vertical, 0);
    column.add_css_class("zf-sidebar");
    column.append(&frame::merged_titlebar(&window));
    split.set_start_child(None::<&gtk::Widget>);
    side.set_vexpand(true);
    column.append(&side);
    split.set_start_child(Some(&column));

    let css = gtk::CssProvider::new();
    css.load_from_string(CSS);
    gtk::style_context_add_provider_for_display(
        &gdk::Display::default().unwrap(),
        &css,
        gtk::STYLE_PROVIDER_PRIORITY_APPLICATION,
    );
    sync_theme(&window);

    let app = Rc::new(App {
        window,
        dir,
        filter,
        selection,
        places,
        search,
        title_label,
        breadcrumb,
        status_label,
        volumes: gio::VolumeMonitor::get(),
        hidden: Default::default(),
        list: Default::default(),
        active_tag: Default::default(),
        tags: RefCell::new(load_tags()),
        progress,
        jobs: Default::default(),
        back: Default::default(),
        forward: Default::default(),
        clipboard: Default::default(),
        icon_btn: icon_btn.clone(),
        list_btn: list_btn.clone(),
    });
    *slot.borrow_mut() = Some(app.clone());

    let (a, g) = (app.clone(), grid.clone());
    list_btn.connect_toggled(move |b| {
        let is_list = b.is_active();
        a.list.set(is_list);
        g.set_max_columns(if is_list { 1 } else { 8 });
        let f = g.factory();
        g.set_factory(gtk::ListItemFactory::NONE);
        g.set_factory(f.as_ref());
    });
    let _ = &app.icon_btn;
    let _ = &app.list_btn;

    let menu = gio::Menu::new();
    let actions = gio::SimpleActionGroup::new();
    for (id, label, key, ctrl) in [
        ("open", "Open", gdk::Key::Return, false),
        ("look", "Quick Look", gdk::Key::space, false),
        ("copy", "Copy", gdk::Key::c, true),
        ("cut", "Cut", gdk::Key::x, true),
        ("paste", "Paste", gdk::Key::v, true),
        ("desktop", "Copy to Desktop", gdk::Key::VoidSymbol, false),
        ("rename", "Rename…", gdk::Key::F2, false),
        ("new", "New Folder…", gdk::Key::n, true),
        ("tag-work", "Toggle Tag: Work", gdk::Key::VoidSymbol, false),
        ("tag-debian", "Toggle Tag: Debian", gdk::Key::VoidSymbol, false),
        ("tag-personal", "Toggle Tag: Personal", gdk::Key::VoidSymbol, false),
        ("bin", "Move to Trash", gdk::Key::Delete, false),
    ] {
        menu.append(Some(label), Some(&format!("file.{id}")));
        let action = gio::SimpleAction::new(id, None);
        let a = app.clone();
        let id_owned = id.to_string();
        action.connect_activate(move |_, _| match id_owned.as_str() {
            "open" => {
                if let Some(info) = a.selected().first() {
                    a.open(info);
                }
            }
            "desktop" => {
                let desktop = glib::user_special_dir(glib::UserDirectory::Desktop)
                    .unwrap_or_else(|| glib::home_dir().join("Desktop"));
                let files = a.selected().iter().filter_map(file_of).collect();
                a.transfer(files, gio::File::for_path(desktop), false);
            }
            "tag-work" => a.toggle_tag("Work"),
            "tag-debian" => a.toggle_tag("Debian"),
            "tag-personal" => a.toggle_tag("Personal"),
            _ => {
                a.key(key, ctrl, false);
            }
        });
        actions.add_action(&action);
    }
    app.window.insert_action_group("file", Some(&actions));
    let popup = gtk::PopoverMenu::from_model(Some(&menu));
    popup.set_parent(&main);
    popup.set_has_arrow(false);
    let click = gtk::GestureClick::builder().button(3).propagation_phase(gtk::PropagationPhase::Capture).build();
    let (g, m) = (grid.clone(), main.clone());
    click.connect_pressed(move |gesture, _, x, y| {
        let mut hit = g.pick(x, y, gtk::PickFlags::DEFAULT);
        while let Some(widget) = hit {
            if widget.parent().as_ref() == Some(g.upcast_ref()) {
                widget.activate_action("listitem.select", Some(&(false, false).to_variant())).ok();
                break;
            }
            hit = widget.parent();
        }
        if let Some((px, py)) = g.translate_coordinates(&m, x, y) {
            popup.set_pointing_to(Some(&gdk::Rectangle::new(px as i32, py as i32, 1, 1)));
            popup.popup();
        }
        gesture.set_state(gtk::EventSequenceState::Claimed);
    });
    grid.add_controller(click);

    let drop = gtk::DropTarget::new(gdk::FileList::static_type(), gdk::DragAction::COPY | gdk::DragAction::MOVE);
    let a = app.clone();
    drop.connect_drop(move |_, value, _, _| {
        let Ok(files) = value.get::<gdk::FileList>() else { return false };
        let folder = a.here();
        let outside: Vec<_> = files
            .files()
            .into_iter()
            .filter(|f| !f.parent().is_some_and(|p| p.equal(&folder)))
            .collect();
        a.transfer(outside, folder, false);
        true
    });
    main.add_controller(drop);

    let a = app.clone();
    app.filter.set_filter_func(move |o| {
        let i = o.downcast_ref::<gio::FileInfo>().unwrap();
        let query = a.search.text().to_lowercase();
        let matches_hidden = a.hidden.get() || !i.is_hidden();
        let matches_query = i.display_name().to_lowercase().contains(&query);
        let matches_tag = match a.active_tag.borrow().as_deref() {
            None => true,
            Some(tag) => file_of(i)
                .map(|f| {
                    a.tags
                        .borrow()
                        .get(tag)
                        .is_some_and(|set| set.contains(f.uri().as_str()))
                })
                .unwrap_or(false),
        };
        matches_hidden && matches_query && matches_tag
    });
    let a = app.clone();
    app.search.connect_search_changed(move |_| {
        a.filter.changed(gtk::FilterChange::Different);
        a.update_status();
    });
    let a = app.clone();
    app.selection.connect_items_changed(move |_, _, _, _| a.update_status());
    let a = app.clone();
    grid.connect_activate(move |_, i| {
        if let Some(info) = a.selection.item(i).and_downcast::<gio::FileInfo>() {
            a.open(&info);
        }
    });
    let a = app.clone();
    app.dir.connect_error_notify(move |d| {
        if let Some(e) = d.error() {
            a.error(e.message());
        }
    });
    let a = app.clone();
    back.connect_clicked(move |_| a.step(true));
    let a = app.clone();
    forward.connect_clicked(move |_| a.step(false));

    let keys = gtk::EventControllerKey::new();
    keys.set_propagation_phase(gtk::PropagationPhase::Capture);
    let a = app.clone();
    keys.connect_key_pressed(move |_, key, _, state| {
        let handled = a.key(
            key,
            state.contains(gdk::ModifierType::CONTROL_MASK),
            state.contains(gdk::ModifierType::ALT_MASK),
        );
        if handled {
            glib::Propagation::Stop
        } else {
            glib::Propagation::Proceed
        }
    });
    grid.add_controller(keys);

    macro_rules! refresh {
        ($($signal:ident),*) => {$( let a = app.clone(); app.volumes.$signal(move |_, _| a.sidebar()); )*};
    }
    refresh!(
        connect_mount_added,
        connect_mount_removed,
        connect_mount_changed,
        connect_volume_added,
        connect_volume_removed,
        connect_volume_changed
    );
    app.sidebar();
    app.show(&start.unwrap_or_else(|| gio::File::for_path(glib::home_dir())));
    app.window.present();
    grid.grab_focus();
}

fn main() -> glib::ExitCode {
    let app = gtk::Application::builder()
        .application_id("org.zenova.Files")
        .flags(gio::ApplicationFlags::HANDLES_OPEN)
        .build();
    app.connect_activate(|a| build(a, None));
    app.connect_open(|a, files, _| build(a, files.first().cloned()));
    app.run()
}
