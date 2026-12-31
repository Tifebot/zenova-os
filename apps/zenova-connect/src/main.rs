//! Zenova Connect: local Wi-Fi (TCP LAN) and Bluetooth device companion.
use gtk::{gdk, gio, glib, pango, prelude::*};
use std::{
    cell::RefCell,
    fs,
    io::{Read, Write},
    net::{TcpListener, TcpStream},
    path::PathBuf,
    process::Command,
    rc::Rc,
    sync::{Arc, Mutex},
    thread,
};

const LAN_PORT: u16 = 47820;

#[derive(Clone)]
struct Device {
    name: String,
    id: String,
    kind: &'static str, // "Bluetooth" | "Wi-Fi"
    status: String,
}

#[derive(Default)]
struct SharedInbox {
    clipboard: String,
    transfers: Vec<(String, String)>,
    notifications: Vec<(String, String)>,
}

struct App {
    window: gtk::ApplicationWindow,
    devices: RefCell<Vec<Device>>,
    selected: RefCell<Option<String>>,
    device_list: gtk::Box,
    header_title: gtk::Label,
    header_sub: gtk::Label,
    clip_label: gtk::Label,
    transfers_box: gtk::Box,
    notif_box: gtk::Box,
    notif_count: gtk::Label,
    inbox: Arc<Mutex<SharedInbox>>,
}

fn bt_devices() -> Vec<Device> {
    let Ok(out) = Command::new("bluetoothctl").arg("devices").output() else {
        return Vec::new();
    };
    let text = String::from_utf8_lossy(&out.stdout);
    let mut list = Vec::new();
    for line in text.lines() {
        let Some(rest) = line.strip_prefix("Device ") else { continue };
        let mut parts = rest.splitn(2, ' ');
        if let (Some(mac), Some(name)) = (parts.next(), parts.next()) {
            let info = Command::new("bluetoothctl").args(["info", mac]).output().ok();
            let connected = info
                .as_ref()
                .is_some_and(|o| String::from_utf8_lossy(&o.stdout).contains("Connected: yes"));
            list.push(Device {
                name: name.trim().to_string(),
                id: mac.to_string(),
                kind: "Bluetooth",
                status: if connected { "Connected".to_string() } else { "Paired".to_string() },
            });
        }
    }
    list
}

fn local_ip() -> String {
    Command::new("hostname")
        .arg("-I")
        .output()
        .ok()
        .and_then(|o| String::from_utf8_lossy(&o.stdout).split_whitespace().next().map(|s| s.to_string()))
        .unwrap_or_else(|| "unavailable".to_string())
}

fn read_clipboard() -> String {
    Command::new("wl-paste")
        .arg("--no-newline")
        .output()
        .ok()
        .filter(|o| o.status.success())
        .map(|o| String::from_utf8_lossy(&o.stdout).to_string())
        .unwrap_or_default()
}

fn write_clipboard(text: &str) {
    if let Ok(mut child) = Command::new("wl-copy").stdin(std::process::Stdio::piped()).spawn() {
        if let Some(mut stdin) = child.stdin.take() {
            let _ = stdin.write_all(text.as_bytes());
        }
        let _ = child.wait();
    }
}

fn start_lan_listener(inbox: Arc<Mutex<SharedInbox>>) {
    thread::spawn(move || {
        let Ok(listener) = TcpListener::bind(("0.0.0.0", LAN_PORT)) else { return };
        for stream in listener.incoming().flatten() {
            let inbox_c = inbox.clone();
            thread::spawn(move || handle_peer(stream, inbox_c));
        }
    });
}

