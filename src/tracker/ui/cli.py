"""The command-line interface: menus that connect the user to auth/ and core/.

This module holds no app rules. It asks, calls the right function, and shows the
result or the error message. Every rule lives in auth/ and core/, so the Phase 3
web app can replace this file without changing anything underneath.
"""

from datetime import date
from pathlib import Path

from tracker import config
from tracker.auth import accounts, rules
from tracker.core import categories, entries, export, templates
from tracker.core.categories import CategoryError
from tracker.core.entries import Entry, EntryError
from tracker.core.templates import Category, Field
from tracker.core.validation import FieldValue, ValidationError, parse_value
from tracker.ui import texts
from tracker.ui.console import Console

# Shown in the start menu; the order matches the menu numbers.
_START_OPTIONS = [texts.SIGN_UP, texts.LOG_IN, texts.FORGOT_PASSWORD]
_MAIN_OPTIONS = [texts.LOG_ENTRY, texts.RECENT_ENTRIES, texts.MANAGE_CATEGORIES, texts.ACCOUNT]
_RECENT_LIMIT = 10
_FEW_CODES = 2


def run(console: Console) -> None:
    """Show the start menu until the user quits. Entry point of the whole CLI."""
    console.show(texts.WELCOME)
    while True:
        choice = choose(console, texts.START_TITLE, _START_OPTIONS, back_label=texts.QUIT)
        if choice is None:
            console.show(texts.BYE)
            return
        actions = [sign_up, log_in, recover]
        username = actions[choice](console)
        if username is not None:
            main_menu(console, username)


# ---------------- start menu ----------------


def sign_up(console: Console) -> str | None:
    """Create an account, show its recovery codes once, and return the username."""
    username = _ask_valid_username(console)
    password = ask_new_password(console)
    try:
        account = accounts.create_account(username, password)
    except accounts.AccountError as error:
        show_messages(console, error.messages)
        return None

    console.show(texts.CODES_TITLE)
    for code in account.recovery_codes:
        console.show(f"  {code}")
    console.show(texts.CODES_WARNING)
    console.ask(texts.CODES_SAVED)  # Wait, so the codes don't scroll away unsaved.

    console.show(texts.WELCOME_USER.format(name=account.username))
    console.show(texts.FIRST_CATEGORIES)
    add_templates(console, account.username)
    return account.username


def log_in(console: Console) -> str | None:
    """Ask for username and password. Return the username, or None if login failed."""
    username = console.ask(texts.USERNAME)
    password = console.ask_secret(texts.PASSWORD)
    try:
        name = accounts.login(username, password)
    except accounts.LoginError as error:
        console.show(str(error))  # Always the generic message (or the lock message).
        return None
    console.show(texts.WELCOME_USER.format(name=name))
    return name


def recover(console: Console) -> str | None:
    """Reset a forgotten password with a recovery code, then log the user in."""
    username = console.ask(texts.USERNAME)
    code = console.ask(texts.RECOVERY_CODE)
    new_password = ask_new_password(console)
    try:
        left = accounts.recover_account(username, code, new_password)
    except accounts.AccountError as error:
        show_messages(console, error.messages)
        return None

    console.show(texts.RECOVERED.format(left=left))
    if left <= _FEW_CODES:
        console.show(texts.FEW_CODES_LEFT)
    return rules.normalize_username(username)


# ---------------- main menu ----------------


def main_menu(console: Console, username: str) -> None:
    """The logged-in menu. Returns on log out, or after the account is deleted."""
    while True:
        title = texts.MAIN_TITLE.format(name=username)
        choice = choose(console, title, _MAIN_OPTIONS, back_label=texts.LOG_OUT)
        if choice is None:
            return
        if choice == 0:
            log_entry(console, username)
        elif choice == 1:
            recent_entries(console, username)
        elif choice == 2:
            manage_categories(console, username)
        elif account_menu(console, username):  # True means the account was deleted.
            return


# ---------------- entries ----------------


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


# ---------------- categories ----------------


def manage_categories(console: Console, username: str) -> None:
    """List the user's categories and let them add, archive or restore some."""
    options = [texts.ADD_TEMPLATE, texts.ADD_CUSTOM, texts.ARCHIVE, texts.RESTORE]
    actions = [add_templates, add_custom_category, archive_category, restore_category]
    while True:
        _show_category_lists(console, username)
        choice = choose(console, "", options)
        if choice is None:
            return
        actions[choice](console, username)


