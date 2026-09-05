"""GTK4 popup that shows a stack's folder contents when its dock icon is clicked."""

import os
import shutil
import socket
import stat as stat_module
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio, GLib, GObject, Gtk  # noqa: E402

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


def _ipc_dir() -> Path:
    base = os.environ.get("XDG_RUNTIME_DIR")
    d = Path(base) / "stacks" if base else Path.home() / ".cache" / "stacks"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _ipc_socket_path(stack_id: str) -> Path:
    return _ipc_dir() / f"popup-{stack_id}.sock"


def _unique_dest(directory: Path, name: str) -> Path:
    dest = directory / name
    if not dest.exists():
        return dest
    stem = Path(name).stem
    suffix = Path(name).suffix
    n = 1
    while True:
        candidate = directory / f"{stem} ({n}){suffix}"
        if not candidate.exists():
            return candidate
        n += 1


def _monitor_height(fallback: int = 1080) -> int:
    display = Gdk.Display.get_default()
    if display is None:
        return fallback
    monitors = display.get_monitors()
    if monitors.get_n_items() == 0:
        return fallback
    return monitors.get_item(0).get_geometry().height


def _format_size(num_bytes: int) -> str:
    size = float(num_bytes)
    for unit in ("bytes", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{int(size)} {unit}" if unit == "bytes" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def _sorted_entries(directory: Path, mode: str) -> list[Path]:
    try:
        entries = list(directory.iterdir())
    except (PermissionError, FileNotFoundError):
        return []

    dirs = [p for p in entries if p.is_dir()]
    files = [p for p in entries if not p.is_dir()]

    def name_key(p: Path) -> str:
        return p.name.lower()

    def ctime_key(p: Path) -> float:
        try:
            return p.stat().st_ctime
        except OSError:
            return 0.0

    def mtime_key(p: Path) -> float:
        try:
            return p.stat().st_mtime
        except OSError:
            return 0.0

    # Folders are always grouped first (regardless of sort mode); the chosen
    # mode only orders entries within each group. Date modes sort oldest ->
    # newest so the newest item lands at the bottom of the list -- the
    # popup opens scrolled to the bottom for these modes (see
    # BOTTOM_WEIGHTED_SORTS) so the newest item is what's immediately
    # visible.
    if mode == "name_desc":
        dirs.sort(key=name_key, reverse=True)
        files.sort(key=name_key, reverse=True)
    elif mode == "date_created":
        dirs.sort(key=ctime_key)
        files.sort(key=ctime_key)
    elif mode == "date_modified":
        dirs.sort(key=mtime_key)
        files.sort(key=mtime_key)
    else:
        dirs.sort(key=name_key)
        files.sort(key=name_key)

    return dirs + files


# Sort modes whose newest/most-relevant entry lands at the end of the list
# (see _sorted_entries) -- the popup opens scrolled to the bottom for these
# so that entry is visible without scrolling, rather than the alphabetically
# top-down modes where starting at the top matches reading order.
BOTTOM_WEIGHTED_SORTS = {"date_created", "date_modified"}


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

        # Height tracks content: a short listing shrinks the window to fit,
        # a long one is capped at half the monitor height and scrolls.
        self._max_list_height = max(_monitor_height() // 2 - 60, 100)
        self.set_default_size(320, -1)
        self.set_decorated(False)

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
        self.back_btn.add_css_class("flat")
        self.back_btn.add_css_class("circular")
        self.back_btn.set_sensitive(False)
        self.back_btn.connect("clicked", self._on_back)
        header.append(self.back_btn)

        self.path_label = Gtk.Label(label=stack.name, xalign=0, hexpand=True)
        self.path_label.add_css_class("heading")
        header.append(self.path_label)
        root.append(header)
        root.append(Gtk.Separator())

        self.scroller = Gtk.ScrolledWindow(vexpand=True)
        self.scroller.set_propagate_natural_height(True)
        self.scroller.set_max_content_height(self._max_list_height)
        self.listbox = Gtk.ListBox()
        self.listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        self.listbox.connect("row-activated", self._on_row_activated)
        self.scroller.set_child(self.listbox)
        root.append(self.scroller)

        key_controller = Gtk.EventControllerKey()
        key_controller.connect("key-pressed", self._on_key)
        self.add_controller(key_controller)

        popup_bg = "alpha(#1e1e1e, 0.85)"
        css = Gtk.CssProvider()
        css.load_from_string(
            f"""
            window.stacks-popup {{
                background-color: {popup_bg};
                border-radius: 12px;
                color: white;
            }}
            window.stacks-popup list,
            window.stacks-popup scrolledwindow,
            window.stacks-popup scrolledwindow > viewport {{
                background-color: transparent;
            }}
            window.stacks-popup label {{
                color: white;
            }}
            window.stacks-popup button.flat {{
                color: white;
                background-color: transparent;
            }}
            window.stacks-popup button.flat:hover {{
                background-color: alpha(#ffffff, 0.12);
            }}
            window.stacks-popup button.flat:active {{
                background-color: alpha(#ffffff, 0.2);
            }}
            window.stacks-popup button.flat:disabled {{
                color: alpha(#ffffff, 0.3);
            }}
            box.stacks-drop-active {{ background-color: alpha(@accent_color, 0.15); }}
            """
        )
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
        self.add_css_class("stacks-popup")
        self._drop_zone = root

        drop_target = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY | Gdk.DragAction.MOVE)
        drop_target.connect("drop", self._on_drop)
        drop_target.connect("enter", self._on_drop_motion)
        drop_target.connect("motion", self._on_drop_motion)
        drop_target.connect("leave", self._on_drop_leave)
        root.add_controller(drop_target)

        # Dash-to-Dock's "minimize" click-action doesn't reliably minimize this
        # undecorated window through a single consistent WM signal -- it either
        # kills and relaunches the process (which naturally resets to root_dir
        # on the fresh instance) or just toggles focus without a real
        # minimize/unminimize. "is-active" is the one signal that fires
        # consistently on every such interaction, so treat regaining focus
        # after losing it as the "restore" event to reset on.
        self._was_active = False
        self.connect("notify::is-active", self._on_active_changed)

        # Live-updates the listing when files are added/removed/renamed
        # from outside the popup (a file manager, another app, a terminal
        # `cp`). Re-armed for whatever directory is currently shown -- see
        # _watch_directory, called from _populate.
        self._dir_monitor: Gio.FileMonitor | None = None

        # GTK4 exposes a real minimized state via the surface (Gdk.Toplevel's
        # "state" gains MINIMIZED once mapped), unlike the old is-active-only
        # detection above. Dash-to-Dock's "minimize" click-action drives this
        # directly, so on Wayland/Mutter the window would otherwise sit
        # minimized -- still mapped, still shown as a card in the Activities
        # overview/expose view. Hide it outright instead, the same way the
        # cross-popup IPC "hide" message does, so there's nothing left for
        # the overview to display.
        self.connect("realize", self._on_realize)

        self._populate(self.root_dir)

    def _on_realize(self, _widget):
        surface = self.get_surface()
        if isinstance(surface, Gdk.Toplevel):
            surface.connect("notify::state", self._on_surface_state_changed)

    def _on_surface_state_changed(self, surface, _pspec):
        if surface.get_state() & Gdk.ToplevelState.MINIMIZED:
            # Don't unmap from inside the surface's own state-change
            # notification -- defer a tick so GTK finishes this transition.
            GLib.idle_add(self.set_visible, False)

    def _on_active_changed(self, _window, _pspec):
        active = self.is_active()
        if active and not self._was_active and self.current_dir != self.root_dir:
            self._populate(self.root_dir)
        self._was_active = active

    def _on_key(self, _controller, keyval, _keycode, _state):
        if keyval == Gdk.KEY_Escape:
            self.close()
            return True
        return False

    def _on_drop_motion(self, drop_target, _x, _y):
        self._drop_zone.add_css_class("stacks-drop-active")
        shift = bool(drop_target.get_current_event_state() & Gdk.ModifierType.SHIFT_MASK)
        return Gdk.DragAction.MOVE if shift else Gdk.DragAction.COPY

    def _on_drop_leave(self, _drop_target):
        self._drop_zone.remove_css_class("stacks-drop-active")

    def _on_drop(self, drop_target, value, _x, _y):
        self._drop_zone.remove_css_class("stacks-drop-active")
        move = bool(drop_target.get_current_event_state() & Gdk.ModifierType.SHIFT_MASK)
        imported_any = False
        errors = []
        for gfile in value.get_files():
            src_path_str = gfile.get_path()
            if src_path_str is None:
                errors.append(f"{gfile.get_uri()}: not a local file")
                continue
            src_path = Path(src_path_str)
            dest_path = _unique_dest(self.current_dir, src_path.name)
            try:
                if move:
                    shutil.move(str(src_path), str(dest_path))
                elif src_path.is_dir():
                    shutil.copytree(src_path, dest_path)
                else:
                    shutil.copy2(src_path, dest_path)
                imported_any = True
            except OSError as exc:
                errors.append(f"{src_path.name}: {exc}")
        if imported_any:
            self._populate(self.current_dir)
        for error in errors:
            print(f"stacks: {error}", file=sys.stderr)
        return imported_any or not errors

    def _watch_directory(self, directory: Path) -> None:
        if self._dir_monitor is not None:
            self._dir_monitor.cancel()
            self._dir_monitor = None
        gfile = Gio.File.new_for_path(str(directory))
        try:
            monitor = gfile.monitor_directory(Gio.FileMonitorFlags.NONE, None)
        except GLib.Error as exc:
            print(f"stacks: {exc}", file=sys.stderr)
            return
        monitor.connect("changed", self._on_dir_changed)
        self._dir_monitor = monitor

    # Events worth a repaint. Plain CHANGED is excluded because it fires
    # repeatedly while a file is still being written; GFileMonitor coalesces
    # those into a single CHANGES_DONE_HINT once the write settles, which is
    # what we act on instead.
    _REFRESH_EVENTS = frozenset(
        {
            Gio.FileMonitorEvent.CREATED,
            Gio.FileMonitorEvent.DELETED,
            Gio.FileMonitorEvent.MOVED_IN,
            Gio.FileMonitorEvent.MOVED_OUT,
            Gio.FileMonitorEvent.RENAMED,
            Gio.FileMonitorEvent.CHANGES_DONE_HINT,
        }
    )

    def _on_dir_changed(self, _monitor, _file, _other_file, event_type):
        if event_type in self._REFRESH_EVENTS:
            self._populate(self.current_dir)

    def _populate(self, directory: Path) -> None:
        self.current_dir = directory
        self._watch_directory(directory)
        label = self.stack_entry.name if directory == self.root_dir else directory.name
        self.path_label.set_label(label)
        self.back_btn.set_sensitive(directory != self.root_dir)

        child = self.listbox.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self.listbox.remove(child)
            child = nxt

        entries = _sorted_entries(directory, self.stack_entry.sort)

        if not entries:
            row = Gtk.ListBoxRow(selectable=False, activatable=False)
            empty_label = Gtk.Label(label="(empty)", xalign=0)
            empty_label.set_margin_top(12)
            empty_label.set_margin_bottom(12)
            empty_label.set_margin_start(8)
            row.set_child(empty_label)
            self.listbox.append(row)
        else:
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

                drag_source = Gtk.DragSource()
                drag_source.set_actions(Gdk.DragAction.COPY | Gdk.DragAction.MOVE)
                drag_source.connect("prepare", self._on_drag_prepare, entry_path)
                drag_source.connect("drag-begin", self._on_drag_begin)
                drag_source.connect("drag-end", self._on_drag_end, entry_path)
                box.add_controller(drag_source)

                right_click = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
                right_click.connect("pressed", self._on_row_right_click, entry_path)
                box.add_controller(right_click)

                self.listbox.append(row)

            if self.stack_entry.sort in BOTTOM_WEIGHTED_SORTS:
                self._scroll_to_bottom()

        # _populate() rebuilds rows in place on the already-mapped window
        # (see _activate_entry) rather than opening a fresh one. GTK does
        # not renegotiate an already-shown toplevel's surface size just
        # because a descendant's rows changed -- queue_resize() alone is a
        # no-op here (verified: the surface stays frozen at its original
        # size). Measuring the content's natural height ourselves and
        # passing it to set_default_size() is what actually makes the
        # surface grow or shrink to fit the new listing (capped at
        # _max_list_height via the scroller's max-content-height).
        _, natural_height, _, _ = self.get_child().measure(Gtk.Orientation.VERTICAL, -1)
        self.set_default_size(320, natural_height)

    def _scroll_to_bottom(self) -> None:
        adjustment = self.scroller.get_vadjustment()

        # The adjustment's upper bound isn't updated until GTK processes the
        # resize triggered by the rows just appended, so jumping to it here
        # would use the stale (pre-population) value. Defer one main-loop
        # turn so the scroller has settled on its new content size first.
        def _jump():
            adjustment.set_value(adjustment.get_upper() - adjustment.get_page_size())
            return GLib.SOURCE_REMOVE

        GLib.idle_add(_jump)

    def _on_row_activated(self, _listbox, row):
        target = getattr(row, "stacks_path", None)
        if target is None:
            return
        self._activate_entry(target)

    def _activate_entry(self, path: Path) -> None:
        if path.is_dir():
            self._populate(path)
        else:
            Gio.AppInfo.launch_default_for_uri(path.as_uri(), None)
            self.close()

    def _on_back(self, _button):
        if self.current_dir != self.root_dir:
            self._populate(self.current_dir.parent)

    def _on_drag_prepare(self, source, _x, _y, entry_path):
        shift = bool(source.get_current_event_state() & Gdk.ModifierType.SHIFT_MASK)
        source.set_actions(Gdk.DragAction.MOVE if shift else Gdk.DragAction.COPY)
        gfile = Gio.File.new_for_path(str(entry_path))
        file_list = Gdk.FileList.new_from_list([gfile])
        value = GObject.Value(Gdk.FileList, file_list)
        return Gdk.ContentProvider.new_for_value(value)

    def _on_drag_begin(self, source, _drag):
        widget = source.get_widget()
        source.set_icon(Gtk.WidgetPaintable.new(widget), 0, 0)

    def _on_drag_end(self, _source, _drag, delete_data, entry_path):
        if not delete_data:
            return
        try:
            if entry_path.is_dir():
                shutil.rmtree(entry_path)
            else:
                entry_path.unlink()
        except OSError as exc:
            print(f"stacks: {exc}", file=sys.stderr)
        if entry_path.parent == self.current_dir:
            self._populate(self.current_dir)

    # -- Context menu ----------------------------------------------------

    def _on_row_right_click(self, gesture, _n_press, x, y, entry_path):
        widget = gesture.get_widget()
        menu = self._build_context_menu(entry_path)
        menu.set_parent(widget)
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = int(x), int(y), 1, 1
        menu.set_pointing_to(rect)
        menu.popup()

    def _build_context_menu(self, entry_path: Path) -> Gtk.Popover:
        popover = Gtk.Popover()
        popover.set_has_arrow(False)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        box.set_margin_top(4)
        box.set_margin_bottom(4)
        box.set_margin_start(4)
        box.set_margin_end(4)
        popover.set_child(box)

        def add_item(label, handler, sensitive=True):
            btn = Gtk.Button(label=label)
            btn.set_has_frame(False)
            child = btn.get_child()
            if isinstance(child, Gtk.Label):
                child.set_xalign(0)
            btn.set_sensitive(sensitive)
            if sensitive:
                btn.connect("clicked", lambda _b: (popover.popdown(), handler()))
            box.append(btn)

        def add_separator():
            box.append(Gtk.Separator())

        is_dir = entry_path.is_dir()
        content_type = None
        if not is_dir:
            content_type, _uncertain = Gio.content_type_guess(str(entry_path), None)

        if is_dir:
            add_item("Open", lambda: self._activate_entry(entry_path))
        else:
            app = Gio.AppInfo.get_default_for_type(content_type, False) if content_type else None
            open_label = f"Open With {app.get_name()}" if app else "Open"
            add_item(open_label, lambda: self._activate_entry(entry_path))
            add_item("Open With…", lambda: self._show_open_with_dialog(entry_path))

        add_separator()
        add_item("Cut", lambda: self._clipboard_set(entry_path, cut=True))
        add_item("Copy", lambda: self._clipboard_set(entry_path, cut=False))
        add_item("Move to…", lambda: self._show_move_or_copy_dialog(entry_path, move=True))
        add_item("Copy to…", lambda: self._show_move_or_copy_dialog(entry_path, move=False))

        add_separator()
        add_item("Rename…", lambda: self._show_rename_dialog(entry_path))
        add_item("Compress…", lambda: self._compress_entry(entry_path))
        can_set_background = bool(content_type) and content_type.startswith("image/") and self._has_background_schema()
        add_item("Set as Background…", lambda: self._set_as_background(entry_path), sensitive=can_set_background)
        add_item("Email…", lambda: self._email_entry(entry_path))

        add_separator()
        add_item("Move to the Rubbish Bin", lambda: self._trash_entry(entry_path))

        add_separator()
        add_item("Properties", lambda: self._show_properties_dialog(entry_path))

        return popover

    def _show_open_with_dialog(self, path: Path) -> None:
        dialog = Gtk.AppChooserDialog.new(self, Gtk.DialogFlags.MODAL, Gio.File.new_for_path(str(path)))
        dialog.connect("response", self._on_open_with_response, path)
        self._active_dialog = dialog
        dialog.show()

    def _on_open_with_response(self, dialog, response, path):
        if response == Gtk.ResponseType.OK:
            app_info = dialog.get_app_info()
            if app_info is not None:
                app_info.launch([Gio.File.new_for_path(str(path))], None)
                self.close()
        dialog.destroy()
        self._active_dialog = None

    def _clipboard_set(self, path: Path, cut: bool) -> None:
        uri = Gio.File.new_for_path(str(path)).get_uri()
        payload = ("cut" if cut else "copy") + "\n" + uri + "\n"
        content_bytes = GLib.Bytes.new(payload.encode("utf-8"))
        provider = Gdk.ContentProvider.new_for_bytes("x-special/gnome-copied-files", content_bytes)
        self.get_clipboard().set_content(provider)

    def _show_move_or_copy_dialog(self, path: Path, move: bool) -> None:
        title = "Move to" if move else "Copy to"
        dialog = Gtk.FileChooserNative.new(title, self, Gtk.FileChooserAction.SELECT_FOLDER, "_Select", "_Cancel")
        dialog.connect("response", self._on_move_or_copy_response, path, move)
        self._active_dialog = dialog
        dialog.show()

    def _on_move_or_copy_response(self, dialog, response, path, move):
        if response == Gtk.ResponseType.ACCEPT:
            gfile = dialog.get_file()
            if gfile is not None and gfile.get_path() is not None:
                dest_dir = Path(gfile.get_path())
                dest = _unique_dest(dest_dir, path.name)
                try:
                    if move:
                        shutil.move(str(path), str(dest))
                    elif path.is_dir():
                        shutil.copytree(path, dest)
                    else:
                        shutil.copy2(path, dest)
                except OSError as exc:
                    print(f"stacks: {exc}", file=sys.stderr)
                self._populate(self.current_dir)
        dialog.destroy()
        self._active_dialog = None

    def _show_rename_dialog(self, path: Path) -> None:
        dialog = Gtk.Dialog(transient_for=self, modal=True, title="Rename")
        dialog.add_buttons("_Cancel", Gtk.ResponseType.CANCEL, "_Rename", Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.OK)
        entry = Gtk.Entry(text=path.name)
        entry.set_margin_top(8)
        entry.set_margin_bottom(8)
        entry.set_margin_start(8)
        entry.set_margin_end(8)
        entry.set_activates_default(True)
        dialog.get_content_area().append(entry)
        dialog.connect("response", self._on_rename_response, path, entry)
        self._active_dialog = dialog
        dialog.show()
        entry.grab_focus()
        entry.select_region(0, len(path.stem))

    def _on_rename_response(self, dialog, response, path, entry):
        if response == Gtk.ResponseType.OK:
            new_name = entry.get_text().strip()
            if new_name and new_name != path.name:
                try:
                    path.rename(path.parent / new_name)
                except OSError as exc:
                    print(f"stacks: {exc}", file=sys.stderr)
                self._populate(self.current_dir)
        dialog.destroy()
        self._active_dialog = None

    def _compress_entry(self, path: Path) -> None:
        dest = _unique_dest(path.parent, f"{path.name}.zip")
        base_name = str(dest)[: -len(".zip")]
        try:
            shutil.make_archive(base_name, "zip", root_dir=str(path.parent), base_dir=path.name)
        except OSError as exc:
            print(f"stacks: {exc}", file=sys.stderr)
        self._populate(self.current_dir)

    def _has_background_schema(self) -> bool:
        source = Gio.SettingsSchemaSource.get_default()
        return source is not None and source.lookup("org.gnome.desktop.background", True) is not None

    def _set_as_background(self, path: Path) -> None:
        try:
            settings = Gio.Settings.new("org.gnome.desktop.background")
            uri = Gio.File.new_for_path(str(path)).get_uri()
            settings.set_string("picture-uri", uri)
            settings.set_string("picture-uri-dark", uri)
            settings.set_string("picture-options", "zoom")
        except GLib.Error as exc:
            print(f"stacks: {exc}", file=sys.stderr)

    def _email_entry(self, path: Path) -> None:
        try:
            subprocess.Popen(["xdg-email", "--attach", str(path)])
        except OSError as exc:
            print(f"stacks: could not open email client: {exc}", file=sys.stderr)

    def _trash_entry(self, path: Path) -> None:
        try:
            Gio.File.new_for_path(str(path)).trash(None)
        except GLib.Error as exc:
            print(f"stacks: {exc}", file=sys.stderr)
        self._populate(self.current_dir)

    def _show_properties_dialog(self, path: Path) -> None:
        try:
            file_stat = path.stat()
        except OSError as exc:
            print(f"stacks: {exc}", file=sys.stderr)
            return

        is_dir = path.is_dir()
        if is_dir:
            type_desc = "Folder"
        else:
            content_type, _uncertain = Gio.content_type_guess(str(path), None)
            type_desc = Gio.content_type_get_description(content_type) if content_type else "Unknown"

        dialog = Gtk.Dialog(transient_for=self, modal=True, title="Properties")
        dialog.add_buttons("_Close", Gtk.ResponseType.CLOSE)
        grid = Gtk.Grid(row_spacing=6, column_spacing=12)
        grid.set_margin_top(12)
        grid.set_margin_bottom(12)
        grid.set_margin_start(12)
        grid.set_margin_end(12)

        rows = [
            ("Name:", path.name),
            ("Type:", type_desc),
            ("Location:", str(path.parent)),
        ]
        if not is_dir:
            rows.append(("Size:", _format_size(file_stat.st_size)))
        rows.append(("Modified:", datetime.fromtimestamp(file_stat.st_mtime).strftime("%Y-%m-%d %H:%M")))
        rows.append(("Permissions:", stat_module.filemode(file_stat.st_mode)))

        for row_index, (name, value) in enumerate(rows):
            name_label = Gtk.Label(label=name, xalign=1)
            name_label.add_css_class("dim-label")
            value_label = Gtk.Label(label=value, xalign=0)
            value_label.set_wrap(True)
            grid.attach(name_label, 0, row_index, 1, 1)
            grid.attach(value_label, 1, row_index, 1, 1)

        dialog.get_content_area().append(grid)
        dialog.connect("response", self._on_properties_response)
        self._active_dialog = dialog
        dialog.show()

    def _on_properties_response(self, dialog, _response):
        dialog.destroy()
        self._active_dialog = None


class StackApp(Gtk.Application):
    def __init__(self, stack: config.Stack):
        super().__init__(
            application_id=f"com.stacks.folder-{stack.id}",
            flags=Gio.ApplicationFlags.FLAGS_NONE,
        )
        self.stack_entry = stack
        self.window: StackWindow | None = None
        self._ipc_socket: socket.socket | None = None

    def do_activate(self) -> None:
        if self.window is None:
            self.window = StackWindow(self, self.stack_entry)
            self._start_ipc_listener()
            self.connect("shutdown", self._on_shutdown)
            self._hide_other_popups()
            self.window.present()
            return
        if self.window.is_visible():
            self.window.set_visible(False)
        else:
            self._hide_other_popups()
            self.window.present()
        if self.window.current_dir != self.window.root_dir:
            self.window._populate(self.window.root_dir)

    # -- Cross-process "only one popup visible" coordination -------------
    #
    # Each stack's popup runs as its own process/GApplication (separate
    # application_id, so the dock treats them as distinct pinned icons).
    # That means there's no shared in-process state to hide sibling popups
    # when a new one opens -- each process listens on its own well-known
    # Unix socket and broadcasts a "hide" to the others before presenting.

    def _start_ipc_listener(self) -> None:
        sock_path = _ipc_socket_path(self.stack_entry.id)
        self._ipc_socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            self._ipc_socket.bind(str(sock_path))
        except OSError:
            # Stale socket file left behind by a crashed previous instance.
            sock_path.unlink(missing_ok=True)
            self._ipc_socket.bind(str(sock_path))
        self._ipc_socket.listen(4)
        self._ipc_socket.setblocking(False)
        GLib.io_add_watch(self._ipc_socket.fileno(), GLib.PRIORITY_DEFAULT, GLib.IO_IN, self._on_ipc_readable)

    def _on_ipc_readable(self, _fd, _condition) -> bool:
        try:
            conn, _addr = self._ipc_socket.accept()
        except OSError:
            return True
        with conn:
            try:
                data = conn.recv(16)
            except OSError:
                data = b""
        if data == b"hide" and self.window is not None and self.window.is_visible():
            self.window.set_visible(False)
        return True

    def _hide_other_popups(self) -> None:
        try:
            stacks = config.load()
        except (OSError, ValueError):
            return
        for other in stacks:
            if other.id == self.stack_entry.id:
                continue
            sock_path = _ipc_socket_path(other.id)
            if not sock_path.exists():
                continue
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                    client.settimeout(0.2)
                    client.connect(str(sock_path))
                    client.sendall(b"hide")
            except OSError:
                pass

    def _on_shutdown(self, _app) -> None:
        if self._ipc_socket is not None:
            self._ipc_socket.close()
        _ipc_socket_path(self.stack_entry.id).unlink(missing_ok=True)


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
