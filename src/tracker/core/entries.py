"""Daily entries: add, list, edit and delete what the user logged.

Saved in data/users/<username>/entries.csv in Long Format, one row per field:
    entry_id, date,       category, field,    value
    3f2a...,  2026-12-14, Study,    duration, 45
    3f2a...,  2026-12-14, Study,    focus,    4
All rows of one entry share the same entry_id.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select, update

from tracker import config
from tracker.auth import rules
from tracker.core import categories
from tracker.core.templates import Category
from tracker.core.validation import FieldValue, ValidationError, parse_value
from tracker.storage import database as db
from tracker.storage import file_storage

ENTRIES_FILENAME = "entries.csv"

EMPTY_ENTRY_ERROR = "Fill in at least one field."
FUTURE_DATE_ERROR = "You can't log an entry for a future date."
ENTRY_NOT_FOUND_ERROR = "No entry found with that id."
UNKNOWN_TIMEZONE_ERROR = "Unknown time zone: {name}. Example: Asia/Riyadh"


class EntryError(Exception):
    """Raised when an entry can't be saved or found. The message is safe to show the user."""


@dataclass(frozen=True)
class Entry:
    """One logged activity: a category on a date, with a value for each filled field."""

    entry_id: str
    date: date
    category: str
    values: dict[str, FieldValue]


# ---------------- time zone and "today" ----------------


def get_timezone(username: str) -> str:
    """Return the user's time zone name (saved on their row in `users`).

    Asia/Riyadh if the account doesn't exist: new rows get it as their default anyway.
    """
    with db.get_engine().connect() as conn:
        zone = conn.execute(
            select(db.users.c.timezone).where(
                db.users.c.username == rules.normalize_username(username)
            )
        ).scalar_one_or_none()
    return zone or config.DEFAULT_TIMEZONE


def set_timezone(username: str, name: str) -> None:
    """Save a new time zone for the user, after checking that it really exists.

    Raises EntryError for an unknown zone, LookupError if the account doesn't exist.
    """
    name = name.strip()
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        # ValueError covers odd input like "../x" that isn't even a valid zone key.
        raise EntryError(UNKNOWN_TIMEZONE_ERROR.format(name=name)) from None

    account = rules.normalize_username(username)
    with db.get_engine().begin() as conn:
        changed = conn.execute(
            update(db.users).where(db.users.c.username == account).values(timezone=name)
        )
        if changed.rowcount != 1:
            raise LookupError(account)


def today(username: str, now: datetime | None = None) -> date:
    """Return today's date in the user's time zone.

    At 23:30 in Riyadh it is still 20:30 in London, so "today" depends on where you are.
    `now` is only passed by tests, to pin the clock.
    """
    now = now or datetime.now(UTC)
    return now.astimezone(ZoneInfo(get_timezone(username))).date()


# ---------------- add / list / edit / delete ----------------


def add_entry(
    username: str,
    category_name: str,
    raw_values: dict[str, str],
    entry_date: date | None = None,
    now: datetime | None = None,
) -> Entry:
    """Check the typed values and save them as a new entry. Return the saved Entry.

    `raw_values` maps field name -> what the user typed. Empty answers are skipped,
    but at least one field must be filled. `entry_date` defaults to today; past dates
    are allowed (forgot to log yesterday), future dates are not.
    Archived categories are refused (get_category raises CategoryError).
    """
    category = categories.get_category(username, category_name)
    values = _parse_values(category, raw_values)
    if not values:
        raise EntryError(EMPTY_ENTRY_ERROR)

    current_day = today(username, now)
    entry_date = entry_date or current_day
    if entry_date > current_day:
        raise EntryError(FUTURE_DATE_ERROR)

    # uuid4 is random and practically never repeats, so we don't need to read the
    # file to find "the next number", and a deleted id is never reused.
    entry = Entry(uuid4().hex, entry_date, category.name, values)
    rows = _read_rows(username)
    rows.extend(_entry_to_rows(entry))
    _write_rows(username, rows)
    return entry


def list_entries(username: str, category_name: str | None = None) -> list[Entry]:
    """Return the user's entries, newest date first (and newest added first within a day).

    Pass `category_name` to get only that category's entries (case is ignored).
    """
    entries = _rows_to_entries(username, _read_rows(username))
    if category_name is not None:
        wanted = category_name.strip().casefold()
        entries = [entry for entry in entries if entry.category.casefold() == wanted]

    # The file is in the order entries were added. Reversing it puts the newest first;
    # sort() is stable, so entries with the same date keep that newest-first order.
    entries.reverse()
    entries.sort(key=lambda entry: entry.date, reverse=True)
    return entries


def get_entry(username: str, entry_id: str) -> Entry:
    """Return one of THIS user's entries by id, or raise EntryError.

    Only the user's own file is read, so another user's entry id is simply "not found":
    nobody can see or change someone else's entry by guessing its id.
    """
    rows = [row for row in _read_rows(username) if row["entry_id"] == entry_id]
    if not rows:
        raise EntryError(ENTRY_NOT_FOUND_ERROR)
    return _rows_to_entries(username, rows)[0]


