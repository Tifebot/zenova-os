//! Merged title bar: the window buttons live inside the app's own layout.
use gtk::prelude::*;

/// Removes the separate title bar and returns a draggable strip holding the window buttons.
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
