import argparse
import sys

from . import config, dock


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


def cmd_pick_folder(_args: argparse.Namespace) -> int:
    from . import picker

    return picker.pick_and_add()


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

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
