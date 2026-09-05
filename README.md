# stacks

Docked folder stacks for Linux (Ubuntu/GNOME). Pin a folder to the Ubuntu
Dock; clicking it pops up its contents, similar to macOS Stacks.

![Dock icon with tooltip](screenshots/dock.png)

## How it works

The Ubuntu Dock only launches `.desktop` entries, so `stacks` generates one
per tracked folder and pins it via `gsettings`. Clicking the icon runs a
small GTK4 app that lists the folder's contents in a popup, with
click-to-descend into subfolders and a back button.

![Stack popup listing folder contents](screenshots/popup.png)

A companion GNOME Shell extension (`stacks-positioner`) anchors the popup at
the actual click position — captured via `global.get_pointer()`, which is
only available to privileged Shell code, not sandboxed Wayland clients —
instead of leaving it at Mutter's default (centered) placement.

A second extension (`stacks-menu`) adds a folder icon to the top bar with a
dropdown for managing stacks. Each stack is a submenu: "Add to Dock" pins
it, "Sort" switches between name (ascending/descending), date added, and
date created, and "Delete" removes it. "Add Folder…" picks a new folder
(via a native GTK4 folder chooser spawned as `stacks _pick-folder`) and
pins it to the dock in one step. Opening a stack itself happens from its
dock icon, not from this menu.

![Top-bar stacks menu](screenshots/top-bar-menu.png)

Right-clicking an entry in the popup opens a context menu with the usual
file-manager operations: open / open with…, cut, copy, move to…, copy
to…, rename, compress, set as background (images), email, move to the
Rubbish Bin, and properties. Entries can also be dragged out of the popup
onto the desktop or into other apps.

## Setup

### From the PPA

```bash
sudo add-apt-repository ppa:amrajbassi/stacks
sudo apt update
sudo apt install stacks
stacks setup
```

### From a .deb

Grab the `.deb` from the [releases page](https://github.com/amraj2/stacks/releases),
then:

```bash
sudo apt install ./stacks_*.deb
stacks setup
```

`stacks setup` enables the two bundled GNOME Shell extensions (apt's
postinst can't do this itself — it runs as root, with no access to your
login session's gsettings). If it reports anything newly enabled, **log
out and back in once** — GNOME Shell only discovers brand-new extension
UUIDs at session start. Re-running it later is harmless; it's a no-op once
the extensions are already enabled.

### From source

```bash
git clone https://github.com/amraj2/stacks.git
cd stacks
make install
```

(`make install` just runs `./install.sh`, which you can also run directly.)

This creates the venv with `--system-site-packages` (required so it can see
the system's GTK4 / PyGObject bindings, `python3-gi`, which aren't
pip-installable), installs the package into it, copies both GNOME Shell
extensions (`stacks-positioner`, `stacks-menu`) into place, and runs
`stacks setup` to enable them. Extension enabling is done by writing the
`enabled-extensions` gsettings key directly rather than via
`gnome-extensions enable`, since that command refuses UUIDs the running
Shell process hasn't scanned yet — writing the key up front means a
brand-new extension just activates itself the next time Shell starts, with
no command left to run afterward.

If this is the first time installing the extensions, **log out and back
in once** — GNOME Shell only discovers brand-new extension UUIDs at
session start. Re-running `install.sh` later (e.g. after a `git pull`) just
refreshes the files in place; no logout needed unless a new UUID is added.

Install the GTK4 layer-shell bindings (used automatically on wlroots
compositors like Sway/Hyprland; on GNOME/Mutter, which doesn't implement the
layer-shell protocol, the app falls back to a plain window and the
positioner extension handles placement instead):

```bash
sudo apt install -y gir1.2-gtk4layershell-1.0
```

Note for future development on the extension itself: GNOME Shell caches the
imported JS module for its entire process lifetime. Editing
`extension.js` and running `gnome-extensions disable`/`enable` does **not**
reload the code — only a fresh login (new Shell process) does.

## Usage

```bash
.venv/bin/stacks add ~/Downloads   # pins a Downloads stack to the dock
.venv/bin/stacks list              # show tracked folders
.venv/bin/stacks pin downloads     # (re)pin to the dock
.venv/bin/stacks sort downloads name_desc   # name_asc | name_desc | date_created | date_modified
.venv/bin/stacks rm downloads      # unpin and stop tracking
```

## Status

CLI management, dock pinning, click-to-browse popup, click-anchored
positioning, per-stack sort order, and a right-click context menu in the
popup (open/open with, cut/copy/move/rename, compress, set as background,
email, trash, properties) with drag-and-drop out of the popup. Removing a
stack also kills its running popup so it doesn't linger in the dock.

Not yet built: composite "stack" icons (folder + content thumbnails),
grid/fan display modes, live folder-change updates, packaging.
