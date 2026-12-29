// Restyles GNOME Shell's lock screen. Uses private UnlockDialog fields (checked against GNOME 48).
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

export default class ZenovaLock extends Extension {
    enable() {
        this._shieldId = Main.screenShield?.connect('active-changed', () => this._apply());
        this._apply();
    }

    disable() {
        // Stays enabled while locked (see session-modes), so this runs only when switched off.
        if (this._shieldId)
            Main.screenShield.disconnect(this._shieldId);
        this._shieldId = 0;
        this._restore();
    }

    _apply() {
        const dialog = Main.screenShield?._dialog;
        if (!dialog?._clock || dialog === this._dialog)
            return;
        this._restore();
        this._dialog = dialog;
        const height = Main.layoutManager.primaryMonitor.height;
        const clock = dialog._clock;
        clock.set_child_below_sibling(clock._date, clock._time);
        clock.translation_y = -Math.round(height * 0.18);
        dialog._promptBox.translation_y = Math.round(height * 0.22);
        dialog.add_style_class_name('zenova-lock');
        this._adjustmentId = dialog._adjustment.connect('notify::value', () => this._blur());
        this._destroyId = dialog.connect('destroy', () => {
            this._dialog = null;
        });
        this._blur();
    }

    // Clear wallpaper on the clock page, blurred as the password box appears.
    _blur() {
        const progress = this._dialog._adjustment.value;
        for (const widget of this._dialog._backgroundGroup) {
            widget.get_effect('blur')?.set({
                radius: 80 * progress,
                brightness: 1 - 0.35 * progress,
            });
        }
    }

    _restore() {
        const dialog = this._dialog;
        if (!dialog)
            return;
        this._dialog = null;
        dialog._adjustment.disconnect(this._adjustmentId);
        dialog.disconnect(this._destroyId);
        dialog._clock.set_child_below_sibling(dialog._clock._time, dialog._clock._date);
        dialog._clock.translation_y = 0;
        dialog._promptBox.translation_y = 0;
        dialog.remove_style_class_name('zenova-lock');
        dialog._updateBackgroundEffects();
    }
}
