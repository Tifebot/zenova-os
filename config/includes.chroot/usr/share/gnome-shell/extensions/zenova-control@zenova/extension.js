// Restyles Quick Settings. Uses private fields of the panel menu (GNOME 48).
import GLib from 'gi://GLib';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

export default class ZenovaControl extends Extension {
    enable() {
        // Indicators are filled in asynchronously at login, so retry until the sliders exist.
        let tries = 0;
        this._apply();
        this._timer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 500, () => {
            if (this._apply() || ++tries > 40) {
                this._timer = 0;
                return GLib.SOURCE_REMOVE;
            }
            return GLib.SOURCE_CONTINUE;
        });
    }

    _apply() {
        const panel = Main.panel.statusArea.quickSettings;
        panel.menu.box.add_style_class_name('zenova-cc');
        const sliders = [panel._brightness, panel._volumeOutput].map(i => i?.quickSettingsItems[0]);
        if (!sliders.every(s => s?.get_parent()))
            return false;
        if (!this._moved) {
            this._moved = sliders.map(item => {
                const grid = item.get_parent();
                const next = item.get_next_sibling();
                grid.set_child_above_sibling(item, null);
                return {item, grid, next};
            });
        }
        return true;
    }

    disable() {
        if (this._timer)
            GLib.source_remove(this._timer);
        this._timer = 0;
        for (const {item, grid, next} of [...this._moved ?? []].reverse()) {
            if (next?.get_parent() === grid)
                grid.set_child_below_sibling(item, next);
        }
        this._moved = null;
        Main.panel.statusArea.quickSettings.menu.box.remove_style_class_name('zenova-cc');
    }
}
