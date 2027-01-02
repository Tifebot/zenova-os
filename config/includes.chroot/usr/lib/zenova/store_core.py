"""Read-only package metadata and guarded APT operations for Zenova Store."""
import email.utils
import gzip
import json
import os
from pathlib import Path
import re
import subprocess
from package_routes import app_family, application_packages, parse_upgrade_lines, route
from update_core import is_newer_version
import zenova_updates

PACKAGE = re.compile(r"^[a-z0-9][a-z0-9+.-]*(?::[a-z0-9-]+)?$")


def command(args, timeout=30):
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)
    if result.returncode:
        raise RuntimeError(result.stderr.strip()[-2000:] or "Command failed.")
    return result.stdout


def installed():
    fmt = "$" + "{Package}\\t$" + "{Version}\\t$" + "{Status}\\n"
    out = command(["dpkg-query", "-W", "-f=" + fmt])
    return {p[0]: p[1] for line in out.splitlines() if len(p := line.split("\t")) == 3 and p[2] == "install ok installed"}


def updates():
    out = command(["apt-get", "-s", "upgrade"], timeout=120)
    application_packages.cache_clear()
    apps = application_packages()
    groups = {}
    for item in parse_upgrade_lines(out):
        family = app_family(item["name"], apps)
        if family:
            groups.setdefault(family, []).append(item)
    result = {}
    for family, members in groups.items():
        primary = next((item for item in members if item["name"].split(":")[0] == family), members[0])
        result[family] = dict(primary, pkg=family, members=members)
    return result


def refresh_lists():
    return command(["pkexec", "apt-get", "update"], timeout=900)


def metadata(pkg):
    if not PACKAGE.fullmatch(pkg):
        raise ValueError("Invalid package name.")
    text = command(["apt-cache", "show", "--no-all-versions", pkg])
    fields = {}
    current = ""
    for line in text.splitlines():
        if not line:
            if fields:
                break
        elif line.startswith(" ") and current:
            fields[current] += "\n" + line[1:]
        elif ": " in line:
            current, value = line.split(": ", 1)
            fields[current] = value
    return fields


def search(query):
    if not query.strip():
        return []
    text = command(["apt-cache", "search", "--names-only", "--", re.escape(query.strip())], timeout=45)
    result = []
    apps = application_packages()
    lines = sorted(text.splitlines(), key=lambda line: (not line.lower().startswith(query.strip().lower()), line))
    for line in lines[:100]:
        name, _, description = line.partition(" - ")
        if PACKAGE.fullmatch(name) and route({"name": name}, apps) == "app":
            result.append(dict(name=name, pkg=name, category="Package", subtitle=description,
                               icon="package-x-generic-symbolic"))
    return result


def local_changelog(pkg):
    if not PACKAGE.fullmatch(pkg):
        return "", ""
    base = Path("/usr/share/doc") / pkg.split(":")[0]
    for name in ("changelog.Debian.gz", "changelog.gz", "changelog.Debian", "changelog"):
        path = base / name
        if not path.is_file():
            continue
        try:
            opener = gzip.open if name.endswith(".gz") else open
            with opener(path, "rt", encoding="utf-8", errors="replace") as stream:
                text = stream.read(20000)
            return text, changelog_date(text)
        except OSError:
            continue
    return "", ""


def changelog_date(text):
    for line in text.splitlines():
        if line.startswith(" -- ") and "  " in line:
            try:
                return email.utils.parsedate_to_datetime(line.rsplit("  ", 1)[1]).astimezone().strftime("%Y-%m-%d")
            except (ValueError, TypeError, OverflowError):
                continue
    return ""


def installed_date(pkg):
    if not PACKAGE.fullmatch(pkg):
        return ""
    matches = []
    for path in Path("/var/log").glob("dpkg.log*"):
        try:
            opener = gzip.open if path.suffix == ".gz" else open
            with opener(path, "rt", encoding="utf-8", errors="replace") as stream:
                for line in stream:
                    parts = line.split()
                    if len(parts) >= 4 and parts[2] in ("install", "upgrade") and parts[3].split(":")[0] == pkg.split(":")[0]:
                        matches.append(" ".join(parts[:2]))
        except OSError:
            continue
    return max(matches, default="")


def desktop_for_package(pkg):
    if not PACKAGE.fullmatch(pkg):
        return ""
    try:
        paths = command(["dpkg-query", "-L", pkg]).splitlines()
    except RuntimeError:
        return ""
    return next((p for p in paths if p.startswith("/usr/share/applications/") and p.endswith(".desktop")), "")


def install(pkg):
    if not PACKAGE.fullmatch(pkg):
        raise ValueError("Invalid package name.")
    return command(["pkexec", "apt-get", "install", "-y", "--no-remove", "--no-install-recommends", pkg], timeout=1800)


def catalog():
    path = Path(os.environ.get("ZENOVA_APP_DATA", Path(__file__).resolve().parents[2] / "share/zenova")) / "store-catalog.json"
    return json.loads(path.read_text())


def package_available(pkg):
    if not PACKAGE.fullmatch(pkg):
        return False
    result = subprocess.run(["apt-cache", "show", "--no-all-versions", pkg],
                            capture_output=True, text=True, timeout=30, check=False)
    return result.returncode == 0 and bool(result.stdout.strip())


def bundled_app_version(pkg):
    return zenova_updates.bundled_app_versions().get(pkg, "")


def available_updates(installed_versions):
    result = updates()
    error, releases = "", {}
    try:
        releases = zenova_updates.app_releases()
        bundled = zenova_updates.bundled_app_versions()
        for pkg, release in releases.items():
            current = installed_versions.get(pkg) or bundled.get(pkg)
            # An app absent from both dpkg and the bundled OS manifest is not installed.
            if current and is_newer_version(release["version"], current):
                result[pkg] = dict(release, kind="zenova-app", installed=current)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        error = "The signed Zenova app feed could not be checked: " + str(exc)
    return result, error, releases


def download_update(update, directory):
    """Download only the exact reviewed update into a user-selected folder."""
    destination = Path(directory)
    destination.mkdir(parents=True, exist_ok=True)
    if update.get("kind") == "zenova-app":
        return zenova_updates.download_app(update, str(destination))
    from package_routes import pinned_specs
    members = update.get("members", [update])
    specs = pinned_specs(members)
    result = subprocess.run(
        ["apt-get", "download", *specs],
        cwd=str(destination), capture_output=True, text=True, timeout=1800, check=False,
    )
    if result.returncode:
        raise RuntimeError((result.stderr or result.stdout)[-3000:] or "Package download failed.")
    return str(destination)


def install_update(update):
    if update["kind"] == "zenova-app":
        return zenova_updates.install_app(update)
    from package_routes import pinned_specs
    members = update.get("members", [update])
    specs = pinned_specs(members)
    simulation = subprocess.run(["apt-get", "-s", "--no-remove", "--only-upgrade",
                                 "--no-install-recommends", "install", "--", *specs],
                                capture_output=True, text=True, timeout=180, check=False)
    planned = parse_upgrade_lines(simulation.stdout)
    expected = {(item["name"], item["version"]) for item in members}
    if (simulation.returncode or any(line.startswith("Remv ") for line in simulation.stdout.splitlines())
            or {(p["name"], p["version"]) for p in planned} != expected):
        raise RuntimeError("This update needs additional package changes. Update system components in Settings first, then try again.")
    return command(["pkexec", "apt-get", "install", "-y", "--no-remove", "--only-upgrade",
                    "--no-install-recommends", "--", *specs], timeout=1800)
