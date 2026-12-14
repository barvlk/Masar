"""Reading and writing data files: JSON (settings, accounts), CSV (entries), ZIP (export).

This is the only module that opens files. The rest of the app asks it to load
or save data, so switching to a database later (Phase 3) only changes the storage folder.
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
from typing import Any, BinaryIO, TextIO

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

    A missing file returns an empty dict, because "no data yet" is normal
    the first time the app runs. A damaged file raises json.JSONDecodeError
    on purpose: returning {} would let the next save wipe all the real data.
    """
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as file:
        return json.load(file)


def write_json(path: Path, data: dict[str, Any]) -> None:
    """Save a dict to a JSON file safely, creating its folder if needed."""

    def dump(file: TextIO) -> None:
        # ensure_ascii=False keeps Arabic readable in the file instead of \u escape codes.
        json.dump(data, file, ensure_ascii=False, indent=2)

    _atomic_write(path, dump)


def read_csv(path: Path, columns: Sequence[str]) -> list[dict[str, str]]:
    """Load a CSV file as a list of rows, each row a dict of column -> text.

    A missing file returns []. A file whose header or rows don't match `columns`
    raises ValueError: stopping is safer than working on (and re-saving) damaged data.
    """
    if not path.exists():
        return []

    # newline="" lets the csv module handle line endings itself (see write_csv).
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


def write_csv(path: Path, columns: Sequence[str], rows: list[dict[str, str]]) -> None:
    """Save rows to a CSV file safely, replacing the whole file.

    Every row must have exactly `columns` as keys, and every value must already be
    text (converting values is the caller's job). Checked before touching the disk.
    """
    expected = set(columns)
    for index, row in enumerate(rows):
        if set(row) != expected:
            raise ValueError(f"Row {index} must have exactly these columns: {list(columns)}")
        if not all(isinstance(value, str) for value in row.values()):
            raise TypeError(f"Row {index}: every value must be a str")

    def dump(file: TextIO) -> None:
        writer = csv.DictWriter(file, fieldnames=list(columns))
        writer.writeheader()
        writer.writerows(rows)

    # newline="" stops Python adding its own line ending on top of the one csv writes,
    # which on Windows would leave an empty line between every row.
    _atomic_write(path, dump, newline="")


def write_zip(path: Path, files: dict[str, str]) -> None:
    """Save several text files into one ZIP archive, safely (all-or-nothing).

    `files` maps the name inside the ZIP (e.g. "entries.csv") to its text content.
    """

    def dump(file: BinaryIO) -> None:
        # ZIP_DEFLATED compresses the files; the default (ZIP_STORED) doesn't.
        with zipfile.ZipFile(file, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, text in files.items():
                archive.writestr(name, text.encode("utf-8"))

    _atomic_write(path, dump, binary=True)


def write_bytes(path: Path, data: bytes) -> None:
    """Save raw bytes (e.g. a PNG chart) safely: all-or-nothing, folder created if needed."""
    _atomic_write(path, lambda file: file.write(data), binary=True)


def _atomic_write(
    path: Path,
    write_contents: Callable[[Any], None],
    newline: str | None = None,
    binary: bool = False,
) -> None:
    """Write a file all-or-nothing: fill a temp file, then swap it in with os.replace.

    If anything fails midway, the old file stays complete and the temp file is removed.
    Creates the folder if needed. Shared by write_json, write_csv, write_zip and write_bytes.
    `binary=True` opens the file for bytes (a ZIP or a PNG isn't text).
    """
    path.parent.mkdir(parents=True, exist_ok=True)

    # The temp file must be in the same folder: os.replace is only atomic
    # (all-or-nothing) when both files are on the same drive.
    fd, temp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        if binary:
            file = os.fdopen(fd, "wb")
        else:
            file = os.fdopen(fd, "w", encoding="utf-8", newline=newline)
        with file:
            write_contents(file)
        os.replace(temp_name, path)
    except BaseException:
        # Something failed (bad data, disk full, Ctrl+C): remove the temp file
        # and re-raise, so the caller knows and the old file is left untouched.
        Path(temp_name).unlink(missing_ok=True)
        raise
