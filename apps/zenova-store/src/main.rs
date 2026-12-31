//! Zenova Store: native GTK 4 app store backed by APT and Flatpak.
use gtk::{gdk, gio, glib, pango, prelude::*};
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

    fn side_btn(self: &Rc<Self>, label: &str, icon_name: &str, badge: Option<usize>, active: bool) {
        let row = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).spacing(8).build();
        let img = gtk::Image::from_icon_name(icon_name);
        img.set_pixel_size(15);
        img.add_css_class("zs-side-icon");
        row.append(&img);
        row.append(&gtk::Label::builder().label(label).xalign(0.0).hexpand(true).build());
        if let Some(n) = badge.filter(|&n| n > 0) {
            row.append(&gtk::Label::builder().label(n.to_string()).css_classes(["zs-badge"]).build());
        }
        let btn = gtk::Button::builder().child(&row).has_frame(false).css_classes(["zs-side-btn"]).build();
        if active {
            btn.add_css_class("zs-active");
        }
        let key = label.to_string();
        let a = self.clone();
        btn.connect_clicked(move |_| {
            *a.view.borrow_mut() = key.clone();
            a.build_sidebar();
            a.render();
        });
        self.sidebar.append(&btn);
    }

    fn build_sidebar(self: &Rc<Self>) {
        while let Some(c) = self.sidebar.first_child() {
            self.sidebar.remove(&c);
        }
        let view = self.view.borrow().clone();
        let upd_n = *self.updates_count.borrow();
        let search = gtk::SearchEntry::builder().placeholder_text("Search").margin_bottom(8).build();
        search.set_text(&self.query.borrow());
        let a = self.clone();
        search.connect_search_changed(move |e| {
            *a.query.borrow_mut() = e.text().to_string();
            a.render();
        });
        self.sidebar.append(&search);
        for (lbl, icon, badge) in [
            ("Discover", "starred-symbolic", None),
            ("Create", "applications-graphics-symbolic", None),
            ("Work", "folder-documents-symbolic", None),
            ("Develop", "utilities-terminal-symbolic", None),
            ("Play", "applications-games-symbolic", None),
            ("Updates", "software-update-available-symbolic", Some(upd_n)),
        ] {
            self.side_btn(lbl, icon, badge, view == lbl);
        }
        self.sidebar.append(&gtk::Box::builder().vexpand(true).build());
        let profile = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).spacing(8).css_classes(["zs-profile"]).build();
        profile.append(&gtk::Image::builder().icon_name("avatar-default-symbolic").pixel_size(28).build());
        let info = gtk::Box::builder().orientation(gtk::Orientation::Vertical).build();
        info.append(&gtk::Label::builder().label(current_user()).xalign(0.0).css_classes(["zs-card-title"]).build());
        info.append(&gtk::Label::builder().label("APT & Flatpak").xalign(0.0).css_classes(["zs-muted"]).build());
        profile.append(&info);
        self.sidebar.append(&profile);
    }

    fn app_card(self: &Rc<Self>, item: &StoreApp) -> gtk::Box {
        let card = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).spacing(12).css_classes(["zs-app-card"]).build();
        let icon_box = gtk::Box::builder().css_classes(["zs-icon-box", item.color]).width_request(46).height_request(46).build();
        icon_box.append(&gtk::Image::builder().icon_name(item.icon).pixel_size(22).halign(gtk::Align::Center).valign(gtk::Align::Center).hexpand(true).vexpand(true).build());
        let meta = gtk::Box::builder().orientation(gtk::Orientation::Vertical).valign(gtk::Align::Center).hexpand(true).build();
        meta.append(&gtk::Label::builder().label(item.name).xalign(0.0).css_classes(["zs-card-title"]).build());
        meta.append(&gtk::Label::builder().label(item.subtitle).xalign(0.0).ellipsize(pango::EllipsizeMode::End).css_classes(["zs-muted"]).build());

        let installed = is_installed(item.pkg);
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
        card.append(&icon_box);
        card.append(&meta);
        card.append(&btn);
        card
    }

    fn render(self: &Rc<Self>) {
        while let Some(c) = self.content.first_child() {
            self.content.remove(&c);
        }
        let view = self.view.borrow().clone();
        let query = self.query.borrow().to_lowercase();
        self.title_label.set_text(&view);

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
            let hero = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).spacing(16).css_classes(["zs-hero"]).build();
            let left = gtk::Box::builder().orientation(gtk::Orientation::Vertical).spacing(6).hexpand(true).build();
            left.append(&gtk::Label::builder().label("FEATURED").xalign(0.0).css_classes(["zs-hero-kicker"]).build());
            left.append(&gtk::Label::builder().label(format!("Zenova OS {}", os_version())).xalign(0.0).css_classes(["zs-hero-title"]).build());
            left.append(&gtk::Label::builder().label("Curated Debian 13 Trixie software verified for Wayland and PipeWire.").xalign(0.0).wrap(true).css_classes(["zs-hero-sub"]).build());
            let cta = gtk::Button::builder().label("Check Updates").halign(gtk::Align::Start).margin_top(6).css_classes(["zs-primary-btn"]).build();
            let a = self.clone();
            cta.connect_clicked(move |_| {
                *a.view.borrow_mut() = "Updates".to_string();
                a.build_sidebar();
                a.render();
            });
            left.append(&cta);
            let emblem = gtk::Box::builder().css_classes(["zs-hero-icon"]).width_request(76).height_request(76).valign(gtk::Align::Center).build();
            emblem.append(&gtk::Image::builder().icon_name("system-software-install-symbolic").pixel_size(34).halign(gtk::Align::Center).valign(gtk::Align::Center).hexpand(true).vexpand(true).build());
            hero.append(&left);
            hero.append(&emblem);
            self.content.append(&hero);
        }

        let items: Vec<&StoreApp> = CATALOG
            .iter()
            .filter(|i| view == "Discover" || i.category == view)
            .filter(|i| query.is_empty() || i.name.to_lowercase().contains(&query) || i.subtitle.to_lowercase().contains(&query))
            .collect();
        let sec = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).margin_top(6).build();
        sec.append(&gtk::Label::builder().label("Essential Apps").xalign(0.0).hexpand(true).css_classes(["zs-section"]).build());
        sec.append(&gtk::Label::builder().label(format!("{} apps", items.len())).css_classes(["zs-muted"]).build());
        self.content.append(&sec);

        let grid = gtk::Grid::builder().column_spacing(12).row_spacing(10).column_homogeneous(true).build();
        for (idx, item) in items.iter().enumerate() {
            grid.attach(&self.app_card(item), (idx % 2) as i32, (idx / 2) as i32, 1, 1);
        }
        self.content.append(&grid);
    }
}

