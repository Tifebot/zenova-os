"""Check update separation, signed app assets and rescue media safeguards."""
import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
CHROOT = ROOT / "config/includes.chroot"
sys.path.insert(0, str(CHROOT / "usr/lib/zenova"))
import package_routes as routes
import rescue_media
import rescue_writer
import store_core
import zenova_updates


class RoutingTests(unittest.TestCase):
    def test_application_and_system_updates_are_separate(self):
        apps = {"vlc", "libreoffice", "gnome-shell", "linux-image-amd64"}
        for package in ("vlc", "libreoffice", "zenova-app-store", "zenova-app-calendar"):
            self.assertEqual(routes.route({"name": package}, apps), "app")
        for package in ("zenova-system", "linux-image-amd64", "openssl", "libc6",
                        "gnome-shell", "firmware-linux", "systemd"):
            self.assertEqual(routes.route({"name": package}, apps), "system")
        self.assertEqual(routes.route({"name": "vlc:amd64"}, apps), "app")
        for package in ("vlc-plugin-base", "vlc-bin", "libvlc5", "libvlccore9"):
            self.assertEqual(routes.app_family(package, apps), "vlc")
        self.assertEqual(routes.app_family("libreoffice-writer", apps), "libreoffice")

    def test_apt_plan_and_pinning(self):
        plan = routes.parse_upgrade_lines("Inst vlc [1.0] (2.0 Debian)\nInst libx [3] (4 Repo)\n")
        self.assertEqual(routes.pinned_specs(plan), ["libx=4", "vlc=2.0"])
        with self.assertRaises(ValueError):
            routes.pinned_specs([{"name": "--evil", "version": "1"}])

    def test_store_groups_app_components(self):
        output = "Inst vlc [1] (2 Repo)\nInst vlc-bin [1] (2 Repo)\nInst libc6 [1] (2 Repo)\n"
        with patch.object(store_core, "command", return_value=output), \
             patch.object(store_core, "application_packages", return_value={"vlc"}):
            updates = store_core.updates()
        self.assertEqual(set(updates), {"vlc"})
        self.assertEqual([m["name"] for m in updates["vlc"]["members"]], ["vlc", "vlc-bin"])

    def test_store_downloads_only_the_selected_pinned_apt_update(self):
        update = dict(name="vlc", version="2.0", kind="apt")
        with tempfile.TemporaryDirectory() as folder, \
             patch.object(store_core.subprocess, "run",
                          return_value=MagicMock(returncode=0, stdout="Fetched")) as run:
            result = store_core.download_update(update, folder)
        self.assertEqual(result, folder)
        args = run.call_args.args[0]
        self.assertEqual(args[:2], ["apt-get", "download"])
        self.assertEqual(run.call_args.kwargs["cwd"], folder)
        self.assertIn("vlc=2.0", args)

    def test_store_downloads_signed_zenova_app_through_verified_path(self):
        release = dict(kind="zenova-app", pkg="zenova-app-store", version="1.2",
                       url="https://example.invalid/store.deb", digest="a" * 64)
        with tempfile.TemporaryDirectory() as folder, \
             patch.object(zenova_updates, "download_app", return_value=folder + "/store.deb") as download:
            result = store_core.download_update(release, folder)
        self.assertEqual(result, folder + "/store.deb")
        download.assert_called_once_with(release, folder)

    def test_store_does_not_install_unreviewed_apt_changes(self):
        update = dict(name="vlc", version="2", kind="apt")
        simulation = MagicMock(returncode=0, stdout="Inst vlc [1] (2 Repo)\nInst libc6 [1] (2 Repo)\n")
        with patch.object(store_core.subprocess, "run", return_value=simulation), patch.object(store_core, "command") as run:
            with self.assertRaisesRegex(RuntimeError, "additional package changes"):
                store_core.install_update(update)
            run.assert_not_called()

    def test_signed_feed_filters_unknown_assets(self):
        sums = ("a" * 64 + "  zenova-app-store_0.1.9_amd64.deb\n" +
                "b" * 64 + "  zenova-app-unknown_0.1.9_all.deb\n").encode()
        with patch.object(zenova_updates, "download_bytes", side_effect=[sums, b"sig"]), \
             patch.object(zenova_updates, "verify_release_signature") as verify:
            releases = zenova_updates.app_releases()
        verify.assert_called_once()
        self.assertEqual(set(releases), {"zenova-app-store"})
        self.assertEqual(releases["zenova-app-store"]["name"], "Zenova Store")

    def test_signed_app_updates_only_include_installed_or_bundled_apps(self):
        releases = {
            "zenova-app-files": dict(name="Zenova Files", version="0.2.0", pkg="zenova-app-files"),
            "zenova-app-music": dict(name="Zenova Music", version="0.2.0", pkg="zenova-app-music"),
        }
        bundled = {"zenova-app-files": "0.1.9", "zenova-app-music": "0.2.0"}
        with patch.object(store_core, "updates", return_value={}), \
             patch.object(zenova_updates, "app_releases", return_value=releases), \
             patch.object(zenova_updates, "bundled_app_versions", return_value=bundled):
            updates, error, _releases = store_core.available_updates({})
        self.assertFalse(error)
        self.assertEqual(set(updates), {"zenova-app-files"})
        self.assertEqual(updates["zenova-app-files"]["installed"], "0.1.9")

    def test_signed_app_updates_do_not_list_uninstalled_apps(self):
        releases = {"zenova-app-files": dict(name="Zenova Files", version="0.2.0", pkg="zenova-app-files")}
        with patch.object(store_core, "updates", return_value={}), \
             patch.object(zenova_updates, "app_releases", return_value=releases), \
             patch.object(zenova_updates, "bundled_app_versions", return_value={}):
            updates, _error, _releases = store_core.available_updates({})
        self.assertEqual(updates, {})

    def test_failed_signature_never_returns_releases(self):
        with patch.object(zenova_updates, "download_bytes", side_effect=[b"sums", b"sig"]), \
             patch.object(zenova_updates, "verify_release_signature", side_effect=ValueError("invalid")):
            with self.assertRaisesRegex(ValueError, "invalid"):
                zenova_updates.app_releases()

    def test_rescue_requires_signed_digest_and_exact_confirmation(self):
        data = ("a" * 64 + "  zenova-production.iso\n").encode()
        with patch.object(rescue_media, "verify_release_signature"):
            self.assertEqual(rescue_media.image_digest(data, b"sig"), "a" * 64)
            with self.assertRaises(ValueError):
                rescue_media.image_digest(b"invalid", b"sig")
        with patch.object(rescue_writer.os, "geteuid", return_value=0), \
             patch.object(rescue_writer, "image_digest") as digest:
            with self.assertRaisesRegex(ValueError, "confirmation"):
                rescue_writer.write_image("image", "sums", "sig", "/dev/sdb", "token", "yes")
            digest.assert_not_called()

    def test_rescue_writer_verifies_and_reads_back_a_simulated_drive(self):
        import os
        import stat
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            image, drive = folder / "image", folder / "drive"
            image.write_bytes(b"verified image" * 100)
            drive.write_bytes(b"0" * 2000)
            sums, sig = folder / "sums", folder / "sig"
            sums.write_bytes(b"sums")
            sig.write_bytes(b"sig")
            digest = hashlib.sha256(image.read_bytes()).hexdigest()
            drive_inode = drive.stat().st_ino
            real_fstat = os.fstat
            def fake_fstat(fd):
                info = real_fstat(fd)
                if info.st_ino == drive_inode:
                    return SimpleNamespace(st_mode=stat.S_IFBLK, st_rdev=os.makedev(8, 16))
                return info
            disk = dict(path=str(drive), token="token", size=2000, major_minor="8:16")
            with patch.object(rescue_writer.os, "geteuid", return_value=0), \
                 patch.object(rescue_writer.os, "fstat", side_effect=fake_fstat), \
                 patch.object(rescue_writer, "image_digest", return_value=digest), \
                 patch.object(rescue_writer, "disks", return_value=[disk]):
                rescue_writer.write_image(str(image), str(sums), str(sig), str(drive), "token", "ERASE " + str(drive))
            self.assertEqual(drive.read_bytes()[:image.stat().st_size], image.read_bytes())

    def test_rescue_disks_exclude_mounted_and_fixed_drives(self):
        disks = {"blockdevices": [
            dict(name="/dev/sda", type="disk", rm=False, ro=False, size=100, **{"maj:min": "8:0"}),
            dict(name="/dev/sdb", type="disk", rm=True, ro=False, size=100, serial="one",
                 **{"maj:min": "8:16"}, children=[{"mountpoints": ["/media/user"]}]),
            dict(name="/dev/sdc", type="disk", rm=True, ro=False, size=100, serial="two",
                 **{"maj:min": "8:32"}, mountpoints=[]),
        ]}
        with patch.object(rescue_media.subprocess, "run", return_value=MagicMock(stdout=json.dumps(disks))):
            self.assertEqual([d["path"] for d in rescue_media.disks()], ["/dev/sdc"])
        self.assertEqual(rescue_media.hash_stream(io.BytesIO(b"test")),
                         (hashlib.sha256(b"test").hexdigest(), 4))


