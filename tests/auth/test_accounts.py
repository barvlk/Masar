"""Tests for auth/accounts.py: creating accounts, logging in, lockout, deleting.

The email links (confirm, forgot password) are tested in test_account_emails.py.

Every test gets its own empty SQLite database inside tmp_path (see tests/conftest.py),
so the real data/ folder is never touched.
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import insert, select
from sqlalchemy.exc import IntegrityError
from support.users import email_of, new_account

from tracker import config
from tracker.auth import accounts
from tracker.core import categories, entries, resources
from tracker.storage import database as db
from tracker.storage import file_storage

PASSWORD = "MySecret123"
WRONG_PASSWORD = "Wrong12345"
START = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)


@pytest.fixture
def ali() -> str:
    """An existing, confirmed account named 'ali' with PASSWORD."""
    return new_account("ali")


def password_hash(name: str) -> str:
    """The saved password hash of `name`, read straight from the database."""
    with db.get_engine().connect() as conn:
        return conn.execute(
            select(db.users.c.password_hash).where(db.users.c.username == name)
        ).scalar_one()


def emails() -> dict[str, str]:
    """Every saved account, as {username: email}."""
    with db.get_engine().connect() as conn:
        rows = conn.execute(select(db.users.c.username, db.users.c.email))
        return {row.username: row.email for row in rows}


def attempts() -> dict[str, int]:
    """Every row of login_attempts, as {username: failed count}."""
    with db.get_engine().connect() as conn:
        rows = conn.execute(select(db.login_attempts.c.username, db.login_attempts.c.failed))
        return {row.username: row.failed for row in rows}


def usernames() -> list[str]:
    """Every saved username."""
    with db.get_engine().connect() as conn:
        return list(conn.execute(select(db.users.c.username)).scalars())


def database_bytes() -> bytes:
    """The raw database file, byte for byte: what someone who copies the file would get."""
    return config.DATABASE_FILE.read_bytes()


def fail_login(name: str, times: int, now: datetime = START) -> str:
    """Try a wrong password `times` times and return the last error message."""
    message = ""
    for _ in range(times):
        with pytest.raises(accounts.LoginError) as error:
            accounts.login(name, WRONG_PASSWORD, now=now)
        message = str(error.value)
    return message


# ---------------- create_account ----------------


def test_create_account_returns_normalized_name_and_email() -> None:
    """ " Ali " is saved as "ali", and " Ali@Example.COM " as "ali@example.com"."""
    assert accounts.create_account(" Ali ", PASSWORD, " Ali@Example.COM ") == "ali"
    assert emails() == {"ali": "ali@example.com"}


def test_a_new_account_is_not_verified_yet() -> None:
    """The email is confirmed only by opening the link (test_account_emails.py)."""
    accounts.create_account("ali", PASSWORD, email_of("ali"))
    assert accounts.account_summary("ali")["email_verified"] is False


def test_password_is_never_saved_as_plain_text(ali: str) -> None:
    """The database holds a bcrypt hash, never the password itself (CLAUDE.md security rule)."""
    assert PASSWORD.encode() not in database_bytes()
    assert password_hash("ali").startswith("$2b$")


@pytest.mark.parametrize("same_name", ["ali", "ALI", " Ali "])
def test_taken_username_is_rejected(ali: str, same_name: str) -> None:
    """A name that differs only in case or spaces counts as the same account."""
    with pytest.raises(accounts.AccountError) as error:
        accounts.create_account(same_name, PASSWORD, "other@example.com")
    assert error.value.messages == [accounts.USERNAME_TAKEN_MESSAGE]


@pytest.mark.parametrize("same_email", ["ali@example.com", "ALI@Example.com", " ali@example.com "])
def test_taken_email_is_rejected(ali: str, same_email: str) -> None:
    """One account per email: case and spaces don't make a different address."""
    with pytest.raises(accounts.AccountError) as error:
        accounts.create_account("sara", PASSWORD, same_email)
    assert error.value.messages == [accounts.EMAIL_TAKEN_MESSAGE]
    assert "sara" not in usernames()


