#!/usr/bin/python3
"""Pure helpers for Zenova's verified component update path."""
from __future__ import annotations

import hashlib
import json
import subprocess
import tempfile
import urllib.request
from pathlib import Path


def verify_release_signature(sums: bytes, signature: bytes, keyring: str) -> None:
    """Reject unsigned releases and releases without the pinned keyring."""
    if not Path(keyring).is_file():
        raise ValueError("The Zenova update signing key is missing.")
    with tempfile.TemporaryDirectory() as folder:
        data, sig = Path(folder) / "sums", Path(folder) / "sig"
        data.write_bytes(sums)
        sig.write_bytes(signature)
        result = subprocess.run(["gpgv", "--keyring", keyring, str(sig), str(data)],
                                capture_output=True, timeout=30, check=False)
        if result.returncode:
            raise ValueError("The Zenova update signature is not valid.")


def is_newer_version(candidate: str, installed: str) -> bool:
    """Return True when candidate is newer under Debian version ordering."""
    result = subprocess.run(
        ["dpkg", "--compare-versions", candidate, "gt", installed],
        capture_output=True, text=True, timeout=10, check=False,
    )
    if result.returncode not in (0, 1):
        raise RuntimeError(result.stderr.strip() or "dpkg version comparison failed")
    return result.returncode == 0


MAX_OS_PACKAGE_BYTES = 5 * 1024 * 1024 * 1024  # 5 GiB safety ceiling


def verify_sha256(payload: bytes, expected: str) -> bool:
    """Verify bytes against a raw SHA-256 digest or a sha256: prefixed digest."""
    expected = expected.strip().lower()
    if expected.startswith("sha256:"):
        expected = expected.split(":", 1)[1]
    if len(expected) != 64 or any(ch not in "0123456789abcdef" for ch in expected):
        return False
    return hashlib.sha256(payload).hexdigest() == expected


def verify_sha256_file(path: str, expected: str) -> bool:
    """Stream-verify a file on disk against a raw or sha256:-prefixed SHA-256 digest."""
    expected = expected.strip().lower()
    if expected.startswith("sha256:"):
        expected = expected.split(":", 1)[1]
    if len(expected) != 64 or any(ch not in "0123456789abcdef" for ch in expected):
        return False
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest() == expected


def fetch_release_json(request: urllib.request.Request) -> dict:
    """Fetch and decode a bounded GitHub release response."""
    with urllib.request.urlopen(request, timeout=25) as response:
        payload = response.read(1_000_001)
    if len(payload) > 1_000_000:
        raise ValueError("GitHub release metadata exceeds the 1 MiB safety limit.")
    value = json.loads(payload.decode("utf-8"))
    if not isinstance(value, dict):
        raise ValueError("GitHub release metadata has an unexpected format.")
    return value


def friendly_error(text: str) -> str:
    """One plain sentence for the person; the raw text stays under technical details."""
    lower = str(text).lower()
    for needles, message in (
        (("temporary failure", "could not resolve", "name or service", "network is unreachable", "timed out",
          "connection refused", "failed to fetch", "urlopen error"),
         "Couldn’t check or download because of the network. Check your internet connection and try again."),
        (("signature",), "The update couldn’t be verified, so nothing was installed."),
        (("sha-256",), "The download was damaged, so nothing was installed. Try again."),
        (("no space left",), "Your disk is full. Free some space and try again."),
        (("could not get lock", "unable to acquire"), "Another update is already running. Try again in a few minutes."),
        (("not authorized", "dismissed", "incorrect password", "secrets were required"),
         "The password wasn’t accepted or the request was cancelled."),
        (("404", "no zenova system update"), "No update is available from Zenova right now."),
    ):
        if any(needle in lower for needle in needles):
            return message
    return "Something went wrong. Please try again."


def human_size(size: int) -> str:
    if size >= 1_000_000_000:
        return f"{size / 1_000_000_000:.2f} GB"
    return f"{size / 1_000_000:.1f} MB" if size >= 1_000_000 else f"{max(1, round(size / 1000))} KB" if size else ""
