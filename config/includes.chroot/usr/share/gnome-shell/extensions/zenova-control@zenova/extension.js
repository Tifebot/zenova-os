// Replaces the Quick Settings grid with Zenova's own tiles. Reuses some private panel fields (GNOME 48).
import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import St from 'gi://St';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Slider} from 'resource:///org/gnome/shell/ui/slider.js';
import {getDefault as getSystemActions} from 'resource:///org/gnome/shell/misc/systemActions.js';
import {MenuBar} from './menubar.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const CELL = 54;
const GAP = 10;
const PLAYER = 'org.mpris.MediaPlayer2';

export default class ZenovaControl extends Extension {
    enable() {
        this._panel = Main.panel.statusArea.quickSettings;
        this._file = GLib.build_filenamev([GLib.get_user_config_dir(), 'zenova-control.json']);
        this._hidden = new Set(this._load());
        this._editing = false;
        this._timers = new Set();
        this._menuBar = new MenuBar(this.path);
        this._panel.menu.connectObject('open-state-changed', (_menu, open) => {
            if (open)
                this._open();
            else if (this._editing)
                this._toggleEdit();
        }, this);
    }

    disable() {
        this._menuBar.destroy();
        this._menuBar = null;
        for (const id of this._timers)
            GLib.source_remove(id);
        this._timers.clear();
        this._panel.menu.disconnectObject(this);
        for (const source of this._sources ?? [])
            source.disconnectObject(this);
        if (this._root) {
            this._root.destroy();
            this._panel.menu._grid.show();
            this._panel.menu.box.remove_style_class_name('zenova-cc');
        }
        this._root = this._tiles = this._sources = null;
        this._panel = null;
    }

    _load() {
        try {
            const [, bytes] = GLib.file_get_contents(this._file);
            return JSON.parse(new TextDecoder().decode(bytes)).hidden ?? [];
        } catch {
            return [];
        }
    }

    _save() {
        try {
            GLib.file_set_contents(this._file, JSON.stringify({hidden: [...this._hidden]}));
        } catch (e) {
            logError(e, 'Zenova Control Center: could not save');
        }
    }

    _open() {
        // Built on first open, when the stock indicators have finished loading.
        if (!this._root)
            this._build();
        this._refresh();
        this._refreshMedia();
    }

