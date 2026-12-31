//! Zenova Notes: 3-pane notes app with folders, search, and interactive checklists.
use gtk::{gdk, gio, glib, pango, prelude::*};
use std::{
    cell::RefCell,
    fs,
    path::PathBuf,
    rc::Rc,
    time::{SystemTime, UNIX_EPOCH},
};

#[derive(Clone)]
struct Note {
    id: String,
    folder: String,
    title: String,
    body: String,
    updated: u64,
}

struct State {
    notes: Vec<Note>,
    folders: Vec<String>,
    selected_folder: String,
    selected_id: Option<String>,
    query: String,
    suppress: bool,
}

struct App {
    state: RefCell<State>,
    folder_list: gtk::ListBox,
    note_list: gtk::ListBox,
    title_entry: gtk::Entry,
    date_label: gtk::Label,
    editor: gtk::TextView,
    checks_box: gtk::Box,
}

fn store_dir() -> PathBuf {
    glib::user_data_dir().join("zenova").join("notes")
}

fn now_secs() -> u64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0)
}

fn format_date(ts: u64) -> String {
    glib::DateTime::from_unix_local(ts as i64)
        .and_then(|dt| dt.format("%B %-d, %Y at %-I:%M %p"))
        .map(|s| s.to_string())
        .unwrap_or_default()
}

fn short_time(ts: u64) -> String {
    glib::DateTime::from_unix_local(ts as i64)
        .and_then(|dt| dt.format("%b %-d"))
        .map(|s| s.to_string())
        .unwrap_or_default()
}

fn sanitize_folder(name: &str) -> String {
    let cleaned: String = name
        .chars()
        .filter(|c| c.is_alphanumeric() || *c == ' ' || *c == '-' || *c == '_')
        .collect();
    let trimmed = cleaned.trim();
    if trimmed.is_empty() { "Notes".to_string() } else { trimmed.to_string() }
}

fn load_notes() -> (Vec<String>, Vec<Note>) {
    let dir = store_dir();
    let _ = fs::create_dir_all(&dir);
    let mut folders = vec!["Personal".to_string(), "Work".to_string()];
    let mut notes = Vec::new();
    if let Ok(entries) = fs::read_dir(&dir) {
        for entry in entries.flatten() {
            let path = entry.path();
            if path.extension().and_then(|e| e.to_str()) != Some("znode") {
                continue;
            }
            let Ok(raw) = fs::read_to_string(&path) else { continue };
            let mut lines = raw.splitn(4, '\n');
            let folder = lines.next().unwrap_or("Personal").to_string();
            let updated = lines.next().and_then(|s| s.parse::<u64>().ok()).unwrap_or(0);
            let title = lines.next().unwrap_or("Untitled").to_string();
            let body = lines.next().unwrap_or("").to_string();
            let id = path.file_stem().map(|s| s.to_string_lossy().to_string()).unwrap_or_default();
            if !folders.contains(&folder) {
                folders.push(folder.clone());
            }
            notes.push(Note { id, folder, title, body, updated });
        }
    }
    notes.sort_by(|a, b| b.updated.cmp(&a.updated));
    (folders, notes)
}

fn save_note(note: &Note) {
    let dir = store_dir();
    let _ = fs::create_dir_all(&dir);
    let path = dir.join(format!("{}.znode", note.id));
    let content = format!("{}\n{}\n{}\n{}", note.folder, note.updated, note.title.replace('\n', " "), note.body);
    let _ = fs::write(path, content);
}

