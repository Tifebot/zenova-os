#!/usr/bin/python3
"""Zenova Store with compact app cards and package details."""
import random
import sys
import store_core as core
from product_ui import Product, Gtk, Gdk, Gio, GLib, box, card, label, button, clear, background, choose_file


class Store(Product):
    def __init__(self):
        super().__init__("Store", "store-logo.png",
                         ["Discover", "Create", "Work", "Develop", "Play", "Updates"])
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
            self.render_updates()
            return
        if self.page_name == "Play":
            self.render_play(query)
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
        actions.append(button("Open Update Manager", lambda: self.launch("zenova-update-manager.desktop")))
        self.update_action_button = button("Update selected", self.install_selected_updates)
        self.download_action_button = button("Download selected", self.download_selected_updates)
        actions.append(self.update_action_button)
        actions.append(self.download_action_button)
        actions.append(button("Check again", self.refresh_packages))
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


    def render_play(self, query=""):
        query = query.casefold()
        zenova_games = [
            ("2048", "Combine matching tiles and reach 2048.", self.open_2048),
            ("Snake", "Collect food, grow longer and avoid collisions.", self.open_snake),
        ]
        zenova_games = [game for game in zenova_games
                        if not query or query in (game[0] + " " + game[1]).casefold()]
        if zenova_games:
            self.results.append(label("Zenova Games", "subheading"))
            self.results.append(label("Small games made for Zenova. Play instantly without installing extra packages.", "muted"))
            zenova_grid = Gtk.Grid(column_spacing=12, row_spacing=12, column_homogeneous=True)
            for index, (name, description, action) in enumerate(zenova_games):
                panel = card()
                panel.append(label(name, "subheading"))
                panel.append(label(description, "muted"))
                panel.append(button("Play", action, True))
                zenova_grid.attach(panel, index, 0, 1, 1)
            self.results.append(zenova_grid)

        self.results.append(label("Linux Games", "subheading"))
        self.results.append(label("Debian games available from your configured repositories. Only packages with an install candidate are shown.", "muted"))
        games = [item for item in self.catalog if item.get("category") == "Linux Games"
                 and (not query or query in (item["name"] + " " + item["subtitle"]).casefold())]
        available = []
        for item in games:
            try:
                if core.package_available(item["pkg"]):
                    available.append(item)
            except (OSError, RuntimeError):
                continue
        if available:
            grid = Gtk.Grid(column_spacing=12, row_spacing=12, column_homogeneous=True)
            for index, item in enumerate(available):
                grid.attach(self.app_card(item), index % 2, index // 2, 1, 1)
            self.results.append(grid)
        else:
            self.results.append(label("No supported Linux games were found in the currently configured repositories.", "muted"))

    def open_2048(self):
        window = Gtk.Window(title="2048 · Zenova Games", transient_for=self.window)
        window.set_default_size(410, 500)
        outer = box(spacing=12)
        outer.set_margin_top(18)
        outer.set_margin_bottom(18)
        outer.set_margin_start(18)
        outer.set_margin_end(18)
        outer.append(label("2048", "heading"))
        score_label = label("Score · 0", "subheading")
        outer.append(score_label)
        status = label("Use the arrow keys to move the tiles.", "muted")
        outer.append(status)
        grid = Gtk.Grid(column_spacing=7, row_spacing=7)
        grid.set_halign(Gtk.Align.CENTER)
        outer.append(grid)
        board = [0] * 16
        cells = []
        score = {"value": 0}
        playing = {"value": True}

        for row in range(4):
            for column in range(4):
                cell = Gtk.Button(label="")
                cell.set_size_request(76, 76)
                cell.set_focusable(False)
                grid.attach(cell, column, row, 1, 1)
                cells.append(cell)

        def spawn():
            empty = [index for index, value in enumerate(board) if not value]
            if empty:
                board[random.choice(empty)] = 4 if random.random() < 0.1 else 2

        def render():
            for index, value in enumerate(board):
                cells[index].set_label(str(value) if value else "")
            score_label.set_text("Score · " + str(score["value"]))

        def merge(values):
            packed = [value for value in values if value]
            result = []
            index = 0
            while index < len(packed):
                if index + 1 < len(packed) and packed[index] == packed[index + 1]:
                    merged = packed[index] * 2
                    result.append(merged)
                    score["value"] += merged
                    index += 2
                else:
                    result.append(packed[index])
                    index += 1
            return result + [0] * (4 - len(result))

        def can_move():
            if 0 in board:
                return True
            for row in range(4):
                for column in range(4):
                    value = board[row * 4 + column]
                    if column < 3 and value == board[row * 4 + column + 1]:
                        return True
                    if row < 3 and value == board[(row + 1) * 4 + column]:
                        return True
            return False

        def move(direction):
            if not playing["value"]:
                return True
            old = board[:]
            for line_index in range(4):
                if direction in ("left", "right"):
                    indices = [line_index * 4 + column for column in range(4)]
                else:
                    indices = [row * 4 + line_index for row in range(4)]
                if direction in ("right", "down"):
                    indices.reverse()
                merged = merge([board[index] for index in indices])
                for index, value in zip(indices, merged):
                    board[index] = value
            if board != old:
                spawn()
                render()
                if 2048 in board:
                    status.set_text("You reached 2048! Keep going or start a new game.")
                if not can_move():
                    playing["value"] = False
                    status.set_text("Game over · Start a new game to play again.")
            return True

        def key_pressed(_controller, keyval, _keycode, _state):
            directions = {Gdk.KEY_Left: "left", Gdk.KEY_Right: "right",
                          Gdk.KEY_Up: "up", Gdk.KEY_Down: "down"}
            direction = directions.get(keyval)
            return move(direction) if direction else False

        def new_game():
            board[:] = [0] * 16
            score["value"] = 0
            playing["value"] = True
            status.set_text("Use the arrow keys to move the tiles.")
            spawn()
            spawn()
            render()

        controls = box(False, 8)
        controls.append(button("New game", new_game, True))
        controls.append(label("Arrow keys · Combine equal tiles", "muted"))
        outer.append(controls)
        keys = Gtk.EventControllerKey.new()
        keys.connect("key-pressed", key_pressed)
        window.add_controller(keys)
        window.set_child(outer)
        new_game()
        window.present()

    def open_snake(self):
        window = Gtk.Window(title="Snake · Zenova Games", transient_for=self.window)
        window.set_default_size(470, 520)
        outer = box(spacing=10)
        outer.set_margin_top(16)
        outer.set_margin_bottom(16)
        outer.set_margin_start(16)
        outer.set_margin_end(16)
        outer.append(label("Snake", "heading"))
        score_label = label("Score · 0", "subheading")
        outer.append(score_label)
        status = label("Use the arrow keys. Collect ◆ and avoid the edges and your tail.", "muted")
        outer.append(status)
        size = 16
        grid = Gtk.Grid(column_spacing=1, row_spacing=1)
        grid.set_halign(Gtk.Align.CENTER)
        cells = {}
        for y in range(size):
            for x in range(size):
                cell = Gtk.Label(label=" ")
                cell.set_size_request(22, 22)
                cells[(x, y)] = cell
                grid.attach(cell, x, y, 1, 1)
        outer.append(grid)
        state = {"snake": [], "food": (10, 8), "direction": (1, 0),
                 "next": (1, 0), "score": 0, "playing": True, "timer": 0}

        def place_food():
            empty = [(x, y) for y in range(size) for x in range(size)
                     if (x, y) not in state["snake"]]
            state["food"] = random.choice(empty) if empty else None

        def render():
            snake = set(state["snake"])
            for position, cell in cells.items():
                cell.set_text("●" if position in snake else "◆" if position == state["food"] else " ")
            score_label.set_text("Score · " + str(state["score"]))

        def tick():
            if not state["playing"]:
                state["timer"] = 0
                return GLib.SOURCE_REMOVE
            state["direction"] = state["next"]
            head = state["snake"][0]
            new_head = (head[0] + state["direction"][0], head[1] + state["direction"][1])
            growing = new_head == state["food"]
            body = state["snake"] if growing else state["snake"][:-1]
            if (new_head[0] < 0 or new_head[0] >= size or new_head[1] < 0 or new_head[1] >= size
                    or new_head in body):
                state["playing"] = False
                status.set_text("Game over · Your score was " + str(state["score"]) + ". Start a new game.")
                state["timer"] = 0
                return GLib.SOURCE_REMOVE
            state["snake"].insert(0, new_head)
            if growing:
                state["score"] += 1
                place_food()
            else:
                state["snake"].pop()
            render()
            return GLib.SOURCE_CONTINUE

        def key_pressed(_controller, keyval, _keycode, _state_value):
            directions = {Gdk.KEY_Left: (-1, 0), Gdk.KEY_Right: (1, 0),
                          Gdk.KEY_Up: (0, -1), Gdk.KEY_Down: (0, 1)}
            chosen = directions.get(keyval)
            if chosen and chosen != (-state["direction"][0], -state["direction"][1]):
                state["next"] = chosen
                return True
            return False

        def new_game():
            state["snake"] = [(5, 8), (4, 8), (3, 8)]
            state["direction"] = (1, 0)
            state["next"] = (1, 0)
            state["score"] = 0
            state["playing"] = True
            place_food()
            status.set_text("Use the arrow keys. Collect ◆ and avoid the edges and your tail.")
            render()
            if not state["timer"]:
                state["timer"] = GLib.timeout_add(150, tick)

        controls = box(False, 8)
        controls.append(button("New game", new_game, True))
        controls.append(label("Arrow keys · Collect food", "muted"))
        outer.append(controls)
        keys = Gtk.EventControllerKey.new()
        keys.connect("key-pressed", key_pressed)
        window.add_controller(keys)
        window.set_child(outer)
        window.connect("close-request", lambda *_: (GLib.source_remove(state["timer"]) if state["timer"] else None, False)[1])
        new_game()
        window.present()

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