def test_taken_name_and_email_report_both(ali: str) -> None:
    """Both problems at once, so the visitor fixes everything in one go."""
    with pytest.raises(accounts.AccountError) as error:
        accounts.create_account("ali", PASSWORD, email_of("ali"))
    assert error.value.messages == [accounts.USERNAME_TAKEN_MESSAGE, accounts.EMAIL_TAKEN_MESSAGE]


def test_the_database_refuses_a_second_account_on_one_email(ali: str) -> None:
    """The UNIQUE rule lives in the database too: even code that skips the check fails."""
    with pytest.raises(IntegrityError), db.get_engine().begin() as conn:
        conn.execute(
            insert(db.users).values(
                username="sara", password_hash="x", email=email_of("ali"), created_at=START
            )
        )


def test_bad_username_weak_password_and_bad_email_report_all_errors() -> None:
    """Every rule problem is collected, and nothing is saved."""
    with pytest.raises(accounts.AccountError) as error:
        accounts.create_account("a/", "short", "not-an-email")
    messages = error.value.messages
    assert len(messages) >= 4  # name length, name chars, password length..., email
    assert accounts.rules.EMAIL_ERROR in messages
    assert usernames() == []


# ---------------- login ----------------


@pytest.mark.parametrize("typed_name", ["ali", "ALI", "  ali  "])
def test_login_with_correct_password_returns_username(ali: str, typed_name: str) -> None:
    """Login works no matter how the user types the case or spaces of the name."""
    assert accounts.login(typed_name, PASSWORD) == "ali"


def test_wrong_password_and_unknown_user_get_same_message(ali: str) -> None:
    """The reply must not reveal whether the username exists."""
    wrong_password = fail_login("ali", times=1)
    unknown_user = fail_login("nobody", times=1)
    badly_formed = fail_login("../etc", times=1)
    assert wrong_password == unknown_user == badly_formed == accounts.LOGIN_FAILED_MESSAGE


