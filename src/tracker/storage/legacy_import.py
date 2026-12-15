"""Move a user's data from before the database (the Phase 1-2 files) into it. Step C5.

Run once, from the project folder:
    python -m tracker.storage.legacy_import barvlk --check   # show what would move
    python -m tracker.storage.legacy_import barvlk           # move it

What moves, from data/users/<username>/:
- entries.csv  -> entries + entry_values (same entry ids, same values)
- profile.json -> the name, birth year and gender on the account (only if still empty)

The rules (the user's decisions, 2026-12-15):
- Only into an account that ALREADY exists in the database. Old accounts in users.json
  are not moved: every account now needs its own confirmed email.
- Paths must already exist in the database with the fields the entries use. If not,
  the move stops and says what is missing: guessing could put data in the wrong place.
- All or nothing: everything happens in ONE transaction. Any problem, nothing is saved.
- Safe to run twice: an entry whose id is already in the database is skipped.
- The old files are never deleted here. The user removes them after checking.

It lives in storage/ because it is the only code that needs both the old files and the
database, and storage is the folder that knows how data is kept.
"""

import argparse
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import Connection, insert, select, update

from tracker import config
from tracker.auth import rules
from tracker.core.validation import FieldValue, ValidationError, parse_value
from tracker.storage import database as db
from tracker.storage import file_storage

# The old file names, inside data/users/<username>/.
ENTRIES_FILENAME = "entries.csv"
PROFILE_FILENAME = "profile.json"
CONFIG_FILENAME = "config.json"
RESOURCES_FILENAME = "resources.csv"


class LegacyImportError(Exception):
    """The old data can't be moved as it is. Nothing was saved. The message says why."""


@dataclass
class Report:
    """What a move did (or, with check=True, would do)."""

    username: str
    entries_moved: int = 0
    entries_already_there: int = 0
    values_moved: int = 0
    profile_moved: bool = False
    notes: list[str] = field(default_factory=list)


def import_user(username: str, check: bool = False, now: datetime | None = None) -> Report:
    """Move one user's old files into the database. Return a Report.

    check=True does all the work inside the transaction, then rolls it back:
    the report is exactly what a real move would do, and nothing is saved.
    Raises LegacyImportError (nothing saved) if anything doesn't fit.
    """
    name = rules.normalize_username(username)
    if rules.validate_username(name):
        raise LegacyImportError(f"Not a valid username: {username!r}")
    report = Report(name)
    now = now or datetime.now(UTC)

    with db.get_engine().connect() as conn:
        transaction = conn.begin()
        try:
            user_id = _account_id(conn, name)
            _refuse_what_we_do_not_move(name, conn, user_id)
            _move_profile(conn, name, user_id, report)
            _move_entries(conn, name, user_id, report, now)
        except BaseException:
            transaction.rollback()
            raise
        if check:
            transaction.rollback()  # a dry run: undo everything we just did
        else:
            transaction.commit()
    return report


# ---------------- the account ----------------


def _account_id(conn: Connection, name: str) -> int:
    """The id of the existing account `name`, or LegacyImportError."""
    user_id = conn.execute(select(db.users.c.id).where(db.users.c.username == name)).scalar()
    if user_id is None:
        raise LegacyImportError(
            f"No account named {name!r} in the database. Only existing accounts are moved."
        )
    return user_id


def _refuse_what_we_do_not_move(name: str, conn: Connection, user_id: int) -> None:
    """Stop if the old folder holds data this script doesn't move, instead of losing it."""
    old_resources = file_storage.read_csv(
        file_storage.user_file(name, RESOURCES_FILENAME), config.RESOURCE_COLUMNS
    )
    if old_resources:
        raise LegacyImportError(
            f"{RESOURCES_FILENAME} has {len(old_resources)} resources: not supported."
        )
    old_paths = file_storage.read_json(file_storage.user_file(name, CONFIG_FILENAME))
    existing = set(_paths(conn, user_id))
    missing = [
        path["name"]
        for path in old_paths.get("categories", [])
        if path["name"].strip().casefold() not in existing
    ]
    if missing:
        raise LegacyImportError(
            f"{CONFIG_FILENAME} has paths that aren't in the database: {missing}. "
            "Add them first (same names and fields), then run this again."
        )


# ---------------- profile.json ----------------


def _move_profile(conn: Connection, name: str, user_id: int, report: Report) -> None:
    """Copy the old profile onto the account, but never over one set since."""
    old = file_storage.read_json(file_storage.user_file(name, PROFILE_FILENAME))
    if not old:
        return
    users = db.users.c
    current = conn.execute(
        select(users.display_name, users.birth_year, users.gender).where(users.id == user_id)
    ).one()
    if any(value is not None for value in current):
        report.notes.append("profile.json skipped: the account already has a profile.")
        return
    conn.execute(
        update(db.users)
        .where(users.id == user_id)
        .values(
            display_name=old.get("display_name"),
            birth_year=old.get("birth_year"),
            gender=old.get("gender"),
        )
    )
    report.profile_moved = True


# ---------------- entries.csv ----------------


@dataclass
class _OldEntry:
    """One entry read from entries.csv: its rows put back together."""

    entry_id: str
    day: date
    path: str
    values: dict[str, str]  # field key -> the text saved in the file
    first_line: int  # for error messages


