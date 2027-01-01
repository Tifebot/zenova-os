//! Zenova Photos: local photo library with Years/Months/All Photos, Favorites, and Albums.
#[path = "../../zenova-ui/frame.rs"]
mod frame;
use gtk::{gdk, gio, glib, pango, prelude::*};
use std::{
    cell::RefCell,
    collections::{HashMap, HashSet},
    fs,
    path::{Path, PathBuf},
    rc::Rc,
    time::UNIX_EPOCH,
};

#[derive(Clone)]
struct Photo {
    path: PathBuf,
    name: String,
    year: i32,
    month: i32,
    date_label: String,
}

struct State {
    photos: Vec<Photo>,
    favorites: HashSet<String>,
    albums: HashMap<String, HashSet<String>>,
    view: String,
    group_mode: String, // "all" | "months" | "years"
}

struct App {
    window: gtk::ApplicationWindow,
    state: RefCell<State>,
    sidebar: gtk::Box,
    header_title: gtk::Label,
    count_label: gtk::Label,
    content: gtk::Box,
}

fn data_dir() -> PathBuf {
    glib::user_data_dir().join("zenova").join("photos")
}

fn favs_path() -> PathBuf {
    data_dir().join("favorites.txt")
}

fn albums_path() -> PathBuf {
    data_dir().join("albums.tsv")
}

fn load_favorites() -> HashSet<String> {
    fs::read_to_string(favs_path())
        .map(|s| s.lines().filter(|l| !l.is_empty()).map(|l| l.to_string()).collect())
        .unwrap_or_default()
}

fn save_favorites(favs: &HashSet<String>) {
    let _ = fs::create_dir_all(data_dir());
    let mut lines: Vec<&str> = favs.iter().map(|s| s.as_str()).collect();
    lines.sort();
    let _ = fs::write(favs_path(), lines.join("\n"));
}

fn load_albums() -> HashMap<String, HashSet<String>> {
    let mut map: HashMap<String, HashSet<String>> = HashMap::new();
    if let Ok(text) = fs::read_to_string(albums_path()) {
        for line in text.lines() {
            let mut parts = line.splitn(2, '\t');
            if let (Some(album), Some(path)) = (parts.next(), parts.next()) {
                if !album.is_empty() && !path.is_empty() {
                    map.entry(album.to_string()).or_default().insert(path.to_string());
                }
            }
        }
    }
    map
}

fn save_albums(albums: &HashMap<String, HashSet<String>>) {
    let _ = fs::create_dir_all(data_dir());
    let mut out = String::new();
    for (album, paths) in albums {
        for p in paths {
            out.push_str(album);
            out.push('\t');
            out.push_str(p);
            out.push('\n');
        }
    }
    let _ = fs::write(albums_path(), out);
}

fn is_image(path: &Path) -> bool {
    matches!(
        path.extension().and_then(|e| e.to_str()).map(|e| e.to_lowercase()).as_deref(),
        Some("jpg" | "jpeg" | "png" | "webp" | "gif" | "bmp" | "svg")
    )
}

fn photo_from_path(path: PathBuf) -> Photo {
    let secs = fs::metadata(&path).and_then(|m| m.modified()).ok()
        .and_then(|t| t.duration_since(UNIX_EPOCH).ok()).map(|d| d.as_secs() as i64).unwrap_or(0);
    let date = glib::DateTime::from_unix_local(secs).ok();
    let year = date.as_ref().map(|d| d.year()).unwrap_or(0);
    let month = date.as_ref().map(|d| d.month()).unwrap_or(0);
    let date_label = date.as_ref().and_then(|d| d.format("%B %Y").ok())
        .map(|s| s.to_string()).unwrap_or_else(|| "Unknown Date".to_string());
    let name = path.file_name().map(|n| n.to_string_lossy().to_string()).unwrap_or_default();
    Photo { path, name, year, month, date_label }
}

fn scan_dir(dir: &Path, out: &mut Vec<Photo>, depth: usize) {
    if depth > 4 || out.len() > 600 {
        return;
    }
    let Ok(entries) = fs::read_dir(dir) else { return };
    for entry in entries.flatten() {
        let path = entry.path();
        if path.is_dir() {
            if !path.file_name().is_some_and(|n| n.to_string_lossy().starts_with('.')) {
                scan_dir(&path, out, depth + 1);
            }
        } else if is_image(&path) {
            out.push(photo_from_path(path));
        }
    }
}

