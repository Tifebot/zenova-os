#!/usr/bin/python3
"""Apply Zenova defaults once per user, preserving subsequent user choices."""
import os
from pathlib import Path
import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib


def apply():
    state = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "zenova/default-apps-v1"
    if state.exists():
        return
    mapping = Path("/etc/xdg/mimeapps.list")
    if not mapping.exists():
        return
    keyfile = GLib.KeyFile()
    keyfile.load_from_file(str(mapping), GLib.KeyFileFlags.NONE)
    group = "Default Applications"
    keys, _ = keyfile.get_keys(group)
    complete = True
    for mime in keys:
        desktop = keyfile.get_string(group, mime).split(";")[0]
        try:
            app = Gio.DesktopAppInfo.new(desktop)
            if not app or not app.set_as_default_for_type(mime):
                complete = False
        except (GLib.Error, TypeError):
            complete = False
    if complete:
        state.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        state.touch(mode=0o600)


if __name__ == "__main__":
    apply()
