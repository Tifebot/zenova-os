#!/usr/bin/python3
"""Privileged rescue image writer. Revalidates the signed image and disk identity."""
import hashlib
import os
import stat
import sys

from rescue_media import disks, hash_stream, image_digest


def read_metadata(path):
    with open(path, "rb") as stream:
        data = stream.read(16_001)
    if len(data) > 16_000:
        raise ValueError("Invalid rescue metadata.")
    return data


def write_image(image, manifest, signature, device, token, confirmation):
    if os.geteuid() != 0:
        raise PermissionError("Administrator authorization is required.")
    if confirmation != "ERASE " + device:
        raise ValueError("The erase confirmation does not match.")
    expected = image_digest(read_metadata(manifest), read_metadata(signature))
    fd = os.open(image, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as source:
        if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
            raise ValueError("The image must be a regular file.")
        digest, size = hash_stream(source)
        if not size or digest != expected:
            raise ValueError("The image does not match the signed Zenova release.")
        source.seek(0)
        disk = next((d for d in disks() if d["path"] == device and d["token"] == token), None)
        if not disk or disk["size"] < size:
            raise ValueError("The selected removable drive changed, is mounted, or is too small.")
        out = os.open(device, os.O_RDWR | os.O_EXCL | os.O_NOFOLLOW)
        try:
            info = os.fstat(out)
            major, minor = map(int, disk["major_minor"].split(":"))
            if not stat.S_ISBLK(info.st_mode) or info.st_rdev != os.makedev(major, minor):
                raise ValueError("The selected device changed.")
            if not any(d["path"] == device and d["token"] == token for d in disks()):
                raise ValueError("The selected drive changed.")
            written = hashlib.sha256()
            with os.fdopen(out, "r+b", closefd=False) as target:
                while chunk := source.read(1024 * 1024):
                    written.update(chunk)
                    target.write(chunk)
                target.flush()
                os.fsync(out)
                target.seek(0)
                verified, remaining = hashlib.sha256(), size
                while remaining:
                    chunk = target.read(min(1024 * 1024, remaining))
                    if not chunk:
                        raise ValueError("The rescue drive could not be read back.")
                    verified.update(chunk)
                    remaining -= len(chunk)
            if verified.hexdigest() != expected:
                raise ValueError("The rescue drive failed read-back verification. Do not use it.")
            if written.hexdigest() != expected:
                raise ValueError("The source image changed during writing. Do not use this drive.")
        finally:
            os.close(out)


if __name__ == "__main__":
    try:
        if len(sys.argv) != 7:
            raise ValueError("Invalid rescue writer arguments.")
        write_image(*sys.argv[1:])
    except (OSError, ValueError, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