    _build() {
        this._tiles = new Map();
        this._sources = [];
        this._interface = new Gio.Settings({schema_id: 'org.gnome.desktop.interface'});
        this._notifications = new Gio.Settings({schema_id: 'org.gnome.desktop.notifications'});
        this._color = new Gio.Settings({schema_id: 'org.gnome.settings-daemon.plugins.color'});

        const root = new St.BoxLayout({vertical: true, style_class: 'zc-root'});
        const layout = new Clutter.GridLayout({row_spacing: GAP, column_spacing: GAP});
        const grid = new St.Widget({layout_manager: layout});
        const put = (id, actor, column, row, width = 1, height = 1) => {
            actor.set_size(CELL * width + GAP * (width - 1), CELL * height + GAP * (height - 1));
            layout.attach(actor, column, row, width, height);
            this._tiles.set(id, actor);
        };
        const soon = name => () => Main.notify('Zenova', `${name} is coming soon.`);
        const flip = (settings, key) => () => settings.set_boolean(key, !settings.get_boolean(key));
        const actions = getSystemActions();

        put('wifi', this._pill('wifi', 'network-wireless-symbolic', 'Wi-Fi',
            () => this._wifi()?.emit('clicked', 1)), 0, 0, 2);
        put('media', this._media(), 2, 0, 2, 2);
        put('bluetooth', this._white(this._circle('bluetooth', 'bluetooth-active-symbolic', 'Bluetooth',
            () => this._bluetooth()?.emit('clicked', 1))), 0, 1);
        put('share', this._white(this._circle('share', 'send-to-symbolic', 'Nearby Share', soon('Nearby Share'))), 1, 1);

        put('focus', this._pill('focus', 'weather-clear-night-symbolic', 'Focus',
            flip(this._notifications, 'show-banners')), 0, 2, 2);
        put('stage', this._circle('stage', 'view-list-symbolic', 'Stage Manager', soon('Stage Manager')), 2, 2);
        put('mirror', this._circle('mirror', 'edit-copy-symbolic', 'Screen Mirroring', soon('Screen Mirroring')), 3, 2);

        put('display', this._sliderCard('Display', 'display-brightness-symbolic',
            () => this._panel._brightness?.quickSettingsItems[0]), 0, 3, 4);
        put('sound', this._sliderCard('Sound', 'audio-volume-high-symbolic',
            () => this._panel._volumeOutput?.quickSettingsItems[0]), 0, 4, 4);

        put('dark', this._pill('dark', 'weather-clear-night-symbolic', 'Dark Mode', () => {
            const dark = this._interface.get_string('color-scheme') === 'prefer-dark';
            this._interface.set_string('color-scheme', dark ? 'default' : 'prefer-dark');
        }), 0, 5, 2);
        put('memo', this._pill('memo', 'audio-input-microphone-symbolic', 'Voice Memo', soon('Voice Memo')), 2, 5, 2);

        put('timer', this._circle('timer', 'alarm-symbolic', 'Timer',
            () => this._launch('org.gnome.clocks.desktop', 'Timer')), 0, 6);
        put('calculator', this._circle('calculator', 'accessories-calculator-symbolic', 'Calculator',
            () => this._launch('org.gnome.Calculator.desktop', 'Calculator')), 1, 6);
        put('split', this._circle('split', 'view-dual-symbolic', 'Split View', soon('Split View')), 2, 6);
        put('screenshot', this._circle('screenshot', 'camera-photo-symbolic', 'Screenshot', () => {
            this._panel.menu.close();
            Main.screenshotUI.open().catch(logError);
        }), 3, 6);

        put('music', this._pill('music', 'audio-x-generic-symbolic', 'Music Recognition',
            soon('Music Recognition')), 0, 7, 2);
        put('night', this._circle('night', 'night-light-symbolic', 'Night Light',
            flip(this._color, 'night-light-enabled')), 2, 7);
        put('lock', this._circle('lock', 'system-lock-screen-symbolic', 'Lock Screen',
            () => actions.activateLockScreen()), 3, 7);

        this._editButton = new St.Button({style_class: 'zc-edit', label: 'Edit Controls',
            x_align: Clutter.ActorAlign.CENTER, can_focus: true});
        this._editButton.connect('clicked', () => this._toggleEdit());
        root.add_child(grid);
        root.add_child(this._editButton);

        this._panel.menu.box.add_child(root);
        this._panel.menu.box.add_style_class_name('zenova-cc');
        this._panel.menu._grid.hide();
        this._root = root;

        for (const source of [this._interface, this._notifications, this._color]) {
            source.connectObject('changed', () => this._refresh(), this);
            this._sources.push(source);
        }
        for (const source of [this._wifi(), this._bluetooth()].filter(Boolean)) {
            source.connectObject('notify::checked', () => this._refresh(),
                'notify::subtitle', () => this._refresh(), this);
            this._sources.push(source);
        }
        this._showHidden();
    }

    _wifi() {
        return this._panel._network?._wirelessToggle;
    }

    _bluetooth() {
        return this._panel._bluetooth?.quickSettingsItems[0];
    }

    _tile(id, child, style, name, action) {
        const button = new St.Button({style_class: `zc-tile ${style}`, child, can_focus: true,
            accessible_name: name});
        button.connect('clicked', () => {
            if (this._editing) {
                if (!this._hidden.delete(id))
                    this._hidden.add(id);
                this._save();
                this._showHidden();
            } else {
                action();
                this._refresh();
            }
        });
        return button;
    }

