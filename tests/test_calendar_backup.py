"""Local storage and safety checks for Zenova Calendar and Backup."""
import datetime as dt
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch, MagicMock
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/lib/zenova"))
import backup_core as backup

HAS_DATEUTIL = importlib.util.find_spec("dateutil") is not None
if HAS_DATEUTIL:
    import calendar_core as calendar


class IsolatedTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.env = patch.dict(os.environ, {
            "XDG_CONFIG_HOME": str(self.root / "config"),
            "XDG_DATA_HOME": str(self.root / "data"),
            "XDG_CACHE_HOME": str(self.root / "cache"),
        })
        self.env.start()
        self.addCleanup(self.env.stop)


@unittest.skipUnless(HAS_DATEUTIL, "python3-dateutil is required")
class CalendarTests(IsolatedTest):
    def setUp(self):
        super().setUp()
        self.db = calendar.connect()
        self.addCleanup(self.db.close)

    def event(self, **changes):
        item = dict(title="Meeting", start="2026-03-01T09:00:00-05:00",
                    end="2026-03-01T10:00:00-05:00", zone="America/New_York")
        item.update(changes)
        return calendar.save(self.db, item)

    def test_recurrence_preserves_local_time_across_dst(self):
        self.event(rule="FREQ=WEEKLY;COUNT=3")
        events = calendar.occurrences(self.db, dt.datetime(2026, 3, 1, tzinfo=dt.timezone.utc),
                                      dt.datetime(2026, 3, 20, tzinfo=dt.timezone.utc))
        self.assertEqual([e["occurrence"].hour for e in events], [9, 9, 9])
        self.assertNotEqual(events[0]["occurrence"].utcoffset(), events[1]["occurrence"].utcoffset())

    def test_calendar_management_preserves_events(self):
        calendar.add_calendar(self.db, "Work", "green")
        ident = self.event(calendar="Work")
        calendar.update_calendar(self.db, "Work", "Office", "peach")
        self.assertEqual(self.db.execute("SELECT calendar FROM events WHERE id=?", (ident,)).fetchone()[0], "Office")
        calendar.remove_calendar(self.db, "Office")
        self.assertEqual(self.db.execute("SELECT calendar FROM events WHERE id=?", (ident,)).fetchone()[0], "Personal")
        with self.assertRaises(ValueError):
            calendar.update_calendar(self.db, "Personal", "Other", "blue")
        with self.assertRaises(ValueError):
            calendar.add_calendar(self.db, "personal")

    def test_repeat_rule_bounds_and_local_end_date(self):
        rule = calendar.recurrence_rule("Weekly", "2", "After", "3", "", "UTC")
        self.assertEqual(rule, "FREQ=WEEKLY;INTERVAL=2;COUNT=3")
        rule = calendar.recurrence_rule("Daily", "1", "On date", "", "2026-03-01", "America/New_York")
        self.assertIn("UNTIL=20260302T045959Z", rule)
        with self.assertRaises(ValueError):
            calendar.recurrence_rule("Daily", "0", "Never", "", "", "UTC")

    def test_validation_and_delete(self):
        with self.assertRaises(ValueError):
            self.event(end="2026-02-01T10:00:00-05:00")
        with self.assertRaises(ValueError):
            self.event(rule="FREQ=SECONDLY")
        ident = self.event()
        calendar.remove(self.db, ident)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM events").fetchone()[0], 0)

    def test_private_agenda_and_notification_deduplication(self):
        now = dt.datetime.now(ZoneInfo(calendar.local_zone())).replace(second=0, microsecond=0)
        self.event(start=now.isoformat(), end=(now + dt.timedelta(hours=1)).isoformat(),
                   zone=calendar.local_zone(), reminder=0)
        with patch.object(calendar.subprocess, "run", return_value=MagicMock(returncode=0)) as run:
            calendar.agenda_tick(self.db, now)
            calendar.agenda_tick(self.db, now)
            self.assertEqual(run.call_count, 1)
        data = json.loads(calendar.cache_file().read_text())
        self.assertEqual(data["title"], "")
        self.assertEqual(data["lock_title"], "")
        calendar.set_setting(self.db, "desktop_titles", "1")
        calendar.agenda_tick(self.db, now, notify=False)
        self.assertEqual(json.loads(calendar.cache_file().read_text())["title"], "Meeting")

    def test_focus_restores_previous_notification_setting(self):
        now = dt.datetime.now(dt.timezone.utc)
        self.event(start=(now - dt.timedelta(minutes=1)).isoformat(),
                   end=(now + dt.timedelta(minutes=1)).isoformat(), zone="UTC", calendar="Focus")
        calendar.set_setting(self.db, "focus_enabled", "1")
        with patch.object(calendar.subprocess, "run", side_effect=[
            MagicMock(returncode=0, stdout="true\n"), MagicMock(returncode=0),
            MagicMock(returncode=0, stdout="false\n"), MagicMock(returncode=0)
        ]) as run:
            calendar.focus_tick(self.db, now)
            self.assertEqual(calendar.setting(self.db, "focus_owned"), "1")
            calendar.set_setting(self.db, "focus_enabled", "0")
            calendar.focus_tick(self.db, now)
            self.assertEqual(calendar.setting(self.db, "focus_owned"), "0")
            self.assertEqual(run.call_args_list[-1].args[0][-1], "true")

    @unittest.skipUnless(importlib.util.find_spec("icalendar"), "python3-icalendar is required")
    def test_ics_roundtrip(self):
        self.event(rule="FREQ=WEEKLY;COUNT=3")
        self.event(title="Holiday", start="2026-03-10T00:00:00-04:00",
                   end="2026-03-11T00:00:00-04:00", all_day=1)
        file = self.root / "events.ics"
        calendar.export_ics(self.db, file)
        other = calendar.connect(self.root / "import.sqlite3")
        self.addCleanup(other.close)
        self.assertEqual(calendar.import_ics(other, file), (2, 0))
        self.assertEqual(calendar.import_ics(other, file), (2, 0))
        self.assertEqual(other.execute("SELECT COUNT(*) FROM events").fetchone()[0], 2)
        self.assertEqual(other.execute("SELECT all_day FROM events WHERE title='Holiday'").fetchone()[0], 1)


