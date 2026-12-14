"""Tests for ui/cli.py: whole user sessions with scripted answers.

FakeConsole plays the user: it answers each prompt from a list, in order,
and records everything shown on screen. conftest.py keeps all data in a temp folder.
"""

import re
from datetime import date, timedelta
from pathlib import Path

import pytest

from tracker import main as main_module
from tracker.auth import accounts
from tracker.core import categories, entries
from tracker.ui import cli, texts
from tracker.ui.console import Console

PASSWORD = "MySecret123"
CODE_LINE = re.compile(r"^\s+[A-Z2-9]{4}-[A-Z2-9]{4}$")


class FakeConsole(Console):
    """A Console that answers from a script and remembers what was shown."""

    def __init__(self, answers: list[str]) -> None:
        """`answers` are given to prompts in order, normal and secret alike."""
        self.answers = list(answers)
        self.shown: list[str] = []
        self.prompts: list[str] = []
        self.secret_prompts: list[str] = []
        super().__init__(ask_fn=self._answer, secret_fn=self._secret, show_fn=self.shown.append)

    @property
    def screen(self) -> str:
        """Everything printed for the user, as one text."""
        return "\n".join(self.shown)

    def _answer(self, prompt: str) -> str:
        """Return the next scripted answer (fail clearly if the script ran out)."""
        self.prompts.append(prompt)
        if not self.answers:
            raise AssertionError(f"No scripted answer left for prompt: {prompt!r}")
        return self.answers.pop(0)

    def _secret(self, prompt: str) -> str:
        """Like _answer, but also records that a hidden prompt was used."""
        self.secret_prompts.append(prompt)
        return self._answer(prompt)


def run_session(answers: list[str]) -> FakeConsole:
    """Run the whole CLI with these answers and check every answer was used."""
    console = FakeConsole(answers)
    cli.run(console)
    assert console.answers == [], f"Unused answers: {console.answers}"
    return console


@pytest.fixture
def ali() -> str:
    """An existing account 'ali' with the Study template."""
    accounts.create_account("ali", PASSWORD)
    categories.add_template("ali", "Study")
    return "ali"


LOGIN = ["2", "ali", PASSWORD]  # start menu -> Log in -> username -> password
LOGOUT_QUIT = ["0", "0"]  # main menu -> Log out, start menu -> Quit


# ---------------- start menu ----------------


def test_quit_right_away() -> None:
    """Choosing 0 at the start says goodbye."""
    console = run_session(["0"])
    assert texts.BYE in console.screen


def test_sign_up_shows_codes_once_and_never_shows_the_password() -> None:
    """Sign-up prints 8 codes, hides the password, and lets the user pick a first category."""
    console = run_session(
        ["1", " Ali ", PASSWORD, PASSWORD, "", "1", "0", *LOGOUT_QUIT]
        # sign up, name, password x2 (hidden), Enter after codes, add Study, back, out, quit
    )
    code_lines = [line for line in console.shown if CODE_LINE.match(line)]
    assert len(code_lines) == 8
    assert PASSWORD not in console.screen
    assert len(console.secret_prompts) == 2  # both password prompts were hidden
    assert [c.name for c in categories.list_categories("ali")] == ["Study"]
    assert accounts.login("ali", PASSWORD) == "ali"


def test_sign_up_re_asks_bad_name_weak_password_and_mismatch() -> None:
    """Each mistake is explained and asked again, without starting over."""
    console = run_session(
        ["1", "a/", "ali", "weak", PASSWORD, "Different1", PASSWORD, PASSWORD, "", "0"]
        + LOGOUT_QUIT
    )
    assert "Username must be 3-20 characters long." in console.screen
    assert "Password must be 8-64 characters long." in console.screen
    assert texts.PASSWORDS_DIFFER in console.screen


def test_wrong_login_shows_only_the_generic_message(ali: str) -> None:
    """The CLI shows the same message whether the name or the password is wrong."""
    console = run_session(["2", "ali", "Wrong12345", "2", "nobody", PASSWORD, "0"])
    assert console.screen.count(accounts.LOGIN_FAILED_MESSAGE) == 2


