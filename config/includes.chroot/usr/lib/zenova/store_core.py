"""Read-only package metadata and guarded APT operations for Zenova Store."""
import email.utils
import gzip
import json
from pathlib import Path
import re
import subprocess
import urllib.request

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
    return [line.split()[1] for line in out.splitlines() if line.startswith("Inst ") and len(line.split()) > 1]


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
    lines = sorted(text.splitlines(), key=lambda line: (not line.lower().startswith(query.strip().lower()), line))
    for line in lines[:100]:
        name, _, description = line.partition(" - ")
        if PACKAGE.fullmatch(name):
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
    path = Path(__file__).resolve().parents[2] / "share/zenova/store-catalog.json"
    return json.loads(path.read_text())


def zenova_release():
    """Read public release notes and the actual system asset publication date."""
    from update_manager import OS_BASE, _download
    req = urllib.request.Request("https://api.github.com/repos/Tifebot/zenova-os/releases/tags/zenova-os-update",
                                 headers={"User-Agent": "Zenova-Store", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=30) as response:
        release = json.loads(response.read(2_000_000))
    assets = [a for a in release.get("assets", []) if re.fullmatch(r"zenova-system_[0-9][A-Za-z0-9.+~-]*_all[.]deb", a["name"])]
    if not assets:
        raise RuntimeError("No published Zenova system package was found.")
    asset = max(assets, key=lambda a: a.get("updated_at", ""))
    notes = _download(OS_BASE + "NOTES.txt", 300000).decode("utf-8", "replace")
    return asset["name"], asset.get("updated_at", "")[:10], notes[:20000]
