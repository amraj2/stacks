#!/usr/bin/env bash
# Sets up the stacks venv and installs+enables its GNOME Shell extensions.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
EXT_DEST="$HOME/.local/share/gnome-shell/extensions"

echo "==> Setting up Python virtualenv"
if [ ! -d "$REPO_ROOT/.venv" ]; then
    python3 -m venv --system-site-packages "$REPO_ROOT/.venv"
fi
"$REPO_ROOT/.venv/bin/python" -m pip install -e "$REPO_ROOT"

if ! command -v gsettings >/dev/null; then
    echo "==> gsettings not found; skipping GNOME Shell extension setup" >&2
    exit 0
fi

echo "==> Installing GNOME Shell extensions"
mkdir -p "$EXT_DEST"
for ext_dir in "$REPO_ROOT"/extensions/*/; do
    uuid="$(basename "$ext_dir")"
    mkdir -p "$EXT_DEST/$uuid"
    cp -r "$ext_dir"* "$EXT_DEST/$uuid"/
    echo "    installed $uuid"
done

echo "==> Enabling extensions"
# `gnome-extensions enable` refuses UUIDs the running Shell process hasn't
# scanned yet (fresh installs), so write the enabled-extensions gsettings
# key directly instead -- the same thing `enable` does, minus that check.
# GNOME Shell reads this list at every login, so a brand-new extension just
# activates itself the first time it's discovered; no command to re-run.
python3 - "$EXT_DEST"/*/ <<'PYEOF'
import ast
import subprocess
import sys
from pathlib import Path

uuids = [Path(p).name for p in sys.argv[1:]]

current = subprocess.run(
    ["gsettings", "get", "org.gnome.shell", "enabled-extensions"],
    check=True, capture_output=True, text=True,
).stdout.strip()
enabled = list(ast.literal_eval(current))

changed = False
for uuid in uuids:
    if uuid not in enabled:
        enabled.append(uuid)
        changed = True

if changed:
    value = "[" + ", ".join("'" + u.replace("'", "\\'") + "'" for u in enabled) + "]"
    subprocess.run(["gsettings", "set", "org.gnome.shell", "enabled-extensions", value], check=True)
    print("    enabled-extensions updated")
else:
    print("    already enabled")
PYEOF

echo
echo "Setup complete."
echo "If any extension above was newly installed, log out and back in once --"
echo "GNOME Shell only discovers brand-new extension UUIDs at session start."
echo "They're already enabled, so nothing else to run afterward."
