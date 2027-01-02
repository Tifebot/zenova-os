"""Shared GTK layout for Zenova Calendar and Backup."""
import os
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk

CSS = b"""
window.product { background: #14171d; color: #e2e4ed; }
.product headerbar { background: #101319; color: #e2e4ed; }
.product .sidebar { background: #101319; border-right: 1px solid #474c58; padding: 16px; }
.product .nav { background: transparent; color: #c7ccdb; border: none; border-radius: 12px; padding: 9px 12px; }
.product .nav.active { background: #3b6fe8; color: white; }
.product .nav label { color: inherit; }
.product .side-detail { padding: 10px 0; }
.product .side-detail checkbutton { font-size: 12px; }
.product .daycell { background: #1e2128; border: 1px solid #474c58; padding: 8px; }
.product .daycell.today { background: #222c43; }
.product .daycell button { padding: 5px; font-size: 12px; }
.product .event { background: #292d35; color: #e2e4ed; border-radius: 10px; border: none; border-left: 4px solid #3b6fe8; }
.product .event.green { border-left-color: #24c36a; }
.product .event.peach { border-left-color: #ffba91; }
.product .event.purple { border-left-color: #b293ff; }
.product .event.red { border-left-color: #f47c86; }
.product .event label { color: inherit; }
.product .metric { padding: 16px; }
.product .light .daycell, .product.light .daycell { background: white; }
.product .card { background: #1e2128; border: 1px solid #474c58; border-radius: 20px; padding: 20px; }
.product .heading { font-size: 26px; font-weight: 600; }
.product .subheading { font-size: 17px; font-weight: 600; }
.product .muted { color: #bfc5d4; font-size: 12px; }
.product .kicker { color: #b3c5ff; font: 11px monospace; }
.product .primary { background: #3b6fe8; color: white; border-radius: 99px; padding: 8px 18px; }
.product .back-button {
  background: transparent;
  color: #0a84ff;
  border: none;
  box-shadow: none;
  border-radius: 7px;
  padding: 3px 5px;
  min-height: 0;
  min-width: 0;
}
.product .back-button:hover {
  background: alpha(#0a84ff, 0.09);
  color: #0071e3;
}
.product.light .back-button { color: #007aff; }
.product.light .back-button:hover { background: alpha(#007aff, 0.09); }
.product .body { padding: 24px; }
.product .line { border-bottom: 1px solid #474c58; padding: 8px 0; }
.product.light, .product.light .body { background: #faf8ff; color: #191b23; }
.product.light .sidebar { background: #ededf0; color: #191b23; }
.product.light .card { background: white; color: #191b23; border-color: #d8d8dc; }
.product.light .muted, .product.light .kicker, .product.light .nav { color: #424654; }
.product.light .nav.active { color: white; }
.product:not(.light) button:not(.nav):not(.primary) { background: #272b35; color: #e4e6ee; border: 1px solid #3c4150; border-radius: 99px; padding: 6px 14px; }
.product:not(.light) entry { background: #1d2028; color: #e4e6ee; }
.product button { transition: background-color 150ms ease, border-color 150ms ease, box-shadow 150ms ease; }
.product button:hover { border-color: #8ab4ff; box-shadow: 0 2px 9px alpha(#1d4ed8, 0.12); }
.product button:active { background: alpha(#0a84ff, 0.16); box-shadow: inset 0 1px 3px alpha(#000000, 0.18); }
.product button.primary:active { background: #005fc7; }
.product button:focus-visible { outline: 2px solid #0a84ff; outline-offset: 2px; }
.product button:disabled { opacity: 0.55; }
.product button.card { transition: background-color 160ms ease, border-color 160ms ease, box-shadow 160ms ease; }
.product button.card:hover { border-color: #8ab4ff; box-shadow: 0 5px 18px alpha(#1d4ed8, 0.14); }
.product button.card:active { box-shadow: inset 0 1px 4px alpha(#000000, 0.16); }
.product .nav { transition: background-color 150ms ease, color 150ms ease; }
.product .nav:hover { background: alpha(#0a84ff, 0.09); }
.product.light button:not(.nav) { transition: background-color 150ms ease, border-color 150ms ease, box-shadow 150ms ease; }
.product.light button:not(.nav):hover { border-color: #a8c7fa; box-shadow: 0 2px 10px alpha(#1d4ed8, 0.10); }
.product.light button.primary:hover { background: #0068d8; }
.product.light button.primary:active { background: #0057b8; }
.product entry { transition: border-color 150ms ease, box-shadow 150ms ease; }
.product entry:focus { border-color: #0a84ff; box-shadow: 0 0 0 3px alpha(#0a84ff, 0.15); }
"""


