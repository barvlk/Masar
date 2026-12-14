"""CLI screens for daily entries: log a new one, see the latest, edit or delete one."""

from datetime import date

from tracker.core import categories, entries
from tracker.core.categories import CategoryError
from tracker.core.entries import Entry, EntryError
from tracker.core.templates import Category, Field
from tracker.core.validation import FieldValue, ValidationError, parse_value
from tracker.ui import texts
from tracker.ui.console import Console
from tracker.ui.prompts import ask_yes_no, choose

_RECENT_LIMIT = 10


def log_entry(console: Console, username: str) -> None:
    """Pick a category, a date and fill its fields, then save a new entry."""
    active = categories.list_categories(username)
    if not active:
        console.show(texts.NO_CATEGORIES)
        return
    choice = choose(console, texts.WHICH_CATEGORY, [c.name for c in active])
    if choice is None:
        return

    category = active[choice]
    entry_date = ask_entry_date(console, username)
    raw_values = ask_field_values(console, category)
    try:
        entries.add_entry(username, category.name, raw_values, entry_date)
    except (EntryError, CategoryError) as error:
        console.show(str(error))
        return
    console.show(texts.SAVED)


def recent_entries(console: Console, username: str) -> None:
    """Show the latest entries and let the user edit or delete one."""
    latest = entries.list_entries(username)[:_RECENT_LIMIT]
    if not latest:
        console.show(texts.NO_ENTRIES)
        return
    choice = choose(console, texts.RECENT_TITLE, [describe_entry(e) for e in latest])
    if choice is None:
        return

    entry = latest[choice]
    action = choose(console, texts.WHAT_TO_DO, [texts.EDIT, texts.DELETE])
    if action == 0:
        _edit_entry(console, username, entry)
    elif action == 1 and ask_yes_no(console, texts.CONFIRM_DELETE_ENTRY):
        entries.delete_entry(username, entry.entry_id)
        console.show(texts.DELETED)


def _edit_entry(console: Console, username: str, entry: Entry) -> None:
    """Ask for new values (Enter keeps each old one) and save them."""
    # include_archived: fixing an old entry is fine even if its category was archived.
    category = categories.get_category(username, entry.category, include_archived=True)
    raw_values = ask_field_values(console, category, current=entry.values)
    try:
        entries.update_entry(username, entry.entry_id, raw_values)
    except EntryError as error:
        console.show(str(error))
        return
    console.show(texts.SAVED)


def ask_entry_date(console: Console, username: str) -> date | None:
    """Ask for a date. Return None for today, or a past date. Re-asks until valid."""
    while True:
        raw = console.ask(texts.ENTRY_DATE).strip()
        if not raw:
            return None
        try:
            chosen = date.fromisoformat(raw)
        except ValueError:
            console.show(texts.BAD_DATE)
            continue
        if chosen > entries.today(username):
            console.show(texts.FUTURE_DATE)
            continue
        return chosen


def ask_field_values(
    console: Console, category: Category, current: dict[str, FieldValue] | None = None
) -> dict[str, str]:
    """Ask for each field of the category. Return {field name: typed text}.

    Each answer is checked as soon as it's typed, so a mistake is fixed right away
    instead of after filling every field. Enter skips a field (or keeps its value).
    """
    values: dict[str, str] = {}
    for field in category.fields:
        if current is not None and field.name in current:
            hint = texts.KEEP_HINT.format(value=entries.value_to_text(current[field.name]))
        else:
            hint = texts.SKIP_HINT
        prompt = f"{describe_field(field)}{hint}: "

        while True:
            raw = console.ask(prompt)
            if not raw.strip():
                break  # Skipped (or kept).
            try:
                parse_value(field.type, raw)
            except ValidationError as error:
                console.show(str(error))
                continue
            values[field.name] = raw
            break
    return values


def describe_field(field: Field) -> str:
    """How a field is shown when asking for it: "duration (number, minutes)"."""
    details = texts.FIELD_HINTS[field.type]
    if field.unit:
        details += f", {field.unit}"
    return f"{field.name} ({details})"


def describe_entry(entry: Entry) -> str:
    """One line for an entry: "2026-12-14  Study: duration=45, focus=4"."""
    values = ", ".join(
        f"{name}={entries.value_to_text(value)}" for name, value in entry.values.items()
    )
    return f"{entry.date}  {entry.category}: {values}"
