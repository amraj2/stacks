"""Enables stacks' GNOME Shell extensions via gsettings.

`gnome-extensions enable` refuses UUIDs the running Shell process hasn't
scanned yet (true right after a fresh install), so this writes the
`enabled-extensions` gsettings key directly instead -- the same thing
`enable` does, minus that check. GNOME Shell reads this list at every
login, so a brand-new extension just activates itself the first time
it's discovered; no command needs to be re-run afterward.
"""

import ast
import shutil
import subprocess
from pathlib import Path

UUIDS = ["stacks-positioner@stacks.local", "stacks-menu@stacks.local"]

_SEARCH_DIRS = [
    Path.home() / ".local" / "share" / "gnome-shell" / "extensions",
    Path("/usr/share/gnome-shell/extensions"),
]


def _installed_uuids() -> list[str]:
    return [u for u in UUIDS if any((d / u).is_dir() for d in _SEARCH_DIRS)]


def enable() -> list[str]:
    """Enables whichever of stacks' extensions are installed. Returns the
    UUIDs newly enabled (empty if none were installed or all were already
    enabled)."""
    if not shutil.which("gsettings"):
        return []

    uuids = _installed_uuids()
    if not uuids:
        return []

    current = subprocess.run(
        ["gsettings", "get", "org.gnome.shell", "enabled-extensions"],
        check=True, capture_output=True, text=True,
    ).stdout.strip()
    enabled = list(ast.literal_eval(current))

    newly_enabled = [u for u in uuids if u not in enabled]
    if newly_enabled:
        enabled.extend(newly_enabled)
        value = "[" + ", ".join("'" + u.replace("'", "\\'") + "'" for u in enabled) + "]"
        subprocess.run(["gsettings", "set", "org.gnome.shell", "enabled-extensions", value], check=True)

    return newly_enabled