fn delete_note_file(id: &str) {
    let path = store_dir().join(format!("{id}.znode"));
    let _ = fs::remove_file(path);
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
    fn clear_listbox(lb: &gtk::ListBox) {
        while let Some(child) = lb.first_child() {
            lb.remove(&child);
        }
    }

    fn refresh_folders(&self) {
        Self::clear_listbox(&self.folder_list);
        let st = self.state.borrow();
        let all_row = Self::folder_row("All Notes", st.notes.len(), st.selected_folder == "All Notes");
        self.folder_list.append(&all_row);
        for folder in &st.folders {
            let count = st.notes.iter().filter(|n| &n.folder == folder).count();
            let row = Self::folder_row(folder, count, &st.selected_folder == folder);
            self.folder_list.append(&row);
        }
    }

    fn folder_row(name: &str, count: usize, active: bool) -> gtk::ListBoxRow {
        let bx = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).spacing(8).css_classes(["zn-folder-row"]).build();
        if active {
            bx.add_css_class("zn-active");
        }
        let icon = gtk::Image::from_icon_name("folder-symbolic");
        icon.set_pixel_size(14);
        icon.add_css_class("zn-amber");
        bx.append(&icon);
        bx.append(&gtk::Label::builder().label(name).xalign(0.0).hexpand(true).ellipsize(pango::EllipsizeMode::End).build());
        bx.append(&gtk::Label::builder().label(count.to_string()).css_classes(["zn-count"]).build());
        let row = gtk::ListBoxRow::builder().child(&bx).build();
        row.set_widget_name(name);
        row
    }

    fn refresh_notes(&self) {
        Self::clear_listbox(&self.note_list);
        let st = self.state.borrow();
        let q = st.query.to_lowercase();
        let mut shown = 0usize;
        for note in &st.notes {
            if st.selected_folder != "All Notes" && note.folder != st.selected_folder {
                continue;
            }
            if !q.is_empty() && !note.title.to_lowercase().contains(&q) && !note.body.to_lowercase().contains(&q) {
                continue;
            }
            shown += 1;
            let card = gtk::Box::builder().orientation(gtk::Orientation::Vertical).spacing(2).css_classes(["zn-note-card"]).build();
            if st.selected_id.as_deref() == Some(note.id.as_str()) {
                card.add_css_class("zn-selected");
            }
            let title_text = if note.title.trim().is_empty() { "Untitled Note" } else { note.title.as_str() };
            card.append(&gtk::Label::builder().label(title_text).xalign(0.0).ellipsize(pango::EllipsizeMode::End).css_classes(["zn-note-title"]).build());
            let snippet_line = note
                .body
                .lines()
                .find(|l| !l.trim().is_empty())
                .unwrap_or("No additional text")
                .trim_start_matches("[ ] ")
                .trim_start_matches("[x] ");
            let preview = format!("{} · {}", short_time(note.updated), snippet_line);
            card.append(&gtk::Label::builder().label(&preview).xalign(0.0).ellipsize(pango::EllipsizeMode::End).css_classes(["zn-note-sub"]).build());
            let row = gtk::ListBoxRow::builder().child(&card).build();
            row.set_widget_name(&note.id);
            self.note_list.append(&row);
        }
        if shown == 0 {
            let empty = gtk::Label::builder()
                .label("No notes yet\nClick + to create one")
                .justify(gtk::Justification::Center)
                .margin_top(28)
                .css_classes(["zn-note-sub"])
                .build();
            let row = gtk::ListBoxRow::builder().child(&empty).selectable(false).activatable(false).build();
            self.note_list.append(&row);
        }
    }

    fn load_selected_into_editor(self: &Rc<Self>) {
        let note = {
            let st = self.state.borrow();
            st.selected_id
                .as_deref()
                .and_then(|id| st.notes.iter().find(|n| n.id == id).cloned())
        };
        self.state.borrow_mut().suppress = true;
        if let Some(n) = note {
            self.title_entry.set_text(&n.title);
            self.title_entry.set_sensitive(true);
            self.editor.set_sensitive(true);
            self.date_label.set_text(&format_date(n.updated));
            self.editor.buffer().set_text(&n.body);
            self.state.borrow_mut().suppress = false;
            self.rebuild_checks(&n.body);
        } else {
            self.title_entry.set_text("");
            self.title_entry.set_sensitive(false);
            self.editor.set_sensitive(false);
            self.date_label.set_text("");
            self.editor.buffer().set_text("");
            self.state.borrow_mut().suppress = false;
            self.rebuild_checks("");
        }
    }

    fn rebuild_checks(self: &Rc<Self>, body: &str) {
        while let Some(child) = self.checks_box.first_child() {
            self.checks_box.remove(&child);
        }
        for (idx, line) in body.lines().enumerate() {
            let (checked, text) = if let Some(rest) = line.strip_prefix("[x] ") {
                (true, rest)
            } else if let Some(rest) = line.strip_prefix("[X] ") {
                (true, rest)
            } else if let Some(rest) = line.strip_prefix("[ ] ") {
                (false, rest)
            } else {
                continue;
            };
            let cb = gtk::CheckButton::builder().active(checked).css_classes(["zn-check"]).build();
            let lbl = gtk::Label::builder().xalign(0.0).wrap(true).build();
            if checked {
                lbl.set_markup(&format!("<s>{}</s>", glib::markup_escape_text(text)));
                lbl.add_css_class("zn-checked-text");
            } else {
                lbl.set_text(text);
            }
            cb.set_child(Some(&lbl));
            let app = self.clone();
            cb.connect_toggled(move |b| {
                let mut st = app.state.borrow_mut();
                let Some(id) = st.selected_id.clone() else { return };
                let Some(note) = st.notes.iter_mut().find(|n| n.id == id) else { return };
                let mut lines: Vec<String> = note.body.lines().map(|l| l.to_string()).collect();
                if let Some(target) = lines.get_mut(idx) {
                    let body_part = target
                        .strip_prefix("[x] ")
                        .or_else(|| target.strip_prefix("[X] "))
                        .or_else(|| target.strip_prefix("[ ] "))
                        .unwrap_or(target.as_str())
                        .to_string();
                    *target = if b.is_active() { format!("[x] {body_part}") } else { format!("[ ] {body_part}") };
                }
                note.body = lines.join("\n");
                note.updated = now_secs();
                let updated = note.clone();
                save_note(&updated);
                st.suppress = true;
                drop(st);
                app.editor.buffer().set_text(&updated.body);
                app.date_label.set_text(&format_date(updated.updated));
                app.state.borrow_mut().suppress = false;
                app.rebuild_checks(&updated.body);
                app.refresh_notes();
            });
            self.checks_box.append(&cb);
        }
    }

    fn persist_current(self: &Rc<Self>) {
        if self.state.borrow().suppress {
            return;
        }
        let buf = self.editor.buffer();
        let body = buf.text(&buf.start_iter(), &buf.end_iter(), true).to_string();
        let title = self.title_entry.text().to_string();
        let updated = {
            let mut st = self.state.borrow_mut();
            let Some(id) = st.selected_id.clone() else { return };
            let Some(note) = st.notes.iter_mut().find(|n| n.id == id) else { return };
            note.title = title;
            note.body = body.clone();
            note.updated = now_secs();
            let clone = note.clone();
            save_note(&clone);
            clone
        };
        self.date_label.set_text(&format_date(updated.updated));
        self.rebuild_checks(&body);
        self.refresh_notes();
    }

    fn new_note(self: &Rc<Self>) {
        let ts = now_secs();
        let id = format!("note-{ts}-{}", self.state.borrow().notes.len() + 1);
        let folder = {
            let st = self.state.borrow();
            if st.selected_folder == "All Notes" {
                st.folders.first().cloned().unwrap_or_else(|| "Personal".to_string())
            } else {
                st.selected_folder.clone()
            }
        };
        let note = Note { id: id.clone(), folder, title: "New Note".to_string(), body: String::new(), updated: ts };
        save_note(&note);
        {
            let mut st = self.state.borrow_mut();
            st.notes.insert(0, note);
            st.selected_id = Some(id);
        }
        self.refresh_folders();
        self.refresh_notes();
        self.load_selected_into_editor();
        self.title_entry.grab_focus();
    }

    fn delete_selected(self: &Rc<Self>) {
        let removed = {
            let mut st = self.state.borrow_mut();
            let Some(id) = st.selected_id.take() else { return };
            st.notes.retain(|n| n.id != id);
            delete_note_file(&id);
            st.selected_id = st.notes.first().map(|n| n.id.clone());
            true
        };
        if removed {
            self.refresh_folders();
            self.refresh_notes();
            self.load_selected_into_editor();
        }
    }

    fn add_checklist_line(self: &Rc<Self>) {
        let buf = self.editor.buffer();
        let text = buf.text(&buf.start_iter(), &buf.end_iter(), true).to_string();
        let next = if text.is_empty() || text.ends_with('\n') {
            format!("{text}[ ] New item")
        } else {
            format!("{text}\n[ ] New item")
        };
        buf.set_text(&next);
        self.persist_current();
    }

    fn add_folder_prompt(self: &Rc<Self>, parent: &gtk::ApplicationWindow) {
        let entry = gtk::Entry::builder().placeholder_text("Folder name").margin_top(14).margin_bottom(14).margin_start(14).margin_end(14).build();
        let dialog = gtk::Window::builder().title("New Folder").modal(true).resizable(false).transient_for(parent).child(&entry).build();
        let (app, win) = (self.clone(), dialog.clone());
        entry.connect_activate(move |e| {
            let name = sanitize_folder(&e.text());
            {
                let mut st = app.state.borrow_mut();
                if !st.folders.contains(&name) {
                    st.folders.push(name.clone());
                }
                st.selected_folder = name;
            }
            app.refresh_folders();
            app.refresh_notes();
            win.close();
        });
        dialog.present();
    }
}

