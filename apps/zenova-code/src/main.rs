//! Zenova Code: dark IDE with Explorer, tabs, syntax highlighting, terminal panel, and git status.
use gtk::{gdk, gio, glib, pango, prelude::*};
use std::{
    cell::RefCell,
    fs,
    path::{Path, PathBuf},
    process::Command,
    rc::Rc,
};

struct State {
    root: PathBuf,
    open_tabs: Vec<PathBuf>,
    active_tab: Option<PathBuf>,
    dirty: bool,
    suppress: bool,
    panel_tab: String,
}

struct App {
    window: gtk::ApplicationWindow,
    state: RefCell<State>,
    tree_box: gtk::Box,
    tabs_bar: gtk::Box,
    breadcrumb: gtk::Label,
    branch_label: gtk::Label,
    status_left: gtk::Label,
    status_pos: gtk::Label,
    status_lang: gtk::Label,
    gutter: gtk::Label,
    editor: gtk::TextView,
    term_out: gtk::TextView,
    term_entry: gtk::Entry,
    panel_box: gtk::Box,
    lsp_label: gtk::Label,
}

fn lang_for(path: &Path) -> &'static str {
    match path.extension().and_then(|e| e.to_str()).unwrap_or("") {
        "rs" => "Rust",
        "py" => "Python",
        "js" | "mjs" => "JavaScript",
        "ts" => "TypeScript",
        "sh" => "Shell",
        "toml" => "TOML",
        "json" => "JSON",
        "css" => "CSS",
        "md" => "Markdown",
        "html" => "HTML",
        _ => "Plain Text",
    }
}

fn git_branch(root: &Path) -> String {
    Command::new("git")
        .args(["-C", &root.display().to_string(), "rev-parse", "--abbrev-ref", "HEAD"])
        .output()
        .ok()
        .filter(|o| o.status.success())
        .map(|o| String::from_utf8_lossy(&o.stdout).trim().to_string())
        .filter(|s| !s.is_empty())
        .unwrap_or_else(|| "no git".to_string())
}

fn has_tool(name: &str) -> bool {
    Command::new("which")
        .arg(name)
        .output()
        .map(|o| o.status.success())
        .unwrap_or(false)
}

fn apply_highlight(buf: &gtk::TextBuffer) {
    let table = buf.tag_table();
    let ensure_tag = |name: &str, color: &str| -> gtk::TextTag {
        if let Some(t) = table.lookup(name) {
            t
        } else {
            let t = gtk::TextTag::builder().name(name).foreground(color).build();
            table.add(&t);
            t
        }
    };
    let kw = ensure_tag("kw", "#6cb6ff");
    let str_t = ensure_tag("str", "#96d0ff");
    let cmt = ensure_tag("cmt", "#768390");
    let num = ensure_tag("num", "#f69d50");

    let start = buf.start_iter();
    let end = buf.end_iter();
    buf.remove_all_tags(&start, &end);
    let text = buf.text(&start, &end, true).to_string();
    let keywords = [
        "fn", "pub", "struct", "impl", "let", "mut", "use", "mod", "if", "else", "match", "for",
        "while", "return", "def", "class", "import", "from", "const", "export", "function",
        "async", "await", "true", "false", "None", "Some", "Ok", "Err", "self", "Self",
    ];
    for (line_idx, line) in text.lines().enumerate() {
        let li = line_idx as i32;
        if let Some(pos) = line.find("//").or_else(|| line.find('#')) {
            if let (Some(a), Some(b)) = (buf.iter_at_line_offset(li, pos as i32), buf.iter_at_line_offset(li, line.chars().count() as i32)) {
                buf.apply_tag(&cmt, &a, &b);
            }
            continue;
        }
        let mut in_str = false;
        let mut str_start = 0i32;
        let mut word = String::new();
        let mut word_start = 0i32;
        for (ci, ch) in line.chars().enumerate() {
            let cidx = ci as i32;
            if ch == '"' {
                if in_str {
                    if let (Some(a), Some(b)) = (buf.iter_at_line_offset(li, str_start), buf.iter_at_line_offset(li, cidx + 1)) {
                        buf.apply_tag(&str_t, &a, &b);
                    }
                    in_str = false;
                } else {
                    in_str = true;
                    str_start = cidx;
                }
                word.clear();
                continue;
            }
            if in_str {
                continue;
            }
            if ch.is_alphanumeric() || ch == '_' {
                if word.is_empty() {
                    word_start = cidx;
                }
                word.push(ch);
            } else {
                if !word.is_empty() {
                    if keywords.contains(&word.as_str()) {
                        if let (Some(a), Some(b)) = (buf.iter_at_line_offset(li, word_start), buf.iter_at_line_offset(li, cidx)) {
                            buf.apply_tag(&kw, &a, &b);
                        }
                    } else if word.chars().all(|c| c.is_ascii_digit() || c == '.') {
                        if let (Some(a), Some(b)) = (buf.iter_at_line_offset(li, word_start), buf.iter_at_line_offset(li, cidx)) {
                            buf.apply_tag(&num, &a, &b);
                        }
                    }
                    word.clear();
                }
            }
        }
        if !word.is_empty() && keywords.contains(&word.as_str()) {
            let end_col = line.chars().count() as i32;
            if let (Some(a), Some(b)) = (buf.iter_at_line_offset(li, word_start), buf.iter_at_line_offset(li, end_col)) {
                buf.apply_tag(&kw, &a, &b);
            }
        }
    }
}

