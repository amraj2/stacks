"""Generates .desktop launchers and pins/unpins them in the Ubuntu Dock."""

import ast
import shutil
import subprocess
import sys
from pathlib import Path

from .config import Stack

APPLICATIONS_DIR = Path.home() / ".local" / "share" / "applications"
PROJECT_ROOT = Path(__file__).resolve().parent.parent
VENV_PYTHON = PROJECT_ROOT / ".venv" / "bin" / "python3"


def _python_executable() -> str:
    return str(VENV_PYTHON) if VENV_PYTHON.exists() else sys.executable


def desktop_id(stack_id: str) -> str:
    return f"stacks-{stack_id}.desktop"


def desktop_file_path(stack_id: str) -> Path:
    return APPLICATIONS_DIR / desktop_id(stack_id)


def write_desktop_entry(stack: Stack) -> Path:
    APPLICATIONS_DIR.mkdir(parents=True, exist_ok=True)
    python = _python_executable()
    content = (
        "[Desktop Entry]\n"
        "Type=Application\n"
        f"Name=stacks: {stack.name}\n"
        f"Comment=Open the {stack.name} stack\n"
        f'Exec={python} -m stacks popup {stack.id}\n'
        "Icon=folder\n"
        "Terminal=false\n"
        "NoDisplay=false\n"
        f"StartupWMClass=com.stacks.folder-{stack.id}\n"
        "Categories=Utility;\n"
    )
    path = desktop_file_path(stack.id)
    path.write_text(content)
    path.chmod(0o755)
    _refresh_desktop_database()
    return path


def remove_desktop_entry(stack_id: str) -> None:
    path = desktop_file_path(stack_id)
    if path.exists():
        path.unlink()
    _refresh_desktop_database()


def _refresh_desktop_database() -> None:
    if shutil.which("update-desktop-database"):
        subprocess.run(["update-desktop-database", str(APPLICATIONS_DIR)], check=False)


def _favorite_apps() -> list[str]:
    out = subprocess.run(
        ["gsettings", "get", "org.gnome.shell", "favorite-apps"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    return list(ast.literal_eval(out))


def _set_favorite_apps(apps: list[str]) -> None:
    value = "[" + ", ".join("'" + a.replace("'", "\\'") + "'" for a in apps) + "]"
    subprocess.run(["gsettings", "set", "org.gnome.shell", "favorite-apps", value], check=True)


def pin_to_dock(stack_id: str) -> bool:
    if not shutil.which("gsettings"):
        return False
    apps = _favorite_apps()
    did = desktop_id(stack_id)
    if did not in apps:
        apps.append(did)
        _set_favorite_apps(apps)
    return True


def unpin_from_dock(stack_id: str) -> bool:
    if not shutil.which("gsettings"):
        return False
    apps = _favorite_apps()
    did = desktop_id(stack_id)
    if did in apps:
        apps.remove(did)
        _set_favorite_apps(apps)
    return True
