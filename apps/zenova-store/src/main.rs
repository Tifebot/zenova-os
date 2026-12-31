//! Zenova Store: native GTK 4 app store backed by APT and Flatpak.
use gtk::{gio, glib, pango, prelude::*};
#[path = "../../zenova-ui/ui.rs"]
mod ui;
use std::{
    cell::RefCell,
    fs,
    process::Command,
    rc::Rc,
};

#[derive(Clone)]
struct StoreApp {
    name: &'static str,
    pkg: &'static str,
    category: &'static str,
    subtitle: &'static str,
    icon: &'static str,
    color: &'static str,
    exec: &'static str,
}

const CATALOG: &[StoreApp] = &[
    StoreApp { name: "Zenova Music", pkg: "zenova-system", category: "Built-in", subtitle: "Local music player", icon: "audio-x-generic-symbolic", color: "zs-blue", exec: "zenova-music" },
    StoreApp { name: "Zenova Notes", pkg: "zenova-system", category: "Built-in", subtitle: "Notes and checklists", icon: "accessories-text-editor-symbolic", color: "zs-blue", exec: "zenova-notes" },
    StoreApp { name: "Zenova Code", pkg: "zenova-system", category: "Built-in", subtitle: "Developer workspace", icon: "utilities-terminal-symbolic", color: "zs-blue", exec: "zenova-code" },
    StoreApp { name: "Blender", pkg: "blender", category: "Create", subtitle: "3D creation & rendering suite", icon: "applications-graphics-symbolic", color: "zs-amber", exec: "blender" },
    StoreApp { name: "GIMP", pkg: "gimp", category: "Create", subtitle: "Image manipulation & retouching", icon: "applications-graphics-symbolic", color: "zs-slate", exec: "gimp" },
    StoreApp { name: "Inkscape", pkg: "inkscape", category: "Create", subtitle: "Vector illustration studio", icon: "applications-graphics-symbolic", color: "zs-indigo", exec: "inkscape" },
    StoreApp { name: "Kdenlive", pkg: "kdenlive", category: "Create", subtitle: "Multi-track video editing", icon: "applications-multimedia-symbolic", color: "zs-blue", exec: "kdenlive" },
    StoreApp { name: "Audacity", pkg: "audacity", category: "Create", subtitle: "Audio recording & editing", icon: "audio-x-generic-symbolic", color: "zs-rose", exec: "audacity" },
    StoreApp { name: "LibreOffice", pkg: "libreoffice", category: "Work", subtitle: "Documents, sheets & slides", icon: "x-office-document-symbolic", color: "zs-blue", exec: "libreoffice" },
    StoreApp { name: "Thunderbird", pkg: "thunderbird", category: "Work", subtitle: "Email, calendar & contacts", icon: "mail-unread-symbolic", color: "zs-indigo", exec: "thunderbird" },
    StoreApp { name: "Neovim", pkg: "neovim", category: "Develop", subtitle: "Fast extensible code editor", icon: "utilities-terminal-symbolic", color: "zs-green", exec: "nvim" },
    StoreApp { name: "Git", pkg: "git", category: "Develop", subtitle: "Distributed version control", icon: "utilities-terminal-symbolic", color: "zs-slate", exec: "git" },
    StoreApp { name: "Lutris", pkg: "lutris", category: "Play", subtitle: "Open gaming platform for Debian", icon: "applications-games-symbolic", color: "zs-green", exec: "lutris" },
    StoreApp { name: "SuperTuxKart", pkg: "supertuxkart", category: "Play", subtitle: "3D arcade kart racing", icon: "applications-games-symbolic", color: "zs-blue", exec: "supertuxkart" },
    StoreApp { name: "VLC", pkg: "vlc", category: "Play", subtitle: "Universal media player", icon: "applications-multimedia-symbolic", color: "zs-amber", exec: "vlc" },
];

struct App {
    window: gtk::ApplicationWindow,
    sidebar: gtk::Box,
    content: gtk::Box,
    title_label: gtk::Label,
    view: RefCell<String>,
    query: RefCell<String>,
    updates_count: RefCell<usize>,
    updates_list: RefCell<Vec<String>>,
    selected: RefCell<Option<StoreApp>>,
}

fn os_version() -> String {
    if let Ok(text) = fs::read_to_string("/etc/os-release") {
        for line in text.lines() {
            if let Some(val) = line.strip_prefix("VERSION_ID=") {
                return val.trim_matches('"').to_string();
            }
        }
    }
    "0.1".to_string()
}

