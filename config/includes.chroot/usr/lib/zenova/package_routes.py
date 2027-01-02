"""Route installed application packages separately from OS components."""
from functools import lru_cache
from pathlib import Path
import re
import subprocess

SYSTEM_PACKAGES = {
    "zenova-system", "gnome-shell", "gnome-shell-common", "gnome-control-center",
    "gnome-control-center-data", "gnome-session", "gnome-session-bin",
    "gnome-session-common", "gdm3", "gdm", "network-manager", "systemd",
    "systemd-sysv", "gnome-settings-daemon", "gnome-settings-daemon-common",
}
# Catalog tools without a desktop entry are applications too.
CATALOG_APPS = {"blender", "gimp", "inkscape", "kdenlive", "audacity", "libreoffice",
                "thunderbird", "neovim", "git", "lutris", "supertuxkart", "vlc",
                "0ad", "wesnoth", "openttd", "luanti"}


def parse_upgrade_lines(output):
    updates = []
    for line in output.splitlines():
        match = re.match(r"^Inst\s+(\S+)(?:\s+\[([^]]+)\])?\s+\((\S+)", line)
        if match:
            updates.append(dict(name=match.group(1), installed=match.group(2) or "unknown",
                                version=match.group(3), raw=line, kind="apt"))
    return updates


@lru_cache(maxsize=1)
def application_packages():
    """Find owners of visible desktop launchers in batches, using the local dpkg database."""
    paths = []
    for path in Path("/usr/share/applications").glob("*.desktop"):
        try:
            data = path.read_text(encoding="utf-8", errors="replace")
            if re.search(r"^Type=Application\s*$", data, re.M) and not re.search(
                    r"^(?:NoDisplay|Hidden)=true\s*$", data, re.M | re.I):
                paths.append(str(path))
        except OSError:
            continue
    owners = set(CATALOG_APPS)
    for start in range(0, len(paths), 150):
        result = subprocess.run(["dpkg-query", "-S", *paths[start:start + 150]],
                                text=True, capture_output=True, timeout=30, check=False)
        for line in result.stdout.splitlines():
            owner, sep, _path = line.partition(": /")
            if sep and re.fullmatch(r"[a-z0-9][a-z0-9+.:,-]*", owner):
                owners.update(part.split(":")[0] for part in owner.split(", "))
    return owners - SYSTEM_PACKAGES


def app_family(package, apps):
    """Group app-specific Debian components with their application."""
    name = package.split(":")[0]
    if name in SYSTEM_PACKAGES or name.startswith(("linux-", "firmware-", "grub-", "initramfs-")):
        return None
    if name.startswith("zenova-app-"):
        return name
    if name.startswith(("libvlc", "libvlccore")):
        return "vlc"
    for app in sorted(CATALOG_APPS, key=len, reverse=True):
        if name == app or name.startswith(app + "-"):
            return app
    if name in apps:
        return name
    # Include data, plugins and helper packages belonging to installed apps.
    for app in sorted(apps, key=len, reverse=True):
        if name.startswith(app + "-"):
            return app
    return None


def route(update, apps):
    return "app" if app_family(update["name"], apps) else "system"


def pinned_specs(updates: list[dict]) -> list[str]:
    specs = []
    for update in updates:
        name, version = update["name"], update["version"]
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9+.-]*(?::[a-zA-Z0-9-]+)?", name):
            raise ValueError("APT returned an unsafe package name.")
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.+:~_-]*", version):
            raise ValueError("APT returned an unsafe package version.")
        specs.append(f"{name}={version}")
    return sorted(set(specs))


