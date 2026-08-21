"""Native folder-picker dialog used by the top-bar menu's "Add Folder..." action.

Run as `stacks _pick-folder`; prints a JSON result line to stdout so a
non-Python caller (the stacks-menu GNOME Shell extension) can consume it
without needing GObject introspection itself.
"""

import json

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, GLib  # noqa: E402

from . import config, dock


def pick_and_add() -> int:
    result = {"ok": False, "cancelled": True}
    loop = GLib.MainLoop()

    def on_response(dialog, response):
        nonlocal result
        if response == Gtk.ResponseType.ACCEPT:
            gfile = dialog.get_file()
            path = gfile.get_path() if gfile else None
            if path is None:
                result = {"ok": False, "error": "no folder selected"}
            else:
                try:
                    stack = config.add(path)
                    dock.write_desktop_entry(stack)
                    pinned = dock.pin_to_dock(stack.id)
                    result = {
                        "ok": True,
                        "id": stack.id,
                        "name": stack.name,
                        "path": stack.path,
                        "pinned": pinned,
                    }
                except (NotADirectoryError, ValueError) as e:
                    result = {"ok": False, "error": str(e)}
        else:
            result = {"ok": False, "cancelled": True}
        dialog.destroy()
        loop.quit()

    dialog = Gtk.FileChooserNative.new(
        "Add Folder to Stacks", None, Gtk.FileChooserAction.SELECT_FOLDER, "_Add", "_Cancel"
    )
    dialog.connect("response", on_response)
    dialog.show()
    loop.run()

    print(json.dumps(result))
    return 0 if result.get("ok") else 1