def test_recover_with_a_code_then_log_in_with_the_new_password() -> None:
    """Forgot password: username + code + new password logs the user straight in."""
    codes = accounts.create_account("ali", PASSWORD).recovery_codes
    console = run_session(["3", "ali", codes[0].lower(), "NewPass456", "NewPass456", *LOGOUT_QUIT])
    assert texts.RECOVERED.format(left=7) in console.screen
    assert accounts.login("ali", "NewPass456") == "ali"


def test_invalid_menu_choices_are_asked_again() -> None:
    """Out-of-range numbers and words are refused until a valid number comes."""
    console = FakeConsole(["9", "abc", "", "2"])
    assert cli.choose(console, "Pick", ["a", "b"]) == 1
    assert console.shown.count(texts.INVALID_CHOICE) == 3


# ---------------- entries ----------------


def test_log_an_entry_end_to_end(ali: str) -> None:
    """A wrong value is re-asked at once; skipped fields are left out."""
    console = run_session(
        [*LOGIN, "1", "1", "", "Calculus", "abc", "45", "", "y", *LOGOUT_QUIT]
        # log entry, Study, today, subject, bad duration, good duration, skip focus, goal y
    )
    assert "Enter a number, like 45 or 7.5." in console.screen
    [entry] = entries.list_entries("ali")
    assert entry.values == {"subject": "Calculus", "duration": 45.0, "goal_met": True}
    assert entry.date == entries.today("ali")


def test_entry_date_must_be_valid_and_not_in_the_future(ali: str) -> None:
    """Bad formats and future dates are re-asked; a past date is accepted."""
    past = (date.today() - timedelta(days=3)).isoformat()
    console = run_session(
        [*LOGIN, "1", "1", "2099-01-01", "14/12/2026", past, "", "30", "", "", *LOGOUT_QUIT]
    )
    assert texts.FUTURE_DATE in console.screen
    assert texts.BAD_DATE in console.screen
    assert entries.list_entries("ali")[0].date.isoformat() == past


def test_edit_then_delete_an_entry(ali: str) -> None:
    """Enter keeps old values when editing; delete asks for confirmation first."""
    entries.add_entry("ali", "Study", {"subject": "Math", "duration": "45"})
    console = run_session(
        [*LOGIN]
        + ["2", "1", "1", "", "60", "", ""]  # recent, 1st entry, edit, keep, 60, skip, skip
        + ["2", "1", "2", "y"]  # recent, 1st entry, delete, confirm
        + LOGOUT_QUIT
    )
    assert "subject=Math, duration=60" in console.screen
    assert "subject (text) [Enter = keep Math]: " in console.prompts
    assert entries.list_entries("ali") == []


def test_no_categories_means_a_hint_instead_of_a_crash() -> None:
    """A new user with no categories is told what to do."""
    accounts.create_account("ali", PASSWORD)
    console = run_session([*LOGIN, "1", *LOGOUT_QUIT])
    assert texts.NO_CATEGORIES in console.screen


# ---------------- categories ----------------


def test_create_archive_and_restore_a_custom_category(ali: str) -> None:
    """Custom fields are normalized; archive hides it and restore brings it back."""
    run_session(
        [*LOGIN, "3"]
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
    console = run_session([*LOGIN, "4", "3", str(folder), *LOGOUT_QUIT])
    [zip_file] = list(folder.glob("masar-export-ali-*.zip"))
    assert str(zip_file) in console.screen


def test_change_password_from_the_account_menu(ali: str) -> None:
    """Current password + new password twice, all hidden."""
    console = run_session([*LOGIN, "4", "1", PASSWORD, "NewPass456", "NewPass456", *LOGOUT_QUIT])
    assert texts.PASSWORD_CHANGED in console.screen
    assert "NewPass456" not in console.screen
    assert accounts.login("ali", "NewPass456") == "ali"


def test_delete_account_returns_to_the_start_menu(ali: str) -> None:
    """After deleting, the user is logged out, and the account is gone."""
    console = run_session([*LOGIN, "4", "5", "ali", PASSWORD, "0"])
    assert texts.ACCOUNT_DELETED in console.screen
    with pytest.raises(accounts.LoginError):
        accounts.login("ali", PASSWORD)


def test_wrong_confirmation_keeps_the_account(ali: str) -> None:
    """A wrong typed name cancels the deletion and stays logged in."""
    console = run_session([*LOGIN, "4", "5", "sara", PASSWORD, *LOGOUT_QUIT])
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
