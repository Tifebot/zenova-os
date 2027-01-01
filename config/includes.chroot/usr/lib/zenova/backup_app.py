#!/usr/bin/python3
"""Zenova Backup desktop application."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import rescue_media
import sys
import threading
import backup_core as core
from product_ui import (Product, Gtk, GLib, box, card, label, button, choice, entry, form,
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
        self.cancel_event = None
        self.cancel_label = "Cancel backup"

    def do_activate(self):
        super().do_activate()
        if not getattr(self, "_started", False):
            self._started = True
            self.window.connect("close-request", self.close_requested)
            self.refresh_summary()

    def close_requested(self, *_):
        if self.busy:
            self.message("Wait for the current operation to finish before closing Backup.")
            return True
        return False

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

    def show_page(self, name):
        previous = self.page_name
        super().show_page(name)
        if name == "Snapshots" and previous != name and self.repo() and self.snapshot_list is None:
            def load():
                if self.page_name == "Snapshots" and self.snapshot_list is None and not self.busy:
                    self.load_snapshots()
                return GLib.SOURCE_REMOVE
            GLib.idle_add(load)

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
            if self.cancel_event:
                self.progress = Gtk.ProgressBar(show_text=True)
                self.progress.set_text("Preparing backup…")
                self.body.append(self.progress)
                self.body.append(button(self.cancel_label, self.cancel_backup))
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
            recent.append(button("Browse snapshots", lambda: self.show_page("Snapshots")))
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
            if self.busy:
                return
            self.cancel_label = "Cancel backup"
            self.cancel_event = threading.Event()
            cancel = self.cancel_event
            def progress(event):
                def update():
                    if self.busy and self.cancel_event is cancel:
                        fraction = max(0, min(1, event.get("percent_done", 0)))
                        self.progress.set_fraction(fraction)
                        self.progress.set_text(f"Backing up · {fraction:.0%}")
                    return GLib.SOURCE_REMOVE
                GLib.idle_add(update)
            def work():
                try:
                    return core.backup(repo, progress, cancel)
                finally:
                    GLib.idle_add(self.clear_cancel, cancel)
            self.run_job(work)

    def clear_cancel(self, cancel):
        if self.cancel_event is cancel:
            self.cancel_event = None
        return GLib.SOURCE_REMOVE

    def cancel_backup(self):
        if self.cancel_event:
            self.cancel_event.set()
            self.progress.set_text("Cancelling safely…")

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
        password.set_sensitive(False)
        existing.connect("toggled", lambda w: password.set_sensitive(w.get_active()))
        path_row = box(False)
        path_row.append(location)
        path_row.append(button("Browse", lambda: choose_file(
            dialog, "Select destination folder", "folder",
            lambda p: location.set_text(p if existing.get_active() else str(Path(p) / "Zenova-Repository")))))
        fields = [("Repository path", path_row), ("", existing), ("Existing repository password", password)]
        def submit():
            path = location.get_text().strip()
            key = password.get_text() if existing.get_active() else None
            if not path or (existing.get_active() and not key):
                raise ValueError("Enter a path and, for an existing repository, its password.")
            self.run_job(lambda: core.add_repository(path, key), lambda _: self.configure())
        dialog = form(self.window, "Add backup destination", fields, submit)

    def configure(self):
        repo = self.repo()
        if not repo:
            return
        paths = list(repo["sources"])
        source_list = box(spacing=6)
        def redraw():
            clear(source_list)
            for path in paths:
                row = box(False, 8)
                name = label(path, "muted")
                name.set_hexpand(True)
                row.append(name)
                row.append(button("Remove", lambda p=path: remove(p)))
                source_list.append(row)
            source_list.append(button("Add folder", lambda: choose_file(
                dialog, "Select source folder", "folder", add)))
        def add(path):
            if path not in paths:
                paths.append(path)
                redraw()
        def remove(path):
            paths.remove(path)
            redraw()
        excludes = entry(" | ".join(repo["excludes"]), "Separate patterns with |")
        schedule = choice(["off", "hourly", "daily", "weekly"], repo["schedule"])
        keep = entry(repo["keep"])
        def submit():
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
                      [("Source folders", source_list), ("Exclude patterns", excludes), ("Schedule", schedule),
                       ("Snapshots to keep when pruning", keep)], submit)
        redraw()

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
        if repo and self.summary_repo == repo["id"] and self.summary:
            latest = self.summary[-1]
            panel.append(button("Test latest snapshot restore plan", lambda: self.run_job(
                lambda: core.dry_restore(repo, latest["id"]),
                lambda _: self.message("Restore plan completed without writing files. Verify the repository to check stored data."))))
        panel.append(label("To recover on another Zenova installation, connect the existing repository in Destinations using its password, then browse and restore a snapshot. This tool restores files; it does not create bootable system images.", "muted"))
        panel.append(button("Open snapshots", lambda: self.show_page("Snapshots")))
        self.body.append(panel)
        self.rescue_panel()

    def rescue_panel(self):
        panel = card()
        panel.append(label("Bootable rescue media", "subheading"))
        panel.append(label("Download the signed Zenova live image or write a verified copy to an unmounted removable drive. Writing erases the entire drive.", "muted"))
        row = box(False)
        row.append(button("Download verified ISO", self.download_rescue))
        row.append(button("Write rescue USB", lambda: choose_file(
            self.window, "Select Zenova ISO", "open", self.prepare_rescue), True))
        panel.append(row)
        panel.append(label("Full system rollback requires an offline system image. File snapshots cannot restore a bootable operating system.", "muted"))
        self.body.append(panel)

    def download_rescue(self):
        def selected(path):
            if self.busy:
                return
            self.cancel_label = "Cancel download"
            cancel = self.cancel_event = threading.Event()
            def progress(size, total):
                def update():
                    if self.busy and self.cancel_event is cancel:
                        self.progress.set_fraction(min(1, size / total) if total else 0)
                        self.progress.set_text(f"Downloading ISO · {size / 2**20:.0f} MiB")
                    return GLib.SOURCE_REMOVE
                GLib.idle_add(update)
            def work():
                try:
                    _data, _sig, digest = rescue_media.manifest()
                    rescue_media.download_image(path, digest, progress, cancel)
                    return path
                finally:
                    GLib.idle_add(self.clear_cancel, cancel)
            self.run_job(work, lambda p: self.message("Verified ISO saved to " + p))
        choose_file(self.window, "Save Zenova rescue ISO", "save", selected, rescue_media.ISO_NAME)

    def prepare_rescue(self, path):
        def work():
            data, sig, expected = rescue_media.manifest()
            with open(path, "rb") as image:
                digest, size = rescue_media.hash_stream(image)
            if not size or digest != expected:
                raise ValueError("This ISO does not match the signed Zenova release.")
            return data, sig, [d for d in rescue_media.disks() if d["size"] >= size]
        def ready(result):
            data, sig, drives = result
            if not drives:
                self.message("No sufficiently large, unmounted removable drives with a verifiable identity were found.")
                return
            names = [f'{d["path"]} · {d["model"]} · {d["size"] / 2**30:.1f} GiB' for d in drives]
            drive = choice(names)
            phrase = entry("", "Type ERASE followed by the device path")
            def submit():
                selected = drives[drive.get_active()]
                expected = "ERASE " + selected["path"]
                if phrase.get_text() != expected:
                    raise ValueError("Type exactly " + expected + " to continue.")
                def write():
                    with tempfile.TemporaryDirectory(prefix="zenova-rescue-") as folder:
                        sums, signature = Path(folder) / "sums", Path(folder) / "signature"
                        sums.write_bytes(data)
                        signature.write_bytes(sig)
                        result = subprocess.run(["pkexec", "/usr/bin/python3",
                            "/usr/lib/zenova/rescue_writer.py", path, str(sums), str(signature),
                            selected["path"], selected["token"], expected],
                            text=True, capture_output=True, check=False)
                        if result.returncode:
                            raise RuntimeError(result.stderr.strip() or "Authorization or writing failed.")
                self.confirm("Erase the entire drive?", selected["path"] + " will be overwritten. Keep the drive connected until writing finishes.",
                             lambda: self.run_job(write, lambda _: self.message("Rescue USB written successfully.")))
            form(self.window, "Choose rescue drive", [("Removable drive", drive), ("Erase confirmation", phrase)], submit)
        self.run_job(work, ready)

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