class BackupTests(IsolatedTest):
    def test_private_config_and_lock(self):
        backup.save_config({"repositories": [], "active": ""})
        self.assertEqual((backup.home_dir() / "config.json").stat().st_mode & 0o777, 0o600)
        with backup.locked():
            with self.assertRaises(RuntimeError):
                with backup.locked():
                    pass

    def test_changed_mount_is_rejected(self):
        repo = {"location": str(self.root / "repo"), "mount": ["/media/disk", "uuid"]}
        with patch.object(backup, "mount_identity", return_value=["/", "other"]):
            with self.assertRaises(RuntimeError):
                backup.check_destination(repo)

    def test_destination_inside_source_is_rejected(self):
        repo = {"location": str(self.root / "repo"), "sources": [str(self.root)], "excludes": []}
        with self.assertRaises(ValueError):
            backup.backup(repo)

    def test_original_restore_cannot_write_outside_home(self):
        repo = {"id": "test"}
        snap = {"id": "abcd", "paths": ["/etc"]}
        with patch.object(backup, "snapshots", return_value=[snap]), patch.object(backup, "operation") as operation:
            with self.assertRaises(ValueError):
                backup.restore_original(repo, "abcd", overwrite=True)
            operation.assert_not_called()

    @unittest.skipUnless(os.environ.get("ZENOVA_TEST_RESTIC") == "1", "optional real Restic integration")
    def test_real_backup_and_restore(self):
        source = self.root / "source"
        source.mkdir()
        (source / "sample.txt").write_text("hello")
        (source / "other.txt").write_text("other")
        repo = backup.add_repository(str(self.root / "repo"))
        repo["sources"] = [str(source)]
        progress = []
        backup.backup(repo, progress.append)
        snapshot = backup.snapshots(repo)[0]["id"]
        restored = backup.restore(repo, snapshot, self.root)
        self.assertEqual(next(restored.rglob("sample.txt")).read_text(), "hello")
        selected = backup.restore(repo, snapshot, self.root, str(source / "sample.txt"))
        self.assertEqual(next(selected.rglob("sample.txt")).read_text(), "hello")
        self.assertFalse(list(selected.rglob("other.txt")))
        self.assertIsInstance(backup.dry_restore(repo, snapshot), str)
        backup.operation(repo, "Verification", ["check", "--read-data"])
        backup.retention(repo)


if __name__ == "__main__":
    unittest.main()
