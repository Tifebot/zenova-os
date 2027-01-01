"""Local calendar storage, recurrence, interchange and notification delivery."""
import datetime as dt
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import uuid
from zoneinfo import ZoneInfo
from dateutil.rrule import rrulestr

UTC = dt.timezone.utc
FREQUENCIES = ("", "DAILY", "WEEKLY", "MONTHLY", "YEARLY")


def local_zone():
    try:
        target = str(Path("/etc/localtime").resolve())
        return target.split("/zoneinfo/", 1)[1] if "/zoneinfo/" in target else "UTC"
    except OSError:
        return "UTC"


def data_dir():
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "zenova"


def cache_file():
    return Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "zenova/calendar-agenda.json"


def connect(path=None):
    path = Path(path) if path else data_dir() / "calendar.sqlite3"
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    db = sqlite3.connect(path, timeout=15)
    path.chmod(0o600)
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS events (
          id TEXT PRIMARY KEY, title TEXT NOT NULL, start TEXT NOT NULL,
          end TEXT NOT NULL, zone TEXT NOT NULL, rule TEXT NOT NULL DEFAULT '',
          calendar TEXT NOT NULL DEFAULT 'Personal', kind TEXT NOT NULL DEFAULT 'event',
          reminder INTEGER NOT NULL DEFAULT -1, done INTEGER NOT NULL DEFAULT 0,
          notes TEXT NOT NULL DEFAULT '', uid TEXT UNIQUE, all_day INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS delivered (key TEXT PRIMARY KEY, at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS feeds (id TEXT PRIMARY KEY, name TEXT NOT NULL,
          last_attempt TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'Not synced');
        CREATE TABLE IF NOT EXISTS feed_events (feed TEXT NOT NULL, event TEXT NOT NULL,
          PRIMARY KEY(feed,event));
        CREATE TABLE IF NOT EXISTS note_tasks (key TEXT PRIMARY KEY, title TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS calendars (name TEXT PRIMARY KEY, color TEXT NOT NULL DEFAULT 'blue',
          hidden INTEGER NOT NULL DEFAULT 0);
        INSERT OR IGNORE INTO calendars(name) VALUES ('Personal');
        INSERT OR IGNORE INTO calendars(name) SELECT DISTINCT calendar FROM events WHERE kind='event';
    """)
    if "all_day" not in {r[1] for r in db.execute("PRAGMA table_info(events)")}:
        db.execute("ALTER TABLE events ADD COLUMN all_day INTEGER NOT NULL DEFAULT 0")
        db.commit()
    return db


def setting(db, key, default="0"):
    row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row[0] if row else default


def set_setting(db, key, value):
    with db:
        db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, str(value)))


def parse_time(value, zone):
    value = dt.datetime.fromisoformat(value)
    return value.replace(tzinfo=ZoneInfo(zone)) if value.tzinfo is None else value.astimezone(ZoneInfo(zone))


def validate_rule(rule):
    if not rule:
        return
    parts = dict(part.split("=", 1) for part in rule.split(";"))
    if parts.get("FREQ") not in FREQUENCIES[1:] or set(parts) - {"FREQ", "INTERVAL", "COUNT", "UNTIL", "BYDAY", "BYMONTHDAY", "BYMONTH", "WKST"}:
        raise ValueError("Unsupported recurrence rule")
    if int(parts.get("INTERVAL", "1")) < 1 or int(parts.get("COUNT", "1")) < 1:
        raise ValueError("Invalid recurrence interval or count")


def save(db, item):
    item = dict(item)
    item.setdefault("id", str(uuid.uuid4()))
    item.setdefault("uid", item["id"] + "@zenova")
    item.setdefault("calendar", "Personal")
    item.setdefault("kind", "event")
    item.setdefault("reminder", -1)
    item.setdefault("done", 0)
    item.setdefault("notes", "")
    item.setdefault("rule", "")
    item.setdefault("all_day", 0)
    if not item["title"].strip():
        raise ValueError("A title is required")
    start = parse_time(item["start"], item["zone"])
    end = parse_time(item["end"], item["zone"])
    if end <= start:
        raise ValueError("The end must be after the start")
    validate_rule(item["rule"])
    if item["rule"]:
        rrulestr(item["rule"], dtstart=start)
    fields = ("id", "title", "start", "end", "zone", "rule", "calendar", "kind", "reminder", "done", "notes", "uid", "all_day")
    with db:
        if item["kind"] == "event":
            db.execute("INSERT OR IGNORE INTO calendars(name) VALUES (?)", (item["calendar"],))
        db.execute("INSERT OR REPLACE INTO events (" + ",".join(fields) + ") VALUES (" + ",".join("?" for _ in fields) + ")",
                   [item[k] for k in fields])
    return item["id"]


COLORS = ("blue", "green", "peach", "purple", "red")


def add_calendar(db, name, color="blue"):
    name = name.strip()
    if not name or color not in COLORS:
        raise ValueError("Enter a calendar name and select a color.")
    if db.execute("SELECT 1 FROM calendars WHERE name=? COLLATE NOCASE", (name,)).fetchone():
        raise ValueError("A calendar with this name already exists.")
    with db:
        db.execute("INSERT INTO calendars(name,color) VALUES (?,?)", (name, color))


def update_calendar(db, old, name, color):
    name = name.strip()
    if not name or color not in COLORS:
        raise ValueError("Enter a calendar name and select a color.")
    if db.execute("SELECT 1 FROM feeds WHERE name=?", (old,)).fetchone():
        raise ValueError("Manage subscribed calendars in Desktop Integration.")
    if old == "Personal" and name != old:
        raise ValueError("The Personal calendar cannot be renamed.")
    if old != name and db.execute("SELECT 1 FROM calendars WHERE name=? COLLATE NOCASE", (name,)).fetchone():
        raise ValueError("A calendar with this name already exists.")
    with db:
        db.execute("UPDATE calendars SET name=?,color=? WHERE name=?", (name, color, old))
        db.execute("UPDATE events SET calendar=? WHERE calendar=?", (name, old))


def remove_calendar(db, name):
    if name == "Personal" or db.execute("SELECT 1 FROM feeds WHERE name=?", (name,)).fetchone():
        raise ValueError("This calendar cannot be removed here.")
    with db:
        db.execute("UPDATE events SET calendar='Personal' WHERE calendar=?", (name,))
        db.execute("DELETE FROM calendars WHERE name=?", (name,))


def recurrence_rule(frequency, interval, ending, count, until, zone):
    """Build a bounded recurrence rule with an inclusive local end date."""
    if frequency == "None":
        return ""
    if frequency.upper() not in FREQUENCIES[1:]:
        raise ValueError("Select a supported repeat frequency.")
    try:
        interval = int(interval)
        if not 1 <= interval <= 999:
            raise ValueError()
        rule = f"FREQ={frequency.upper()};INTERVAL={interval}"
        if ending == "After":
            count = int(count)
            if not 1 <= count <= 10000:
                raise ValueError()
            rule += f";COUNT={count}"
        elif ending == "On date":
            date = dt.date.fromisoformat(until)
            last = dt.datetime.combine(date, dt.time(23, 59, 59), ZoneInfo(zone)).astimezone(UTC)
            rule += ";UNTIL=" + last.strftime("%Y%m%dT%H%M%SZ")
    except (ValueError, KeyError) as exc:
        raise ValueError("Enter a valid repeat interval, count or end date.") from exc
    return rule


def remove(db, ident):
    with db:
        db.execute("DELETE FROM events WHERE id=?", (ident,))


def occurrences(db, begin, end):
    """Return overlapping occurrences in a bounded interval, including recurring events."""
    results = []
    for row in db.execute("SELECT * FROM events"):
        item = dict(row)
        if item["kind"] == "task":
            continue
        start = parse_time(item["start"], item["zone"])
        finish = parse_time(item["end"], item["zone"])
        duration = finish - start
        if item["rule"]:
            rule = rrulestr(item["rule"], dtstart=start)
            # xafter is bounded to avoid materializing unbounded recurrence sets.
            starts = rule.xafter((begin - duration).astimezone(start.tzinfo), count=10000, inc=True)
        else:
            starts = [start]
        for occurrence in starts:
            if occurrence >= end:
                break
            if occurrence + duration > begin:
                results.append(dict(item, occurrence=occurrence, finish=occurrence + duration))
    return sorted(results, key=lambda x: x["occurrence"])


def agenda_tick(db, now=None, notify=True):
    now = now or dt.datetime.now().astimezone()
    local = now.astimezone(ZoneInfo(local_zone()))
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
    today = occurrences(db, midnight, midnight + dt.timedelta(days=1))
    upcoming = [e for e in today if e["finish"] > local]
    private = setting(db, "desktop_titles") == "1"
    lock = setting(db, "lock_titles") == "1"
    payload = {"date": local.date().isoformat(), "count": len(today),
               "title": upcoming[0]["title"] if upcoming and private else "",
               "lock_title": upcoming[0]["title"] if upcoming and lock else ""}
    target = cache_file()
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=target.parent, delete=False) as stream:
        temp = Path(stream.name)
        json.dump(payload, stream)
    try:
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)
    if not notify or setting(db, "notifications", "1") != "1":
        return
    # Allow a short catch-up after sleep while avoiding old notifications on login.
    max_minutes = db.execute("SELECT MAX(reminder) FROM events WHERE kind='event'").fetchone()[0] or 0
    max_minutes = min(max(max_minutes, 0), 10080)
    for event in occurrences(db, now - dt.timedelta(days=1), now + dt.timedelta(minutes=max_minutes + 1)):
        minutes = event["reminder"]
        if minutes < 0:
            continue
        due = event["occurrence"] - dt.timedelta(minutes=minutes)
        key = event["id"] + "|" + event["occurrence"].isoformat() + "|" + str(minutes)
        if now - dt.timedelta(hours=24) <= due <= now:
            if db.execute("SELECT 1 FROM delivered WHERE key=?", (key,)).fetchone():
                continue
            try:
                result = subprocess.run(["notify-send", "--app-name=Zenova Calendar", "--icon=org.zenova.Calendar",
                                         "--", "Calendar reminder", event["title"]], timeout=10, check=False)
                if result.returncode == 0:
                    with db:
                        db.execute("INSERT OR IGNORE INTO delivered VALUES (?,?)", (key, now.isoformat()))
            except (OSError, subprocess.TimeoutExpired):
                pass
    for row in db.execute("SELECT * FROM events WHERE kind='task' AND done=0 AND reminder>=0"):
        due = parse_time(row["start"], row["zone"])
        key = row["id"] + "|task|" + row["start"]
        if now - dt.timedelta(hours=24) <= due <= now and not db.execute("SELECT 1 FROM delivered WHERE key=?", (key,)).fetchone():
            try:
                result = subprocess.run(["notify-send", "--app-name=Zenova Calendar", "--icon=org.zenova.Calendar",
                                         "--", "Task reminder", row["title"]], timeout=10, check=False)
                if result.returncode == 0:
                    with db:
                        db.execute("INSERT OR IGNORE INTO delivered VALUES (?,?)", (key, now.isoformat()))
            except (OSError, subprocess.TimeoutExpired):
                pass
    with db:
        db.execute("DELETE FROM delivered WHERE at < ?", ((now - dt.timedelta(days=90)).isoformat(),))


def focus_tick(db, now=None):
    """Opt-in Focus calendar blocks temporarily silence notification banners."""
    now = now or dt.datetime.now(UTC)
    enabled = setting(db, "focus_enabled") == "1"
    owned = setting(db, "focus_owned") == "1"
    active = enabled and any(e["calendar"].casefold() == "focus" for e in
                             occurrences(db, now, now + dt.timedelta(seconds=1)))
    schema, key = "org.gnome.desktop.notifications", "show-banners"
    def run(*args):
        return subprocess.run(["gsettings", *args], capture_output=True, text=True, timeout=5, check=False)
    try:
        if active and not owned:
            state = run("get", schema, key)
            if state.returncode == 0 and state.stdout.strip() == "true" and run("set", schema, key, "false").returncode == 0:
                set_setting(db, "focus_owned", "1")
        elif not active and owned:
            state = run("get", schema, key)
            if state.returncode == 0:
                if state.stdout.strip() == "false" and run("set", schema, key, "true").returncode:
                    return
                set_setting(db, "focus_owned", "0")
    except (OSError, subprocess.TimeoutExpired):
        pass


def import_ics(db, path):
    from icalendar import Calendar
    return import_calendar(db, Calendar.from_ical(Path(path).read_bytes()))


def import_calendar(db, calendar, feed=None):
    if calendar.name != "VCALENDAR" or calendar.errors:
        raise ValueError("Invalid calendar data.")
    count, skipped = 0, 0
    for component in calendar.walk("VEVENT"):
        try:
            if any(k in component for k in ("EXDATE", "RDATE", "RECURRENCE-ID")):
                raise ValueError("Recurrence exceptions are unsupported")
            start = component.decoded("DTSTART")
            all_day = not isinstance(start, dt.datetime)
            if all_day:
                start = dt.datetime.combine(start, dt.time())
            if start.tzinfo is None:
                start = start.replace(tzinfo=ZoneInfo(local_zone()))
            zone = getattr(start.tzinfo, "key", None) or ("UTC" if start.utcoffset() == dt.timedelta(0) else local_zone())
            end = component.decoded("DTEND", None)
            if end is None:
                end = start + component.decoded("DURATION", dt.timedelta(days=1) if all_day else dt.timedelta(hours=1))
            if not isinstance(end, dt.datetime):
                end = dt.datetime.combine(end, dt.time(), start.tzinfo)
            if end.tzinfo is None:
                end = end.replace(tzinfo=start.tzinfo)
            rule = component["RRULE"].to_ical().decode() if "RRULE" in component else ""
            uid = str(component.get("UID") or uuid.uuid4())
            if feed:
                if "UID" not in component:
                    raise ValueError("A synced event needs a UID")
                uid = feed["id"] + ":" + uid
            existing = db.execute("SELECT id FROM events WHERE uid=?", (uid,)).fetchone()
            ident = save(db, dict(id=existing[0] if existing else str(uuid.uuid4()), uid=uid,
                          title=str(component.get("SUMMARY", "Untitled event")), start=start.isoformat(),
                          end=end.isoformat(), zone=zone, rule=rule, all_day=int(all_day),
                          calendar=feed["name"] if feed else "Personal",
                          notes=str(component.get("DESCRIPTION", ""))))
            if feed:
                with db:
                    db.execute("INSERT OR IGNORE INTO feed_events VALUES (?,?)", (feed["id"], ident))
            count += 1
        except (ValueError, KeyError, TypeError, OverflowError):
            skipped += 1
    return count, skipped


def export_ics(db, path):
    from icalendar import Calendar, Event
    calendar = Calendar()
    calendar.add("prodid", "-//Zenova//Calendar//EN")
    calendar.add("version", "2.0")
    for row in db.execute("SELECT * FROM events WHERE kind='event'"):
        event = Event()
        event.add("uid", row["uid"])
        event.add("summary", row["title"])
        start = parse_time(row["start"], row["zone"])
        end = parse_time(row["end"], row["zone"])
        event.add("dtstart", start.date() if row["all_day"] else start)
        event.add("dtend", end.date() if row["all_day"] else end)
        event.add("dtstamp", dt.datetime.now(UTC))
        if row["notes"]:
            event.add("description", row["notes"])
        if row["rule"]:
            from icalendar import vRecur
            event.add("rrule", vRecur.from_ical(row["rule"]))
        calendar.add_component(event)
    Path(path).write_bytes(calendar.to_ical())
