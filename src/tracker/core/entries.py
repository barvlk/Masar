"""Daily entries: add, list, edit and delete what the user logged.

Saved in the database, in two tables (storage/database.py):
    entries        one row per entry:  id, user_id, category_id, date, created_at
    entry_values   one row per filled field: entry_id, field_id, and the value
Numbers, 1-5 scores and yes/no (1 or 0) go in value_number, text in value_text.

Every query filters on the user, so nobody can read or change someone else's entry,
even by guessing its id. The public functions are the same as when entries lived in
entries.csv, so the pages, the CLI and the reports didn't change.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import ColumnElement, Connection, Row, delete, insert, select, update

from tracker import config
from tracker.auth import rules
from tracker.core import categories, units
from tracker.core.templates import Category, Field
from tracker.core.validation import FieldValue, ValidationError, format_limit, parse_value
from tracker.storage import database as db

EMPTY_ENTRY_ERROR = "Fill in at least one field."
FUTURE_DATE_ERROR = "You can't log an entry for a future date."
ENTRY_NOT_FOUND_ERROR = "No entry found with that id."
UNKNOWN_TIMEZONE_ERROR = "Unknown time zone: {name}. Example: Asia/Riyadh"
DAILY_TOTAL_ERROR = (
    "{field}: this day would have {total} in all, but one day holds at most {maximum}."
)


class EntryError(Exception):
    """Raised when an entry can't be saved or found. The message is safe to show the user."""


class DailyTotalError(EntryError):
    """The day's total of a time field (hours, minutes) would pass what a day holds.

    It keeps the numbers, not only the English message, so the web page can say it
    in Arabic with the field's own name and unit.
    """

    def __init__(self, field: Field, already: float, total: float, maximum: float) -> None:
        self.field = field
        self.already = already  # what other entries of that day already have
        self.total = total  # already + the new value
        self.maximum = maximum
        super().__init__(
            DAILY_TOTAL_ERROR.format(
                field=field.name, total=format_limit(total), maximum=format_limit(maximum)
            )
        )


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
    _check_daily_totals(username, category, entry_date, values)

    # uuid4 is random and practically never repeats, so we don't need to ask the
    # database for "the next number", and a deleted id is never reused.
    entry = Entry(uuid4().hex, entry_date, category.name, values)
    # ONE transaction: the entry and all its values are saved together, or nothing is.
    with db.get_engine().begin() as conn:
        user_id = _user_id(conn, username)
        path = conn.execute(
            select(db.categories.c.id).where(
                db.categories.c.user_id == user_id, db.categories.c.name == category.name
            )
        ).scalar_one()
        conn.execute(
            insert(db.entries).values(
                id=entry.entry_id,
                user_id=user_id,
                category_id=path,
                date=entry.date,
                # The real clock, not `now` (which only pins "today" in tests): it
                # orders entries of the same day, newest added first.
                created_at=datetime.now(UTC),
            )
        )
        _save_values(conn, entry.entry_id, path, entry.values)
    return entry


def list_entries(username: str, category_name: str | None = None) -> list[Entry]:
    """Return the user's entries, newest date first (and newest added first within a day).

    Pass `category_name` to get only that category's entries (case is ignored).
    """
    conditions = []
    if category_name is not None:
        conditions.append(db.categories.c.name_key == category_name.strip().casefold())
    with db.get_engine().connect() as conn:
        return _load_entries(conn, username, *conditions)


def get_entry(username: str, entry_id: str) -> Entry:
    """Return one of THIS user's entries by id, or raise EntryError.

    The query asks for this id AND this user, so another user's entry id is simply
    "not found": nobody can see or change someone else's entry by guessing its id.
    """
    with db.get_engine().connect() as conn:
        found = _load_entries(conn, username, db.entries.c.id == entry_id)
    if not found:
        raise EntryError(ENTRY_NOT_FOUND_ERROR)
    return found[0]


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
    old_entry = get_entry(username, entry_id)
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
    # The entry's OLD values are left out of the day's total: they are being replaced.
    _check_daily_totals(username, category, old_entry.date, ordered, skip_entry_id=entry_id)

    # ONE transaction: the old values are replaced by the new ones, never half of each.
    with db.get_engine().begin() as conn:
        path = conn.execute(
            select(db.entries.c.category_id).where(
                db.entries.c.id == entry_id, db.entries.c.user_id == _user_id(conn, username)
            )
        ).scalar_one_or_none()
        if path is None:  # deleted a moment ago (another tab)
            raise EntryError(ENTRY_NOT_FOUND_ERROR)
        conn.execute(delete(db.entry_values).where(db.entry_values.c.entry_id == entry_id))
        _save_values(conn, entry_id, path, new_entry.values)
    return new_entry


def delete_entry(username: str, entry_id: str) -> None:
    """Delete one entry. Its values go with it (ON DELETE CASCADE); others are untouched.

    This is a real delete: an entry is usually removed because it was a typo.
    (Categories are archived instead, so old reports stay correct.)
    """
    with db.get_engine().begin() as conn:
        deleted = conn.execute(
            delete(db.entries).where(
                db.entries.c.id == entry_id, db.entries.c.user_id == _user_id(conn, username)
            )
        )
    if deleted.rowcount != 1:
        raise EntryError(ENTRY_NOT_FOUND_ERROR)


def export_rows(username: str) -> list[dict[str, str]]:
    """All the user's entries as Long Format rows (config.ENTRY_COLUMNS), oldest first.

    The same shape entries.csv had, so the exported file didn't change.
    """
    return [
        {
            "entry_id": entry.entry_id,
            "date": entry.date.isoformat(),
            "category": entry.category,
            "field": field_name,
            "value": value_to_text(value),
        }
        for entry in reversed(list_entries(username))
        for field_name, value in entry.values.items()
    ]


