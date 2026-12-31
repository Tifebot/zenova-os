//! Zenova Files: a small Finder-style file manager. Drives, USB sticks and phones come from GIO/gvfs.
use gtk::{gdk, gio, glib, pango, prelude::*};
use std::{cell::{Cell, RefCell}, rc::Rc, sync::{atomic::{AtomicU64, Ordering}, Arc}};

fn tree_size(file: &gio::File) -> u64 {
    let (none, links) = (gio::Cancellable::NONE, gio::FileQueryInfoFlags::NOFOLLOW_SYMLINKS);
    let Ok(info) = file.query_info("standard::type,standard::size", links, none) else { return 0 };
    if info.file_type() != gio::FileType::Directory {
        return info.size().max(0) as u64;
    }
    let Ok(children) = file.enumerate_children("standard::name", links, none) else { return 0 };
    children.flatten().map(|c| tree_size(&file.child(c.name()))).sum()
}

const ATTRS: &str = "standard::*";

struct App {
    window: gtk::ApplicationWindow,
    dir: gtk::DirectoryList,
    filter: gtk::CustomFilter,
    selection: gtk::MultiSelection,
    places: gtk::Box,
    search: gtk::SearchEntry,
    path: gtk::Label,
    volumes: gio::VolumeMonitor,
    hidden: Cell<bool>,
    list: Cell<bool>,
    progress: gtk::ProgressBar,
    jobs: Cell<u32>,
    back: RefCell<Vec<gio::File>>,
    forward: RefCell<Vec<gio::File>>,
    clipboard: RefCell<(Vec<gio::File>, bool)>,
}

fn file_of(info: &gio::FileInfo) -> Option<gio::File> {
    info.attribute_object("standard::file").and_downcast::<gio::File>()
}

/// Never overwrite: "a.txt" becomes "a 2.txt" when taken.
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

impl App {
    fn error(&self, message: &str) {
        gtk::AlertDialog::builder().message(message).build().show(Some(&self.window));
    }

    fn here(&self) -> gio::File {
        self.dir.file().unwrap_or_else(|| gio::File::for_path(glib::home_dir()))
    }

    fn show(&self, folder: &gio::File) {
        self.search.set_text("");
        self.dir.set_file(Some(folder));
        let text = folder.path().map(|p| p.display().to_string()).unwrap_or_else(|| folder.uri().into());
        self.path.set_text(&text);
    }

    fn go(&self, folder: &gio::File) {
        self.back.borrow_mut().push(self.here());
        self.forward.borrow_mut().clear();
        self.show(folder);
    }

    fn step(&self, backwards: bool) {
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

    fn open(&self, info: &gio::FileInfo) {
        let Some(file) = file_of(info) else { return };
        if info.file_type() == gio::FileType::Directory {
            self.go(&file);
        } else if let Err(e) = gio::AppInfo::launch_default_for_uri(&file.uri(), gio::AppLaunchContext::NONE) {
            self.error(e.message());
        }
    }

    fn paste(self: &Rc<Self>) {
        let (files, cut) = self.clipboard.borrow().clone();
        self.transfer(files, self.here(), cut);
        if cut {
            self.clipboard.borrow_mut().0.clear();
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
            // Runs off the UI thread; the bar shows bytes copied and stays until the work is done.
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
                    bar.set_fraction(done.load(Ordering::Relaxed) as f64 / all as f64);
                }
                glib::ControlFlow::Continue
            });
            glib::spawn_future_local(async move {
                let job = gio::spawn_blocking(move || {
                    let (from, to) = (gio::File::for_uri(&from_uri), gio::File::for_uri(&to_uri));
                    let none = gio::Cancellable::NONE;
                    // A rename is instant; across drives, moving a folder needs a copy we don't delete for you.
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
            });
        }
    }

