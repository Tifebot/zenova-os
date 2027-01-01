"""Native Zenova Settings pages. Controls act through gsettings, nmcli, bluetoothctl and wpctl."""
import os

from gi.repository import Gio, GLib, Gtk

from update_core import friendly_error

SCHEMA = "org.gnome."


def run(args, done=None, text=None):
    """Run without freezing the window; done(ok, output)."""
    try:
        flags = Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_MERGE
        if text is not None:
            flags |= Gio.SubprocessFlags.STDIN_PIPE
        process = Gio.Subprocess.new(args, flags)
    except GLib.Error as error:
        if done:
            done(False, error.message)
        return

    def finished(proc, result):
        try:
            _, out, _ = proc.communicate_utf8_finish(result)
            ok = proc.get_successful()
        except GLib.Error as error:
            ok, out = False, error.message
        if done:
            done(ok, out or "")

    process.communicate_utf8_async(text, None, finished)


def settings(schema):
    source = Gio.SettingsSchemaSource.get_default()
    return Gio.Settings.new(SCHEMA + schema) if source.lookup(SCHEMA + schema, True) else None


def row(box, label, control):
    line = Gtk.Box(spacing=12)
    line.add_css_class("panel")
    name = Gtk.Label(label=label, xalign=0, hexpand=True, wrap=True)
    control.set_valign(Gtk.Align.CENTER)
    line.append(name)
    line.append(control)
    box.append(line)


def switch(box, label, schema, key, invert=False):
    store = settings(schema)
    if store and store.props.settings_schema.has_key(key):
        control = Gtk.Switch(active=store.get_boolean(key) != invert)
        control.connect("notify::active", lambda w, _p: store.set_boolean(key, w.get_active() != invert))
        row(box, label, control)


def scale(box, label, low, high, step, value, changed):
    control = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, low, high, step)
    control.set_value(value)
    control.set_size_request(220, -1)
    control.connect("value-changed", lambda w: changed(w.get_value()))
    row(box, label, control)


def number(box, label, schema, key, low, high, step):
    store = settings(schema)
    if not store or not store.props.settings_schema.has_key(key):
        return
    kind = store.get_value(key).get_type_string()
    value = store.get_value(key).unpack()
    write = {"d": store.set_double, "u": lambda k, v: store.set_uint(k, int(v)),
             "i": lambda k, v: store.set_int(k, int(v))}[kind]
    scale(box, label, low, high, step, value, lambda v: write(key, v))


def button(label, action):
    control = Gtk.Button(label=label, halign=Gtk.Align.END)
    control.connect("clicked", lambda _b: action())
    return control


def clear(box):
    while child := box.get_first_child():
        box.remove(child)