    _white(tile) {
        tile.add_style_class_name('zc-white');
        return tile;
    }

    _circle(id, icon, name, action) {
        return this._tile(id, new St.Icon({icon_name: icon, style_class: 'zc-icon'}), 'zc-circle', name, action);
    }

    _pill(id, icon, name, action) {
        const box = new St.BoxLayout({style_class: 'zc-row', x_expand: true});
        const badge = new St.Bin({style_class: 'zc-badge', y_align: Clutter.ActorAlign.CENTER,
            child: new St.Icon({icon_name: icon, style_class: 'zc-icon'})});
        const text = new St.BoxLayout({vertical: true,
            y_align: Clutter.ActorAlign.CENTER});
        const title = new St.Label({text: name, style_class: 'zc-title'});
        title.clutter_text.line_wrap = true;
        title.clutter_text.ellipsize = 0; // wrap long names instead of cutting them off
        title.set_style('width: 72px;');
        const subtitle = new St.Label({style_class: 'zc-subtitle', visible: false});
        text.add_child(title);
        text.add_child(subtitle);
        box.add_child(badge);
        box.add_child(text);
        const button = this._tile(id, box, 'zc-pill', name, action);
        button._subtitle = subtitle;
        return button;
    }

    _setState(id, on, subtitle) {
        const tile = this._tiles.get(id);
        if (on)
            tile.add_style_pseudo_class('checked');
        else
            tile.remove_style_pseudo_class('checked');
        if (tile._subtitle) {
            tile._subtitle.text = subtitle ?? '';
            tile._subtitle.visible = Boolean(subtitle);
        }
    }

    _refresh() {
        if (!this._root)
            return;
        const wifi = this._wifi();
        this._setState('wifi', wifi?.checked, wifi?.checked ? wifi.subtitle ?? 'On' : 'Off');
        this._setState('bluetooth', this._bluetooth()?.checked);
        const focus = !this._notifications.get_boolean('show-banners');
        this._setState('focus', focus, focus ? 'On' : null);
        const dark = this._interface.get_string('color-scheme') === 'prefer-dark';
        this._setState('dark', dark, dark ? 'On' : 'Off');
        this._setState('night', this._color.get_boolean('night-light-enabled'));
    }

    _sliderCard(name, icon, find) {
        const card = new St.BoxLayout({vertical: true, style_class: 'zc-tile zc-card'});
        card.add_child(new St.Label({text: name, style_class: 'zc-title'}));
        const row = new St.BoxLayout({style_class: 'zc-row'});
        row.add_child(new St.Icon({icon_name: icon, style_class: 'zc-small'}));
        const slider = new Slider(0);
        slider.x_expand = true;
        slider.accessible_name = name;
        row.add_child(slider);
        const end = name === 'Sound' ? 'audio-headphones-symbolic' : 'display-brightness-symbolic';
        const side = new St.Button({style_class: 'zc-media', can_focus: true, accessible_name: `${name} settings`,
            child: new St.Icon({icon_name: end, style_class: 'zc-small'})});
        side.connect('clicked', () => !this._editing && this._launch('zenova-control-center.desktop', 'Settings'));
        row.add_child(side);
        card.add_child(row);
        const source = find()?.slider;
        if (source) {
            slider.value = source.value;
            slider.connect('notify::value', () => {
                source.value = slider.value;
            });
            source.connectObject('notify::value', () => {
                slider.value = source.value;
            }, this);
            this._sources.push(source);
        } else {
            slider.reactive = false;
            slider.opacity = 100;
        }
        return card;
    }

