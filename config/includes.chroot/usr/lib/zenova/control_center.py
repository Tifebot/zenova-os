#!/usr/bin/python3
"""Zenova Control Center: lightweight GTK4 settings and system overview."""
from __future__ import annotations
import os
import platform
import shutil
import subprocess
from pathlib import Path

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango


import grp
import pwd
import socket

CSS = b"""
window.zs-win { background: #14171d; color: #e2e4ed; }
headerbar { background: #101319; color: #e2e4ed; border-bottom: 1px solid #474c58; box-shadow: none; }
.navigation { background: #101319; padding: 12px 10px; border-right: 1px solid #474c58; }
.nav-version { color: #b3c5ff; font: 11px monospace; padding: 0 6px 4px; }
.account-card { background: transparent; border: none; border-radius: 12px; padding: 10px; color: #e2e4ed; }
.account-card:hover, .nav-button:hover { background: #292d35; }
.account-card:checked, .nav-button:checked { background: #3b6fe8; color: white; }
.account-name { font-size: 15px; font-weight: 650; }
.account-subtitle, .page-subtitle, .muted, .topbar-hint, .nav-status { color: #c1c6d4; font-size: 12px; }
.nav-section { color: #c1c6d4; font: 11px monospace; padding: 12px 8px 4px; }
.nav-button { color: #c7ccdb; background: transparent; border: none; box-shadow: none; border-radius: 12px; padding: 7px 10px; font-size: 14px; font-weight: 600; }
.nav-badge { background: transparent; color: #c7ccdb; min-width: 18px; min-height: 18px; }
.main-area, .topbar { background: #14171d; }
.topbar { border-bottom: 1px solid #474c58; padding: 8px 24px; }
.topbar-title { color: #e2e4ed; font-size: 15px; font-weight: 650; }
.navigation-arrow { background: transparent; border: 0; color: #c1c6d4; }
.content { padding: 28px 48px; }
.page-title { font-size: 30px; font-weight: 600; color: #e2e4ed; }
.metric, .hero-title { font-size: 17px; font-weight: 600; color: #e2e4ed; }
.panel, .hero-card, .group-card { background: #1e2128; border: 1px solid #474c58; border-radius: 20px; padding: 16px 20px; }
.group-row, .group-row-last { padding: 12px 18px; border-bottom: 1px solid #474c58; }
.row-key { font-size: 15px; font-weight: 600; }
.row-val, .card-label { color: #b3c5ff; font: 11px monospace; }
.action, switch:checked, scale highlight { background: #3b6fe8; color: white; }
.action, .theme-choice, .danger-btn { border-radius: 99px; padding: 7px 16px; }
.theme-choice:checked { background: #3b6fe8; color: white; }
entry, searchentry { background: #1e2128; color: #e2e4ed; border: 1px solid #474c58; border-radius: 12px; }
.settings-row { padding: 13px 20px; border-bottom: 1px solid #474c58; }
.settings-group { background: #1e2128; border: 1px solid #474c58; border-radius: 20px; }
.settings-group-title { font-size: 16px; font-weight: 600; color: #c1c6d4; }
.settings-kicker { color: #b3c5ff; font: 11px monospace; }
.settings-brand { font-size: 18px; font-weight: 700; padding: 5px 6px; }
scrolledwindow { background: transparent; }
window.zenova-light, window.zenova-light .main-area, window.zenova-light .topbar { background: #faf8ff; color: #191b23; }
.zenova-light .navigation, .zenova-light .panel, .zenova-light .hero-card, .zenova-light .group-card, .zenova-light .settings-group { background: #f3f3fd; color: #191b23; }
.zenova-light .nav-button, .zenova-light .account-card, .zenova-light .page-title, .zenova-light .metric, .zenova-light .topbar-title, .zenova-light .page-subtitle, .zenova-light .muted { color: #252a38; }
.zenova-light .nav-button:checked { color: white; }
"""


def os_version_id() -> str:
    for path in ("/etc/zenova-release", "/etc/os-release"):
        try:
            for line in Path(path).read_text().splitlines():
                if line.startswith("VERSION_ID="):
                    return line.split("=", 1)[1].strip().strip('"')
        except OSError:
            pass
    return "0.1"


def cpu_summary() -> str:
    model = platform.processor() or platform.machine()
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                model = line.split(":", 1)[1].strip()
                break
    except OSError:
        pass
    mem = ""
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                kb = int(line.split()[1])
                mem = f" · {round(kb / 1024 / 1024)} GB"
                break
    except (OSError, ValueError):
        pass
    return f"{model}{mem}"


def real_user_info() -> tuple[str, str]:
    pw = pwd.getpwuid(os.getuid())
    full = (pw.pw_gecos.split(",")[0] or pw.pw_name).strip()
    role = "Standard"
    try:
        sudo_members = set(grp.getgrnam("sudo").gr_mem)
        if pw.pw_name in sudo_members or os.getuid() == 0:
            role = "Admin"
    except KeyError:
        pass
    return full, f"Local Account · {role}"


def radio_state(kind: str) -> str:
    try:
        out = subprocess.run(["nmcli", "radio", kind], capture_output=True, text=True, timeout=2, check=False).stdout.strip().lower()
        if out == "enabled":
            return "On"
        if out == "disabled":
            return "Off"
    except (OSError, subprocess.TimeoutExpired):
        pass
    if kind == "bluetooth":
        try:
            out = subprocess.run(["rfkill", "list", "bluetooth"], capture_output=True, text=True, timeout=2, check=False).stdout.lower()
            if "soft blocked: yes" in out:
                return "Off"
            if "soft blocked: no" in out:
                return "On"
        except (OSError, subprocess.TimeoutExpired):
            pass
    return ""


def active_user_daemons() -> int:
    try:
        out = subprocess.run(
            ["systemctl", "--user", "list-units", "--type=service", "--state=active", "--no-legend"],
            capture_output=True, text=True, timeout=3, check=False,
        ).stdout
        return len([l for l in out.splitlines() if l.strip()])
    except (OSError, subprocess.TimeoutExpired):
        return 0


def read_mem_gib() -> str:
    try:
        values = {}
        for line in Path("/proc/meminfo").read_text().splitlines():
            key, value = line.split(":", 1)
            values[key] = int(value.strip().split()[0])
        total = values["MemTotal"] / 1024 / 1024
        available = values.get("MemAvailable", values["MemFree"]) / 1024 / 1024
        return f"{available:.1f} / {total:.1f} GiB available"
    except (OSError, KeyError, ValueError):
        return "Unavailable"


def os_name() -> str:
    try:
        for line in Path("/etc/os-release").read_text().splitlines():
            if line.startswith("PRETTY_NAME="):
                return line.split("=", 1)[1].strip().strip('"')
    except OSError:
        pass
    return "Zenova development image"


def service_state(service: str) -> str:
    try:
        result = subprocess.run(
            ["systemctl", "is-active", service],
            capture_output=True, text=True, timeout=3, check=False,
        )
        return result.stdout.strip() or "unknown"
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"


def launch(command: list[str]) -> None:
    try:
        subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        pass


