//! Zenova Code: dark IDE with Explorer, tabs, syntax highlighting, terminal panel, and git status.
use gtk::{gdk, gio, glib, pango, prelude::*};
#[path = "../../zenova-ui/ui.rs"]
mod ui;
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
    view: String,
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
    sidebar: gtk::Box,
}

fn find_matches(dir: &Path, query: &str, out: &mut Vec<PathBuf>, depth: usize) {
    if depth > 5 || out.len() >= 100 { return; }
    let Ok(entries) = fs::read_dir(dir) else { return };
    for entry in entries.flatten() {
        let path = entry.path();
        let name = entry.file_name().to_string_lossy().to_string();
        if name.starts_with('.') || name == "target" || name == "node_modules" { continue; }
        if entry.file_type().is_ok_and(|t| t.is_dir()) { find_matches(&path, query, out, depth + 1); }
        else if path.is_file() {
            let small = entry.metadata().is_ok_and(|m| m.len() <= 262144);
            if name.to_lowercase().contains(query) || (small && fs::read_to_string(&path).is_ok_and(|s| s.to_lowercase().contains(query))) {
                out.push(path);
            }
        }
        if out.len() >= 100 { break; }
    }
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
    fn build_sidebar(self: &Rc<Self>) {
        while let Some(c) = self.sidebar.first_child() { self.sidebar.remove(&c); }
        let view = self.state.borrow().view.clone();
        let row = gtk::Box::new(gtk::Orientation::Horizontal, 2);
        for (label, icon) in [
            ("Explorer", "folder-symbolic"), ("Search", "system-search-symbolic"),
            ("Source Control", "system-software-install-symbolic"), ("Run & Debug", "applications-development-symbolic"),
            ("Terminal", "utilities-terminal-symbolic"), ("Extensions", "application-x-addon-symbolic"),
        ] {
            let btn = gtk::ToggleButton::builder().icon_name(icon).active(view == label).has_frame(false)
                .tooltip_text(label).css_classes(["zc-tool"]).build();
            let app = self.clone();
            btn.connect_clicked(move |_| {
                app.state.borrow_mut().view = label.into();
                app.build_sidebar();
                app.render_tool_view();
            });
            row.append(&btn);
        }
        self.sidebar.append(&row);
    }

    fn render_tool_view(self: &Rc<Self>) {
        while let Some(c) = self.tree_box.first_child() { self.tree_box.remove(&c); }
        let view = self.state.borrow().view.clone();
        let root = self.state.borrow().root.clone();
        match view.as_str() {
            "Explorer" => self.refresh_tree(),
            "Search" => {
                self.tree_box.append(&ui::heading("Search"));
                let entry = gtk::SearchEntry::builder().placeholder_text("Search project files").build();
                let app = self.clone();
                entry.connect_activate(move |e| {
                    let query = e.text().to_lowercase();
                    if query.is_empty() { return; }
                    let root = app.state.borrow().root.clone();
                    let mut files = Vec::new();
                    find_matches(&root, &query, &mut files, 0);
                    while let Some(c) = app.tree_box.first_child() { app.tree_box.remove(&c); }
                    app.tree_box.append(&ui::heading("Search results"));
                    if files.is_empty() { app.tree_box.append(&gtk::Label::new(Some("No matches"))); }
                    for path in files {
                        let btn = gtk::Button::builder().label(path.strip_prefix(&root).unwrap_or(&path).display().to_string()).has_frame(false).build();
                        let a = app.clone();
                        btn.connect_clicked(move |_| a.open_file(path.clone()));
                        app.tree_box.append(&btn);
                    }
                });
                self.tree_box.append(&entry);
                entry.grab_focus();
            }
            "Source Control" => {
                self.tree_box.append(&ui::heading("Source Control"));
                self.tree_box.append(&gtk::Label::builder().label(format!("Branch  ·  {}", git_branch(&root))).xalign(0.0).css_classes(["zu-muted"]).build());
                let out = Command::new("git").arg("-C").arg(&root).args(["status", "--short"]).output();
                let status = out.ok().filter(|o| o.status.success()).map(|o| String::from_utf8_lossy(&o.stdout).to_string()).unwrap_or_else(|| "No Git repository".into());
                self.tree_box.append(&gtk::Label::builder().label(if status.is_empty() { "Working tree clean" } else { &status }).xalign(0.0).selectable(true).wrap(true).build());
            }
            "Run & Debug" => {
                self.tree_box.append(&ui::heading("Run & Debug"));
                let btn = gtk::Button::builder().label("Run project").css_classes(["zu-primary"]).build();
                let app = self.clone();
                btn.connect_clicked(move |_| {
                    let root = app.state.borrow().root.clone();
                    app.panel_box.set_visible(true);
                    app.run_shell(if root.join("Cargo.toml").exists() { "cargo run" } else { "ls -la" }.into());
                });
                self.tree_box.append(&btn);
                self.tree_box.append(&gtk::Label::builder().label("Cargo projects run with cargo run. Use Terminal for other commands.").wrap(true).css_classes(["zu-muted"]).build());
            }
            "Terminal" => {
                self.panel_box.set_visible(true);
                self.tree_box.append(&ui::heading("Terminal"));
                self.tree_box.append(&gtk::Label::builder().label(root.display().to_string()).wrap(true).xalign(0.0).css_classes(["zu-muted"]).build());
                self.term_entry.grab_focus();
            }
            "Extensions" => {
                self.tree_box.append(&ui::heading("Extensions"));
                for tool in ["rust-analyzer", "python3", "node", "git", "cargo"] {
                    let status = if has_tool(tool) { "Available" } else { "Not installed" };
                    self.tree_box.append(&gtk::Label::builder().label(format!("{tool}  ·  {status}")).xalign(0.0).css_classes(["zu-muted"]).build());
                }
            }
            _ => {}
        }
    }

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

.zc-topbar, .zc-tabs, .zc-status, .zc-panel-head { background: #1e2128; color: #c1c6d4; padding: 8px 14px; border-bottom: 1px solid #474c58; }
.zc-run { background: #3b6fe8; color: white; border-radius: 99px; padding: 5px 16px; }
.zc-pill, .zc-tab { color: #b3c5ff; border-radius: 8px; padding: 5px 12px; font-family: monospace; }
.zc-tab-active { background: #101319; border: 1px solid #474c58; }
.zc-tree-btn { color: #d5d9e5; padding: 5px 8px; border-radius: 8px; }
.zc-tree-btn:hover { background: #292d35; }
.zc-blue { color: #b3c5ff; }
.zc-muted { color: #c1c6d4; }
.zc-editor, .zc-editor text, .zc-gutter, .zc-term, .zc-term text, .zc-term-entry { background: #101319; color: #e2e4ed; font-family: monospace; font-size: 13px; padding: 12px; }
.zc-panel { background: #1e2128; border-top: 1px solid #474c58; }

.zc-tree-btn { background: transparent; background-image: none; border: none; box-shadow: none; padding: 2px 6px; min-height: 22px; }
.zc-tree-btn:hover { background: #34343a; }
.zc-explorer { background: #242427; border-right: 1px solid #38383d; padding: 8px 6px; }
.zc-tool { min-width: 28px; min-height: 28px; padding: 0; }
"#;

fn build(application: &gtk::Application, start: Option<PathBuf>) {
    let initial_file = start.as_ref().filter(|p| p.is_file()).cloned();
    let start = start.map(|p| if p.is_file() { p.parent().unwrap_or(&p).to_path_buf() } else { p });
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
    let sidebar = gtk::Box::new(gtk::Orientation::Vertical, 4);
    sidebar.add_css_class("zu-sidebar");
    sidebar.set_size_request(220, -1);
    let tools = gtk::Box::new(gtk::Orientation::Vertical, 6);
    tools.add_css_class("zc-explorer");
    tools.append(&sidebar);
    tools.append(&gtk::ScrolledWindow::builder().child(&tree_box).vexpand(true).build());
    tools.append(&lsp_label);
    let workspace = gtk::Box::new(gtk::Orientation::Horizontal, 0);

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

    workspace.append(&center);
    let split = gtk::Paned::builder().start_child(&tools).end_child(&workspace).position(230).shrink_start_child(false).vexpand(true).build();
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

    let window = gtk::ApplicationWindow::builder()
        .application(application)
        .title("Zenova Code")
        .default_width(1080)
        .default_height(680)
        .css_classes(["zc-win"])
        .child(&root_box)
        .build();
    topbar.prepend(&ui::merged_titlebar(&window));

    window.add_css_class("zu-always-dark");

    ui::install_css(&window, CSS);

    let app = Rc::new(App {
        window,
        state: RefCell::new(State {
            root,
            open_tabs: Vec::new(),
            active_tab: None,
            dirty: false,
            suppress: false,
            panel_tab: "Terminal".to_string(),
            view: "Explorer".into(),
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
        sidebar,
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

    app.build_sidebar();
    app.render_tool_view();
    let _ = &app.lsp_label;
    let _ = &app.state.borrow().panel_tab;
    app.window.present();
    if let Some(path) = initial_file { app.open_file(path); }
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
