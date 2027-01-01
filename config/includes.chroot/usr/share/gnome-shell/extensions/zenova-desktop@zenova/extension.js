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
        this._icons = new St.Widget({reactive: true, can_focus: true});
        this._icons.connect('button-press-event', (actor, event) => {
            if (event.get_source() !== actor) return Clutter.EVENT_PROPAGATE;
            if (event.get_button() === 3) this._contextMenu(event);
            else {
                this._closeMenu();
                this._selected.clear();
                for (const item of this._tiles.values()) item.tile.remove_style_class_name('zdw-selected');
                actor.grab_key_focus();
                this._desktopActive = true;
            }
            return Clutter.EVENT_STOP;
        });
        this._tiles = new Map();
        this._selected = new Set();
        this._positions = {};
        this._positionFile = Gio.File.new_for_path(GLib.build_filenamev([GLib.get_user_config_dir(), 'zenova-desktop.json']));
        try {
            const [, bytes] = this._positionFile.load_contents(null);
            this._positions = JSON.parse(new TextDecoder().decode(bytes));
        } catch {}
        this._desktopPath = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DESKTOP);
        if (this._desktopPath) {
            GLib.mkdir_with_parents(this._desktopPath, 0o755);
            this._desktopDir = Gio.File.new_for_path(this._desktopPath);
            try {
                this._dirMonitor = this._desktopDir.monitor_directory(Gio.FileMonitorFlags.NONE, null);
                this._dirMonitor.connect('changed', () => this._queueRefresh());
            } catch {}
        }
        this._stageId = global.stage.connect('captured-event', (_stage, event) => this._capture(event));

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
        if (this._stageId) global.stage.disconnect(this._stageId);
        if (this._refreshId) GLib.source_remove(this._refreshId);
        this._dirMonitor?.cancel();
        this._menu?.destroy();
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

    _queueRefresh() {
        if (this._refreshId) GLib.source_remove(this._refreshId);
        this._refreshId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 250, () => {
            this._refreshId = 0;
            if (!this._drag) this._buildIcons();
            else this._queueRefresh();
            return GLib.SOURCE_REMOVE;
        });
    }

    _addIconTile(name, iconName, isFolder, uri, movable = false) {
        const tile = new St.BoxLayout({vertical: true, style_class: 'zdw-icon-tile',
            reactive: true, can_focus: true});
        const bg = new St.Bin({
            style_class: isFolder ? 'zdw-icon-bg-folder' : 'zdw-icon-bg',
            child: new St.Icon(typeof iconName === 'string' ? {icon_name: iconName, icon_size: 28} : {gicon: iconName, icon_size: 32}),
            x_align: Clutter.ActorAlign.CENTER,
        });
        tile.add_child(bg);
        tile.add_child(new St.Label({text: name, style_class: 'zdw-icon-label',
            x_align: Clutter.ActorAlign.CENTER}));
        this._tiles.set(uri, {tile, movable, name});
        tile.connect('button-press-event', (_actor, event) => {
            const button = event.get_button();
            if (button === 3) {
                if (!this._selected.has(uri)) this._select(uri, false);
                this._contextMenu(event);
                return Clutter.EVENT_STOP;
            }
            if (button !== 1) return Clutter.EVENT_PROPAGATE;
            this._closeMenu();
            const [x, y] = event.get_coords();
            const ctrl = !!(event.get_state() & Clutter.ModifierType.CONTROL_MASK);
            if (event.get_click_count() >= 2) {
                this._open(uri);
                return Clutter.EVENT_STOP;
            }
            this._select(uri, ctrl);
            tile.grab_key_focus();
            this._desktopActive = true;
            if (movable && this._selected.has(uri)) {
                const [tx, ty] = tile.get_position();
                this._drag = {uri, x, y, tx, ty, moved: false};
            }
            return Clutter.EVENT_STOP;
        });
        this._icons.add_child(tile);
    }

    _select(uri, extend) {
        if (!extend) this._selected.clear();
        if (extend && this._selected.has(uri)) this._selected.delete(uri);
        else this._selected.add(uri);
        for (const [key, item] of this._tiles)
            if (this._selected.has(key)) item.tile.add_style_class_name('zdw-selected');
            else item.tile.remove_style_class_name('zdw-selected');
    }

    _open(uri) {
        try { Gio.AppInfo.launch_default_for_uri(uri, null); }
        catch (e) { Main.notify('Zenova Desktop', String(e.message)); }
    }

    _capture(event) {
        const type = event.type();
        if (this._drag && type === Clutter.EventType.MOTION) {
            const [x, y] = event.get_coords();
            const d = this._drag;
            if (Math.hypot(x - d.x, y - d.y) > 5) d.moved = true;
            if (d.moved) {
                const monitor = Main.layoutManager.primaryMonitor;
                const item = this._tiles.get(d.uri);
                if (item && monitor)
                    item.tile.set_position(Math.max(0, Math.min(monitor.width - 96, d.tx + x - d.x)),
                        Math.max(36, Math.min(monitor.height - 100, d.ty + y - d.y)));
            }
            return Clutter.EVENT_STOP;
        }
        if (this._drag && type === Clutter.EventType.BUTTON_RELEASE) {
            const d = this._drag;
            this._drag = null;
            if (d.moved) {
                const tile = this._tiles.get(d.uri)?.tile;
                if (tile) this._positions[d.uri] = tile.get_position();
                this._savePositions();
            }
            return Clutter.EVENT_STOP;
        }
        if (type === Clutter.EventType.BUTTON_PRESS && this._menu &&
            !this._menu.contains(event.get_source())) this._closeMenu();
        if (type !== Clutter.EventType.KEY_PRESS || !this._desktopActive)
            return Clutter.EVENT_PROPAGATE;
        const focus = global.stage.get_key_focus();
        if (!focus || !this._icons.contains(focus)) {
            this._desktopActive = false;
            return Clutter.EVENT_PROPAGATE;
        }
        const key = event.get_key_symbol();
        const ctrl = !!(event.get_state() & Clutter.ModifierType.CONTROL_MASK);
        if (ctrl && key === Clutter.KEY_a) {
            this._selected = new Set(this._tiles.keys());
            for (const item of this._tiles.values()) item.tile.add_style_class_name('zdw-selected');
        } else if (ctrl && (key === Clutter.KEY_c || key === Clutter.KEY_x)) {
            this._copy(key === Clutter.KEY_x);
        } else if (ctrl && key === Clutter.KEY_v) this._paste();
        else if (key === Clutter.KEY_Return || key === Clutter.KEY_KP_Enter) {
            for (const uri of this._selected) this._open(uri);
        } else if (key === Clutter.KEY_Escape) {
            this._closeMenu();
            this._selected.clear();
            for (const item of this._tiles.values()) item.tile.remove_style_class_name('zdw-selected');
        } else return Clutter.EVENT_PROPAGATE;
        return Clutter.EVENT_STOP;
    }

    _savePositions() {
        try {
            this._positionFile.replace_contents(new TextEncoder().encode(JSON.stringify(this._positions)), null, false,
                Gio.FileCreateFlags.PRIVATE | Gio.FileCreateFlags.REPLACE_DESTINATION, null);
        } catch (e) { Main.notify('Zenova Desktop', String(e.message)); }
    }

    _copy(cut) {
        const uris = [...this._selected].filter(uri => this._tiles.get(uri)?.movable);
        if (!uris.length) return;
        this._clipboard = {uris, cut};
        const clipboard = St.Clipboard.get_default();
        const data = (cut ? 'cut' : 'copy') + '\n' + uris.join('\n');
        if (clipboard.set_content)
            clipboard.set_content(St.ClipboardType.CLIPBOARD, 'x-special/gnome-copied-files', new GLib.Bytes(data));
        else clipboard.set_text(St.ClipboardType.CLIPBOARD, uris.join('\n'));
    }

    _paste() {
        if (!this._desktopPath) return;
        const clip = St.Clipboard.get_default();
        const accept = text => {
            if (!text) return;
            const lines = text.trim().split(/\r?\n/);
            const cut = lines[0] === 'cut';
            if (cut || lines[0] === 'copy') lines.shift();
            const uris = lines.filter(uri => uri.startsWith('file://'));
            if (!uris.length && this._clipboard) {
                this._transfer(this._clipboard.uris, this._clipboard.cut);
                return;
            }
            if (uris.length) this._transfer(uris, cut);
        };
        if (clip.get_content) {
            clip.get_content(St.ClipboardType.CLIPBOARD, 'x-special/gnome-copied-files', (_c, bytes) => {
                if (bytes) accept(new TextDecoder().decode(bytes.get_data()));
                else clip.get_text(St.ClipboardType.CLIPBOARD, (_c2, text) => accept(text));
            });
        } else clip.get_text(St.ClipboardType.CLIPBOARD, (_c, text) => accept(text));
    }

    _transfer(uris, cut) {
        try {
            const process = Gio.Subprocess.new(['/usr/bin/python3', '/usr/lib/zenova/desktop_files.py',
                cut ? 'move' : 'copy', this._desktopPath, ...uris],
                Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_MERGE);
            process.communicate_utf8_async(null, null, (proc, result) => {
                try {
                    const [, output] = proc.communicate_utf8_finish(result);
                    if (!proc.get_successful()) Main.notify('Desktop transfer failed', output.trim());
                    else if (cut) this._clipboard = null;
                } catch (e) { Main.notify('Desktop transfer failed', String(e.message)); }
                this._queueRefresh();
            });
        } catch (e) { Main.notify('Desktop transfer failed', String(e.message)); }
    }

    _closeMenu() { this._menu?.destroy(); this._menu = null; }

    _contextMenu(event) {
        this._closeMenu();
        const menu = new St.BoxLayout({vertical: true, reactive: true, style_class: 'zdw-menu'});
        this._menu = menu;
        for (const [label, action] of [
            ['Open', () => { for (const uri of this._selected) this._open(uri); }],
            ['Copy', () => this._copy(false)], ['Cut', () => this._copy(true)],
            ['Paste onto Desktop', () => this._paste()],
        ]) {
            const button = new St.Button({label, style_class: 'zdw-menu-item', reactive: true});
            button.connect('clicked', () => { this._closeMenu(); action(); });
            menu.add_child(button);
        }
        Main.uiGroup.add_child(menu);
        const [x, y] = event.get_coords();
        const m = Main.layoutManager.primaryMonitor;
        const [, w] = menu.get_preferred_width(-1);
        const [, h] = menu.get_preferred_height(-1);
        menu.set_position(Math.min(x, m.x + m.width - w), Math.min(y, m.y + m.height - h));
    }

    _buildIcons() {
        this._icons.destroy_all_children();
        this._tiles.clear();
        this._addIconTile('Home', 'user-home-symbolic', false, GLib.filename_to_uri(GLib.get_home_dir(), null));
        for (const mount of this._monitors.get_mounts())
            if (!mount.is_shadowed())
                this._addIconTile(mount.get_name(), 'drive-removable-media-symbolic', false, mount.get_default_location().get_uri());
        if (this._desktopDir) {
            try {
                const en = this._desktopDir.enumerate_children('standard::name,standard::type,standard::icon',
                    Gio.FileQueryInfoFlags.NONE, null);
                let info;
                while ((info = en.next_file(null))) {
                    const name = info.get_name();
                    if (name.startsWith('.')) continue;
                    const folder = info.get_file_type() === Gio.FileType.DIRECTORY;
                    this._addIconTile(name, info.get_icon() || (folder ? 'folder-symbolic' : 'text-x-generic-symbolic'),
                        folder, this._desktopDir.get_child(name).get_uri(), true);
                }
                en.close(null);
            } catch (e) { logError(e, 'Zenova Desktop'); }
        }
        this._selected = new Set([...this._selected].filter(uri => this._tiles.has(uri)));
        for (const uri of this._selected) this._tiles.get(uri).tile.add_style_class_name('zdw-selected');
        this._position();
    }

    _position() {
        const m = Main.layoutManager.primaryMonitor;
        if (!m || !this._widgets || !this._icons)
            return;
        this._widgets.set_position(m.x + 22, m.y + 48);
        this._icons.set_position(m.x, m.y);
        this._icons.set_size(m.width, m.height);
        let index = 0;
        const rows = Math.max(1, Math.floor((m.height - 160) / 100));
        for (const [uri, item] of this._tiles) {
            const saved = item.movable ? this._positions[uri] : null;
            const x = saved ? saved[0] : m.width - 108 - Math.floor(index / rows) * 100;
            const y = saved ? saved[1] : 44 + (index % rows) * 100;
            item.tile.set_position(Math.max(0, Math.min(m.width - 96, x)),
                Math.max(36, Math.min(m.height - 100, y)));
            index++;
        }
    }
}
