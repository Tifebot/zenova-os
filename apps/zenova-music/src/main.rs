//! Zenova Music: local music player backed by mpv IPC and PipeWire.
use gtk::{gio, glib, prelude::*};
#[path = "../../zenova-ui/ui.rs"]
mod ui;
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
    progress: gtk::Scale,
    elapsed: gtk::Label,
    total: gtk::Label,
    updating_progress: Cell<bool>,
    shuffle: Cell<bool>,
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

fn mpv_property(sock: &Path, property: &str) -> Option<f64> {
    use std::io::{BufRead, BufReader};
    let mut stream = UnixStream::connect(sock).ok()?;
    stream.set_read_timeout(Some(Duration::from_millis(150))).ok()?;
    let cmd = format!(r#"{{"command":["get_property","{property}"]}}"#);
    stream.write_all(cmd.as_bytes()).ok()?;
    stream.write_all(b"\n").ok()?;
    let mut line = String::new();
    BufReader::new(stream).read_line(&mut line).ok()?;
    line.split("\"data\":").nth(1)?.split([',', '}']).next()?.trim().parse().ok()
}

fn time_label(seconds: f64) -> String {
    let n = seconds.max(0.0) as u64;
    format!("{:02}:{:02}", n / 60, n % 60)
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
        let next = if self.shuffle.get() && delta > 0 && len > 1 {
            let seed = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap_or_default().subsec_nanos() as usize;
            (cur as usize + 1 + seed % (len - 1)) % len
        } else { (cur + delta).rem_euclid(len as isize) as usize };
        self.play_index(next);
    }

    fn build_sidebar(self: &Rc<Self>) {
        while let Some(c) = self.sidebar.first_child() { self.sidebar.remove(&c); }
        let search = gtk::SearchEntry::builder().placeholder_text("Search").build();
        search.set_text(&self.state.borrow().query);
        let app = self.clone();
        search.connect_search_changed(move |e| {
            app.state.borrow_mut().query = e.text().to_string();
            app.render();
        });
        self.sidebar.append(&search);
        let view = self.state.borrow().view.clone();
        for (section, items) in [
            ("Zenova Music", [("Listen Now", "media-playback-start-symbolic"), ("Browse", "view-grid-symbolic")]),
            ("Library", [("Recently Added", "document-open-recent-symbolic"), ("Albums", "media-optical-symbolic")]),
        ] {
            self.sidebar.append(&gtk::Label::builder().label(section).xalign(0.0).margin_top(10).css_classes(["zu-muted"]).build());
            for (label, icon) in items {
                let btn = ui::nav_button(label, icon, view == label);
                let app = self.clone();
                btn.connect_clicked(move |_| {
                    app.state.borrow_mut().view = label.to_string();
                    app.build_sidebar();
                    app.render();
                });
                self.sidebar.append(&btn);
            }
        }
    }

    fn render(self: &Rc<Self>) {
        while let Some(c) = self.content.first_child() { self.content.remove(&c); }
        let (view, mut tracks) = {
            let st = self.state.borrow();
            let q = st.query.to_lowercase();
            let tracks: Vec<Track> = st.tracks.iter().filter(|t| q.is_empty() ||
                format!("{} {} {}", t.title, t.artist, t.album).to_lowercase().contains(&q)).cloned().collect();
            (st.view.clone(), tracks)
        };
        self.content.append(&ui::heading(&view));
        if view == "Recently Added" {
            tracks.sort_by_key(|t| std::cmp::Reverse(fs::metadata(&t.path).and_then(|m| m.modified()).ok()));
        }
        if tracks.is_empty() {
            self.content.append(&gtk::Label::builder().label("No music found. Add audio files to your Music folder.")
                .xalign(0.0).wrap(true).css_classes(["zu-muted"]).build());
            let rescan = gtk::Button::builder().label("Scan again").css_classes(["zu-secondary"]).halign(gtk::Align::Start).build();
            let app = self.clone();
            rescan.connect_clicked(move |_| {
                let found = scan_music();
                {
                    let mut st = app.state.borrow_mut();
                    st.queue = found.clone();
                    st.tracks = found;
                }
                app.render();
            });
            self.content.append(&rescan);
            return;
        }
        if view != "Recently Added" {
            let grid = gtk::FlowBox::builder().selection_mode(gtk::SelectionMode::None).column_spacing(14)
                .row_spacing(14).min_children_per_line(3).max_children_per_line(5).homogeneous(true).build();
            let mut seen = std::collections::HashSet::new();
            let limit = if view == "Listen Now" { 3 } else { usize::MAX };
            for t in tracks.iter().filter(|t| seen.insert(t.album.clone())).take(limit) {
                let card = gtk::Box::new(gtk::Orientation::Vertical, 4);
                let art = gtk::Image::from_icon_name("media-optical-symbolic");
                art.set_pixel_size(56);
                art.set_size_request(150, 150);
                art.add_css_class("zm-art");
                card.append(&art);
                card.append(&gtk::Label::builder().label(&t.album).xalign(0.0).ellipsize(gtk::pango::EllipsizeMode::End).max_width_chars(18).css_classes(["zm-card-title"]).build());
                card.append(&gtk::Label::builder().label(&t.artist).xalign(0.0).ellipsize(gtk::pango::EllipsizeMode::End).max_width_chars(18).css_classes(["zu-muted"]).build());
                let btn = gtk::Button::builder().child(&card).has_frame(false).build();
                let app = self.clone();
                let queue: Vec<Track> = tracks.iter().filter(|x| x.album == t.album).cloned().collect();
                btn.connect_clicked(move |_| {
                    app.state.borrow_mut().queue = queue.clone();
                    app.play_index(0);
                });
                grid.insert(&btn, -1);
            }
            self.content.append(&grid);
        }
        if view == "Albums" {
            return;
        }
        for (i, t) in tracks.iter().enumerate() {
            let row = gtk::Box::new(gtk::Orientation::Horizontal, 14);
            row.add_css_class("zm-row");
            row.append(&gtk::Label::builder().label((i + 1).to_string()).width_chars(3).css_classes(["zu-muted"]).build());
            row.append(&gtk::Label::builder().label(&t.title).css_classes(["zm-card-title"]).ellipsize(gtk::pango::EllipsizeMode::End).build());
            row.append(&gtk::Label::builder().label(&t.artist).xalign(0.0).hexpand(true).css_classes(["zu-muted"]).build());
            let btn = gtk::Button::builder().child(&row).has_frame(false).build();
            let app = self.clone();
            let queue = tracks.clone();
            btn.connect_clicked(move |_| {
                app.state.borrow_mut().queue = queue.clone();
                app.play_index(i);
            });
            self.content.append(&btn);
        }
    }
}