fn current_user() -> String {
    glib::real_name().to_string_lossy().to_string()
}

fn is_installed(pkg: &str) -> bool {
    Command::new("dpkg-query")
        .args(["-W", "-f=${Status}", pkg])
        .output()
        .map(|o| o.status.success() && String::from_utf8_lossy(&o.stdout).contains("install ok installed"))
        .unwrap_or(false)
}

fn apt_updates() -> Vec<String> {
    let Ok(out) = Command::new("apt-get").args(["-s", "upgrade"]).output() else {
        return Vec::new();
    };
    String::from_utf8_lossy(&out.stdout)
        .lines()
        .filter_map(|l| l.strip_prefix("Inst ").and_then(|r| r.split_whitespace().next()).map(|s| s.to_string()))
        .collect()
}


impl App {
    fn show_msg(&self, msg: &str) {
        gtk::AlertDialog::builder().message(msg).build().show(Some(&self.window));
    }

    fn install_pkg(self: &Rc<Self>, pkg: String, name: String) {
        let app = self.clone();
        glib::spawn_future_local(async move {
            let p = pkg.clone();
            let res = gio::spawn_blocking(move || {
                Command::new("pkexec")
                    .args(["apt-get", "install", "-y", "--no-install-recommends", &p])
                    .output()
            })
            .await;
            match res {
                Ok(Ok(o)) if o.status.success() => {
                    app.show_msg(&format!("{name} installed successfully."));
                    app.render();
                }
                Ok(Ok(o)) => app.show_msg(&format!("Could not install {name}: {}", String::from_utf8_lossy(&o.stderr).trim())),
                _ => app.show_msg(&format!("Could not run installer for {name}.")),
            }
        });
    }

    fn build_sidebar(self: &Rc<Self>) {
        while let Some(c) = self.sidebar.first_child() { self.sidebar.remove(&c); }
        self.sidebar.append(&ui::identity("Zenova Store", "store-logo"));
        let view = self.view.borrow().clone();
        for (label, icon) in [
            ("Discover", "compass-symbolic"), ("Apps", "view-grid-symbolic"),
            ("Games", "applications-games-symbolic"), ("Search", "system-search-symbolic"),
            ("Updates", "software-update-available-symbolic"), ("Account", "avatar-default-symbolic"),
        ] {
            let btn = ui::nav_button(label, icon, view == label || (view == "App Detail" && label == "Apps"));
            let app = self.clone();
            btn.connect_clicked(move |_| {
                *app.view.borrow_mut() = label.into();
                app.query.borrow_mut().clear();
                app.build_sidebar(); app.render();
            });
            self.sidebar.append(&btn);
        }
    }

    fn app_card(self: &Rc<Self>, item: &StoreApp) -> gtk::Box {
        let card = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).spacing(12).css_classes(["zs-app-card"]).build();
        let icon_box = gtk::Box::builder().css_classes(["zs-icon-box", item.color]).width_request(46).height_request(46).build();
        icon_box.append(&gtk::Image::builder().icon_name(item.icon).pixel_size(22).halign(gtk::Align::Center).valign(gtk::Align::Center).hexpand(true).vexpand(true).build());
        let meta = gtk::Box::builder().orientation(gtk::Orientation::Vertical).valign(gtk::Align::Center).hexpand(true).build();
        meta.append(&gtk::Label::builder().label(item.name).xalign(0.0).css_classes(["zs-card-title"]).build());
        meta.append(&gtk::Label::builder().label(item.subtitle).xalign(0.0).ellipsize(pango::EllipsizeMode::End).css_classes(["zs-muted"]).build());

