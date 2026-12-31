// Zenova Dock: native GNOME Shell 48 floating frosted pill dock.
import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Shell from 'gi://Shell';
import St from 'gi://St';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const ICON_SIZE = 40;
const BOTTOM_MARGIN = 12;

export default class ZenovaDock extends Extension {
    enable() {
        this._shellSettings = new Gio.Settings({schema_id: 'org.gnome.shell'});
        this._iface = new Gio.Settings({schema_id: 'org.gnome.desktop.interface'});
        this._appSystem = Shell.AppSystem.get_default();
        this._tracker = Shell.WindowTracker.get_default();

        this._bar = new St.BoxLayout({
            style_class: 'zenova-dock-bar',
            reactive: true,
            track_hover: true,
        });
        this._tooltip = new St.Label({
            style_class: 'zd-tooltip',
            visible: false,
        });

        Main.layoutManager.addChrome(this._bar, {affectsStruts: false, trackFullscreen: true});
        Main.uiGroup.add_child(this._tooltip);

        this._shellSettings.connectObject('changed::favorite-apps', () => this._rebuild(), this);
        this._iface.connectObject('changed::color-scheme', () => this._syncTheme(), this);
        this._appSystem.connectObject('app-state-changed', () => this._rebuild(), this);
        global.display.connectObject('notify::focus-window', () => this._updateVisibility(), this);
        global.display.connectObject('restacked', () => this._updateVisibility(), this);
        Main.layoutManager.connectObject('monitors-changed', () => this._position(), this);

        this._syncTheme();
        this._rebuild();
        this._updateVisibility();
    }

    disable() {
        this._shellSettings?.disconnectObject(this);
        this._iface?.disconnectObject(this);
        this._appSystem?.disconnectObject(this);
        global.display.disconnectObject(this);
        Main.layoutManager.disconnectObject(this);
        if (this._bar) {
            Main.layoutManager.removeChrome(this._bar);
            this._bar.destroy();
            this._bar = null;
        }
        if (this._tooltip) {
            this._tooltip.destroy();
            this._tooltip = null;
        }
    }

    _syncTheme() {
        const dark = this._iface.get_string('color-scheme') === 'prefer-dark';
        if (dark) {
            this._bar.add_style_class_name('zd-dark');
            this._tooltip.add_style_class_name('zd-dark');
        } else {
            this._bar.remove_style_class_name('zd-dark');
            this._tooltip.remove_style_class_name('zd-dark');
        }
    }

    _showTooltip(label, actor) {
        this._tooltip.text = label;
        const [ax, ay] = actor.get_transformed_position();
        const [aw] = actor.get_size();
        const [, tw] = this._tooltip.get_preferred_width(-1);
        const [, th] = this._tooltip.get_preferred_height(-1);
        this._tooltip.set_position(Math.round(ax + aw / 2 - tw / 2), Math.round(ay - th - 10));
        this._tooltip.show();
    }

    _hideTooltip() {
        this._tooltip?.hide();
    }

    _makeItem(name, iconActor, running, onClick) {
        const box = new St.BoxLayout({vertical: true, x_align: Clutter.ActorAlign.CENTER});
        const btn = new St.Button({
            style_class: 'zd-item',
            child: iconActor,
            reactive: true,
            can_focus: true,
            track_hover: true,
        });
        btn.connect('clicked', onClick);
        btn.connect('enter-event', () => {
            btn.ease({scale_x: 1.18, scale_y: 1.18, duration: 120, mode: Clutter.AnimationMode.EASE_OUT_QUAD});
            btn.set_pivot_point(0.5, 1.0);
            this._showTooltip(name, btn);
        });
        btn.connect('leave-event', () => {
            btn.ease({scale_x: 1.0, scale_y: 1.0, duration: 120, mode: Clutter.AnimationMode.EASE_OUT_QUAD});
            this._hideTooltip();
        });
        const dot = new St.Widget({
            style_class: running ? 'zd-dot' : 'zd-dot zd-dot-hidden',
            x_align: Clutter.ActorAlign.CENTER,
        });
        box.add_child(btn);
        box.add_child(dot);
        return box;
    }

    _rebuild() {
        this._bar.destroy_all_children();
        this._hideTooltip();

        const favIds = this._shellSettings.get_strv('favorite-apps');
        const seen = new Set();
        const entries = [];
        for (const id of favIds) {
            const app = this._appSystem.lookup_app(id);
            if (app) {
                entries.push(app);
                seen.add(app.get_id());
            }
        }
        for (const app of this._appSystem.get_running()) {
            if (!seen.has(app.get_id())) {
                entries.push(app);
                seen.add(app.get_id());
            }
        }

        for (const app of entries) {
            const running = app.get_n_windows() > 0;
            const icon = app.create_icon_texture(ICON_SIZE);
            this._bar.add_child(this._makeItem(app.get_name(), icon, running, () => {
                if (app.get_n_windows() > 0)
                    app.activate();
                else
                    app.open_new_window(-1);
            }));
        }

        const sep = new St.Widget({style_class: 'zd-sep', y_expand: true});
        this._bar.add_child(sep);

        const trashIcon = new St.Icon({icon_name: 'user-trash-symbolic', icon_size: ICON_SIZE - 10});
        trashIcon.set_size(ICON_SIZE, ICON_SIZE);
        this._bar.add_child(this._makeItem('Trash', trashIcon, false, () => {
            try {
                Gio.AppInfo.launch_default_for_uri('trash:///', null);
            } catch (e) {
                logError(e, 'Zenova Dock: failed to open Trash');
            }
        }));

        this._position();
    }

    _position() {
        const monitor = Main.layoutManager.primaryMonitor;
        if (!monitor || !this._bar)
            return;
        const [, width] = this._bar.get_preferred_width(-1);
        const [, height] = this._bar.get_preferred_height(-1);
        const x = monitor.x + Math.round((monitor.width - width) / 2);
        const y = monitor.y + monitor.height - height - BOTTOM_MARGIN;
        this._bar.set_position(x, y);
    }

    _updateVisibility() {
        const win = global.display.focus_window;
        if (!win) {
            this._bar.show();
            this._position();
            return;
        }
        const monitor = Main.layoutManager.primaryMonitor;
        const rect = win.get_frame_rect();
        const hides = win.is_fullscreen() || (monitor && rect.y + rect.height >= monitor.y + monitor.height - 8);
        if (hides) {
            this._bar.hide();
            this._hideTooltip();
        } else {
            this._bar.show();
            this._position();
        }
    }
}
