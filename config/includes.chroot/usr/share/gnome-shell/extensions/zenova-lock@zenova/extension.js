// Restyles GNOME Shell's lock screen to match Zenova's design. Checked against GNOME 48.
import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import St from 'gi://St';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {getDefault as getSystemActions} from 'resource:///org/gnome/shell/misc/systemActions.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

export default class ZenovaLock extends Extension {
    enable() {
        this._shieldId = Main.screenShield?.connect('active-changed', () => this._schedule());
        this._monitorId = Main.layoutManager.connect('monitors-changed', () => {
            this._restore();
            this._schedule();
        });
        this._schedule();
    }

    disable() {
        if (this._retry) GLib.source_remove(this._retry);
        this._retry = 0;
        if (this._monitorId) Main.layoutManager.disconnect(this._monitorId);
        if (this._shieldId)
            Main.screenShield.disconnect(this._shieldId);
        this._shieldId = 0;
        this._restore();
    }

    _schedule() {
        if (this._retry) GLib.source_remove(this._retry);
        let attempts = 0;
        this._retry = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 150, () => {
            if (!Main.screenShield?.active) {
                this._retry = 0;
                this._restore();
                return GLib.SOURCE_REMOVE;
            }
            if (Main.screenShield?._dialog?._clock && Main.screenShield._dialog._promptBox) {
                try { this._apply(); } catch (e) { logError(e, 'Zenova lock styling'); }
                this._retry = 0;
                return GLib.SOURCE_REMOVE;
            }
            if (++attempts >= 40) {
                this._retry = 0;
                return GLib.SOURCE_REMOVE;
            }
            return GLib.SOURCE_CONTINUE;
        });
    }

    _powerBtn(iconName, label, action) {
        const box = new St.BoxLayout({vertical: true, x_align: Clutter.ActorAlign.CENTER, style: 'spacing: 4px;'});
        const btn = new St.Button({
            style_class: 'zl-power-btn',
            child: new St.Icon({icon_name: iconName, icon_size: 18}),
            reactive: true,
        });
        btn.connect('clicked', action);
        box.add_child(btn);
        box.add_child(new St.Label({text: label, style_class: 'zl-power-label', x_align: Clutter.ActorAlign.CENTER}));
        return box;
    }

    _apply() {
        const dialog = Main.screenShield?._dialog;
        if (!dialog?._clock || !dialog._promptBox || !dialog._adjustment || !Main.layoutManager.primaryMonitor || dialog === this._dialog)
            return;
        this._restore();
        this._dialog = dialog;
        const height = Main.layoutManager.primaryMonitor.height;
        const width = Main.layoutManager.primaryMonitor.width;
        const clock = dialog._clock;
        clock.set_child_below_sibling(clock._date, clock._time);
        try {
            const path = GLib.build_filenamev([GLib.get_user_cache_dir(), 'zenova', 'calendar-agenda.json']);
            const [, bytes] = GLib.file_get_contents(path);
            const agenda = JSON.parse(new TextDecoder().decode(bytes));
            if (agenda.date === GLib.DateTime.new_now_local().format('%Y-%m-%d') && agenda.lock_title) {
                this._agendaLabel = new St.Label({text: agenda.lock_title.slice(0, 48),
                    style_class: 'zl-hint', x_align: Clutter.ActorAlign.CENTER});
                clock.add_child(this._agendaLabel);
            }
        } catch {}
        clock.translation_y = -Math.round(height * 0.20);
        dialog._promptBox.translation_y = Math.round(height * 0.24);
        dialog.add_style_class_name('zenova-lock');

        const actions = getSystemActions();
        this._switchBtn = new St.Button({
            style_class: 'zl-switch-pill',
            label: '⇄  Switch User',
            reactive: true,
        });
        this._switchBtn.connect('clicked', () => actions.activateSwitchUser());
        this._switchBtn.set_position(24, height - 62);
        dialog.add_child(this._switchBtn);

        this._powerBox = new St.BoxLayout({style_class: 'zl-power-row', reactive: true});
        this._powerBox.add_child(this._powerBtn('weather-clear-night-symbolic', 'Sleep', () => actions.activateSuspend()));
        this._powerBox.add_child(this._powerBtn('view-refresh-symbolic', 'Restart', () => actions.activateRestart()));
        this._powerBox.add_child(this._powerBtn('system-shutdown-symbolic', 'Shut Down', () => actions.activatePowerOff()));
        const [, pw] = this._powerBox.get_preferred_width(-1);
        this._powerBox.set_position(width - pw - 26, height - 80);
        dialog.add_child(this._powerBox);

        this._hintLabel = new St.Label({
            text: 'Unlock to continue',
            style_class: 'zl-hint',
            x_align: Clutter.ActorAlign.CENTER,
        });
        dialog._promptBox.add_child(this._hintLabel);

        this._adjustmentId = dialog._adjustment.connect('notify::value', () => this._blur());
        this._destroyId = dialog.connect('destroy', () => {
            this._dialog = null;
            this._switchBtn = this._powerBox = this._hintLabel = this._agendaLabel = null;
        });
        this._blur();
    }

    _blur() {
        const progress = this._dialog._adjustment.value;
        for (const widget of this._dialog._backgroundGroup) {
            widget.get_effect('blur')?.set({
                radius: 24 * progress,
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
        this._switchBtn?.destroy();
        this._powerBox?.destroy();
        this._hintLabel?.destroy();
        this._agendaLabel?.destroy();
        this._agendaLabel = null;
        this._switchBtn = this._powerBox = this._hintLabel = null;
        dialog._clock.set_child_below_sibling(dialog._clock._time, dialog._clock._date);
        dialog._clock.translation_y = 0;
        dialog._promptBox.translation_y = 0;
        dialog.remove_style_class_name('zenova-lock');
        dialog._updateBackgroundEffects();
    }
}
