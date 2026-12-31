# Zenova design reference (from Tife, 31 Dec 2026)

Match these screens. Build order:
1. file_explorer (apps/zenova-files)  2. systemsettings  3. homescreen (dock, menu bar, widgets, desktop icons)
4. lockscreen  5. appstore (Zenova-store repo)  6. zenova_notes  7. zenova_photos  8. zenova_music
9. zenova_connect  10. brower  11. zenova_code

## Shared look
- Window: 16px radius, soft shadow, red/amber/green buttons top left.
- Sidebar #ededf0, content white, 1px dividers #d8d8dc. Selected row: #e5e5ea, 6px radius.
- Accent #0064d2 (selected Settings row #005cb8). Text #1d1d1f, secondary #6e6e73.
- Sidebar text 13px, section labels 12px grey. Dense, no decoration.
- Menu bar: white translucent, 31px: logo, bold app name, menus; status, search, control icon, date on the right.

## Rules
- The mockups contain sample data (names, weather, trackers, iCloud, Touch ID, "2.4", banks).
  Show only real data from the machine. Do not fake a feature that does not exist.
- Browser and Code should be built on existing engines (e.g. WebKitGTK, GtkSourceView), not from nothing.
- Use Zenova's own name and artwork.
