"""The command-line interface: the start menu, and the main menu that opens the others.

The UI holds no app rules. It asks, calls the right function in auth/ or core/,
and shows the result or the error message, so the Phase 3 web app can replace
ui/ without changing anything underneath.

Each part of the main menu has its own module:
    entries_menu.py     log, list, edit and delete entries
    categories_menu.py  templates, custom categories, archive and restore
    reports_menu.py     weekly report, charts, correlation
    library_menu.py     browse, add, rate and delete resources
    account_menu.py     password, export, time zone, delete
    prompts.py          small helpers they all share (choose, yes/no, passwords)
"""

from tracker.auth import accounts, rules
from tracker.services import notices
from tracker.ui import (
    account_menu,
    categories_menu,
    entries_menu,
    library_menu,
    reports_menu,
    texts,
)
from tracker.ui.console import Console
from tracker.ui.prompts import ask_new_password, ask_yes_no, choose, show_messages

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
# The CLI is in English (see CLAUDE.md), so its emails are too.
EMAIL_LANGUAGE = "en"


def run(console: Console) -> None:
    """Show the start menu until the user quits. Entry point of the whole CLI."""
    console.show(texts.WELCOME)
    while True:
        choice = choose(console, texts.START_TITLE, _START_OPTIONS, back_label=texts.QUIT)
        if choice is None:
            console.show(texts.BYE)
            return
        actions = [sign_up, log_in, forgot_password]
        username = actions[choice](console)
        if username is not None:
            main_menu(console, username)


# ---------------- start menu ----------------


def sign_up(console: Console) -> None:
    """Create an account and email the confirmation link. Never logs in.

    Returns None on purpose: an account can do nothing until its email is confirmed
    (the user's rule), so the next step is opening the link, then logging in.
    """
    username = _ask_valid_username(console)
    email = _ask_valid_email(console)
    password = ask_new_password(console)
    try:
        name = accounts.create_account(username, password, email)
    except accounts.AccountError as error:
        show_messages(console, error.messages)
        return None
    _send_verification(name)
    console.show(texts.CHECK_EMAIL.format(email=rules.normalize_email(email)))
    return None


def log_in(console: Console) -> str | None:
    """Ask for username and password. Return the username, or None if login failed.

    A right password with an unconfirmed email still doesn't get in: the user is
    offered a new link instead.
    """
    username = console.ask(texts.USERNAME)
    password = console.ask_secret(texts.PASSWORD)
    try:
        name = accounts.login(username, password)
    except accounts.LoginError as error:
        console.show(str(error))  # Always the generic message (or the lock message).
        return None
    summary = accounts.account_summary(name)
    if not summary["email_verified"]:
        console.show(texts.NOT_VERIFIED.format(email=summary["email"]))
        if ask_yes_no(console, texts.RESEND_LINK):
            _send_verification(name)
            console.show(texts.LINK_SENT)
        return None
    console.show(texts.WELCOME_USER.format(name=name))
    return name


def forgot_password(console: Console) -> None:
    """Email a password reset link. The answer is the same whether the email exists or not.

    The new password is chosen in the browser, from the link: the CLI never sees it.
    """
    email = console.ask(texts.EMAIL)
    found = accounts.password_reset_token(email)
    if found is not None:
        token, address = found
        notices.send_quietly(notices.reset_message, token, address, EMAIL_LANGUAGE)
    console.show(texts.RESET_SENT)
    return None


def _send_verification(username: str) -> None:
    """Make a fresh confirmation link for the account and email it."""
    found = accounts.verification_link_token(username)
    if found is not None:
        token, address = found
        notices.send_quietly(notices.verification_message, token, address, EMAIL_LANGUAGE)


def _ask_valid_email(console: Console) -> str:
    """Ask for an email until it looks valid. Return it normalized."""
    while True:
        email = rules.normalize_email(console.ask(texts.EMAIL))
        problems = rules.validate_email(email)
        if not problems:
            return email
        show_messages(console, problems)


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
