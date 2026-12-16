"""Export all of a user's data into one ZIP file they can keep, open or move.

"The account belongs to the user": they can take everything out at any time.
The ZIP holds entries.csv and resources.csv (ready for Excel), settings.json,
account.json, profile.json, README.txt and the uploaded background picture (if any).
The password hash is never exported.
"""

import csv
import io
import json
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from tracker import config
from tracker.auth import accounts
from tracker.core import backgrounds, categories, entries, profile, resources
from tracker.storage import file_storage

# Excel and LibreOffice run a cell as a formula if it starts with one of these
# (OWASP "CSV injection" list). A leading ' makes it plain text instead.
_FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")

# A hidden mark at the very start of the file. Without it, Excel opens UTF-8 as an
# older encoding and Arabic turns into gibberish like "Ø¯Ø±Ø§Ø³Ø©".
_BOM = "﻿"

README_TEXT = """Masar - your data export

entries.csv    Everything you logged, one row per field (Long Format).
               Rows with the same entry_id belong to the same entry.
               Opens in Excel. Cells that looked like formulas start with ' for safety.
resources.csv  Your library: one row per saved resource (link, rating, note).
               An empty rating means "not rated yet".
settings.json  Your categories (active and archived), their fields, and your time zone.
account.json   Your username, your email (and whether it is confirmed), when the account
               was created, and when this export was made.
profile.json   The name you chose, your birth year and gender (empty if never set).
background.webp  The background picture you uploaded (only if you have one).

Your password is NOT in this export, on purpose.
"""


def export_user_data(
    username: str,
    destination_dir: Path,
    now: datetime | None = None,
) -> Path:
    """Write the user's data to a new ZIP in `destination_dir` and return its path.

    Only this user's files are read. Raises AccountError if the account doesn't exist.
    """
    now = now or datetime.now(UTC)
    summary = accounts.account_summary(username)
    name = summary["username"]  # normalized, and known to be a valid username

    account_info = {**summary, "exported_at": now.isoformat()}
    files: dict[str, str | bytes] = {
        "entries.csv": _to_csv(entries.export_rows(name), config.ENTRY_COLUMNS),
        "resources.csv": _to_csv(resources.export_rows(name), config.RESOURCE_COLUMNS),
        "settings.json": _to_json(_settings(name)),
        "account.json": _to_json(account_info),
        "profile.json": _to_json(_profile(name)),
        "README.txt": README_TEXT,
    }
    picture = backgrounds.uploaded_file(name)
    if picture is not None:
        files["background.webp"] = file_storage.read_bytes(picture)
    path = destination_dir / f"masar-export-{name}-{now:%Y%m%d-%H%M%S}.zip"
    file_storage.write_zip(path, files)
    return path


def neutralize_cell(cell: str) -> str:
    """Make a CSV cell safe to open in Excel: "=1+2" -> "'=1+2". Other text is unchanged.

    Done at export (output), not when saving (input): the stored data stays exactly
    as typed, and each output gets the escaping it needs (Excel here, HTML in Phase 3).
    """
    return "'" + cell if cell.startswith(_FORMULA_STARTS) else cell


def _to_csv(rows: list[dict[str, str]], columns: tuple[str, ...]) -> str:
    """Rows as CSV text: BOM + header + rows, each cell neutralized for Excel."""
    # Write the CSV into a string in memory (StringIO), not a file: file_storage
    # does the actual saving, inside the ZIP.
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(columns)
    for row in rows:
        writer.writerow(neutralize_cell(row[column]) for column in columns)
    return _BOM + buffer.getvalue()


def _settings(username: str) -> dict[str, object]:
    """The user's time zone and all categories, including archived ones."""
    all_categories = categories.list_categories(username, include_archived=True)
    return {
        "timezone": entries.get_timezone(username),
        "categories": [asdict(category) for category in all_categories],
    }


def _profile(username: str) -> dict[str, object]:
    """The user's profile as plain data, or {} for an account without one (made in the CLI)."""
    saved = profile.get_profile(username)
    return asdict(saved) if saved else {}


def _to_json(data: dict[str, object]) -> str:
    """Pretty JSON text, with Arabic kept readable."""
    return json.dumps(data, ensure_ascii=False, indent=2)