def label(text, css=None):
    w = Gtk.Label(label=str(text), xalign=0, wrap=True)
    if css:
        w.add_css_class(css)
    return w


def box(vertical=True, spacing=12):
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL, spacing=spacing)


def card():
    w = box()
    w.add_css_class("card")
    return w


def button(text, action, primary=False):
    w = Gtk.Button(label=text)
    if primary:
        w.add_css_class("primary")
    w.connect("clicked", lambda *_: action())
    return w


def clear(w):
    while child := w.get_first_child():
        w.remove(child)


class Product(Gtk.Application):
    def __init__(self, name, logo, pages):
        super().__init__(application_id="org.zenova." + name)
        self.name, self.logo, self.pages = name, logo, pages
        self.page_name = pages[0]
        self.window = None

    def do_activate(self):
        if self.window:
            self.window.present()
            return
        self.window = Gtk.ApplicationWindow(application=self, title="Zenova " + self.name)
        self.window.add_css_class("product")
        self.window.set_default_size(1080, 730)
        self.window.set_size_request(680, 480)
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.iface = Gio.Settings.new("org.gnome.desktop.interface")
        def theme(*_):
            if self.iface.get_string("color-scheme") != "prefer-dark":
                self.window.add_css_class("light")
            else:
                self.window.remove_css_class("light")
        theme()
        self.iface.connect("changed::color-scheme", theme)
        self.window.set_titlebar(Gtk.HeaderBar())
        shell = box(False, 0)
        side = box(spacing=5)
        side.add_css_class("sidebar")
        side.set_size_request(220, -1)
        brand = box(False, 8)
        from pathlib import Path
        path = Path(os.environ.get("ZENOVA_APP_ASSETS", Path(__file__).resolve().parents[2] / "share/zenova/ui")) / self.logo
        if path.exists():
            from gi.repository import GdkPixbuf
            brand.append(Gtk.Image.new_from_pixbuf(GdkPixbuf.Pixbuf.new_from_file_at_scale(str(path), 36, 36, True)))
        brand.append(label(self.name, "subheading"))
        side.append(brand)
        side.append(Gtk.Separator())
        self.nav = {}
        for page in self.pages:
            b = button("", lambda p=page: self.show_page(p))
            content = box(False, 10)
            icons = {"Overview": "security-high-symbolic", "Snapshots": "document-open-recent-symbolic",
                     "System Recovery": "system-reboot-symbolic", "Destinations": "folder-remote-symbolic",
                     "Week & Day": "x-office-calendar-symbolic", "Reminders": "alarm-symbolic",
                     "Desktop Integration": "preferences-desktop-symbolic"}
            content.append(Gtk.Image.new_from_icon_name(icons.get(page, "view-grid-symbolic")))
            content.append(label(page))
            b.set_child(content)
            b.set_halign(Gtk.Align.FILL)
            b.add_css_class("nav")
            self.nav[page] = b
            side.append(b)
        self.side_detail = box(spacing=6)
        self.side_detail.add_css_class("side-detail")
        side.append(self.side_detail)
        side_scroll = Gtk.ScrolledWindow()
        side_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        side_scroll.set_child(side)
        shell.append(side_scroll)
        scroll = Gtk.ScrolledWindow(hexpand=True, vexpand=True)
        self.body = box(spacing=18)
        self.body.add_css_class("body")
        self.body.set_valign(Gtk.Align.START)
        scroll.set_child(self.body)
        shell.append(scroll)
        self.window.set_child(shell)
        self.show_page(self.page_name)
        self.window.present()

    def show_page(self, name):
        self.page_name = name
        for key, b in self.nav.items():
            if key == name:
                b.add_css_class("active")
            else:
                b.remove_css_class("active")
        clear(self.body)
        clear(self.side_detail)
        self.sidebar_extra()
        self.render(name)

    def heading(self, title, subtitle, actions=()):
        row = box(False)
        text = box(spacing=2)
        text.set_hexpand(True)
        text.append(label(title, "heading"))
        text.append(label(subtitle, "muted"))
        row.append(text)
        for title, action in actions:
            row.append(button(title, action, True))
        self.body.append(row)

    def message(self, text):
        dialog = Gtk.AlertDialog(message=text)
        dialog.show(self.window)

    def confirm(self, title, detail, action):
        dialog = Gtk.AlertDialog(message=title, detail=detail)
        dialog.set_buttons(["Cancel", "Continue"])
        dialog.set_cancel_button(0)
        def done(d, result):
            try:
                if d.choose_finish(result) == 1:
                    action()
            except GLib.Error:
                pass
        dialog.choose(self.window, None, done)

    def sidebar_extra(self):
        pass

    def render(self, name):
        raise NotImplementedError


