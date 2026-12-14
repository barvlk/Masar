"""CLI screens for the account: password, recovery codes, export, time zone, delete."""

from tracker.auth import accounts
from tracker.core import entries, export
from tracker.core.entries import EntryError
from tracker.ui import texts
from tracker.ui.console import Console
from tracker.ui.prompts import ask_folder, ask_new_password, choose, show_messages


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
    folder = ask_folder(console, texts.EXPORT_FOLDER)
    try:
        path = export.export_user_data(username, folder)
    except OSError as error:
        # The folder is typed by the user, so it may be read-only, a file, or on a full
        # disk. That is a normal situation, not a bug: explain it and go back to the menu.
        # strerror is the short reason ("Permission denied"); some OSErrors don't have one.
        console.show(texts.SAVE_FAILED.format(reason=error.strerror or error))
        return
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
