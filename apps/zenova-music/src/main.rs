//! Zenova Music: local music player backed by mpv IPC and PipeWire.
use gtk::{gdk, gio, glib, pango, prelude::*};
use std::{
    cell::{Cell, RefCell},
    fs,
    io::Write,
    os::unix::net::UnixStream,
    path::{Path, PathBuf},
    process::{Child, Command, Stdio},
    rc::Rc,
    time::Duration,
};

#[derive(Clone)]
struct Track {
    path: PathBuf,
    title: String,
    artist: String,
    album: String,
}

struct State {
    tracks: Vec<Track>,
    queue: Vec<Track>,
    index: usize,
    view: String,
    query: String,
    playing: bool,
    mpv: Option<Child>,
    sock: PathBuf,
}

struct App {
    state: RefCell<State>,
    sidebar: gtk::Box,
    content: gtk::Box,
    now_title: gtk::Label,
    now_sub: gtk::Label,
    play_btn: gtk::Button,
    volume: gtk::Scale,
    suppress_vol: Cell<bool>,
}

fn is_audio(path: &Path) -> bool {
    matches!(
        path.extension().and_then(|e| e.to_str()).map(|e| e.to_lowercase()).as_deref(),
        Some("mp3" | "flac" | "ogg" | "opus" | "wav" | "m4a" | "aac" | "alac")
    )
}

fn scan_dir(dir: &Path, root: &Path, out: &mut Vec<Track>, depth: usize) {
    if depth > 4 || out.len() > 800 {
        return;
    }
    let Ok(entries) = fs::read_dir(dir) else { return };
    for entry in entries.flatten() {
        let path = entry.path();
        if path.is_dir() {
            if !path.file_name().is_some_and(|n| n.to_string_lossy().starts_with('.')) {
                scan_dir(&path, root, out, depth + 1);
            }
        } else if is_audio(&path) {
            let stem = path.file_stem().map(|s| s.to_string_lossy().to_string()).unwrap_or_default();
            let rel = path.strip_prefix(root).ok();
            let mut artist = "Unknown Artist".to_string();
            let mut album = "Local Library".to_string();
            if let Some(r) = rel {
                let comps: Vec<String> = r.components().map(|c| c.as_os_str().to_string_lossy().to_string()).collect();
                if comps.len() >= 3 {
                    artist = comps[0].clone();
                    album = comps[1].clone();
                } else if comps.len() == 2 {
                    album = comps[0].clone();
                }
            }
            let (parsed_artist, title) = if let Some((a, t)) = stem.split_once(" - ") {
                (a.trim().to_string(), t.trim().to_string())
            } else {
                (artist, stem)
            };
            out.push(Track { path, title, artist: parsed_artist, album });
        }
    }
}

fn scan_music() -> Vec<Track> {
    let root = glib::user_special_dir(glib::UserDirectory::Music)
        .unwrap_or_else(|| glib::home_dir().join("Music"));
    let mut tracks = Vec::new();
    scan_dir(&root, &root, &mut tracks, 0);
    tracks.sort_by(|a, b| (&a.album, &a.title).cmp(&(&b.album, &b.title)));
    tracks
}

fn json_escape(s: &str) -> String {
    s.replace('\\', "\\\\").replace('"', "\\\"")
}

fn send_mpv(sock: &Path, json: &str) {
    if let Ok(mut stream) = UnixStream::connect(sock) {
        let _ = stream.write_all(json.as_bytes());
        let _ = stream.write_all(b"\n");
    }
}

