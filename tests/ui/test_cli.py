"""Tests for the CLI: whole user sessions with scripted answers.

FakeConsole (tests/support/cli_session.py) plays the user: it answers each prompt
from a list, in order, and records everything shown on screen.
The root conftest.py keeps all data in a temp folder.
"""

from datetime import date, timedelta
from pathlib import Path

import pytest
from support.cli_session import (
    LOGIN,
    LOGOUT_QUIT,
    MENU_ACCOUNT,
    MENU_CATEGORIES,
    MENU_LOG,
    MENU_RECENT,
    PASSWORD,
    FakeConsole,
    run_session,
)
from support.users import email_of, new_account

from tracker import main as main_module
from tracker.auth import accounts, rules
from tracker.core import categories, entries
from tracker.services.mailer import MemoryMailer
from tracker.storage import file_storage
from tracker.ui import cli, texts
from tracker.ui.console import Console

# ---------------- start menu ----------------


def test_quit_right_away() -> None:
    """Choosing 0 at the start says goodbye."""
    console = run_session(["0"])
    assert texts.BYE in console.screen


def test_sign_up_emails_a_link_and_never_shows_the_password(outbox: MemoryMailer) -> None:
    """Sign-up asks name, email and a hidden password, then sends the confirmation link."""
    console = run_session(["1", " Ali ", " Ali@Example.com ", PASSWORD, PASSWORD, "0"])
    assert texts.CHECK_EMAIL.format(email="ali@example.com") in console.screen
    assert PASSWORD not in console.screen
    assert len(console.secret_prompts) == 2  # both password prompts were hidden
    [message] = outbox.sent
    assert message["To"] == "ali@example.com"
    assert "/verify?token=" in message.get_content()


def test_sign_up_re_asks_bad_name_bad_email_weak_password_and_mismatch() -> None:
    """Each mistake is explained and asked again, without starting over."""
    console = run_session(
        ["1", "a/", "ali", "not-an-email", "ali@example.com"]
        + ["weak", PASSWORD, "Different1", PASSWORD, PASSWORD, "0"]
    )
    assert "Username must be 3-20 characters long." in console.screen
    assert rules.EMAIL_ERROR in console.screen
    assert "Password must be 8-64 characters long." in console.screen
    assert texts.PASSWORDS_DIFFER in console.screen


def test_sign_up_with_a_taken_email_says_so(ali: str) -> None:
    console = run_session(["1", "sara", email_of("ali"), PASSWORD, PASSWORD, "0"])
    assert accounts.EMAIL_TAKEN_MESSAGE in console.screen


def test_an_unconfirmed_account_cannot_log_in_but_can_ask_for_a_link(
    outbox: MemoryMailer,
) -> None:
    new_account("ali", verified=False)
    console = run_session([*LOGIN, "y", "0"])  # log in, "send again?" yes, quit
    assert texts.NOT_VERIFIED.format(email=email_of("ali")) in console.screen
    assert texts.LINK_SENT in console.screen
    assert texts.MAIN_TITLE.format(name="ali") not in console.screen
    assert len(outbox.sent) == 1


def test_wrong_login_shows_only_the_generic_message(ali: str) -> None:
    """The CLI shows the same message whether the name or the password is wrong."""
    console = run_session(["2", "ali", "Wrong12345", "2", "nobody", PASSWORD, "0"])
    assert console.screen.count(accounts.LOGIN_FAILED_MESSAGE) == 2


@pytest.mark.parametrize("typed", ["ALI@example.com", "nobody@example.com", "nonsense"])
def test_forgot_password_answers_the_same_for_any_email(
    ali: str, typed: str, outbox: MemoryMailer
) -> None:
    """Same words whether the email has an account or not; only a real one gets a link."""
    console = run_session(["3", typed, "0"])
    assert texts.RESET_SENT in console.screen
    assert len(outbox.sent) == (1 if typed == "ALI@example.com" else 0)


def test_invalid_menu_choices_are_asked_again() -> None:
    """Out-of-range numbers and words are refused until a valid number comes."""
    console = FakeConsole(["9", "abc", "", "2"])
    assert cli.choose(console, "Pick", ["a", "b"]) == 1
    assert console.shown.count(texts.INVALID_CHOICE) == 3


# ---------------- entries ----------------


def test_log_an_entry_end_to_end(ali: str) -> None:
    """A wrong value is re-asked at once; skipped fields are left out."""
    console = run_session(
        [*LOGIN, MENU_LOG, "1", "", "Calculus", "abc", "45", "", *LOGOUT_QUIT]
        # log entry, Study, today, subject, bad duration, good duration, skip focus, goal y
    )
    assert "Enter a number, like 45 or 7.5." in console.screen
    [entry] = entries.list_entries("ali")
    assert entry.values == {"subject": "Calculus", "duration": 45.0}
    assert entry.date == entries.today("ali")


