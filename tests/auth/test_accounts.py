"""Tests for auth/accounts.py: creating accounts, logging in, and lockout.

Every test gets its own empty users.json inside tmp_path, so the real
data/ folder is never touched.
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from tracker import config
from tracker.auth import accounts
from tracker.storage import file_storage

PASSWORD = "MySecret123"
WRONG_PASSWORD = "Wrong12345"
START = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)


@pytest.fixture
def users_file(tmp_path: Path) -> Path:
    """A users.json path inside a fresh temporary folder."""
    return tmp_path / "users.json"


@pytest.fixture
def ali(users_file: Path) -> str:
    """An existing account named 'ali' with PASSWORD."""
    return accounts.create_account("ali", PASSWORD, users_file)


def fail_login(name: str, users_file: Path, times: int, now: datetime = START) -> str:
    """Try a wrong password `times` times and return the last error message."""
    message = ""
    for _ in range(times):
        with pytest.raises(accounts.LoginError) as error:
            accounts.login(name, WRONG_PASSWORD, users_file, now=now)
        message = str(error.value)
    return message


# ---------------- create_account ----------------


def test_create_account_returns_normalized_name(users_file: Path) -> None:
    """ " Ali " is saved and returned as "ali"."""
    assert accounts.create_account(" Ali ", PASSWORD, users_file) == "ali"


def test_password_is_never_saved_as_plain_text(ali: str, users_file: Path) -> None:
    """The file holds a bcrypt hash, never the password itself (CLAUDE.md security rule)."""
    file_text = users_file.read_text(encoding="utf-8")
    assert PASSWORD not in file_text
    saved = file_storage.read_json(users_file)["users"]["ali"]
    assert saved["password_hash"].startswith("$2b$")


@pytest.mark.parametrize("same_name", ["ali", "ALI", " Ali "])
def test_taken_username_is_rejected(ali: str, users_file: Path, same_name: str) -> None:
    """A name that differs only in case or spaces counts as the same account."""
    with pytest.raises(accounts.AccountError) as error:
        accounts.create_account(same_name, PASSWORD, users_file)
    assert error.value.messages == [accounts.USERNAME_TAKEN_MESSAGE]


def test_bad_username_and_weak_password_report_all_errors(users_file: Path) -> None:
    """Every rule problem is collected, and nothing is saved."""
    with pytest.raises(accounts.AccountError) as error:
        accounts.create_account("a/", "short", users_file)
    assert len(error.value.messages) >= 3  # name length, name chars, password length...
    assert not users_file.exists()


# ---------------- login ----------------


@pytest.mark.parametrize("typed_name", ["ali", "ALI", "  ali  "])
def test_login_with_correct_password_returns_username(
    ali: str, users_file: Path, typed_name: str
) -> None:
    """Login works no matter how the user types the case or spaces of the name."""
    assert accounts.login(typed_name, PASSWORD, users_file) == "ali"


def test_wrong_password_and_unknown_user_get_same_message(ali: str, users_file: Path) -> None:
    """The reply must not reveal whether the username exists."""
    wrong_password = fail_login("ali", users_file, times=1)
    unknown_user = fail_login("nobody", users_file, times=1)
    badly_formed = fail_login("../etc", users_file, times=1)
    assert wrong_password == unknown_user == badly_formed == accounts.LOGIN_FAILED_MESSAGE


def test_unknown_user_still_runs_bcrypt(
    ali: str, users_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Timing attack protection: a missing user costs the same bcrypt check as a real one."""
    calls: list[str] = []
    real_verify = accounts.passwords.verify_password

    def counting_verify(password: str, stored_hash: str) -> bool:
        calls.append(stored_hash)
        return real_verify(password, stored_hash)

    monkeypatch.setattr(accounts.passwords, "verify_password", counting_verify)
    fail_login("nobody", users_file, times=1)
    assert len(calls) == 1


def test_failed_attempts_are_saved_to_the_file(ali: str, users_file: Path) -> None:
    """The counter lives in users.json, so restarting the app doesn't reset it."""
    fail_login("ali", users_file, times=2)
    saved = file_storage.read_json(users_file)["login_attempts"]["ali"]
    assert saved["failed"] == 2


# ---------------- lockout ----------------


def test_account_locks_after_max_failed_attempts(ali: str, users_file: Path) -> None:
    """The 5th wrong password locks the account."""
    fail_login("ali", users_file, times=config.MAX_LOGIN_ATTEMPTS - 1)
    last = fail_login("ali", users_file, times=1)
    assert last == accounts.ACCOUNT_LOCKED_MESSAGE


def test_locked_account_rejects_correct_password(ali: str, users_file: Path) -> None:
    """During the lock, even the right password is refused."""
    fail_login("ali", users_file, times=config.MAX_LOGIN_ATTEMPTS)
    later = START + timedelta(minutes=config.LOCKOUT_MINUTES - 1)
    with pytest.raises(accounts.LoginError, match="Too many failed attempts"):
        accounts.login("ali", PASSWORD, users_file, now=later)


def test_lock_ends_after_lockout_minutes(ali: str, users_file: Path) -> None:
    """Once the lock time has passed, the correct password works again."""
    fail_login("ali", users_file, times=config.MAX_LOGIN_ATTEMPTS)
    after_lock = START + timedelta(minutes=config.LOCKOUT_MINUTES)
    assert accounts.login("ali", PASSWORD, users_file, now=after_lock) == "ali"


