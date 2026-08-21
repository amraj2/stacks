"""GTK4 popup that shows a stack's folder contents when its dock icon is clicked."""

import os
import sys
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402

try:
    gi.require_version("Gtk4LayerShell", "1.0")
    from gi.repository import Gtk4LayerShell as LayerShell  # noqa: E402

    HAS_LAYER_SHELL = True
except (ValueError, ImportError):
    HAS_LAYER_SHELL = False

# Mutter (GNOME's compositor, used by Ubuntu) does not implement the
# wlr-layer-shell protocol that gtk4-layer-shell needs -- the library
# imports fine, but the surface silently never maps. Layer-shell only
# works on wlroots compositors (Sway, Hyprland, ...), so skip it on GNOME
# even when the binding is installed.
USE_LAYER_SHELL = HAS_LAYER_SHELL and "GNOME" not in os.environ.get("XDG_CURRENT_DESKTOP", "").upper()

from . import config  # noqa: E402


def _icon_for_file(path: Path) -> str:
    gfile = Gio.File.new_for_path(str(path))
    try:
        info = gfile.query_info("standard::icon", Gio.FileQueryInfoFlags.NONE, None)
        icon = info.get_icon()
        if isinstance(icon, Gio.ThemedIcon):
            names = icon.get_names()
            if names:
                return names[0]
    except GLib.Error:
        pass
    return "text-x-generic"


class StackWindow(Gtk.ApplicationWindow):
    def __init__(self, app: "StackApp", stack: config.Stack):
        super().__init__(application=app, title=f"stacks: {stack.name}")
        self.stack_entry = stack
        self.root_dir = Path(stack.path)
        self.current_dir = self.root_dir

        self.set_default_size(320, 420)
        self.set_decorated(not USE_LAYER_SHELL)

        if USE_LAYER_SHELL:
            LayerShell.init_for_window(self)
            LayerShell.set_layer(self, LayerShell.Layer.TOP)
            LayerShell.set_anchor(self, LayerShell.Edge.BOTTOM, True)
            LayerShell.set_anchor(self, LayerShell.Edge.LEFT, True)
            LayerShell.set_margin(self, LayerShell.Edge.BOTTOM, 70)
            LayerShell.set_margin(self, LayerShell.Edge.LEFT, 12)
            LayerShell.set_keyboard_mode(self, LayerShell.KeyboardMode.ON_DEMAND)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.set_child(root)

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        header.set_margin_top(8)
        header.set_margin_bottom(4)
        header.set_margin_start(8)
        header.set_margin_end(8)

        self.back_btn = Gtk.Button.new_from_icon_name("go-previous-symbolic")
        self.back_btn.set_sensitive(False)
        self.back_btn.connect("clicked", self._on_back)
        header.append(self.back_btn)

        self.path_label = Gtk.Label(label=stack.name, xalign=0, hexpand=True)
        self.path_label.add_css_class("heading")
        header.append(self.path_label)
        root.append(header)
        root.append(Gtk.Separator())

        scroller = Gtk.ScrolledWindow(vexpand=True)
        self.listbox = Gtk.ListBox()
        self.listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        self.listbox.connect("row-activated", self._on_row_activated)
        scroller.set_child(self.listbox)
        root.append(scroller)

        key_controller = Gtk.EventControllerKey()
        key_controller.connect("key-pressed", self._on_key)
        self.add_controller(key_controller)

        self._populate(self.root_dir)

    def _on_key(self, _controller, keyval, _keycode, _state):
        if keyval == Gdk.KEY_Escape:
            self.close()
            return True
        return False

    def _populate(self, directory: Path) -> None:
        self.current_dir = directory
        label = self.stack_entry.name if directory == self.root_dir else directory.name
        self.path_label.set_label(label)
        self.back_btn.set_sensitive(directory != self.root_dir)

        child = self.listbox.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self.listbox.remove(child)
            child = nxt

        try:
            entries = sorted(directory.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))
        except (PermissionError, FileNotFoundError):
            entries = []

        if not entries:
            row = Gtk.ListBoxRow(selectable=False, activatable=False)
            empty_label = Gtk.Label(label="(empty)", xalign=0)
            empty_label.set_margin_top(12)
            empty_label.set_margin_bottom(12)
            empty_label.set_margin_start(8)
            row.set_child(empty_label)
            self.listbox.append(row)
            return

        for entry_path in entries:
            row = Gtk.ListBoxRow()
            row.stacks_path = entry_path
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            box.set_margin_top(6)
            box.set_margin_bottom(6)
            box.set_margin_start(8)
            box.set_margin_end(8)
            icon_name = "folder" if entry_path.is_dir() else _icon_for_file(entry_path)
            box.append(Gtk.Image.new_from_icon_name(icon_name))
            item_label = Gtk.Label(label=entry_path.name, xalign=0, hexpand=True)
            item_label.set_ellipsize(3)  # Pango.EllipsizeMode.END
            box.append(item_label)
            row.set_child(box)
            self.listbox.append(row)

    def _on_row_activated(self, _listbox, row):
        target = getattr(row, "stacks_path", None)
        if target is None:
            return
        if target.is_dir():
            self._populate(target)
        else:
            Gio.AppInfo.launch_default_for_uri(target.as_uri(), None)
            self.close()

    def _on_back(self, _button):
        if self.current_dir != self.root_dir:
            self._populate(self.current_dir.parent)


class StackApp(Gtk.Application):
    def __init__(self, stack: config.Stack):
        super().__init__(
            application_id=f"com.stacks.folder-{stack.id}",
            flags=Gio.ApplicationFlags.FLAGS_NONE,
        )
        self.stack_entry = stack
        self.window: StackWindow | None = None

    def do_activate(self) -> None:
        if self.window is None:
            self.window = StackWindow(self, self.stack_entry)
        self.window.present()


def run(stack_id: str) -> int:
    stacks = config.load()
    stack = config.find_by_id(stacks, stack_id)
    if stack is None:
        print(f"error: no stack '{stack_id}' configured (see: stacks list)", file=sys.stderr)
        return 1
    app = StackApp(stack)
    # Passing None makes GApplication re-parse sys.argv (still "popup <id>"
    # from the CLI), which it treats as files to open instead of activating.
    return app.run([])