import settings_pages
from update_manager import ZenovaUpdater


# Light look from design/systemsettings.png
DESIGN_CSS = b"""
.navigation .nav-button { min-height: 24px; padding: 4px 8px; margin: 0; border-radius: 6px; font-size: 13px; }
.nav-badge { min-width: 22px; min-height: 22px; border-radius: 6px; }
.nav-badge image { color: #ffffff; }
.c-blue { background: #0064d2; } .c-grey { background: #636366; } .c-indigo { background: #3634a3; }
.c-red { background: #c82a2a; } .c-orange { background: #b25000; } .c-teal { background: #0071a4; }
.zenova-light, .zenova-light .content { background: #f4f3f8; color: #1d1d1f; }
.zenova-light .navigation { background: #ededf0; border-right: 1px solid #d8d8dc; }
.zenova-light .nav-button, .zenova-light .account-card { color: #1d1d1f; font-weight: 500; }
.zenova-light .nav-button:hover, .zenova-light .account-card:hover { background: #e2e2e7; }
.zenova-light .nav-button:checked, .zenova-light .account-card:checked { background: #005cb8; color: #ffffff; }
.zenova-light .panel, .zenova-light .hero-card, .zenova-light .group-card, .zenova-light .settings-group {
  background: #ffffff; color: #1d1d1f; border: 1px solid #d8d8dc; border-radius: 10px; }
.zenova-light .page-subtitle, .zenova-light .muted, .zenova-light .nav-section, .zenova-light .account-subtitle,
.zenova-light .nav-status { color: #6e6e73; }
.zenova-light .nav-button:checked .nav-status { color: #ffffff; }
.zenova-light entry { background: #e5e5ea; color: #1d1d1f; border: 1px solid #d8d8dc; }
.nav-badge image { min-width: 22px; }
.hero-icon { background: #d9e4ff; border-radius: 10px; min-width: 56px; min-height: 56px; }
.zenova-light .hero-title, .zenova-light .row-title, .zenova-light .metric { color: #1d1d1f; }
.zenova-light .mono-value, .zenova-light .info-value, .zenova-light .value { color: #6e6e73; }
.zenova-light .version-pill { background: #d9e4ff; color: #001a43; border-radius: 99px; padding: 1px 8px; }
.zenova-light .row-val, .zenova-light .card-label, .zenova-light .settings-kicker, .zenova-light .nav-version { color: #6e6e73; }
"""


GROUP_CSS = b"""
.zs-group { background: #1e2128; border: 1px solid #474c58; border-radius: 10px; }
.zs-group > .panel, .zs-group > .card { background: transparent; border: none; border-bottom: 1px solid #474c58;
  border-radius: 0; margin: 0; padding: 9px 14px; box-shadow: none; }
.zs-group > :last-child { border-bottom: none; }
.zenova-light .zs-group { background: #ffffff; border-color: #d8d8dc; }
.zenova-light stack, .zenova-light stack viewport { background: #f4f3f8; }
.zenova-light .zs-group > .panel, .zenova-light .zs-group > .card { background: transparent; color: #1d1d1f;
  border: none; border-bottom: 1px solid #e3e3e8; border-radius: 0; }
.zenova-light .zs-group > :last-child { border-bottom: none; }
"""


# macOS System Settings proportions and neutral colours; follows the system light/dark setting.
FINAL_CSS = b"""
/* Final System Settings polish: bright white content, quiet sidebar and coloured app-style icons. */
.zenova-light .content, .zenova-light stack, .zenova-light stack viewport,
.zenova-light stack scrolledwindow { background: #ffffff; color: #1d1d1f; }
.zenova-light .navigation { background: #f1f1f3; border-right: 1px solid #dedee2; }
.zenova-light .topbar { background: #ffffff; border-bottom: 1px solid #ededf0; }
.zenova-light .zs-group, .zenova-light .group-card, .zenova-light .settings-group {
  background: #ffffff; border: 1px solid #e5e5e9; border-radius: 10px; }
.zenova-light .content .group-row, .zenova-light .content .group-row-last,
.zenova-light .content .settings-row { background: transparent; border-color: #ededf0; }
.zenova-light .content .row-key, .zenova-light .content .hero-title,
.zenova-light .content .metric, .zenova-light .content .page-title { color: #1d1d1f; }
.zenova-light .content .row-val, .zenova-light .content .muted,
.zenova-light .content .page-subtitle { color: #6e6e73; }
.navigation .nav-badge { min-width: 21px; min-height: 21px; border-radius: 6px; }
.navigation .nav-badge image { color: #ffffff; }
.c-green { background: #248a45; } .c-purple { background: #7652b8; }
.zenova-light .navigation .nav-section { color: #77777d; }
.zenova-light .navigation .nav-button { color: #303036; font-weight: 500; }
.zenova-light .navigation .nav-button:checked { background: #2878dc; color: #ffffff; }
.zenova-light .navigation .nav-button:hover:not(:checked) { background: #e4e4e8; }
.zenova-light .navigation entry, .zenova-light .navigation searchentry {
  background: #e7e7eb; color: #1d1d1f; border: 1px solid #dcdce1; }
.zenova-light .account-card { color: #24242a; }
.zenova-light .account-subtitle { color: #74747a; }
"""

MAC_CSS = b"""
window, .content, .navigation, .topbar, stack, stack viewport, stack scrolledwindow { font-size: 13px; }
.content, .topbar, stack, stack viewport { background: #1e1e1e; color: #e8e8e8; border: none; box-shadow: none; }
.navigation { background: #2a2a2a; border-right: 1px solid #111111; }
.content { padding: 4px 20px 20px; }
.topbar { min-height: 44px; padding: 4px 12px; }
.topbar-title { font-size: 15px; font-weight: 700; }
.page-subtitle { font-size: 12px; opacity: 0.65; }
.settings-group-title { font-size: 13px; font-weight: 700; }
.zs-group, .group-card, .settings-group { background: #2a2a2a; border: 1px solid #383838; border-radius: 10px; }
.zs-group > .panel, .zs-group > .card { border-bottom-color: #3a3a3a; padding: 7px 12px; min-height: 26px; }
.panel, .metric, .row-title { font-size: 13px; font-weight: 400; }
.card-label { font-family: inherit; font-size: 11px; opacity: 0.6; }
.content switch { min-width: 36px; min-height: 20px; padding: 1px; }
.content switch > slider { min-width: 18px; min-height: 18px; margin: 0; }
.content scale trough { min-height: 4px; }
.content scale slider { min-width: 16px; min-height: 16px; margin: -7px; }
.content button:not(.nav-button) { min-height: 20px; padding: 1px 12px; font-size: 12.5px; font-weight: 400;
  border-radius: 6px; background-image: none; }
.content entry, .content dropdown > button { min-height: 24px; border-radius: 6px; }
.zenova-light .content, .zenova-light .topbar, .zenova-light stack, .zenova-light stack viewport {
  background: #f5f5f7; color: #1d1d1f; border: none; }
.zenova-light .navigation { background: #e9e9ec; border-right: 1px solid #d6d6da; }
.zenova-light .zs-group, .zenova-light .group-card, .zenova-light .settings-group {
  background: #ffffff; border: 1px solid #e0e0e4; }
.zenova-light .content button:not(.nav-button) { background-color: #ffffff; color: #1d1d1f; border: 1px solid #d2d2d7; }
.content .group-card { padding: 0; }
window.zenova-light .topbar { background: #f5f5f7; border: none; }
.content .group-card button.group-row, .content .group-card button.group-row-last { border-width: 0 0 1px 0;
  background: transparent; box-shadow: none; }
.content .group-row, .content .group-row-last, .content .settings-row { padding: 8px 12px; min-height: 24px;
  border-color: #3a3a3a; margin: 0; border-radius: 0; }
.content .group-row-last { border-bottom: none; }
.content .settings-group > :last-child { border-bottom: none; }
.content .row-key { font-size: 13px; font-weight: 400; }
.content .row-val { font-family: inherit; font-size: 12.5px; opacity: 0.65; }
.zenova-light .content .group-row, .zenova-light .content .group-row-last,
.zenova-light .content .settings-row { border-color: #e6e6e9; background: transparent; }
.zenova-light .content .settings-group-title, .zenova-light .content .page-subtitle { color: #1d1d1f; }
"""