fn handle_peer(mut stream: TcpStream, inbox: Arc<Mutex<SharedInbox>>) {
    let mut header = [0u8; 4096];
    let Ok(n) = stream.read(&mut header) else { return };
    if n == 0 {
        return;
    }
    let data = &header[..n];
    let Some(nl) = data.iter().position(|&b| b == b'\n') else { return };
    let meta = String::from_utf8_lossy(&data[..nl]).to_string();
    let rest = &data[nl + 1..];

    if let Some(clip) = meta.strip_prefix("CLIP:") {
        let mut text = clip.to_string();
        if !rest.is_empty() {
            text.push('\n');
            text.push_str(&String::from_utf8_lossy(rest));
        }
        write_clipboard(&text);
        if let Ok(mut st) = inbox.lock() {
            st.clipboard = text;
        }
    } else if let Some(msg) = meta.strip_prefix("NOTIFY:") {
        let (title, body) = msg.split_once('|').unwrap_or(("Zenova Connect", msg));
        let _ = Command::new("notify-send").args([title, body]).spawn();
        if let Ok(mut st) = inbox.lock() {
            st.notifications.insert(0, (title.to_string(), body.to_string()));
            st.notifications.truncate(20);
        }
    } else if let Some(filename) = meta.strip_prefix("FILE:") {
        let safe_name = PathBuf::from(filename)
            .file_name()
            .map(|s| s.to_string_lossy().to_string())
            .unwrap_or_else(|| "received.bin".to_string());
        let dir = glib::user_special_dir(glib::UserDirectory::Downloads)
            .unwrap_or_else(|| glib::home_dir().join("Downloads"))
            .join("Zenova Connect");
        let _ = fs::create_dir_all(&dir);
        let dest = dir.join(&safe_name);
        if let Ok(mut file) = fs::File::create(&dest) {
            let _ = file.write_all(rest);
            let mut buf = [0u8; 16384];
            while let Ok(read) = stream.read(&mut buf) {
                if read == 0 {
                    break;
                }
                let _ = file.write_all(&buf[..read]);
            }
            if let Ok(mut st) = inbox.lock() {
                st.transfers.insert(0, (safe_name, "Saved".to_string()));
                st.transfers.truncate(20);
            }
        }
    }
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

    fn refresh_devices(self: &Rc<Self>) {
        while let Some(c) = self.device_list.first_child() {
            self.device_list.remove(&c);
        }
        let devices = self.devices.borrow().clone();
        let selected = self.selected.borrow().clone();
        if devices.is_empty() {
            self.device_list.append(&gtk::Label::builder().label("No paired devices yet.\nPair over Bluetooth or Wi-Fi.").wrap(true).xalign(0.0).margin_top(6).css_classes(["zcn-muted"]).build());
            self.header_title.set_text("No Device Selected");
            self.header_sub.set_text("Ready to pair via Bluetooth or Wi-Fi LAN");
            return;
        }
        for dev in devices {
            let active = selected.as_deref() == Some(dev.id.as_str());
            let row = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).spacing(10).css_classes(["zcn-dev"]).build();
            if active {
                row.add_css_class("zcn-dev-active");
                self.header_title.set_text(&dev.name);
                self.header_sub.set_text(&format!("{} · {}", dev.kind, dev.status));
            }
            let icon = if dev.kind == "Bluetooth" { "bluetooth-active-symbolic" } else { "smartphone-symbolic" };
            row.append(&gtk::Image::builder().icon_name(icon).pixel_size(18).build());
            let texts = gtk::Box::builder().orientation(gtk::Orientation::Vertical).hexpand(true).build();
            texts.append(&gtk::Label::builder().label(&dev.name).xalign(0.0).ellipsize(pango::EllipsizeMode::End).css_classes(["zcn-card-title"]).build());
            texts.append(&gtk::Label::builder().label(format!("{} · {}", dev.status, dev.kind)).xalign(0.0).css_classes(["zcn-sub"]).build());
            row.append(&texts);
            let btn = gtk::Button::builder().child(&row).has_frame(false).css_classes(["zcn-plain-btn"]).build();
            let a = self.clone();
            let id = dev.id.clone();
            btn.connect_clicked(move |_| {
                *a.selected.borrow_mut() = Some(id.clone());
                a.refresh_devices();
            });
            self.device_list.append(&btn);
        }
    }

    fn refresh_inbox(&self) {
        let Ok(st) = self.inbox.lock() else { return };
        if !st.clipboard.is_empty() {
            self.clip_label.set_text(&st.clipboard);
        }
        while let Some(c) = self.transfers_box.first_child() {
            self.transfers_box.remove(&c);
        }
        if st.transfers.is_empty() {
            self.transfers_box.append(&gtk::Label::builder().label("No recent transfers.").xalign(0.0).css_classes(["zcn-muted"]).build());
        } else {
            for (name, state) in &st.transfers {
                let row = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).spacing(8).css_classes(["zcn-item"]).build();
                row.append(&gtk::Image::from_icon_name("document-send-symbolic"));
                row.append(&gtk::Label::builder().label(name).xalign(0.0).hexpand(true).ellipsize(pango::EllipsizeMode::End).build());
                row.append(&gtk::Label::builder().label(state).css_classes(["zcn-pill"]).build());
                self.transfers_box.append(&row);
            }
        }
        self.notif_count.set_text(&st.notifications.len().to_string());
        while let Some(c) = self.notif_box.first_child() {
            self.notif_box.remove(&c);
        }
        if st.notifications.is_empty() {
            self.notif_box.append(&gtk::Label::builder().label("No notifications received.").xalign(0.0).css_classes(["zcn-muted"]).build());
        } else {
            for (title, body) in &st.notifications {
                let row = gtk::Box::builder().orientation(gtk::Orientation::Vertical).spacing(2).css_classes(["zcn-item"]).build();
                row.append(&gtk::Label::builder().label(title).xalign(0.0).css_classes(["zcn-card-title"]).build());
                row.append(&gtk::Label::builder().label(body).xalign(0.0).wrap(true).css_classes(["zcn-muted"]).build());
                self.notif_box.append(&row);
            }
        }
    }

    fn send_dialog(self: &Rc<Self>) {
        let entry = gtk::Entry::builder().placeholder_text("Peer IP (e.g. 192.168.1.42)").margin_top(14).margin_start(14).margin_end(14).build();
        let file_btn = gtk::Button::builder().label("Choose File & Send").margin_top(10).margin_bottom(14).margin_start(14).margin_end(14).css_classes(["zcn-primary"]).build();
        let bx = gtk::Box::builder().orientation(gtk::Orientation::Vertical).build();
        bx.append(&entry);
        bx.append(&file_btn);
        let dlg = gtk::Window::builder().title("Send File over Wi-Fi").modal(true).resizable(false).transient_for(&self.window).child(&bx).build();
        let (a, d) = (self.clone(), dlg.clone());
        file_btn.connect_clicked(move |_| {
            let ip = entry.text().trim().to_string();
            if ip.is_empty() {
                a.show_msg("Enter the target device's local IP address.");
                return;
            }
            let fd = gtk::FileDialog::builder().title("Select file to send").build();
            let (app2, d2) = (a.clone(), d.clone());
            fd.open(Some(&d), gio::Cancellable::NONE, move |res| {
                let Ok(file) = res else { return };
                let Some(path) = file.path() else { return };
                let name = path.file_name().map(|s| s.to_string_lossy().to_string()).unwrap_or_else(|| "file.bin".to_string());
                let inbox = app2.inbox.clone();
                let n2 = name.clone();
                let res_tx = glib::spawn_future_local(async move {
                    let ok = gio::spawn_blocking(move || -> bool {
                        let Ok(mut stream) = TcpStream::connect(format!("{ip}:{LAN_PORT}")) else { return false };
                        let Ok(bytes) = fs::read(&path) else { return false };
                        if stream.write_all(format!("FILE:{name}\n").as_bytes()).is_err() {
                            return false;
                        }
                        stream.write_all(&bytes).is_ok()
                    }).await.unwrap_or(false);
                    if let Ok(mut st) = inbox.lock() {
                        st.transfers.insert(0, (n2, if ok { "Delivered".to_string() } else { "Failed".to_string() }));
                    }
                    app2.refresh_inbox();
                    d2.close();
                });
                let _ = res_tx;
            });
        });
        dlg.present();
    }
}

