"""Store metadata, app associations and subscription safeguards."""
import configparser
import importlib.util
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch, MagicMock

ROOT = Path(__file__).resolve().parents[1]
CHROOT = ROOT / "config/includes.chroot"
sys.path.insert(0, str(CHROOT / "usr/lib/zenova"))
import store_core


class StoreTests(unittest.TestCase):
    def test_package_names_are_validated(self):
        for name in ("--allow-unauthenticated", "git; reboot", "../etc"):
            with self.assertRaises(ValueError):
                store_core.metadata(name)
            with self.assertRaises(ValueError):
                store_core.install(name)

    def test_metadata_and_changelog_date(self):
        with patch.object(store_core, "command", return_value="Package: demo\nVersion: 2.0\nDescription: Example\n More detail\n\n"):
            self.assertEqual(store_core.metadata("demo")["Description"], "Example\nMore detail")
        self.assertEqual(store_core.changelog_date(" -- Example <a@example.org>  Fri, 01 Jan 2027 12:00:00 +0000"), "2027-01-01")

    def test_default_handlers_exist_and_advertise_types(self):
        config = configparser.ConfigParser(interpolation=None)
        config.optionxform = str
        config.read(CHROOT / "etc/xdg/mimeapps.list")
        for mime, name in config["Default Applications"].items():
            desktop = configparser.ConfigParser(interpolation=None)
            desktop.optionxform = str
            desktop.read(CHROOT / "usr/share/applications" / name)
            self.assertIn(mime, desktop["Desktop Entry"]["MimeType"].split(";"))
        self.assertEqual(config["Default Applications"]["application/zip"], "org.zenova.Files.desktop")
        catalog = store_core.catalog()
        self.assertFalse(any(item["name"] == "VLC" and item["category"] == "Play" for item in catalog))
        self.assertTrue(any(item["name"] == "SuperTuxKart" and item["category"] == "Linux Games" for item in catalog))
        store_source = (CHROOT / "usr/lib/zenova/store_app.py").read_text()
        self.assertNotIn("2048", store_source)
        self.assertNotIn("open_snake", store_source)
        self.assertNotIn("Open Update Manager", store_source)
        self.assertIn('"Games"', store_source)
        self.assertIn("Checking for updates", store_source)
        self.assertIn("Gtk.Spinner()", store_source)
        files_desktop = configparser.ConfigParser(interpolation=None)
        files_desktop.optionxform = str
        files_desktop.read(CHROOT / "usr/share/applications/org.zenova.Files.desktop")
        self.assertIn("application/zip", files_desktop["Desktop Entry"]["MimeType"].split(";"))
        for item in store_core.catalog():
            if item.get("desktop"):
                self.assertTrue((CHROOT / "usr/share/applications" / item["desktop"]).is_file())


@unittest.skipUnless(importlib.util.find_spec("icalendar") and importlib.util.find_spec("dateutil"),
                     "Calendar dependencies are required")
class SubscriptionTests(unittest.TestCase):
    def test_https_only_and_sync_removes_stale_events(self):
        import calendar_core
        import calendar_feeds
        from icalendar import Calendar, Event
        import datetime as dt
        for url in ("http://example.org/a", "file:///etc/passwd", "https://user:pass@example.org/a"):
            with self.assertRaises(ValueError):
                calendar_feeds.validate_url(url)
        with tempfile.TemporaryDirectory() as folder:
            db = calendar_core.connect(Path(folder) / "calendar.db")
            self.addCleanup(db.close)
            with patch.object(calendar_feeds, "secret", return_value="https://example.org/private"):
                ident = calendar_feeds.add(db, "Work", "https://example.org/private")
                cal = Calendar()
                cal.add("version", "2.0")
                event = Event()
                event.add("uid", "one")
                event.add("summary", "Planning")
                event.add("dtstart", dt.datetime(2027, 1, 1, 9, tzinfo=dt.timezone.utc))
                event.add("dtend", dt.datetime(2027, 1, 1, 10, tzinfo=dt.timezone.utc))
                cal.add_component(event)
                opener = MagicMock()
                opener.open.return_value.__enter__.return_value = io.BytesIO(cal.to_ical())
                with patch.object(calendar_feeds.urllib.request, "build_opener", return_value=opener):
                    calendar_feeds.sync(db, ident)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM events").fetchone()[0], 1)
                empty = Calendar()
                empty.add("version", "2.0")
                opener.open.return_value.__enter__.return_value = io.BytesIO(empty.to_ical())
                with patch.object(calendar_feeds.urllib.request, "build_opener", return_value=opener):
                    calendar_feeds.sync(db, ident)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM events").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
