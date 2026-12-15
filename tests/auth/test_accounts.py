"""Tests for auth/accounts.py: creating accounts, logging in, and lockout.

Every test gets its own empty SQLite database inside tmp_path (see tests/conftest.py),
so the real data/ folder is never touched.
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import insert, select

from tracker import config
from tracker.auth import accounts
from tracker.core import categories, entries
from tracker.storage import database as db
from tracker.storage import file_storage

PASSWORD = "MySecret123"
WRONG_PASSWORD = "Wrong12345"
START = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)


@pytest.fixture
def ali() -> str:
    """An existing account named 'ali' with PASSWORD."""
    return accounts.create_account("ali", PASSWORD).username


def password_hash(name: str) -> str:
    """The saved password hash of `name`, read straight from the database."""
    with db.get_engine().connect() as conn:
        return conn.execute(
            select(db.users.c.password_hash).where(db.users.c.username == name)
        ).scalar_one()


def saved_codes(name: str) -> list[str]:
    """The saved recovery code hashes of `name`."""
    query = (
        select(db.recovery_codes.c.code_hash)
        .join(db.users)
        .where(db.users.c.username == name)
        .order_by(db.recovery_codes.c.id)
    )
    with db.get_engine().connect() as conn:
        return list(conn.execute(query).scalars())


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


def test_create_account_returns_normalized_name() -> None:
    """ " Ali " is saved and returned as "ali"."""
    assert accounts.create_account(" Ali ", PASSWORD).username == "ali"


def test_password_is_never_saved_as_plain_text(ali: str) -> None:
    """The database holds a bcrypt hash, never the password itself (CLAUDE.md security rule)."""
    assert PASSWORD.encode() not in database_bytes()
    assert password_hash("ali").startswith("$2b$")


@pytest.mark.parametrize("same_name", ["ali", "ALI", " Ali "])
def test_taken_username_is_rejected(ali: str, same_name: str) -> None:
    """A name that differs only in case or spaces counts as the same account."""
    with pytest.raises(accounts.AccountError) as error:
        accounts.create_account(same_name, PASSWORD)
    assert error.value.messages == [accounts.USERNAME_TAKEN_MESSAGE]


def test_bad_username_and_weak_password_report_all_errors() -> None:
    """Every rule problem is collected, and nothing is saved."""
    with pytest.raises(accounts.AccountError) as error:
        accounts.create_account("a/", "short")
    assert len(error.value.messages) >= 3  # name length, name chars, password length...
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
    accounts.create_account("ghost", PASSWORD)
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


# ---------------- recovery codes ----------------

NEW_AFTER_RECOVERY = "Recovered789"


@pytest.fixture
def ali_codes() -> list[str]:
    """Create 'ali' and return his plain recovery codes (shown only this once)."""
    return list(accounts.create_account("ali", PASSWORD).recovery_codes)


def test_new_account_gets_recovery_codes(ali_codes: list[str]) -> None:
    """Sign-up returns RECOVERY_CODE_COUNT different codes; only hashes are saved."""
    assert len(ali_codes) == config.RECOVERY_CODE_COUNT
    assert len(set(ali_codes)) == len(ali_codes)

    saved_file = database_bytes()
    for code in ali_codes:
        assert code.encode() not in saved_file
        assert code.replace("-", "").encode() not in saved_file
    saved = saved_codes("ali")
    assert len(saved) == config.RECOVERY_CODE_COUNT
    assert all(h.startswith("$2b$") for h in saved)


def test_recover_sets_new_password_and_uses_up_the_code(ali_codes: list[str]) -> None:
    """A valid code resets the password, and that code can't be used again."""
    left = accounts.recover_account("ali", ali_codes[3], NEW_AFTER_RECOVERY)

    assert left == config.RECOVERY_CODE_COUNT - 1
    assert accounts.login("ali", NEW_AFTER_RECOVERY) == "ali"
    with pytest.raises(accounts.LoginError):
        accounts.login("ali", PASSWORD)
    with pytest.raises(accounts.AccountError, match="recovery code"):
        accounts.recover_account("ali", ali_codes[3], "Another123")


@pytest.mark.parametrize("typed", ["lower", "no_dash", "spaces"])
def test_recovery_code_is_forgiving_about_format(ali_codes: list[str], typed: str) -> None:
    """Lowercase, missing dash, or spaces all still work."""
    code = ali_codes[0]
    variants = {
        "lower": code.lower(),
        "no_dash": code.replace("-", ""),
        "spaces": f"  {code.replace('-', ' ')}  ",
    }
    accounts.recover_account("ali", variants[typed], NEW_AFTER_RECOVERY)
    assert accounts.login("ali", NEW_AFTER_RECOVERY) == "ali"