        let installed = item.category == "Built-in" || is_installed(item.pkg);
        let btn = gtk::Button::builder()
            .label(if installed { "Open" } else { "Get" })
            .valign(gtk::Align::Center)
            .css_classes([if installed { "zs-open-btn" } else { "zs-get-btn" }])
            .build();
        let a = self.clone();
        let pkg = item.pkg.to_string();
        let name = item.name.to_string();
        let exec = item.exec.to_string();
        btn.connect_clicked(move |_| {
            if installed {
                let _ = Command::new(&exec).spawn();
            } else {
                a.install_pkg(pkg.clone(), name.clone());
            }
        });
        let detail = item.clone();
        let app = self.clone();
        let details = gtk::Button::builder().icon_name("go-next-symbolic").has_frame(false).tooltip_text("App details").build();
        details.connect_clicked(move |_| {
            *app.selected.borrow_mut() = Some(detail.clone());
            *app.view.borrow_mut() = "App Detail".into();
            app.build_sidebar(); app.render();
        });
        card.add_css_class("zu-card");
        card.append(&icon_box);
        card.append(&meta);
        card.append(&btn);
        card.append(&details);
        card
    }

    fn render(self: &Rc<Self>) {
        while let Some(c) = self.content.first_child() {
            self.content.remove(&c);
        }
        let view = self.view.borrow().clone();
        let query = self.query.borrow().to_lowercase();
        self.title_label.set_text(&view);

        if view == "Account" {
            self.content.append(&ui::heading("Account"));
            let card = gtk::Box::new(gtk::Orientation::Horizontal, 14);
            card.add_css_class("zu-card");
            card.append(&ui::picture("avatar", 56));
            card.append(&gtk::Label::new(Some(&current_user())));
            self.content.append(&card);
            return;
        }
        if view == "App Detail" {
            if let Some(item) = self.selected.borrow().clone() {
                self.content.append(&ui::heading("App Detail"));
                self.content.append(&self.app_card(&item));
                let text = gtk::Label::builder().label(format!("{}\nPackage: {}", item.subtitle, item.pkg)).xalign(0.0).wrap(true).build();
                text.add_css_class("zu-card");
                self.content.append(&text);
            }
            return;
        }
        if view == "Search" {
            let search = gtk::SearchEntry::builder().placeholder_text("Search apps and games").build();
            search.set_text(&query);
            let app = self.clone();
            search.connect_activate(move |e| {
                *app.query.borrow_mut() = e.text().to_string();
                app.render();
            });
            self.content.append(&search);
        }
        if view == "Updates" {
            let list = self.updates_list.borrow().clone();
            let top = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).spacing(10).build();
            top.append(&gtk::Label::builder().label(format!("{} package update(s) available", list.len())).hexpand(true).xalign(0.0).css_classes(["zs-section"]).build());
            let open_upd = gtk::Button::builder().label("Open Update Manager").css_classes(["zs-primary-btn"]).build();
            open_upd.connect_clicked(|_| {
                let _ = Command::new("python3").arg("/usr/lib/zenova/update_manager.py").spawn();
            });
            top.append(&open_upd);
            self.content.append(&top);
            if list.is_empty() {
                self.content.append(&gtk::Label::builder().label("Your system is up to date.").xalign(0.0).css_classes(["zs-muted"]).build());
            } else {
                for pkg in list {
                    let row = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).css_classes(["zs-app-card"]).build();
                    row.append(&gtk::Label::builder().label(&pkg).xalign(0.0).hexpand(true).build());
                    row.append(&gtk::Label::builder().label("APT").css_classes(["zs-pill"]).build());
                    self.content.append(&row);
                }
            }
            return;
        }

        if view == "Discover" && query.is_empty() {
            let hero = gtk::Box::new(gtk::Orientation::Horizontal, 24);
            hero.add_css_class("zu-hero");
            let copy = gtk::Box::new(gtk::Orientation::Vertical, 12);
            copy.set_hexpand(true);
            copy.set_valign(gtk::Align::Center);
            copy.append(&gtk::Label::builder().label("EDITOR’S CHOICE  ·  ZENOVA OS").xalign(0.0).css_classes(["zu-kicker"]).build());
            copy.append(&gtk::Label::builder().label("Zenova Code").xalign(0.0).css_classes(["zu-display"]).build());
            copy.append(&gtk::Label::builder().label("A native workspace for editing, exploring and running your projects.").xalign(0.0).wrap(true).css_classes(["zu-muted"]).build());
            let open = gtk::Button::builder().label("Open").halign(gtk::Align::Start).css_classes(["zu-primary"]).build();
            open.connect_clicked(|_| { let _ = Command::new("zenova-code").spawn(); });
            copy.append(&open);
            hero.append(&copy);
            let art = ui::picture("studio", 260);
            art.set_size_request(320, 180);
            hero.append(&art);
            self.content.append(&hero);
        }

        let items: Vec<&StoreApp> = CATALOG
            .iter()
            .filter(|i| match view.as_str() { "Discover" | "Apps" | "Search" => true, "Games" => i.category == "Play", _ => false })
            .filter(|i| query.is_empty() || i.name.to_lowercase().contains(&query) || i.subtitle.to_lowercase().contains(&query))
            .collect();
        let sec = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).margin_top(6).build();
        sec.append(&gtk::Label::builder().label(if view == "Discover" { "Essential OS Apps" } else { &view }).xalign(0.0).hexpand(true).css_classes(["zs-section"]).build());
        sec.append(&gtk::Label::builder().label(format!("{} apps", items.len())).css_classes(["zs-muted"]).build());
        self.content.append(&sec);

        let grid = gtk::Grid::builder().column_spacing(16).row_spacing(16).column_homogeneous(true).build();
        for (idx, item) in items.iter().enumerate() {
            grid.attach(&self.app_card(item), (idx % 2) as i32, (idx / 2) as i32, 1, 1);
        }
        self.content.append(&grid);
    }
}