const CSS: &str = r#"
window.zn-win { background: #ffffff; color: #1d1d1f; }
.zn-folders { background: #f2f2f5; border-right: 1px solid #e1e1e6; padding: 10px 8px; }
.zn-heading { font-size: 11px; font-weight: 700; color: #86868b; padding: 4px 10px; }
.zn-folder-row { padding: 6px 10px; border-radius: 7px; font-size: 12.5px; }
.zn-folder-row.zn-active { background: #e3e3e9; font-weight: 600; }
.zn-amber { color: #c47622; }
.zn-count { font-size: 11.5px; color: #7e7e86; }
.zn-list-pane { background: #f8f8fa; border-right: 1px solid #e4e4e8; }
.zn-list-top { padding: 8px; border-bottom: 1px solid #eaecef; }
.zn-note-card { padding: 10px 12px; border-radius: 8px; margin: 2px 6px; }
.zn-note-card.zn-selected { background: #dbeafe; }
.zn-note-title { font-size: 13px; font-weight: 700; }
.zn-note-sub { font-size: 11.5px; color: #6e6e76; }
.zn-editor-top { background: #ffffff; border-bottom: 1px solid #ececf0; padding: 6px 14px; }
.zn-date { font-size: 11.5px; color: #7c7c84; }
.zn-title-entry { font-size: 20px; font-weight: 700; background: transparent; border: none; box-shadow: none; padding: 12px 24px 4px; }
.zn-body { background: #ffffff; font-size: 13.5px; padding: 8px 24px; }
.zn-checks { padding: 0 24px 12px; }
.zn-checked-text { opacity: 0.6; }
list { background: transparent; }
row { background: transparent; padding: 1px 0; }

window.zn-win.zenova-dark { background: #1e1e22; color: #f0f0f3; }
.zenova-dark .zn-folders { background: #25252a; border-right-color: #38383f; }
.zenova-dark .zn-folder-row.zn-active { background: #383842; }
.zenova-dark .zn-list-pane { background: #212126; border-right-color: #38383f; }
.zenova-dark .zn-list-top, .zenova-dark .zn-editor-top { background: #242429; border-color: #38383f; }
.zenova-dark .zn-note-card.zn-selected { background: #1d3c68; }
.zenova-dark .zn-note-sub, .zenova-dark .zn-date { color: #a0a0aa; }
.zenova-dark .zn-body { background: #1e1e22; color: #f0f0f3; }
"#;

fn build(application: &gtk::Application) {
    let (folders, notes) = load_notes();
    let selected_id = notes.first().map(|n| n.id.clone());

    let folder_list = gtk::ListBox::builder().selection_mode(gtk::SelectionMode::Single).build();
    let note_list = gtk::ListBox::builder().selection_mode(gtk::SelectionMode::Single).build();

    let heading = gtk::Label::builder().label("Folders").xalign(0.0).css_classes(["zn-heading"]).build();
    let new_folder_btn = gtk::Button::builder().icon_name("folder-new-symbolic").has_frame(false).tooltip_text("New Folder").build();
    let folder_head = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).build();
    folder_head.append(&heading);
    folder_head.append(&gtk::Box::builder().hexpand(true).build());
    folder_head.append(&new_folder_btn);

    let folders_box = gtk::Box::builder().orientation(gtk::Orientation::Vertical).spacing(4).css_classes(["zn-folders"]).width_request(185).build();
    folders_box.append(&folder_head);
    folders_box.append(&gtk::ScrolledWindow::builder().child(&folder_list).vexpand(true).build());

    let search = gtk::SearchEntry::builder().placeholder_text("Search").hexpand(true).build();
    let new_btn = gtk::Button::builder().icon_name("document-new-symbolic").has_frame(false).tooltip_text("New Note").build();
    let list_top = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).spacing(6).css_classes(["zn-list-top"]).build();
    list_top.append(&search);
    list_top.append(&new_btn);
    let list_pane = gtk::Box::builder().orientation(gtk::Orientation::Vertical).css_classes(["zn-list-pane"]).width_request(240).build();
    list_pane.append(&list_top);
    list_pane.append(&gtk::ScrolledWindow::builder().child(&note_list).vexpand(true).build());

    let check_btn = gtk::Button::builder().icon_name("checkbox-checked-symbolic").has_frame(false).tooltip_text("Add checklist item").build();
    let bold_btn = gtk::Button::builder().label("B").has_frame(false).tooltip_text("Insert bold marker").build();
    let heading_btn = gtk::Button::builder().label("T").has_frame(false).tooltip_text("Insert heading").build();
    let del_btn = gtk::Button::builder().icon_name("user-trash-symbolic").has_frame(false).tooltip_text("Delete note").build();
    let date_label = gtk::Label::builder().css_classes(["zn-date"]).xalign(1.0).hexpand(true).build();
    let editor_top = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).spacing(4).css_classes(["zn-editor-top"]).build();
    editor_top.append(&check_btn);
    editor_top.append(&heading_btn);
    editor_top.append(&bold_btn);
    editor_top.append(&del_btn);
    editor_top.append(&date_label);

    let title_entry = gtk::Entry::builder().placeholder_text("Title").css_classes(["zn-title-entry"]).build();
    let editor = gtk::TextView::builder().wrap_mode(gtk::WrapMode::WordChar).vexpand(true).css_classes(["zn-body"]).build();
    let checks_box = gtk::Box::builder().orientation(gtk::Orientation::Vertical).spacing(4).css_classes(["zn-checks"]).build();

    let editor_pane = gtk::Box::builder().orientation(gtk::Orientation::Vertical).hexpand(true).build();
    editor_pane.append(&editor_top);
    editor_pane.append(&title_entry);
    editor_pane.append(&checks_box);
    editor_pane.append(&gtk::ScrolledWindow::builder().child(&editor).vexpand(true).build());

    let split2 = gtk::Paned::builder().start_child(&list_pane).end_child(&editor_pane).position(240).shrink_start_child(false).build();
    let split1 = gtk::Paned::builder().start_child(&folders_box).end_child(&split2).position(185).shrink_start_child(false).build();

    let header = gtk::HeaderBar::builder()
        .decoration_layout("close,minimize,maximize:")
        .title_widget(&gtk::Label::new(Some("Notes")))
        .build();
    let window = gtk::ApplicationWindow::builder()
        .application(application)
        .title("Notes")
        .default_width(1020)
        .default_height(640)
        .css_classes(["zn-win"])
        .child(&split1)
        .build();
    window.set_titlebar(Some(&header));

    let css = gtk::CssProvider::new();
    css.load_from_string(CSS);
    gtk::style_context_add_provider_for_display(&gdk::Display::default().unwrap(), &css, gtk::STYLE_PROVIDER_PRIORITY_APPLICATION);
    sync_theme(&window);

    let app = Rc::new(App {
        state: RefCell::new(State {
            notes,
            folders,
            selected_folder: "All Notes".to_string(),
            selected_id,
            query: String::new(),
            suppress: false,
        }),
        folder_list: folder_list.clone(),
        note_list: note_list.clone(),
        title_entry: title_entry.clone(),
        date_label,
        editor: editor.clone(),
        checks_box,
    });

    let a = app.clone();
    folder_list.connect_row_activated(move |_, row| {
        a.state.borrow_mut().selected_folder = row.widget_name().to_string();
        a.refresh_folders();
        a.refresh_notes();
    });
    let a = app.clone();
    note_list.connect_row_activated(move |_, row| {
        let id = row.widget_name().to_string();
        if !id.is_empty() {
            a.state.borrow_mut().selected_id = Some(id);
            a.refresh_notes();
            a.load_selected_into_editor();
        }
    });
    let a = app.clone();
    search.connect_search_changed(move |e| {
        a.state.borrow_mut().query = e.text().to_string();
        a.refresh_notes();
    });
    let a = app.clone();
    new_btn.connect_clicked(move |_| a.new_note());
    let a = app.clone();
    del_btn.connect_clicked(move |_| a.delete_selected());
    let a = app.clone();
    check_btn.connect_clicked(move |_| a.add_checklist_line());
    let (a, ed) = (app.clone(), editor.clone());
    bold_btn.connect_clicked(move |_| {
        ed.buffer().insert_at_cursor("**bold**");
        a.persist_current();
    });
    let (a, ed) = (app.clone(), editor.clone());
    heading_btn.connect_clicked(move |_| {
        ed.buffer().insert_at_cursor("\n# ");
        a.persist_current();
    });
    let (a, w) = (app.clone(), window.clone());
    new_folder_btn.connect_clicked(move |_| a.add_folder_prompt(&w));

    let a = app.clone();
    title_entry.connect_changed(move |_| a.persist_current());
    let a = app.clone();
    editor.buffer().connect_changed(move |_| a.persist_current());

    app.refresh_folders();
    app.refresh_notes();
    app.load_selected_into_editor();
    window.present();
}

fn main() -> glib::ExitCode {
    let app = gtk::Application::builder().application_id("org.zenova.Notes").build();
    app.connect_activate(build);
    app.run()
}
