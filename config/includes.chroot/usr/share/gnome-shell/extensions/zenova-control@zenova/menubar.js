// macOS-style top bar: logo menu, app name and menus on the left, clock on the far right.
// Menu items act on the focused window by sending its keyboard shortcuts.
import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Shell from 'gi://Shell';
import St from 'gi://St';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';
import {getDefault as getSystemActions} from 'resource:///org/gnome/shell/misc/systemActions.js';

export class MenuBar {
    constructor(path) {
        this._path = path;
        this._buttons = [];
        this._timers = new Set();
        const actions = getSystemActions();
        const launch = id => () => Gio.DesktopAppInfo.new(id)?.launch([], null);
        const open = dir => () => Gio.AppInfo.launch_default_for_uri(GLib.filename_to_uri(dir, null), null);
        const folder = key => open(GLib.get_user_special_dir(key) ?? GLib.get_home_dir());
        const keys = (...combo) => () => this._send(combo);
        const win = fn => () => {
            const window = global.display.focus_window;
            if (window)
                fn(window);
        };

        this._logo = this._add('logo', new St.Icon({gicon: Gio.icon_new_for_string(`${path}/logo.png`),
            style_class: 'system-status-icon zc-logo'}), [
            ['About This Computer', launch('org.gnome.Settings.desktop')], null,
            ['System Settings…', launch('org.gnome.Settings.desktop')],
            ['App Store…', launch('org.gnome.Software.desktop')], null,
            ['Force Quit App', win(w => w.kill())], null,
            ['Sleep', () => actions.activateSuspend()],
            ['Restart…', () => actions.activateRestart()],
            ['Shut Down…', () => actions.activatePowerOff()], null,
            ['Lock Screen', () => actions.activateLockScreen()],
            ['Log Out…', () => actions.activateLogout()],
        ]);
        this._appName = new St.Label({text: 'Files', style_class: 'zc-appname', y_align: Clutter.ActorAlign.CENTER});
        this._add('app', this._appName, [
            ['New Window', keys('Control_L', 'n')], ['Hide', win(w => w.minimize())], null,
            ['Quit', win(w => w.delete(global.get_current_time()))],
        ]);
        this._menu('File', [['New Window', keys('Control_L', 'n')], ['New Tab', keys('Control_L', 't')],
            ['Open…', keys('Control_L', 'o')], null, ['Save', keys('Control_L', 's')],
            ['Print…', keys('Control_L', 'p')], null, ['Close Window', win(w => w.delete(global.get_current_time()))]]);
        this._menu('Edit', [['Undo', keys('Control_L', 'z')], ['Redo', keys('Control_L', 'Shift_L', 'z')], null,
            ['Cut', keys('Control_L', 'x')], ['Copy', keys('Control_L', 'c')], ['Paste', keys('Control_L', 'v')],
            ['Select All', keys('Control_L', 'a')], null, ['Find…', keys('Control_L', 'f')]]);
        this._menu('View', [['Zoom In', keys('Control_L', 'plus')], ['Zoom Out', keys('Control_L', 'minus')],
            ['Actual Size', keys('Control_L', '0')], null,
            ['Full Screen', win(w => w.is_fullscreen() ? w.unmake_fullscreen() : w.make_fullscreen())]]);
        this._menu('Go', [['Home', open(GLib.get_home_dir())],
            ['Documents', folder(GLib.UserDirectory.DIRECTORY_DOCUMENTS)],
            ['Downloads', folder(GLib.UserDirectory.DIRECTORY_DOWNLOAD)],
            ['Pictures', folder(GLib.UserDirectory.DIRECTORY_PICTURES)]]);
        this._menu('Window', [['Minimize', win(w => w.minimize())],
            ['Zoom', win(w => w.maximized_horizontally ? w.unmaximize(3) : w.maximize(3))]]);
        this._menu('Help', [['Zenova Help', () => Gio.AppInfo.launch_default_for_uri(
            'https://github.com/Tifebot/zenova-os', null)]]);

        this._tracker = Shell.WindowTracker.get_default();
        this._tracker.connectObject('notify::focus-app', () => this._sync(), this);
        this._sync();

        // Clock to the far right, as on macOS; no Activities pill on the left.
        this._activities = Main.panel.statusArea.activities?.container;
        this._activities?.hide();
        const clock = Main.panel.statusArea.dateMenu.container;
        this._clockHome = clock.get_parent();
        this._clockIndex = this._clockHome.get_children().indexOf(clock);
        this._clockHome.remove_child(clock);
        Main.panel._rightBox.add_child(clock);

        this._toggles = new St.Icon({gicon: Gio.icon_new_for_string(`${this._path}/toggles-symbolic.svg`),
            style_class: 'system-status-icon'});
        Main.panel.statusArea.quickSettings._indicators.add_child(this._toggles);
        Main.panel.add_style_class_name('zc-panel');
    }

    _menu(title, items) {
        this._add(title.toLowerCase(), new St.Label({text: title, y_align: Clutter.ActorAlign.CENTER}), items);
    }

    _add(id, child, items) {
        const button = new PanelMenu.Button(0.0, `Zenova ${id}`, false);
        button.add_style_class_name('zc-menubutton');
        button.add_child(child);
        for (const item of items) {
            if (item)
                button.menu.addAction(item[0], item[1]);
            else
                button.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
        }
        Main.panel.addToStatusArea(`zenova-${id}`, button, this._buttons.length, 'left');
        this._buttons.push(button);
        return button;
    }

    _sync() {
        this._appName.text = this._tracker.focus_app?.get_name() ?? 'Files';
    }

    _send(combo) {
        // Wait for the menu to close so the shortcut reaches the app.
        const id = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 200, () => {
            this._timers.delete(id);
            this._keyboard ??= Clutter.get_default_backend().get_default_seat()
                .create_virtual_device(Clutter.InputDeviceType.KEYBOARD_DEVICE);
            const names = [...combo];
            const terminal = /terminal/i.test(global.display.focus_window?.get_wm_class() ?? '');
            if (terminal && !names.includes('Shift_L'))
                names.splice(1, 0, 'Shift_L');
            const send = (name, state) => this._keyboard.notify_keyval(GLib.get_monotonic_time(),
                Clutter[`KEY_${name}`], state);
            names.forEach(n => send(n, Clutter.KeyState.PRESSED));
            names.reverse().forEach(n => send(n, Clutter.KeyState.RELEASED));
            return GLib.SOURCE_REMOVE;
        });
        this._timers.add(id);
    }

    destroy() {
        for (const id of this._timers)
            GLib.source_remove(id);
        this._tracker.disconnectObject(this);
        this._buttons.forEach(b => b.destroy());
        this._toggles.destroy();
        const clock = Main.panel.statusArea.dateMenu.container;
        Main.panel._rightBox.remove_child(clock);
        this._clockHome.insert_child_at_index(clock, this._clockIndex);
        this._activities?.show();
        Main.panel.remove_style_class_name('zc-panel');
    }
}