const CSS: &str = r#"

.zs-sidebar { background: #101319; }
.zs-content { padding: 24px; }
.zs-app-card { padding: 14px; }
.zs-icon-box, .zs-icon-box.zs-blue, .zs-icon-box.zs-indigo, .zs-icon-box.zs-green, .zs-icon-box.zs-amber, .zs-icon-box.zs-slate, .zs-icon-box.zs-rose { background: #293b59; color: #b3c5ff; border-radius: 12px; }
.zs-card-title { font-size: 15px; font-weight: 600; }
.zs-muted { color: #c1c6d4; font-size: 12px; }
.zs-get-btn, .zs-open-btn, .zs-primary-btn { background: #292d35; color: #b3c5ff; border-radius: 99px; padding: 5px 14px; }

"#;

fn build(application: &gtk::Application) {
    let sidebar = gtk::Box::builder().orientation(gtk::Orientation::Vertical).spacing(3).css_classes(["zs-sidebar"]).width_request(240).build();
    let title_label = gtk::Label::builder().label("Discover").css_classes(["zs-title"]).build();
    let topbar = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).spacing(10).css_classes(["zs-topbar"]).build();
    topbar.append(&title_label);
    topbar.append(&gtk::Label::builder().label(format!("Curated for Zenova OS {}", os_version())).css_classes(["zs-muted"]).hexpand(true).xalign(0.0).valign(gtk::Align::Center).build());
    topbar.append(&gtk::Label::builder().label("Debian Trixie Repo").css_classes(["zs-pill"]).valign(gtk::Align::Center).build());

    let content = gtk::Box::builder().orientation(gtk::Orientation::Vertical).spacing(12).css_classes(["zs-content"]).build();
    let main = gtk::Box::builder().orientation(gtk::Orientation::Vertical).hexpand(true).build();
    main.append(&topbar);
    main.append(&gtk::ScrolledWindow::builder().child(&content).vexpand(true).build());

    let split = gtk::Paned::builder().start_child(&sidebar).end_child(&main).position(240).shrink_start_child(false).build();
    let header = ui::header("STORE");
    let window = gtk::ApplicationWindow::builder()
        .application(application)
        .title("Zenova Store")
        .default_width(1040)
        .default_height(660)
        .css_classes(["zs-win"])
        .child(&split)
        .build();
    window.set_titlebar(Some(&header));

    sidebar.add_css_class("zu-sidebar");
    ui::install_css(&window, CSS);

    let app = Rc::new(App {
        window,
        sidebar,
        content,
        title_label,
        view: RefCell::new("Discover".to_string()),
        query: RefCell::new(String::new()),
        updates_count: RefCell::new(0),
        updates_list: RefCell::new(Vec::new()),
        selected: RefCell::new(None),
    });
    app.build_sidebar();
    app.render();

    let a = app.clone();
    glib::spawn_future_local(async move {
        if let Ok(list) = gio::spawn_blocking(apt_updates).await {
            *a.updates_count.borrow_mut() = list.len();
            *a.updates_list.borrow_mut() = list;
            a.build_sidebar();
            if *a.view.borrow() == "Updates" {
                a.render();
            }
        }
    });
    app.window.present();
}

fn main() -> glib::ExitCode {
    let app = gtk::Application::builder().application_id("org.zenova.Store").build();
    app.connect_activate(build);
    app.run()
}