def entry(value="", placeholder=""):
    field = Gtk.Entry(text=str(value), placeholder_text=placeholder)
    field.set_hexpand(True)
    return field


def choice(options, value=None):
    field = Gtk.ComboBoxText()
    for option in options:
        field.append_text(str(option))
    field.set_active(options.index(value) if value in options else 0)
    return field


def form(parent, title, fields, submit):
    """Show a non-blocking form. Keep it open when validation fails."""
    dialog = Gtk.Dialog(title=title, transient_for=parent, modal=True)
    dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
    dialog.add_button("Save", Gtk.ResponseType.OK)
    dialog.set_default_size(460, -1)
    outer = dialog.get_content_area()
    scroll = Gtk.ScrolledWindow(propagate_natural_height=True, max_content_height=520)
    scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    content = box(spacing=12)
    scroll.set_child(content)
    outer.append(scroll)
    content.set_spacing(12)
    content.set_margin_start(20)
    content.set_margin_end(20)
    content.set_margin_top(16)
    content.set_margin_bottom(16)
    for name, field in fields:
        content.append(label(name, "muted"))
        content.append(field)
    error = label("")
    content.append(error)
    def response(d, result):
        if result == Gtk.ResponseType.APPLY:
            return
        if result == Gtk.ResponseType.OK:
            try:
                submit()
            except (ValueError, KeyError, OSError, RuntimeError) as exc:
                error.set_text(str(exc))
                return
        d.destroy()
    dialog.connect("response", response)
    dialog.present()
    return dialog


def choose_file(parent, title, mode, callback, filename=None):
    dialog = Gtk.FileDialog(title=title)
    if filename:
        dialog.set_initial_name(filename)
    method = {"folder": "select_folder", "open": "open", "save": "save"}[mode]
    def done(d, result):
        try:
            file = getattr(d, method + "_finish")(result)
            path = file.get_path()
            if path:
                callback(path)
        except GLib.Error:
            pass
    getattr(dialog, method)(parent, None, done)


def background(work, done):
    import threading
    def run():
        try:
            value, error = work(), None
        except Exception as exc:
            value, error = None, str(exc)
        def deliver():
            done(value, error)
            return GLib.SOURCE_REMOVE
        GLib.idle_add(deliver)
    threading.Thread(target=run, daemon=True).start()


def enable_timer(name):
    import subprocess
    result = subprocess.run(["systemctl", "--user", "enable", "--now", name],
                            capture_output=True, text=True, timeout=20)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "Could not enable the background timer.")