def test_unknown_user_still_runs_bcrypt(ali: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Timing attack protection: a missing user costs the same bcrypt check as a real one."""
    calls: list[str] = []
    real_verify = accounts.passwords.verify_password

    def counting_verify(password: str, stored_hash: str) -> bool:
        calls.append(stored_hash)
        return real_verify(password, stored_hash)

    monkeypatch.setattr(accounts.passwords, "verify_password", counting_verify)
    fail_login("nobody", times=1)
    assert len(calls) == 1


def test_failed_attempts_are_saved_in_the_database(ali: str) -> None:
    """The counter lives in the database, so restarting the app doesn't reset it."""
    fail_login("ali", times=2)
    assert attempts()["ali"] == 2


# ---------------- lockout ----------------


def test_account_locks_after_max_failed_attempts(ali: str) -> None:
    """The 5th wrong password locks the account."""
    fail_login("ali", times=config.MAX_LOGIN_ATTEMPTS - 1)
    last = fail_login("ali", times=1)
    assert last == accounts.ACCOUNT_LOCKED_MESSAGE


def test_locked_account_rejects_correct_password(ali: str) -> None:
    """During the lock, even the right password is refused."""
    fail_login("ali", times=config.MAX_LOGIN_ATTEMPTS)
    later = START + timedelta(minutes=config.LOCKOUT_MINUTES - 1)
    with pytest.raises(accounts.LoginError, match="Too many failed attempts"):
        accounts.login("ali", PASSWORD, now=later)


def test_lock_ends_after_lockout_minutes(ali: str) -> None:
    """Once the lock time has passed, the correct password works again."""
    fail_login("ali", times=config.MAX_LOGIN_ATTEMPTS)
    after_lock = START + timedelta(minutes=config.LOCKOUT_MINUTES)
    assert accounts.login("ali", PASSWORD, now=after_lock) == "ali"


def test_successful_login_resets_the_counter(ali: str) -> None:
    """4 wrong + 1 right + 4 wrong must NOT lock: the success started the count over."""
    almost = config.MAX_LOGIN_ATTEMPTS - 1
    fail_login("ali", times=almost)
    accounts.login("ali", PASSWORD, now=START)
    last = fail_login("ali", times=almost)
    assert last == accounts.LOGIN_FAILED_MESSAGE


def test_unknown_username_locks_the_same_way() -> None:
    """Non-existent names lock too, so the lock message can't reveal which names exist."""
    last = fail_login("ghost", times=config.MAX_LOGIN_ATTEMPTS)
    assert last == accounts.ACCOUNT_LOCKED_MESSAGE


def test_old_failures_of_other_names_are_removed() -> None:
    """The bug: one record per wrong name, kept forever. Records older than the window go."""
    for name in ("ghost1", "ghost2", "ghost3"):
        fail_login(name, times=1)
    later = START + timedelta(minutes=config.LOCKOUT_MINUTES)
    fail_login("someone", times=1, now=later)
    assert list(attempts()) == ["someone"]


def test_recent_failures_are_kept() -> None:
    """A failure inside the window still counts, so guessing slowly can't dodge the lock."""
    fail_login("ghost", times=1)
    soon = START + timedelta(minutes=config.LOCKOUT_MINUTES - 1)
    fail_login("someone", times=1, now=soon)
    assert set(attempts()) == {"ghost", "someone"}


def test_an_active_lock_is_never_removed(ali: str) -> None:
    """Cleaning up must not unlock anyone early."""
    fail_login("ali", times=config.MAX_LOGIN_ATTEMPTS)
    still_locked = START + timedelta(minutes=config.LOCKOUT_MINUTES - 1)
    fail_login("someone", times=1, now=still_locked)
    with pytest.raises(accounts.AccountLockedError):
        accounts.login("ali", PASSWORD, now=still_locked)


def test_failures_older_than_the_window_are_forgotten(ali: str) -> None:
    """4 wrong guesses, a long pause, then 4 more: no lock, the old 4 were forgotten."""
    almost = config.MAX_LOGIN_ATTEMPTS - 1
    fail_login("ali", times=almost)
    later = START + timedelta(minutes=config.LOCKOUT_MINUTES)
    last = fail_login("ali", times=almost, now=later)
    assert last == accounts.LOGIN_FAILED_MESSAGE


def test_records_saved_before_times_were_kept_are_cleaned() -> None:
    """A row with no "last_failed" time (moved over from old users.json) is removed."""
    with db.get_engine().begin() as conn:
        conn.execute(insert(db.login_attempts).values(username="old", failed=2))
    fail_login("someone", times=1)
    assert list(attempts()) == ["someone"]


def test_new_account_is_not_locked_by_earlier_attempts() -> None:
    """If 'ghost' was locked before it existed, its new owner can still log in."""
    fail_login("ghost", times=config.MAX_LOGIN_ATTEMPTS)
    new_account("ghost")
    assert accounts.login("ghost", PASSWORD, now=START) == "ghost"


# ---------------- change_password ----------------

NEW_PASSWORD = "BrandNew456"


def test_change_password_replaces_the_old_one(ali: str) -> None:
    """After the change, only the new password logs in."""
    old_hash = password_hash("ali")
    accounts.change_password("ali", PASSWORD, NEW_PASSWORD)

    assert accounts.login("ali", NEW_PASSWORD) == "ali"
    with pytest.raises(accounts.LoginError):
        accounts.login("ali", PASSWORD)

    assert NEW_PASSWORD.encode() not in database_bytes()  # still only a hash on disk
    assert password_hash("ali") != old_hash


def test_change_password_accepts_any_case_of_the_username(ali: str) -> None:
    """The name is normalized like everywhere else."""
    accounts.change_password(" ALI ", PASSWORD, NEW_PASSWORD)
    assert accounts.login("ali", NEW_PASSWORD) == "ali"


def test_wrong_current_password_changes_nothing(ali: str) -> None:
    """A wrong current password is refused and the old password still works."""
    with pytest.raises(accounts.AccountError) as error:
        accounts.change_password("ali", WRONG_PASSWORD, NEW_PASSWORD)
    assert error.value.messages == [accounts.WRONG_CURRENT_PASSWORD_MESSAGE]
    assert accounts.login("ali", PASSWORD) == "ali"


def test_wrong_current_passwords_count_towards_the_lock(ali: str) -> None:
    """Guessing on the change screen locks the account like on the login screen."""
    for _ in range(config.MAX_LOGIN_ATTEMPTS - 1):
        with pytest.raises(accounts.AccountError):
            accounts.change_password("ali", WRONG_PASSWORD, NEW_PASSWORD, now=START)

    with pytest.raises(accounts.AccountError) as error:
        accounts.change_password("ali", WRONG_PASSWORD, NEW_PASSWORD, now=START)
    assert error.value.messages == [accounts.ACCOUNT_LOCKED_MESSAGE]

    # Locked: even the right current password is refused for now.
    with pytest.raises(accounts.AccountError, match="Too many failed attempts"):
        accounts.change_password("ali", PASSWORD, NEW_PASSWORD, now=START)


@pytest.mark.parametrize("weak", ["short1", "onlyletters", "12345678"])
def test_weak_new_password_is_refused_without_counting_an_attempt(ali: str, weak: str) -> None:
    """A weak new password is refused before the current one is even checked."""
    with pytest.raises(accounts.AccountError):
        accounts.change_password("ali", WRONG_PASSWORD, weak)
    assert "ali" not in attempts()


def test_new_password_must_differ_from_the_old_one(ali: str) -> None:
    """Changing to the same password is refused, so the user isn't misled."""
    with pytest.raises(accounts.AccountError) as error:
        accounts.change_password("ali", PASSWORD, PASSWORD)
    assert error.value.messages == [accounts.SAME_PASSWORD_MESSAGE]


def test_unknown_user_gets_wrong_current_password() -> None:
    """A name with no account is treated like a wrong password."""
    with pytest.raises(accounts.AccountError) as error:
        accounts.change_password("nobody", PASSWORD, NEW_PASSWORD)
    assert error.value.messages == [accounts.WRONG_CURRENT_PASSWORD_MESSAGE]


def test_lock_raises_the_specific_locked_error(ali: str) -> None:
    """AccountLockedError is a LoginError, so old code catching LoginError still works."""
    fail_login("ali", times=config.MAX_LOGIN_ATTEMPTS)
    with pytest.raises(accounts.AccountLockedError):
        accounts.login("ali", PASSWORD, now=START)
    assert issubclass(accounts.AccountLockedError, accounts.LoginError)


def test_the_locked_error_says_how_long_is_left(ali: str) -> None:
    """The web sends it as Retry-After: the whole lock at first, then what is left of it."""
    fail_login("ali", times=config.MAX_LOGIN_ATTEMPTS - 1)
    with pytest.raises(accounts.AccountLockedError) as first:
        accounts.login("ali", WRONG_PASSWORD, now=START)
    assert first.value.retry_after == config.LOCKOUT_MINUTES * 60
    with pytest.raises(accounts.AccountLockedError) as later:
        accounts.login("ali", PASSWORD, now=START + timedelta(minutes=5))
    assert later.value.retry_after == (config.LOCKOUT_MINUTES - 5) * 60


# ---------------- account_summary ----------------


def test_account_summary_has_no_hashes(ali: str) -> None:
    """Safe facts only: name, email, confirmed or not, creation time. Never a hash."""
    summary = accounts.account_summary(" ALI ")
    assert set(summary) == {"username", "email", "email_verified", "created_at"}
    assert summary["username"] == "ali"
    assert summary["email"] == email_of("ali")
    assert summary["email_verified"] is True
    assert "$2b$" not in str(summary)


def test_account_summary_of_unknown_user_raises() -> None:
    """There is nothing to summarize for a name with no account."""
    with pytest.raises(accounts.AccountError):
        accounts.account_summary("nobody")


# ---------------- delete_account ----------------


def give_data(name: str) -> Path:
    """Give the user a path, an entry and a resource (database), plus an old data folder
    like the ones from before the database (moved by C5), and return that folder."""
    categories.add_template(name, "Study")
    entries.add_entry(name, "Study", {"duration": "30"})
    resources.add_resource(name, "Study", "Calculus videos")
    folder = config.USERS_DIR / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "entries.csv").write_text("old data", encoding="utf-8")
    return folder


