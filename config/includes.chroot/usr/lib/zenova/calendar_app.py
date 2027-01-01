#!/usr/bin/python3
"""Zenova Calendar desktop application."""
import datetime as dt
import hashlib
import sys
from zoneinfo import ZoneInfo
import calendar_core as core
from product_ui import (Product, Gtk, Gio, box, card, label, button, choice, entry, form,
                        choose_file, background, enable_timer)


class Calendar(Product):
    def __init__(self):
        super().__init__("Calendar", "calendar-logo.png", ["Week & Day", "Reminders", "Desktop Integration"])
        self.db = core.connect()
        self.date = dt.date.today()
        self.view = "Week"
        self.query = ""
        self.hidden_calendars = set()
        self.set_flags(Gio.ApplicationFlags.HANDLES_OPEN)

    def do_open(self, files, _count, _hint):
        self.activate()
        for file in files:
            path = file.get_path()
            if path:
                self.confirm("Import calendar?", path, lambda p=path: self.import_file(p))

    @staticmethod
    def color(name):
        return ["blue", "green", "peach"][int(hashlib.sha256(name.encode()).hexdigest()[:8], 16) % 3]

    def sidebar_extra(self):
        self.side_detail.append(Gtk.Separator())
        self.side_detail.append(label("CALENDARS", "kicker"))
        names = [r[0] for r in self.db.execute("SELECT DISTINCT calendar FROM events WHERE kind='event' ORDER BY calendar")]
        if not names:
            self.side_detail.append(label("No calendars yet", "muted"))
        for name in names:
            check = Gtk.CheckButton(label="●  " + name, active=name not in self.hidden_calendars)
            def toggle(w, n=name):
                if w.get_active():
                    self.hidden_calendars.discard(n)
                else:
                    self.hidden_calendars.add(n)
                self.show_page(self.page_name)
            check.connect("toggled", toggle)
            self.side_detail.append(check)
        now = dt.datetime.now(dt.timezone.utc)
        upcoming = [e for e in core.occurrences(self.db, now, now + dt.timedelta(days=7))
                    if e["finish"] > now and e["calendar"] not in self.hidden_calendars]
        if upcoming:
            panel = card()
            panel.append(label("NEXT EVENT", "kicker"))
            panel.append(label(upcoming[0]["title"], "muted"))
            panel.append(label(upcoming[0]["occurrence"].astimezone().strftime("%a %H:%M"), "muted"))
            self.side_detail.append(panel)

    def refresh(self):
        core.agenda_tick(self.db, notify=False)
        self.show_page(self.page_name)

    def render(self, name):
        if name == "Week & Day":
            self.agenda()
        elif name == "Reminders":
            self.reminders()
        else:
            self.integration()

    def agenda(self):
        self.heading(self.date.strftime("%B %Y"), "Your local events and calendars", [("New event", self.event_form)])
        controls = box(False)
        controls.append(button("‹", lambda: self.move(-1)))
        controls.append(button("Today", self.today))
        controls.append(button("›", lambda: self.move(1)))
        controls.append(label(self.date.strftime("%B %Y"), "subheading"))
        view = choice(["Day", "Week", "Month"], self.view)
        view.connect("changed", lambda w: self.change_view(w.get_active_text()))
        controls.append(view)
        self.body.append(controls)
        search = Gtk.SearchEntry(placeholder_text="Search events")
        search.set_text(self.query)
        search.connect("activate", lambda w: self.search(w.get_text()))
        self.body.append(search)
        zone = ZoneInfo(core.local_zone())
        if self.view == "Day":
            begin, days = self.date, 1
        elif self.view == "Week":
            begin, days = self.date - dt.timedelta(days=self.date.weekday()), 7
        else:
            first = self.date.replace(day=1)
            begin, days = first - dt.timedelta(days=first.weekday()), 42
        start = dt.datetime.combine(begin, dt.time(), zone)
        events = [e for e in core.occurrences(self.db, start, start + dt.timedelta(days=days))
                  if e["calendar"] not in self.hidden_calendars]
        if self.query:
            # Search all stored events, including recurring series outside the displayed week.
            panel = card()
            panel.append(label("Search results", "subheading"))
            for row in self.db.execute("SELECT * FROM events WHERE kind='event' ORDER BY start"):
                if self.query.casefold() in (row["title"] + " " + row["notes"] + " " + row["calendar"]).casefold():
                    panel.append(button(row["title"] + " · " + row["start"][:10], lambda r=dict(row): self.event_form(r)))
            panel.append(button("Clear search", lambda: self.search("")))
            self.body.append(panel)
            return
        grid = Gtk.Grid(column_spacing=8, row_spacing=8, column_homogeneous=True)
        columns = 7 if self.view != "Day" else 1
        for i in range(days):
            day = begin + dt.timedelta(days=i)
            tile = box(spacing=6)
            tile.add_css_class("daycell")
            if day == dt.date.today():
                tile.add_css_class("today")
            tile.set_size_request(-1, 270 if self.view != "Month" else 90)
            tile.set_valign(Gtk.Align.FILL)
            tile.append(label(day.strftime("%a %-d").upper(), "kicker"))
            day_start = dt.datetime.combine(day, dt.time(), zone)
            day_end = day_start + dt.timedelta(days=1)
            for event in events:
                if event["occurrence"] < day_end and event["finish"] > day_start:
                    local = event["occurrence"].astimezone(zone)
                    b = button(("All day" if event["all_day"] else local.strftime("%H:%M")) + "\n" + event["title"],
                               lambda r=event: self.event_form(r))
                    b.add_css_class("event")
                    b.add_css_class(self.color(event["calendar"]))
                    tile.append(b)
            tile.append(button("+", lambda d=day: self.event_form(day=d)))
            grid.attach(tile, i % columns, i // columns, 1, 1)
        self.body.append(grid)
        row = box(False)
        row.append(button("Import .ics", lambda: choose_file(self.window, "Import calendar", "open", self.import_file)))
        row.append(button("Export .ics", lambda: choose_file(self.window, "Export calendar", "save", self.export_file, "Zenova.ics")))
        self.body.append(row)

    def move(self, direction):
        if self.view == "Month":
            index = self.date.year * 12 + self.date.month - 1 + direction
            self.date = dt.date(index // 12, index % 12 + 1, 1)
        else:
            self.date += dt.timedelta(days=direction * (7 if self.view == "Week" else 1))
        self.show_page(self.page_name)

    def today(self):
        self.date = dt.date.today()
        self.show_page(self.page_name)

    def change_view(self, view):
        self.view = view
        self.show_page(self.page_name)

    def search(self, query):
        self.query = query.strip()
        self.show_page(self.page_name)

    def event_form(self, item=None, day=None):
        item = item or {}
        if item and self.db.execute("SELECT 1 FROM feed_events WHERE event=?", (item["id"],)).fetchone():
            self.message("Read-only subscribed event · " + item["title"] + "\n" + item["start"] + "\n" + item["notes"])
            return
        zone = item.get("zone", core.local_zone())
        start = core.parse_time(item["start"], zone) if item else dt.datetime.combine(day or self.date, dt.time(9), ZoneInfo(zone))
        end = core.parse_time(item["end"], zone) if item else start + dt.timedelta(hours=1)
        title = entry(item.get("title", ""), "Event title")
        date = entry(start.date().isoformat(), "YYYY-MM-DD")
        time = entry(start.strftime("%H:%M"), "HH:MM")
        enddate = entry(end.date().isoformat(), "YYYY-MM-DD")
        endtime = entry(end.strftime("%H:%M"), "HH:MM")
        tz = entry(zone, "IANA timezone")
        all_day = Gtk.CheckButton(label="All day", active=bool(item.get("all_day", 0)))
        calendar = entry(item.get("calendar", "Personal"))
        notes = entry(item.get("notes", ""))
        rules = ["None", "Daily", "Weekly", "Monthly", "Yearly"]
        original_rule = item.get("rule", "")
        freq = next((r for r in rules if "FREQ=" + r.upper() in original_rule), "None")
        repeat = choice(rules, freq)
        reminders = ["None", "At start", "5 minutes", "15 minutes", "30 minutes", "1 hour", "1 day"]
        values = [-1, 0, 5, 15, 30, 60, 1440]
        reminder = choice(reminders, reminders[values.index(item.get("reminder", -1))] if item.get("reminder", -1) in values else "None")
        fields = [("Title", title), ("Start date", date), ("Start time", time), ("End date (exclusive for all-day events)", enddate),
                  ("End time", endtime), ("", all_day), ("Timezone", tz), ("Calendar", calendar), ("Repeat", repeat),
                  ("Reminder", reminder), ("Notes", notes)]
        def save():
            try:
                z = ZoneInfo(tz.get_text().strip())
                a = dt.datetime.fromisoformat(date.get_text() + "T" + time.get_text()).replace(tzinfo=z)
                b = dt.datetime.fromisoformat(enddate.get_text() + "T" + endtime.get_text()).replace(tzinfo=z)
                if all_day.get_active():
                    a = a.replace(hour=0, minute=0)
                    b = b.replace(hour=0, minute=0)
            except (ValueError, KeyError) as exc:
                raise ValueError("Enter valid dates, times and an IANA timezone.") from exc
            new_rule = repeat.get_active_text()
            rule = original_rule if new_rule == freq else ("" if new_rule == "None" else "FREQ=" + new_rule.upper())
            data = dict(title=title.get_text().strip(), start=a.isoformat(), end=b.isoformat(),
                        zone=tz.get_text().strip(), calendar=calendar.get_text().strip() or "Personal",
                        rule=rule, reminder=values[reminder.get_active()], notes=notes.get_text(),
                        all_day=int(all_day.get_active()))
            if item:
                data.update(id=item["id"], uid=item["uid"])
            core.save(self.db, data)
            self.date = a.date()
            self.refresh()
        dialog = form(self.window, "Edit event" if item else "New event", fields, save)
        if item:
            dialog.add_button("Delete", Gtk.ResponseType.REJECT)
            def delete_response(d, response):
                if response == Gtk.ResponseType.REJECT:
                    self.confirm("Delete event?", "This deletes the entire recurring series if it repeats.",
                                 lambda: (core.remove(self.db, item["id"]), self.refresh()))
            # The form closes on any response. Confirmation remains independent.
            dialog.connect("response", delete_response)

    def import_file(self, path):
        try:
            count, skipped = core.import_ics(self.db, path)
            self.refresh()
            self.message(f"Imported {count} events. Skipped {skipped} unsupported or invalid events.")
        except Exception as exc:
            self.message(str(exc))

    def export_file(self, path):
        try:
            core.export_ics(self.db, path)
            self.message("Calendar exported.")
        except Exception as exc:
            self.message(str(exc))

    def do_activate(self):
        super().do_activate()
        if getattr(self, "_timer_checked", False):
            return
        self._timer_checked = True
        def ready(_, error):
            if error:
                self.message("Background reminders could not be enabled. " + error)
        background(lambda: enable_timer("zenova-calendar-tick.timer"), ready)
        core.agenda_tick(self.db, notify=False)

    def reminders(self):
        self.heading("Reminders", "Tasks and reminders stored on this device", [("New reminder", self.task_form)])
        rows = list(self.db.execute("SELECT * FROM events WHERE kind='task' ORDER BY done, start"))
        if not rows:
            self.body.append(label("No reminders yet.", "muted"))
        for row in rows:
            item = dict(row)
            panel = card()
            line = box(False)
            check = Gtk.CheckButton(label=item["title"], active=bool(item["done"]))
            def toggle(w, ident=item["id"]):
                with self.db:
                    self.db.execute("UPDATE events SET done=? WHERE id=?", (int(w.get_active()), ident))
            check.connect("toggled", toggle)
            line.append(check)
            line.append(button("Edit", lambda r=item: self.task_form(r)))
            panel.append(line)
            panel.append(label(item["start"][:16].replace("T", " ") + " · " + item["zone"], "muted"))
            self.body.append(panel)
        self.body.append(button("Import open checklists from Notes", self.import_notes))

    def task_form(self, item=None):
        item = item or {}
        title = entry(item.get("title", ""), "Reminder title")
        start = core.parse_time(item["start"], item["zone"]) if item else dt.datetime.now().astimezone().replace(second=0, microsecond=0)
        date = entry(start.date().isoformat())
        time = entry(start.strftime("%H:%M"))
        notify = Gtk.CheckButton(label="Notify at due time", active=item.get("reminder", 0) == 0)
        def save():
            zone = item.get("zone", core.local_zone())
            try:
                due = dt.datetime.fromisoformat(date.get_text() + "T" + time.get_text()).replace(tzinfo=ZoneInfo(zone))
            except ValueError:
                raise ValueError("Use YYYY-MM-DD and HH:MM.")
            data = dict(title=title.get_text().strip(), start=due.isoformat(),
                        end=(due + dt.timedelta(minutes=1)).isoformat(), zone=zone, kind="task",
                        reminder=0 if notify.get_active() else -1, done=item.get("done", 0))
            if item:
                data.update(id=item["id"], uid=item["uid"])
            core.save(self.db, data)
            self.refresh()
        dialog = form(self.window, "Reminder", [("Title", title), ("Due date", date), ("Due time", time), ("", notify)], save)
        if item:
            dialog.add_button("Delete", Gtk.ResponseType.REJECT)
            dialog.connect("response", lambda d, r: self.confirm("Delete reminder?", item["title"],
                           lambda: (core.remove(self.db, item["id"]), self.refresh())) if r == Gtk.ResponseType.REJECT else None)

    def import_notes(self):
        count = 0
        folder = core.data_dir() / "notes"
        for path in folder.glob("*.znode"):
            try:
                raw = path.read_text(encoding="utf-8").split("\n", 3)
                for index, line in enumerate(raw[3].splitlines() if len(raw) == 4 else []):
                    if not line.startswith("[ ] "):
                        continue
                    # A content-based key avoids duplicating an unchanged checklist item.
                    key = "note:" + path.stem + ":" + line[4:].strip()
                    if self.db.execute("SELECT 1 FROM note_tasks WHERE key=?", (key,)).fetchone():
                        continue
                    now = dt.datetime.now(ZoneInfo(core.local_zone())).replace(second=0, microsecond=0)
                    ident = core.save(self.db, dict(title=line[4:].strip(), start=now.isoformat(),
                        end=(now + dt.timedelta(minutes=1)).isoformat(), zone=core.local_zone(),
                        kind="task", reminder=-1))
                    with self.db:
                        self.db.execute("INSERT INTO note_tasks(key,title,done) VALUES (?,?,0)", (key, ident))
                    count += 1
            except (OSError, UnicodeError, ValueError):
                continue
        self.refresh()
        self.message(f"Imported {count} checklist items. Changes in Notes and Calendar are independent.")

    def integration(self):
        self.heading("Desktop Integration", "Control what appears outside Calendar")
        panel = card()
        for key, title, default in [
            ("notifications", "Send reminder notifications", "1"),
            ("desktop_titles", "Show next event title on the desktop and menu bar", "0"),
            ("lock_titles", "Show next event title on the lock screen", "0"),
            ("focus_enabled", "Enable Do Not Disturb during events in the Focus calendar", "0")]:
            check = Gtk.CheckButton(label=title, active=core.setting(self.db, key, default) == "1")
            def toggle(w, k=key):
                core.set_setting(self.db, k, int(w.get_active()))
                core.agenda_tick(self.db, notify=False)
                if k == "focus_enabled":
                    def work():
                        with core.connect() as db:
                            core.focus_tick(db)
                    background(work, lambda _, error: self.message(error) if error else None)
            check.connect("toggled", toggle)
            panel.append(check)
        panel.append(label("Event titles stay hidden on the desktop and lock screen unless enabled. Reminders run while you are signed in. Use the calendar name Focus for scheduled work blocks.", "muted"))
        panel.append(button("Enable background reminders", lambda: background(
            lambda: enable_timer("zenova-calendar-tick.timer"),
            lambda _, err: self.message(err or "Background reminders are enabled."))))
        self.body.append(panel)
        feeds = card()
        feeds.append(label("Calendar subscriptions", "subheading"))
        feeds.append(label("Subscribe to a private HTTPS iCalendar link, including Google Calendar’s secret iCal address. Subscriptions are read-only and use the desktop keyring.", "muted"))
        for feed in self.db.execute("SELECT * FROM feeds ORDER BY name"):
            row = box(False)
            row.append(label(feed["name"] + " · " + feed["status"], "muted"))
            row.append(button("Sync", lambda i=feed["id"]: self.sync_feed(i)))
            row.append(button("Disconnect", lambda i=feed["id"]: self.confirm(
                "Disconnect subscription?", "Its imported events will be removed from this device.",
                lambda: self.remove_feed(i))))
            feeds.append(row)
        feeds.append(button("Add subscription", self.add_feed))
        self.body.append(feeds)

    def add_feed(self):
        name = entry("", "Calendar name")
        url = Gtk.PasswordEntry(show_peek_icon=True)
        def submit():
            import calendar_feeds
            calendar_feeds.validate_url(url.get_text().strip())
            title, link = name.get_text(), url.get_text().strip()
            if not title.strip():
                raise ValueError("Enter a calendar name.")
            def work():
                with core.connect() as db:
                    ident = calendar_feeds.add(db, title, link)
                    enable_timer("zenova-calendar-sync.timer")
                    return calendar_feeds.sync(db, ident)
            background(work, self.feed_done)
        form(self.window, "Add calendar subscription", [("Name", name), ("Private HTTPS iCalendar URL", url)], submit)

    def feed_done(self, value, error):
        self.refresh()
        self.message(error or value or "Subscription updated.")

    def sync_feed(self, ident):
        def work():
            import calendar_feeds
            with core.connect() as db:
                return calendar_feeds.sync(db, ident)
        background(work, self.feed_done)

    def remove_feed(self, ident):
        def work():
            import calendar_feeds
            with core.connect() as db:
                calendar_feeds.remove(db, ident)
            return "Subscription disconnected."
        background(work, self.feed_done)


if __name__ == "__main__":
    sys.exit(Calendar().run(sys.argv))
