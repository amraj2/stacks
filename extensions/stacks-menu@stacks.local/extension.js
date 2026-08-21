import GObject from 'gi://GObject';
import St from 'gi://St';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

import { Extension } from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';

const BUY_ME_A_COFFEE_URL = 'https://www.buymeacoffee.com/amraj';

// Matches stacks/config.py's CONFIG_FILE.
const CONFIG_DIR = GLib.build_filenamev([GLib.get_home_dir(), '.config', 'stacks']);
const CONFIG_PATH = GLib.build_filenamev([CONFIG_DIR, 'stacks.json']);

// Mirrors dock.py's _python_executable() fallback: prefer a `stacks` on
// PATH, otherwise fall back to this repo's venv (single-machine tool, same
// assumption the rest of the project already makes).
const FALLBACK_BIN = GLib.build_filenamev(
    [GLib.get_home_dir(), 'Projects', 'stacks', '.venv', 'bin', 'stacks']);

function stacksBin() {
    const onPath = GLib.find_program_in_path('stacks');
    if (onPath)
        return onPath;
    if (GLib.file_test(FALLBACK_BIN, GLib.FileTest.IS_EXECUTABLE))
        return FALLBACK_BIN;
    return null;
}

function loadStacks() {
    if (!GLib.file_test(CONFIG_PATH, GLib.FileTest.EXISTS))
        return [];
    try {
        const [ok, contents] = GLib.file_get_contents(CONFIG_PATH);
        if (!ok)
            return [];
        const data = JSON.parse(new TextDecoder('utf-8').decode(contents));
        return data.stacks ?? [];
    } catch (e) {
        return [];
    }
}

const SORT_MODES = [
    ['name_asc', 'Ascending'],
    ['name_desc', 'Descending'],
    ['date_modified', 'Date Added'],
    ['date_created', 'Date Created'],
];

const StackMenuItem = GObject.registerClass(
class StackMenuItem extends PopupMenu.PopupSubMenuMenuItem {
    _init(stack, callbacks) {
        super._init(stack.name, true);
        this.icon.icon_name = 'folder-symbolic';
        this._stack = stack;

        const pinItem = new PopupMenu.PopupMenuItem('Add to Dock');
        pinItem.connect('activate', () => callbacks.onPin(stack));
        this.menu.addMenuItem(pinItem);

        this.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem('Sort'));
        for (const [mode, label] of SORT_MODES) {
            const modeItem = new PopupMenu.PopupMenuItem(label);
            modeItem.setOrnament(mode === (stack.sort ?? 'name_asc')
                ? PopupMenu.Ornament.DOT : PopupMenu.Ornament.NONE);
            modeItem.connect('activate', () => callbacks.onSort(stack, mode));
            this.menu.addMenuItem(modeItem);
        }

        this.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
        const deleteItem = new PopupMenu.PopupMenuItem('Delete');
        deleteItem.connect('activate', () => callbacks.onDelete(stack));
        this.menu.addMenuItem(deleteItem);
    }
});

export default class StacksMenuExtension extends Extension {
    enable() {
        this._indicator = new PanelMenu.Button(0.0, 'Stacks', false);
        this._indicator.add_child(new St.Icon({ icon_name: 'folder-symbolic', style_class: 'system-status-icon' }));
        Main.panel.addToStatusArea(this.uuid, this._indicator);

        this._menu = this._indicator.menu;
        this._monitor = null;
        this._monitorChangedId = null;

        this._rebuildMenu();
        this._ensureMonitor();
    }

    disable() {
        if (this._monitor) {
            this._monitor.disconnect(this._monitorChangedId);
            this._monitor.cancel();
            this._monitor = null;
            this._monitorChangedId = null;
        }
        this._indicator?.destroy();
        this._indicator = null;
        this._menu = null;
    }

    _ensureMonitor() {
        if (this._monitor || !GLib.file_test(CONFIG_DIR, GLib.FileTest.IS_DIR))
            return;
        const dir = Gio.File.new_for_path(CONFIG_DIR);
        this._monitor = dir.monitor_directory(Gio.FileMonitorFlags.NONE, null);
        this._monitorChangedId = this._monitor.connect('changed', () => this._rebuildMenu());
    }