const CSS: &str = r#"
window.zs-win { background: #ffffff; color: #1d1d1f; }
.zs-sidebar { background: #f2f2f5; border-right: 1px solid #e1e1e6; padding: 12px 10px; }
.zs-side-btn { padding: 7px 10px; border-radius: 8px; font-size: 13px; }
.zs-side-btn.zs-active { background: #e3e5eb; font-weight: 600; }
.zs-side-icon { color: #0a74da; }
.zs-badge { background: #0a74da; color: #ffffff; border-radius: 99px; font-size: 11px; font-weight: 700; padding: 1px 7px; }
.zs-profile { padding: 8px; border-top: 1px solid #e1e1e6; }
.zs-topbar { background: #ffffff; border-bottom: 1px solid #ececf0; padding: 12px 22px; }
.zs-title { font-size: 19px; font-weight: 750; }
.zs-pill { background: #ececf1; color: #52525b; border-radius: 99px; padding: 3px 10px; font-size: 11px; font-weight: 600; }
.zs-content { padding: 18px 22px; }
.zs-hero { background: #16181f; color: #ffffff; border-radius: 16px; padding: 24px 26px; }
.zs-hero-kicker { color: #6ab0ff; font-size: 11px; font-weight: 700; }
.zs-hero-title { font-size: 23px; font-weight: 750; }
.zs-hero-sub { color: #b9c0cc; font-size: 12.5px; }
.zs-hero-icon { background: #3b4cca; border-radius: 16px; color: #ffffff; }
.zs-primary-btn { background: #0a74da; color: #ffffff; border-radius: 99px; padding: 6px 18px; font-weight: 650; border: none; }
.zs-section { font-size: 14px; font-weight: 700; }
.zs-app-card { background: #f7f7fa; border: 1px solid #e7e7ec; border-radius: 12px; padding: 12px; }
.zs-icon-box { border-radius: 11px; color: #ffffff; }
.zs-blue { background: #0a74da; } .zs-amber { background: #c06010; } .zs-purple { background: #6f42c1; }
.zs-slate { background: #262930; } .zs-green { background: #238636; } .zs-rose { background: #cf222e; } .zs-indigo { background: #434190; }
.zs-card-title { font-size: 13px; font-weight: 650; }
.zs-muted { font-size: 11.5px; color: #71717a; }
.zs-get-btn { background: #ffffff; color: #0a74da; border: 1px solid #d4d4dc; border-radius: 99px; padding: 4px 14px; font-weight: 650; font-size: 12px; }
.zs-open-btn { background: #e8e8ee; color: #1d1d1f; border: none; border-radius: 99px; padding: 4px 14px; font-weight: 650; font-size: 12px; }

window.zs-win.zenova-dark { background: #1e1e22; color: #f0f0f3; }
.zenova-dark .zs-sidebar { background: #26262b; border-right-color: #38383f; }
.zenova-dark .zs-side-btn.zs-active { background: #363640; }
.zenova-dark .zs-topbar { background: #1e1e22; border-bottom-color: #34343c; }
.zenova-dark .zs-pill { background: #32323a; color: #d4d4dc; }
.zenova-dark .zs-app-card { background: #2a2a31; border-color: #3c3c44; }
.zenova-dark .zs-get-btn { background: #34343d; color: #6ab0ff; border-color: #4a4a55; }
.zenova-dark .zs-open-btn { background: #3c3c46; color: #f0f0f3; }
.zenova-dark .zs-muted { color: #a0a0aa; }
"#;

fn build(application: &gtk::Application) {
    let sidebar = gtk::Box::builder().orientation(gtk::Orientation::Vertical).spacing(3).css_classes(["zs-sidebar"]).width_request(210).build();
    let title_label = gtk::Label::builder().label("Discover").css_classes(["zs-title"]).build();
    let topbar = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).spacing(10).css_classes(["zs-topbar"]).build();
    topbar.append(&title_label);
    topbar.append(&gtk::Label::builder().label(format!("Curated for Zenova OS {}", os_version())).css_classes(["zs-muted"]).hexpand(true).xalign(0.0).valign(gtk::Align::Center).build());
    topbar.append(&gtk::Label::builder().label("Debian Trixie Repo").css_classes(["zs-pill"]).valign(gtk::Align::Center).build());

    let content = gtk::Box::builder().orientation(gtk::Orientation::Vertical).spacing(12).css_classes(["zs-content"]).build();
    let main = gtk::Box::builder().orientation(gtk::Orientation::Vertical).hexpand(true).build();
    main.append(&topbar);
    main.append(&gtk::ScrolledWindow::builder().child(&content).vexpand(true).build());

    let split = gtk::Paned::builder().start_child(&sidebar).end_child(&main).position(210).shrink_start_child(false).build();
    let header = gtk::HeaderBar::builder().decoration_layout("close,minimize,maximize:").title_widget(&gtk::Label::new(Some("Zenova Store"))).build();
    let window = gtk::ApplicationWindow::builder()
        .application(application)
        .title("Zenova Store")
        .default_width(1040)
        .default_height(660)
        .css_classes(["zs-win"])
        .child(&split)
        .build();
    window.set_titlebar(Some(&header));

    let css = gtk::CssProvider::new();
    css.load_from_string(CSS);
    gtk::style_context_add_provider_for_display(&gdk::Display::default().unwrap(), &css, gtk::STYLE_PROVIDER_PRIORITY_APPLICATION);
    sync_theme(&window);

    let app = Rc::new(App {
        window,
        sidebar,
        content,
        title_label,
        view: RefCell::new("Discover".to_string()),
        query: RefCell::new(String::new()),
        updates_count: RefCell::new(0),
        updates_list: RefCell::new(Vec::new()),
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