def update_entry(
    username: str, entry_id: str, raw_values: dict[str, str], replace: bool = False
) -> Entry:
    """Change the values of an existing entry. Return the updated Entry.

    replace=False (the CLI): fields left empty keep their old value ("press Enter to keep").
    replace=True (the web form): the form shows every value, so what is sent IS the
    entry: a field left empty is removed. At least one value must remain (to remove
    everything, delete the entry instead).
    The date and category never change.
    """
    rows = _read_rows(username)
    old_rows = [row for row in rows if row["entry_id"] == entry_id]
    if not old_rows:
        raise EntryError(ENTRY_NOT_FOUND_ERROR)

    old_entry = _rows_to_entries(username, old_rows)[0]
    # Fixing an old entry is fine even if its category was archived since.
    category = categories.get_category(username, old_entry.category, include_archived=True)
    changes = _parse_values(category, raw_values)
    if replace:
        if not changes:
            raise EntryError(EMPTY_ENTRY_ERROR)
        merged = changes
    elif not changes:
        return old_entry  # Nothing typed: nothing to save.
    else:
        # Keep the category's field order: old values first, then any changes on top.
        merged = {**old_entry.values, **changes}
    ordered = {f.name: merged[f.name] for f in category.fields if f.name in merged}
    new_entry = Entry(old_entry.entry_id, old_entry.date, old_entry.category, ordered)

    # Put the new rows where the old ones were, so the file keeps its order.
    position = rows.index(old_rows[0])
    others = [row for row in rows if row["entry_id"] != entry_id]
    others[position:position] = _entry_to_rows(new_entry)
    _write_rows(username, others)
    return new_entry


def delete_entry(username: str, entry_id: str) -> None:
    """Delete every row of one entry. Other entries are untouched.

    This is a real delete: an entry is usually removed because it was a typo.
    (Categories are archived instead, so old reports stay correct.)
    """
    rows = _read_rows(username)
    remaining = [row for row in rows if row["entry_id"] != entry_id]
    if len(remaining) == len(rows):
        raise EntryError(ENTRY_NOT_FOUND_ERROR)
    _write_rows(username, remaining)


# ---------------- converting values to and from text ----------------


def _parse_values(category: Category, raw_values: dict[str, str]) -> dict[str, FieldValue]:
    """Check each typed value against its field. Skip empty ones. Keep the field order."""
    fields = {field.name: field for field in category.fields}
    unknown = set(raw_values) - set(fields)
    if unknown:
        # The UI builds these keys from the category itself, so this is a bug, not user input.
        raise ValueError(f"{category.name} has no field(s): {sorted(unknown)}")

    values: dict[str, FieldValue] = {}
    for field in category.fields:
        raw = raw_values.get(field.name, "")
        if not raw.strip():
            continue  # The user skipped this field.
        try:
            values[field.name] = parse_value(field.type, raw)
        except ValidationError as error:
            # Add the field name, so the user knows which answer to fix.
            raise EntryError(f"{field.name}: {error}") from None
    return values


def value_to_text(value: FieldValue) -> str:
    """Turn a value into text: True -> "yes", 45.0 -> "45".

    Used for the CSV and for showing values on screen, so both always match.
    """
    # bool must be checked first: in Python, True is also an int (True == 1).
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))  # "45" reads better than "45.0"
    return str(value)


def _text_to_value(field_type: str, text: str) -> FieldValue:
    """Turn saved CSV text back into its Python type, based on the field type.

    This trusts the file (it was checked when saved), so it doesn't re-apply the rules:
    an old value stays readable even if a rule, like the text limit, changes later.
    """
    if field_type == "number":
        return float(text)
    if field_type == "scale":
        return int(text)
    if field_type == "yes/no":
        return text == "yes"
    return text


# ---------------- rows <-> entries ----------------


def _entry_to_rows(entry: Entry) -> list[dict[str, str]]:
    """Split one Entry into Long Format rows: one row per filled field."""
    return [
        {
            "entry_id": entry.entry_id,
            "date": entry.date.isoformat(),
            "category": entry.category,
            "field": field_name,
            "value": value_to_text(value),
        }
        for field_name, value in entry.values.items()
    ]


def _rows_to_entries(username: str, rows: list[dict[str, str]]) -> list[Entry]:
    """Group rows by entry_id back into Entry objects, in file order."""
    field_types = _field_types(username)
    grouped: dict[str, Entry] = {}  # dicts keep insertion order, so file order is kept

    for row in rows:
        entry = grouped.get(row["entry_id"])
        if entry is None:
            entry = Entry(row["entry_id"], date.fromisoformat(row["date"]), row["category"], {})
            grouped[row["entry_id"]] = entry
        # If the field type is unknown, keep the raw text rather than failing.
        field_type = field_types.get((row["category"], row["field"]), "text")
        entry.values[row["field"]] = _text_to_value(field_type, row["value"])

    return list(grouped.values())


def _field_types(username: str) -> dict[tuple[str, str], str]:
    """Map (category name, field name) -> field type, for all the user's categories.

    Archived categories are included on purpose: without them, old entries of an
    archived category would come back as text ("60") instead of numbers (60.0).
    """
    return {
        (category.name, field.name): field.type
        for category in categories.list_categories(username, include_archived=True)
        for field in category.fields
    }


# ---------------- files ----------------


def _read_rows(username: str) -> list[dict[str, str]]:
    """Load all rows of this user's entries.csv ([] if there are none yet)."""
    path = file_storage.user_file(username, ENTRIES_FILENAME)
    return file_storage.read_csv(path, config.ENTRY_COLUMNS)


def _write_rows(username: str, rows: list[dict[str, str]]) -> None:
    """Save all rows of this user's entries.csv, replacing the old file safely."""
    path = file_storage.user_file(username, ENTRIES_FILENAME)
    file_storage.write_csv(path, config.ENTRY_COLUMNS, rows)