def add_templates(console: Console, username: str) -> None:
    """Let the user add ready-made categories, one after another, until Back."""
    while True:
        taken = {c.name for c in categories.list_categories(username, include_archived=True)}
        available = [name for name in templates.list_templates() if name not in taken]
        if not available:
            console.show(texts.ALL_TEMPLATES_ADDED)
            return
        choice = choose(console, texts.WHICH_TEMPLATE, available)
        if choice is None:
            return
        added = categories.add_template(username, available[choice])
        console.show(texts.ADDED.format(name=added.name))


def add_custom_category(console: Console, username: str) -> None:
    """Ask for a name and fields, then create the user's own category."""
    name = console.ask(texts.CATEGORY_NAME)
    fields: list[Field] = []
    while len(fields) < config.MAX_FIELDS_PER_CATEGORY:
        field_name = console.ask(texts.FIELD_NAME.format(number=len(fields) + 1)).strip()
        if not field_name:
            break
        type_choice = choose(
            console, texts.FIELD_TYPE.format(name=field_name), list(config.FIELD_TYPES)
        )
        if type_choice is None:
            continue
        field_type = config.FIELD_TYPES[type_choice]
        unit = console.ask(texts.FIELD_UNIT) if field_type == "number" else None
        fields.append(Field(field_name, field_type, unit))

    if not fields:
        console.show(texts.NEED_ONE_FIELD)
        return
    try:
        added = categories.add_custom_category(username, name, fields)
    except CategoryError as error:
        console.show(str(error))
        return
    console.show(texts.ADDED.format(name=added.name))


def archive_category(console: Console, username: str) -> None:
    """Pick an active category and archive it (after confirming)."""
    active = categories.list_categories(username)
    if not active:
        console.show(texts.NO_CATEGORIES)
        return
    choice = choose(console, texts.WHICH_ARCHIVE, [c.name for c in active])
    if choice is None:
        return
    console.show(texts.ARCHIVE_NOTE)
    if ask_yes_no(console, f"{texts.ARCHIVE} '{active[choice].name}'?"):
        archived = categories.archive_category(username, active[choice].name)
        console.show(texts.ARCHIVED.format(name=archived.name))


def restore_category(console: Console, username: str) -> None:
    """Pick an archived category and bring it back."""
    archived = categories.list_archived_categories(username)
    if not archived:
        console.show(texts.NOTHING_ARCHIVED)
        return
    choice = choose(console, texts.WHICH_RESTORE, [c.name for c in archived])
    if choice is None:
        return
    restored = categories.restore_category(username, archived[choice].name)
    console.show(texts.RESTORED.format(name=restored.name))


def _show_category_lists(console: Console, username: str) -> None:
    """Print the user's active and archived category names."""
    active = [c.name for c in categories.list_categories(username)]
    archived = [c.name for c in categories.list_archived_categories(username)]
    console.show(texts.CATEGORIES_TITLE)
    console.show(texts.ACTIVE_LIST.format(names=", ".join(active) or texts.NONE))
    console.show(texts.ARCHIVED_LIST.format(names=", ".join(archived) or texts.NONE))


# ---------------- account ----------------


def account_menu(console: Console, username: str) -> bool:
    """Account settings. Return True if the account was deleted (so: log out)."""
    options = [
        texts.CHANGE_PASSWORD,
        texts.NEW_CODES,
        texts.EXPORT,
        texts.TIME_ZONE,
        texts.DELETE_ACCOUNT,
    ]
    choice = choose(console, texts.ACCOUNT_TITLE, options)
    if choice is None:
        return False
    if choice == 4:
        return delete_account(console, username)

    actions = [change_password, new_recovery_codes, export_data, change_time_zone]
    actions[choice](console, username)
    return False


def change_password(console: Console, username: str) -> None:
    """Ask for the current and the new password, then change it."""
    old = console.ask_secret(texts.CURRENT_PASSWORD)
    new = ask_new_password(console)
    try:
        accounts.change_password(username, old, new)
    except accounts.AccountError as error:
        show_messages(console, error.messages)
        return
    console.show(texts.PASSWORD_CHANGED)


