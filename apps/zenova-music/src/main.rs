//! Zenova Music: local music player backed by mpv IPC and PipeWire.
use gtk::{glib, prelude::*};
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
        self.sidebar.append(&ui::identity("Zenova Music", "music-logo"));
        let view = self.state.borrow().view.clone();
        for (label, icon) in [
            ("Home", "go-home-symbolic"), ("Explore", "compass-symbolic"),
            ("Rooms", "audio-input-microphone-symbolic"), ("Search", "system-search-symbolic"),
            ("Library", "library-music-symbolic"), ("Now Playing", "media-playback-start-symbolic"),
            ("Profile", "avatar-default-symbolic"), ("Settings", "emblem-system-symbolic"),
        ] {
            let btn = ui::nav_button(label, icon, view == label);
            let app = self.clone();
            btn.connect_clicked(move |_| {
                let mut st = app.state.borrow_mut();
                st.view = label.to_string();
                st.query.clear();
                drop(st);
                app.build_sidebar();
                app.render();
            });
            self.sidebar.append(&btn);
        }
        self.sidebar.append(&gtk::Box::new(gtk::Orientation::Vertical, 0));
    }

    fn render(self: &Rc<Self>) {
        while let Some(c) = self.content.first_child() { self.content.remove(&c); }
        let (view, query, tracks, current) = {
            let st = self.state.borrow();
            let q = st.query.to_lowercase();
            let tracks = st.tracks.iter().filter(|t| q.is_empty() ||
                format!("{} {} {}", t.title, t.artist, t.album).to_lowercase().contains(&q))
                .cloned().collect::<Vec<_>>();
            (st.view.clone(), st.query.clone(), tracks, st.queue.get(st.index).cloned())
        };
        if view == "Search" {
            self.content.append(&ui::heading("Search"));
            let search = gtk::SearchEntry::builder().placeholder_text("Search tracks, artists and albums").build();
            search.set_text(&query);
            let app = self.clone();
            search.connect_activate(move |e| {
                app.state.borrow_mut().query = e.text().to_string();
                app.render();
            });
            self.content.append(&search);
        } else if view == "Profile" {
            self.content.append(&ui::heading("Profile"));
            let card = gtk::Box::new(gtk::Orientation::Horizontal, 16);
            card.add_css_class("zu-card");
            card.append(&ui::picture("avatar", 56));
            card.append(&gtk::Label::new(Some(&format!("{} · Local listener", glib::real_name().to_string_lossy()))));
            self.content.append(&card);
            return;
        } else if view == "Settings" {
            self.content.append(&ui::heading("Music Settings"));
            let card = gtk::Box::new(gtk::Orientation::Vertical, 10);
            card.add_css_class("zu-card");
            card.append(&gtk::Label::builder().label("Playback volume").xalign(0.0).build());
            let scale = gtk::Scale::with_range(gtk::Orientation::Horizontal, 0.0, 100.0, 1.0);
            scale.set_value(self.volume.value());
            let volume = self.volume.clone();
            scale.connect_value_changed(move |s| volume.set_value(s.value()));
            card.append(&scale);
            card.append(&gtk::Label::builder().label("Library folder: ~/Music").xalign(0.0).build());
            self.content.append(&card);
            return;
        } else if view == "Rooms" {
            self.content.append(&ui::heading("Listening Rooms"));
            let card = gtk::Label::builder().label("Listening rooms require a connected room service. Local playback is available in Library.").wrap(true).xalign(0.0).build();
            card.add_css_class("zu-card");
            self.content.append(&card);
            return;
        } else if view == "Now Playing" {
            let layout = gtk::Box::new(gtk::Orientation::Horizontal, 24);
            let card = gtk::Box::new(gtk::Orientation::Vertical, 12);
            card.add_css_class("zu-hero");
            let art = ui::picture("midnight", 260);
            art.set_halign(gtk::Align::Center);
            card.append(&art);
            let title = current.as_ref().map(|t| t.title.as_str()).unwrap_or("Not Playing");
            let artist = current.as_ref().map(|t| t.artist.as_str()).unwrap_or("Choose a track in Library");
            card.append(&gtk::Label::builder().label(title).xalign(0.0).css_classes(["zu-heading"]).build());
            card.append(&gtk::Label::builder().label(artist).xalign(0.0).css_classes(["zu-muted"]).build());
            layout.append(&card);
            let side = gtk::Box::new(gtk::Orientation::Vertical, 12);
            side.set_hexpand(true);
            side.append(&ui::heading("Lyrics & Up Next"));
            let lyrics = current.as_ref().and_then(|t| fs::read_to_string(t.path.with_extension("lrc")).ok());
            let lyric_card = gtk::Box::new(gtk::Orientation::Vertical, 10);
            lyric_card.add_css_class("zu-card");
            if let Some(text) = lyrics {
                let label = gtk::Label::builder().label(text).xalign(0.0).wrap(true).selectable(true).build();
                lyric_card.append(&label);
            } else {
                lyric_card.append(&gtk::Label::builder().label("No local lyrics file found.").xalign(0.0).css_classes(["zu-muted"]).build());
            }
            side.append(&lyric_card);
            side.append(&ui::heading("Up Next"));
            let queue = self.state.borrow().queue.clone();
            for (i, t) in queue.iter().enumerate() {
                let btn = gtk::Button::builder().label(format!("{} · {}", t.title, t.artist)).has_frame(false).build();
                let app = self.clone();
                btn.connect_clicked(move |_| app.play_index(i));
                side.append(&btn);
            }
            layout.append(&side);
            self.content.append(&layout);
            return;
        } else if view == "Home" || view == "Explore" {
            let hero = gtk::Box::new(gtk::Orientation::Horizontal, 24);
            hero.add_css_class("zu-hero");
            let copy = gtk::Box::new(gtk::Orientation::Vertical, 12);
            copy.set_hexpand(true);
            copy.set_valign(gtk::Align::Center);
            copy.append(&gtk::Label::builder().label("SPATIAL AUDIO  •  ZENOVA MUSIC").xalign(0.0).css_classes(["zu-kicker"]).build());
            copy.append(&gtk::Label::builder().label(if view == "Home" { "Midnight Echoes" } else { "Explore Music" }).xalign(0.0).css_classes(["zu-display"]).build());
            copy.append(&gtk::Label::builder().label("Discover your local music library and pick up where you left off.").xalign(0.0).wrap(true).css_classes(["zu-muted"]).build());
            let play = gtk::Button::builder().label(if tracks.is_empty() { "Scan Library" } else { "Play Music" }).css_classes(["zu-primary"]).halign(gtk::Align::Start).build();
            let app = self.clone();
            play.connect_clicked(move |_| {
                if app.state.borrow().tracks.is_empty() {
                    let tracks = scan_music();
                    let mut st = app.state.borrow_mut();
                    st.queue = tracks.clone(); st.tracks = tracks;
                    drop(st);
                    app.render();
                } else {
                    let queue = app.state.borrow().tracks.clone();
                    app.state.borrow_mut().queue = queue;
                    app.play_index(0);
                }
            });
            copy.append(&play);
            hero.append(&copy);
            hero.append(&ui::picture("midnight", 220));
            self.content.append(&hero);
            self.content.append(&ui::heading(if view == "Home" { "Jump Back In" } else { "Albums" }));
            let grid = gtk::Grid::builder().column_spacing(16).row_spacing(16).column_homogeneous(true).build();
            let art = [("Midnight Echoes", "Kaelen Vance", "midnight"), ("Velvet Horizon", "Soren Lindqvist", "velvet"),
                       ("Kinetic Pulse", "Nadia Rostova", "kinetic"), ("Solstice Drift", "Astrid Halvorsen", "solstice")];
            for (i, (title, artist, image)) in art.iter().enumerate() {
                let card = gtk::Box::new(gtk::Orientation::Vertical, 5);
                card.add_css_class("zu-card");
                card.append(&ui::picture(image, 140));
                card.append(&gtk::Label::builder().label(*title).xalign(0.0).css_classes(["zm-card-title"]).build());
                card.append(&gtk::Label::builder().label(*artist).xalign(0.0).css_classes(["zu-muted"]).build());
                let btn = gtk::Button::builder().child(&card).has_frame(false).build();
                let app = self.clone();
                let title = title.to_string();
                btn.connect_clicked(move |_| {
                    let mut st = app.state.borrow_mut();
                    st.view = "Search".into(); st.query = title.clone();
                    drop(st); app.build_sidebar(); app.render();
                });
                grid.attach(&btn, i as i32, 0, 1, 1);
            }
            self.content.append(&grid);
            if view == "Home" {
                self.content.append(&ui::heading("Live Listening Rooms"));
                let room = gtk::Button::builder().label("Listening Rooms  →").css_classes(["zu-secondary"]).halign(gtk::Align::Start).build();
                let app = self.clone();
                room.connect_clicked(move |_| {
                    app.state.borrow_mut().view = "Rooms".into();
                    app.build_sidebar(); app.render();
                });
                self.content.append(&room);
            }
        } else {
            self.content.append(&ui::heading("Library"));
        }
        if tracks.is_empty() {
            if view == "Library" || view == "Search" {
                let msg = if query.is_empty() { "No local tracks yet. Add audio files to ~/Music." } else { "No matching local tracks." };
                self.content.append(&gtk::Label::builder().label(msg).xalign(0.0).wrap(true).css_classes(["zu-muted"]).build());
            }
            return;
        }
        self.content.append(&ui::heading("Local Tracks"));
        for (i, t) in tracks.iter().enumerate() {
            let row = gtk::Box::new(gtk::Orientation::Horizontal, 12);
            row.add_css_class("zu-card");
            row.append(&gtk::Label::new(Some(&t.title)));
            row.append(&gtk::Label::builder().label(&t.artist).hexpand(true).xalign(1.0).css_classes(["zu-muted"]).build());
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

.zm-sidebar { background: #101319; }
.zm-content { padding: 24px; }
.zm-card-title { font-size: 15px; font-weight: 600; }
.zm-play { background: #3b6fe8; color: white; border-radius: 99px; min-width: 36px; min-height: 36px; }
.zm-now-card { min-width: 220px; }
.zm-playerbar { padding: 10px 20px; }
.zm-win button { color: inherit; }
.zm-win button.zu-primary { color: white; }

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

    let sidebar = gtk::Box::builder().orientation(gtk::Orientation::Vertical).spacing(2).css_classes(["zm-sidebar"]).width_request(240).build();
    let content = gtk::Box::builder().orientation(gtk::Orientation::Vertical).spacing(10).css_classes(["zm-content"]).build();
    let main = gtk::Box::builder().orientation(gtk::Orientation::Vertical).hexpand(true).build();
    main.append(&gtk::ScrolledWindow::builder().child(&content).vexpand(true).build());
    playerbar.add_css_class("zu-player");

    let split = gtk::Paned::builder().start_child(&sidebar).end_child(&main).position(240).shrink_start_child(false).build();
    let root = gtk::Box::new(gtk::Orientation::Vertical, 0);
    root.append(&split);
    root.append(&playerbar);
    let header = ui::header("MUSIC");
    let window = gtk::ApplicationWindow::builder()
        .application(application)
        .title("Music")
        .default_width(1020)
        .default_height(650)
        .css_classes(["zm-win"])
        .child(&root)
        .build();
    window.set_titlebar(Some(&header));

    sidebar.add_css_class("zu-sidebar");
    ui::install_css(&window, CSS);

    let app = Rc::new(App {
        state: RefCell::new(State {
            queue: tracks.clone(),
            tracks,
            index: 0,
            view: "Home".to_string(),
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
}

fn main() -> glib::ExitCode {
    let app = gtk::Application::builder().application_id("org.zenova.Music").build();
    app.connect_activate(build);
    app.run()
}
