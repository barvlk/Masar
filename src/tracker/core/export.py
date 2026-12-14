"""Export all of a user's data into one ZIP file they can keep, open or move.

"The account belongs to the user": they can take everything out at any time.
The ZIP holds entries.csv (ready for Excel), settings.json, account.json and README.txt.
Password and recovery-code hashes are never exported.
"""

import csv
import io
import json
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from tracker import config
from tracker.auth import accounts
from tracker.core import categories, entries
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
settings.json  Your categories (active and archived), their fields, and your time zone.
account.json   Your username, when the account was created, when this export was made,
               and how many recovery codes you have left.

Your password and recovery codes are NOT in this export, on purpose.
"""


def export_user_data(
    username: str,
    destination_dir: Path,
    users_file: Path | None = None,
    now: datetime | None = None,
) -> Path:
    """Write the user's data to a new ZIP in `destination_dir` and return its path.

    Only this user's files are read. Raises AccountError if the account doesn't exist.
    """
    now = now or datetime.now(UTC)
    summary = accounts.account_summary(username, users_file)
    name = summary["username"]  # normalized, and known to be a valid username

    account_info = {**summary, "exported_at": now.isoformat()}
    files = {
        "entries.csv": _entries_csv(name),
        "settings.json": _to_json(_settings(name)),
        "account.json": _to_json(account_info),
        "README.txt": README_TEXT,
    }
    path = destination_dir / f"masar-export-{name}-{now:%Y%m%d-%H%M%S}.zip"
    file_storage.write_zip(path, files)
    return path


def neutralize_cell(cell: str) -> str:
    """Make a CSV cell safe to open in Excel: "=1+2" -> "'=1+2". Other text is unchanged.

    Done at export (output), not when saving (input): the stored data stays exactly
    as typed, and each output gets the escaping it needs (Excel here, HTML in Phase 3).
    """
    return "'" + cell if cell.startswith(_FORMULA_STARTS) else cell


def _entries_csv(username: str) -> str:
    """Build entries.csv as text: BOM + header + every row, each cell neutralized."""
    path = file_storage.user_file(username, entries.ENTRIES_FILENAME)
    rows = file_storage.read_csv(path, config.ENTRY_COLUMNS)

    # Write the CSV into a string in memory (StringIO), not a file: file_storage
    # does the actual saving, inside the ZIP.
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(config.ENTRY_COLUMNS)
    for row in rows:
        writer.writerow(neutralize_cell(row[column]) for column in config.ENTRY_COLUMNS)
    return _BOM + buffer.getvalue()


def _settings(username: str) -> dict[str, object]:
    """The user's time zone and all categories, including archived ones."""
    all_categories = categories.list_categories(username, include_archived=True)
    return {
        "timezone": entries.get_timezone(username),
        "categories": [asdict(category) for category in all_categories],
    }


def _to_json(data: dict[str, object]) -> str:
    """Pretty JSON text, with Arabic kept readable."""
    return json.dumps(data, ensure_ascii=False, indent=2)
