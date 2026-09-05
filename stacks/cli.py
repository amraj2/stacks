import argparse
import sys

from . import config, dock, extensions


def cmd_add(args: argparse.Namespace) -> int:
    try:
        stack = config.add(args.path)
    except (NotADirectoryError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    dock.write_desktop_entry(stack)
    print(f"Added '{stack.name}' ({stack.id}) -> {stack.path}")

    if not args.no_pin:
        if dock.pin_to_dock(stack.id):
            print("Pinned to the Ubuntu Dock.")
        else:
            print("Could not pin automatically (gsettings not found); drag the launcher"
                  " from your Applications grid onto the dock instead.")
    return 0


def cmd_rm(args: argparse.Namespace) -> int:
    try:
        stack = config.remove(args.name)
    except KeyError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    dock.quit_running_instance(stack.id)
    dock.unpin_from_dock(stack.id)
    dock.remove_desktop_entry(stack.id)
    print(f"Removed '{stack.name}' ({stack.id})")
    return 0


def cmd_list(_args: argparse.Namespace) -> int:
    stacks = config.load()
    if not stacks:
        print("No stacks configured. Add one with: stacks add <folder>")
        return 0
    for s in stacks:
        print(f"{s.id:24} {s.path}")
    return 0


def cmd_popup(args: argparse.Namespace) -> int:
    from . import popup

    return popup.run(args.stack_id)


def cmd_pin(args: argparse.Namespace) -> int:
    stacks = config.load()
    stack = config.find_by_id(stacks, args.stack_id)
    if stack is None:
        print(f"error: no stack named '{args.stack_id}' (see: stacks list)", file=sys.stderr)
        return 1

    dock.write_desktop_entry(stack)
    if dock.pin_to_dock(stack.id):
        print(f"Pinned '{stack.name}' to the Ubuntu Dock.")
    else:
        print("Could not pin automatically (gsettings not found); drag the launcher"
              " from your Applications grid onto the dock instead.")
    return 0


def cmd_sort(args: argparse.Namespace) -> int:
    try:
        stack = config.set_sort(args.stack_id, args.mode)
    except (KeyError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    print(f"Sort for '{stack.name}' set to {stack.sort}")
    return 0


def cmd_pick_folder(_args: argparse.Namespace) -> int:
    from . import picker

    return picker.pick_and_add()


def cmd_setup(_args: argparse.Namespace) -> int:
    newly_enabled = extensions.enable()
    if newly_enabled:
        print("Enabled: " + ", ".join(newly_enabled))
        print("Log out and back in once -- GNOME Shell only discovers")
        print("brand-new extension UUIDs at session start.")
    else:
        print("Nothing to do (extensions already enabled, or not found).")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="stacks", description="Docked folder stacks for Linux")
    sub = parser.add_subparsers(dest="command", required=True)

    p_add = sub.add_parser("add", help="Track a folder and pin it to the dock")
    p_add.add_argument("path")
    p_add.add_argument("--no-pin", action="store_true", help="Don't auto-pin to the Ubuntu Dock")
    p_add.set_defaults(func=cmd_add)

    p_rm = sub.add_parser("rm", help="Stop tracking a folder and unpin it")
    p_rm.add_argument("name", help="Stack id or name (see: stacks list)")
    p_rm.set_defaults(func=cmd_rm)

    p_list = sub.add_parser("list", help="List tracked folders")
    p_list.set_defaults(func=cmd_list)

    p_popup = sub.add_parser("popup", help=argparse.SUPPRESS)
    p_popup.add_argument("stack_id")
    p_popup.set_defaults(func=cmd_popup)

    p_pick = sub.add_parser("_pick-folder", help=argparse.SUPPRESS)
    p_pick.set_defaults(func=cmd_pick_folder)

    p_pin = sub.add_parser("pin", help=argparse.SUPPRESS)
    p_pin.add_argument("stack_id")
    p_pin.set_defaults(func=cmd_pin)

    p_sort = sub.add_parser("sort", help=argparse.SUPPRESS)
    p_sort.add_argument("stack_id")
    p_sort.add_argument("mode", choices=sorted(config.VALID_SORTS))
    p_sort.set_defaults(func=cmd_sort)

    p_setup = sub.add_parser(
        "setup", help="Enable the stacks-positioner/stacks-menu GNOME Shell extensions"
    )
    p_setup.set_defaults(func=cmd_setup)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
