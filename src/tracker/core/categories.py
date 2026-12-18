"""Each user's own categories: picked from templates or built from scratch.

Saved in the database, in three tables:
    categories  one row per path: user_id, name, name_key (casefolded), archived, position
    fields      the path's fields in order: key, label, type, unit, position
    goals       the daily goal of a path (period "day"); weekly goals will use "week"

Every function takes the username, and every query is limited to that user's id,
so one user can never read or change another user's paths. A name is unique per
user ignoring case: the database itself refuses a second "study" (UNIQUE name_key).

Categories are never deleted, only archived (soft delete): an archived category is
hidden from daily use, but its definition stays, so its old entries keep their
field types and old reports stay correct. It can be restored at any time.
"""

import re
import unicodedata
from collections import defaultdict
from typing import Any

from sqlalchemy import Connection, Row, delete, func, insert, select, update
from sqlalchemy.exc import IntegrityError

from tracker import config
from tracker.auth import rules
from tracker.core import templates, units, validation
from tracker.core.templates import Category, Field
from tracker.storage import database as db

DAILY = "day"  # goals.period for a daily goal

CATEGORY_NAME_ERROR = f"Category name must be 1-{config.CATEGORY_NAME_MAX_LENGTH} characters long."
CATEGORY_NAME_CHARS_ERROR = "Category name can't contain control characters."
CATEGORY_EXISTS_ERROR = "You already have a category named {name}."
CATEGORY_NOT_FOUND_ERROR = "You have no category named {name}."
CATEGORY_ARCHIVED_ERROR = "{name} is in your archive. Restore it first."
CATEGORY_IN_ARCHIVE_ERROR = (
    "{name} is already in your archive. Restore it instead of adding it again."
)
ALREADY_ARCHIVED_ERROR = "{name} is already archived."
NOT_ARCHIVED_ERROR = "{name} is not in your archive."
FIELD_COUNT_ERROR = f"A category needs 1-{config.MAX_FIELDS_PER_CATEGORY} fields."
FIELD_NAME_ERROR = (
    "Field name {name!r} must start with an English letter and use only English letters, "
    f"digits and spaces (at most {config.FIELD_NAME_MAX_LENGTH} characters)."
)
FIELD_DUPLICATE_ERROR = "Two fields can't share the name {name!r}."
FIELD_TYPE_ERROR = f"Field type must be one of: {', '.join(config.FIELD_TYPES)}."
FIELD_UNIT_ERROR = (
    f"A unit is only for number fields, and at most {config.FIELD_NAME_MAX_LENGTH} characters."
)
FIELD_LABEL_ERROR = (
    f"Each field needs a name of 1-{config.FIELD_NAME_MAX_LENGTH} characters, "
    "without control characters."
)
FIELD_LABEL_DUPLICATE_ERROR = "Two fields can't both be called {name}."
GOAL_NEEDS_NUMBER_ERROR = "A daily goal needs a path whose main field is a number."
# Filled with the main field's own limit (24 for hours...), from core/units.py.
GOAL_VALUE_ERROR = "The daily goal must be a number above 0 and at most {maximum}."

_FIELD_NAME_REGEX = re.compile(r"[a-z][a-z0-9_]*")


class CategoryError(Exception):
    """Raised when a category can't be added or found. The message is safe to show the user."""


class GoalValueError(CategoryError):
    """A daily goal that isn't a number above 0 and within its unit's limit.

    Keeps `maximum` and `unit` so the web page can say the range in Arabic, with the unit.
    """

    def __init__(self, maximum: float, unit: str | None) -> None:
        self.maximum = maximum
        self.unit = unit
        super().__init__(GOAL_VALUE_ERROR.format(maximum=validation.format_limit(maximum)))


def list_categories(username: str, include_archived: bool = False) -> list[Category]:
    """Return this user's active categories, in the order they were added.

    Pass include_archived=True to get archived ones too (needed to read old entries).
    A name with no account has no paths: the list is empty.
    """
    paths = db.categories.c
    with db.get_engine().connect() as conn:
        user_id = _user_id(conn, username)
        if user_id is None:
            return []
        query = select(db.categories).where(paths.user_id == user_id).order_by(paths.position)
        if not include_archived:
            query = query.where(paths.archived.is_(False))
        rows = conn.execute(query).all()
        return _build_categories(conn, rows)


