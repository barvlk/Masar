"""Each user's own categories: picked from templates or built from scratch.

Saved in data/users/<username>/config.json as:
    {"categories": [{"name": "Study", "fields": [...], "archived": false}]}

Every function takes the username and only touches that user's file, so one user
can never read or change another user's categories.

Categories are never deleted, only archived (soft delete): an archived category is
hidden from daily use, but its definition stays, so its old entries keep their
field types and old reports stay correct. It can be restored at any time.
"""

import re
import unicodedata
from dataclasses import asdict
from pathlib import Path
from typing import Any

from tracker import config
from tracker.core import templates
from tracker.core.templates import Category, Field
from tracker.storage import file_storage

CONFIG_FILENAME = "config.json"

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
GOAL_VALUE_ERROR = f"The daily goal must be a number above 0 and at most {config.NUMBER_MAX:,}."

_FIELD_NAME_REGEX = re.compile(r"[a-z][a-z0-9_]*")


class CategoryError(Exception):
    """Raised when a category can't be added or found. The message is safe to show the user."""


def list_categories(username: str, include_archived: bool = False) -> list[Category]:
    """Return this user's active categories, in the order they were added.

    Pass include_archived=True to get archived ones too (needed to read old entries).
    """
    data = _load(username)
    all_categories = [_category_from_dict(item) for item in data["categories"]]
    if include_archived:
        return all_categories
    return [category for category in all_categories if not category.archived]


def list_archived_categories(username: str) -> list[Category]:
    """Return only this user's archived categories."""
    return [c for c in list_categories(username, include_archived=True) if c.archived]


def get_category(username: str, name: str, include_archived: bool = False) -> Category:
    """Return one of this user's categories by name, ignoring case and outer spaces.

    An archived category raises CategoryError unless include_archived=True,
    so nothing new can be logged into it by mistake.
    """
    wanted = name.strip().casefold()
    for category in list_categories(username, include_archived=True):
        if category.name.casefold() == wanted:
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
    category = Category(name.strip(), tuple(_clean_field(field) for field in fields))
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
    from tracker.core import quick_log, validation

    data = _load(username)
    item = _find(data, name)
    if item is None or item.get("archived", False):
        raise CategoryError(CATEGORY_NOT_FOUND_ERROR.format(name=name.strip()))
    if goal.strip():
        if quick_log.main_field(_category_from_dict(item)).type != "number":
            raise CategoryError(GOAL_NEEDS_NUMBER_ERROR)
        try:
            value = float(validation.parse_value("number", goal))
        except validation.ValidationError:
            raise CategoryError(GOAL_VALUE_ERROR) from None
        if value <= 0:
            raise CategoryError(GOAL_VALUE_ERROR)
        item["daily_goal"] = value
    else:
        item.pop("daily_goal", None)  # no goal: the key is simply not there
    file_storage.write_json(_config_path(username), data)
    return _category_from_dict(item)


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


def _config_path(username: str) -> Path:
    """Path of this user's config.json. user_file blocks path traversal."""
    return file_storage.user_file(username, CONFIG_FILENAME)


def _load(username: str) -> dict[str, Any]:
    """Load this user's config.json and make sure the categories list exists."""
    data = file_storage.read_json(_config_path(username))
    data.setdefault("categories", [])
    return data


def _save_new_category(username: str, category: Category) -> None:
    """Append a category to the user's file, refusing a name they already use.

    Archived names count too: a second "Gym" would mix its entries with the old one.
    """
    data = _load(username)
    existing = _find(data, category.name)
    if existing is not None:
        message = CATEGORY_IN_ARCHIVE_ERROR if existing.get("archived") else CATEGORY_EXISTS_ERROR
        raise CategoryError(message.format(name=existing["name"]))

    data["categories"].append(asdict(category))
    file_storage.write_json(_config_path(username), data)


def _set_archived(username: str, name: str, archived: bool) -> Category:
    """Set one category's archived flag and save. Shared by archive and restore."""
    data = _load(username)
    item = _find(data, name)
    if item is None:
        raise CategoryError(CATEGORY_NOT_FOUND_ERROR.format(name=name.strip()))
    if item.get("archived", False) == archived:
        message = ALREADY_ARCHIVED_ERROR if archived else NOT_ARCHIVED_ERROR
        raise CategoryError(message.format(name=item["name"]))

    # The item stays where it is in the list, so a restored category keeps its position.
    item["archived"] = archived
    file_storage.write_json(_config_path(username), data)
    return _category_from_dict(item)


def _find(data: dict[str, Any], name: str) -> dict[str, Any] | None:
    """Return the saved category dict with this name (ignoring case), or None."""
    wanted = name.strip().casefold()
    for item in data["categories"]:
        if item["name"].casefold() == wanted:
            return item
    return None


def _category_from_dict(item: dict[str, Any]) -> Category:
    """Rebuild a Category from its JSON form (the opposite of asdict)."""
    # Field(**field) passes each dict key as a keyword: Field(name=..., type=..., unit=...).
    fields = tuple(Field(**field) for field in item["fields"])
    # .get with a default: files saved before archiving existed have no "archived" key,
    # and they must keep working (backward compatibility).
    return Category(item["name"], fields, item.get("archived", False), item.get("daily_goal"))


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