def wifi(app, box):
    status = Gtk.Label(xalign=0, wrap=True)
    networks = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    networks.add_css_class("zs-group")
    power = Gtk.Switch()
    run(["nmcli", "radio", "wifi"], lambda ok, out: power.set_active(out.strip() == "enabled"))
    power.connect("state-set", lambda _w, on: run(["nmcli", "radio", "wifi", "on" if on else "off"],
                                                   lambda *_: scan()))

    def connect(ssid, password=None):
        status.set_text(f"Connecting to {ssid}…")
        args = ["nmcli", "--wait", "25"] + (["--ask"] if password else []) + ["dev", "wifi", "connect", ssid]

        def done(ok, out):
            status.set_text(f"Connected to {ssid}." if ok else friendly_error(out))
            scan()
        # The password goes over stdin so it never appears in the process list.
        run(args, done, f"{password}\n" if password else None)

    def ask(ssid):
        entry = Gtk.PasswordEntry(show_peek_icon=True, placeholder_text=f"Password for {ssid}")
        window = Gtk.Window(title=ssid, modal=True, transient_for=app.window, child=entry)
        entry.connect("activate", lambda e: (connect(ssid, e.get_text()), window.close()))
        window.present()

    def show(ok, out):
        clear(networks)
        if not ok:
            status.set_text(friendly_error(out))
            return
        seen = set()
        for line in out.splitlines():
            parts = line.replace("\\:", "\0").split(":")
            if len(parts) < 4 or not parts[1] or parts[1] in seen:
                continue
            used, ssid, strength, security = (p.replace("\0", ":") for p in parts[:4])
            seen.add(ssid)
            if used == "*":
                control = Gtk.Label(label="Connected")
            else:
                def join(ssid=ssid, secure=bool(security)):
                    # A saved network connects with its stored password.
                    run(["nmcli", "--wait", "25", "con", "up", "id", ssid],
                        lambda ok, _o: scan() if ok else ask(ssid) if secure else connect(ssid))
                control = button("Connect", join)
            row(networks, f"{ssid}   {strength}%{'  🔒' if security else ''}", control)

    def scan():
        run(["nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "dev", "wifi", "list"], show)

    row(box, "Wi-Fi", power)
    box.append(button("Refresh networks", scan))
    box.append(status)
    box.append(networks)
    scan()


def bluetooth(app, box):
    status = Gtk.Label(xalign=0, wrap=True)
    devices = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    devices.add_css_class("zs-group")
    power = Gtk.Switch()
    run(["bluetoothctl", "show"], lambda ok, out: power.set_active("Powered: yes" in out))
    power.connect("state-set", lambda _w, on: run(["bluetoothctl", "power", "on" if on else "off"]))

    def join(mac):
        status.set_text("Connecting…")

        def connected(ok, out):
            status.set_text("Connected." if ok else friendly_error(out))
        run(["bluetoothctl", "--agent", "NoInputNoOutput", "pair", mac], lambda *_:
            run(["bluetoothctl", "trust", mac], lambda *_: run(["bluetoothctl", "connect", mac], connected)))

    def show(ok, out):
        clear(devices)
        for line in out.splitlines():
            parts = line.split(" ", 2)
            if len(parts) == 3 and parts[0] == "Device":
                row(devices, parts[2], button("Connect", lambda mac=parts[1]: join(mac)))

    def scan():
        status.set_text("Searching for 10 seconds…")
        run(["bluetoothctl", "--timeout", "10", "scan", "on"], lambda *_: (
            status.set_text(""), run(["bluetoothctl", "devices"], show)))

    row(box, "Bluetooth", power)
    box.append(button("Search for devices", scan))
    box.append(status)
    box.append(devices)
    run(["bluetoothctl", "devices"], show)


def sound(app, box):
    for label, target in (("Output volume", "@DEFAULT_AUDIO_SINK@"), ("Input volume", "@DEFAULT_AUDIO_SOURCE@")):
        holder = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        holder.add_css_class("zs-group")
        holder.add_css_class("zs-group")
        box.append(holder)

        def show(ok, out, holder=holder, label=label, target=target):
            parts = out.split()
            if not ok or len(parts) < 2:
                holder.append(Gtk.Label(label=f"{label}: no device found", xalign=0))
                return
            scale(holder, label, 0, 100, 1, float(parts[1]) * 100,
                  lambda v: run(["wpctl", "set-volume", target, f"{v / 100:.2f}"]))
            mute = Gtk.Switch(active="MUTED" in out)
            mute.connect("state-set", lambda _w, on: run(["wpctl", "set-mute", target, "1" if on else "0"]))
            row(holder, "Mute", mute)

        run(["wpctl", "get-volume", target], show)
    switch(box, "Alert sounds", "desktop.sound", "event-sounds")


def displays(app, box):
    bus = ["gdbus", "call", "--session", "-d", "org.gnome.SettingsDaemon.Power",
           "-o", "/org/gnome/SettingsDaemon/Power", "-m"]
    holder = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    box.append(holder)

    def show(ok, out):
        digits = "".join(c for c in out if c.isdigit())
        if ok and digits:
            scale(holder, "Brightness", 1, 100, 1, int(digits), lambda v: run(
                bus + ["org.freedesktop.DBus.Properties.Set", "org.gnome.SettingsDaemon.Power.Screen",
                       "Brightness", f"<int32 {int(v)}>"]))

    run(bus + ["org.freedesktop.DBus.Properties.Get", "org.gnome.SettingsDaemon.Power.Screen", "Brightness"], show)
    switch(box, "Night Light", "settings-daemon.plugins.color", "night-light-enabled")
    number(box, "Text size", "desktop.interface", "text-scaling-factor", 0.8, 1.6, 0.05)


def battery(app, box):
    status = Gtk.Label(xalign=0, wrap=True, max_width_chars=50)
    box.append(status)
    run(["sh", "-c", "upower -i $(upower -e | grep -m1 BAT) | grep -E 'state|percentage|time to'"],
        lambda ok, out: status.set_text(out.strip() or "No battery information."))
    line = Gtk.Box(spacing=8)
    for label, mode in (("Power saver", "power-saver"), ("Balanced", "balanced"), ("Performance", "performance")):
        line.append(button(label, lambda mode=mode: run(["powerprofilesctl", "set", mode])))
    box.append(line)
    switch(box, "Show battery percentage", "desktop.interface", "show-battery-percentage")


def wallpaper(app, box):
    store = settings("desktop.background")

    def use(uri):
        for schema in (store, settings("desktop.screensaver")):
            if schema:
                schema.set_string("picture-uri", uri)
        store.set_string("picture-uri-dark", uri)

    def choose():
        def chosen(dialog, result):
            try:
                use(dialog.open_finish(result).get_uri())
            except GLib.Error:
                pass
        Gtk.FileDialog(title="Choose a wallpaper").open(app.window, None, chosen)

    for name in ("zenova", "zenova-dawn", "zenova-day", "zenova-dusk", "zenova-night"):
        row(box, name.replace("-", " ").title(), button(
            "Use", lambda name=name: use(f"file:///usr/share/backgrounds/{name}.svg")))
    box.append(button("Choose your own picture…", choose))


def report(status):
    return lambda ok, out: status.set_text("Done." if ok else friendly_error(out))


def lines(box):
    status = Gtk.Label(xalign=0, wrap=True, selectable=True)
    listing = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    listing.add_css_class("zs-group")
    box.append(status)
    box.append(listing)
    return status, listing


def network(app, box):
    """Wired and VPN connections."""
    status, listing = lines(box)

    def show(ok, out):
        clear(listing)
        for line in out.splitlines():
            name, _, rest = line.replace("\\:", "\0").partition(":")
            kind, _, device = rest.partition(":")
            name = name.replace("\0", ":")
            if kind in ("loopback", "bridge", "802-11-wireless"):
                continue
            control = Gtk.Switch(active=bool(device))
            control.connect("state-set", lambda _w, on, name=name: run(
                ["nmcli", "con", "up" if on else "down", "id", name], report(status)))
            label = "VPN" if kind in ("vpn", "wireguard") else "Wired" if "ethernet" in kind else kind
            row(listing, f"{name}  ({label})", control)

    def load(*_):
        run(["nmcli", "-t", "-f", "NAME,TYPE,DEVICE", "con", "show"], show)

    def add_vpn():
        def chosen(dialog, result):
            try:
                path = dialog.open_finish(result).get_path()
            except GLib.Error:
                return
            kind = "wireguard" if path.endswith(".conf") else "openvpn"
            run(["nmcli", "con", "import", "type", kind, "file", path], lambda ok, out: (
                report(status)(ok, out), load()))
        Gtk.FileDialog(title="Choose a .ovpn or WireGuard .conf file").open(app.window, None, chosen)

    box.append(button("Import VPN file…", add_vpn))
    load()


def users(app, box):
    status = Gtk.Label(xalign=0, wrap=True)
    fields = [Gtk.PasswordEntry(show_peek_icon=True, placeholder_text=text)
              for text in ("Current password", "New password", "New password again")]
    for field in fields:
        box.append(field)

    def change():
        old, new, again = (f.get_text() for f in fields)
        if not old or not new or new != again:
            status.set_text("Fill in all three; the new passwords must match.")
            return
        # Sent over stdin, never on the command line.
        run(["passwd"], report(status), f"{old}\n{new}\n{again}\n")
        for field in fields:
            field.set_text("")

    def picture():
        def chosen(dialog, result):
            try:
                path = dialog.open_finish(result).get_path()
            except GLib.Error:
                return
            user = f"/org/freedesktop/Accounts/User{os.getuid()}"
            run(["gdbus", "call", "--system", "-d", "org.freedesktop.Accounts", "-o", user,
                 "-m", "org.freedesktop.Accounts.User.SetIconFile", path], report(status))
        Gtk.FileDialog(title="Choose your picture").open(app.window, None, chosen)

    box.append(button("Change password", change))
    box.append(button("Change profile picture…", picture))
    box.append(status)


def printers(app, box):
    status, listing = lines(box)

    def show(ok, out):
        clear(listing)
        if not ok and "No such file" in out:
            status.set_text("Printing is not installed. In Terminal run: sudo apt install cups cups-client")
            return
        names = out.split() if ok else []
        if not names:
            status.set_text("No printers found. Connect a USB or network printer, then refresh.")
        for name in names:
            row(listing, name, button("Make default", lambda name=name: run(["lpoptions", "-d", name], report(status))))

    def load():
        status.set_text("")
        run(["lpstat", "-e"], show)

    box.append(button("Refresh", load))
    load()


def display_state():
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)

    def call(method, args=None):
        return bus.call_sync("org.gnome.Mutter.DisplayConfig", "/org/gnome/Mutter/DisplayConfig",
                             "org.gnome.Mutter.DisplayConfig", method, args, None, 0, 5000, None)
    return call, call("GetCurrentState").unpack()


def resolution(app, box):
    """Resolution for a single screen, undone after 15 seconds unless kept."""
    try:
        _, (_, monitors, logical, _) = display_state()
    except GLib.Error:
        return
    if len(monitors) != 1 or len(logical) != 1:
        box.append(Gtk.Label(label="Resolution can be changed with one screen connected.", xalign=0))
        return
    modes = monitors[0][1]
    current = next((m for m in modes if m[6].get("is-current")), modes[0])
    choices = sorted({(m[1], m[2]): m for m in sorted(modes, key=lambda m: m[3])}.values(),
                     key=lambda m: m[1] * m[2], reverse=True)
    picker = Gtk.DropDown.new_from_strings([f"{m[1]} × {m[2]}" for m in choices])

    def apply(mode_id):
        call, (serial, mons, logic, _) = display_state()
        x, y, _scale, transform, primary = logic[0][:5]
        screen = (x, y, 1.0, transform, primary, [(mons[0][0][0], mode_id, {})])
        call("ApplyMonitorsConfig", GLib.Variant("(uua(iiduba(ssa{sv}))a{sv})", (serial, 1, [screen], {})))

    def change():
        chosen = choices[picker.get_selected()]
        apply(chosen[0])
        dialog = Gtk.AlertDialog(message="Keep this resolution?", detail="It reverts in 15 seconds.",
                                 buttons=["Revert", "Keep"], cancel_button=0)
        cancel = Gio.Cancellable()
        timer = GLib.timeout_add_seconds(15, lambda: cancel.cancel() or False)

        def answered(source, result):
            try:
                keep = source.choose_finish(result) == 1
            except GLib.Error:
                keep = False
            if not cancel.is_cancelled():
                GLib.source_remove(timer)
            if not keep:
                apply(current[0])
        dialog.choose(app.window, cancel, answered)

    row(box, "Resolution", picker)
    box.append(button("Apply resolution", change))


def screens(app, box):
    displays(app, box)
    resolution(app, box)


def switches(*items, numbers=()):
    def build(app, box):
        for item in items:
            switch(box, *item)
        for item in numbers:
            number(box, *item)
    return build


PAGES = {
    "wifi": wifi, "users-groups": users, "printers-scanners": printers, "bluetooth": bluetooth, "sound": sound, "displays": screens,
    "battery": battery, "wallpaper": wallpaper,
    "accessibility": switches(("Large pointer animations", "desktop.interface", "enable-animations"),
                              ("Screen reader", "desktop.a11y.applications", "screen-reader-enabled"),
                              ("On-screen keyboard", "desktop.a11y.applications", "screen-keyboard-enabled"),
                              numbers=[("Pointer size", "desktop.interface", "cursor-size", 24, 64, 8)]),
    "screen-saver": switches(("Lock when the screen blanks", "desktop.screensaver", "lock-enabled"),
                             numbers=[("Blank after (seconds)", "desktop.session", "idle-delay", 0, 1800, 60)]),
    "lock-screen": switches(("Lock automatically", "desktop.screensaver", "lock-enabled"),
                            ("Notifications on lock screen", "desktop.notifications", "show-in-lock-screen"),
                            numbers=[("Lock delay (seconds)", "desktop.screensaver", "lock-delay", 0, 600, 30)]),
    "notifications": switches(("Notification banners", "desktop.notifications", "show-banners"),
                              ("Show on lock screen", "desktop.notifications", "show-in-lock-screen")),
    "spotlight": switches(("Show search results from apps", "desktop.search-providers", "disable-external", True)),
    "keyboard": switches(("Key repeat", "desktop.peripherals.keyboard", "repeat"),
                         numbers=[("Repeat delay (ms)", "desktop.peripherals.keyboard", "delay", 150, 1000, 50)]),
    "mouse": switches(("Natural scrolling", "desktop.peripherals.mouse", "natural-scroll"),
                      numbers=[("Pointer speed", "desktop.peripherals.mouse", "speed", -1, 1, 0.1)]),
    "trackpad": switches(("Tap to click", "desktop.peripherals.touchpad", "tap-to-click"),
                         ("Natural scrolling", "desktop.peripherals.touchpad", "natural-scroll"),
                         ("Disable while typing", "desktop.peripherals.touchpad", "disable-while-typing"),
                         numbers=[("Pointer speed", "desktop.peripherals.touchpad", "speed", -1, 1, 0.1)]),
}


def date_time(app, box):
    """Clock settings use GNOME preferences and systemd's authorization policy."""
    from datetime import datetime
    from zoneinfo import available_timezones

    status = Gtk.Label(xalign=0, wrap=True)
    group = app.settings_group(box, "Date & Time")
    clock = Gio.Settings.new("org.gnome.desktop.interface")
    formats = Gtk.DropDown.new_from_strings(["12-hour", "24-hour"])
    formats.set_selected(0 if clock.get_string("clock-format") == "12h" else 1)
    formats.connect("notify::selected", lambda w, _: clock.set_string(
        "clock-format", "12h" if w.get_selected() == 0 else "24h"))
    app.settings_row(group, "Time Format", "Choose the clock format in the menu bar.", formats)

    def report(ok, out):
        status.set_text("Saved." if ok else (out.strip() or "The setting could not be changed."))

    automatic = Gtk.Switch(sensitive=False)
    app.settings_row(group, "Set Automatically", "Synchronize the system clock with a network time service.", automatic)
    def loaded(ok, out):
        if ok and out.strip() in ("yes", "no"):
            automatic.set_active(out.strip() == "yes")
            automatic.set_sensitive(True)
        else:
            status.set_text("Automatic time status is unavailable.")
        automatic.connect("state-set", lambda _w, on: run(["timedatectl", "set-ntp", "true" if on else "false"], report))
    run(["timedatectl", "show", "-p", "NTP", "--value"], loaded)

    manual = Gtk.Entry(text=datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    manual.set_width_chars(20)
    apply = Gtk.Button(label="Apply")
    controls = Gtk.Box(spacing=6)
    controls.append(manual)
    controls.append(apply)
    def set_time(*_):
        try:
            value = datetime.strptime(manual.get_text(), "%Y-%m-%d %H:%M:%S").strftime("%Y-%m-%d %H:%M:%S")
        except ValueError:
            status.set_text("Use YYYY-MM-DD HH:MM:SS.")
            return
        run(["timedatectl", "set-time", value], report)
    apply.connect("clicked", set_time)
    app.settings_row(group, "Manual Date & Time", "Disable automatic time before setting the clock manually.", controls)

    zones = sorted(available_timezones())
    zone = Gtk.DropDown.new_from_strings(zones)
    zone.set_sensitive(False)
    def zone_loaded(ok, out):
        name = out.strip()
        if ok and name in zones:
            zone.set_selected(zones.index(name))
            zone.set_sensitive(True)
            zone.connect("notify::selected", lambda w, _: run(
                ["timedatectl", "set-timezone", zones[w.get_selected()]], report)
                if w.get_selected() < len(zones) else None)
    run(["timedatectl", "show", "-p", "Timezone", "--value"], zone_loaded)
    app.settings_row(group, "Time Zone", "Select the system time zone.", zone)
    schema = clock.props.settings_schema
    for title, key in (("Show Date", "clock-show-date"), ("Show Weekday", "clock-show-weekday"),
                       ("Show Seconds", "clock-show-seconds")):
        if schema.has_key(key):
            toggle = Gtk.Switch(active=clock.get_boolean(key))
            toggle.connect("notify::active", lambda w, _, k=key: clock.set_boolean(k, w.get_active()))
            app.settings_row(group, title, "Display this information in the menu bar clock.", toggle)
    box.append(status)
    return box
