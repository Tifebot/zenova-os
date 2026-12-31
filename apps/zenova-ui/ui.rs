// Shared GTK presentation for the Zenova desktop applications.
use gtk::{gdk, gio, glib, prelude::*};

pub const CSS: &str = include_str!("theme.css");

pub fn picture(name: &str, size: i32) -> gtk::Picture {
    let bytes: &[u8] = match name {
        "music-logo" => include_bytes!("assets/music-logo.png"),
        "store-logo" => include_bytes!("assets/store-logo.png"),
        "notes-logo" => include_bytes!("assets/notes-logo.png"),
        "code-logo" => include_bytes!("assets/code-logo.png"),
        "settings-logo" => include_bytes!("assets/settings-logo.png"),
        "avatar" => include_bytes!("assets/avatar.png"),
        "midnight" => include_bytes!("assets/midnight.png"),
        "velvet" => include_bytes!("assets/velvet.png"),
        "kinetic" => include_bytes!("assets/kinetic.png"),
        "solstice" => include_bytes!("assets/solstice.png"),
        "studio" => include_bytes!("assets/studio.png"),
        "vector" => include_bytes!("assets/vector.png"),
        "term" => include_bytes!("assets/term.png"),
        "aether" => include_bytes!("assets/aether.png"),
        _ => include_bytes!("assets/music-logo.png"),
    };
    let texture = gdk::Texture::from_bytes(&glib::Bytes::from_static(bytes)).expect("bundled PNG");
    let pic = gtk::Picture::for_paintable(&texture);
    pic.set_content_fit(gtk::ContentFit::Cover);
    pic.set_size_request(size, size);
    pic.add_css_class("zu-picture");
    pic
}

pub fn identity(title: &str, logo: &str) -> gtk::Box {
    let row = gtk::Box::new(gtk::Orientation::Horizontal, 10);
    row.add_css_class("zu-identity");
    row.append(&picture(logo, 40));
    let label = gtk::Label::new(Some(title));
    label.add_css_class("zu-brand");
    row.append(&label);
    row
}

pub fn heading(text: &str) -> gtk::Label {
    let label = gtk::Label::new(Some(text));
    label.set_xalign(0.0);
    label.add_css_class("zu-heading");
    label
}

pub fn header(title: &str) -> gtk::HeaderBar {
    let label = gtk::Label::new(Some(&format!("ZENOVA OS  •  {title}")));
    label.add_css_class("zu-header-label");
    gtk::HeaderBar::builder().decoration_layout("close,minimize,maximize:").title_widget(&label).build()
}

pub fn install_css(window: &gtk::ApplicationWindow, local: &str) {
    let css = gtk::CssProvider::new();
    css.load_from_string(&format!("{local}\n{CSS}"));
    gtk::style_context_add_provider_for_display(&gdk::Display::default().unwrap(), &css, gtk::STYLE_PROVIDER_PRIORITY_APPLICATION);
    window.add_css_class("zu-window");
    let settings = gio::Settings::new("org.gnome.desktop.interface");
    let apply = |w: &gtk::ApplicationWindow, s: &gio::Settings| {
        // Light unless the user asks for dark; Code is an editor and stays dark.
        let light = s.string("color-scheme") != "prefer-dark" && !w.has_css_class("zu-always-dark");
        if let Some(gtk_settings) = gtk::Settings::default() {
            gtk_settings.set_gtk_application_prefer_dark_theme(!light);
        }
        if light {
            w.add_css_class("zu-light");
        } else {
            w.remove_css_class("zu-light");
        }
    };
    apply(window, &settings);
    let w = window.clone();
    settings.connect_changed(Some("color-scheme"), move |s, _| apply(&w, s));
}

pub fn nav_button(label: &str, icon: &str, active: bool) -> gtk::Button {
    let row = gtk::Box::new(gtk::Orientation::Horizontal, 10);
    let image = gtk::Image::from_icon_name(icon);
    image.set_pixel_size(18);
    row.append(&image);
    let text = gtk::Label::new(Some(label));
    text.set_xalign(0.0);
    text.set_hexpand(true);
    row.append(&text);
    let button = gtk::Button::builder().child(&row).has_frame(false).css_classes(["zu-nav"]).build();
    if active { button.add_css_class("zu-active"); }
    button
}

/// Merge the title bar into the window: returns a draggable strip holding the window buttons.
pub fn merged_titlebar(window: &gtk::ApplicationWindow) -> gtk::WindowHandle {
    let hidden = gtk::Box::new(gtk::Orientation::Horizontal, 0);
    hidden.set_visible(false);
    window.set_titlebar(Some(&hidden));
    let controls = gtk::WindowControls::new(gtk::PackType::Start);
    controls.set_decoration_layout(Some("close,minimize,maximize:"));
    controls.set_halign(gtk::Align::Start);
    let handle = gtk::WindowHandle::new();
    handle.set_child(Some(&controls));
    handle
}