def _move_entries(conn: Connection, name: str, user_id: int, report: Report, now: datetime) -> None:
    """Insert every old entry (and its values) that isn't in the database yet."""
    rows = file_storage.read_csv(
        file_storage.user_file(name, ENTRIES_FILENAME), config.ENTRY_COLUMNS
    )
    paths = _paths(conn, user_id)
    already = set(
        conn.execute(select(db.entries.c.id).where(db.entries.c.user_id == user_id)).scalars()
    )
    for position, old in enumerate(_group(rows)):
        if old.entry_id in already:
            report.entries_already_there += 1
            continue
        path = paths.get(old.path.strip().casefold())
        if path is None:
            raise LegacyImportError(f"line {old.first_line}: no path named {old.path!r}.")
        values = [_value_row(old, key, text, path) for key, text in old.values.items()]
        conn.execute(
            insert(db.entries).values(
                id=old.entry_id,
                user_id=user_id,
                category_id=path["id"],
                date=old.day,
                # The file has no times, only an order (newest last). One microsecond
                # apart keeps that order for entries of the same day.
                created_at=now + timedelta(microseconds=position),
            )
        )
        conn.execute(insert(db.entry_values), values)
        report.entries_moved += 1
        report.values_moved += len(values)


def _group(rows: list[dict[str, str]]) -> list[_OldEntry]:
    """Put the Long Format rows back together: one _OldEntry per entry_id, in file order."""
    grouped: dict[str, _OldEntry] = {}
    for line, row in enumerate(rows, start=2):  # line 1 is the header
        old = grouped.get(row["entry_id"])
        if old is None:
            try:
                day = date.fromisoformat(row["date"])
            except ValueError:
                raise LegacyImportError(f"line {line}: not a date: {row['date']!r}") from None
            old = grouped[row["entry_id"]] = _OldEntry(
                row["entry_id"], day, row["category"], {}, line
            )
        elif (row["date"], row["category"]) != (old.day.isoformat(), old.path):
            raise LegacyImportError(f"line {line}: entry {row['entry_id']} changes date or path.")
        if row["field"] in old.values:
            raise LegacyImportError(f"line {line}: field {row['field']!r} appears twice.")
        old.values[row["field"]] = row["value"]
    return list(grouped.values())


def _value_row(old: _OldEntry, key: str, text: str, path: dict[str, Any]) -> dict[str, Any]:
    """One entry_values row, after checking the value with the same rules as the app."""
    found = path["fields"].get(key)
    if found is None:
        raise LegacyImportError(f"line {old.first_line}: path {old.path!r} has no field {key!r}.")
    field_id, field_type = found
    try:
        value: FieldValue = parse_value(field_type, text)
    except ValidationError as error:
        raise LegacyImportError(f"line {old.first_line}: {key}: {error}") from None
    # Every row names BOTH columns (one of them None): rows sent in one INSERT must
    # have the same keys. Numbers, scores and yes/no (True -> 1.0) go in value_number,
    # as core/entries.py saves them; text goes in value_text.
    is_text = isinstance(value, str)
    return {
        "entry_id": old.entry_id,
        "field_id": field_id,
        "value_number": None if is_text else float(value),
        "value_text": value if is_text else None,
    }


def _paths(conn: Connection, user_id: int) -> dict[str, dict[str, Any]]:
    """The user's paths by name key: {"study": {"id": 3, "fields": {"duration": (7, "number")}}}."""
    paths, fields = db.categories.c, db.fields.c
    found: dict[str, dict[str, Any]] = {}
    query = (
        select(paths.id, paths.name_key, fields.id.label("field_id"), fields.key, fields.type)
        .join(db.fields, fields.category_id == paths.id)
        .where(paths.user_id == user_id)
    )
    for row in conn.execute(query):
        path = found.setdefault(row.name_key, {"id": row.id, "fields": {}})
        path["fields"][row.key] = (row.field_id, row.type)
    return found


# ---------------- command line ----------------


def main(argv: Sequence[str] | None = None) -> int:
    """Run the move from the command line. Return the exit code (0 = fine)."""
    parser = argparse.ArgumentParser(description="Move old file data into the database (C5).")
    parser.add_argument("usernames", nargs="+", help="existing accounts to move")
    parser.add_argument("--check", action="store_true", help="show what would move, save nothing")
    args = parser.parse_args(argv)

    for username in args.usernames:
        try:
            report = import_user(username, check=args.check)
        except LegacyImportError as problem:
            print(f"{username}: STOPPED, nothing saved. {problem}")  # noqa: T201 - a command
            return 1
        print(_describe(report, args.check))  # noqa: T201 - a command
    return 0


def _describe(report: Report, check: bool) -> str:
    """The report as a few readable lines."""
    verb = "would move" if check else "moved"
    lines = [
        f"{report.username}: {verb} {report.entries_moved} entries "
        f"({report.values_moved} values); {report.entries_already_there} already there.",
        f"  profile: {verb if report.profile_moved else 'nothing to move'}",
        *(f"  note: {note}" for note in report.notes),
    ]
    if check:
        lines.append("  (check only: nothing was saved)")
    return "\n".join(lines)


if __name__ == "__main__":
    sys.exit(main())
