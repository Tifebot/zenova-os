#!/usr/bin/env python3
"""Open a Windows .exe or .msi with Wine, after asking."""
import shutil
import subprocess
import sys
from pathlib import Path

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gio, GLib, Gtk  # noqa: E402


def command(path):
    return ["wine", "msiexec", "/i", path] if path.lower().endswith(".msi") else ["wine", path]


class Runner(Gtk.Application):
    def __init__(self, path):
        super().__init__(application_id="org.zenova.WindowsRunner", flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.path = path

    def do_activate(self):
        self.hold()
        if not shutil.which("wine"):
            self.tell("Windows support is not installed.", "Open Zenova Store, choose Windows and install Wine.")
        elif self.path:
            self.confirm(self.path)
        else:
            Gtk.FileDialog(title="Choose a Windows program").open(None, None, self.chosen)

    def chosen(self, dialog, result):
        try:
            self.confirm(dialog.open_finish(result).get_path())
        except GLib.Error:
            self.quit()

    def tell(self, message, detail):
        Gtk.AlertDialog(message=message, detail=detail).choose(None, None, lambda *_: self.quit())

    def confirm(self, path):
        dialog = Gtk.AlertDialog(
            message=f"Run {Path(path).name}?",
            detail="Windows programs can read and change your files. Only run ones you trust.",
            buttons=["Cancel", "Run"], cancel_button=0, default_button=0)

        def answered(source, result):
            try:
                if source.choose_finish(result) == 1:
                    subprocess.Popen(command(path), cwd=str(Path(path).parent), start_new_session=True)
            except (GLib.Error, OSError) as error:
                print(error, file=sys.stderr)
            self.quit()
        dialog.choose(None, None, answered)


if __name__ == "__main__":
    Runner(sys.argv[1] if len(sys.argv) > 1 else None).run(None)
