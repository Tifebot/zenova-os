#!/usr/bin/python3
"""Zenova Store with compact app cards and package details."""
import sys
import store_core as core
from product_ui import Product, Gtk, Gio, GLib, box, card, label, button, clear, background


class Store(Product):
    def __init__(self):
        super().__init__("Store", "store-logo.png",
                         ["Discover", "Create", "Work", "Develop", "Play", "Updates"])
        self.catalog = core.catalog()
        self.installed = {}
        self.updates = {}
        self.releases = {}
        self.query = ""
        self.detail = None
        self.details = {}
        self.detail_generation = 0
        self.busy = False
        self.search_generation = 0
        self.search_results = []
        self.status = "Loading package information…"

    def do_activate(self):
        super().do_activate()
        if not getattr(self, "_started", False):
            self._started = True
            self.refresh_packages()

    def refresh_packages(self):
        def work():
            installed = core.installed()
            updates, feed_error, releases = core.available_updates(installed)
            return installed, updates, feed_error, releases
        def done(value, error):
            if error:
                self.status = error
            else:
                self.installed, self.updates, feed_error, self.releases = value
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
        self.heading(name, "Zenova applications and Debian packages")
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
            self.results.append(label(f"{len(self.updates)} application update(s)", "subheading"))
            actions = box(False)
            actions.append(button("Check again", self.refresh_packages))
            actions.append(button("Refresh Debian package lists", self.refresh_lists))
            self.results.append(actions)
            for pkg, update in sorted(self.updates.items(), key=lambda pair: pair[1].get("name", pair[0]).casefold()):
                item = next((i for i in self.catalog if i["pkg"] == pkg), None)
                if not item:
                    item = dict(name=pkg, pkg=pkg, category="Package",
                                subtitle="Application update", icon="package-x-generic-symbolic")
                self.results.append(self.app_card(item))
                self.results.append(label(f'{update["installed"]} → {update["version"]}', "muted"))
            self.results.append(label(self.status, "muted"))
            return
        items = [i for i in self.catalog if
                 (query and query in (i["name"] + " " + i["subtitle"]).casefold()) or
                 (not query and (self.page_name == "Discover" and i["category"] == "Built-in" or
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
        self.body.append(button("‹ Back to " + self.page_name, self.back))
        self.heading(item["name"], item["subtitle"])
        panel = card()
        pkg = item["pkg"]
        version = self.installed.get(pkg)
        if not version and pkg.startswith("zenova-app-") and "zenova-system" in self.installed:
            version = "OS built-in"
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
