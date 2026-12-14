"""The command-line interface: the start menu, and the main menu that opens the others.

The UI holds no app rules. It asks, calls the right function in auth/ or core/,
and shows the result or the error message, so the Phase 3 web app can replace
ui/ without changing anything underneath.

Each part of the main menu has its own module:
    entries_menu.py     log, list, edit and delete entries
    categories_menu.py  templates, custom categories, archive and restore
    reports_menu.py     weekly report, charts, correlation
    library_menu.py     browse, add, rate and delete resources
    account_menu.py     password, recovery codes, export, time zone, delete
    prompts.py          small helpers they all share (choose, yes/no, passwords)
"""

from tracker.auth import accounts, rules
from tracker.ui import (
    account_menu,
    categories_menu,
    entries_menu,
    library_menu,
    reports_menu,
    texts,
)
from tracker.ui.console import Console
from tracker.ui.prompts import ask_new_password, choose, show_messages

# Shown in the start menu; the order matches the menu numbers.
_START_OPTIONS = [texts.SIGN_UP, texts.LOG_IN, texts.FORGOT_PASSWORD]
_MAIN_OPTIONS = [
    texts.LOG_ENTRY,
    texts.RECENT_ENTRIES,
    texts.REPORTS,
    texts.LIBRARY,
    texts.MANAGE_CATEGORIES,
    texts.ACCOUNT,
]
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
    categories_menu.add_templates(console, account.username)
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


def _ask_valid_username(console: Console) -> str:
    """Ask for a username until it follows the rules. Return it normalized."""
    while True:
        name = rules.normalize_username(console.ask(texts.USERNAME))
        problems = rules.validate_username(name)
        if not problems:
            return name
        show_messages(console, problems)


# ---------------- main menu ----------------


def main_menu(console: Console, username: str) -> None:
    """The logged-in menu. Returns on log out, or after the account is deleted."""
    while True:
        title = texts.MAIN_TITLE.format(name=username)
        choice = choose(console, title, _MAIN_OPTIONS, back_label=texts.LOG_OUT)
        if choice is None:
            return
        if choice == 0:
            entries_menu.log_entry(console, username)
        elif choice == 1:
            entries_menu.recent_entries(console, username)
        elif choice == 2:
            reports_menu.reports_menu(console, username)
        elif choice == 3:
            library_menu.library_menu(console, username)
        elif choice == 4:
            categories_menu.manage_categories(console, username)
        elif account_menu.account_menu(console, username):  # True: the account was deleted.
            return