    _media() {
        const card = new St.BoxLayout({vertical: true, style_class: 'zc-tile zc-card'});
        this._song = new St.Label({text: 'Not Playing', style_class: 'zc-title'});
        this._artist = new St.Label({style_class: 'zc-subtitle'});
        const buttons = new St.BoxLayout({style_class: 'zc-row', x_align: Clutter.ActorAlign.CENTER,
            x_expand: true, y_expand: true, y_align: Clutter.ActorAlign.END});
        for (const [method, icon] of [['Previous', 'media-skip-backward-symbolic'],
            ['PlayPause', 'media-playback-start-symbolic'], ['Next', 'media-skip-forward-symbolic']]) {
            const child = new St.Icon({icon_name: icon, style_class: 'zc-icon'});
            const button = new St.Button({style_class: 'zc-media', child, can_focus: true, accessible_name: method});
            button.connect('clicked', () => !this._editing && this._control(method));
            buttons.add_child(button);
            if (method === 'PlayPause')
                this._playIcon = child;
        }
        this._art = new St.Icon({icon_name: 'audio-x-generic-symbolic', icon_size: 30, style_class: 'zc-art',
            x_align: Clutter.ActorAlign.START});
        card.add_child(this._art);
        card.add_child(this._song);
        card.add_child(this._artist);
        card.add_child(buttons);
        const tile = this._tile('media', card, 'zc-media-tile', 'Media', () => {});
        return tile;
    }

    _bus(name, path, iface, method, args, done) {
        Gio.DBus.session.call(name, path, iface, method, args, null, Gio.DBusCallFlags.NONE, 1000, null,
            (bus, result) => {
                try {
                    const reply = bus.call_finish(result).recursiveUnpack();
                    if (this._root)
                        done?.(reply);
                } catch (e) {
                    console.debug(`Zenova Control Center: ${e.message}`);
                }
            });
    }

    _refreshMedia() {
        this._bus('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus', 'ListNames', null,
            ([names]) => {
                this._player = names.find(n => n.startsWith(`${PLAYER}.`));
                if (!this._player) {
                    this._song.text = 'Not Playing';
                    this._artist.text = '';
                    return;
                }
                this._bus(this._player, '/org/mpris/MediaPlayer2', 'org.freedesktop.DBus.Properties', 'GetAll',
                    new GLib.Variant('(s)', [`${PLAYER}.Player`]), ([props]) => {
                        const meta = props.Metadata ?? {};
                        this._song.text = meta['xesam:title'] || 'Playing';
                        this._artist.text = meta['xesam:artist']?.join(', ') ?? '';
                        const art = meta['mpris:artUrl'];
                        if (art?.startsWith('file://'))
                            this._art.gicon = Gio.icon_new_for_string(art);
                        else
                            this._art.icon_name = 'audio-x-generic-symbolic';
                        this._playIcon.icon_name = props.PlaybackStatus === 'Playing'
                            ? 'media-playback-pause-symbolic' : 'media-playback-start-symbolic';
                    });
            });
    }

    _control(method) {
        if (!this._player)
            return;
        this._bus(this._player, '/org/mpris/MediaPlayer2', `${PLAYER}.Player`, method, null, () => {
            const id = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 300, () => {
                this._timers.delete(id);
                this._refreshMedia();
                return GLib.SOURCE_REMOVE;
            });
            this._timers.add(id);
        });
    }

    _launch(desktopId, name) {
        const app = Gio.DesktopAppInfo.new(desktopId);
        if (!app) {
            Main.notify('Zenova', `${name} is not installed.`);
            return;
        }
        this._panel.menu.close();
        app.launch([], null);
    }

    _toggleEdit() {
        this._editing = !this._editing;
        this._editButton.label = this._editing ? 'Done' : 'Edit Controls';
        this._showHidden();
    }

    // Edit mode shows everything: removed controls are faded, click to add or remove.
    _showHidden() {
        for (const [id, tile] of this._tiles) {
            const hidden = this._hidden.has(id);
            tile.visible = true;
            tile.reactive = this._editing || !hidden;
            tile.opacity = hidden ? (this._editing ? 90 : 0) : 255;
            if (this._editing)
                tile.add_style_class_name('zc-editing');
            else
                tile.remove_style_class_name('zc-editing');
        }
    }
}
