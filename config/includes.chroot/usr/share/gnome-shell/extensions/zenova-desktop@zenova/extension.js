// Zenova Desktop: live Calendar + System widgets and right-side desktop icons.
import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import St from 'gi://St';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

export default class ZenovaDesktop extends Extension {
    enable() {
        this._iface = new Gio.Settings({schema_id: 'org.gnome.desktop.interface'});
        this._monitors = Gio.VolumeMonitor.get();
        this._prevCpu = null;
        this._widgets = new St.BoxLayout({vertical: true, style: 'spacing: 12px;', reactive: false});
        this._icons = new St.BoxLayout({vertical: true, style: 'spacing: 14px;', reactive: true});

        this._buildWidgets();
        this._buildIcons();

        Main.layoutManager._backgroundGroup.add_child(this._widgets);
        Main.layoutManager._backgroundGroup.add_child(this._icons);

        this._iface.connectObject('changed::color-scheme', () => this._syncTheme(), this);
        this._monitors.connectObject('mount-added', () => this._buildIcons(), 'mount-removed', () => this._buildIcons(), this);
        Main.layoutManager.connectObject('monitors-changed', () => this._position(), this);

        this._syncTheme();
        this._position();
        this._updateStats();
        this._timer = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 3, () => {
            this._updateStats();
            return GLib.SOURCE_CONTINUE;
        });
    }

    disable() {
        if (this._timer) {
            GLib.source_remove(this._timer);
            this._timer = 0;
        }
        this._iface?.disconnectObject(this);
        this._monitors?.disconnectObject(this);
        Main.layoutManager.disconnectObject(this);
        this._widgets?.destroy();
        this._icons?.destroy();
        this._widgets = this._icons = null;
    }

    _syncTheme() {
        const dark = this._iface.get_string('color-scheme') === 'prefer-dark';
        for (const card of [this._calCard, this._sysCard]) {
            if (!card)
                continue;
            if (dark)
                card.add_style_class_name('zdw-dark');
            else
                card.remove_style_class_name('zdw-dark');
        }
    }

    _buildWidgets() {
        this._calCard = new St.BoxLayout({vertical: true, style_class: 'zdw-card', style: 'spacing: 2px;'});
        this._weekday = new St.Label({style_class: 'zdw-weekday'});
        this._day = new St.Label({style_class: 'zdw-day'});
        this._calSub = new St.Label({text: 'No events today', style_class: 'zdw-muted'});
        this._calCard.add_child(this._weekday);
        this._calCard.add_child(this._day);
        this._calCard.add_child(this._calSub);

        this._sysCard = new St.BoxLayout({vertical: true, style_class: 'zdw-card', style: 'spacing: 10px;'});
        const sysHead = new St.BoxLayout({style: 'spacing: 8px;'});
        sysHead.add_child(new St.Label({text: 'Zenova System', style_class: 'zdw-title', x_expand: true}));
        sysHead.add_child(new St.Label({text: 'Debian 13', style_class: 'zdw-muted'}));

        const statsRow = new St.BoxLayout({style: 'spacing: 8px;'});
        const cpuBox = new St.BoxLayout({vertical: true, style_class: 'zdw-stat', x_expand: true});
        cpuBox.add_child(new St.Label({text: 'CPU Load', style_class: 'zdw-muted'}));
        this._cpuVal = new St.Label({text: '—', style_class: 'zdw-stat-val'});
        cpuBox.add_child(this._cpuVal);

        const memBox = new St.BoxLayout({vertical: true, style_class: 'zdw-stat', x_expand: true});
        memBox.add_child(new St.Label({text: 'Memory', style_class: 'zdw-muted'}));
        this._memVal = new St.Label({text: '—', style_class: 'zdw-stat-val'});
        memBox.add_child(this._memVal);

        statsRow.add_child(cpuBox);
        statsRow.add_child(memBox);
        this._sysCard.add_child(sysHead);
        this._sysCard.add_child(statsRow);

        this._widgets.add_child(this._calCard);
        this._widgets.add_child(this._sysCard);
    }

    _updateStats() {
        const now = GLib.DateTime.new_now_local();
        this._weekday.text = now.format('%A').toUpperCase();
        this._day.text = now.format('%-d');

        try {
            const [, bytes] = GLib.file_get_contents('/proc/stat');
            const first = new TextDecoder().decode(bytes).split('\n')[0];
            const nums = first.trim().split(/\s+/).slice(1).map(Number);
            const idle = nums[3] + (nums[4] || 0);
            const total = nums.reduce((a, b) => a + b, 0);
            if (this._prevCpu) {
                const dt = total - this._prevCpu.total;
                const di = idle - this._prevCpu.idle;
                if (dt > 0)
                    this._cpuVal.text = `${Math.round(100 * (dt - di) / dt)}%`;
            }
            this._prevCpu = {idle, total};
        } catch {
            this._cpuVal.text = '—';
        }

        try {
            const [, bytes] = GLib.file_get_contents('/proc/meminfo');
            const text = new TextDecoder().decode(bytes);
            const grab = key => {
                const m = text.match(new RegExp(`^${key}:\\s+(\\d+)`, 'm'));
                return m ? Number(m[1]) : 0;
            };
            const total = grab('MemTotal');
            const avail = grab('MemAvailable');
            const usedGb = (total - avail) / (1024 * 1024);
            this._memVal.text = `${usedGb.toFixed(1)} GB`;
        } catch {
            this._memVal.text = '—';
        }
    }

    _addIconTile(name, iconName, isFolder, uri) {
        const tile = new St.BoxLayout({vertical: true, style_class: 'zdw-icon-tile', x_align: Clutter.ActorAlign.CENTER});
        const bg = new St.Button({
            style_class: isFolder ? 'zdw-icon-bg-folder' : 'zdw-icon-bg',
            child: new St.Icon({icon_name: iconName, icon_size: 28}),
            reactive: true,
        });
        bg.connect('clicked', () => {
            try {
                Gio.AppInfo.launch_default_for_uri(uri, null);
            } catch (e) {
                logError(e, 'Zenova Desktop: failed to open icon');
            }
        });
        const lbl = new St.Label({text: name, style_class: 'zdw-icon-label', x_align: Clutter.ActorAlign.CENTER});
        tile.add_child(bg);
        tile.add_child(lbl);
        this._icons.add_child(tile);
    }

    _buildIcons() {
        this._icons.destroy_all_children();
        this._addIconTile('Home', 'drive-harddisk-symbolic', false, GLib.filename_to_uri(GLib.get_home_dir(), null));
        for (const mount of this._monitors.get_mounts()) {
            if (!mount.is_shadowed())
                this._addIconTile(mount.get_name(), 'drive-removable-media-symbolic', false, mount.get_default_location().get_uri());
        }
        const desktopDir = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DESKTOP);
        if (desktopDir) {
            try {
                const dir = Gio.File.new_for_path(desktopDir);
                const enumerator = dir.enumerate_children('standard::name,standard::type', Gio.FileQueryInfoFlags.NONE, null);
                let info;
                let count = 0;
                while ((info = enumerator.next_file(null)) && count < 6) {
                    const name = info.get_name();
                    if (name.startsWith('.'))
                        continue;
                    const isDir = info.get_file_type() === Gio.FileType.DIRECTORY;
                    const uri = dir.get_child(name).get_uri();
                    this._addIconTile(name, isDir ? 'folder-symbolic' : 'text-x-generic-symbolic', isDir, uri);
                    count++;
                }
            } catch {
                // Desktop folder may be empty or missing.
            }
        }
        this._position();
    }

    _position() {
        const m = Main.layoutManager.primaryMonitor;
        if (!m || !this._widgets || !this._icons)
            return;
        this._widgets.set_position(m.x + 22, m.y + 48);
        const [, iw] = this._icons.get_preferred_width(-1);
        this._icons.set_position(m.x + m.width - iw - 22, m.y + 48);
    }
}
