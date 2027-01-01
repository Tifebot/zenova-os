#!/usr/bin/python3
from calendar_core import connect, agenda_tick, focus_tick

if __name__ == "__main__":
    with connect() as db:
        agenda_tick(db)
        focus_tick(db)
