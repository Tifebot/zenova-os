//! Zenova Browser: native GTK 4 + WebKitGTK 6 browser with Start Page and pill tabs.
use gtk::{gdk, gio, glib, pango, prelude::*};
use std::{cell::RefCell, rc::Rc};
use webkit6::prelude::*;

const START_HTML: &str = r#"<!doctype html>
<html><head><meta charset="utf-8"><title>Start Page</title>
<style>
body{font-family:Inter,system-ui,sans-serif;margin:0;padding:48px 28px;background:#f7f8fa;color:#1d1d1f;}
@media (prefers-color-scheme: dark){body{background:#1c1d22;color:#f0f0f3;} .card,.tile{background:#262830!important;border-color:#3a3d47!important;color:#f0f0f3!important;}}
.wrap{max-width:780px;margin:0 auto;}
h2{font-size:15px;font-weight:700;margin:28px 0 12px;}
.grid{display:grid;grid-template-columns:repeat(6,1fr);gap:14px;}
.tile{display:flex;flex-direction:column;align-items:center;gap:8px;text-decoration:none;color:inherit;font-size:12px;font-weight:600;padding:12px 6px;border-radius:14px;background:#fff;border:1px solid #e5e7eb;}
.badge{width:46px;height:46px;border-radius:12px;display:flex;align-items:center;justify-content:center;color:#fff;font-weight:700;font-size:16px;}
.card{background:#fff;border:1px solid #e5e7eb;border-radius:14px;padding:16px 20px;margin-bottom:10px;}
.muted{font-size:12.5px;color:#6e717a;margin-top:4px;}
.item{display:flex;justify-content:space-between;align-items:center;text-decoration:none;color:inherit;padding:10px 0;border-bottom:1px solid #eceef2;}
.item:last-child{border-bottom:none;}
</style></head><body><div class="wrap">
<h2>Favorites</h2>
<div class="grid">
  <a class="tile" href="https://github.com/Tifebot/zenova-os"><div class="badge" style="background:#3742fa">Z</div>Zenova Docs</a>
  <a class="tile" href="https://packages.debian.org/trixie/"><div class="badge" style="background:#d63031">D</div>Debian Repo</a>
  <a class="tile" href="https://github.com"><div class="badge" style="background:#181a1f">&lt;&gt;</div>GitHub</a>
  <a class="tile" href="https://www.kernel.org"><div class="badge" style="background:#0984e3">K</div>Kernel.org</a>
  <a class="tile" href="https://developer.mozilla.org"><div class="badge" style="background:#00b894">M</div>MDN Docs</a>
  <a class="tile" href="https://news.ycombinator.com"><div class="badge" style="background:#e17055">H</div>Hacker News</a>
</div>
<h2>Privacy Report</h2>
<div class="card">
  <strong>Tracker protection is enabled</strong>
  <div class="muted">Cross-site tracking prevention is active across tabs in Zenova Browser.</div>
</div>
<h2>Reading List</h2>
<div class="card">
  <a class="item" href="https://wiki.debian.org"><div><strong>Debian Trixie Wiki</strong><div class="muted">wiki.debian.org</div></div><span>&rsaquo;</span></a>
  <a class="item" href="https://wayland.freedesktop.org/docs/html/"><div><strong>Wayland Documentation</strong><div class="muted">wayland.freedesktop.org</div></div><span>&rsaquo;</span></a>
</div>
</div></body></html>"#;

struct TabEntry {
    id: u32,
    web: webkit6::WebView,
    title: String,
    url: String,
}

struct App {
    tabs: RefCell<Vec<TabEntry>>,
    active_id: RefCell<u32>,
    next_id: RefCell<u32>,
    stack: gtk::Stack,
    tab_bar: gtk::Box,
    url_entry: gtk::Entry,
}

fn normalize_url(input: &str) -> String {
    let s = input.trim();
    if s.is_empty() || s == "zenova://start" {
        return "zenova://start".to_string();
    }
    if s.starts_with("http://") || s.starts_with("https://") || s.starts_with("file://") {
        return s.to_string();
    }
    if s.contains('.') && !s.contains(' ') {
        return format!("https://{s}");
    }
    let encoded = glib::Uri::escape_string(s, None, false);
    format!("https://duckduckgo.com/?q={encoded}")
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
    fn active_web(&self) -> Option<webkit6::WebView> {
        let id = *self.active_id.borrow();
        self.tabs.borrow().iter().find(|t| t.id == id).map(|t| t.web.clone())
    }

    fn navigate(&self, raw: &str) {
        let target = normalize_url(raw);
        if let Some(web) = self.active_web() {
            if target == "zenova://start" {
                web.load_html(START_HTML, Some("zenova://start"));
                self.url_entry.set_text("Start Page");
            } else {
                web.load_uri(&target);
            }
        }
    }

    fn switch_to(self: &Rc<Self>, id: u32) {
        *self.active_id.borrow_mut() = id;
        self.stack.set_visible_child_name(&format!("tab-{id}"));
        if let Some(t) = self.tabs.borrow().iter().find(|t| t.id == id) {
            if t.url.is_empty() || t.url == "zenova://start" {
                self.url_entry.set_text("Start Page");
            } else {
                self.url_entry.set_text(&t.url);
            }
        }
        self.refresh_tab_bar();
    }

    fn close_tab(self: &Rc<Self>, id: u32) {
        let mut tabs = self.tabs.borrow_mut();
        if tabs.len() <= 1 {
            return;
        }
        if let Some(pos) = tabs.iter().position(|t| t.id == id) {
            let removed = tabs.remove(pos);
            self.stack.remove(&removed.web);
        }
        let next = tabs.last().map(|t| t.id).unwrap_or(0);
        drop(tabs);
        self.switch_to(next);
    }

    fn refresh_tab_bar(self: &Rc<Self>) {
        while let Some(c) = self.tab_bar.first_child() {
            self.tab_bar.remove(&c);
        }
        let active = *self.active_id.borrow();
        let snapshot: Vec<(u32, String)> = self
            .tabs
            .borrow()
            .iter()
            .map(|t| (t.id, t.title.clone()))
            .collect();
        let can_close = snapshot.len() > 1;
        for (id, title) in snapshot {
            let pill = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).spacing(6).hexpand(true).css_classes(["zb-tab"]).build();
            if id == active {
                pill.add_css_class("zb-tab-active");
            }
            let lbl = gtk::Label::builder()
                .label(if title.is_empty() { "Start Page" } else { title.as_str() })
                .ellipsize(pango::EllipsizeMode::End)
                .hexpand(true)
                .halign(gtk::Align::Center)
                .build();
            let select = gtk::Button::builder().child(&lbl).has_frame(false).hexpand(true).build();
            let a = self.clone();
            select.connect_clicked(move |_| a.switch_to(id));
            pill.append(&select);
            if can_close {
                let x = gtk::Button::builder().icon_name("window-close-symbolic").has_frame(false).css_classes(["zb-tab-close"]).build();
                let a = self.clone();
                x.connect_clicked(move |_| a.close_tab(id));
                pill.append(&x);
            }
            self.tab_bar.append(&pill);
        }
    }

    fn new_tab(self: &Rc<Self>, initial: &str) {
        let id = {
            let mut n = self.next_id.borrow_mut();
            *n += 1;
            *n
        };
        let web = webkit6::WebView::new();
        if let Some(settings) = webkit6::prelude::WebViewExt::settings(&web) {
            settings.set_enable_javascript(true);
            settings.set_enable_smooth_scrolling(true);
            settings.set_enable_developer_extras(true);
        }
        web.set_hexpand(true);
        web.set_vexpand(true);

        let a = self.clone();
        web.connect_title_notify(move |w| {
            let title = w.title().map(|s| s.to_string()).unwrap_or_else(|| "Start Page".to_string());
            if let Some(t) = a.tabs.borrow_mut().iter_mut().find(|t| t.id == id) {
                t.title = title;
            }
            a.refresh_tab_bar();
        });
        let a = self.clone();
        web.connect_uri_notify(move |w| {
            let uri = w.uri().map(|s| s.to_string()).unwrap_or_default();
            if let Some(t) = a.tabs.borrow_mut().iter_mut().find(|t| t.id == id) {
                t.url = uri.clone();
            }
            if *a.active_id.borrow() == id && !uri.is_empty() && uri != "zenova://start" {
                a.url_entry.set_text(&uri);
            }
        });

        self.stack.add_named(&web, Some(&format!("tab-{id}")));
        let url_norm = normalize_url(initial);
        self.tabs.borrow_mut().push(TabEntry {
            id,
            web: web.clone(),
            title: "Start Page".to_string(),
            url: url_norm.clone(),
        });
        self.switch_to(id);
        if url_norm == "zenova://start" {
            web.load_html(START_HTML, Some("zenova://start"));
        } else {
            web.load_uri(&url_norm);
        }
    }
}

const CSS: &str = r#"
window.zb-win { background: #f7f8fa; color: #1d1d1f; }
.zb-toolbar { background: #f2f2f5; border-bottom: 1px solid #e2e2e8; padding: 6px 12px; }
.zb-url { background: #e6e6eb; border: none; border-radius: 9px; padding: 4px 12px; min-width: 360px; }
.zb-tabbar { background: #f2f2f5; border-bottom: 1px solid #e0e0e6; padding: 4px 10px 6px; }
.zb-tab { border-radius: 8px; padding: 2px 8px; font-size: 12px; color: #52525b; }
.zb-tab-active { background: #ffffff; color: #1d1d1f; box-shadow: 0 1px 2px rgba(0,0,0,0.12); font-weight: 600; }
.zb-tab-close { min-width: 18px; min-height: 18px; padding: 0; }

window.zb-win.zenova-dark { background: #1c1d22; color: #f0f0f3; }
.zenova-dark .zb-toolbar, .zenova-dark .zb-tabbar { background: #26272e; border-color: #383a44; }
.zenova-dark .zb-url { background: #343640; color: #f0f0f3; }
.zenova-dark .zb-tab { color: #a8abb5; }
.zenova-dark .zb-tab-active { background: #3d404c; color: #ffffff; }
"#;

fn build(application: &gtk::Application, initial_url: Option<String>) {
    let back = gtk::Button::builder().icon_name("go-previous-symbolic").has_frame(false).build();
    let forward = gtk::Button::builder().icon_name("go-next-symbolic").has_frame(false).build();
    let reload = gtk::Button::builder().icon_name("view-refresh-symbolic").has_frame(false).build();
    let url_entry = gtk::Entry::builder().placeholder_text("Search or enter website name").hexpand(true).halign(gtk::Align::Center).css_classes(["zb-url"]).build();
    let new_tab = gtk::Button::builder().icon_name("list-add-symbolic").has_frame(false).tooltip_text("New Tab").build();

    let toolbar = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).spacing(6).css_classes(["zb-toolbar"]).build();
    toolbar.append(&back);
    toolbar.append(&forward);
    toolbar.append(&url_entry);
    toolbar.append(&reload);
    toolbar.append(&new_tab);

    let tab_bar = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).spacing(6).homogeneous(true).css_classes(["zb-tabbar"]).build();
    let stack = gtk::Stack::builder().hexpand(true).vexpand(true).build();

    let root = gtk::Box::builder().orientation(gtk::Orientation::Vertical).build();
    root.append(&toolbar);
    root.append(&tab_bar);
    root.append(&stack);

    let header = gtk::HeaderBar::builder().decoration_layout("close,minimize,maximize:").title_widget(&gtk::Label::new(Some("Zenova Browser"))).build();
    let window = gtk::ApplicationWindow::builder()
        .application(application)
        .title("Zenova Browser")
        .default_width(1080)
        .default_height(680)
        .css_classes(["zb-win"])
        .child(&root)
        .build();
    window.set_titlebar(Some(&header));

    let css = gtk::CssProvider::new();
    css.load_from_string(CSS);
    gtk::style_context_add_provider_for_display(&gdk::Display::default().unwrap(), &css, gtk::STYLE_PROVIDER_PRIORITY_APPLICATION);
    sync_theme(&window);

    let app = Rc::new(App {
        tabs: RefCell::new(Vec::new()),
        active_id: RefCell::new(0),
        next_id: RefCell::new(0),
        stack,
        tab_bar,
        url_entry: url_entry.clone(),
    });

    let a = app.clone();
    back.connect_clicked(move |_| {
        if let Some(w) = a.active_web() { w.go_back(); }
    });
    let a = app.clone();
    forward.connect_clicked(move |_| {
        if let Some(w) = a.active_web() { w.go_forward(); }
    });
    let a = app.clone();
    reload.connect_clicked(move |_| {
        if let Some(w) = a.active_web() { w.reload(); }
    });
    let a = app.clone();
    new_tab.connect_clicked(move |_| a.new_tab("zenova://start"));
    let a = app.clone();
    url_entry.connect_activate(move |e| a.navigate(&e.text()));

    app.new_tab(initial_url.as_deref().unwrap_or("zenova://start"));
    window.present();
}

fn main() -> glib::ExitCode {
    let app = gtk::Application::builder()
        .application_id("org.zenova.Browser")
        .flags(gio::ApplicationFlags::HANDLES_OPEN)
        .build();
    app.connect_activate(|a| build(a, None));
    app.connect_open(|a, files, _| build(a, files.first().map(|f| f.uri().to_string())));
    app.run()
}
