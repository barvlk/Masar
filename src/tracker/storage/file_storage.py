"""Reading and writing data files (JSON now, CSV in a later step).

This is the only module that opens files. The rest of the app asks it to load
or save data, so switching to a database later (Phase 3) only changes the storage folder.
"""

import json
import os
import tempfile
from pathlib import Path
from typing import Any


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
