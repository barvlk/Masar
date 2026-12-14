"""Reading and writing data files (JSON now, CSV in a later step).

This is the only module that opens files. The rest of the app asks it to load
or save data, so switching to a database later (Phase 3) only changes the storage folder.
"""

import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

from tracker import config


def user_file(username: str, filename: str) -> Path:
    """Return the path of one of this user's files: data/users/<username>/<filename>.

    Every per-user file path is built here, so the path-traversal guard lives in one place.
    Raises ValueError if the result would point anywhere outside that user's own folder.
    """
    # Layer 1: the name must look like a real username (rules.py already enforces this
    # at sign-up; checking again here is "defense in depth").
    if re.fullmatch(config.USERNAME_PATTERN, username) is None:
        raise ValueError(f"Invalid username for a data path: {username!r}")

    # Layer 2: resolve() turns "a/../b" into its real location. If the final path
    # isn't inside the user's folder, something tried to escape it.
    user_dir = (config.USERS_DIR / username).resolve()
    path = (user_dir / filename).resolve()
    # path == user_dir means the filename was "" or ".": that's the folder, not a file.
    if path == user_dir or not path.is_relative_to(user_dir):
        raise ValueError(f"Path escapes the user folder: {filename!r}")
    return path


def read_json(path: Path) -> dict[str, Any]:
    """Load a JSON file and return its contents as a dict.

    A missing file returns an empty dict, because "no data yet" is normal
    the first time the app runs. A damaged file raises json.JSONDecodeError
    on purpose: returning {} would let the next save wipe all the real data.
    """
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as file:
        return json.load(file)


def write_json(path: Path, data: dict[str, Any]) -> None:
    """Save a dict to a JSON file safely, creating its folder if needed.

    We write to a temporary file first, then swap it in with os.replace.
    If the app crashes mid-write, the old file stays complete instead of half-written.
    """
    path.parent.mkdir(parents=True, exist_ok=True)

    # The temp file must be in the same folder: os.replace is only atomic
    # (all-or-nothing) when both files are on the same drive.
    fd, temp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            # ensure_ascii=False keeps Arabic readable in the file instead of ع codes.
            json.dump(data, file, ensure_ascii=False, indent=2)
        os.replace(temp_name, path)
    except BaseException:
        # Something failed (bad data, disk full, Ctrl+C): remove the temp file
        # and re-raise, so the caller knows and the old file is left untouched.
        Path(temp_name).unlink(missing_ok=True)
        raise