    /// Name prompt used by New Folder and Rename.
    fn ask(self: &Rc<Self>, title: &str, initial: &str, done: impl Fn(&App, &str) + 'static) {
        let entry = gtk::Entry::builder().text(initial).margin_top(16).margin_bottom(16)
            .margin_start(16).margin_end(16).width_chars(28).build();
        let dialog = gtk::Window::builder().title(title).modal(true).resizable(false)
            .transient_for(&self.window).child(&entry).build();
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
        let window = gtk::Window::builder().title(info.display_name()).transient_for(&self.window)
            .default_width(640).default_height(480).child(&child).build();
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

    fn place(self: &Rc<Self>, name: &str, icon: &gio::Icon, action: impl Fn(&Rc<App>) + 'static) -> gtk::Box {
        let inner = gtk::Box::new(gtk::Orientation::Horizontal, 8);
        inner.append(&gtk::Image::from_gicon(icon));
        inner.append(&gtk::Label::builder().label(name).ellipsize(pango::EllipsizeMode::End).build());
        let button = gtk::Button::builder().child(&inner).has_frame(false).hexpand(true).build();
        let app = self.clone();
        button.connect_clicked(move |_| action(&app));
        let row = gtk::Box::new(gtk::Orientation::Horizontal, 0);
        row.append(&button);
        self.places.append(&row);
        row
    }

    fn heading(&self, text: &str) {
        let label = gtk::Label::builder().label(text).xalign(0.0).css_classes(["heading"]).build();
        self.places.append(&label);
    }

    fn sidebar(self: &Rc<Self>) {
        while let Some(child) = self.places.first_child() {
            self.places.remove(&child);
        }
        self.heading("Favorites");
        self.place("Recents", gio::ThemedIcon::new("document-open-recent-symbolic").upcast_ref(),
            |a| a.go(&gio::File::for_uri("recent:///")));
        use glib::UserDirectory as D;
        let home = glib::home_dir();
        let folders = [("Home", "user-home", Some(home)),
            ("Desktop", "user-desktop", glib::user_special_dir(D::Desktop)),
            ("Documents", "folder-documents", glib::user_special_dir(D::Documents)),
            ("Downloads", "folder-download", glib::user_special_dir(D::Downloads)),
            ("Pictures", "folder-pictures", glib::user_special_dir(D::Pictures)),
            ("Music", "folder-music", glib::user_special_dir(D::Music)),
            ("Videos", "folder-videos", glib::user_special_dir(D::Videos)),
            ("Projects", "folder", Some(glib::home_dir().join("Projects")).filter(|p| p.is_dir()))];
        for (name, icon, path) in folders {
            if let Some(path) = path {
                let icon = gio::ThemedIcon::new(&format!("{icon}-symbolic"));
                self.place(name, icon.upcast_ref(), move |a| a.go(&gio::File::for_path(&path)));
            }
        }
        self.heading("Locations");
        for (name, icon, uri) in [("Bin", "user-trash-symbolic", "trash:///"),
            ("Computer", "computer-symbolic", "file:///"), ("Network", "network-workgroup-symbolic", "network:///")] {
            self.place(name, gio::ThemedIcon::new(icon).upcast_ref(), move |a| a.go(&gio::File::for_uri(uri)));
        }
                // Plugged in but not mounted yet (USB sticks, other partitions, locked phones).
        for volume in self.volumes.volumes() {
            if volume.get_mount().is_none() {
                let v = volume.clone();
                self.place(&volume.name(), &volume.symbolic_icon(), move |a| {
                    let (app, v2) = (a.clone(), v.clone());
                    let operation = gtk::MountOperation::new(Some(&a.window));
                    v.mount(gio::MountMountFlags::NONE, Some(&operation), gio::Cancellable::NONE, move |r| {
                        match r {
                            Ok(()) => if let Some(m) = v2.get_mount() { app.go(&m.default_location()) },
                            Err(e) => app.error(e.message()),
                        }
                    });
                });
            }
        }
        for mount in self.volumes.mounts().into_iter().filter(|m| !m.is_shadowed()) {
            let root = mount.default_location();
            let row = self.place(&mount.name(), &mount.symbolic_icon(), move |a| a.go(&root));
            if mount.can_eject() || mount.can_unmount() {
                let eject = gtk::Button::builder().icon_name("media-eject-symbolic").has_frame(false)
                    .tooltip_text("Eject").build();
                let app = self.clone();
                eject.connect_clicked(move |_| {
                    // Leave the device first, otherwise it reports "busy".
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
    }

    fn key(self: &Rc<Self>, key: gdk::Key, ctrl: bool, alt: bool) -> bool {
        let pick = |cut| {
            let files = self.selected().iter().filter_map(file_of).collect();
            *self.clipboard.borrow_mut() = (files, cut);
        };
        match key {
            gdk::Key::space => self.preview(),
            gdk::Key::Left if alt => self.step(true),
            gdk::Key::Right if alt => self.step(false),
            gdk::Key::BackSpace => if let Some(p) = self.here().parent() { self.go(&p) },
            gdk::Key::c if ctrl => pick(false),
            gdk::Key::x if ctrl => pick(true),
            gdk::Key::v if ctrl => self.paste(),
            gdk::Key::h if ctrl => {
                self.hidden.set(!self.hidden.get());
                self.filter.changed(gtk::FilterChange::Different);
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
            // Delete only ever moves to the Bin; where there is none, the error is shown.
            gdk::Key::Delete => for f in self.selected().iter().filter_map(file_of) {
                if let Err(e) = f.trash(gio::Cancellable::NONE) {
                    self.error(e.message());
                }
            },
            _ => return false,
        }
        true
    }
}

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
        let cell = gtk::Box::builder().orientation(gtk::Orientation::Vertical).spacing(4).width_request(96).build();
        cell.append(&gtk::Image::builder().pixel_size(56).build());
        cell.append(&gtk::Label::builder().wrap(true).wrap_mode(pango::WrapMode::WordChar).lines(2)
            .ellipsize(pango::EllipsizeMode::Middle).max_width_chars(14).justify(gtk::Justification::Center).build());
        cell.append(&gtk::Label::builder().css_classes(["size"]).build());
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
            let folder = li.item().and_downcast::<gio::FileInfo>()
                .filter(|i| i.file_type() == gio::FileType::Directory).and_then(|i| file_of(&i));
            let (Some(folder), Ok(files)) = (folder, value.get::<gdk::FileList>()) else { return false };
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
        let image = cell.first_child().and_downcast::<gtk::Image>().unwrap();
        let list = shared.borrow().as_ref().is_some_and(|a| a.list.get());
        cell.set_orientation(if list { gtk::Orientation::Horizontal } else { gtk::Orientation::Vertical });
        image.set_pixel_size(if list { 24 } else { 56 });
        match info.icon() {
            Some(icon) => image.set_from_gicon(&icon),
            None => image.set_icon_name(Some("text-x-generic")),
        }
        let name = image.next_sibling().and_downcast::<gtk::Label>().unwrap();
        name.set_text(&info.display_name());
        let size = cell.last_child().and_downcast::<gtk::Label>().unwrap();
        size.set_visible(info.file_type() != gio::FileType::Directory);
        size.set_text(&glib::format_size(info.size().max(0) as u64));
    });
    let grid = gtk::GridView::new(Some(selection.clone()), Some(factory));
    grid.set_max_columns(12);
    grid.set_enable_rubberband(true);

    let places = gtk::Box::builder().orientation(gtk::Orientation::Vertical).spacing(2)
        .css_classes(["sidebar"]).build();
    let search = gtk::SearchEntry::builder().placeholder_text("Search this folder").build();
    let path = gtk::Label::builder().xalign(0.0).ellipsize(pango::EllipsizeMode::Start)
        .css_classes(["pathbar"]).build();
    let header = gtk::HeaderBar::builder().decoration_layout("close,minimize,maximize:").build();
    let back = gtk::Button::from_icon_name("go-previous-symbolic");
    let forward = gtk::Button::from_icon_name("go-next-symbolic");
    header.pack_start(&back);
    header.pack_start(&forward);
    header.pack_end(&search);
    let view = gtk::ToggleButton::builder().icon_name("view-list-symbolic").tooltip_text("List view").build();
    header.pack_end(&view);

    let main = gtk::Box::new(gtk::Orientation::Vertical, 0);
    main.append(&gtk::ScrolledWindow::builder().child(&grid).vexpand(true).build());
    let status = gtk::Label::builder().xalign(1.0).css_classes(["pathbar"]).build();
    let progress = gtk::ProgressBar::builder().show_text(true).visible(false).build();
    main.append(&progress);
    path.set_hexpand(true);
    let bar = gtk::Box::builder().css_classes(["statusbar"]).build();
    bar.append(&path);
    bar.append(&status);
    main.append(&bar);
    let (label, list) = (status.clone(), dir.clone());
    selection.connect_items_changed(move |model, _, _, _| {
        let free = list.file()
            .and_then(|f| f.query_filesystem_info("filesystem::free", gio::Cancellable::NONE).ok())
            .map(|i| format!(" · {} available", glib::format_size(i.attribute_uint64("filesystem::free"))));
        label.set_text(&format!("{} items{}", model.n_items(), free.unwrap_or_default()));
    });
    let side = gtk::ScrolledWindow::builder().child(&places).hscrollbar_policy(gtk::PolicyType::Never).build();
    let split = gtk::Paned::builder().start_child(&side).end_child(&main).position(190)
        .shrink_start_child(false).resize_start_child(false).build();
    let window = gtk::ApplicationWindow::builder().application(application).title("Files")
        .default_width(900).default_height(560).child(&split).build();
    window.set_titlebar(Some(&header));

    let css = gtk::CssProvider::new();
    css.load_from_string("window{border-radius:16px} headerbar{background:#f4f3f8;box-shadow:none;border-bottom:1px solid #d8d8dc} \
        paned>scrolledwindow, paned>scrolledwindow viewport, paned .sidebar{background:#ededf0} gridview{background:#fff;color:#1d1d1f;padding:16px} \
        gridview>child:selected{background:#d9e8f8;color:#1d1d1f;border-radius:8px} \
        .sidebar{padding:8px;color:#1d1d1f} .sidebar .heading{color:#6e6e73;font-size:12px;margin:10px 6px 2px} \
        .sidebar button{padding:3px 6px;font-weight:normal;font-size:13px;border-radius:6px} .sidebar button image{color:#0064d2} \
        .size{font-size:11px;color:#6e6e73} .statusbar{background:#f4f3f8;border-top:1px solid #d8d8dc} \
        .pathbar{padding:5px 14px;font-size:12px;color:#6e6e73}");
    gtk::style_context_add_provider_for_display(&gdk::Display::default().unwrap(), &css,
        gtk::STYLE_PROVIDER_PRIORITY_APPLICATION);

    let app = Rc::new(App { window, dir, filter, selection, places, search, path,
        volumes: gio::VolumeMonitor::get(), hidden: Default::default(), list: Default::default(), progress, jobs: Default::default(), back: Default::default(),
        forward: Default::default(), clipboard: Default::default() });

    *slot.borrow_mut() = Some(app.clone());
    let (a, g) = (app.clone(), grid.clone());
    view.connect_toggled(move |b| {
        a.list.set(b.is_active());
        g.set_max_columns(if b.is_active() { 1 } else { 12 });
        a.filter.changed(gtk::FilterChange::Different);
        let factory = g.factory();
        g.set_factory(gtk::ListItemFactory::NONE);
        g.set_factory(factory.as_ref());
    });

    // Right-click menu: each entry reuses the keyboard shortcut's code.
    let menu = gio::Menu::new();
    let actions = gio::SimpleActionGroup::new();
    for (id, label, key, ctrl) in [("open", "Open", gdk::Key::Return, false),
        ("look", "Quick Look", gdk::Key::space, false), ("copy", "Copy", gdk::Key::c, true),
        ("cut", "Cut", gdk::Key::x, true), ("paste", "Paste", gdk::Key::v, true),
        ("rename", "Rename…", gdk::Key::F2, false), ("new", "New Folder…", gdk::Key::n, true),
        ("bin", "Move to Bin", gdk::Key::Delete, false)] {
        menu.append(Some(label), Some(&format!("file.{id}")));
        let action = gio::SimpleAction::new(id, None);
        let a = app.clone();
        action.connect_activate(move |_, _| {
            if key == gdk::Key::Return {
                if let Some(info) = a.selected().first() {
                    a.open(info);
                }
            } else {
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
    let (a, g, m) = (app.clone(), grid.clone(), main.clone());
    click.connect_pressed(move |gesture, _, x, y| {
        // Select the item under the pointer first, as Finder does.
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
        let _ = &a;
    });
    grid.add_controller(click);

    // Dropping on empty space copies into the folder you are looking at.
    let drop = gtk::DropTarget::new(gdk::FileList::static_type(), gdk::DragAction::COPY | gdk::DragAction::MOVE);
    let a = app.clone();
    drop.connect_drop(move |_, value, _, _| {
        let Ok(files) = value.get::<gdk::FileList>() else { return false };
        let folder = a.here();
        let outside: Vec<_> = files.files().into_iter()
            .filter(|f| !f.parent().is_some_and(|p| p.equal(&folder))).collect();
        a.transfer(outside, folder, false);
        true
    });
    main.add_controller(drop);

    let a = app.clone();
    app.filter.set_filter_func(move |o| {
        let i = o.downcast_ref::<gio::FileInfo>().unwrap();
        let query = a.search.text().to_lowercase();
        (a.hidden.get() || !i.is_hidden()) && i.display_name().to_lowercase().contains(&query)
    });
    let a = app.clone();
    app.search.connect_search_changed(move |_| a.filter.changed(gtk::FilterChange::Different));
    let a = app.clone();
    grid.connect_activate(move |_, i| {
        if let Some(info) = a.selection.item(i).and_downcast::<gio::FileInfo>() {
            a.open(&info);
        }
    });
    let a = app.clone();
    app.dir.connect_error_notify(move |d| if let Some(e) = d.error() { a.error(e.message()) });
    let a = app.clone();
    back.connect_clicked(move |_| a.step(true));
    let a = app.clone();
    forward.connect_clicked(move |_| a.step(false));

    let keys = gtk::EventControllerKey::new();
    keys.set_propagation_phase(gtk::PropagationPhase::Capture);
    let a = app.clone();
    keys.connect_key_pressed(move |_, key, _, state| {
        let handled = a.key(key, state.contains(gdk::ModifierType::CONTROL_MASK),
            state.contains(gdk::ModifierType::ALT_MASK));
        if handled { glib::Propagation::Stop } else { glib::Propagation::Proceed }
    });
    grid.add_controller(keys);

    macro_rules! refresh {
        ($($signal:ident),*) => {$( let a = app.clone(); app.volumes.$signal(move |_, _| a.sidebar()); )*};
    }
    refresh!(connect_mount_added, connect_mount_removed, connect_mount_changed,
        connect_volume_added, connect_volume_removed, connect_volume_changed);
    app.sidebar();
    app.show(&start.unwrap_or_else(|| gio::File::for_path(glib::home_dir())));
    app.window.present();
    grid.grab_focus();
}

fn main() -> glib::ExitCode {
    let app = gtk::Application::builder().application_id("org.zenova.Files")
        .flags(gio::ApplicationFlags::HANDLES_OPEN).build();
    app.connect_activate(|a| build(a, None));
    app.connect_open(|a, files, _| build(a, files.first().cloned()));
    app.run()
}
