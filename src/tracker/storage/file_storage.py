"""Files on disk. The app's data lives in the database (storage/database.py); files are for:

- writing what the user takes away: the export ZIP, chart PNGs;
- each user's folder, data/users/<username>/ (their uploaded background picture),
  with the guard that keeps every path inside it, and deleting it with the account;
- READING the JSON and CSV files from before the database, to move them in (C5).

This is the only module that opens files, so the safety rules for files live here.
"""

import csv
import json
import os
import re
import shutil
import tempfile
import zipfile
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, BinaryIO

from tracker import config


def user_file(username: str, filename: str) -> Path:
    """Return the path of one of this user's files: data/users/<username>/<filename>.

    Every per-user file path is built here, so the path-traversal guard lives in one place.
    Raises ValueError if the result would point anywhere outside that user's own folder.
    """
    user_dir = _user_dir(username)
    # resolve() turns "a/../b" into its real location. If the final path
    # isn't inside the user's folder, something tried to escape it.
    path = (user_dir / filename).resolve()
    # path == user_dir means the filename was "" or ".": that's the folder, not a file.
    if path == user_dir or not path.is_relative_to(user_dir):
        raise ValueError(f"Path escapes the user folder: {filename!r}")
    return path


def delete_user_folder(username: str) -> None:
    """Permanently delete data/users/<username>/ and everything in it.

    The most dangerous operation in the app, so it goes through the same guard as
    user_file: it can only ever remove one user's own folder. A missing folder is fine.
    """
    user_dir = _user_dir(username)
    if user_dir.exists():
        shutil.rmtree(user_dir)


def _user_dir(username: str) -> Path:
    """Return data/users/<username>/ after checking it can't point anywhere else."""
    # Layer 1: the name must look like a real username (rules.py already enforces this
    # at sign-up; checking again here is "defense in depth").
    if re.fullmatch(config.USERNAME_PATTERN, username) is None:
        raise ValueError(f"Invalid username for a data path: {username!r}")

    # Layer 2: after resolve() (which also follows links), the folder must sit
    # directly inside the users folder: not the users folder itself, not elsewhere.
    users_dir = config.USERS_DIR.resolve()
    user_dir = (users_dir / username).resolve()
    if user_dir.parent != users_dir:
        raise ValueError(f"User folder escapes the users folder: {username!r}")
    return user_dir


def read_json(path: Path) -> dict[str, Any]:
    """Load a JSON file and return its contents as a dict.

    A missing file returns an empty dict ("no data there"). A damaged file raises
    json.JSONDecodeError on purpose: moving "nothing" into the database would
    silently lose the real data.
    """
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as file:
        return json.load(file)


def read_csv(path: Path, columns: Sequence[str]) -> list[dict[str, str]]:
    """Load a CSV file as a list of rows, each row a dict of column -> text.

    A missing file returns []. A file whose header or rows don't match `columns`
    raises ValueError: stopping is safer than moving damaged data into the database.
    """
    if not path.exists():
        return []

    # newline="" lets the csv module handle line endings itself (a cell may hold one).
    # utf-8-sig also reads files that Excel saved with a hidden BOM mark at the start.
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        if reader.fieldnames != list(columns):
            raise ValueError(f"{path.name} has unexpected columns: {reader.fieldnames}")

        rows = list(reader)

    for line_number, row in enumerate(rows, start=2):  # line 1 is the header
        # DictReader puts extra cells under the key None, and fills missing cells with None.
        if None in row or None in row.values():
            raise ValueError(f"{path.name} line {line_number} has the wrong number of cells")
    return rows


def write_zip(path: Path, files: dict[str, str | bytes]) -> None:
    """Save several files into one ZIP archive, safely (all-or-nothing).

    `files` maps the name inside the ZIP (e.g. "entries.csv") to its content:
    text (saved as UTF-8) or bytes (saved as they are, e.g. a picture).
    """

    def dump(file: BinaryIO) -> None:
        # ZIP_DEFLATED compresses the files; the default (ZIP_STORED) doesn't.
        with zipfile.ZipFile(file, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, content in files.items():
                data = content.encode("utf-8") if isinstance(content, str) else content
                archive.writestr(name, data)

    _atomic_write(path, dump)


def write_bytes(path: Path, data: bytes) -> None:
    """Save raw bytes (e.g. a PNG chart) safely: all-or-nothing, folder created if needed."""
    _atomic_write(path, lambda file: file.write(data))


def read_bytes(path: Path) -> bytes:
    """Return a file's raw bytes (e.g. the uploaded background, for the export ZIP)."""
    return path.read_bytes()


def delete_file(path: Path) -> None:
    """Delete one file. A file that is already gone is fine (nothing to do)."""
    path.unlink(missing_ok=True)


def _atomic_write(path: Path, write_contents: Callable[[BinaryIO], Any]) -> None:
    """Write a file all-or-nothing: fill a temp file, then swap it in with os.replace.

    If anything fails midway, the old file stays complete and the temp file is removed.
    Creates the folder if needed. Shared by write_zip and write_bytes (both bytes:
    a ZIP or a PNG isn't text).
    """
    path.parent.mkdir(parents=True, exist_ok=True)

    # The temp file must be in the same folder: os.replace is only atomic
    # (all-or-nothing) when both files are on the same drive.
    fd, temp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as file:
            write_contents(file)
        os.replace(temp_name, path)
    except BaseException:
        # Something failed (bad data, disk full, Ctrl+C): remove the temp file
        # and re-raise, so the caller knows and the old file is left untouched.
        Path(temp_name).unlink(missing_ok=True)
        raise