def new_recovery_codes(console: Console, username: str) -> None:
    """Replace the recovery codes (needs the password) and show the new ones once."""
    password = console.ask_secret(texts.CURRENT_PASSWORD)
    try:
        codes = accounts.regenerate_recovery_codes(username, password)
    except accounts.AccountError as error:
        show_messages(console, error.messages)
        return
    console.show(texts.CODES_TITLE)
    for code in codes:
        console.show(f"  {code}")
    console.show(texts.CODES_WARNING)
    console.show(texts.OLD_CODES_STOP)
    console.ask(texts.CODES_SAVED)


def export_data(console: Console, username: str) -> None:
    """Ask where to save, then write the user's data export there."""
    default = default_export_folder()
    raw = console.ask(texts.EXPORT_FOLDER.format(default=default)).strip()
    # expanduser turns "~/Desktop" into the real home folder path.
    folder = Path(raw).expanduser() if raw else default
    path = export.export_user_data(username, folder)
    console.show(texts.EXPORTED.format(path=path))


def change_time_zone(console: Console, username: str) -> None:
    """Show the current time zone and let the user change it."""
    console.show(texts.CURRENT_TIME_ZONE.format(zone=entries.get_timezone(username)))
    new_zone = console.ask(texts.NEW_TIME_ZONE).strip()
    if not new_zone:
        return
    try:
        entries.set_timezone(username, new_zone)
    except EntryError as error:
        console.show(str(error))
        return
    console.show(texts.SAVED)


def delete_account(console: Console, username: str) -> bool:
    """Warn, ask for the username and password, then delete. Return True if deleted."""
    console.show(texts.DELETE_WARNING)
    confirmation = console.ask(texts.TYPE_USERNAME)
    password = console.ask_secret(texts.CURRENT_PASSWORD)
    try:
        accounts.delete_account(username, password, confirmation)
    except accounts.AccountError as error:
        show_messages(console, error.messages)
        return False
    console.show(texts.ACCOUNT_DELETED)
    return True


def default_export_folder() -> Path:
    """The user's Downloads folder if it exists, otherwise their home folder."""
    downloads = Path.home() / "Downloads"
    return downloads if downloads.is_dir() else Path.home()


# ---------------- small helpers ----------------


def choose(
    console: Console, title: str, options: list[str], back_label: str = texts.BACK
) -> int | None:
    """Show a numbered menu and return the chosen index (0-based), or None for back.

    Options are shown from 1; "0" is always back (or quit). Re-asks until valid.
    """
    if title:
        console.show(title)
    for number, option in enumerate(options, start=1):
        console.show(f"{number}) {option}")
    console.show(f"0) {back_label}")

    while True:
        answer = console.ask(texts.CHOOSE).strip()
        if answer == "0":
            return None
        if answer.isdecimal() and 1 <= int(answer) <= len(options):
            return int(answer) - 1
        console.show(texts.INVALID_CHOICE)


def ask_yes_no(console: Console, question: str) -> bool:
    """Ask a yes/no question. Only a clear yes returns True; anything else is no."""
    answer = console.ask(question + texts.YES_NO).strip().lower()
    if answer in {"y", "yes"}:
        return True
    console.show(texts.CANCELLED)
    return False


def ask_new_password(console: Console) -> str:
    """Ask for a new password twice, hidden. Re-asks until it is strong and both match."""
    while True:
        password = console.ask_secret(texts.NEW_PASSWORD)
        problems = rules.validate_password(password)
        if problems:
            show_messages(console, problems)
            continue
        if console.ask_secret(texts.REPEAT_PASSWORD) != password:
            console.show(texts.PASSWORDS_DIFFER)
            continue
        return password


def _ask_valid_username(console: Console) -> str:
    """Ask for a username until it follows the rules. Return it normalized."""
    while True:
        name = rules.normalize_username(console.ask(texts.USERNAME))
        problems = rules.validate_username(name)
        if not problems:
            return name
        show_messages(console, problems)


def show_messages(console: Console, messages: list[str]) -> None:
    """Show each message on its own line."""
    for message in messages:
        console.show(f"- {message}")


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
