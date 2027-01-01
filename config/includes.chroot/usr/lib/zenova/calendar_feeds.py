"""Read-only HTTPS iCalendar subscriptions using the desktop secret service."""
import datetime as dt
import subprocess
import urllib.parse
import urllib.request
import uuid
from icalendar import Calendar
import calendar_core as core


def secret(action, ident, value=None):
    args = ["secret-tool", action]
    if action == "store":
        args.append("--label=Zenova Calendar subscription")
    args.extend(["application", "zenova-calendar", "feed", ident])
    result = subprocess.run(args, input=value, text=True, capture_output=True, timeout=30)
    if result.returncode:
        raise RuntimeError("The desktop secret service is unavailable or locked.")
    return result.stdout.strip()


def validate_url(url):
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        raise ValueError("Enter an HTTPS calendar subscription URL without embedded credentials.")
    return url


class HTTPSRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        validate_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def add(db, name, url):
    name = name.strip()
    if not name:
        raise ValueError("A calendar name is required.")
    validate_url(url)
    if db.execute("SELECT 1 FROM calendars WHERE name=? COLLATE NOCASE", (name,)).fetchone():
        raise ValueError("A calendar with this name already exists.")
    ident = str(uuid.uuid4())
    secret("store", ident, url + "\n")
    with db:
        db.execute("INSERT INTO feeds(id,name) VALUES (?,?)", (ident, name))
        db.execute("INSERT INTO calendars(name) VALUES (?)", (name,))
    return ident


def sync(db, ident):
    feed = db.execute("SELECT * FROM feeds WHERE id=?", (ident,)).fetchone()
    if not feed:
        raise ValueError("Subscription not found.")
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    try:
        url = validate_url(secret("lookup", ident))
        request = urllib.request.Request(url, headers={"User-Agent": "Zenova Calendar"})
        opener = urllib.request.build_opener(HTTPSRedirect())
        with opener.open(request, timeout=20) as response:
            content = response.read(10 * 1024 * 1024 + 1)
        if len(content) > 10 * 1024 * 1024:
            raise ValueError("Calendar exceeds the 10 MiB limit.")
        calendar = Calendar.from_ical(content)
        previous = {r[0] for r in db.execute("SELECT event FROM feed_events WHERE feed=?", (ident,))}
        count, skipped = core.import_calendar(db, calendar, feed)
        if not skipped:
            current_uids = {ident + ":" + str(c["UID"]) for c in calendar.walk("VEVENT") if "UID" in c}
            with db:
                for event in previous:
                    row = db.execute("SELECT uid FROM events WHERE id=?", (event,)).fetchone()
                    if row and row[0] not in current_uids:
                        db.execute("DELETE FROM events WHERE id=?", (event,))
                        db.execute("DELETE FROM feed_events WHERE feed=? AND event=?", (ident, event))
        status = f"Synced {count} events" + (f"; {skipped} skipped" if skipped else "")
    except Exception:
        # URLs can contain private tokens. Never persist network exception messages.
        status = "Sync failed. Check the URL, network and desktop keyring."
        with db:
            db.execute("UPDATE feeds SET last_attempt=?,status=? WHERE id=?", (now, status, ident))
        raise RuntimeError(status) from None
    with db:
        db.execute("UPDATE feeds SET last_attempt=?,status=? WHERE id=?", (now, status, ident))
    return status


def remove(db, ident):
    secret("clear", ident)
    with db:
        db.execute("DELETE FROM events WHERE id IN (SELECT event FROM feed_events WHERE feed=?)", (ident,))
        db.execute("DELETE FROM feed_events WHERE feed=?", (ident,))
        feed = db.execute("SELECT name FROM feeds WHERE id=?", (ident,)).fetchone()
        db.execute("DELETE FROM feeds WHERE id=?", (ident,))
        if feed:
            db.execute("DELETE FROM calendars WHERE name=? AND NOT EXISTS (SELECT 1 FROM events WHERE calendar=?)",
                       (feed["name"], feed["name"]))


def scheduled():
    with core.connect() as db:
        now = dt.datetime.now(dt.timezone.utc)
        for feed in list(db.execute("SELECT id,last_attempt FROM feeds")):
            if feed["last_attempt"] and now - dt.datetime.fromisoformat(feed["last_attempt"]) < dt.timedelta(minutes=15):
                continue
            try:
                sync(db, feed["id"])
            except RuntimeError:
                pass


if __name__ == "__main__":
    scheduled()