@unittest.skipUnless(shutil.which("dpkg-deb"), "dpkg-deb required")
class PackagingTests(unittest.TestCase):
    def test_system_and_app_packages_build_and_do_not_own_same_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "root"
            shutil.copytree(CHROOT, root, ignore=shutil.ignore_patterns("__pycache__"))
            share = root / "usr/share/zenova"
            specs = json.loads((share / "app-packages.json").read_text())
            versions = {app: "0.1.1" for app in specs}
            versions["system"] = "0.1.1000001"
            (share / "app-versions.json").write_text(json.dumps(versions))
            (share / "app-notes.json").write_text("{}")
            for app, spec in specs.items():
                if spec.get("native"):
                    executable = root / "usr/bin" / ("zenova-" + app)
                    executable.write_text("#!/bin/sh\nexit 0\n")
                    executable.chmod(0o755)
            out = Path(tmp) / "debs"
            subprocess.run([sys.executable, str(share / "make-app-debs.py"), str(root), str(out)], check=True)
            system = Path(tmp) / "system.deb"
            subprocess.run(["sh", str(share / "make-system-deb.sh"), versions["system"], str(root), str(system)], check=True)
            self.assertEqual(len(list(out.glob("*.deb"))), len(specs))
            subprocess.run(["dpkg-deb", "-x", str(system), str(Path(tmp) / "system")], check=True)
            launcher = Path(tmp) / "system/usr/bin/zenova-store"
            self.assertIn("/usr/lib/zenova/run-app", launcher.read_text())
            for deb in out.glob("*.deb"):
                listing = subprocess.check_output(["dpkg-deb", "-c", str(deb)], text=True)
                self.assertIn("./opt/zenova/apps/", listing)
                self.assertNotIn("./usr/bin/", listing)
                depends = subprocess.check_output(["dpkg-deb", "-f", str(deb), "Depends"], text=True)
                self.assertIn("zenova-system", depends)


if __name__ == "__main__":
    unittest.main()
