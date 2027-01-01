"""Verify signed Zenova rescue images and identify unmounted removable disks."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import urllib.request

from update_core import verify_release_signature
from zenova_updates import BASE, KEY, download_bytes

ISO_NAME = "zenova-production.iso"
ISO_LIMIT = 16 * 1024 ** 3


def image_digest(manifest, signature):
    verify_release_signature(manifest, signature, KEY)
    for line in manifest.decode("ascii").splitlines():
        match = re.fullmatch(r"([a-fA-F0-9]{64})\s+\*?zenova-production\.iso", line)
        if match:
            return match.group(1).lower()
    raise ValueError("The signed manifest does not contain the Zenova rescue image.")


def manifest():
    data = download_bytes(BASE + "zenova-iso-SHA256SUMS", 16_000)
    sig = download_bytes(BASE + "zenova-iso-SHA256SUMS.asc", 16_000)
    return data, sig, image_digest(data, sig)


def hash_stream(stream):
    digest, size = hashlib.sha256(), 0
    while chunk := stream.read(1024 * 1024):
        size += len(chunk)
        if size > ISO_LIMIT:
            raise ValueError("The rescue image exceeds the size limit.")
        digest.update(chunk)
    return digest.hexdigest(), size


def disks():
    result = subprocess.run(["lsblk", "--json", "--bytes", "--paths", "--output",
                             "NAME,TYPE,SIZE,RM,RO,MODEL,SERIAL,MAJ:MIN,MOUNTPOINTS"],
                            capture_output=True, text=True, check=True, timeout=20)
    found = []
    def mounted(node):
        return any(node.get("mountpoints") or []) or any(mounted(c) for c in node.get("children", []))
    for disk in json.loads(result.stdout)["blockdevices"]:
        if (disk.get("type") != "disk" or not disk.get("rm") or disk.get("ro") or mounted(disk)
                or not re.fullmatch(r"/dev/[a-zA-Z0-9_-]+", disk["name"])):
            continue
        major_minor = disk.get("maj:min") or ""
        if not re.fullmatch(r"\d+:\d+", major_minor):
            continue
        try:
            sequence = (Path("/sys/dev/block") / major_minor / "diskseq").read_text().strip()
        except OSError:
            sequence = ""
        serial = (disk.get("serial") or "").strip()
        if not sequence and not serial:
            continue
        identity = json.dumps([disk["name"], disk["size"], major_minor, serial, sequence], separators=(",", ":"))
        found.append(dict(path=disk["name"], size=int(disk["size"]), major_minor=major_minor,
                          model=(disk.get("model") or "Removable drive").strip(),
                          token=hashlib.sha256(identity.encode()).hexdigest()))
    return found


def download_image(path, expected, progress=None, cancel=None):
    """Download to a temporary sibling and publish only after verification."""
    import tempfile
    target = Path(path)
    with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".zenova-image-", delete=False) as output:
        temporary = Path(output.name)
        try:
            request = urllib.request.Request(BASE + ISO_NAME, headers={"User-Agent": "Zenova-Backup"})
            digest, size = hashlib.sha256(), 0
            with urllib.request.urlopen(request, timeout=300) as response:
                total = int(response.headers.get("Content-Length") or 0)
                while chunk := response.read(1024 * 1024):
                    if cancel and cancel.is_set():
                        raise RuntimeError("ISO download cancelled.")
                    size += len(chunk)
                    if progress:
                        progress(size, total)
                    if size > ISO_LIMIT:
                        raise ValueError("The rescue image exceeds the size limit.")
                    digest.update(chunk)
                    output.write(chunk)
            output.flush()
            os.fsync(output.fileno())
            if digest.hexdigest() != expected:
                raise ValueError("The rescue image failed SHA-256 verification.")
            output.close()
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)