    _rebuildMenu() {
        if (!this._menu)
            return;
        this._menu.removeAll();

        const stacks = loadStacks();
        if (stacks.length === 0) {
            this._menu.addMenuItem(new PopupMenu.PopupMenuItem('No stacks yet', { reactive: false }));
        } else {
            for (const stack of stacks) {
                this._menu.addMenuItem(new StackMenuItem(stack, {
                    onPin: s => this._pinStack(s),
                    onSort: (s, mode) => this._setSort(s, mode),
                    onDelete: s => this._removeStack(s),
                }));
            }
        }

        this._menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
        const addItem = new PopupMenu.PopupMenuItem('Add Folder…');
        addItem.connect('activate', () => this._addFolder());
        this._menu.addMenuItem(addItem);

        this._menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
        const coffeeItem = new PopupMenu.PopupMenuItem('Buy Me a Coffee ☕');
        coffeeItem.connect('activate', () => this._openCoffeeLink());
        this._menu.addMenuItem(coffeeItem);
    }

    _pinStack(stack) {
        const bin = stacksBin();
        if (!bin) {
            this._notifyError('stacks command not found');
            return;
        }
        try {
            const proc = Gio.Subprocess.new([bin, 'pin', stack.id], Gio.SubprocessFlags.NONE);
            proc.wait_check_async(null, (p, res) => {
                try {
                    p.wait_check_finish(res);
                } catch (e) {
                    this._notifyError(`Pin failed: ${e.message}`);
                }
            });
        } catch (e) {
            this._notifyError(`Pin failed: ${e.message}`);
        }
    }

    _removeStack(stack) {
        const bin = stacksBin();
        if (!bin) {
            this._notifyError('stacks command not found');
            return;
        }
        try {
            const proc = Gio.Subprocess.new([bin, 'rm', stack.id], Gio.SubprocessFlags.NONE);
            proc.wait_check_async(null, (p, res) => {
                try {
                    p.wait_check_finish(res);
                } catch (e) {
                    this._notifyError(`Remove failed: ${e.message}`);
                }
                this._rebuildMenu();
            });
        } catch (e) {
            this._notifyError(`Remove failed: ${e.message}`);
        }
    }

    _setSort(stack, mode) {
        const bin = stacksBin();
        if (!bin) {
            this._notifyError('stacks command not found');
            return;
        }
        try {
            const proc = Gio.Subprocess.new([bin, 'sort', stack.id, mode], Gio.SubprocessFlags.NONE);
            proc.wait_check_async(null, (p, res) => {
                try {
                    p.wait_check_finish(res);
                } catch (e) {
                    this._notifyError(`Sort failed: ${e.message}`);
                }
                this._rebuildMenu();
            });
        } catch (e) {
            this._notifyError(`Sort failed: ${e.message}`);
        }
    }

    _addFolder() {
        const bin = stacksBin();
        if (!bin) {
            this._notifyError('stacks command not found');
            return;
        }
        try {
            const proc = Gio.Subprocess.new([bin, '_pick-folder'], Gio.SubprocessFlags.STDOUT_PIPE);
            proc.communicate_utf8_async(null, null, (p, res) => {
                let stdout;
                try {
                    [, stdout] = p.communicate_utf8_finish(res);
                } catch (e) {
                    this._notifyError(`Add failed: ${e.message}`);
                    return;
                }
                this._ensureMonitor();
                try {
                    const result = JSON.parse(stdout.trim());
                    if (result.ok)
                        this._rebuildMenu();
                    else if (!result.cancelled)
                        this._notifyError(result.error || 'Add failed');
                } catch (e) {
                    this._notifyError('Add failed: bad response');
                }
            });
        } catch (e) {
            this._notifyError(`Add failed: ${e.message}`);
        }
    }

    _openCoffeeLink() {
        try {
            Gio.AppInfo.launch_default_for_uri(BUY_ME_A_COFFEE_URL, null);
        } catch (e) {
            this._notifyError(`Couldn't open link: ${e.message}`);
        }
    }

    _notifyError(message) {
        Main.notify('Stacks', message);
    }
}