fn scan_photos() -> Vec<Photo> {
    let mut photos = Vec::new();
    let root = glib::user_special_dir(glib::UserDirectory::Pictures)
        .unwrap_or_else(|| glib::home_dir().join("Pictures"));
    scan_dir(&root, &mut photos, 0);
    photos.sort_by(|a, b| (b.year, b.month, &b.name).cmp(&(a.year, a.month, &a.name)));
    photos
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
    fn open_viewer(self: &Rc<Self>, photo: Photo) {
        let key = photo.path.display().to_string();
        let is_fav = self.state.borrow().favorites.contains(&key);
        let pic = gtk::Picture::for_filename(&photo.path);
        pic.set_can_shrink(true);
        pic.set_hexpand(true);
        pic.set_vexpand(true);

        let fav_btn = gtk::ToggleButton::builder()
            .icon_name("emblem-favorite-symbolic")
            .active(is_fav)
            .tooltip_text("Favorite")
            .build();
        let a = self.clone();
        let k = key.clone();
        fav_btn.connect_toggled(move |b| {
            let mut st = a.state.borrow_mut();
            if b.is_active() {
                st.favorites.insert(k.clone());
            } else {
                st.favorites.remove(&k);
            }
            save_favorites(&st.favorites);
            drop(st);
            a.render();
        });

        let bar = gtk::HeaderBar::builder().decoration_layout("close,minimize,maximize:").build();
        bar.pack_end(&fav_btn);
        let win = gtk::Window::builder()
            .title(&photo.name)
            .transient_for(&self.window)
            .default_width(900)
            .default_height(620)
            .child(&pic)
            .build();
        win.set_titlebar(Some(&bar));
        let keys = gtk::EventControllerKey::new();
        let w = win.clone();
        keys.connect_key_pressed(move |_, key, _, _| {
            if key == gdk::Key::Escape {
                w.close();
                return glib::Propagation::Stop;
            }
            glib::Propagation::Proceed
        });
        win.add_controller(keys);
        win.present();
    }

    fn side_button(self: &Rc<Self>, label: &str, icon_name: &str, view_key: String, active: bool) {
        let inner = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).spacing(8).build();
        let img = gtk::Image::from_icon_name(icon_name);
        img.set_pixel_size(15);
        inner.append(&img);
        inner.append(&gtk::Label::builder().label(label).xalign(0.0).ellipsize(pango::EllipsizeMode::End).build());
        let btn = gtk::Button::builder().child(&inner).has_frame(false).css_classes(["zp-side-btn"]).build();
        if active {
            btn.add_css_class("zp-active");
        }
        let a = self.clone();
        btn.connect_clicked(move |_| {
            a.state.borrow_mut().view = view_key.clone();
            a.build_sidebar();
            a.render();
        });
        self.sidebar.append(&btn);
    }

    fn build_sidebar(self: &Rc<Self>) {
        while let Some(c) = self.sidebar.first_child() {
            self.sidebar.remove(&c);
        }
        let (view, album_names): (String, Vec<String>) = {
            let st = self.state.borrow();
            let mut names: Vec<String> = st.albums.keys().cloned().collect();
            names.sort();
            (st.view.clone(), names)
        };
        self.sidebar.append(&gtk::Label::builder().label("Photos").xalign(0.0).css_classes(["zp-heading"]).build());
        self.side_button("Library", "image-x-generic-symbolic", "Library".to_string(), view == "Library");
        self.side_button("Memories", "starred-symbolic", "Memories".to_string(), view == "Memories");
        self.side_button("Favorites", "emblem-favorite-symbolic", "Favorites".to_string(), view == "Favorites");

        self.sidebar.append(&gtk::Label::builder().label("My Albums").xalign(0.0).css_classes(["zp-heading"]).build());
        for name in album_names {
            self.side_button(&name, "folder-pictures-symbolic", format!("album:{name}"), view == format!("album:{name}"));
        }
        let add_album = gtk::Button::builder().label("+ New Album").has_frame(false).css_classes(["zp-side-btn"]).build();
        let a = self.clone();
        add_album.connect_clicked(move |_| {
            let entry = gtk::Entry::builder().placeholder_text("Album name").margin_top(14).margin_bottom(14).margin_start(14).margin_end(14).build();
            let dlg = gtk::Window::builder().title("New Album").modal(true).resizable(false).transient_for(&a.window).child(&entry).build();
            let (app, w) = (a.clone(), dlg.clone());
            entry.connect_activate(move |e| {
                let name = e.text().trim().to_string();
                if !name.is_empty() {
                    let mut st = app.state.borrow_mut();
                    st.albums.entry(name.clone()).or_default();
                    save_albums(&st.albums);
                    st.view = format!("album:{name}");
                    drop(st);
                    app.build_sidebar();
                    app.render();
                    w.close();
                }
            });
            dlg.present();
        });
        self.sidebar.append(&add_album);
    }

    fn render(self: &Rc<Self>) {
        while let Some(c) = self.content.first_child() {
            self.content.remove(&c);
        }
        let (title, group_mode, filtered): (String, String, Vec<Photo>) = {
            let st = self.state.borrow();
            let title = st.view.strip_prefix("album:").unwrap_or(&st.view).to_string();
            let list: Vec<Photo> = st
                .photos
                .iter()
                .filter(|p| {
                    let key = p.path.display().to_string();
                    match st.view.as_str() {
                        "Favorites" => st.favorites.contains(&key),
                        "Memories" => p.year > 0,
                        v if v.starts_with("album:") => {
                            let name = v.strip_prefix("album:").unwrap_or("");
                            st.albums.get(name).is_some_and(|s| s.contains(&key))
                        }
                        _ => true,
                    }
                })
                .cloned()
                .collect();
            (title, st.group_mode.clone(), list)
        };
        self.header_title.set_text(&title);
        let count = filtered.len();
        self.count_label.set_text(&format!("{count} {}", if count == 1 { "Photo" } else { "Photos" }));

        if filtered.is_empty() {
            let empty = gtk::Box::builder().orientation(gtk::Orientation::Vertical).spacing(6).halign(gtk::Align::Center).valign(gtk::Align::Center).margin_top(80).build();
            empty.append(&gtk::Label::builder().label("No Photos Found").css_classes(["zp-section-title"]).build());
            empty.append(&gtk::Label::builder().label("Add images to ~/Pictures to see them here.").css_classes(["zp-muted"]).build());
            self.content.append(&empty);
            return;
        }

        let mut groups: Vec<(String, Vec<Photo>)> = Vec::new();
        for p in filtered {
            let key = match group_mode.as_str() {
                "years" => if p.year > 0 { p.year.to_string() } else { "Unknown".to_string() },
                "months" => p.date_label.clone(),
                _ => "All Photos".to_string(),
            };
            if let Some(last) = groups.last_mut().filter(|(k, _)| k == &key) {
                last.1.push(p);
            } else {
                groups.push((key, vec![p]));
            }
        }

        for (label, items) in groups {
            if group_mode != "all" {
                self.content.append(&gtk::Label::builder().label(&label).xalign(0.0).css_classes(["zp-section-title"]).build());
            } else {
                let first_date = items.first().map(|p| p.date_label.clone()).unwrap_or_default();
                let row = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).build();
                row.append(&gtk::Label::builder().label(&first_date).xalign(0.0).hexpand(true).css_classes(["zp-section-title"]).build());
                row.append(&gtk::Label::builder().label("Local Library").css_classes(["zp-muted"]).build());
                self.content.append(&row);
            }
            let flow = gtk::FlowBox::builder()
                .selection_mode(gtk::SelectionMode::None)
                .column_spacing(12)
                .row_spacing(12)
                .max_children_per_line(4)
                .min_children_per_line(2)
                .homogeneous(true)
                .build();
            for photo in items {
                let pic = gtk::Picture::for_filename(&photo.path);
                pic.set_content_fit(gtk::ContentFit::Cover);
                pic.set_can_shrink(true);
                pic.set_size_request(210, 145);
                pic.add_css_class("zp-thumb");
                let btn = gtk::Button::builder().child(&pic).has_frame(false).css_classes(["zp-thumb-btn"]).tooltip_text(&photo.name).build();
                let a = self.clone();
                let p = photo.clone();
                btn.connect_clicked(move |_| a.open_viewer(p.clone()));
                flow.insert(&btn, -1);
            }
            self.content.append(&flow);
        }
    }
}