def test_entry_date_must_be_valid_and_not_in_the_future(ali: str) -> None:
    """Bad formats and future dates are re-asked; a past date is accepted."""
    past = (date.today() - timedelta(days=3)).isoformat()
    console = run_session(
        [*LOGIN, MENU_LOG, "1", "2099-01-01", "14/12/2026", past, "", "30", "", "", *LOGOUT_QUIT]
    )
    assert texts.FUTURE_DATE in console.screen
    assert texts.BAD_DATE in console.screen
    assert entries.list_entries("ali")[0].date.isoformat() == past


def test_edit_then_delete_an_entry(ali: str) -> None:
    """Enter keeps old values when editing; delete asks for confirmation first."""
    entries.add_entry("ali", "Study", {"subject": "Math", "duration": "45"})
    console = run_session(
        [*LOGIN]
        + [MENU_RECENT, "1", "1", "", "60", "", ""]  # recent, 1st entry, edit, keep, 60, skip, skip
        + [MENU_RECENT, "1", "2", "y"]  # recent, 1st entry, delete, confirm
        + LOGOUT_QUIT
    )
    assert "subject=Math, duration=60" in console.screen
    assert "subject (text) [Enter = keep Math]: " in console.prompts
    assert entries.list_entries("ali") == []


def test_no_categories_means_a_hint_instead_of_a_crash() -> None:
    """A new user with no categories is told what to do."""
    new_account("ali")
    console = run_session([*LOGIN, MENU_LOG, *LOGOUT_QUIT])
    assert texts.NO_CATEGORIES in console.screen


# ---------------- categories ----------------


def test_create_archive_and_restore_a_custom_category(ali: str) -> None:
    """Custom fields are normalized; archive hides it and restore brings it back."""
    run_session(
        [*LOGIN, MENU_CATEGORIES]
        + ["2", "Reading", "Pages Read", "1", "pages", ""]  # custom: name, field, number, unit
        + ["3", "2", "y"]  # archive the 2nd active category (Reading), confirm
        + ["4", "1"]  # restore the 1st archived one
        + ["0", *LOGOUT_QUIT]
    )
    reading = categories.get_category("ali", "Reading")
    assert reading.fields[0].name == "pages_read"
    assert reading.fields[0].unit == "pages"
    assert categories.list_archived_categories("ali") == []


# ---------------- account ----------------


def test_export_writes_a_zip_in_the_chosen_folder(ali: str, tmp_path: Path) -> None:
    """Account > Export saves the ZIP where the user said and shows its path."""
    folder = tmp_path / "my exports"
    console = run_session([*LOGIN, MENU_ACCOUNT, "2", str(folder), *LOGOUT_QUIT])
    [zip_file] = list(folder.glob("masar-export-ali-*.zip"))
    assert str(zip_file) in console.screen


def test_export_to_a_folder_we_cannot_write_shows_a_message(
    ali: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A refused save (no permission, disk full...) is reported, not a crash."""

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(file_storage, "write_zip", refuse)
    console = run_session([*LOGIN, MENU_ACCOUNT, "2", str(tmp_path), *LOGOUT_QUIT])
    assert texts.SAVE_FAILED.format(reason="Permission denied") in console.screen


def test_export_to_a_path_that_is_a_file_shows_a_message(ali: str, tmp_path: Path) -> None:
    """A real OSError, no fakes: the "folder" the user typed is actually a file."""
    not_a_folder = tmp_path / "notes.txt"
    not_a_folder.write_text("hi", encoding="utf-8")
    console = run_session([*LOGIN, MENU_ACCOUNT, "2", str(not_a_folder), *LOGOUT_QUIT])
    assert "Couldn't save there" in console.screen


def test_change_password_from_the_account_menu(ali: str) -> None:
    """Current password + new password twice, all hidden."""
    console = run_session(
        [*LOGIN, MENU_ACCOUNT, "1", PASSWORD, "NewPass456", "NewPass456", *LOGOUT_QUIT]
    )
    assert texts.PASSWORD_CHANGED in console.screen
    assert "NewPass456" not in console.screen
    assert accounts.login("ali", "NewPass456") == "ali"


def test_delete_account_returns_to_the_start_menu(ali: str) -> None:
    """After deleting, the user is logged out, and the account is gone."""
    console = run_session([*LOGIN, MENU_ACCOUNT, "4", "ali", PASSWORD, "0"])
    assert texts.ACCOUNT_DELETED in console.screen
    with pytest.raises(accounts.LoginError):
        accounts.login("ali", PASSWORD)


def test_wrong_confirmation_keeps_the_account(ali: str) -> None:
    """A wrong typed name cancels the deletion and stays logged in."""
    console = run_session([*LOGIN, MENU_ACCOUNT, "4", "sara", PASSWORD, *LOGOUT_QUIT])
    assert accounts.DELETE_CONFIRMATION_MESSAGE in console.screen
    assert accounts.login("ali", PASSWORD) == "ali"


# ---------------- main.py ----------------


def test_ctrl_c_exits_quietly(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    """Pressing Ctrl+C says goodbye instead of showing an error trace."""

    def interrupted(console: Console) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(main_module.cli, "run", interrupted)
    main_module.main()
    assert texts.BYE in capsys.readouterr().out