impl App {
    fn populate_dir(self: &Rc<Self>, dir: &Path, depth: usize) {
        if depth > 2 {
            return;
        }
        let Ok(rd) = fs::read_dir(dir) else { return };
        let mut entries: Vec<PathBuf> = rd.flatten().map(|e| e.path()).collect();
        entries.sort_by(|a, b| (!a.is_dir(), a.file_name()).cmp(&(!b.is_dir(), b.file_name())));
        for path in entries.into_iter().take(120) {
            let name = path.file_name().map(|s| s.to_string_lossy().to_string()).unwrap_or_default();
            if name.starts_with('.') || name == "target" || name == "node_modules" {
                continue;
            }
            let row = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).spacing(6).margin_start((depth * 14 + 6) as i32).build();
            let icon = if path.is_dir() { "folder-symbolic" } else { "text-x-generic-symbolic" };
            let img = gtk::Image::from_icon_name(icon);
            img.set_pixel_size(13);
            img.add_css_class(if path.is_dir() { "zc-blue" } else { "zc-muted" });
            row.append(&img);
            row.append(&gtk::Label::builder().label(&name).xalign(0.0).ellipsize(pango::EllipsizeMode::End).build());
            let btn = gtk::Button::builder().child(&row).has_frame(false).css_classes(["zc-tree-btn"]).build();
            if path.is_file() {
                let a = self.clone();
                let p = path.clone();
                btn.connect_clicked(move |_| a.open_file(p.clone()));
            }
            self.tree_box.append(&btn);
            if path.is_dir() {
                self.populate_dir(&path, depth + 1);
            }
        }
    }

    fn refresh_tree(self: &Rc<Self>) {
        while let Some(c) = self.tree_box.first_child() {
            self.tree_box.remove(&c);
        }
        let root = self.state.borrow().root.clone();
        let folder_name = root.file_name().map(|s| s.to_string_lossy().to_string()).unwrap_or_else(|| root.display().to_string());
        let head = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).css_classes(["zc-expl-head"]).build();
        head.append(&gtk::Label::builder().label("EXPLORER").xalign(0.0).hexpand(true).build());
        head.append(&gtk::Label::builder().label(&folder_name).css_classes(["zc-blue"]).build());
        self.tree_box.append(&head);
        self.populate_dir(&root, 0);
        let br = git_branch(&root);
        self.branch_label.set_text(&br);
        self.status_left.set_text(&format!("  {br}"));
    }

    fn refresh_tabs(self: &Rc<Self>) {
        while let Some(c) = self.tabs_bar.first_child() {
            self.tabs_bar.remove(&c);
        }
        let (tabs, active) = {
            let st = self.state.borrow();
            (st.open_tabs.clone(), st.active_tab.clone())
        };
        for path in tabs {
            let name = path.file_name().map(|s| s.to_string_lossy().to_string()).unwrap_or_default();
            let btn = gtk::Button::builder().label(&name).has_frame(false).css_classes(["zc-tab"]).build();
            if active.as_ref() == Some(&path) {
                btn.add_css_class("zc-tab-active");
            }
            let a = self.clone();
            let p = path.clone();
            btn.connect_clicked(move |_| a.open_file(p.clone()));
            self.tabs_bar.append(&btn);
        }
    }

    fn update_gutter(&self) {
        let buf = self.editor.buffer();
        let lines = buf.line_count().max(1);
        let text: String = (1..=lines).map(|n| format!("{n}\n")).collect();
        self.gutter.set_text(text.trim_end());
    }

    fn open_file(self: &Rc<Self>, path: PathBuf) {
        let Ok(content) = fs::read_to_string(&path) else { return };
        let (rel, lang) = {
            let mut st = self.state.borrow_mut();
            if !st.open_tabs.contains(&path) {
                st.open_tabs.push(path.clone());
            }
            st.active_tab = Some(path.clone());
            st.dirty = false;
            st.suppress = true;
            let rel = path.strip_prefix(&st.root).unwrap_or(&path).display().to_string();
            (rel, lang_for(&path))
        };
        let buf = self.editor.buffer();
        buf.set_text(&content);
        apply_highlight(&buf);
        self.state.borrow_mut().suppress = false;
        self.breadcrumb.set_text(&rel);
        self.status_lang.set_text(lang);
        self.update_gutter();
        self.refresh_tabs();
    }

    fn save_active(&self) {
        let path = self.state.borrow().active_tab.clone();
        if let Some(p) = path {
            let buf = self.editor.buffer();
            let text = buf.text(&buf.start_iter(), &buf.end_iter(), true).to_string();
            if fs::write(&p, text).is_ok() {
                self.state.borrow_mut().dirty = false;
                self.append_term(&format!("Saved {}\n", p.display()));
            }
        }
    }

    fn append_term(&self, text: &str) {
        let buf = self.term_out.buffer();
        let mut end = buf.end_iter();
        buf.insert(&mut end, text);
    }

    fn run_shell(self: &Rc<Self>, cmd: String) {
        let root = self.state.borrow().root.clone();
        self.append_term(&format!("$ {cmd}\n"));
        let a = self.clone();
        glib::spawn_future_local(async move {
            let res = gio::spawn_blocking(move || {
                Command::new("sh").arg("-c").arg(&cmd).current_dir(root).output()
            })
            .await;
            if let Ok(Ok(out)) = res {
                let s = format!("{}{}", String::from_utf8_lossy(&out.stdout), String::from_utf8_lossy(&out.stderr));
                if !s.is_empty() {
                    a.append_term(&s);
                    if !s.ends_with('\n') {
                        a.append_term("\n");
                    }
                }
            }
        });
    }
}