# ---------------- typed values and text ----------------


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
            # The unit sets the limit: 24 for hours, 1,440 for minutes (core/units.py).
            values[field.name] = parse_value(field.type, raw, units.field_unit(field))
        except ValidationError as error:
            # Add the field name, so the user knows which answer to fix.
            raise EntryError(f"{field.name}: {error}") from None
    return values


def _check_daily_totals(
    username: str,
    category: Category,
    day: date,
    values: dict[str, FieldValue],
    skip_entry_id: str | None = None,
) -> None:
    """Refuse a value whose field's total for `day` would pass the unit's limit.

    Only for time units (hours, minutes): a day has 24 hours, so 20 hours of sleep and
    then another 10 on the same day can't both be true. Other units (cups, pages) are
    only checked one entry at a time. `skip_entry_id`: the entry being edited, whose
    old values must not be counted twice. Raises DailyTotalError.
    """
    time_fields = [
        field
        for field in category.fields
        if field.type == "number"
        and field.name in values
        and units.is_time(units.field_unit(field))
    ]
    if not time_fields:
        return  # most entries: nothing to add up, no extra query
    same_day = [
        entry
        for entry in list_entries(username, category.name)
        if entry.date == day and entry.entry_id != skip_entry_id
    ]
    for field in time_fields:
        already = sum(float(entry.values.get(field.name, 0)) for entry in same_day)
        total = already + float(values[field.name])
        maximum = units.max_for(units.field_unit(field))
        if total > maximum:
            raise DailyTotalError(field, already, total, maximum)


def value_to_text(value: FieldValue) -> str:
    """Turn a value into text: True -> "yes", 45.0 -> "45".

    Used for the exported CSV and for showing values on screen, so both always match.
    """
    # bool must be checked first: in Python, True is also an int (True == 1).
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))  # "45" reads better than "45.0"
    return str(value)


# ---------------- the database ----------------


def _user_id(conn: Connection, username: str) -> int | None:
    """The id of this account, or None if there is no such account.

    A malformed name ("../sara") raises ValueError: it can only come from a bug or an
    attack, and both should be noticed (same rule as core/categories.py).
    """
    name = rules.normalize_username(username)
    if rules.validate_username(name):
        raise ValueError(f"Invalid username: {username!r}")
    return conn.execute(
        select(db.users.c.id).where(db.users.c.username == name)
    ).scalar_one_or_none()


def _load_entries(conn: Connection, username: str, *conditions: ColumnElement[bool]) -> list[Entry]:
    """This user's entries (matching `conditions`), newest first, in ONE query.

    The query returns one row per value; rows of the same entry come together
    (the ORDER BY groups them), and are put back together into Entry objects.
    """
    entries, values, fields, paths = db.entries.c, db.entry_values.c, db.fields.c, db.categories.c
    query = (
        select(
            entries.id,
            entries.date,
            paths.name.label("category"),
            fields.key,
            fields.type,
            values.value_number,
            values.value_text,
        )
        .join(db.categories, paths.id == entries.category_id)
        .join(db.entry_values, values.entry_id == entries.id)
        .join(db.fields, fields.id == values.field_id)
        # The user filter is what keeps users apart: only this user's rows can match.
        .where(entries.user_id == _user_id(conn, username), *conditions)
        # Newest date first, then newest added; id last, so ties always come out the same.
        # Inside one entry: the category's own field order.
        .order_by(entries.date.desc(), entries.created_at.desc(), entries.id, fields.position)
    )
    grouped: dict[str, Entry] = {}  # dicts keep insertion order, so the ORDER BY is kept
    for row in conn.execute(query):
        entry = grouped.get(row.id)
        if entry is None:
            entry = grouped[row.id] = Entry(row.id, row.date, row.category, {})
        entry.values[row.key] = _from_database(row)
    return list(grouped.values())


def _save_values(
    conn: Connection, entry_id: str, category_id: int, values: dict[str, FieldValue]
) -> None:
    """Insert one entry_values row per value (field names -> this path's field ids)."""
    field_ids = {
        row.key: row.id
        for row in conn.execute(
            select(db.fields.c.key, db.fields.c.id).where(db.fields.c.category_id == category_id)
        )
    }
    # A list of dicts: one INSERT statement sent with many rows ("executemany").
    conn.execute(
        insert(db.entry_values),
        [
            {"entry_id": entry_id, "field_id": field_ids[name], **_to_database(value)}
            for name, value in values.items()
        ],
    )


def _to_database(value: FieldValue) -> dict[str, float | str | None]:
    """Which column a value goes in: text in value_text, everything else in value_number."""
    if isinstance(value, str):
        return {"value_number": None, "value_text": value}
    # bool before the rest: True is also an int in Python. yes/no is stored as 1 or 0,
    # so the database can count "how many days yes" with a simple SUM.
    return {"value_number": float(value), "value_text": None}


def _from_database(row: Row[Any]) -> FieldValue:
    """Turn a saved value back into its Python type, based on the field type.

    This trusts the database (the value was checked when saved), so it doesn't re-apply
    the rules: an old value stays readable even if a rule, like the text limit, changes.
    """
    if row.type == "text":
        return row.value_text
    if row.type == "scale":
        return int(row.value_number)
    if row.type == "yes/no":
        return row.value_number == 1
    return float(row.value_number)
