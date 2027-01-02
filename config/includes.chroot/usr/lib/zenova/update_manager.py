#!/usr/bin/python3
"""Zenova Update Manager: review and selectively install OS and desktop updates."""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import threading
import urllib.request

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, GLib, Gtk

from package_routes import application_packages, parse_upgrade_lines, pinned_specs, route

from update_core import (MAX_OS_PACKAGE_BYTES, friendly_error, human_size, is_newer_version,
                         verify_release_signature, verify_sha256_file)

OS_BASE = "https://github.com/Tifebot/zenova-os/releases/download/zenova-os-update/"
OS_KEY = "/usr/share/zenova/update-key.gpg"
OS_ASSET = re.compile(r"zenova-system_([0-9][A-Za-z0-9.+~-]*)_all\.deb")


def _download(url: str, limit: int) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "Zenova-Update-Manager"})
    with urllib.request.urlopen(request, timeout=60) as response:
        payload = response.read(limit + 1)
    if len(payload) > limit:
        raise ValueError("The update download exceeds the safety limit.")
    return payload


def release_notes(installed: str) -> str:
    """Plain-language changes for every published version newer than the installed one."""
    text = _download(OS_BASE + "NOTES.txt", 300_000).decode("utf-8", "replace")

    def number(version):
        return tuple(int(part) for part in re.findall(r"\d+", version)[:3])

    shown, keep = [], False
    for line in text.splitlines():
        header = re.match(r"## (\d+\.\d+\.\d+)", line)
        if header:
            keep = number(header.group(1)) > number(installed)
            if keep:
                shown.append(f"\nVersion {header.group(1)}")
        elif keep and line.strip():
            shown.append(line)
    return "\n".join(shown).strip()


def find_os_release():
    """Newest (version, url, sha256) of the Zenova system package."""
    sums = _download(OS_BASE + "SHA256SUMS", 64_000)
    verify_release_signature(sums, _download(OS_BASE + "SHA256SUMS.asc", 16_000), OS_KEY)
    newest = None
    for line in sums.decode("utf-8").splitlines():
        parts = line.split()
        match = OS_ASSET.fullmatch(parts[1].lstrip("*")) if len(parts) == 2 else None
        if match and not re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]):
            raise ValueError("The Zenova update checksum is invalid.")
        if match and (newest is None or is_newer_version(match.group(1), newest[0])):
            newest = (match.group(1), OS_BASE + match.group(0), parts[0])
    if newest is None:
        raise RuntimeError("No Zenova system update has been published.")
    return newest


def remote_size(url: str) -> int:
    request = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "Zenova-Update-Manager"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return int(response.headers.get("Content-Length") or 0)
    except (OSError, ValueError):
        return 0


def apt_size(spec: str) -> int:
    out = subprocess.run(["apt-cache", "show", "--no-all-versions", spec],
                         text=True, capture_output=True, timeout=30, check=False).stdout
    match = re.search(r"^Size: (\d+)", out, re.M)
    return int(match.group(1)) if match else 0