def test_successful_login_resets_the_counter(ali: str, users_file: Path) -> None:
    """4 wrong + 1 right + 4 wrong must NOT lock: the success started the count over."""
    almost = config.MAX_LOGIN_ATTEMPTS - 1
    fail_login("ali", users_file, times=almost)
    accounts.login("ali", PASSWORD, users_file, now=START)
    last = fail_login("ali", users_file, times=almost)
    assert last == accounts.LOGIN_FAILED_MESSAGE


def test_unknown_username_locks_the_same_way(users_file: Path) -> None:
    """Non-existent names lock too, so the lock message can't reveal which names exist."""
    last = fail_login("ghost", users_file, times=config.MAX_LOGIN_ATTEMPTS)
    assert last == accounts.ACCOUNT_LOCKED_MESSAGE


def test_new_account_is_not_locked_by_earlier_attempts(users_file: Path) -> None:
    """If 'ghost' was locked before it existed, its new owner can still log in."""
    fail_login("ghost", users_file, times=config.MAX_LOGIN_ATTEMPTS)
    accounts.create_account("ghost", PASSWORD, users_file)
    assert accounts.login("ghost", PASSWORD, users_file, now=START) == "ghost"


# ---------------- change_password ----------------

NEW_PASSWORD = "BrandNew456"


def test_change_password_replaces_the_old_one(ali: str, users_file: Path) -> None:
    """After the change, only the new password logs in."""
    old_hash = file_storage.read_json(users_file)["users"]["ali"]["password_hash"]
    accounts.change_password("ali", PASSWORD, NEW_PASSWORD, users_file)

    assert accounts.login("ali", NEW_PASSWORD, users_file) == "ali"
    with pytest.raises(accounts.LoginError):
        accounts.login("ali", PASSWORD, users_file)

    file_text = users_file.read_text(encoding="utf-8")
    assert NEW_PASSWORD not in file_text  # still only a hash on disk
    assert file_storage.read_json(users_file)["users"]["ali"]["password_hash"] != old_hash


def test_change_password_accepts_any_case_of_the_username(ali: str, users_file: Path) -> None:
    """The name is normalized like everywhere else."""
    accounts.change_password(" ALI ", PASSWORD, NEW_PASSWORD, users_file)
    assert accounts.login("ali", NEW_PASSWORD, users_file) == "ali"


def test_wrong_current_password_changes_nothing(ali: str, users_file: Path) -> None:
    """A wrong current password is refused and the old password still works."""
    with pytest.raises(accounts.AccountError) as error:
        accounts.change_password("ali", WRONG_PASSWORD, NEW_PASSWORD, users_file)
    assert error.value.messages == [accounts.WRONG_CURRENT_PASSWORD_MESSAGE]
    assert accounts.login("ali", PASSWORD, users_file) == "ali"


def test_wrong_current_passwords_count_towards_the_lock(ali: str, users_file: Path) -> None:
    """Guessing on the change screen locks the account like on the login screen."""
    for _ in range(config.MAX_LOGIN_ATTEMPTS - 1):
        with pytest.raises(accounts.AccountError):
            accounts.change_password("ali", WRONG_PASSWORD, NEW_PASSWORD, users_file, now=START)

    with pytest.raises(accounts.AccountError) as error:
        accounts.change_password("ali", WRONG_PASSWORD, NEW_PASSWORD, users_file, now=START)
    assert error.value.messages == [accounts.ACCOUNT_LOCKED_MESSAGE]

    # Locked: even the right current password is refused for now.
    with pytest.raises(accounts.AccountError, match="Too many failed attempts"):
        accounts.change_password("ali", PASSWORD, NEW_PASSWORD, users_file, now=START)


@pytest.mark.parametrize("weak", ["short1", "onlyletters", "12345678"])
def test_weak_new_password_is_refused_without_counting_an_attempt(
    ali: str, users_file: Path, weak: str
) -> None:
    """A weak new password is refused before the current one is even checked."""
    with pytest.raises(accounts.AccountError):
        accounts.change_password("ali", WRONG_PASSWORD, weak, users_file)
    assert "ali" not in file_storage.read_json(users_file)["login_attempts"]


def test_new_password_must_differ_from_the_old_one(ali: str, users_file: Path) -> None:
    """Changing to the same password is refused, so the user isn't misled."""
    with pytest.raises(accounts.AccountError) as error:
        accounts.change_password("ali", PASSWORD, PASSWORD, users_file)
    assert error.value.messages == [accounts.SAME_PASSWORD_MESSAGE]


def test_unknown_user_gets_wrong_current_password(users_file: Path) -> None:
    """A name with no account is treated like a wrong password."""
    with pytest.raises(accounts.AccountError) as error:
        accounts.change_password("nobody", PASSWORD, NEW_PASSWORD, users_file)
    assert error.value.messages == [accounts.WRONG_CURRENT_PASSWORD_MESSAGE]


def test_lock_raises_the_specific_locked_error(ali: str, users_file: Path) -> None:
    """AccountLockedError is a LoginError, so old code catching LoginError still works."""
    fail_login("ali", users_file, times=config.MAX_LOGIN_ATTEMPTS)
    with pytest.raises(accounts.AccountLockedError):
        accounts.login("ali", PASSWORD, users_file, now=START)
    assert issubclass(accounts.AccountLockedError, accounts.LoginError)
