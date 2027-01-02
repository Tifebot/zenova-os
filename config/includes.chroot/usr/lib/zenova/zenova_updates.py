"""Signed Zenova application feed and verified package installation."""
import json
from pathlib import Path
import re
import subprocess
import tempfile
import urllib.request

from update_core import (MAX_OS_PACKAGE_BYTES, is_newer_version, verify_sha256, verify_release_signature,
                         verify_sha256_file)

BASE = "https://github.com/Tifebot/zenova-os/releases/download/zenova-os-update/"
KEY = "/usr/share/zenova/update-key.gpg"
ASSET = re.compile(r"(zenova-app-([a-z]+))_([0-9][A-Za-z0-9.+~-]*)_(all|amd64)\.deb")


def download_bytes(url, limit):
    request = urllib.request.Request(url, headers={"User-Agent": "Zenova-Updates"})
    with urllib.request.urlopen(request, timeout=60) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("The update metadata exceeds its size limit.")
    return data


def bundled_app_versions():
    """Return the app versions built into the installed OS."""
    # Only the OS image's manifest says what is built in. The Store component carries a newer
    # list that describes the latest releases, not what this computer has.
    candidates = (Path("/usr/share/zenova/app-versions.json"),)
    for path in candidates:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return {"zenova-app-" + app: version for app, version in data.items()
                    if app != "system" and isinstance(version, str)}
        except (OSError, ValueError, TypeError):
            continue
    return {}


def app_releases():
    specs = json.loads((Path(__file__).resolve().parents[2] / "share/zenova/app-packages.json").read_text())
    sums = download_bytes(BASE + "SHA256SUMS", 128_000)
    verify_release_signature(sums, download_bytes(BASE + "SHA256SUMS.asc", 16_000), KEY)
    releases = {}
    for line in sums.decode("utf-8").splitlines():
        parts = line.split()
        if len(parts) != 2:
            continue
        match = ASSET.fullmatch(parts[1].lstrip("*"))
        if not match or match.group(2) not in specs:
            continue
        if not re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]):
            raise ValueError("Invalid application checksum.")
        package, app, version, _arch = match.groups()
        if package in releases and not is_newer_version(version, releases[package]["version"]):
            continue
        releases[package] = dict(name=specs[app]["name"], pkg=package, version=version,
                                 url=BASE + match.group(0), digest=parts[0], app=app)
    # Notes are optional, but are only displayed when covered by the signed manifest.
    notes_digest = next((line.split()[0] for line in sums.decode().splitlines()
                         if len(line.split()) == 2 and line.split()[1].lstrip("*") == "app-notes.json"), None)
    if notes_digest:
        try:
            raw = download_bytes(BASE + "app-notes.json", 256_000)
            if verify_sha256(raw, notes_digest):
                notes = json.loads(raw)
                for pkg, release in releases.items():
                    if notes.get(pkg, {}).get("version") == release["version"]:
                        release["changes"] = notes[pkg].get("changes", [])
        except (OSError, ValueError, TypeError):
            pass
    return releases


def download_app(release, directory):
    match = ASSET.fullmatch(release["url"].removeprefix(BASE))
    if not match or match.group(1) != release["pkg"] or match.group(3) != release["version"]:
        raise ValueError("Invalid application package.")
    path = Path(directory) / match.group(0)
    request = urllib.request.Request(release["url"], headers={"User-Agent": "Zenova-Updates"})
    with urllib.request.urlopen(request, timeout=300) as response, open(path, "xb") as output:
        total = 0
        while chunk := response.read(256 * 1024):
            total += len(chunk)
            if total > MAX_OS_PACKAGE_BYTES:
                raise ValueError("The application package exceeds the safety limit.")
            output.write(chunk)
    if not verify_sha256_file(str(path), release["digest"]):
        raise ValueError("The application package failed SHA-256 verification.")
    for field, expected in (("Package", release["pkg"]), ("Version", release["version"])):
        result = subprocess.run(["dpkg-deb", "-f", str(path), field], text=True,
                                capture_output=True, check=True, timeout=30)
        if result.stdout.strip() != expected:
            raise ValueError("The application package metadata does not match the signed feed.")
    return str(path)


def install_app(release):
    with tempfile.TemporaryDirectory(prefix="zenova-app-update-") as directory:
        path = download_app(release, directory)
        result = subprocess.run(["pkexec", "apt-get", "install", "-y", "--no-remove",
                                 "--no-install-recommends", path], text=True, capture_output=True,
                                timeout=1800, check=False)
        if result.returncode:
            raise RuntimeError((result.stderr or result.stdout)[-3000:] or "Installation cancelled.")