const CSS: &str = r#"

.zm-art { background: #e5e5ea; border-radius: 10px; color: #6e6e73; }
.zm-row { padding: 4px 0; border-bottom: 1px solid #d8d8dc; }
.zm-content { padding: 24px; }
.zm-card-title { font-size: 13px; font-weight: 600; }
.zm-play { background: #3b6fe8; color: white; border-radius: 99px; min-width: 36px; min-height: 36px; }
.zm-now-card { min-width: 220px; }
.zm-playerbar { padding: 10px 20px; }
.zm-win button { color: inherit; }
.zm-win button.zu-primary { color: white; }

"#;

fn build(application: &gtk::Application, start: Option<PathBuf>) {
    let mut tracks = scan_music();
    let play_file = start.filter(|p| p.is_file() && is_audio(p));
    if let Some(path) = &play_file {
        tracks.retain(|t| t.path != *path);
        let title = path.file_stem().map(|s| s.to_string_lossy().to_string()).unwrap_or_default();
        tracks.insert(0, Track { path: path.clone(), title, artist: "Unknown Artist".into(), album: "Local file".into() });
    }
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

    let shuffle = gtk::ToggleButton::builder().icon_name("media-playlist-shuffle-symbolic").has_frame(false).tooltip_text("Shuffle").build();
    let repeat = gtk::ToggleButton::builder().icon_name("media-playlist-repeat-symbolic").has_frame(false).tooltip_text("Repeat track").build();
    let controls = gtk::Box::new(gtk::Orientation::Horizontal, 10);
    controls.set_halign(gtk::Align::Center);
    controls.append(&shuffle);
    controls.append(&prev_btn);
    controls.append(&play_btn);
    controls.append(&next_btn);
    controls.append(&repeat);
    let progress = gtk::Scale::with_range(gtk::Orientation::Horizontal, 0.0, 1.0, 0.01);
    progress.set_draw_value(false);
    progress.set_hexpand(true);
    let elapsed = gtk::Label::builder().label("00:00").css_classes(["zu-kicker"]).build();
    let total = gtk::Label::builder().label("00:00").css_classes(["zu-kicker"]).build();
    let timeline = gtk::Box::new(gtk::Orientation::Horizontal, 8);
    timeline.append(&elapsed);
    timeline.append(&progress);
    timeline.append(&total);
    let transport = gtk::Box::new(gtk::Orientation::Vertical, 3);
    transport.set_hexpand(true);
    transport.append(&controls);
    transport.append(&timeline);
    let playerbar = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).spacing(16).css_classes(["zm-playerbar", "zu-player"]).build();
    playerbar.append(&now_card);
    playerbar.append(&transport);
    playerbar.append(&gtk::Image::from_icon_name("audio-volume-high-symbolic"));
    playerbar.append(&volume);

    let sidebar = gtk::Box::builder().orientation(gtk::Orientation::Vertical).spacing(2).css_classes(["zm-sidebar"]).width_request(180).build();
    let content = gtk::Box::builder().orientation(gtk::Orientation::Vertical).spacing(10).css_classes(["zm-content"]).build();
    let main = gtk::Box::builder().orientation(gtk::Orientation::Vertical).hexpand(true).build();
    main.append(&gtk::ScrolledWindow::builder().child(&content).vexpand(true).build());
    playerbar.add_css_class("zu-player");

    let split = gtk::Paned::builder().start_child(&sidebar).end_child(&main).position(240).shrink_start_child(false).build();
        let window = gtk::ApplicationWindow::builder()
        .application(application)
        .title("Music")
        .default_width(1020)
        .default_height(650)
        .css_classes(["zm-win"])
        .child(&split)
        .build();
    // Window buttons live in the sidebar; the player sits above the library, as in the design.
    let side = gtk::Box::new(gtk::Orientation::Vertical, 6);
    side.add_css_class("zu-sidebar");
    side.append(&ui::merged_titlebar(&window));
    split.set_start_child(None::<&gtk::Widget>);
    side.append(&sidebar);
    split.set_start_child(Some(&side));
    split.set_position(210);
    main.prepend(&playerbar);

    ui::install_css(&window, CSS);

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
        progress: progress.clone(), elapsed, total,
        updating_progress: Cell::new(false), shuffle: Cell::new(false),
    });

    let a = app.clone();
    shuffle.connect_toggled(move |b| a.shuffle.set(b.is_active()));
    let a = app.clone();
    repeat.connect_toggled(move |b| {
        let sock = a.state.borrow().sock.clone();
        send_mpv(&sock, &format!(r#"{{"command":["set_property","loop-file","{}"]}}"#, if b.is_active() { "inf" } else { "no" }));
    });
    let a = app.clone();
    progress.connect_value_changed(move |scale| {
        if !a.updating_progress.get() {
            let sock = a.state.borrow().sock.clone();
            send_mpv(&sock, &format!(r#"{{"command":["seek",{},"absolute"]}}"#, scale.value()));
        }
    });
    let a = app.clone();
    glib::timeout_add_seconds_local(1, move || {
        let (playing, sock) = { let st = a.state.borrow(); (st.playing, st.sock.clone()) };
        if playing {
            if let Some(duration) = mpv_property(&sock, "duration") {
                let pos = mpv_property(&sock, "time-pos").unwrap_or(0.0);
                a.updating_progress.set(true);
                a.progress.set_range(0.0, duration.max(1.0));
                a.progress.set_value(pos);
                a.updating_progress.set(false);
                a.elapsed.set_text(&time_label(pos));
                a.total.set_text(&time_label(duration));
            }
        }
        glib::ControlFlow::Continue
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
    if play_file.is_some() { app.play_index(0); }
}

fn main() -> glib::ExitCode {
    let app = gtk::Application::builder().application_id("org.zenova.Music")
        .flags(gio::ApplicationFlags::HANDLES_OPEN).build();
    app.connect_activate(|a| build(a, None));
    app.connect_open(|a, files, _| build(a, files.first().and_then(|f| f.path())));
    app.run()
}