def list_archived_categories(username: str) -> list[Category]:
    """Return only this user's archived categories."""
    return [c for c in list_categories(username, include_archived=True) if c.archived]


def get_category(username: str, name: str, include_archived: bool = False) -> Category:
    """Return one of this user's categories by name, ignoring case and outer spaces.

    An archived category raises CategoryError unless include_archived=True,
    so nothing new can be logged into it by mistake.
    """
    wanted = name_key(name)
    for category in list_categories(username, include_archived=True):
        if name_key(category.name) == wanted:
            if category.archived and not include_archived:
                raise CategoryError(CATEGORY_ARCHIVED_ERROR.format(name=category.name))
            return category
    raise CategoryError(CATEGORY_NOT_FOUND_ERROR.format(name=name.strip()))


def add_template(username: str, template_name: str) -> Category:
    """Copy a ready-made template into this user's categories and return it."""
    try:
        template = templates.get_template(template_name)
    except ValueError as error:
        # Turn the "unknown template" error into one the UI knows how to show.
        raise CategoryError(str(error)) from None
    _save_new_category(username, template)
    return template


def add_custom_category(username: str, name: str, fields: list[Field]) -> Category:
    """Check a user-built category, save it, and return it (with cleaned-up field names).

    Field names like "Pages Read" are turned into "pages_read" first.
    Raises CategoryError on the first problem found.
    """
    category = Category(tidy_name(name), tuple(_clean_field(field) for field in fields))
    _check_custom_category(category)
    _save_new_category(username, category)
    return category


def fields_from_labels(specs: list[tuple[str, str, str | None]]) -> list[Field]:
    """Build fields from what the user typed: (label, type, unit), in any language.

    The label ("الألم") is what the user sees. The KEY saved in entries.csv must be
    English snake_case, so it is made for them: an English label gives a readable
    key ("Pages Read" -> "pages_read"), anything else gives "field_1", "field_2"...
    The user never sees the key. Labels are checked later, by add_custom_category.
    """
    fields: list[Field] = []
    used: set[str] = set()
    for position, (label, field_type, unit) in enumerate(specs, start=1):
        key = normalize_field_name(label)
        if not _is_valid_key(key) or key in used:
            key = f"field_{position}"  # always valid, and unique: positions never repeat
        used.add(key)
        fields.append(Field(key, field_type, unit, label))
    return fields


def set_daily_goal(username: str, name: str, goal: str) -> Category:
    """Set (or, with an empty `goal`, remove) the daily goal of one of the user's paths.

    The goal is for the path's MAIN field (core/quick_log.main_field), which must be a
    number: "120 minutes a day" makes sense, "4 out of 5 focus a day" doesn't.
    `goal` is the typed text, so Arabic digits work too. Returns the updated path.
    """
    # Imported here: quick_log imports entries, which imports this module (a cycle).
    from tracker.core import quick_log

    try:
        category = get_category(username, name)  # archived paths can't get a goal
    except CategoryError:
        raise CategoryError(CATEGORY_NOT_FOUND_ERROR.format(name=name.strip())) from None
    value: float | None = None
    if goal.strip():
        main = quick_log.main_field(category)
        if main.type != "number":
            raise CategoryError(GOAL_NEEDS_NUMBER_ERROR)
        # The same limit as one entry: a goal of 30 hours of sleep a day can't be met.
        maximum = units.max_for(main.unit)
        try:
            value = float(validation.parse_value("number", goal, main.unit))
        except validation.ValidationError:
            raise GoalValueError(maximum, main.unit) from None
        if value <= 0:
            raise GoalValueError(maximum, main.unit)

    with db.get_engine().begin() as conn:
        row = _find_row(conn, username, category.name)
        if row is None:  # deleted a moment ago, between the read and now
            raise CategoryError(CATEGORY_NOT_FOUND_ERROR.format(name=name.strip()))
        # Replace = delete the old daily goal, then add the new one (if any).
        goals = db.goals.c
        conn.execute(delete(db.goals).where(goals.category_id == row.id, goals.period == DAILY))
        if value is not None:
            conn.execute(insert(db.goals).values(category_id=row.id, period=DAILY, target=value))
    return Category(category.name, category.fields, category.archived, value)


def archive_category(username: str, name: str) -> Category:
    """Hide a category from daily use without deleting it or its entries. Return it."""
    return _set_archived(username, name, archived=True)


