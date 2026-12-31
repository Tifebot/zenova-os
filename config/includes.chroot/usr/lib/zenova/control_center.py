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
window.zs-win { background: #f2f2f5; color: #1d1d1f; }
.navigation { background: #ebebf0; padding: 12px 10px 10px; border-right: 1px solid #d9d9e0; }
.nav-version { color: #7a7a84; font-size: 11px; font-weight: 600; padding: 0 6px 4px; }
.account-card { background: transparent; border: 1px solid transparent; border-radius: 10px; padding: 8px; color: #1d1d1f; }
.account-card:hover { background: rgba(0,0,0,0.05); }
.account-card:checked { background: #0a74da; color: #ffffff; }
.account-name { font-size: 13px; font-weight: 700; }
.account-subtitle { color: #6e6e77; font-size: 11px; }
.account-card:checked .account-subtitle { color: rgba(255,255,255,0.85); }
.navigation-arrow { background: transparent; border: 0; color: #6e6e77; padding: 4px 6px; border-radius: 6px; }
.navigation-arrow:hover { background: rgba(0,0,0,0.06); }
.nav-section { color: #8a8a92; font-size: 10px; font-weight: 750; letter-spacing: 0.7px; padding: 10px 10px 3px; }
.nav-button { color: #26262b; background: transparent; border: none; border-radius: 8px; padding: 5px 8px; min-height: 30px; font-weight: 500; font-size: 12.5px; }
.nav-button:hover { background: rgba(0,0,0,0.055); }
.nav-button:checked { color: #ffffff; background: #0a74da; font-weight: 600; }
.nav-badge { border-radius: 6px; padding: 3px; min-width: 22px; min-height: 22px; color: #ffffff; }
.bg-blue { background: #0a74da; }
.bg-indigo { background: #5856d6; }
.bg-red { background: #e03a3e; }
.bg-amber { background: #d06b12; }
.bg-slate { background: #63636c; }
.bg-green { background: #26a244; }
.bg-teal { background: #0c8e8a; }
.nav-status { font-size: 11px; color: #7a7a84; }
.nav-button:checked .nav-status { color: rgba(255,255,255,0.85); }
.main-area { background: #f5f5f7; }
.topbar { background: #f5f5f7; border-bottom: 1px solid #e2e2e8; padding: 10px 20px; }
.topbar-title { color: #1d1d1f; font-size: 14px; font-weight: 700; }
.topbar-hint { color: #7c7c85; font-size: 11.5px; }
.content { padding: 22px 28px; }
.page-title { font-size: 22px; font-weight: 750; color: #1d1d1f; }
.page-subtitle { color: #6e6e76; font-size: 12.5px; }
.muted { color: #6e6e76; }
.panel { background: #ffffff; border: 1px solid #e3e3e9; border-radius: 12px; padding: 14px 16px; }
.hero-card { background: #ffffff; border: 1px solid #e3e3e9; border-radius: 14px; padding: 18px 20px; }
.hero-icon { background: #e5f0ff; color: #0a74da; border-radius: 12px; min-width: 48px; min-height: 48px; }
.hero-title { font-size: 17px; font-weight: 750; }
.version-pill { background: #e5f0ff; color: #0a74da; border-radius: 99px; padding: 2px 10px; font-size: 11px; font-weight: 650; }
.group-card { background: #ffffff; border: 1px solid #e3e3e9; border-radius: 12px; padding: 0; }
.group-row { padding: 11px 16px; border-bottom: 1px solid #ececf1; }
.group-row-last { padding: 11px 16px; }
.row-key { font-size: 13px; font-weight: 500; }
.row-val { font-size: 12.5px; color: #6e6e77; font-family: monospace; }
.storage-bar trough { background: #e6e6ec; border-radius: 99px; min-height: 7px; }
.storage-bar progress { background: linear-gradient(to right, #0a74da 0%, #6f42c1 45%, #d06b12 72%, #26a244 100%); border-radius: 99px; min-height: 7px; }
.metric { font-size: 16px; font-weight: 650; color: #242428; }
.action { background: #0a74da; color: #ffffff; border: none; border-radius: 8px; padding: 7px 14px; font-weight: 600; }
.action:hover { background: #0662be; }
.danger-btn { background: #ffffff; color: #c92a2a; border: 1px solid #e5b8b8; border-radius: 8px; padding: 6px 14px; font-weight: 600; }
.danger-btn:hover { background: #fff5f5; }
.card-label { color: #777780; font-size: 10px; font-weight: 750; letter-spacing: .7px; }
.theme-choice { background: #ffffff; border: 2px solid #e2e2e8; border-radius: 12px; padding: 14px 22px; font-weight: 600; }
.theme-choice:checked { border-color: #0a74da; background: #edf5ff; color: #0a74da; }
scale trough { background: #dcdce2; border-radius: 99px; min-height: 6px; }
scale highlight { background: #0a74da; border-radius: 99px; }
switch:checked { background: #0a74da; }
entry, searchentry { background: #e1e1e7; color: #1d1d1f; border: none; border-radius: 8px; }
scrolledwindow { background: transparent; }

window.zs-win.zenova-dark { background: #1e1e22; color: #f0f0f3; }
.zenova-dark .navigation { background: #26262b; border-right-color: #383840; }
.zenova-dark .nav-button { color: #e2e2e8; }
.zenova-dark .nav-button:hover { background: rgba(255,255,255,0.08); }
.zenova-dark .account-card { color: #f0f0f3; }
.zenova-dark .account-subtitle, .zenova-dark .nav-version, .zenova-dark .topbar-hint, .zenova-dark .row-val, .zenova-dark .page-subtitle { color: #a0a0aa; }
.zenova-dark .main-area, .zenova-dark .topbar { background: #1e1e22; border-color: #34343c; }
.zenova-dark .topbar-title, .zenova-dark .page-title, .zenova-dark .metric { color: #f0f0f3; }
.zenova-dark .panel, .zenova-dark .hero-card, .zenova-dark .group-card { background: #28282f; border-color: #3a3a43; }
.zenova-dark .group-row { border-bottom-color: #363640; }
.zenova-dark .hero-icon, .zenova-dark .version-pill { background: #1d3554; color: #6ab0ff; }
.zenova-dark .danger-btn { background: #332023; color: #ff8a8a; border-color: #5c3137; }
.zenova-dark .theme-choice { background: #28282f; border-color: #3d3d46; color: #f0f0f3; }
.zenova-dark .theme-choice:checked { border-color: #4f9cf9; background: #1d3554; color: #8ec4ff; }
.zenova-dark entry, .zenova-dark searchentry { background: #34343c; color: #f0f0f3; }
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


class ControlCenter(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="name.zenova.ControlCenter")
        self.window = None
        self.stack = None

    def do_activate(self):
        if self.window:
            self.window.present()
            return
        display = Gdk.Display.get_default()
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS + b" .navigation .nav-button { min-height: 24px; padding: 3px 8px; margin: 0; } ")
        if display:
            Gtk.StyleContext.add_provider_for_display(display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        self.window = Gtk.ApplicationWindow(application=self, title="Zenova Settings")
        self.window.add_css_class("zs-win")
        self.window.set_default_size(980, 650)
        self.window.set_size_request(680, 500)

        self._iface = Gio.Settings.new("org.gnome.desktop.interface")
        def sync_theme(*_):
            if self._iface.get_string("color-scheme") == "prefer-dark":
                self.window.add_css_class("zenova-dark")
            else:
                self.window.remove_css_class("zenova-dark")
        sync_theme()
        self._iface.connect("changed::color-scheme", sync_theme)

        nav = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        nav.add_css_class("navigation")
        nav.set_size_request(210, -1)

        ver_label = Gtk.Label(label=f"Zenova {os_version_id()}", xalign=1.0)
        ver_label.add_css_class("nav-version")
        nav.append(ver_label)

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
            ("network", "Network", "network-wired-symbolic", "ethernet vpn internet", "connectivity"),
            ("battery", "Battery", "battery-good-symbolic", "power energy", "connectivity"),
            ("general", "General", "preferences-system-symbolic", "system storage date language", "system"),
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
        account_hint = Gtk.Label(label=user_role)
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
            page_scroller = Gtk.ScrolledWindow()
            page_scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            page_scroller.set_child(page)
            self.stack.add_named(page_scroller, name)

            button = Gtk.ToggleButton()
            button.add_css_class("nav-button")
            button.set_halign(Gtk.Align.FILL)
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=9)
            badge_colors = {
                "wifi": "bg-blue", "bluetooth": "bg-blue", "network": "bg-blue",
                "battery": "bg-green", "general": "bg-slate", "appearance": "bg-indigo",
                "displays": "bg-blue", "sound": "bg-red", "notifications": "bg-red",
                "privacy-security": "bg-blue", "users-groups": "bg-teal",
                "software-update": "bg-amber", "desktop-dock": "bg-indigo",
                "wallpaper": "bg-teal", "keyboard": "bg-slate", "mouse": "bg-slate",
                "trackpad": "bg-slate", "printers-scanners": "bg-slate",
            }
            badge = Gtk.Box()
            badge.add_css_class("nav-badge")
            badge.add_css_class(badge_colors.get(name, "bg-slate"))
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
        host_hint = Gtk.Label(label=socket.gethostname())
        host_hint.add_css_class("topbar-hint")
        topbar.append(host_hint)
        main.append(topbar)
        main.append(self.stack)

        # Drag the divider to resize the sidebar; the width is remembered.
        shell = Gtk.Paned(start_child=nav, end_child=main, shrink_start_child=False,
                          shrink_end_child=False, resize_start_child=False)
        saved = Path(GLib.get_user_config_dir()) / "zenova-settings-sidebar"
        try:
            shell.set_position(int(saved.read_text()))
        except (OSError, ValueError):
            shell.set_position(225)
        shell.connect("notify::position", lambda paned, _p: saved.write_text(str(paned.get_position())))
        self.window.set_child(shell)
        self.navigation_history = ["general"]
        self.navigation_history_index = 0
        self._history_navigation = False
        self.nav_buttons["general"].set_active(True)
        self.stack.set_visible_child_name("general")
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
        box.append(self.action_button("Open Network Settings", ["gnome-control-center", "wifi"]))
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
        heading = Gtk.Label(label=title)
        heading.add_css_class("page-title")
        heading.set_xalign(0)
        box.append(heading)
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
        upd_sub = Gtk.Label(label="Check for Zenova OS and Debian package updates", xalign=0)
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

    def appearance_page(self):
        box = self.page(
            "Appearance",
            "Choose Light or Dark mode and a Zenova blue/silver wave wallpaper.",
        )
        mode_label = Gtk.Label(label="Theme Mode", xalign=0)
        mode_label.add_css_class("metric")
        box.append(mode_label)
        mode_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        iface = Gio.Settings.new("org.gnome.desktop.interface")
        is_dark = iface.get_string("color-scheme") == "prefer-dark"
        light_btn = Gtk.ToggleButton(label="Light", active=not is_dark)
        light_btn.add_css_class("theme-choice")
        dark_btn = Gtk.ToggleButton(label="Dark", active=is_dark, group=light_btn)
        dark_btn.add_css_class("theme-choice")
        light_btn.connect("toggled", lambda b: b.get_active() and iface.set_string("color-scheme", "default"))
        dark_btn.connect("toggled", lambda b: b.get_active() and iface.set_string("color-scheme", "prefer-dark"))
        mode_row.append(light_btn)
        mode_row.append(dark_btn)
        box.append(mode_row)
        title = Gtk.Label(label="Wallpaper")
        title.set_xalign(0)
        title.add_css_class("metric")
        box.append(title)
        choices = Gtk.FlowBox()
        choices.set_selection_mode(Gtk.SelectionMode.NONE)
        choices.set_column_spacing(10)
        choices.set_row_spacing(10)
        for label, mode in [
            ("Automatic day / night", "auto"),
            ("Dawn", "dawn"),
            ("Day", "day"),
            ("Sunset", "dusk"),
            ("Night", "night"),
        ]:
            button = Gtk.Button(label=label)
            button.add_css_class("action")
            button.connect(
                "clicked",
                lambda _button, selected=mode: launch(
                    ["/usr/local/bin/zenova-wallpaper", "--set", selected]
                ),
            )
            choices.append(button)
        box.append(choices)
        note = Gtk.Label(
            label="Wallpaper selection is stored in your user settings. Automatic mode updates as the local time changes."
        )
        note.add_css_class("muted")
        note.set_wrap(True)
        note.set_xalign(0)
        box.append(note)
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
        return self.info_page("About", "Zenova OS — A New Era of Computing.", [
            ("Release channel", "Development / pre-alpha"),
            ("Version", os_name()),
            ("Desktop foundation", "Zenova Desktop"),
            ("Project", "Zenova OS"),
        ])


if __name__ == "__main__":
    raise SystemExit(ControlCenter().run())
