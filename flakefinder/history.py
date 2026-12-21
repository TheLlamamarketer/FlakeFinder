"""Resolve source addresses from before an offline archive reorganization."""

import json
from pathlib import Path


PATH_MAP = Path("_Browse/path-map.json")


def history_path(root, relative):
    root = Path(root)
    relative = Path(relative)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError(f"Expected an archive-relative path: {relative}")
    original = root / relative
    index = root / PATH_MAP
    if original.exists() or not index.is_file():
        return original
    moves = json.loads(index.read_bytes())["moves"]
    for prefix in (relative, *relative.parents):
        mapped = moves.get(prefix.as_posix())
        if mapped is not None:
            dest = Path(mapped)
            if dest.is_absolute() or ".." in dest.parts:
                raise ValueError(f"Invalid archive destination: {dest}")
            return root / dest / relative.relative_to(prefix)
    return original
