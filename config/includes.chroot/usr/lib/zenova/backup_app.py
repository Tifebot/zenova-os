#!/usr/bin/python3
"""Zenova Backup desktop application."""
from pathlib import Path
import shutil
import sys
import backup_core as core
from product_ui import (Product, Gtk, box, card, label, button, choice, entry, form,
                        choose_file, background, enable_timer, clear)


class Backup(Product):
    def __init__(self):
        super().__init__("Backup", "backup-logo.png",
                         ["Overview", "Snapshots", "System Recovery", "Destinations"])
        self.busy = False
        self.snapshot = None
        self.directory = "/"
        self.nodes = []
        self.summary = None
        self.summary_error = ""
        self.summary_repo = None

    def do_activate(self):
        super().do_activate()
        if not getattr(self, "_started", False):
            self._started = True
            self.refresh_summary()

    def refresh_summary(self):
        repo = self.repo()
        if not repo:
            return
        ident = repo["id"]
        def done(value, error):
            if not self.repo() or self.repo()["id"] != ident:
                return
            self.summary_repo, self.summary, self.summary_error = ident, value, error or ""
            if self.page_name == "Overview" and not self.busy:
                self.reload()
        background(lambda: core.snapshots(repo), done)

    def sidebar_extra(self):
        repo = self.repo()
        if repo:
            self.side_detail.append(Gtk.Separator())
            panel = card()
            panel.append(label("DESTINATION", "kicker"))
            panel.append(label(repo["location"], "muted"))
            panel.append(label("Schedule · " + repo["schedule"], "muted"))
            self.side_detail.append(panel)

    def repo(self):
        return core.active()

    def reload(self):
        self.show_page(self.page_name)

    def run_job(self, work, success=None):
        if self.busy:
            self.message("An operation is already running.")
            return
        self.busy = True
        self.reload()
        def done(value, error):
            self.busy = False
            self.snapshot_list = None
            self.reload()
            self.refresh_summary()
            if error:
                self.message(error)
            elif success:
                success(value)
            else:
                self.message("Operation completed.")
        background(work, done)

    def render(self, name):
        if self.busy:
            self.body.append(label("An operation is running…", "muted"))
        {"Overview": self.overview, "Snapshots": self.snapshots,
         "System Recovery": self.recovery, "Destinations": self.destinations}[name]()

    def overview(self):
        repo = self.repo()
        self.heading("Backup Overview", "Protect your files with encrypted local or SSH backups",
                     [("Back up now", self.start_backup)] if repo else [("Add destination", self.add_destination)])
        metrics = box(False, 12)
        metrics.set_homogeneous(True)
        last = next((h for h in reversed(core.history()) if repo and h["repo"] == repo["id"] and h["operation"] == "Backup"), None)
        status = ("Completed" if last["ok"] else "Needs attention") if last else "Not backed up"
        free = "Unavailable"
        if repo and not repo["location"].startswith("sftp:"):
            try:
                core.check_destination(repo)
                usage = shutil.disk_usage(Path(repo["location"]).parent)
                free = f"{usage.free / 2**30:.1f} GiB free"
            except (OSError, RuntimeError):
                pass
        elif repo:
            free = "SSH destination"
        for kicker, value, detail in [
            ("BACKUP STATUS", status, last["time"][:16].replace("T", " ") if last else "No completed backup recorded"),
            ("DESTINATION", free if repo else "Not configured", repo["location"] if repo else "Add a destination"),
            ("SCHEDULE", repo["schedule"].capitalize() if repo else "Off", "Runs while signed in")]:
            panel = card()
            panel.add_css_class("metric")
            panel.append(label(kicker, "kicker"))
            panel.append(label(value, "subheading"))
            panel.append(label(detail, "muted"))
            metrics.append(panel)
        self.body.append(metrics)
        protected = card()
        protected.append(label("Protected folders", "subheading"))
        if repo and repo["sources"]:
            for source in repo["sources"]:
                protected.append(label(source, "line"))
        else:
            protected.append(label("Choose folders to include in your backup.", "muted"))
        if repo:
            protected.append(button("Configure backup", self.configure))
        self.body.append(protected)
        recent = card()
        recent.append(label("Recent snapshots", "subheading"))
        if repo and self.summary_repo == repo["id"] and self.summary:
            for snap in reversed(self.summary[-5:]):
                recent.append(button(snap.get("time", "")[:19].replace("T", " ") + " · " + snap["short_id"],
                                     lambda ident=snap["id"]: (self.show_page("Snapshots"), self.open_snapshot(ident))))
        elif self.summary_error:
            recent.append(label(self.summary_error, "muted"))
        else:
            recent.append(label("No snapshots loaded.", "muted"))
        if repo:
            recent.append(button("Browse snapshots", lambda: (self.show_page("Snapshots"), self.load_snapshots())))
        self.body.append(recent)
        history = card()
        history.append(label("Recent activity", "subheading"))
        entries = core.history()[-12:][::-1]
        if not entries:
            history.append(label("No activity recorded.", "muted"))
        for h in entries:
            history.append(label(f"{h['time'][:16].replace('T', ' ')}  ·  {h['operation']}  ·  " +
                                 ("Completed" if h["ok"] else "Failed"), "line"))
            if not h["ok"]:
                history.append(label(h["detail"], "muted"))
        history.append(button("Show all activity", self.activity))
        self.body.append(history)

    def activity(self):
        self.page_name = "Overview"
        clear(self.body)
        self.heading("Backup activity", "Operations recorded on this device",
                     [("Overview", self.reload)])
        panel = card()
        for h in reversed(core.history()):
            panel.append(label(f"{h['time'][:16].replace('T', ' ')}  ·  {h['operation']}  ·  " +
                               ("Completed" if h["ok"] else "Failed"), "line"))
            if not h["ok"]:
                panel.append(label(h["detail"], "muted"))
        if not core.history():
            panel.append(label("No activity recorded.", "muted"))
        self.body.append(panel)

    def start_backup(self):
        repo = self.repo()
        if not repo:
            self.add_destination()
        elif not repo["sources"]:
            self.configure()
        else:
            self.run_job(lambda: core.backup(repo))

    def destinations(self):
        cfg = core.config()
        self.heading("Destinations", "Manage repositories and backup schedules", [("Add destination", self.add_destination)])
        for repo in cfg["repositories"]:
            panel = card()
            panel.append(label(repo["location"], "subheading"))
            panel.append(label("SSH" if repo["location"].startswith("sftp:") else "Local filesystem", "muted"))
            row = box(False)
            if cfg["active"] == repo["id"]:
                row.append(label("Active", "muted"))
                row.append(button("Configure", self.configure))
            else:
                row.append(button("Set active", lambda r=repo: self.select_repo(r)))
            row.append(button("Export recovery key", lambda r=repo: self.export_key(r)))
            panel.append(row)
            self.body.append(panel)
        if not cfg["repositories"]:
            self.body.append(label("No destinations configured.", "muted"))

    def select_repo(self, repo):
        cfg = core.config()
        cfg["active"] = repo["id"]
        core.save_config(cfg)
        self.snapshot = None
        self.snapshot_list = None
        self.reload()

    def add_destination(self):
        location = entry("", "Absolute path or sftp:user@host:/path")
        existing = Gtk.CheckButton(label="Connect an existing repository")
        password = Gtk.PasswordEntry(show_peek_icon=True)
        fields = [("Repository path", location), ("", existing), ("Existing repository password", password)]
        def submit():
            path = location.get_text().strip()
            key = password.get_text() if existing.get_active() else None
            if not path or (existing.get_active() and not key):
                raise ValueError("Enter a path and, for an existing repository, its password.")
            self.run_job(lambda: core.add_repository(path, key), lambda _: self.configure())
        form(self.window, "Add backup destination", fields, submit)

    def configure(self):
        repo = self.repo()
        if not repo:
            return
        sources = entry(" | ".join(repo["sources"]), "Separate absolute paths with |")
        excludes = entry(" | ".join(repo["excludes"]), "Separate exclusion patterns with |")
        schedule = choice(["off", "hourly", "daily", "weekly"], repo["schedule"])
        keep = entry(repo["keep"])
        def submit():
            paths = [str(Path(p.strip()).expanduser().absolute()) for p in sources.get_text().split("|") if p.strip()]
            if any(not Path(p).is_dir() for p in paths):
                raise ValueError("Every source must be an existing folder.")
            try:
                count = int(keep.get_text())
                if count < 1:
                    raise ValueError()
            except ValueError:
                raise ValueError("Keep must be a positive number.") from None
            if schedule.get_active_text() != "off" and not paths:
                raise ValueError("Select source folders before scheduling backups.")
            cfg = core.config()
            target = next(r for r in cfg["repositories"] if r["id"] == repo["id"])
            target.update(sources=paths, excludes=[p.strip() for p in excludes.get_text().split("|") if p.strip()],
                          schedule=schedule.get_active_text(), keep=count)
            core.save_config(cfg)
            self.reload()
            if target["schedule"] != "off":
                self.run_job(lambda: enable_timer("zenova-backup-tick.timer"), lambda _: self.message("Backup schedule enabled."))
        dialog = form(self.window, "Backup configuration",
                      [("Source folders", sources), ("Exclude patterns", excludes), ("Schedule", schedule),
                       ("Snapshots to keep when pruning", keep)], submit)
        dialog.add_button("Add folder", Gtk.ResponseType.APPLY)
        # Keep the configuration form open while selecting a folder.
        def add_folder(d, response):
            if response == Gtk.ResponseType.APPLY:
                choose_file(d, "Select source folder", "folder",
                            lambda p: sources.set_text((sources.get_text() + " | " if sources.get_text() else "") + p))
        # The shared form handles only Save and Cancel, so use a separate picker instead below.
        dialog.connect("response", add_folder)

    def snapshots(self):
        self.heading("Snapshots", "Browse and restore saved versions",
                     [("Refresh", self.load_snapshots)] if self.repo() else [])
        repo = self.repo()
        if not repo:
            self.body.append(label("Configure a destination first.", "muted"))
            return
        if self.snapshot:
            row = box(False)
            row.append(button("All snapshots", lambda: self.open_snapshot(None)))
            row.append(button("Restore snapshot", lambda: self.restore(None), True))
            row.append(button("Restore to original", lambda: self.original(None)))
            self.body.append(row)
            self.body.append(label(self.directory, "subheading"))
            if self.directory != "/":
                row.append(button("Parent folder", lambda: self.open_directory(str(Path(self.directory).parent))))
            self.body.append(button("Browse this folder", self.load_nodes))
            for node in self.nodes:
                path = node.get("path", "")
                if not path or path == self.directory:
                    continue
                panel = box(False)
                if node.get("type") == "dir":
                    panel.append(button("Open", lambda p=path: self.open_directory(p)))
                panel.append(label(path, "muted"))
                panel.append(button("Restore", lambda p=path: self.restore(p)))
                panel.append(button("Original", lambda p=path, d=node.get("type") == "dir": self.original(p, d)))
                self.body.append(panel)
            return
        if self.snapshot_list is None:
            self.body.append(button("Load snapshots", self.load_snapshots))
        else:
            for snap in self.snapshot_list:
                panel = card()
                panel.append(label(snap.get("time", "")[:19].replace("T", " "), "subheading"))
                panel.append(label(", ".join(snap.get("paths", [])), "muted"))
                panel.append(button("Browse", lambda s=snap["id"]: self.open_snapshot(s)))
                self.body.append(panel)
            if not self.snapshot_list:
                self.body.append(label("No snapshots found.", "muted"))
        self.body.append(button("Preview retention", lambda: self.run_job(
            lambda: core.retention(repo), self.retention_preview)))

    snapshot_list = None

    def load_snapshots(self):
        repo = self.repo()
        if repo:
            self.run_job(lambda: core.snapshots(repo), self.set_snapshots)

    def set_snapshots(self, snapshots):
        self.snapshot_list = list(reversed(snapshots))
        self.reload()

    def open_snapshot(self, ident):
        self.snapshot, self.directory, self.nodes = ident, "/", []
        self.reload()
        if ident:
            self.load_nodes()

    def open_directory(self, path):
        self.directory, self.nodes = path, []
        self.reload()
        self.load_nodes()

    def load_nodes(self):
        repo, snap, directory = self.repo(), self.snapshot, self.directory
        self.run_job(lambda: core.browse(repo, snap, directory), self.set_nodes)

    def set_nodes(self, nodes):
        self.nodes = nodes
        self.reload()

    def restore(self, include):
        repo, snap = self.repo(), self.snapshot
        def selected(parent):
            self.confirm("Restore to a new folder?", "Files will be restored inside a new Zenova-Restore folder.",
                         lambda: self.run_job(lambda: core.restore(repo, snap, parent, include),
                                              lambda path: self.message("Restored to " + str(path))))
        choose_file(self.window, "Choose restore destination", "folder", selected)

    def original(self, include, is_directory=False):
        repo, snap = self.repo(), self.snapshot
        overwrite = Gtk.CheckButton(label="Replace existing files")
        def submit():
            self.confirm("Restore to original locations?",
                         "This writes into your home folder. Existing files " +
                         ("may be replaced." if overwrite.get_active() else "will be kept."),
                         lambda: self.run_job(lambda: core.restore_original(
                             repo, snap, include, overwrite.get_active(), is_directory)))
        form(self.window, "Restore to original", [("", overwrite)], submit)

    def retention_preview(self, output):
        self.confirm("Apply retention and prune?", output[-4000:] + "\nThis permanently removes unreferenced backup data.",
                     lambda: self.run_job(lambda: core.retention(self.repo(), True)))

    def recovery(self):
        self.heading("System Recovery", "Recover backed-up files and keep your repository key safe")
        panel = card()
        panel.append(label("Recovery key", "subheading"))
        panel.append(label("The repository password is required to recover files on another installation. Store an exported copy somewhere separate from this computer."))
        repo = self.repo()
        if repo:
            panel.append(button("Export recovery key", lambda: self.export_key(repo), True))
            panel.append(button("Verify entire repository", lambda: self.confirm("Verify repository?",
                "Reading all backup data may take a long time.",
                lambda: self.run_job(lambda: core.operation(repo, "Verification", ["check", "--read-data"])))))
        else:
            panel.append(label("Add or connect a destination first.", "muted"))
        panel.append(label("To recover on another Zenova installation, connect the existing repository in Destinations using its password, then browse and restore a snapshot. This tool restores files; it does not create bootable system images.", "muted"))
        panel.append(button("Open snapshots", lambda: self.show_page("Snapshots")))
        self.body.append(panel)

    def export_key(self, repo):
        def save(path):
            def write():
                core.atomic_write(Path(path), (core.private_dir() / (repo["id"] + ".key")).read_text())
                return path
            self.run_job(write, lambda p: self.message("Recovery key exported to " + p))
        self.confirm("Export sensitive recovery key?", "Anyone with this key and the repository can read your backups. Save it to a secure location.",
                     lambda: choose_file(self.window, "Export recovery key", "save", save, "zenova-recovery.key"))


if __name__ == "__main__":
    sys.exit(Backup().run(sys.argv))
