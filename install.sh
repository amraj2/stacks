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
"$REPO_ROOT/.venv/bin/stacks" setup

echo
echo "Setup complete."
echo "If any extension above was newly installed, log out and back in once --"
echo "GNOME Shell only discovers brand-new extension UUIDs at session start."
echo "They're already enabled, so nothing else to run afterward."
