# stacks

Docked folder stacks for Linux (Ubuntu/GNOME). Pin a folder to the Ubuntu
Dock; clicking it pops up its contents, similar to macOS Stacks.

## How it works

The Ubuntu Dock only launches `.desktop` entries, so `stacks` generates one
per tracked folder and pins it via `gsettings`. Clicking the icon runs a
small GTK4 app that lists the folder's contents in a popup, with
click-to-descend into subfolders and a back button.

A companion GNOME Shell extension (`stacks-positioner`) anchors the popup at
the actual click position — captured via `global.get_pointer()`, which is
only available to privileged Shell code, not sandboxed Wayland clients —
instead of leaving it at Mutter's default (centered) placement.

A second extension (`stacks-menu`) adds a folder icon to the top bar with a
dropdown for managing stacks: click a stack to open it, click the × to
remove it, or "Add Folder…" to pick a new one (via a native GTK4 folder
chooser spawned as `stacks _pick-folder`) and pin it to the dock in one
step.

## Setup

```bash
python3 -m venv --system-site-packages .venv
.venv/bin/python -m pip install -e .
```

`--system-site-packages` is required so the venv can see the system's GTK4 /
PyGObject bindings (`python3-gi`), which aren't pip-installable.

Install the GTK4 layer-shell bindings (used automatically on wlroots
compositors like Sway/Hyprland; on GNOME/Mutter, which doesn't implement the
layer-shell protocol, the app falls back to a plain window and the
positioner extension below handles placement instead):

```bash
sudo apt install -y gir1.2-gtk4layershell-1.0
```

Install and enable the positioner and menu extensions:

```bash
for ext in stacks-positioner stacks-menu; do
  cp -r "extensions/$ext@stacks.local" ~/.local/share/gnome-shell/extensions/
done
```

Then **log out and back in** (GNOME Shell only discovers brand-new extension
UUIDs at session start — this is a one-time step per machine), and run:

```bash
gnome-extensions enable stacks-positioner@stacks.local
gnome-extensions enable stacks-menu@stacks.local
```

Note for future development on the extension itself: GNOME Shell caches the
imported JS module for its entire process lifetime. Editing
`extension.js` and running `gnome-extensions disable`/`enable` does **not**
reload the code — only a fresh login (new Shell process) does.

## Usage

```bash
.venv/bin/stacks add ~/Downloads   # pins a Downloads stack to the dock
.venv/bin/stacks list              # show tracked folders
.venv/bin/stacks rm downloads      # unpin and stop tracking
```

## Status

MVP: CLI management, dock pinning, click-to-browse popup, click-anchored
positioning. Not yet built: composite "stack" icons (folder + content
thumbnails), grid/fan display modes, live folder-change updates, packaging.