def test_wrong_code_and_unknown_user_get_the_same_message(ali_codes: list[str]) -> None:
    """Recovery must not reveal whether a username exists, just like login."""
    messages = []
    for name, code in [("ali", "AAAA-AAAA"), ("nobody", ali_codes[0]), ("../x", ali_codes[0])]:
        with pytest.raises(accounts.AccountError) as error:
            accounts.recover_account(name, code, NEW_AFTER_RECOVERY)
        messages.append(error.value.messages)
    assert messages == [[accounts.RECOVERY_FAILED_MESSAGE]] * 3


def test_wrong_codes_share_the_login_lockout(ali_codes: list[str]) -> None:
    """Guessing codes locks the account, and then even a real code is refused."""
    for _ in range(config.MAX_LOGIN_ATTEMPTS):
        with pytest.raises(accounts.AccountError):
            accounts.recover_account("ali", "AAAA-AAAA", NEW_AFTER_RECOVERY, now=START)

    with pytest.raises(accounts.AccountError, match="Too many failed attempts"):
        accounts.recover_account("ali", ali_codes[0], NEW_AFTER_RECOVERY, now=START)
    # And the lock applies to normal login too: it's one shared counter.
    with pytest.raises(accounts.AccountLockedError):
        accounts.login("ali", PASSWORD, now=START)


def test_weak_new_password_is_refused_before_checking_the_code(ali_codes: list[str]) -> None:
    """The code isn't spent (or even checked) if the new password is too weak."""
    with pytest.raises(accounts.AccountError, match="Password must"):
        accounts.recover_account("ali", ali_codes[0], "weak")
    assert len(saved_codes("ali")) == config.RECOVERY_CODE_COUNT


def test_regenerate_replaces_all_old_codes(ali_codes: list[str]) -> None:
    """New codes work; every old code stops working."""
    new_codes = accounts.regenerate_recovery_codes("ali", PASSWORD)
    assert len(new_codes) == config.RECOVERY_CODE_COUNT
    assert not set(new_codes) & set(ali_codes)

    with pytest.raises(accounts.AccountError, match="recovery code"):
        accounts.recover_account("ali", ali_codes[0], NEW_AFTER_RECOVERY)
    accounts.recover_account("ali", new_codes[0], NEW_AFTER_RECOVERY)


def test_regenerate_needs_the_current_password(ali_codes: list[str]) -> None:
    """Without the right password, the old codes stay as they were."""
    before = saved_codes("ali")
    with pytest.raises(accounts.AccountError) as error:
        accounts.regenerate_recovery_codes("ali", WRONG_PASSWORD)
    assert error.value.messages == [accounts.WRONG_CURRENT_PASSWORD_MESSAGE]
    assert saved_codes("ali") == before


# ---------------- account_summary ----------------


def test_account_summary_has_no_hashes(ali_codes: list[str]) -> None:
    """Safe facts only: name, creation time, codes left. Never a hash."""
    accounts.recover_account("ali", ali_codes[0], NEW_AFTER_RECOVERY)
    summary = accounts.account_summary(" ALI ")
    assert set(summary) == {"username", "created_at", "recovery_codes_left"}
    assert summary["username"] == "ali"
    assert summary["recovery_codes_left"] == config.RECOVERY_CODE_COUNT - 1
    assert "$2b$" not in str(summary)


def test_account_summary_of_unknown_user_raises() -> None:
    """There is nothing to summarize for a name with no account."""
    with pytest.raises(accounts.AccountError):
        accounts.account_summary("nobody")


# ---------------- delete_account ----------------


def give_data(name: str) -> Path:
    """Give the user a path (database) and an entry (still a file), and return the folder."""
    categories.add_template(name, "Study")
    entries.add_entry(name, "Study", {"duration": "30"})
    folder = config.USERS_DIR / name
    assert folder.is_dir()
    return folder


def test_delete_removes_the_folder_and_the_account(ali: str) -> None:
    """Everything goes: the data folder, the hash, the codes; login no longer works."""
    folder = give_data("ali")
    accounts.delete_account("ali", PASSWORD, "ali")

    assert not folder.exists()
    assert "ali" not in usernames()
    assert saved_codes("ali") == []
    assert "ali" not in attempts()
    with pytest.raises(accounts.LoginError):
        accounts.login("ali", PASSWORD)


def test_delete_leaves_other_users_untouched(ali: str) -> None:
    """sara's account and folder survive ali's deletion."""
    accounts.create_account("sara", "HerSecret123")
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

    accounts.create_account("ali", "NewOwner123")
    assert categories.list_categories("ali") == []
