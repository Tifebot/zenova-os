"""Tests for the network- and GTK-independent update helpers."""
import hashlib
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch
from urllib.error import URLError

MODULE_PATH = (Path(__file__).resolve().parents[1] /
               "config/includes.chroot/usr/lib/zenova/update_core.py")
SPEC = importlib.util.spec_from_file_location("zenova_update_core", MODULE_PATH)
CORE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CORE)


class UpdateCoreTests(unittest.TestCase):
    def test_signature_requires_pinned_key_and_valid_signature(self):
        import tempfile
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as folder:
            key = Path(folder) / "key.gpg"
            with self.assertRaisesRegex(ValueError, "key is missing"):
                CORE.verify_release_signature(b"sums", b"signature", str(key))
            key.write_bytes(b"key")
            with patch.object(CORE.subprocess, "run", return_value=SimpleNamespace(returncode=1)):
                with self.assertRaisesRegex(ValueError, "signature is not valid"):
                    CORE.verify_release_signature(b"sums", b"signature", str(key))
            with patch.object(CORE.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as verify:
                CORE.verify_release_signature(b"sums", b"signature", str(key))
                self.assertEqual(verify.call_args.args[0][:3], ["gpgv", "--keyring", str(key)])

    def test_version_compare_uses_debian_ordering(self):
        self.assertTrue(CORE.is_newer_version("1.0.9", "1.0.8"))
        self.assertFalse(CORE.is_newer_version("1.0.8", "1.0.9"))
        self.assertFalse(CORE.is_newer_version("1.0.9", "1.0.9"))

    def test_sha256_accepts_matching_digest(self):
        payload = b"zenova update package"
        self.assertTrue(CORE.verify_sha256(payload, hashlib.sha256(payload).hexdigest()))

    def test_sha256_rejects_corrupted_payload_and_malformed_digest(self):
        payload = b"zenova update package"
        digest = hashlib.sha256(payload).hexdigest()
        self.assertFalse(CORE.verify_sha256(payload + b"corrupt", digest))
        self.assertFalse(CORE.verify_sha256(payload, "not-a-digest"))

    def test_release_network_failure_is_reported(self):
        request = object()
        with patch.object(CORE.urllib.request, "urlopen",
                          side_effect=URLError("offline")):
            with self.assertRaises(URLError):
                CORE.fetch_release_json(request)

    def test_file_sha256_and_5gib_cap(self):
        import tempfile
        self.assertEqual(CORE.MAX_OS_PACKAGE_BYTES, 5 * 1024 * 1024 * 1024)
        self.assertEqual(CORE.human_size(2_500_000_000), "2.50 GB")
        payload = b"zenova streaming update"
        with tempfile.NamedTemporaryFile() as fh:
            fh.write(payload)
            fh.flush()
            digest = hashlib.sha256(payload).hexdigest()
            self.assertTrue(CORE.verify_sha256_file(fh.name, digest))
            self.assertFalse(CORE.verify_sha256_file(fh.name, "0" * 64))


if __name__ == "__main__":
    unittest.main()