class ZenovaUpdater(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="name.zenova.Updater")
        self.updates = []
        self.check_buttons = {}
        self.busy = False
        self.zenova_update = None

    def do_activate(self):
        if getattr(self, "window", None):
            self.window.present()
            return
        self.window = Gtk.ApplicationWindow(application=self, title="Zenova Update Manager")
        self.window.set_default_size(980, 700)
        self.window.set_size_request(720, 520)
        self.window.set_child(self.build_ui())
        self.window.present()
        self.check_updates()

    def build_ui(self):
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        root.set_margin_top(22); root.set_margin_bottom(22)
        root.set_margin_start(24); root.set_margin_end(24)

        heading = Gtk.Label(label="Software Update")
        heading.add_css_class("title-1"); heading.set_xalign(0)
        root.append(heading)
        intro = Gtk.Label(label="Update Zenova OS, security patches and system components. Application updates are available in Zenova Store → Updates.")
        intro.set_wrap(True); intro.set_xalign(0)
        root.append(intro)

        self.status = Gtk.Label(label="Ready to check for updates.")
        self.status.set_xalign(0); self.status.set_wrap(True)
        self.status.add_css_class("dim-label")
        root.append(self.status)
        self.notes = Gtk.Label(xalign=0, yalign=0, wrap=True, selectable=True)
        notes_scroll = Gtk.ScrolledWindow(min_content_height=150, child=self.notes)
        self.notes_box = Gtk.Expander(label="What’s new", expanded=True, child=notes_scroll, visible=False)
        root.append(self.notes_box)
        self.progress = Gtk.ProgressBar(show_text=True, visible=False)
        root.append(self.progress)

        split = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        provider = Gtk.CssProvider()
        provider.load_from_data(b""".up-card { border: 1px solid alpha(currentColor, 0.18); border-radius: 16px; padding: 14px;
          background: alpha(currentColor, 0.04); }
        .up-pill { border-radius: 99px; padding: 4px 16px; }
        .up-card list { background: transparent; }
        .up-card list row { border-radius: 12px; margin: 3px 0; border: 1px solid alpha(currentColor, 0.15); }
        .up-card list row:selected { background: #3d6fe8; color: #ffffff; }
        .up-card textview, .up-card textview text { background: transparent; }""")
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), provider, 800)
        split.set_wide_handle(True)
        split.set_vexpand(True)

        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        list_heading = Gtk.Label(label="AVAILABLE UPDATES")
        list_heading.add_css_class("heading"); list_heading.set_xalign(0)
        left.append(list_heading)
        self.count_label = Gtk.Label(label="Check for updates to see what's available.")
        self.count_label.set_xalign(0); self.count_label.add_css_class("dim-label")
        left.append(self.count_label)

        list_scroll = Gtk.ScrolledWindow()
        list_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        list_scroll.set_min_content_width(340)
        self.update_list = Gtk.ListBox()
        self.update_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.update_list.add_css_class("boxed-list")
        self.update_list.connect("row-selected", self.on_update_selected)
        list_scroll.set_child(self.update_list)
        list_scroll.set_vexpand(True)
        left.append(list_scroll)

        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        detail_heading = Gtk.Label(label="UPDATE DETAILS")
        detail_heading.add_css_class("heading"); detail_heading.set_xalign(0)
        right.append(detail_heading)
        self.detail_title = Gtk.Label(label="Select an update")
        self.detail_title.add_css_class("title-2"); self.detail_title.set_xalign(0)
        self.detail_title.set_wrap(True)
        right.append(self.detail_title)
        self.detail_version = Gtk.Label(label="Choose an update on the left to inspect it.")
        self.detail_version.set_xalign(0); self.detail_version.set_wrap(True)
        self.detail_version.add_css_class("dim-label")
        right.append(self.detail_version)
        detail_scroll = Gtk.ScrolledWindow()
        detail_scroll.set_vexpand(True)
        self.details = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        self.details.set_left_margin(10); self.details.set_right_margin(10)
        detail_scroll.set_child(self.details)
        right.append(detail_scroll)
        self.technical = ""
        self.technical_button = Gtk.Button(label="Show technical details", visible=False)
        self.technical_button.connect("clicked", lambda *_: self.set_details(self.technical))
        right.append(self.technical_button)

        for panel in (left, right):
            panel.add_css_class("up-card")
        right.set_margin_start(6); left.set_margin_end(6)
        split.set_start_child(left); split.set_end_child(right)
        split.set_resize_start_child(True); split.set_shrink_start_child(False)
        root.append(split)

        controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.check_button = Gtk.Button(label="Check for updates")
        self.check_button.connect("clicked", self.check_updates)
        controls.append(self.check_button)
        self.refresh_button = Gtk.Button(label="Refresh Debian lists")
        self.refresh_button.set_tooltip_text("Refresh system package lists (requires administrator authorization)")
        self.refresh_button.connect("clicked", self.refresh_lists)
        controls.append(self.refresh_button)
        self.select_all_button = Gtk.Button(label="Select all")
        self.select_all_button.connect("clicked", lambda *_: self.set_all_selected(True))
        controls.append(self.select_all_button)
        self.select_none_button = Gtk.Button(label="Select none")
        self.select_none_button.connect("clicked", lambda *_: self.set_all_selected(False))
        controls.append(self.select_none_button)
        controls.append(Gtk.Box(hexpand=True))
        self.install_button = Gtk.Button(label="Download and install selected")
        self.install_button.add_css_class("suggested-action")
        self.install_button.set_sensitive(False)
        self.install_button.connect("clicked", self.install_selected)
        controls.append(self.install_button)
        for control in (self.check_button, self.refresh_button, self.select_all_button,
                        self.select_none_button, self.install_button):
            control.add_css_class("up-pill")
        controls.add_css_class("up-card")
        root.append(controls)

        note = Gtk.Label(label="Updates are installed only after you approve them. Administrator authentication may be required. Updates that would remove packages are blocked.")
        note.set_wrap(True); note.set_xalign(0); note.add_css_class("dim-label")
        root.append(note)

        return root

    def set_details(self, value):
        self.details.get_buffer().set_text(value)

    def show_problem(self, status, raw):
        self.technical = raw
        self.technical_button.set_visible(True)
        message = friendly_error(f"{status} {raw}")
        self.status.set_text(message)
        self.set_details(message)

    def set_progress(self, fraction, text):
        self.progress.set_visible(True)
        self.progress.set_fraction(fraction)
        self.progress.set_text(text)
        return GLib.SOURCE_REMOVE

    def run_apt(self, command):
        """Run apt and turn its status lines into the percentage bar."""
        command = command[:2] + ["-o", "APT::Status-Fd=1", "-o", "DPkg::Lock::Timeout=120"] + command[2:]
        process = subprocess.Popen(command, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        output = []
        for line in process.stdout:
            parts = line.split(":")
            if parts[0] in ("dlstatus", "pmstatus") and len(parts) > 2:
                try:
                    fraction = min(1.0, float(parts[2]) / 100)
                except ValueError:
                    continue
                verb = "Downloading" if parts[0] == "dlstatus" else "Installing"
                GLib.idle_add(self.set_progress, fraction, f"{verb}… {fraction:.0%}")
            else:
                output.append(line)
        return process.wait(), "".join(output[-200:])

    def set_busy(self, busy):
        self.busy = busy
        self.check_button.set_sensitive(not busy)
        self.refresh_button.set_sensitive(not busy)
        self.install_button.set_sensitive(not busy and any(
            button.get_active() for button in self.check_buttons.values()
        ))

    def run_worker(self, fn):
        if self.busy:
            return
        self.set_busy(True)
        threading.Thread(target=fn, daemon=True).start()

    def check_updates(self, *_):
        self.status.set_text("Checking Zenova and cached Debian package lists…")
        self.progress.set_visible(False)
        self.technical_button.set_visible(False)
        self.run_worker(self._check_worker)

    def refresh_lists(self, *_):
        self.status.set_text("Refreshing Debian package lists… Administrator authorization may be required.")
        self.run_worker(self._refresh_worker)

    def _refresh_worker(self):
        try:
            result = subprocess.run(["pkexec", "apt-get", "update"], text=True,
                                    capture_output=True, timeout=900, check=False)
            if result.returncode:
                GLib.idle_add(self.finish_check, [], "Debian list refresh was cancelled or failed.",
                              (result.stdout + "\n" + result.stderr)[-7000:])
                return
            self._check_worker()
        except (OSError, subprocess.TimeoutExpired) as exc:
            GLib.idle_add(self.finish_check, [], "Debian list refresh failed.", str(exc))

    def show_notes(self, text):
        self.notes.set_text(text)
        self.notes_box.set_visible(bool(text))

    def _check_worker(self):
        try:
            installed = subprocess.run(["dpkg-query", "-W", "-f=${Version}", "zenova-system"],
                                       capture_output=True, text=True, timeout=20).stdout.strip() or "0.0.0"
            GLib.idle_add(self.show_notes, release_notes(installed))
        except Exception:
            # Notes are extra information: never block the update check.
            GLib.idle_add(self.show_notes, "")
        try:
            result = subprocess.run(
                ["apt-get", "-s", "upgrade"], text=True, capture_output=True,
                timeout=180, check=False,
            )
            if result.returncode:
                GLib.idle_add(self.finish_check, [], "APT could not calculate the available updates.", result.stderr[-7000:])
                return
            application_packages.cache_clear()
            apps = application_packages()
            updates = [item for item in parse_upgrade_lines(result.stdout) if route(item, apps) == "system"]
            component_note = ""
            try:
                target, url, digest = find_os_release()
                installed_result = subprocess.run(
                    ["dpkg-query", "-W", "-f=" + "$" + "{Version}", "zenova-system"],
                    text=True, capture_output=True, timeout=15, check=False,
                )
                installed = installed_result.stdout.strip() if installed_result.returncode == 0 else "0"
                if is_newer_version(target, installed):
                    updates.append({
                        "name": "Zenova OS",
                        "installed": installed,
                        "version": target,
                        "raw": f"Zenova OS {installed} → {target}",
                        "kind": "zenova",
                        "url": url,
                        "digest": digest,
                        "release_notes": "Updates to Zenova's desktop, Settings and boot screen.",
                    })
            except (OSError, ValueError, RuntimeError, json.JSONDecodeError, subprocess.TimeoutExpired) as exc:
                component_note = f"\\nZenova component release check unavailable: {exc}"
            for item in updates:
                item["size"] = (remote_size(item["url"]) if item["kind"] == "zenova"
                                else apt_size(f'{item["name"]}={item["version"]}'))
            total = human_size(sum(item["size"] for item in updates))
            status = f"{len(updates)} update(s) available. Download size: {total or 'unknown'}." if updates else (
                "Update check incomplete — the Zenova component feed could not be checked." if component_note
                else "No updates found in the Zenova feed or cached Debian lists."
            )
            detail = "\n".join(f'{item["name"]}  {human_size(item["size"])}' for item in updates) if updates else "No software updates are currently available."
            if component_note:
                GLib.idle_add(self.finish_check, updates, friendly_error(component_note), friendly_error(component_note))
                GLib.idle_add(self.offer_technical, component_note)
            else:
                GLib.idle_add(self.finish_check, updates, status, detail)
        except (OSError, subprocess.TimeoutExpired) as exc:
            GLib.idle_add(self.finish_check, [], "Update check failed.", str(exc))

    def offer_technical(self, raw):
        self.technical = raw
        self.technical_button.set_visible(True)
        return GLib.SOURCE_REMOVE

    def finish_check(self, updates, status, detail):
        failed = "failed" in status.lower() or "could not" in status.lower()
        if failed:
            raw, detail = detail, friendly_error(f"{status} {detail}")
            status = detail
            self.offer_technical(raw)
        self.updates = updates
        self.check_buttons = {}
        child = self.update_list.get_first_child()
        while child:
            next_child = child.get_next_sibling()
            self.update_list.remove(child)
            child = next_child
        for update in updates:
            row_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            row_box.set_margin_top(9); row_box.set_margin_bottom(9)
            row_box.set_margin_start(9); row_box.set_margin_end(9)
            check = Gtk.CheckButton()
            check.set_active(True)
            check.connect("toggled", self.on_selection_changed)
            labels = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            labels.set_hexpand(True)
            name = Gtk.Label(label=update["name"])
            name.set_xalign(0); name.set_ellipsize(3)
            version = Gtk.Label(label=f'{update["installed"]}  →  {update["version"]}   {human_size(update.get("size", 0))}')
            version.set_xalign(0); version.add_css_class("dim-label")
            labels.append(name); labels.append(version)
            row_box.append(check); row_box.append(labels)
            row = Gtk.ListBoxRow()
            row.set_child(row_box)
            self.update_list.append(row)
            self.check_buttons[update["name"]] = check
        self.status.set_text(status)
        self.count_label.set_text(f"{len(updates)} update(s) found · selected updates will be installed")
        self.set_details(detail)
        self.detail_title.set_text("Select an update")
        self.detail_version.set_text("Choose an update on the left to inspect its description and changelog.")
        self.set_busy(False)
        self.install_button.set_sensitive(bool(updates))
        return GLib.SOURCE_REMOVE

    def on_selection_changed(self, *_):
        selected = sum(1 for button in self.check_buttons.values() if button.get_active())
        self.count_label.set_text(f"{len(self.updates)} update(s) found · {selected} selected")
        self.install_button.set_sensitive(not self.busy and selected > 0)

    def set_all_selected(self, selected):
        for button in self.check_buttons.values():
            button.set_active(selected)

    def on_update_selected(self, _listbox, row):
        if row is None:
            return
        index = row.get_index()
        if index < 0 or index >= len(self.updates):
            return
        update = self.updates[index]
        self.detail_title.set_text(update["name"])
        self.detail_version.set_text(f'Installed: {update["installed"]}    Available: {update["version"]}')
        if update.get("kind") == "zenova":
            self.set_details("WHAT'S NEW / FIXED\n\n" + update.get("release_notes", "No release notes were published."))
            return
        self.set_details("Loading package description and changelog…")
        self.run_worker(lambda: self._load_details_worker(update))

    def _load_details_worker(self, update):
        try:
            info = subprocess.run(
                ["apt-cache", "show", f'{update["name"]}={update["version"]}'],
                text=True, capture_output=True, timeout=30, check=False,
            )
            description = []
            in_description = False
            for line in info.stdout.splitlines():
                if line.startswith("Description:"):
                    in_description = True
                    description.append(line.partition(":")[2].strip())
                elif in_description and (line.startswith(" ") or line.startswith(".")):
                    description.append(line.strip() or "")
                elif in_description:
                    break
            changelog = subprocess.run(
                ["apt-get", "changelog", update["name"]],
                text=True, capture_output=True, timeout=45, check=False,
            )
            body = "\n".join(description).strip() or "No package description is available from the configured repositories."
            if changelog.returncode == 0 and changelog.stdout.strip():
                body += "\n\nCHANGELOG / BUG FIXES\n" + changelog.stdout[-12000:]
            else:
                body += "\n\nCHANGELOG\nThe repository does not provide a downloadable changelog for this package. The package description above is the available release information.\n"
                if changelog.stderr.strip():
                    body += "\n" + changelog.stderr[-1500:]
            GLib.idle_add(self.set_details, body)
        except (OSError, subprocess.TimeoutExpired) as exc:
            GLib.idle_add(self.set_details, f"Could not load update details: {exc}")
        finally:
            GLib.idle_add(self.set_busy, False)

    def install_selected(self, *_):
        chosen = [item for item in self.updates
                  if item["name"] in self.check_buttons and self.check_buttons[item["name"]].get_active()]
        if not chosen or self.busy:
            return
        self.status.set_text(f"Preparing to install {len(chosen)} selected update(s)…")
        self.run_worker(lambda: self._install_worker(chosen))

    def _install_worker(self, chosen):
        package_path = None
        logs = []
        try:
            component = next((item for item in chosen if item.get("kind") == "zenova"), None)
            apt_updates = [item for item in chosen if item.get("kind") == "apt"]
            if component:
                request = urllib.request.Request(component["url"], headers={"User-Agent": "Zenova-Update-Manager"})
                downloaded = 0
                with tempfile.NamedTemporaryFile(prefix="zenova-components-", suffix=".deb", delete=False) as package:
                    package_path = package.name
                    with urllib.request.urlopen(request, timeout=300) as response:
                        total = int(response.headers.get("Content-Length") or 0)
                        if total > MAX_OS_PACKAGE_BYTES:
                            raise ValueError("The Zenova component package exceeds the 5 GiB safety limit.")
                        last_reported = -1.0
                        while chunk := response.read(256 * 1024):
                            downloaded += len(chunk)
                            if downloaded > MAX_OS_PACKAGE_BYTES:
                                raise ValueError("The Zenova component package exceeds the 5 GiB safety limit.")
                            package.write(chunk)
                            if total:
                                done = min(1.0, downloaded / total)
                                if done - last_reported >= 0.005 or done >= 1.0:
                                    last_reported = done
                                    GLib.idle_add(self.set_progress, done,
                                                  f"Downloading… {done:.0%} of {human_size(total)}")
                if not verify_sha256_file(package_path, component["digest"]):
                    raise ValueError("The Zenova package failed SHA-256 verification; it was not installed.")
                GLib.idle_add(self.set_progress, 0.0, "Installing…")
                code, output = self.run_apt(
                    ["pkexec", "apt-get", "install", "-y", "--no-remove", "--no-install-recommends", package_path])
                logs.append(output)
                if code:
                    GLib.idle_add(self.finish_install, False, "Zenova OS installation failed.", "\n".join(logs)[-9000:])
                    return
            if apt_updates:
                specs = pinned_specs(apt_updates)
                simulation = subprocess.run(
                    ["apt-get", "-s", "--no-remove", "--only-upgrade",
                     "--no-install-recommends", "install", "--", *specs],
                    text=True, capture_output=True, timeout=180, check=False,
                )
                if simulation.returncode or any(line.startswith("Remv ") for line in simulation.stdout.splitlines()):
                    GLib.idle_add(self.finish_install, False,
                                  "The selected updates cannot be installed safely without removing packages.",
                                  (simulation.stdout + "\n" + simulation.stderr)[-7000:])
                    return
                planned = parse_upgrade_lines(simulation.stdout)
                approved_plan = {(item["name"], item["version"]) for item in apt_updates}
                current_plan = {(item["name"], item["version"]) for item in planned}
                if current_plan != approved_plan:
                    GLib.idle_add(self.finish_install, False,
                                  "APT's plan no longer matches the updates you selected. Check for updates again.",
                                  simulation.stdout[-7000:])
                    return
                code, output = self.run_apt(
                    ["pkexec", "apt-get", "--no-remove", "--only-upgrade",
                     "--no-install-recommends", "install", "-y", "--", *specs])
                logs.append(output)
                if code:
                    GLib.idle_add(self.finish_install, False, "System package installation failed.", "\n".join(logs)[-9000:])
                    return
            GLib.idle_add(self.finish_install, True, "Selected updates installed successfully. Restart if requested.", "\n".join(logs)[-9000:] or "No changes were required.")
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            GLib.idle_add(self.finish_install, False, "Update installation failed safely.", str(exc))
        finally:
            if package_path and os.path.exists(package_path):
                os.unlink(package_path)

    def finish_install(self, success, status, detail):
        if success:
            self.set_progress(1.0, "Done")
            self.status.set_text("Update installed. Log out and back in to finish.")
            self.set_details("Everything was installed successfully.")
            self.offer_technical(detail)
        else:
            self.progress.set_visible(False)
            self.show_problem(status, detail)
        self.set_busy(False)
        if success:
            self.updates = []
            self.check_buttons = {}
            child = self.update_list.get_first_child()
            while child:
                next_child = child.get_next_sibling()
                self.update_list.remove(child)
                child = next_child
            self.count_label.set_text("Installation complete. Check again for remaining updates.")
            self.install_button.set_sensitive(False)
        return GLib.SOURCE_REMOVE


if __name__ == "__main__":
    raise SystemExit(ZenovaUpdater().run())
