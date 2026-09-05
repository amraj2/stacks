import GLib from 'gi://GLib';
import { Extension } from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

// Matches the Gio.Application id set by stacks/popup.py
// (com.stacks.folder-<stack-id>), which GTK4 uses as the Wayland
// xdg_toplevel app_id / wm_class.
const WM_CLASS_PREFIX = 'com.stacks.folder-';
const CLICK_GAP = 8;

export default class StacksPositionerExtension extends Extension {
    enable() {
        this._createdId = global.display.connect('window-created', (_display, window) => {
            // Capture the pointer now: this is where the dock icon was
            // clicked to spawn the window, and it's the anchor we want.
            // wm_class isn't populated yet at window-created time for
            // Wayland clients, so we can't filter until first-frame.
            const [clickX, clickY] = global.get_pointer();
            this._trackWindow(window, clickX, clickY);
        });
    }

    disable() {
        if (this._createdId) {
            global.display.disconnect(this._createdId);
            this._createdId = null;
        }
    }

    _trackWindow(window, clickX, clickY) {
        const actor = window.get_compositor_private();
        if (!actor)
            return;

        const signalId = actor.connect('first-frame', () => {
            actor.disconnect(signalId);

            const wmClass = window.get_wm_class() || '';
            if (!wmClass.startsWith(WM_CLASS_PREFIX))
                return;

            const place = () => {
                const rect = window.get_frame_rect();
                const monitorIndex = window.get_monitor();
                const workArea = Main.layoutManager.getWorkAreaForMonitor(monitorIndex);

                // Anchor above-centered on the click point (the dock
                // sits below it), clamped to stay on-screen.
                let x = Math.round(clickX - rect.width / 2);
                let y = Math.round(clickY - rect.height - CLICK_GAP);
                x = Math.max(workArea.x, Math.min(x, workArea.x + workArea.width - rect.width));
                y = Math.max(workArea.y, Math.min(y, workArea.y + workArea.height - rect.height));

                window.move_frame(false, x, y);
            };

            place();
            // Safety-net re-apply in case anything (e.g. a late size
            // negotiation) nudges it after the first placement.
            GLib.timeout_add(GLib.PRIORITY_DEFAULT, 150, () => {
                place();
                return GLib.SOURCE_REMOVE;
            });

            // Navigating into a subfolder can make the popup's content --
            // and so its window height -- grow well after this initial
            // placement (e.g. a short root listing vs. a long subfolder).
            // GTK grows the surface downward from its current top-left,
            // which without re-anchoring pushes the extra height behind
            // the dock instead of upward into free space. Re-run placement
            // on every later resize so the bottom edge stays pinned above
            // the click point.
            const sizeChangedId = window.connect('size-changed', place);
            window.connect('unmanaged', () => window.disconnect(sizeChangedId));
        });
    }
}