def test_delete_removes_the_folder_and_the_account(ali: str) -> None:
    """Everything goes: the data folder, the hash, the email; login no longer works."""
    folder = give_data("ali")
    accounts.delete_account("ali", PASSWORD, "ali")

    assert not folder.exists()
    assert "ali" not in usernames()
    assert emails() == {}
    assert entries.list_entries("ali") == []  # gone with the account (CASCADE)
    assert resources.list_resources("ali") == []
    assert "ali" not in attempts()
    with pytest.raises(accounts.LoginError):
        accounts.login("ali", PASSWORD)


def test_delete_leaves_other_users_untouched(ali: str) -> None:
    """sara's account and folder survive ali's deletion."""
    new_account("sara", "HerSecret123")
    sara_folder = give_data("sara")
    give_data("ali")

    accounts.delete_account("ali", PASSWORD, "ali")
    assert sara_folder.is_dir()
    assert accounts.login("sara", "HerSecret123") == "sara"


@pytest.mark.parametrize("typed", ["", "al", "sara", "yes"])
def test_wrong_confirmation_deletes_nothing(ali: str, typed: str) -> None:
    """The typed name must match; otherwise nothing is touched and no attempt is counted."""
    folder = give_data("ali")
    with pytest.raises(accounts.AccountError) as error:
        accounts.delete_account("ali", WRONG_PASSWORD, typed)
    assert error.value.messages == [accounts.DELETE_CONFIRMATION_MESSAGE]
    assert folder.is_dir()
    assert "ali" not in attempts()