def group_rows(page):
    """macOS layout: a centred column, neighbouring rows in one rounded box, small buttons."""
    if not isinstance(page, Gtk.Box):
        return
    page.set_halign(Gtk.Align.CENTER)
    page.set_size_request(460, -1)
    child, group = page.get_first_child(), None
    while child:
        following = child.get_next_sibling()
        if child.has_css_class("panel") or child.has_css_class("card"):
            if group is None:
                group = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
                group.add_css_class("zs-group")
                page.insert_child_after(group, child.get_prev_sibling())
            page.remove(child)
            group.append(child)
        else:
            group = None
            if isinstance(child, Gtk.Button):
                child.set_halign(Gtk.Align.END)
        child = following


class ControlCenter(Gtk.Application):
    def __init__(self, initial_page="general"):
        super().__init__(application_id="name.zenova.ControlCenter",
                         flags=Gio.ApplicationFlags.NON_UNIQUE if initial_page != "general" else Gio.ApplicationFlags.FLAGS_NONE)
        self.initial_page = initial_page
        self.window = None
        self.stack = None

    def do_activate(self):
        if self.window:
            self.window.present()
            return
        display = Gdk.Display.get_default()
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS + DESIGN_CSS + GROUP_CSS + MAC_CSS + FINAL_CSS)
        if display:
            Gtk.StyleContext.add_provider_for_display(display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        self.window = Gtk.ApplicationWindow(application=self, title="Zenova Settings")
        self.window.add_css_class("zs-win")
        self.window.set_default_size(860, 660)
        self.window.set_size_request(680, 500)

        self._iface = Gio.Settings.new("org.gnome.desktop.interface")
        def sync_theme(*_):
            light = self._iface.get_string("color-scheme") != "prefer-dark"
            Gtk.Settings.get_default().set_property("gtk-application-prefer-dark-theme", not light)
            if light:
                self.window.add_css_class("zenova-light")
            else:
                self.window.remove_css_class("zenova-light")
        sync_theme()
        self._iface.connect("changed::color-scheme", sync_theme)

        nav = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        nav.add_css_class("navigation")
        nav.set_size_request(205, -1)

        brand = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=9)
        brand.add_css_class("settings-brand")
        logo_path = Path("/usr/share/zenova/ui/settings-logo.png")
        if not logo_path.exists():
            logo_path = Path(__file__).resolve().parents[2] / "share/zenova/ui/settings-logo.png"
        if logo_path.exists():
            logo = Gtk.Picture.new_for_filename(str(logo_path))
            logo.set_size_request(32, 32)
            brand.append(logo)
        brand.append(Gtk.Label(label="Settings"))
        # The title bar is merged into the window: its buttons sit at the top of the sidebar.
        hidden_bar = Gtk.Box(visible=False)
        self.window.set_titlebar(hidden_bar)
        controls = Gtk.WindowControls(side=Gtk.PackType.START, halign=Gtk.Align.START)
        controls.set_decoration_layout("close,minimize,maximize:")
        nav.append(Gtk.WindowHandle(child=controls))

        # Search is deliberately the first sidebar item, followed by the account card.
        self.nav_search = Gtk.SearchEntry()
        self.nav_search.set_placeholder_text("Search")
        self.nav_search.connect("search-changed", self.filter_navigation)
        nav.append(self.nav_search)

        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.stack.set_transition_duration(160)
        self.stack.set_hexpand(True)
        self.stack.set_vexpand(True)

        page_specs = [
            ("google-account", "Google Account", "avatar-default-symbolic", "google account profile sign in", "account"),
            ("wifi", "Wi-Fi", "network-wireless-symbolic", "wireless internet hotspot", "connectivity"),
            ("bluetooth", "Bluetooth", "bluetooth-active-symbolic", "devices pairing", "connectivity"),
            ("network", "Network & Sync", "network-wired-symbolic", "ethernet vpn internet", "connectivity"),
            ("battery", "Battery", "battery-good-symbolic", "power energy", "connectivity"),
            ("general", "General", "preferences-system-symbolic", "system storage date language", "system"),
            ("date-time", "Date & Time", "preferences-system-time-symbolic", "clock timezone region time", "system"),
            ("accessibility", "Accessibility", "preferences-desktop-accessibility-symbolic", "vision hearing motor", "system"),
            ("appearance", "Appearance", "preferences-desktop-appearance-symbolic", "theme style", "system"),
            ("desktop-dock", "Desktop & Dock", "view-grid-symbolic", "dock desktop icons", "system"),
            ("displays", "Displays", "video-display-symbolic", "monitor resolution", "system"),
            ("screen-saver", "Screen Saver", "preferences-desktop-screensaver-symbolic", "idle lock", "system"),
            ("spotlight", "Spotlight", "system-search-symbolic", "search providers", "system"),
            ("wallpaper", "Wallpaper", "preferences-desktop-wallpaper-symbolic", "background desktop", "system"),
            ("notifications", "Notifications", "preferences-system-notifications-symbolic", "alerts", "notifications"),
            ("sound", "Sound", "audio-volume-high-symbolic", "audio output input", "notifications"),
            ("focus", "Focus", "preferences-system-notifications-symbolic", "do not disturb", "notifications"),
            ("lock-screen", "Lock Screen", "system-lock-screen-symbolic", "screen lock", "security"),
            ("privacy-security", "Privacy & Security", "security-high-symbolic", "permissions firewall privacy", "security"),
            ("users-groups", "Users & Groups", "system-users-symbolic", "accounts users", "security"),
            ("internet-accounts", "Internet Accounts", "network-server-symbolic", "google online accounts", "security"),
            ("keyboard", "Keyboard", "input-keyboard-symbolic", "typing shortcuts", "hardware"),
            ("mouse", "Mouse", "input-mouse-symbolic", "pointer", "hardware"),
            ("trackpad", "Trackpad", "input-touchpad-symbolic", "touchpad gestures", "hardware"),
            ("printers-scanners", "Printers & Scanners", "printer-symbolic", "printing", "hardware"),
            ("software-update", "Software Update", "software-update-available-symbolic", "updates packages", "zenova"),
            ("about", "About", "help-about-symbolic", "version hardware zenova", "zenova"),
        ]
        self.nav_buttons = {}
        self.nav_search_terms = {}
        self.nav_page_titles = {name: title for name, title, _icon, _keywords, _group in page_specs}
        self.nav_group_labels = []
        self.nav_group_buttons = {}
        self.nav_group_order = [
            ("connectivity", "CONNECTIVITY"),
            ("system", "SYSTEM"),
            ("notifications", "NOTIFICATIONS & FOCUS"),
            ("security", "SECURITY"),
            ("hardware", "HARDWARE"),
            ("zenova", "ZENOVA"),
        ]

        self.page_groups = {title: dict(self.nav_group_order)[group] for _, title, _, _, group in page_specs
                            if group != "account"}
        account_page = self.google_account_page()
        account_scroller = Gtk.ScrolledWindow()
        account_scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        account_scroller.set_child(account_page)
        self.stack.add_named(account_scroller, "google-account")

        account_button = Gtk.ToggleButton()
        account_button.add_css_class("account-card")
        account_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        avatar = Gtk.Image.new_from_icon_name("avatar-default-symbolic")
        avatar.set_pixel_size(38)
        account_row.append(avatar)
        account_labels = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        user_full, user_role = real_user_info()
        account_name = Gtk.Label(label=user_full)
        account_name.set_xalign(0)
        account_name.add_css_class("account-name")
        account_hint = Gtk.Label(label="Google Account")
        account_hint.set_xalign(0)
        account_hint.add_css_class("account-subtitle")
        account_labels.append(account_name)
        account_labels.append(account_hint)
        account_row.append(account_labels)
        account_button.set_child(account_row)
        account_button.connect("toggled", self.on_nav, "google-account")
        self.nav_buttons["google-account"] = account_button
        self.nav_search_terms["google-account"] = "google account profile sign in"

        nav_scroll = Gtk.ScrolledWindow(vexpand=True)
        nav_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        nav_list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        group_labels = dict(self.nav_group_order)
        for name, title, icon_name, keywords, group in page_specs:
            if name == "google-account":
                continue
            if group not in self.nav_group_buttons:
                heading = Gtk.Label(label=group_labels[group])
                heading.add_css_class("nav-section")
                heading.set_xalign(0)
                nav_list.append(heading)
                self.nav_group_labels.append((group, heading))
                self.nav_group_buttons[group] = []
            page = self.build_settings_page(name, title)
            group_rows(page)
            page_scroller = Gtk.ScrolledWindow()
            page_scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            page_scroller.set_child(page)
            self.stack.add_named(page_scroller, name)
            self.stack.set_hhomogeneous(False)

            button = Gtk.ToggleButton()
            button.add_css_class("nav-button")
            button.set_halign(Gtk.Align.FILL)
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=9)
            badge = Gtk.Box()
            badge.add_css_class("nav-badge")
            badge.set_hexpand(False)
            badge.set_halign(Gtk.Align.CENTER)
            badge.add_css_class({
                "wifi": "c-blue", "bluetooth": "c-indigo", "network": "c-teal", "battery": "c-green",
                "general": "c-grey", "date-time": "c-blue", "accessibility": "c-blue",
                "appearance": "c-purple", "desktop-dock": "c-indigo", "displays": "c-blue",
                "screen-saver": "c-teal", "spotlight": "c-blue", "wallpaper": "c-purple",
                "notifications": "c-red", "sound": "c-red", "focus": "c-indigo",
                "lock-screen": "c-grey", "privacy-security": "c-red", "touch-id-password": "c-orange",
                "users-groups": "c-teal", "keyboard": "c-grey", "mouse": "c-grey",
                "trackpad": "c-grey", "printers-scanners": "c-grey", "software-update": "c-orange",
                "about": "c-grey",
            }.get(name, "c-blue"))

            badge.set_valign(Gtk.Align.CENTER)
            icon = Gtk.Image.new_from_icon_name(icon_name)
            icon.set_pixel_size(14)
            icon.set_halign(Gtk.Align.CENTER)
            icon.set_valign(Gtk.Align.CENTER)
            icon.set_hexpand(True)
            icon.set_vexpand(True)
            badge.append(icon)
            row.append(badge)
            label = Gtk.Label(label=title)
            label.set_xalign(0)
            label.set_hexpand(True)
            label.set_ellipsize(Pango.EllipsizeMode.END)
            row.append(label)
            if name in ("wifi", "bluetooth"):
                st = radio_state(name)
                if st:
                    st_lbl = Gtk.Label(label=st)
                    st_lbl.add_css_class("nav-status")
                    row.append(st_lbl)
            button.set_child(row)
            button.connect("toggled", self.on_nav, name)
            self.nav_buttons[name] = button
            self.nav_search_terms[name] = f"{title.lower()} {keywords}"
            self.nav_group_buttons[group].append(name)
            nav_list.append(button)

        nav_scroll.set_child(nav_list)
        nav.append(account_button)
        nav.append(nav_scroll)

        main = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        main.add_css_class("main-area")
        main.set_hexpand(True)
        topbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        topbar.add_css_class("topbar")
        back = Gtk.Button.new_from_icon_name("go-previous-symbolic")
        back.set_tooltip_text("Previous page")
        back.add_css_class("navigation-arrow")
        back.connect("clicked", lambda _button: self.navigate_history(-1))
        forward = Gtk.Button.new_from_icon_name("go-next-symbolic")
        forward.set_tooltip_text("Next page")
        forward.add_css_class("navigation-arrow")
        forward.connect("clicked", lambda _button: self.navigate_history(1))
        topbar.append(back)
        topbar.append(forward)
        self.page_title_label = Gtk.Label(label="General")
        self.page_title_label.add_css_class("topbar-title")
        self.page_title_label.set_hexpand(True)
        self.page_title_label.set_xalign(0.0)
        topbar.append(self.page_title_label)
        main.append(topbar)
        main.append(self.stack)

        # Drag the divider to resize the sidebar; the width is remembered.
        shell = Gtk.Paned(start_child=nav, end_child=main, shrink_start_child=False,
                          shrink_end_child=False, resize_start_child=False)
        saved = Path(GLib.get_user_config_dir()) / "zenova-settings-sidebar"
        try:
            shell.set_position(int(saved.read_text()))
        except (OSError, ValueError):
            shell.set_position(215)
        shell.connect("notify::position", lambda paned, _p: saved.write_text(str(paned.get_position())))
        self.window.set_child(shell)
        self.navigation_history = ["general"]
        self.navigation_history_index = 0
        self._history_navigation = False
        initial = self.initial_page if self.initial_page in self.nav_buttons else "general"
        self.nav_buttons[initial].set_active(True)
        self.stack.set_visible_child_name(initial)
        self.window.present()

    def on_nav(self, button, name):
        if button.get_active():
            self.stack.set_visible_child_name(name)
            self.page_title_label.set_text(self.nav_page_titles.get(name, name.replace("-", " ").title()))
            if not self._history_navigation and self.navigation_history[-1] != name:
                self.navigation_history = self.navigation_history[:self.navigation_history_index + 1]
                self.navigation_history.append(name)
                self.navigation_history_index = len(self.navigation_history) - 1
            for other_name, other_button in self.nav_buttons.items():
                if other_name != name and other_button.get_active():
                    other_button.set_active(False)

    def filter_navigation(self, entry):
        query = entry.get_text().strip().lower()
        for name, button in self.nav_buttons.items():
            button.set_visible(not query or query in self.nav_search_terms.get(name, name))
        for group, label in self.nav_group_labels:
            label.set_visible(not query or any(
                self.nav_buttons[name].get_visible()
                for name in self.nav_group_buttons.get(group, [])
            ))

    def navigate_history(self, direction):
        next_index = self.navigation_history_index + direction
        if 0 <= next_index < len(self.navigation_history):
            self.navigation_history_index = next_index
            name = self.navigation_history[next_index]
            self.stack.set_visible_child_name(name)
            self.page_title_label.set_text(self.nav_page_titles.get(name, name.replace("-", " ").title()))
            self._history_navigation = True
            self.nav_buttons[name].set_active(True)
            self._history_navigation = False

    def build_settings_page(self, name, title):
        if name in settings_pages.PAGES:
            box = self.page(title)
            settings_pages.PAGES[name](self, box)
            return box
        if name == "wifi":
            return self.external_settings_page(title, "Join a wireless network and manage saved Wi-Fi connections.", "wifi")
        if name == "bluetooth":
            return self.external_settings_page(title, "Pair and manage Bluetooth devices.", "bluetooth")
        if name == "network":
            return self.network_page()
        if name == "battery":
            return self.external_settings_page(title, "Review power status and available power options.", "power")
        if name == "date-time":
            return settings_pages.date_time(self, self.page("Date & Time", "Set the clock, time zone and menu bar format."))
        if name == "general":
            return self.general_page()
        if name == "accessibility":
            return self.external_settings_page(title, "Configure the accessibility features built into Zenova.", "universal-access")
        if name == "appearance":
            return self.appearance_page()
        if name == "control-centre":
            return self.unavailable_settings_page(title)
        if name == "desktop-dock":
            return self.dock_page()
        if name == "displays":
            return self.external_settings_page(title, "Configure connected displays and screen resolution.", "display")
        if name == "screen-saver":
            return self.external_settings_page(title, "Configure screen blanking and screen lock options.", "screen")
        if name == "spotlight":
            return self.external_settings_page(title, "Choose what appears in search results.", "search")
        if name == "wallpaper":
            return self.external_settings_page(title, "Change the desktop background and wallpaper.", "background")
        if name == "notifications":
            return self.external_settings_page(title, "Choose which applications can send notifications.", "notifications")
        if name == "sound":
            return self.external_settings_page(title, "Configure audio input, output and volume.", "sound")
        if name == "focus":
            return self.focus_page()
        if name == "lock-screen":
            return self.external_settings_page(title, "Configure screen locking and privacy while locked.", "privacy")
        if name == "privacy-security":
            return self.security_page()
        if name == "users-groups":
            return self.external_settings_page(title, "Manage local user accounts and permissions.", "user-accounts")
        if name == "internet-accounts":
            return self.external_settings_page(title, "Connect Google and other supported online accounts.", "online-accounts")
        if name == "keyboard":
            return self.external_settings_page(title, "Configure keyboard layout, input and shortcuts.", "keyboard")
        if name in ("mouse", "trackpad"):
            return self.external_settings_page(title, "Configure pointer speed, scrolling and available gestures.", "mouse")
        if name == "printers-scanners":
            return self.external_settings_page(title, "Manage available printers and scanners.", "printers")
        if name == "software-update":
            return self.software_page()
        if name == "about":
            return self.about_page()
        return self.unavailable_settings_page(title)

    def external_settings_page(self, title, description, panel):
        box = self.page(title, description)
        box.append(self.card("Not in Zenova Settings yet", "For now this opens the system panel."))
        box.append(self.action_button("Open system panel", ["gnome-control-center", panel]))
        return box

    def unavailable_settings_page(self, title):
        box = self.page(title, "Native Zenova controls for this feature have not been implemented yet.")
        box.append(self.card("Not available in this version", "This page is reserved for a future native implementation. No inactive or pretend controls are shown."))
        return box

    def google_account_page(self):
        box = self.page("Google Account", "Connect or manage your Google account using GNOME Online Accounts.")
        box.append(self.card("Google Account", "Zenova delegates account sign-in and token storage to the system account provider. Zenova Settings does not collect or store your Google password."))
        box.append(self.action_button("Open Internet Accounts", ["gnome-control-center", "online-accounts"]))
        return box


    def network_page(self):
        box = self.page("Network", "Manage Wi-Fi, wired connections, VPN and network devices.")
        box.append(self.card("Network settings", "Open the system network panel to connect to Wi-Fi, configure wired networking and manage VPN connections."))
        settings_pages.network(self, box)
        box.append(self.action_button("Open Network Settings", ["gnome-control-center", "network"]))
        sync = self.settings_group(box, "Account Sync")
        self.settings_row(sync, "Internet Accounts", "Manage connected accounts and their sync services.",
                          self.action_button("Manage Accounts", ["gnome-control-center", "online-accounts"]))
        return box

    def software_page(self):
        self.updater = ZenovaUpdater()
        root = self.updater.build_ui()
        root.connect("map", lambda *_: self.updater.updates or self.updater.check_updates())
        return root

    def focus_page(self):
        box = self.page("Focus", "Silence notification banners while you work.")
        row = Gtk.Box(spacing=12)
        row.append(Gtk.Label(label="Do Not Disturb", hexpand=True, xalign=0))
        settings = Gio.Settings.new("org.gnome.desktop.notifications")
        switch = Gtk.Switch(active=not settings.get_boolean("show-banners"))
        switch.connect("notify::active", lambda w, _p: settings.set_boolean("show-banners", not w.get_active()))
        row.append(switch)
        box.append(row)
        return box

    def page(self, title: str, subtitle: str = ""):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        box.add_css_class("content")
        if subtitle:
            sub = Gtk.Label(label=subtitle)
            sub.add_css_class("page-subtitle")
            sub.set_xalign(0)
            sub.set_wrap(True)
            sub.set_max_width_chars(100)
            box.append(sub)
        return box

    def card(self, heading: str, detail: str):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        box.add_css_class("panel")
        title = Gtk.Label(label=heading.upper())
        title.set_xalign(0)
        title.add_css_class("card-label")
        value = Gtk.Label(label=detail)
        value.set_xalign(0)
        value.set_wrap(True)
        value.add_css_class("metric")
        box.append(title)
        box.append(value)
        return box

    def action_button(self, label: str, command: list[str]):
        button = Gtk.Button(label=label)
        button.add_css_class("action")
        button.set_tooltip_text(label)
        button.set_halign(Gtk.Align.START)
        button.connect("clicked", lambda _button: launch(command))
        return button

    def overview_page(self):
        box = self.page("Welcome to Zenova", "Your computer, your workspace. This development build is designed around a lightweight Wayland desktop.")
        grid = Gtk.Grid(column_spacing=12, row_spacing=12)
        grid.attach(self.card("Operating system", os_name()), 0, 0, 1, 1)
        grid.attach(self.card("Desktop session", os.environ.get("XDG_CURRENT_DESKTOP", "GNOME / Wayland")), 1, 0, 1, 1)
        grid.attach(self.card("Memory", read_mem_gib()), 0, 1, 1, 1)
        grid.attach(self.card("Architecture", platform.machine()), 1, 1, 1, 1)
        box.append(grid)
        label = Gtk.Label(label="Quick actions")
        label.set_xalign(0)
        label.add_css_class("page-title")
        box.append(label)
        actions = Gtk.FlowBox()
        actions.set_selection_mode(Gtk.SelectionMode.NONE)
        actions.set_column_spacing(10)
        actions.set_row_spacing(10)
        for text, command in [
            ("Software center", ["gnome-software"]),
            ("Open files", ["nautilus"]),
            ("Text editor", ["gnome-text-editor"]),
            ("Video player", ["mpv"]),
            ("PDF viewer", ["evince"]),
            ("Open terminal", ["gnome-terminal"]),
            ("Open browser", ["firefox-esr"]),
            ("Display settings", ["gnome-control-center", "display"]),
            ("Sound settings", ["pavucontrol"]),
            ("Network settings", ["gnome-control-center", "wifi"]),
            ("Bluetooth", ["gnome-control-center", "bluetooth"]),
        ]:
            actions.append(self.action_button(text, command))
        box.append(actions)
        return box

    def info_page(self, title, description, rows):
        box = self.page(title, description)
        for key, value in rows:
            box.append(self.card(key, value))
        return box

    def general_page(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        box.add_css_class("content")

        hero = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        hero.add_css_class("hero-card")
        icon_box = Gtk.Box()
        icon_box.add_css_class("hero-icon")
        icon_box.set_hexpand(False)
        icon_box.set_valign(Gtk.Align.CENTER)
        icon = Gtk.Image.new_from_icon_name("computer-symbolic")
        icon.set_pixel_size(26)
        icon.set_halign(Gtk.Align.CENTER)
        icon.set_valign(Gtk.Align.CENTER)
        icon.set_hexpand(True)
        icon.set_vexpand(True)
        icon_box.append(icon)
        hero_text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        title_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        ht = Gtk.Label(label=f"Zenova OS {os_version_id()}", xalign=0)
        ht.add_css_class("hero-title")
        pill = Gtk.Label(label="Debian 13 Trixie")
        pill.add_css_class("version-pill")
        title_row.append(ht)
        title_row.append(pill)
        hs = Gtk.Label(label="Manage your system configuration, packages, storage, and startup behavior.", xalign=0, wrap=True)
        hs.add_css_class("page-subtitle")
        hero_text.append(title_row)
        hero_text.append(hs)
        # Centred icon, name and description, as on the Mac's General page.
        hero.set_orientation(Gtk.Orientation.VERTICAL)
        icon_box.set_halign(Gtk.Align.CENTER)
        hero_text.set_halign(Gtk.Align.CENTER)
        hero_text.set_vexpand(False)
        child = hero_text.get_first_child()
        while child:
            child.set_halign(Gtk.Align.CENTER)
            if isinstance(child, Gtk.Label):
                child.set_justify(Gtk.Justification.CENTER)
            child = child.get_next_sibling()
        hero.append(icon_box)
        hero.append(hero_text)
        box.append(hero)

        spec_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        spec_card.add_css_class("group-card")
        specs = [
            ("Hostname", socket.gethostname()),
            ("Linux Kernel", platform.release()),
            ("Processor & Memory", cpu_summary()),
        ]
        for idx, (k, v) in enumerate(specs):
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            row.add_css_class("group-row" if idx < len(specs) - 1 else "group-row-last")
            kl = Gtk.Label(label=k, xalign=0, hexpand=True)
            kl.add_css_class("row-key")
            vl = Gtk.Label(label=v, xalign=1)
            vl.add_css_class("row-val")
            row.append(kl)
            row.append(vl)
            spec_card.append(row)
        box.append(spec_card)

        mid_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        mid_card.add_css_class("group-card")

        upd_btn = Gtk.Button(has_frame=False)
        upd_btn.add_css_class("group-row")
        upd_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        upd_badge = Gtk.Box()
        upd_badge.add_css_class("nav-badge")
        upd_badge.add_css_class("bg-amber")
        upd_badge.append(Gtk.Image.new_from_icon_name("software-update-available-symbolic"))
        upd_txt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        upd_txt.append(Gtk.Label(label="Software Update", xalign=0))
        upd_sub = Gtk.Label(label="Check for Zenova OS, security and system component updates", xalign=0)
        upd_sub.add_css_class("page-subtitle")
        upd_txt.append(upd_sub)
        upd_row.append(upd_badge)
        upd_row.append(upd_txt)
        upd_row.append(Gtk.Image.new_from_icon_name("go-next-symbolic"))
        upd_btn.set_child(upd_row)
        upd_btn.connect("clicked", lambda *_: self.nav_buttons["software-update"].set_active(True))
        mid_card.append(upd_btn)

        usage = shutil.disk_usage("/")
        free_gb = usage.free / 1_000_000_000
        total_gb = usage.total / 1_000_000_000
        used_frac = (usage.total - usage.free) / usage.total if usage.total else 0.0
        stor_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        stor_box.add_css_class("group-row")
        stor_top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        stor_top.append(Gtk.Image.new_from_icon_name("drive-harddisk-symbolic"))
        stor_top.append(Gtk.Label(label="Storage", xalign=0, hexpand=True))
        stor_val = Gtk.Label(label=f"{free_gb:.1f} GB free of {total_gb:.0f} GB", xalign=1)
        stor_val.add_css_class("page-subtitle")
        stor_top.append(stor_val)
        bar = Gtk.ProgressBar(fraction=used_frac)
        bar.add_css_class("storage-bar")
        stor_box.append(stor_top)
        stor_box.append(bar)
        mid_card.append(stor_box)

        daemon_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        daemon_row.add_css_class("group-row-last")
        daemon_row.append(Gtk.Image.new_from_icon_name("preferences-system-symbolic"))
        daemon_txt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        daemon_txt.append(Gtk.Label(label="Login Items & Daemons", xalign=0))
        d_sub = Gtk.Label(label=f"{active_user_daemons()} systemd user services active", xalign=0)
        d_sub.add_css_class("page-subtitle")
        daemon_txt.append(d_sub)
        daemon_row.append(daemon_txt)
        mid_card.append(daemon_row)
        box.append(mid_card)

        reset_card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        reset_card.add_css_class("panel")
        reset_txt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        reset_txt.append(Gtk.Label(label="Transfer or Reset", xalign=0))
        r_sub = Gtk.Label(label="Factory resets must be run from a Zenova live USB so your mounted system disk is never touched.", xalign=0, wrap=True)
        r_sub.add_css_class("page-subtitle")
        reset_txt.append(r_sub)
        reset_btn = Gtk.Button(label="Reset Info…")
        reset_btn.add_css_class("danger-btn")
        reset_btn.set_valign(Gtk.Align.CENTER)
        def show_reset_info(*_):
            dlg = Gtk.AlertDialog(message="To reset Zenova OS safely, boot from the Zenova live USB and run Zenova Setup. Active system disks are never erased while running.")
            dlg.show(self.window)
        reset_btn.connect("clicked", show_reset_info)
        reset_card.append(reset_txt)
        reset_card.append(reset_btn)
        box.append(reset_card)
        return box

    def settings_group(self, box, title):
        heading = Gtk.Label(label=title, xalign=0)
        heading.add_css_class("settings-group-title")
        box.append(heading)
        group = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        group.add_css_class("settings-group")
        box.append(group)
        return group

    def settings_row(self, group, title, description, control):
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
        row.add_css_class("settings-row")
        labels = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, hexpand=True)
        name = Gtk.Label(label=title, xalign=0)
        name.add_css_class("row-key")
        detail = Gtk.Label(label=description, xalign=0, wrap=True)
        detail.add_css_class("page-subtitle")
        labels.append(name)
        labels.append(detail)
        row.append(labels)
        control.set_valign(Gtk.Align.CENTER)
        row.append(control)
        group.append(row)

    def appearance_page(self):
        box = self.page("Appearance", "Light and Dark modes, accent color, and interface themes.")
        iface = Gio.Settings.new("org.gnome.desktop.interface")
        group = self.settings_group(box, "Theme & Accent")
        choices = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=3)
        buttons = []
        for title, value in (("Light", "prefer-light"), ("Dark", "prefer-dark"), ("Automatic", "default")):
            button = Gtk.ToggleButton(label=title, active=iface.get_string("color-scheme") == value)
            if buttons:
                button.set_group(buttons[0])
            button.add_css_class("theme-choice")
            button.connect("toggled", lambda b, v=value: b.get_active() and iface.set_string("color-scheme", v))
            buttons.append(button)
            choices.append(button)
        self.settings_row(group, "Appearance Mode", "Choose the system color scheme.", choices)
        schema = iface.props.settings_schema
        if schema.has_key("accent-color"):
            colors = ["blue", "teal", "green", "yellow", "orange", "red", "pink", "purple", "slate"]
            dropdown = Gtk.DropDown.new_from_strings([c.title() for c in colors])
            current = iface.get_string("accent-color")
            dropdown.set_selected(colors.index(current) if current in colors else 0)
            dropdown.connect("notify::selected", lambda w, _: iface.set_string("accent-color", colors[w.get_selected()]))
            self.settings_row(group, "Accent Color", "Highlight color for supported applications.", dropdown)
        for title, key, detail in (
            ("Interface Theme", "gtk-theme", "GTK application theme."),
            ("Icon Theme", "icon-theme", "Application and folder icons."),
            ("Cursor Theme", "cursor-theme", "Pointer appearance."),
        ):
            if not schema.has_key(key):
                continue
            entry = Gtk.Entry(text=iface.get_string(key))
            entry.set_width_chars(16)
            entry.connect("activate", lambda e, k=key: iface.set_string(k, e.get_text()) if e.get_text() else None)
            self.settings_row(group, title, detail + " Press Enter to apply.", entry)
        effects = self.settings_group(box, "Window Effects & Scaling")
        animations = Gtk.Switch(active=iface.get_boolean("enable-animations"))
        animations.connect("notify::active", lambda w, _: iface.set_boolean("enable-animations", w.get_active()))
        self.settings_row(effects, "Animations", "Enable interface animations.", animations)
        return box

    def dock_page(self):
        """Live controls for the Dash2Dock Lite extension."""
        schema_id = "org.gnome.shell.extensions.dash2dock-lite"
        try:
            schema_dir = Path("/usr/share/gnome-shell/extensions/dash2dock-lite@icedman.github.com/schemas")
            schema_source = Gio.SettingsSchemaSource.new_from_directory(
                str(schema_dir),
                Gio.SettingsSchemaSource.get_default(),
                False,
            )
            schema = schema_source.lookup(schema_id, False)
            if schema is None:
                raise RuntimeError(f"Settings schema not found: {schema_id}")
            settings = Gio.Settings.new_full(schema, None, None)
        except Exception:
            box = self.page(
                "Dock",
                "The Zenova dock settings schema is not available. Make sure Dash2Dock Lite is installed.",
            )
            box.append(self.card("Dock settings unavailable", "The dock extension or its settings schema could not be found."))
            return box

        content = self.page(
            "Desktop & Dock",
            "Personalize the floating dock. Changes are saved immediately to your user settings.",
        )
        status = Gtk.Label(label="Changes apply immediately.")
        controls = []
        status.add_css_class("muted")
        status.set_xalign(0)
        content.append(status)

        def add_switch(title, description, key):
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=18)
            labels = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            labels.set_hexpand(True)
            name = Gtk.Label(label=title)
            name.set_xalign(0)
            detail = Gtk.Label(label=description)
            detail.set_xalign(0)
            detail.set_wrap(True)
            detail.add_css_class("muted")
            labels.append(name)
            labels.append(detail)
            control = Gtk.Switch()
            control.set_valign(Gtk.Align.CENTER)
            control.set_active(settings.get_boolean(key))
            controls.append((control, key, "boolean"))
            control.connect(
                "notify::active",
                lambda widget, _pspec, setting_key=key: (
                    settings.set_boolean(setting_key, widget.get_active()),
                    status.set_text("Saved."),
                ),
            )
            row.append(labels)
            row.append(control)
            content.append(row)
            content.append(Gtk.Separator())

        def add_scale(title, description, key, minimum, maximum, step, digits=2):
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=18)
            labels = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            labels.set_hexpand(True)
            name = Gtk.Label(label=title)
            name.set_xalign(0)
            detail = Gtk.Label(label=description)
            detail.set_xalign(0)
            detail.set_wrap(True)
            detail.add_css_class("muted")
            labels.append(name)
            labels.append(detail)
            control = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, minimum, maximum, step)
            control.set_digits(digits)
            control.set_draw_value(True)
            control.set_hexpand(False)
            control.set_size_request(220, -1)
            control.set_valign(Gtk.Align.CENTER)
            current_value = settings.get_double(key)
            control.set_value(current_value)
            controls.append((control, key, "double"))
            control.connect(
                "value-changed",
                lambda widget, setting_key=key: (
                    settings.set_double(setting_key, widget.get_value()),
                    status.set_text("Saved. The Dock extension receives this change immediately."),
                ),
            )
            row.append(labels)
            row.append(control)
            content.append(row)
            content.append(Gtk.Separator())

        # Position values are confirmed by Dash2Dock Lite's installed preferences UI:
        # 0=Bottom, 1=Left, 2=Right, 3=Top.
        position_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=18)
        position_labels = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        position_labels.set_hexpand(True)
        position_title = Gtk.Label(label="Dock position")
        position_title.set_xalign(0)
        position_detail = Gtk.Label(label="Choose which screen edge holds the Dock.")
        position_detail.set_xalign(0)
        position_detail.set_wrap(True)
        position_detail.add_css_class("muted")
        position_labels.append(position_title)
        position_labels.append(position_detail)
        position = Gtk.DropDown.new_from_strings(["Bottom", "Left", "Right", "Top"])
        position.set_selected(max(0, min(3, settings.get_int("dock-location"))))
        position.set_valign(Gtk.Align.CENTER)
        controls.append((position, "dock-location", "integer"))
        position.connect(
            "notify::selected",
            lambda widget, _pspec: (
                settings.set_int("dock-location", widget.get_selected()),
                status.set_text("Saved. The Dock is repositioned by the extension."),
            ),
        )
        position_row.append(position_labels)
        position_row.append(position)
        content.append(position_row)
        content.append(Gtk.Separator())

        add_scale("Icon size", "Smaller icons use less screen space. Recommended: 36–44 px.", "icon-size", 24, 64, 1, 0)
        add_scale("Hover magnification", "How much icons grow when the pointer moves over the dock.", "animation-magnify", 0, 0.8, 0.05)
        add_scale("Launch bounce", "Adjust the bounce height when opening an application.", "animation-bounce-height", 0, 1.5, 0.05)
        add_scale("Dock spacing", "Space between dock icons.", "icon-spacing", 0, 1.5, 0.05)
        add_scale("Dock padding", "Space around the icons inside the dock.", "dock-padding", 0, 1.5, 0.05)
        add_scale("Auto-hide speed", "How quickly the dock hides and appears.", "autohide-speed", 0.05, 1.0, 0.05)

        content.append(Gtk.Separator())
        add_switch("Enable dock animations", "Master switch for dock animations and effects.", "animate-icons")
        add_switch("Hover icon animation", "Animate and magnify icons when you point at them.", "animate-icons-unmute")
        add_switch("Application launch animation", "Play an animation when an application opens.", "open-app-animation")
        add_switch("Automatically hide dock", "Hide the dock until you move the pointer to its screen edge.", "autohide-dash")
        add_switch("Show trash icon", "Display the dynamic trash icon in the dock.", "trash-icon")

        reset = Gtk.Button(label="Restore dock defaults")
        reset.add_css_class("action")
        reset.set_halign(Gtk.Align.START)
        reset.connect("clicked", lambda _button: self.reset_dock_settings(settings, status, controls))
        content.append(reset)

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_child(content)
        return scroller

    def reset_dock_settings(self, settings, status, controls):
        keys = [
            "icon-size", "animation-magnify", "animation-bounce-height",
            "icon-spacing", "dock-padding", "autohide-speed", "dock-location",
            "animate-icons", "animate-icons-unmute", "open-app-animation",
            "autohide-dash", "trash-icon",
        ]
        for key in keys:
            settings.reset(key)
        for widget, key, kind in controls:
            if kind == "boolean":
                widget.set_active(settings.get_boolean(key))
            elif kind == "integer":
                widget.set_selected(settings.get_int(key))
            else:
                widget.set_value(settings.get_double(key))
        status.set_text("Dock defaults restored.")

    def hardware_page(self):
        return self.info_page("Hardware", "Detected runtime information. Driver and device diagnostics will be expanded in later releases.", [
            ("Processor", platform.processor() or "Not reported"),
            ("Machine", platform.machine()),
            ("Kernel", platform.release()),
            ("Memory", read_mem_gib()),
            ("Root filesystem free space", f"{shutil.disk_usage('/').free / 1024**3:.1f} GiB"),
        ])

    def security_page(self):
        apparmor = service_state("apparmor.service")
        firewall = service_state("firewalld.service")
        box = self.page("Privacy & Security", "Zenova's development image includes AppArmor and firewalld. Verify these states on the installed system.")
        grid = Gtk.Grid(column_spacing=12, row_spacing=12)
        grid.attach(self.card("AppArmor service", apparmor), 0, 0, 1, 1)
        grid.attach(self.card("Firewall service", firewall), 1, 0, 1, 1)
        box.append(grid)
        note = Gtk.Label(label="This panel reports service state; it does not change firewall rules or security policy.")
        note.add_css_class("muted")
        note.set_wrap(True)
        note.set_xalign(0)
        box.append(note)
        return box

    def about_page(self):
        box = self.page("About", "Hardware specifications, OS build and system information.")
        hero = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
        hero.add_css_class("hero-card")
        logo = Path("/usr/share/zenova/ui/settings-logo.png")
        if not logo.exists():
            logo = Path(__file__).resolve().parents[2] / "share/zenova/ui/settings-logo.png"
        if logo.exists():
            picture = Gtk.Picture.new_for_filename(str(logo))
            picture.set_size_request(64, 64)
            hero.append(picture)
        identity = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True)
        title = Gtk.Label(label="Zenova OS", xalign=0)
        title.add_css_class("hero-title")
        identity.append(title)
        identity.append(Gtk.Label(label=f"{os_name()} · {socket.gethostname()}", xalign=0))
        hero.append(identity)
        box.append(hero)
        try:
            disk = shutil.disk_usage("/")
            storage = f"{disk.total / 1e9:.0f} GB · {disk.free / 1e9:.1f} GB available"
        except OSError:
            storage = "Unavailable"
        def read_device(name):
            try:
                return (Path("/sys/class/dmi/id") / name).read_text().strip() or "Unavailable"
            except OSError:
                return "Unavailable"
        rows = [
            ("Device Name", socket.gethostname()), ("Model", read_device("product_name")),
            ("OS Version", os_name()), ("Kernel Version", platform.release()),
            ("Processor", cpu_summary()), ("Memory", read_mem_gib()),
            ("Architecture", platform.machine()), ("Storage Summary", storage),
            ("Serial Number", read_device("product_serial")),
        ]
        group = self.settings_group(box, "Detailed Specifications")
        for title, value in rows:
            label = Gtk.Label(label=value, xalign=1, wrap=True, selectable=True)
            label.add_css_class("row-val")
            self.settings_row(group, title, "", label)
        report = Gtk.Button(label="Save System Report…")
        report.set_halign(Gtk.Align.START)
        def save_report(*_):
            dialog = Gtk.FileDialog(title="Save System Report", initial_name="zenova-system-report.txt")
            def saved(d, result):
                try:
                    file = d.save_finish(result)
                    path = file.get_path()
                    if path:
                        Path(path).write_text("\n".join(f"{k}: {v}" for k, v in rows) + "\n")
                except (GLib.Error, OSError):
                    pass
            dialog.save(self.window, None, saved)
        report.connect("clicked", save_report)
        box.append(report)
        return box


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--page", default="general")
    args = parser.parse_args()
    raise SystemExit(ControlCenter(args.page).run(["zenova-settings"]))