def restore_category(username: str, name: str) -> Category:
    """Bring an archived category back into daily use, in its old position. Return it."""
    return _set_archived(username, name, archived=False)


def normalize_field_name(raw: str) -> str:
    """Turn what the user typed into a field key: "Pages Read" -> "pages_read"."""
    # Spaces and dashes become one underscore each run, so "a  -  b" -> "a_b".
    return re.sub(r"[\s\-]+", "_", raw.strip().lower())


# ---------------- helpers ----------------


def tidy_name(name: str) -> str:
    """A name as it is saved: outer spaces gone, inner runs of spaces made one.

    "  نوم   يومي " -> "نوم يومي", so two names that only differ in spaces are the same.
    Only plain spaces are joined: a line break or tab inside the name must stay, so the
    hidden-characters check still refuses it (str.split() would have hidden it).
    """
    return re.sub(" {2,}", " ", name.strip())


def name_key(name: str) -> str:
    """The form used to compare names: "  Study " and "STUDY" both become "study"."""
    # casefold() is a stronger lower(): it also matches letters like "ß" and "ss".
    return tidy_name(name).casefold()


_name_key = name_key  # the old private name, still used inside this module


def _user_id(conn: Connection, username: str) -> int | None:
    """The id of this account, or None if there is no such account.

    A malformed name ("../sara") is refused loudly with ValueError, not just "not found":
    it can only come from a bug or an attack, and both should be noticed (defense in depth).
    """
    name = rules.normalize_username(username)
    if rules.validate_username(name):
        raise ValueError(f"Invalid username: {username!r}")
    return conn.execute(
        select(db.users.c.id).where(db.users.c.username == name)
    ).scalar_one_or_none()


def _find_row(conn: Connection, username: str, name: str) -> Row[Any] | None:
    """This user's path row with this name (ignoring case), or None.

    Filtering on user_id is what keeps users apart: only `username`'s rows can match.
    """
    user_id = _user_id(conn, username)
    if user_id is None:
        return None
    paths = db.categories.c
    return conn.execute(
        select(db.categories).where(paths.user_id == user_id, paths.name_key == _name_key(name))
    ).first()


def _save_new_category(username: str, category: Category) -> None:
    """Save a new path with its fields and goal, in ONE transaction.

    Refuses a name the user already uses, archived ones too: a second "Gym" would mix
    its entries with the old one. Raises LookupError if the account doesn't exist.
    """
    paths = db.categories.c
    try:
        with db.get_engine().begin() as conn:
            user_id = _user_id(conn, username)
            if user_id is None:
                raise LookupError(username)
            existing = _find_row(conn, username, category.name)
            if existing is not None:
                archived = existing.archived
                message = CATEGORY_IN_ARCHIVE_ERROR if archived else CATEGORY_EXISTS_ERROR
                raise CategoryError(message.format(name=existing.name))

            # New paths go last: one more than the biggest position so far (0 if none).
            last = conn.execute(
                select(func.coalesce(func.max(paths.position), 0)).where(paths.user_id == user_id)
            ).scalar_one()
            category_id = conn.execute(
                insert(db.categories).values(
                    user_id=user_id,
                    name=category.name,
                    name_key=_name_key(category.name),
                    archived=category.archived,
                    position=last + 1,
                )
            ).inserted_primary_key[0]
            conn.execute(
                insert(db.fields),
                [
                    {
                        "category_id": category_id,
                        "key": field.name,
                        "label": field.label,
                        "type": field.type,
                        "unit": field.unit,
                        "position": position,
                    }
                    for position, field in enumerate(category.fields)
                ],
            )
            if category.daily_goal is not None:
                conn.execute(
                    insert(db.goals).values(
                        category_id=category_id, period=DAILY, target=category.daily_goal
                    )
                )
    except IntegrityError:
        # The same name added twice at the same moment: the UNIQUE rule let one in.
        raise CategoryError(CATEGORY_EXISTS_ERROR.format(name=category.name)) from None


def _set_archived(username: str, name: str, archived: bool) -> Category:
    """Set one path's archived flag. Shared by archive and restore.

    `position` is not touched, so a restored path comes back in its old place.
    """
    with db.get_engine().begin() as conn:
        row = _find_row(conn, username, name)
        if row is None:
            raise CategoryError(CATEGORY_NOT_FOUND_ERROR.format(name=name.strip()))
        if row.archived == archived:
            message = ALREADY_ARCHIVED_ERROR if archived else NOT_ARCHIVED_ERROR
            raise CategoryError(message.format(name=row.name))
        conn.execute(
            update(db.categories).where(db.categories.c.id == row.id).values(archived=archived)
        )
        return _build_categories(conn, [_find_row(conn, username, name)])[0]


