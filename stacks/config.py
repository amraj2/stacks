"""Storage for tracked folders (stacks) in ~/.config/stacks/stacks.json."""

import json
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path

CONFIG_DIR = Path.home() / ".config" / "stacks"
CONFIG_FILE = CONFIG_DIR / "stacks.json"

VALID_SORTS = {"name_asc", "name_desc", "date_created", "date_modified"}


@dataclass
class Stack:
    id: str
    name: str
    path: str
    display: str = "list"  # list | grid | fan
    sort: str = "name_asc"  # name_asc | name_desc | date_created | date_modified


def _slugify(name: str) -> str:
    value = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    value = re.sub(r"[^\w\s-]", "", value).strip().lower()
    value = re.sub(r"[-\s]+", "-", value)
    return value or "folder"


def load() -> list[Stack]:
    if not CONFIG_FILE.exists():
        return []
    data = json.loads(CONFIG_FILE.read_text())
    return [Stack(**item) for item in data.get("stacks", [])]


def save(stacks: list[Stack]) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps({"stacks": [asdict(s) for s in stacks]}, indent=2) + "\n")


def find_by_id(stacks: list[Stack], id_or_name: str) -> Stack | None:
    for s in stacks:
        if s.id == id_or_name or s.name == id_or_name:
            return s
    return None


def _unique_id(stacks: list[Stack], base: str) -> str:
    slug = _slugify(base)
    existing = {s.id for s in stacks}
    if slug not in existing:
        return slug
    i = 2
    while f"{slug}-{i}" in existing:
        i += 1
    return f"{slug}-{i}"


def add(path: str) -> Stack:
    folder = Path(path).expanduser().resolve()
    if not folder.is_dir():
        raise NotADirectoryError(f"{folder} is not a directory")

    stacks = load()
    for s in stacks:
        if Path(s.path) == folder:
            raise ValueError(f"{folder} is already tracked as '{s.name}' ({s.id})")

    stack = Stack(id=_unique_id(stacks, folder.name), name=folder.name, path=str(folder))
    stacks.append(stack)
    save(stacks)
    return stack


def remove(id_or_name: str) -> Stack:
    stacks = load()
    stack = find_by_id(stacks, id_or_name)
    if stack is None:
        raise KeyError(f"no stack named '{id_or_name}' (see: stacks list)")
    save([s for s in stacks if s.id != stack.id])
    return stack


def set_sort(id_or_name: str, mode: str) -> Stack:
    if mode not in VALID_SORTS:
        raise ValueError(f"invalid sort mode '{mode}' (expected one of: {', '.join(sorted(VALID_SORTS))})")
    stacks = load()
    stack = find_by_id(stacks, id_or_name)
    if stack is None:
        raise KeyError(f"no stack named '{id_or_name}' (see: stacks list)")
    stack.sort = mode
    save(stacks)
    return stack