const CSS: &str = r#"
window.zp-win { background: #ffffff; color: #1d1d1f; }
.zp-sidebar { background: #f2f2f5; border-right: 1px solid #e1e1e6; padding: 12px 10px; }
.zp-heading { font-size: 11px; font-weight: 700; color: #86868b; margin: 12px 8px 4px; }
.zp-side-btn { background: transparent; background-image: none; border: none; box-shadow: none; padding: 6px 10px; border-radius: 7px; font-size: 12.5px; }
.zp-side-btn.zp-active { background: #e3e5eb; color: #0a74da; font-weight: 600; }
.zp-topbar { background: #ffffff; border-bottom: 1px solid #ececf0; padding: 10px 20px; }
.zp-title { font-size: 18px; font-weight: 700; }
.zp-muted { font-size: 12px; color: #7a7a82; }
.zp-seg { background: #ececf0; border-radius: 8px; padding: 2px; }
.zp-seg button { border: none; border-radius: 6px; padding: 4px 12px; font-size: 12px; background: transparent; }
.zp-seg button:checked { background: #ffffff; font-weight: 600; box-shadow: 0 1px 2px rgba(0,0,0,0.12); }
.zp-content { padding: 16px 22px; }
.zp-section-title { font-size: 14.5px; font-weight: 700; margin: 6px 0 8px; }
.zp-thumb { border-radius: 10px; }
.zp-thumb-btn { padding: 0; border-radius: 10px; }

window.zp-win.zenova-dark { background: #1e1e22; color: #f0f0f3; }
.zenova-dark .zp-sidebar { background: #26262b; border-right-color: #38383f; }
.zenova-dark .zp-side-btn.zp-active { background: #363640; color: #6ab0ff; }
.zenova-dark .zp-topbar { background: #1e1e22; border-bottom-color: #34343c; }
.zenova-dark .zp-seg { background: #34343c; }
.zenova-dark .zp-seg button:checked { background: #4a4a55; color: #ffffff; }
.zenova-dark .zp-muted { color: #a0a0aa; }
"#;

fn build(application: &gtk::Application, start: Option<PathBuf>) {
    let sidebar = gtk::Box::builder().orientation(gtk::Orientation::Vertical).spacing(2).css_classes(["zp-sidebar"]).width_request(200).build();
    let header_title = gtk::Label::builder().label("Library").css_classes(["zp-title"]).build();
    let count_label = gtk::Label::builder().label("0 Photos").css_classes(["zp-muted"]).valign(gtk::Align::Center).build();

    let years_btn = gtk::ToggleButton::builder().label("Years").build();
    let months_btn = gtk::ToggleButton::builder().label("Months").group(&years_btn).build();
    let all_btn = gtk::ToggleButton::builder().label("All Photos").group(&years_btn).active(true).build();
    let seg = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).spacing(2).css_classes(["zp-seg"]).build();
    seg.append(&years_btn);
    seg.append(&months_btn);
    seg.append(&all_btn);

    let topbar = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).spacing(10).css_classes(["zp-topbar"]).build();
    topbar.append(&header_title);
    topbar.append(&count_label);
    topbar.append(&gtk::Box::builder().hexpand(true).build());
    topbar.append(&seg);

    let content = gtk::Box::builder().orientation(gtk::Orientation::Vertical).spacing(10).css_classes(["zp-content"]).build();
    let main = gtk::Box::builder().orientation(gtk::Orientation::Vertical).hexpand(true).build();
    main.append(&topbar);
    main.append(&gtk::ScrolledWindow::builder().child(&content).vexpand(true).build());

    let split = gtk::Paned::builder().start_child(&sidebar).end_child(&main).position(200).shrink_start_child(false).build();
        let window = gtk::ApplicationWindow::builder()
        .application(application)
        .title("Photos")
        .default_width(1020)
        .default_height(650)
        .css_classes(["zp-win"])
        .child(&split)
        .build();
    let column = gtk::Box::new(gtk::Orientation::Vertical, 0);
    column.add_css_class("zp-sidebar");
    column.append(&frame::merged_titlebar(&window));
    split.set_start_child(None::<&gtk::Widget>);
    column.append(&sidebar);
    split.set_start_child(Some(&column));

    let css = gtk::CssProvider::new();
    css.load_from_string(CSS);
    gtk::style_context_add_provider_for_display(&gdk::Display::default().unwrap(), &css, gtk::STYLE_PROVIDER_PRIORITY_APPLICATION);
    sync_theme(&window);

    let app = Rc::new(App {
        window,
        state: RefCell::new(State {
            photos: scan_photos(),
            favorites: load_favorites(),
            albums: load_albums(),
            view: "Library".to_string(),
            group_mode: "all".to_string(),
        }),
        sidebar,
        header_title,
        count_label,
        content,
    });

    for (btn, mode) in [(years_btn, "years"), (months_btn, "months"), (all_btn, "all")] {
        let a = app.clone();
        btn.connect_toggled(move |b| {
            if b.is_active() {
                a.state.borrow_mut().group_mode = mode.to_string();
                a.render();
            }
        });
    }

    app.build_sidebar();
    app.render();
    app.window.present();
    if let Some(path) = start {
        if path.is_file() && is_image(&path) {
            app.open_viewer(photo_from_path(path));
        }
    }
}

fn main() -> glib::ExitCode {
    let app = gtk::Application::builder().application_id("org.zenova.Photos")
        .flags(gio::ApplicationFlags::HANDLES_OPEN).build();
    app.connect_activate(|a| build(a, None));
    app.connect_open(|a, files, _| build(a, files.first().and_then(|f| f.path())));
    app.run()
}