def _build_categories(conn: Connection, rows: list[Row[Any]]) -> list[Category]:
    """Turn path rows into Category objects, with their fields and daily goals.

    Two queries for ALL the paths (not two per path): the fields, then the goals.
    """
    ids = [row.id for row in rows]
    if not ids:
        return []
    fields_by_path: dict[int, list[Field]] = defaultdict(list)
    field_rows = conn.execute(
        select(db.fields)
        .where(db.fields.c.category_id.in_(ids))
        .order_by(db.fields.c.category_id, db.fields.c.position)
    )
    for field in field_rows:
        fields_by_path[field.category_id].append(
            Field(field.key, field.type, field.unit, field.label)
        )
    goals = db.goals.c
    goal_rows = conn.execute(
        select(goals.category_id, goals.target).where(
            goals.category_id.in_(ids), goals.period == DAILY
        )
    )
    # A comprehension, not dict(result): a result has a .keys() method (its column
    # names), so dict() would mistake it for a dictionary and fail.
    daily_goals = {row.category_id: row.target for row in goal_rows}
    return [
        Category(row.name, tuple(fields_by_path[row.id]), row.archived, daily_goals.get(row.id))
        for row in rows
    ]


def _clean_field(field: Field) -> Field:
    """Normalize the field name, tidy the unit and label (blank -> None)."""
    unit = field.unit.strip() if field.unit else None
    # Squeeze runs of spaces in the label: "  عدد   الصفحات " -> "عدد الصفحات".
    label = re.sub(r"\s+", " ", field.label).strip() if field.label else None
    return Field(normalize_field_name(field.name), field.type.strip(), unit or None, label or None)


def _check_custom_category(category: Category) -> None:
    """Raise CategoryError if the name or any field breaks the rules."""
    if not 1 <= len(category.name) <= config.CATEGORY_NAME_MAX_LENGTH:
        raise CategoryError(CATEGORY_NAME_ERROR)
    if _has_control_characters(category.name):
        raise CategoryError(CATEGORY_NAME_CHARS_ERROR)
    if not 1 <= len(category.fields) <= config.MAX_FIELDS_PER_CATEGORY:
        raise CategoryError(FIELD_COUNT_ERROR)

    seen: set[str] = set()
    seen_labels: set[str] = set()
    for field in category.fields:
        _check_field(field)
        if field.name in seen:
            raise CategoryError(FIELD_DUPLICATE_ERROR.format(name=field.name))
        seen.add(field.name)
        if field.label is not None:
            # Two fields both called "الألم" would be impossible to tell apart on screen.
            if field.label.casefold() in seen_labels:
                raise CategoryError(FIELD_LABEL_DUPLICATE_ERROR.format(name=field.label))
            seen_labels.add(field.label.casefold())


def _check_field(field: Field) -> None:
    """Raise CategoryError if one field's name, type or unit is invalid."""
    if not _is_valid_key(field.name):
        raise CategoryError(FIELD_NAME_ERROR.format(name=field.name))
    if field.label is not None and (
        not 1 <= len(field.label) <= config.FIELD_NAME_MAX_LENGTH
        or _has_control_characters(field.label)
    ):
        raise CategoryError(FIELD_LABEL_ERROR)
    if field.type not in config.FIELD_TYPES:
        raise CategoryError(FIELD_TYPE_ERROR)
    if field.unit is not None and (
        field.type != "number" or len(field.unit) > config.FIELD_NAME_MAX_LENGTH
    ):
        raise CategoryError(FIELD_UNIT_ERROR)


def _is_valid_key(key: str) -> bool:
    """True if `key` can be saved as a field key: English snake_case, not too long."""
    return len(key) <= config.FIELD_NAME_MAX_LENGTH and _FIELD_NAME_REGEX.fullmatch(key) is not None


def _has_control_characters(text: str) -> bool:
    """True if `text` holds control or invisible format characters (category "C").

    New lines, NUL, or right-to-left marks in a name can break the layout or make
    two different names look the same, so names may not contain them.
    """
    return any(unicodedata.category(char).startswith("C") for char in text)