const CSS: &str = r#"
window.zcn-win { background: #f7f7fa; color: #1d1d1f; }
.zcn-sidebar { background: #f0f0f4; border-right: 1px solid #e0e0e6; padding: 12px 10px; }
.zcn-heading { font-size: 11px; font-weight: 700; color: #86868b; margin: 10px 4px 4px; }
.zcn-dev { padding: 9px 10px; border-radius: 10px; }
.zcn-dev-active { background: #0a74da; color: #ffffff; }
.zcn-plain-btn { padding: 0; }
.zcn-sub { font-size: 11px; opacity: 0.78; }
.zcn-action-btn { padding: 6px 8px; border-radius: 8px; font-size: 12.5px; }
.zcn-status-card { background: #ffffff; border: 1px solid #e2e2e8; border-radius: 10px; padding: 10px; font-size: 11.5px; }
.zcn-content { padding: 20px 24px; }
.zcn-card { background: #ffffff; border: 1px solid #e4e4ea; border-radius: 14px; padding: 16px; }
.zcn-card-title { font-size: 13.5px; font-weight: 700; }
.zcn-muted { font-size: 12px; color: #71717a; }
.zcn-primary { background: #0a74da; color: #ffffff; border: none; border-radius: 8px; padding: 7px 14px; font-weight: 650; }
.zcn-pill { background: #e8f1fd; color: #0a74da; border-radius: 99px; padding: 2px 10px; font-size: 11px; font-weight: 650; }
.zcn-item { background: #f6f6f9; border: 1px solid #e8e8ee; border-radius: 10px; padding: 10px 12px; }
.zcn-clip { background: #f5f5f8; border: 1px solid #e5e5eb; border-radius: 9px; padding: 10px; font-family: monospace; font-size: 12px; }

window.zcn-win.zenova-dark { background: #1c1c20; color: #f0f0f3; }
.zenova-dark .zcn-sidebar { background: #242429; border-right-color: #36363e; }
.zenova-dark .zcn-card, .zenova-dark .zcn-status-card { background: #27272d; border-color: #3a3a43; }
.zenova-dark .zcn-item, .zenova-dark .zcn-clip { background: #2f2f36; border-color: #41414b; }
.zenova-dark .zcn-muted { color: #a0a0aa; }
"#;

fn build(application: &gtk::Application) {
    let inbox = Arc::new(Mutex::new(SharedInbox::default()));
    start_lan_listener(inbox.clone());

    let pair_btn = gtk::Button::builder().label("+ Pair").build();
    let side_top = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).build();
    side_top.append(&gtk::Label::builder().label("My Devices").hexpand(true).xalign(0.0).css_classes(["zcn-heading"]).build());
    side_top.append(&pair_btn);
    let device_list = gtk::Box::builder().orientation(gtk::Orientation::Vertical).spacing(4).build();

    let browse_btn = gtk::Button::builder().label("Browse Phone Storage").has_frame(false).css_classes(["zcn-action-btn"]).halign(gtk::Align::Start).build();
    let refresh_btn = gtk::Button::builder().label("Refresh Bluetooth").has_frame(false).css_classes(["zcn-action-btn"]).halign(gtk::Align::Start).build();

    let ip_str = local_ip();
    let status_card = gtk::Box::builder().orientation(gtk::Orientation::Vertical).spacing(2).css_classes(["zcn-status-card"]).build();
    status_card.append(&gtk::Label::builder().label("Wi-Fi LAN Active").xalign(0.0).css_classes(["zcn-card-title"]).build());
    status_card.append(&gtk::Label::builder().label(format!("{ip_str}:{LAN_PORT}")).xalign(0.0).css_classes(["zcn-muted"]).build());

    let sidebar = gtk::Box::builder().orientation(gtk::Orientation::Vertical).spacing(6).css_classes(["zcn-sidebar"]).width_request(230).build();
    sidebar.append(&side_top);
    sidebar.append(&device_list);
    sidebar.append(&gtk::Label::builder().label("Quick Actions").xalign(0.0).css_classes(["zcn-heading"]).build());
    sidebar.append(&refresh_btn);
    sidebar.append(&browse_btn);
    sidebar.append(&gtk::Box::builder().vexpand(true).build());
    sidebar.append(&status_card);

    let header_title = gtk::Label::builder().label("Zenova Connect").xalign(0.0).css_classes(["zcn-card-title"]).build();
    let header_sub = gtk::Label::builder().label("Wi-Fi LAN & Bluetooth companion").xalign(0.0).css_classes(["zcn-muted"]).build();
    let ht = gtk::Box::builder().orientation(gtk::Orientation::Vertical).hexpand(true).build();
    ht.append(&header_title);
    ht.append(&header_sub);
    let send_btn = gtk::Button::builder().label("Send File").css_classes(["zcn-primary"]).valign(gtk::Align::Center).build();
    let dev_card = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).spacing(12).css_classes(["zcn-card"]).build();
    dev_card.append(&gtk::Image::builder().icon_name("smartphone-symbolic").pixel_size(28).build());
    dev_card.append(&ht);
    dev_card.append(&send_btn);

    let clip_label = gtk::Label::builder().label("No shared clipboard content yet.").xalign(0.0).wrap(true).css_classes(["zcn-clip"]).build();
    let copy_btn = gtk::Button::builder().label("Copy to Desktop").build();
    let pull_btn = gtk::Button::builder().label("Read Desktop").build();
    let clip_btns = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).spacing(8).build();
    clip_btns.append(&copy_btn);
    clip_btns.append(&pull_btn);
    let clip_card = gtk::Box::builder().orientation(gtk::Orientation::Vertical).spacing(10).hexpand(true).css_classes(["zcn-card"]).build();
    let clip_head = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).build();
    clip_head.append(&gtk::Label::builder().label("Shared Clipboard").xalign(0.0).hexpand(true).css_classes(["zcn-card-title"]).build());
    clip_head.append(&gtk::Label::builder().label("LAN Ready").css_classes(["zcn-pill"]).build());
    clip_card.append(&clip_head);
    clip_card.append(&clip_label);
    clip_card.append(&clip_btns);

    let transfers_box = gtk::Box::builder().orientation(gtk::Orientation::Vertical).spacing(6).build();
    let tx_card = gtk::Box::builder().orientation(gtk::Orientation::Vertical).spacing(10).hexpand(true).css_classes(["zcn-card"]).build();
    tx_card.append(&gtk::Label::builder().label("File Transfers").xalign(0.0).css_classes(["zcn-card-title"]).build());
    tx_card.append(&transfers_box);

    let mid = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).spacing(14).homogeneous(true).build();
    mid.append(&clip_card);
    mid.append(&tx_card);

    let notif_count = gtk::Label::builder().label("0").css_classes(["zcn-pill"]).build();
    let clear_btn = gtk::Button::builder().label("Clear All").has_frame(false).build();
    let n_head = gtk::Box::builder().orientation(gtk::Orientation::Horizontal).spacing(8).build();
    n_head.append(&gtk::Label::builder().label("Phone Notifications").xalign(0.0).css_classes(["zcn-card-title"]).build());
    n_head.append(&notif_count);
    n_head.append(&gtk::Box::builder().hexpand(true).build());
    n_head.append(&clear_btn);
    let notif_box = gtk::Box::builder().orientation(gtk::Orientation::Vertical).spacing(6).build();

    let content = gtk::Box::builder().orientation(gtk::Orientation::Vertical).spacing(16).css_classes(["zcn-content"]).build();
    content.append(&dev_card);
    content.append(&mid);
    content.append(&n_head);
    content.append(&notif_box);

    let split = gtk::Paned::builder().start_child(&sidebar).end_child(&gtk::ScrolledWindow::builder().child(&content).build()).position(230).shrink_start_child(false).build();
    let header = gtk::HeaderBar::builder().decoration_layout("close,minimize,maximize:").title_widget(&gtk::Label::new(Some("Zenova Connect"))).build();
    let window = gtk::ApplicationWindow::builder()
        .application(application)
        .title("Zenova Connect")
        .default_width(1020)
        .default_height(640)
        .css_classes(["zcn-win"])
        .child(&split)
        .build();
    window.set_titlebar(Some(&header));

    let css = gtk::CssProvider::new();
    css.load_from_string(CSS);
    gtk::style_context_add_provider_for_display(&gdk::Display::default().unwrap(), &css, gtk::STYLE_PROVIDER_PRIORITY_APPLICATION);
    sync_theme(&window);

    let initial_devices = bt_devices();
    let initial_sel = initial_devices.first().map(|d| d.id.clone());
    let app = Rc::new(App {
        window,
        devices: RefCell::new(initial_devices),
        selected: RefCell::new(initial_sel),
        device_list,
        header_title,
        header_sub,
        clip_label,
        transfers_box,
        notif_box,
        notif_count,
        inbox,
    });

    let a = app.clone();
    refresh_btn.connect_clicked(move |_| {
        let list = bt_devices();
        *a.selected.borrow_mut() = list.first().map(|d| d.id.clone());
        *a.devices.borrow_mut() = list;
        a.refresh_devices();
    });
    pair_btn.connect_clicked(|_| {
        let _ = Command::new("blueman-manager").spawn();
    });
    browse_btn.connect_clicked(|_| {
        let _ = Command::new("zenova-files").arg("network:///").spawn();
    });
    let a = app.clone();
    send_btn.connect_clicked(move |_| a.send_dialog());
    let a = app.clone();
    copy_btn.connect_clicked(move |_| {
        let text = a.clip_label.text().to_string();
        if !text.is_empty() {
            write_clipboard(&text);
        }
    });
    let a = app.clone();
    pull_btn.connect_clicked(move |_| {
        let text = read_clipboard();
        if !text.is_empty() {
            a.clip_label.set_text(&text);
        }
    });
    let a = app.clone();
    clear_btn.connect_clicked(move |_| {
        if let Ok(mut st) = a.inbox.lock() {
            st.notifications.clear();
        }
        a.refresh_inbox();
    });

    let a = app.clone();
    glib::timeout_add_local(std::time::Duration::from_secs(2), move || {
        a.refresh_inbox();
        glib::ControlFlow::Continue
    });

    app.refresh_devices();
    app.refresh_inbox();
    app.window.present();
}

fn main() -> glib::ExitCode {
    let app = gtk::Application::builder().application_id("org.zenova.Connect").build();
    app.connect_activate(build);
    app.run()
}