fn ensure_mpv(st: &mut State) {
    let alive = st
        .mpv
        .as_mut()
        .is_some_and(|c| c.try_wait().ok().flatten().is_none());
    if alive {
        return;
    }
    let _ = fs::remove_file(&st.sock);
    let sock_arg = format!("--input-ipc-server={}", st.sock.display());
    let child = Command::new("mpv")
        .args(["--no-video", "--idle=yes", "--no-terminal", &sock_arg])
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .ok();
    st.mpv = child;
    std::thread::sleep(Duration::from_millis(120));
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
    fn play_index(self: &Rc<Self>, idx: usize) {
        let (title, sub, sock, path_str) = {
            let mut st = self.state.borrow_mut();
            if st.queue.is_empty() {
                return;
            }
            st.index = idx % st.queue.len();
            ensure_mpv(&mut st);
            let t = st.queue[st.index].clone();
            st.playing = true;
            (t.title, format!("{} — {}", t.artist, t.album), st.sock.clone(), t.path.display().to_string())
        };
        send_mpv(&sock, &format!(r#"{{"command":["loadfile","{}","replace"]}}"#, json_escape(&path_str)));
        send_mpv(&sock, r#"{"command":["set_property","pause",false]}"#);
        let vol = self.volume.value();
        send_mpv(&sock, &format!(r#"{{"command":["set_property","volume",{vol:.0}]}}"#));
        self.now_title.set_text(&title);
        self.now_sub.set_text(&sub);
        self.play_btn.set_icon_name("media-playback-pause-symbolic");
        self.render();
    }

    fn toggle_play(self: &Rc<Self>) {
        let (playing, sock, empty) = {
            let mut st = self.state.borrow_mut();
            if st.queue.is_empty() {
                return;
            }
            st.playing = !st.playing;
            (st.playing, st.sock.clone(), st.mpv.is_none())
        };
        if empty {
            self.play_index(0);
            return;
        }
        send_mpv(&sock, &format!(r#"{{"command":["set_property","pause",{}]}}"#, !playing));
        self.play_btn.set_icon_name(if playing { "media-playback-pause-symbolic" } else { "media-playback-start-symbolic" });
    }

    fn step_track(self: &Rc<Self>, delta: isize) {
        let len = self.state.borrow().queue.len();
        if len == 0 {
            return;
        }
        let cur = self.state.borrow().index as isize;
        let next = (cur + delta).rem_euclid(len as isize) as usize;
        self.play_index(next);
    }

    fn side_btn(self: &Rc<Self>, label: &str, icon_name: &str, active: bool) {
        let bx = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).spacing(8).build();
        let img = gtk::Image::from_icon_name(icon_name);
        img.set_pixel_size(15);
        img.add_css_class("zm-accent");
        bx.append(&img);
        bx.append(&gtk::Label::builder().label(label).xalign(0.0).ellipsize(pango::EllipsizeMode::End).build());
        let btn = gtk::Button::builder().child(&bx).has_frame(false).css_classes(["zm-side-btn"]).build();
        if active {
            btn.add_css_class("zm-active");
        }
        let key = label.to_string();
        let a = self.clone();
        btn.connect_clicked(move |_| {
            a.state.borrow_mut().view = key.clone();
            a.build_sidebar();
            a.render();
        });
        self.sidebar.append(&btn);
    }

    fn build_sidebar(self: &Rc<Self>) {
        while let Some(c) = self.sidebar.first_child() {
            self.sidebar.remove(&c);
        }
        let view = self.state.borrow().view.clone();
        let search = gtk::SearchEntry::builder().placeholder_text("Search").margin_bottom(8).build();
        search.set_text(&self.state.borrow().query);
        let a = self.clone();
        search.connect_search_changed(move |e| {
            a.state.borrow_mut().query = e.text().to_string();
            a.render();
        });
        self.sidebar.append(&search);
        self.sidebar.append(&gtk::Label::builder().label("Zenova Music").xalign(0.0).css_classes(["zm-heading"]).build());
        self.side_btn("Listen Now", "media-playback-start-symbolic", view == "Listen Now");
        self.side_btn("Browse", "view-grid-symbolic", view == "Browse");
        self.side_btn("Radio", "audio-input-microphone-symbolic", view == "Radio");
        self.sidebar.append(&gtk::Label::builder().label("Library").xalign(0.0).css_classes(["zm-heading"]).build());
        self.side_btn("Recently Added", "document-open-recent-symbolic", view == "Recently Added");
        self.side_btn("Albums", "media-optical-symbolic", view == "Albums");
    }

    fn render(self: &Rc<Self>) {
        while let Some(c) = self.content.first_child() {
            self.content.remove(&c);
        }
        let (view, query, tracks, current_idx): (String, String, Vec<Track>, usize) = {
            let st = self.state.borrow();
            let q = st.query.to_lowercase();
            let list = st
                .tracks
                .iter()
                .filter(|t| q.is_empty() || t.title.to_lowercase().contains(&q) || t.artist.to_lowercase().contains(&q) || t.album.to_lowercase().contains(&q))
                .cloned()
                .collect();
            (st.view.clone(), st.query.clone(), list, st.index)
        };
        let _ = query;
        let head = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).build();
        head.append(&gtk::Label::builder().label(&view).xalign(0.0).hexpand(true).css_classes(["zm-title"]).build());
        head.append(&gtk::Label::builder().label("PipeWire Audio").css_classes(["zm-muted"]).valign(gtk::Align::Center).build());
        self.content.append(&head);

        if view == "Radio" {
            let msg = gtk::Label::builder()
                .label("No radio streams configured yet.\nAdd local audio files to ~/Music to play now.")
                .justify(gtk::Justification::Center)
                .margin_top(64)
                .css_classes(["zm-muted"])
                .build();
            self.content.append(&msg);
            return;
        }

        if tracks.is_empty() {
            let empty = gtk::Box::builder().orientation(gtk::Orientation::Vertical).spacing(6).halign(gtk::Align::Center).margin_top(72).build();
            empty.append(&gtk::Label::builder().label("Your Music Library is Empty").css_classes(["zm-section"]).build());
            empty.append(&gtk::Label::builder().label("Drop MP3, FLAC, OGG, WAV, or M4A files into ~/Music.").css_classes(["zm-muted"]).build());
            self.content.append(&empty);
            return;
        }

        let mut albums: Vec<(String, String, usize)> = Vec::new();
        for (i, t) in tracks.iter().enumerate() {
            if !albums.iter().any(|(a, _, _)| a == &t.album) {
                albums.push((t.album.clone(), t.artist.clone(), i));
            }
        }
        let flow = gtk::FlowBox::builder()
            .selection_mode(gtk::SelectionMode::None)
            .column_spacing(14)
            .row_spacing(14)
            .max_children_per_line(3)
            .min_children_per_line(2)
            .homogeneous(true)
            .build();
        let shades = ["zm-art-blue", "zm-art-slate", "zm-art-indigo"];
        for (k, (album, artist, first_idx)) in albums.into_iter().take(6).enumerate() {
            let card = gtk::Box::builder().orientation(gtk::Orientation::Vertical).spacing(6).css_classes(["zm-album-card"]).build();
            let art = gtk::Box::builder().css_classes(["zm-art", shades[k % shades.len()]]).height_request(140).build();
            let note = gtk::Image::builder().icon_name("audio-x-generic-symbolic").pixel_size(44).halign(gtk::Align::Center).valign(gtk::Align::Center).hexpand(true).vexpand(true).build();
            art.append(&note);
            card.append(&art);
            card.append(&gtk::Label::builder().label(&album).xalign(0.0).ellipsize(pango::EllipsizeMode::End).css_classes(["zm-card-title"]).build());
            card.append(&gtk::Label::builder().label(&artist).xalign(0.0).ellipsize(pango::EllipsizeMode::End).css_classes(["zm-muted"]).build());
            let btn = gtk::Button::builder().child(&card).has_frame(false).css_classes(["zm-art-btn"]).build();
            let a = self.clone();
            let q = tracks.clone();
            btn.connect_clicked(move |_| {
                a.state.borrow_mut().queue = q.clone();
                a.play_index(first_idx);
            });
            flow.insert(&btn, -1);
        }
        self.content.append(&flow);

        self.content.append(&gtk::Label::builder().label("Up Next").xalign(0.0).margin_top(14).css_classes(["zm-section"]).build());
        let list_box = gtk::Box::builder().orientation(gtk::Orientation::Vertical).spacing(2).build();
        for (i, t) in tracks.iter().enumerate() {
            let row = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).spacing(12).css_classes(["zm-track"]).build();
            let num = gtk::Label::builder().label((i + 1).to_string()).width_chars(3).css_classes([if i == current_idx { "zm-accent" } else { "zm-muted" }]).build();
            let title = gtk::Label::builder().label(&t.title).xalign(0.0).css_classes(["zm-card-title"]).build();
            let artist = gtk::Label::builder().label(&t.artist).xalign(0.0).hexpand(true).css_classes(["zm-muted"]).build();
            row.append(&num);
            row.append(&title);
            row.append(&artist);
            let btn = gtk::Button::builder().child(&row).has_frame(false).css_classes(["zm-track-btn"]).build();
            let a = self.clone();
            let q = tracks.clone();
            btn.connect_clicked(move |_| {
                a.state.borrow_mut().queue = q.clone();
                a.play_index(i);
            });
            list_box.append(&btn);
        }
        self.content.append(&list_box);
    }
}

const CSS: &str = r#"
window.zm-win { background: #ffffff; color: #1d1d1f; }
.zm-sidebar { background: #f2f2f5; border-right: 1px solid #e1e1e6; padding: 12px 10px; }
.zm-heading { font-size: 11px; font-weight: 700; color: #86868b; margin: 10px 8px 4px; }
.zm-side-btn { padding: 6px 10px; border-radius: 7px; font-size: 12.5px; }
.zm-side-btn.zm-active { background: #e4e4ea; font-weight: 600; }
.zm-accent { color: #d6334a; }
.zm-playerbar { background: #f8f8fa; border-bottom: 1px solid #e4e4e8; padding: 8px 18px; }
.zm-now-card { background: #ffffff; border: 1px solid #e0e0e6; border-radius: 10px; padding: 6px 14px; min-width: 300px; }
.zm-play { border-radius: 99px; background: #ececf1; min-width: 34px; min-height: 34px; }
.zm-content { padding: 18px 24px; }
.zm-title { font-size: 20px; font-weight: 750; margin-bottom: 10px; }
.zm-section { font-size: 14px; font-weight: 700; margin-bottom: 6px; }
.zm-card-title { font-size: 13px; font-weight: 650; }
.zm-muted { font-size: 12px; color: #7a7a82; }
.zm-art { border-radius: 12px; color: #ffffff; }
.zm-art-blue { background: linear-gradient(135deg, #2b5876, #4e7ca1); }
.zm-art-slate { background: linear-gradient(135deg, #3a4f63, #6d89a3); }
.zm-art-indigo { background: linear-gradient(135deg, #1b3453, #3c6e99); }
.zm-art-btn { padding: 0; }
.zm-track { padding: 8px 10px; border-bottom: 1px solid #efefef; }
.zm-track-btn { padding: 0; }

window.zm-win.zenova-dark { background: #1e1e22; color: #f0f0f3; }
.zenova-dark .zm-sidebar { background: #26262b; border-right-color: #38383f; }
.zenova-dark .zm-side-btn.zm-active { background: #363640; }
.zenova-dark .zm-playerbar { background: #242429; border-bottom-color: #38383f; }
.zenova-dark .zm-now-card { background: #2d2d34; border-color: #3f3f48; }
.zenova-dark .zm-play { background: #383842; color: #ffffff; }
.zenova-dark .zm-track { border-bottom-color: #2f2f36; }
.zenova-dark .zm-muted { color: #a0a0aa; }
"#;

fn build(application: &gtk::Application) {
    let tracks = scan_music();
    let sock = PathBuf::from(format!("/tmp/zenova-music-{}.sock", std::process::id()));

    let prev_btn = gtk::Button::builder().icon_name("media-skip-backward-symbolic").has_frame(false).build();
    let play_btn = gtk::Button::builder().icon_name("media-playback-start-symbolic").css_classes(["zm-play"]).build();
    let next_btn = gtk::Button::builder().icon_name("media-skip-forward-symbolic").has_frame(false).build();

    let now_title = gtk::Label::builder().label("Not Playing").xalign(0.0).css_classes(["zm-card-title"]).build();
    let now_sub = gtk::Label::builder().label("Select a track from ~/Music").xalign(0.0).css_classes(["zm-muted"]).build();
    let now_text = gtk::Box::builder().orientation(gtk::Orientation::Vertical).build();
    now_text.append(&now_title);
    now_text.append(&now_sub);
    let now_card = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).spacing(10).hexpand(true).halign(gtk::Align::Center).css_classes(["zm-now-card"]).build();
    now_card.append(&gtk::Image::builder().icon_name("audio-x-generic-symbolic").pixel_size(24).build());
    now_card.append(&now_text);

    let volume = gtk::Scale::with_range(gtk::Orientation::Horizontal, 0.0, 100.0, 1.0);
    volume.set_value(75.0);
    volume.set_size_request(110, -1);
    volume.set_draw_value(false);

    let playerbar = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).spacing(10).css_classes(["zm-playerbar"]).build();
    playerbar.append(&prev_btn);
    playerbar.append(&play_btn);
    playerbar.append(&next_btn);
    playerbar.append(&now_card);
    playerbar.append(&gtk::Image::from_icon_name("audio-volume-high-symbolic"));
    playerbar.append(&volume);

    let sidebar = gtk::Box::builder().orientation(gtk::Orientation::Vertical).spacing(2).css_classes(["zm-sidebar"]).width_request(210).build();
    let content = gtk::Box::builder().orientation(gtk::Orientation::Vertical).spacing(10).css_classes(["zm-content"]).build();
    let main = gtk::Box::builder().orientation(gtk::Orientation::Vertical).hexpand(true).build();
    main.append(&playerbar);
    main.append(&gtk::ScrolledWindow::builder().child(&content).vexpand(true).build());

    let split = gtk::Paned::builder().start_child(&sidebar).end_child(&main).position(210).shrink_start_child(false).build();
    let header = gtk::HeaderBar::builder().decoration_layout("close,minimize,maximize:").title_widget(&gtk::Label::new(Some("Music"))).build();
    let window = gtk::ApplicationWindow::builder()
        .application(application)
        .title("Music")
        .default_width(1020)
        .default_height(650)
        .css_classes(["zm-win"])
        .child(&split)
        .build();
    window.set_titlebar(Some(&header));

    let css = gtk::CssProvider::new();
    css.load_from_string(CSS);
    gtk::style_context_add_provider_for_display(&gdk::Display::default().unwrap(), &css, gtk::STYLE_PROVIDER_PRIORITY_APPLICATION);
    sync_theme(&window);

    let app = Rc::new(App {
        state: RefCell::new(State {
            queue: tracks.clone(),
            tracks,
            index: 0,
            view: "Listen Now".to_string(),
            query: String::new(),
            playing: false,
            mpv: None,
            sock,
        }),
        sidebar,
        content,
        now_title,
        now_sub,
        play_btn: play_btn.clone(),
        volume: volume.clone(),
        suppress_vol: Cell::new(false),
    });

    let a = app.clone();
    play_btn.connect_clicked(move |_| a.toggle_play());
    let a = app.clone();
    prev_btn.connect_clicked(move |_| a.step_track(-1));
    let a = app.clone();
    next_btn.connect_clicked(move |_| a.step_track(1));
    let a = app.clone();
    volume.connect_value_changed(move |s| {
        if a.suppress_vol.get() {
            return;
        }
        let sock = a.state.borrow().sock.clone();
        send_mpv(&sock, &format!(r#"{{"command":["set_property","volume",{:.0}]}}"#, s.value()));
    });

    let a = app.clone();
    window.connect_close_request(move |_| {
        if let Some(mut child) = a.state.borrow_mut().mpv.take() {
            let _ = child.kill();
        }
        let _ = fs::remove_file(&a.state.borrow().sock);
        glib::Propagation::Proceed
    });

    app.build_sidebar();
    app.render();
    window.present();
}

fn main() -> glib::ExitCode {
    let app = gtk::Application::builder().application_id("org.zenova.Music").build();
    app.connect_activate(build);
    app.run()
}
