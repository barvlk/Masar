"""Quick log: the rules behind the "log in two taps" window.

Three questions, answered the same way for template and custom categories:
1. Which field is the category's MAIN field (the one shown first)?
2. Which ready-made values (preset buttons) does that field get?
3. What did the user type last time in each text field (to fill it in again)?

No web code here: the web page asks these functions and only draws the answers.
"""

from collections.abc import Iterable, Mapping

from tracker.core.entries import Entry
from tracker.core.templates import Category, Field
from tracker.core.validation import FieldValue

# Which field type wins when picking the main field. A number is the most useful
# "how much did I do" answer, then a 1-5 score, then a yes/no, then free text.
_MAIN_FIELD_ORDER = ("number", "scale", "yes/no", "text")

# Preset buttons for number fields, by unit. Chosen to cover common sessions:
# a short study block to a long one, a short night to a long one.
_NUMBER_PRESETS: dict[str | None, tuple[int, ...]] = {
    "minutes": (15, 30, 45, 60, 90),
    "hours": (5, 6, 7, 8, 9),
}
_DEFAULT_NUMBER_PRESETS = (1, 2, 3, 5, 10)  # any other unit (lessons, pages...) or none


def main_field(category: Category) -> Field:
    """Return the field shown first in the quick log.

    Rule: the FIRST field of the best type, in the user's own field order.
    So Study gives "duration", Sleep gives "hours", and a custom category
    ("Reading": title, pages, rating) gives "pages". The user controls the
    result by the order of the fields, with no extra setting to learn.
    """
    for field_type in _MAIN_FIELD_ORDER:
        for field in category.fields:
            if field.type == field_type:
                return field
    # Unreachable for a saved category (1-10 fields, all of known types), but
    # an explicit error is clearer than returning None and crashing later.
    raise ValueError(f"Category {category.name!r} has no fields")


def other_fields(category: Category) -> tuple[Field, ...]:
    """Return every field except the main one, in their order: the "more details" part."""
    main = main_field(category)
    return tuple(field for field in category.fields if field != main)


def preset_values(field: Field) -> tuple[FieldValue, ...]:
    """Return the ready-made answers for `field`, as buttons to tap.

    Text fields get none: there is nothing sensible to guess, so they stay a box.
    """
    if field.type == "number":
        return _NUMBER_PRESETS.get(field.unit, _DEFAULT_NUMBER_PRESETS)
    if field.type == "scale":
        return (1, 2, 3, 4, 5)
    if field.type == "yes/no":
        return (True, False)
    return ()


def last_text_values(entries: Iterable[Entry], category: Category) -> dict[str, str]:
    """Return the most recent value of each text field in `category`, to fill in again.

    Only text fields: a subject or a place is usually the same as last time,
    but a duration or a score is a new answer each time, so it isn't guessed.
    "Most recent" = latest date; for the same date, the one saved last.
    """
    text_fields = {field.name for field in category.fields if field.type == "text"}
    own = [entry for entry in entries if entry.category == category.name]
    # sorted() keeps the file order for equal dates (it is "stable"), so after
    # sorting by date, the last item of a day is still the one saved last.
    newest_first = reversed(sorted(own, key=lambda entry: entry.date))
    found: dict[str, str] = {}
    for entry in newest_first:
        for name, value in _text_items(entry.values, text_fields):
            found.setdefault(name, value)  # keep only the first (= newest) value
        if found.keys() == text_fields:
            break  # every text field has a value: no need to look further back
    return found


def _text_items(values: Mapping[str, FieldValue], names: set[str]) -> list[tuple[str, str]]:
    """Return the (name, value) pairs of `values` that are non-empty text fields in `names`."""
    return [(name, value) for name, value in values.items() if name in names and value]