const CSS: &str = r#"
window.zc-win { background: #141518; color: #d8dee9; }
.zc-topbar { background: #222328; border-bottom: 1px solid #30323a; padding: 6px 12px; }
.zc-run { background: #30323a; color: #f0f2f5; border-radius: 7px; padding: 4px 12px; font-weight: 600; border: none; }
.zc-pill { background: #1b1c20; border: 1px solid #343740; border-radius: 7px; padding: 4px 14px; font-size: 12px; color: #c4cad4; }
.zc-sidebar { background: #1f2024; border-right: 1px solid #2e3037; padding: 8px 4px; }
.zc-expl-head { font-size: 11px; font-weight: 700; color: #8c92a0; padding: 4px 8px 8px; }
.zc-tree-btn { padding: 3px 6px; border-radius: 5px; font-size: 12.5px; color: #d0d5df; }
.zc-tree-btn:hover { background: #2b2d34; }
.zc-blue { color: #6cb6ff; }
.zc-muted { color: #868c9a; }
.zc-tabs { background: #1e1f23; border-bottom: 1px solid #2c2e35; }
.zc-tab { padding: 7px 14px; font-size: 12px; color: #8f96a3; border-right: 1px solid #282a30; border-radius: 0; }
.zc-tab-active { background: #141518; color: #f0f2f5; border-bottom: 2px solid #6cb6ff; }
.zc-gutter { background: #141518; color: #545b68; font-family: monospace; font-size: 12.5px; padding: 12px 10px; }
.zc-editor { background: #141518; color: #e2e6ee; font-family: monospace; font-size: 12.5px; padding: 12px; }
.zc-panel { background: #1a1b1f; border-top: 1px solid #2e3037; }
.zc-panel-head { padding: 4px 12px; border-bottom: 1px solid #282a30; font-size: 12px; }
.zc-term { background: #141518; color: #c7d1dc; font-family: monospace; font-size: 11.5px; padding: 8px 12px; }
.zc-term-entry { background: #18191d; color: #e8ecf2; font-family: monospace; font-size: 12px; border: none; padding: 6px 12px; }
.zc-status { background: #202227; border-top: 1px solid #2e3037; padding: 3px 12px; font-size: 11px; color: #9aa2b0; }
.zc-lsp { padding: 6px 10px; border-top: 1px solid #2e3037; font-size: 11px; color: #6cb6ff; }
"#;

fn build(application: &gtk::Application, start: Option<PathBuf>) {
    let root = start.unwrap_or_else(|| {
        let p = glib::home_dir().join("Projects");
        if p.is_dir() { p } else { glib::home_dir() }
    });

    let run_btn = gtk::Button::builder().label("▶ Run").css_classes(["zc-run"]).build();
    let open_btn = gtk::Button::builder().icon_name("folder-open-symbolic").has_frame(false).tooltip_text("Open Folder").build();
    let breadcrumb = gtk::Label::builder().label("Zenova Code").css_classes(["zc-pill"]).hexpand(true).halign(gtk::Align::Center).build();
    let branch_label = gtk::Label::builder().label("main").css_classes(["zc-pill"]).build();
    let toggle_panel = gtk::Button::builder().icon_name("utilities-terminal-symbolic").has_frame(false).tooltip_text("Toggle Panel").build();
    let topbar = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).spacing(8).css_classes(["zc-topbar"]).build();
    topbar.append(&run_btn);
    topbar.append(&open_btn);
    topbar.append(&breadcrumb);
    topbar.append(&branch_label);
    topbar.append(&toggle_panel);

    let tree_box = gtk::Box::builder().orientation(gtk::Orientation::Vertical).spacing(1).build();
    let lsp_text = if has_tool("rust-analyzer") { "● rust-analyzer: ready" } else { "● editor: ready" };
    let lsp_label = gtk::Label::builder().label(lsp_text).xalign(0.0).css_classes(["zc-lsp"]).build();
    let sidebar = gtk::Box::builder().orientation(gtk::Orientation::Vertical).css_classes(["zc-sidebar"]).width_request(210).build();
    sidebar.append(&gtk::ScrolledWindow::builder().child(&tree_box).vexpand(true).build());
    sidebar.append(&lsp_label);

    let tabs_bar = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).css_classes(["zc-tabs"]).build();
    let gutter = gtk::Label::builder().label("1").xalign(1.0).yalign(0.0).css_classes(["zc-gutter"]).build();
    let editor = gtk::TextView::builder().monospace(true).hexpand(true).vexpand(true).css_classes(["zc-editor"]).build();
    let edit_row = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).build();
    edit_row.append(&gutter);
    edit_row.append(&editor);

    let term_out = gtk::TextView::builder().editable(false).monospace(true).vexpand(true).css_classes(["zc-term"]).build();
    let term_entry = gtk::Entry::builder().placeholder_text("Run command in workspace…").css_classes(["zc-term-entry"]).build();
    let panel_head = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).spacing(12).css_classes(["zc-panel-head"]).build();
    panel_head.append(&gtk::Label::builder().label("Terminal").css_classes(["zc-blue"]).build());
    panel_head.append(&gtk::Label::builder().label("Output").css_classes(["zc-muted"]).build());
    let panel_box = gtk::Box::builder().orientation(gtk::Orientation::Vertical).css_classes(["zc-panel"]).height_request(155).build();
    panel_box.append(&panel_head);
    panel_box.append(&gtk::ScrolledWindow::builder().child(&term_out).vexpand(true).build());
    panel_box.append(&term_entry);

    let center = gtk::Box::builder().orientation(gtk::Orientation::Vertical).hexpand(true).build();
    center.append(&tabs_bar);
    center.append(&gtk::ScrolledWindow::builder().child(&edit_row).vexpand(true).build());
    center.append(&panel_box);

    let split = gtk::Paned::builder().start_child(&sidebar).end_child(&center).position(210).shrink_start_child(false).vexpand(true).build();
    let status_left = gtk::Label::builder().label("  no git").xalign(0.0).hexpand(true).build();
    let status_pos = gtk::Label::builder().label("Ln 1, Col 1").build();
    let status_lang = gtk::Label::builder().label("Plain Text").css_classes(["zc-blue"]).build();
    let status = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).spacing(14).css_classes(["zc-status"]).build();
    status.append(&status_left);
    status.append(&status_pos);
    status.append(&gtk::Label::builder().label("UTF-8").build());
    status.append(&status_lang);

    let root_box = gtk::Box::builder().orientation(gtk::Orientation::Vertical).build();
    root_box.append(&topbar);
    root_box.append(&split);
    root_box.append(&status);

    let header = gtk::HeaderBar::builder().decoration_layout("close,minimize,maximize:").title_widget(&gtk::Label::new(Some("Zenova Code"))).build();
    let window = gtk::ApplicationWindow::builder()
        .application(application)
        .title("Zenova Code")
        .default_width(1080)
        .default_height(680)
        .css_classes(["zc-win"])
        .child(&root_box)
        .build();
    window.set_titlebar(Some(&header));

    let css = gtk::CssProvider::new();
    css.load_from_string(CSS);
    gtk::style_context_add_provider_for_display(&gdk::Display::default().unwrap(), &css, gtk::STYLE_PROVIDER_PRIORITY_APPLICATION);

    let app = Rc::new(App {
        window,
        state: RefCell::new(State {
            root,
            open_tabs: Vec::new(),
            active_tab: None,
            dirty: false,
            suppress: false,
            panel_tab: "Terminal".to_string(),
        }),
        tree_box,
        tabs_bar,
        breadcrumb,
        branch_label,
        status_left,
        status_pos,
        status_lang,
        gutter,
        editor: editor.clone(),
        term_out,
        term_entry: term_entry.clone(),
        panel_box: panel_box.clone(),
        lsp_label,
    });

    let a = app.clone();
    editor.buffer().connect_changed(move |b| {
        if a.state.borrow().suppress {
            return;
        }
        a.state.borrow_mut().dirty = true;
        apply_highlight(b);
        a.update_gutter();
    });
    let a = app.clone();
    editor.buffer().connect_notify_local(Some("cursor-position"), move |b, _| {
        let iter = b.iter_at_offset(b.cursor_position());
        a.status_pos.set_text(&format!("Ln {}, Col {}", iter.line() + 1, iter.line_offset() + 1));
    });
    let a = app.clone();
    term_entry.connect_activate(move |e| {
        let cmd = e.text().trim().to_string();
        if !cmd.is_empty() {
            e.set_text("");
            a.run_shell(cmd);
        }
    });
    let a = app.clone();
    run_btn.connect_clicked(move |_| {
        let root = a.state.borrow().root.clone();
        let cmd = if root.join("Cargo.toml").exists() {
            "cargo build"
        } else {
            "ls -la"
        };
        a.run_shell(cmd.to_string());
    });
    let pb = panel_box;
    toggle_panel.connect_clicked(move |_| pb.set_visible(!pb.is_visible()));

    let a = app.clone();
    open_btn.connect_clicked(move |_| {
        let dialog = gtk::FileDialog::builder().title("Open Project Folder").build();
        let app2 = a.clone();
        dialog.select_folder(Some(&a.window), gio::Cancellable::NONE, move |res| {
            if let Ok(file) = res {
                if let Some(path) = file.path() {
                    app2.state.borrow_mut().root = path;
                    app2.refresh_tree();
                }
            }
        });
    });

    let keys = gtk::EventControllerKey::new();
    let a = app.clone();
    keys.connect_key_pressed(move |_, key, _, state| {
        if state.contains(gdk::ModifierType::CONTROL_MASK) && key == gdk::Key::s {
            a.save_active();
            return glib::Propagation::Stop;
        }
        glib::Propagation::Proceed
    });
    app.window.add_controller(keys);

    app.refresh_tree();
    let _ = &app.lsp_label;
    let _ = &app.state.borrow().panel_tab;
    app.window.present();
}

fn main() -> glib::ExitCode {
    let app = gtk::Application::builder()
        .application_id("org.zenova.Code")
        .flags(gio::ApplicationFlags::HANDLES_OPEN)
        .build();
    app.connect_activate(|a| build(a, None));
    app.connect_open(|a, files, _| build(a, files.first().and_then(|f| f.path())));
    app.run()
}
