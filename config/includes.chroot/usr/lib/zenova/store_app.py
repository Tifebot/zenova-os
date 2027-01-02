#!/usr/bin/python3
"""Zenova Store with compact app cards and package details."""
import shutil
import subprocess
import sys
import store_core as core
from product_ui import Product, Gtk, Gio, GLib, box, card, label, button, clear, background, choose_file


WINDOWS_RUN = "/usr/lib/zenova/windows_run.py"


class Store(Product):
    def __init__(self):
        super().__init__("Store", "store-logo.png",
                         ["Discover", "Create", "Work", "Develop", "Games", "Windows", "Updates"])
        self.catalog = core.catalog()
        self.installed = {}
        self.updates = {}
        self.releases = {}
        self.selected_updates = set()
        self.update_checks = {}
        self.update_action_button = None
        self.download_action_button = None
        self.query = ""
        self.detail = None
        self.details = {}
        self.detail_generation = 0
        self.busy = False
        self.checking_updates = False
        self.available_games = None
        self.search_generation = 0
        self.search_results = []
        self.status = "Loading package information…"

    def do_activate(self):
        super().do_activate()
        if not getattr(self, "_started", False):
            self._started = True
            self.refresh_packages()

    def refresh_packages(self, user_initiated=False):
        if self.checking_updates:
            return
        if user_initiated:
            self.checking_updates = True
            if self.window:
                self.show_page("Updates")
        def work():
            installed = core.installed()
            updates, feed_error, releases = core.available_updates(installed)
            games = set()
            for item in self.catalog:
                if item.get("category") == "Linux Games":
                    try:
                        if core.package_available(item["pkg"]):
                            games.add(item["pkg"])
                    except (OSError, RuntimeError, subprocess.SubprocessError):
                        pass
            return installed, updates, feed_error, releases, games
        def done(value, error):
            self.checking_updates = False
            if error:
                self.status = error
            else:
                self.installed, self.updates, feed_error, self.releases, self.available_games = value
                self.selected_updates.intersection_update(self.updates)
                self.status = feed_error or "Application update information is current."
            if self.window:
                self.show_page(self.page_name)
        background(work, done)

    def show_page(self, name):
        if name != self.page_name:
            self.detail = None
            self.query = ""
        super().show_page(name)

    def render(self, name):
        if self.detail:
            self.render_detail()
            return
        descriptions = {
            "Discover": "Find useful apps for your everyday workflow.",
            "Create": "Tools for design, audio and video creation.",
            "Work": "Get productive with your documents and communication.",
            "Develop": "Developer tools for building and shipping software.",
            "Games": "Explore games available for Zenova and Debian.",
            "Updates": "Keep your Zenova apps secure and up to date.",
            "Windows": "Run Windows programs with Wine. Many work, some do not.",
        }
        self.heading(name, descriptions.get(name, "Explore applications for Zenova."))
        search = Gtk.SearchEntry(placeholder_text="Search apps and packages")
        search.set_text(self.query)
        self.body.append(search)
        self.results = box(spacing=12)
        self.body.append(self.results)
        search.connect("search-changed", self.search_changed)
        self.render_results()

    def search_changed(self, field):
        self.query = field.get_text().strip()
        self.search_generation += 1
        generation = self.search_generation
        if not self.query:
            self.search_results = []
            self.render_results()
            return
        def done(value, error):
            if generation != self.search_generation or self.detail:
                return
            self.search_results = value or []
            if error:
                self.status = error
            self.render_results()
        background(lambda: core.search(self.query), done)

    def render_results(self):
        clear(self.results)
        query = self.query.casefold()
        if self.page_name == "Updates" and not query:
            self.render_updates()
            return
        if self.page_name == "Windows" and not query:
            self.render_windows()
            return
        if self.page_name == "Games":
            self.render_games(query)
            return
        items = [i for i in self.catalog if
                 (query and query in (i["name"] + " " + i["subtitle"]).casefold()) or
                 (not query and (self.page_name == "Discover" and i["category"] in ("Built-in", "Discover") or
                                 i["category"] == self.page_name))]
        if query:
            known = {i["pkg"] for i in items}
            items.extend(i for i in self.search_results if i["pkg"] not in known)
        self.results.append(label(f"{len(items)} app(s) and package(s)", "muted"))
        grid = Gtk.Grid(column_spacing=12, row_spacing=12, column_homogeneous=True)
        grid.set_valign(Gtk.Align.START)
        for index, item in enumerate(items):
            grid.attach(self.app_card(item), index % 2, index // 2, 1, 1)
        self.results.append(grid)
        if not items:
            self.results.append(label("No matching applications.", "muted"))

    def render_updates(self):
        def update_only(pkg):
            self.selected_updates = {pkg}
            self.install_selected_updates()

        def update_all():
            self.selected_updates = set(self.updates)
            self.install_selected_updates()

        actions = box(False, 8)
        self.update_action_button = button("Update selected", self.install_selected_updates)
        self.download_action_button = button("Download selected", self.download_selected_updates)
        actions.append(self.update_action_button)
        actions.append(self.download_action_button)
        check_button = button("Check for Updates", lambda: self.refresh_packages(user_initiated=True), True)
        check_button.set_sensitive(not self.checking_updates)
        actions.append(check_button)
        if self.checking_updates:
            progress = box(False, 10)
            spinner = Gtk.Spinner()
            spinner.start()
            progress.append(spinner)
            progress.append(label("Checking for updates…", "muted"))
            self.results.append(progress)
        if self.updates:
            actions.append(button("Update All", update_all, True))
        self.results.append(actions)
        self.results.append(label(f"{len(self.updates)} package update(s)", "subheading"))
        self.update_checks = {}
        for pkg, update in sorted(self.updates.items(), key=lambda pair: pair[1].get("name", pair[0]).casefold()):
            item = next((i for i in self.catalog if i["pkg"] == pkg), None) or dict(
                name=update.get("name", pkg), pkg=pkg, category="Package",
                subtitle="Application update", icon="package-x-generic-symbolic")
            panel = card()
            row = box(False, 12)
            check = Gtk.CheckButton(active=pkg in self.selected_updates, valign=Gtk.Align.CENTER)
            check.connect("toggled", lambda control, key=pkg: self.toggle_update(key, control.get_active()))
            self.update_checks[pkg] = check
            row.append(check)
            row.append(Gtk.Image(icon_name=item["icon"], pixel_size=32))
            details = box(spacing=2)
            details.set_hexpand(True)
            details.append(label(update.get("name", item["name"]), "subheading"))
            details.append(label(f'{update["installed"]}  →  {update["version"]}', "muted"))
            details.append(label(item["subtitle"], "muted"))
            row.append(details)
            row.append(button("Details", lambda selected=item: self.open_detail(selected)))
            row.append(button("Update", lambda key=pkg: update_only(key), True))
            panel.append(row)
            self.results.append(panel)
        current = [i for i in self.catalog if i["pkg"].startswith("zenova-app-")
                   and (i["pkg"] in self.installed or core.bundled_app_version(i["pkg"]))
                   and i["pkg"] not in self.updates]
        if current:
            panel = card()
            panel.append(label("Up to Date", "subheading"))
            for item in current:
                row = box(False, 10)
                row.append(Gtk.Image(icon_name=item["icon"], pixel_size=24))
                version = self.installed.get(item["pkg"]) or core.bundled_app_version(item["pkg"])
                name = label(f'{item["name"]}  ·  Version {version}')
                name.set_hexpand(True)
                row.append(name)
                row.append(label("Current", "muted"))
                panel.append(row)
            self.results.append(panel)
        self.results.append(label(self.status, "muted"))
        self.update_selection_changed()

    def toggle_update(self, pkg, selected):
        if selected:
            self.selected_updates.add(pkg)
        else:
            self.selected_updates.discard(pkg)
        self.update_selection_changed()

    def update_selection_changed(self):
        count = len(self.selected_updates.intersection(self.updates))
        if self.update_action_button:
            self.update_action_button.set_sensitive(count > 0 and not self.busy)
        if self.download_action_button:
            self.download_action_button.set_sensitive(count > 0 and not self.busy)

    def selected_update_items(self):
        return [self.updates[pkg] for pkg in sorted(self.selected_updates) if pkg in self.updates]

    def install_selected_updates(self):
        chosen = self.selected_update_items()
        if not chosen or self.busy:
            return
        names = ", ".join(update.get("name", update.get("pkg", "package")) for update in chosen)
        def start():
            self.busy = True
            self.update_selection_changed()
            def work():
                completed = []
                for update in chosen:
                    core.install_update(update)
                    completed.append(update.get("name", update.get("pkg", "package")))
                return completed
            def done(completed, error):
                self.busy = False
                if error:
                    prefix = "Completed before the failure: " + ", ".join(completed or []) + ". " if completed else ""
                    self.message(prefix + error)
                else:
                    self.message("Selected updates installed: " + ", ".join(completed or []) + ".")
                self.refresh_packages()
            background(work, done)
        self.confirm("Update selected applications?", names + ". Administrator authorization may be required.", start)

    def download_selected_updates(self):
        chosen = self.selected_update_items()
        if not chosen or self.busy:
            return
        choose_file(self.window, "Choose where to save updates", "folder",
                    lambda directory: self.download_updates_to(directory, chosen))

    def download_updates_to(self, directory, chosen):
        if self.busy:
            return
        self.busy = True
        self.update_selection_changed()
        def work():
            saved = []
            for update in chosen:
                saved.append(core.download_update(update, directory))
            return saved
        def done(saved, error):
            self.busy = False
            self.update_selection_changed()
            if error:
                self.message("Download failed: " + error)
            else:
                self.message(f"Downloaded {len(saved or [])} selected update package(s) to {directory}.")
        background(work, done)


    def render_windows(self):
        ready = shutil.which("wine") is not None
        setup = card()
        setup.append(label("Windows support is installed" if ready else "Set up Windows support", "subheading"))
        setup.append(label("Download a program’s .exe or .msi from its maker, then double-click it in Files. "
                           "Wine is not a sandbox: only open programs you trust.", "muted"))
        actions = box(False, 8)
        if ready:
            actions.append(button("Open a Windows program…", lambda: self.spawn(["python3", WINDOWS_RUN])))
            actions.append(button("Uninstall Windows programs", lambda: self.spawn(["wine", "uninstaller"])))
        else:
            actions.append(button("Install Wine (large download)", self.install_wine, True))
        setup.append(actions)
        self.results.append(setup)
        for name, about, url in (("Notepad++", "Text editor", "https://notepad-plus-plus.org/downloads/"),
                                 ("7-Zip", "Archive tool", "https://www.7-zip.org/download.html"),
                                 ("IrfanView", "Image viewer", "https://www.irfanview.com/")):
            panel = card()
            panel.append(label(name, "subheading"))
            panel.append(label(about + " · Untested on Zenova", "muted"))
            site = button("Get from official site", lambda u=url: Gio.AppInfo.launch_default_for_uri(u, None))
            site.set_halign(Gtk.Align.START)
            panel.append(site)
            self.results.append(panel)

    def spawn(self, command):
        try:
            subprocess.Popen(command, start_new_session=True)
        except OSError as error:
            self.message(str(error))

    def install_wine(self):
        self.message("Installing Wine. This can take a while; keep the Store open.")

        def work():
            done = subprocess.run(["pkexec", "/bin/sh", "/usr/lib/zenova/windows-setup.sh"],
                                  capture_output=True, text=True, timeout=3600, check=False)
            if done.returncode:
                raise RuntimeError("Wine was not installed. Check your internet connection and try again.")

        def done(_value, error):
            self.message(str(error) if error else "Windows support is ready.")
            self.show_page("Windows")
        background(work, done)

    def render_games(self, query=""):
        query = query.casefold()
        self.results.append(label("Linux Games", "subheading"))
        self.results.append(label("Debian games available from your configured repositories. Only packages with an install candidate are shown.", "muted"))
        games = [item for item in self.catalog if item.get("category") == "Linux Games"
                 and (not query or query in (item["name"] + " " + item["subtitle"]).casefold())]
        if self.available_games is None:
            self.results.append(label("Checking which games are available…", "muted"))
            return
        available = [item for item in games if item["pkg"] in self.available_games]
        if available:
            grid = Gtk.Grid(column_spacing=12, row_spacing=12, column_homogeneous=True)
            for index, item in enumerate(available):
                grid.attach(self.app_card(item), index % 2, index // 2, 1, 1)
            self.results.append(grid)
        else:
            self.results.append(label("No supported Linux games were found in the currently configured repositories.", "muted"))

    def app_card(self, item):
        tile = Gtk.Button()
        tile.add_css_class("card")
        tile.set_size_request(220, 76)
        tile.set_valign(Gtk.Align.START)
        tile.set_vexpand(False)
        row = box(False, 12)
        image = Gtk.Image.new_from_icon_name(item.get("icon", "package-x-generic-symbolic"))
        image.set_pixel_size(28)
        if item.get("desktop"):
            try:
                app = Gio.DesktopAppInfo.new(item["desktop"])
                if app and app.get_icon():
                    image = Gtk.Image.new_from_gicon(app.get_icon())
                    image.set_pixel_size(32)
            except (TypeError, GLib.Error):
                pass
        row.append(image)
        text = box(spacing=2)
        text.set_hexpand(True)
        text.append(label(item["name"], "subheading"))
        text.append(label(item["subtitle"], "muted"))
        row.append(text)
        row.append(label("Details ›", "muted"))
        tile.set_child(row)
        tile.connect("clicked", lambda *_: self.open_detail(item))
        return tile

    def open_detail(self, item):
        self.detail = item
        self.details = {}
        self.detail_generation += 1
        generation = self.detail_generation
        self.show_page(self.page_name)
        def work():
            pkg = item["pkg"]
            update = self.updates.get(pkg, {})
            meta = ({"Version": update.get("version", self.installed.get(pkg, "OS built-in")),
                     "Description": item["subtitle"]} if item.get("category") == "Built-in" else core.metadata(pkg))
            changelog, date = core.local_changelog(pkg) if not pkg.startswith("zenova-app-") else ("", "")
            release = self.releases.get(pkg, {})
            if release.get("changes"):
                changelog = "\n".join(release["changes"])
            launcher = core.desktop_for_package(item["pkg"]) if item["pkg"] in self.installed and not item.get("desktop") else ""
            return dict(meta=meta, changelog=changelog, date=date, launcher=launcher,
                        installed_date=core.installed_date(item["pkg"]))
        def done(value, error):
            if self.detail_generation != generation or self.detail is not item:
                return
            self.details = value or {"error": error}
            self.show_page(self.page_name)
        background(work, done)

    def render_detail(self):
        item = self.detail
        back = Gtk.Button()
        back_content = box(False, 5)
        back_content.append(Gtk.Image.new_from_icon_name("go-previous-symbolic"))
        back_content.append(label(self.page_name))
        back.set_child(back_content)
        back.set_halign(Gtk.Align.START)
        back.add_css_class("flat")
        back.add_css_class("back-button")
        back.connect("clicked", lambda *_: self.back())
        self.body.append(back)
        self.heading(item["name"], item["subtitle"])
        panel = card()
        pkg = item["pkg"]
        version = self.installed.get(pkg)
        if not version and pkg.startswith("zenova-app-"):
            bundled = core.bundled_app_version(pkg)
            version = ("OS built-in · " + bundled) if bundled else ""
        update = self.updates.get(pkg)
        if not version and update and update.get("members"):
            version = update["installed"]
        meta = self.details.get("meta", {})
        panel.append(label("Installed · " + version if version else "Not installed", "subheading"))
        panel.append(label("Available version · " + meta.get("Version", "Unknown"), "muted"))
        if self.details.get("installed_date"):
            panel.append(label("Last installed or updated · " + self.details["installed_date"], "muted"))
        row = box(False)
        if item.get("desktop") and version:
            row.append(button("Open", lambda: self.launch(item["desktop"]), True))
        elif version and self.details.get("launcher"):
            row.append(button("Open", lambda: self.launch_file(self.details["launcher"]), True))
        if update:
            row.append(button("Update", lambda: self.install_update(update), True))
        elif not version and item.get("category") != "Built-in":
            row.append(button("Install", lambda: self.install(pkg), True))
        if pkg == "zenova-system":
            row.append(button("Open Settings", lambda: self.launch("zenova-control-center.desktop")))
        panel.append(row)
        if update and len(update.get("members", [])) > 1:
            panel.append(label("Included packages · " + ", ".join(
                member["name"] for member in update["members"]), "muted"))
        self.body.append(panel)
        description = card()
        description.append(label("About", "subheading"))
        description.append(label(meta.get("Description", item["subtitle"])))
        if self.details.get("error"):
            description.append(label(self.details["error"], "muted"))
        self.body.append(description)
        changes = card()
        changes.append(label("Recent updates and patch notes", "subheading"))
        if self.details.get("changelog"):
            if self.details.get("date"):
                changes.append(label("Changelog date · " + self.details["date"], "muted"))
            changes.append(label(self.details["changelog"][:6000]))
        else:
            changes.append(label("Release notes are not available locally.", "muted"))
        if item.get("category") != "Built-in":
            changes.append(button("Load package changelog", lambda: self.load_changelog(pkg)))
        self.body.append(changes)

    def back(self):
        self.detail = None
        self.detail_generation += 1
        self.show_page(self.page_name)

    def load_changelog(self, pkg):
        generation = self.detail_generation
        def work():
            return core.command(["apt-get", "changelog", pkg], timeout=90)
        def done(value, error):
            if self.detail and self.detail_generation == generation:
                if error:
                    self.message(error)
                else:
                    self.details.update(changelog=value, date=core.changelog_date(value))
                    self.show_page(self.page_name)
        background(work, done)

    def launch(self, desktop):
        try:
            app = Gio.DesktopAppInfo.new(desktop)
            if not app:
                raise RuntimeError("Application launcher is unavailable.")
            app.launch([], None)
        except Exception as exc:
            self.message(str(exc))

    def launch_file(self, path):
        try:
            app = Gio.DesktopAppInfo.new_from_filename(path)
            if not app:
                raise RuntimeError("Application launcher is unavailable.")
            app.launch([], None)
        except Exception as exc:
            self.message(str(exc))

    def refresh_lists(self):
        if self.busy:
            return
        def start():
            self.busy = True
            def done(_, error):
                self.busy = False
                if error:
                    self.message(error)
                self.refresh_packages()
            background(core.refresh_lists, done)
        self.confirm("Refresh package lists?", "Administrator authorization may be required.", start)

    def install_update(self, update):
        if self.busy:
            return
        def start():
            self.busy = True
            def done(_, error):
                self.busy = False
                self.message(error or "Application update completed. Reopen the app to use the new version.")
                self.refresh_packages()
            background(lambda: core.install_update(update), done)
        self.confirm("Update application?", f'{update["name"]} → {update["version"]}. Administrator authorization may be required.', start)

    def install(self, pkg):
        if self.busy:
            return
        def start():
            self.busy = True
            def done(_, error):
                self.busy = False
                self.message(error or "Package operation completed.")
                self.refresh_packages()
            background(lambda: core.install(pkg), done)
        self.confirm("Install package?", "APT may install dependencies and request administrator authorization.", start)


if __name__ == "__main__":
    sys.exit(Store().run(sys.argv))
