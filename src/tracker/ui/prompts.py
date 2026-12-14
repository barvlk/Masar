"""Small question helpers shared by every CLI menu: numbered choices, yes/no, passwords.

They only talk to the Console, so they work the same in the real terminal and in tests.
"""

from datetime import date
from pathlib import Path

from tracker.auth import rules
from tracker.ui import texts
from tracker.ui.console import Console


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


def show_messages(console: Console, messages: list[str]) -> None:
    """Show each message on its own line."""
    for message in messages:
        console.show(f"- {message}")


def ask_past_date(console: Console, prompt: str, today: date) -> date | None:
    """Ask for a date up to `today`. Return None if left empty. Re-asks until valid."""
    while True:
        raw = console.ask(prompt).strip()
        if not raw:
            return None
        try:
            chosen = date.fromisoformat(raw)
        except ValueError:
            console.show(texts.BAD_DATE)
            continue
        if chosen > today:
            console.show(texts.FUTURE_DATE)
            continue
        return chosen


def ask_folder(console: Console, prompt: str) -> Path:
    """Ask for a folder to save in. Enter means the default (Downloads, or home)."""
    default = default_export_folder()
    raw = console.ask(prompt.format(default=default)).strip()
    # expanduser turns "~/Desktop" into the real home folder path.
    return Path(raw).expanduser() if raw else default


def default_export_folder() -> Path:
    """The user's Downloads folder if it exists, otherwise their home folder."""
    downloads = Path.home() / "Downloads"
    return downloads if downloads.is_dir() else Path.home()