def test_confirmation_ignores_case_and_spaces(ali: str) -> None:
    """ " ALI " confirms the account "ali", like everywhere else."""
    accounts.delete_account("ali", PASSWORD, " ALI ")
    assert "ali" not in usernames()


def test_wrong_password_deletes_nothing_and_counts(ali: str) -> None:
    """A wrong password keeps everything and counts toward the lockout."""
    folder = give_data("ali")
    with pytest.raises(accounts.AccountError) as error:
        accounts.delete_account("ali", WRONG_PASSWORD, "ali")
    assert error.value.messages == [accounts.WRONG_CURRENT_PASSWORD_MESSAGE]
    assert folder.is_dir()
    assert attempts()["ali"] == 1


def test_account_without_a_data_folder_can_be_deleted(ali: str) -> None:
    """A user who never added anything has no folder; deleting still works."""
    assert not (config.USERS_DIR / "ali").exists()
    accounts.delete_account("ali", PASSWORD, "ali")
    assert "ali" not in usernames()


def test_if_folder_delete_fails_the_account_stays(
    ali: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Folder first, account second: a failure in between leaves a usable account."""
    give_data("ali")

    def broken_rmtree(path: object) -> None:
        raise OSError("disk error")

    monkeypatch.setattr(file_storage.shutil, "rmtree", broken_rmtree)
    with pytest.raises(OSError):
        accounts.delete_account("ali", PASSWORD, "ali")
    assert accounts.login("ali", PASSWORD) == "ali"


def test_same_name_can_sign_up_again_and_starts_empty(ali: str) -> None:
    """After deletion the name is free, and the new owner sees none of the old data."""
    give_data("ali")
    accounts.delete_account("ali", PASSWORD, "ali")

    accounts.create_account("ali", "NewOwner123", email_of("ali"))  # the email is free too
    assert categories.list_categories("ali") == []
