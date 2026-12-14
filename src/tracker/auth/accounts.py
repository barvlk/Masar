"""Creating accounts and logging in, with lockout after too many wrong passwords.

Accounts are saved in data/users.json with this shape:
    {
      "users":          {"ali": {"password_hash": "$2b$...", "created_at": "<UTC time>"}},
      "login_attempts": {"ali": {"failed": 2, "locked_until": null}}
    }
Plain passwords are never saved: only their bcrypt hash.
"""

from datetime import UTC, datetime, timedelta
from functools import cache
from pathlib import Path
from typing import Any

from tracker import config
from tracker.auth import passwords, rules
from tracker.storage import file_storage

# One message for "no such user" AND "wrong password", so attackers can't
# find out which usernames exist.
LOGIN_FAILED_MESSAGE = "Wrong username or password."
ACCOUNT_LOCKED_MESSAGE = f"Too many failed attempts. Try again in {config.LOCKOUT_MINUTES} minutes."
USERNAME_TAKEN_MESSAGE = "This username is already taken."
# The user is already logged in when changing a password, so this message can be specific.
WRONG_CURRENT_PASSWORD_MESSAGE = "Current password is wrong."
SAME_PASSWORD_MESSAGE = "New password must be different from the current one."


class AccountError(Exception):
    """Raised when an account can't be created or changed. `messages` holds every problem."""

    def __init__(self, messages: list[str]) -> None:
        """Keep the full list so the UI can show each problem on its own line."""
        super().__init__(" ".join(messages))
        self.messages = messages


class LoginError(Exception):
    """Raised when login fails. The message is always safe to show to the user."""


class AccountLockedError(LoginError):
    """Raised instead of LoginError when the name is locked after too many failures.

    It is a LoginError too, so code that catches LoginError still catches it.
    """


def create_account(username: str, password: str, users_file: Path | None = None) -> str:
    """Create a new account and return its normalized username.

    Raises AccountError if the username or password breaks the rules,
    or if the username is already taken (case-insensitive).
    """
    # Read config at call time, not as a default argument: defaults are computed only
    # once, when the module loads, so later changes (like in tests) would be ignored.
    users_file = users_file or config.USERS_FILE
    name = rules.normalize_username(username)
    errors = rules.validate_username(name) + rules.validate_password(password)
    if errors:
        raise AccountError(errors)

    data = _load_accounts(users_file)
    if name in data["users"]:
        raise AccountError([USERNAME_TAKEN_MESSAGE])

    data["users"][name] = {
        "password_hash": passwords.hash_password(password),
        "created_at": datetime.now(UTC).isoformat(),
    }
    # Failed attempts recorded before this name existed shouldn't lock out its new owner.
    data["login_attempts"].pop(name, None)
    file_storage.write_json(users_file, data)
    return name


def login(
    username: str,
    password: str,
    users_file: Path | None = None,
    now: datetime | None = None,
) -> str:
    """Check the username and password. Return the normalized username on success.

    Raises LoginError with a generic message on any failure, and locks the name
    for a while after too many wrong passwords in a row.
    `now` is only passed by tests, to pretend time has passed.
    """
    users_file = users_file or config.USERS_FILE
    now = now or datetime.now(UTC)
    name = rules.normalize_username(username)

    # A badly formed name can't belong to any account. We still run bcrypt so the
    # reply time looks the same, but we don't record it (it could never be locked anyway).
    if rules.validate_username(name):
        passwords.verify_password(password, _dummy_hash())
        raise LoginError(LOGIN_FAILED_MESSAGE)

    data = _load_accounts(users_file)
    attempts = data["login_attempts"].get(name)
    # While locked, even the right password is refused. Otherwise an attacker
    # could keep guessing during the lock and still learn when a guess is correct.
    if attempts and _is_locked(attempts, now):
        raise AccountLockedError(ACCOUNT_LOCKED_MESSAGE)

    user = data["users"].get(name)
    stored_hash = user["password_hash"] if user else _dummy_hash()
    # bcrypt runs in both cases (real or dummy hash), so the timing is the same.
    password_ok = passwords.verify_password(password, stored_hash)

    if user and password_ok:
        if attempts:  # Only rewrite the file if there is a counter to clear.
            del data["login_attempts"][name]
            file_storage.write_json(users_file, data)
        return name

    # Failures are counted for ANY well-formed name, existing or not, so the
    # "locked" message can't be used to discover which accounts exist.
    just_locked = _record_failure(data, name, now)
    file_storage.write_json(users_file, data)
    if just_locked:
        raise AccountLockedError(ACCOUNT_LOCKED_MESSAGE)
    raise LoginError(LOGIN_FAILED_MESSAGE)


def change_password(
    username: str,
    old_password: str,
    new_password: str,
    users_file: Path | None = None,
    now: datetime | None = None,
) -> None:
    """Replace the user's password, after checking the current one.

    Raises AccountError if the new password breaks the rules, equals the old one,
    or the current password is wrong (or the account is locked).
    """
    users_file = users_file or config.USERS_FILE

    # Check the new password first: if it's weak, refuse before running bcrypt
    # or counting a failed attempt, since the request can't succeed anyway.
    errors = rules.validate_password(new_password)
    if new_password == old_password:
        errors.append(SAME_PASSWORD_MESSAGE)
    if errors:
        raise AccountError(errors)

    # Reuse login() to check the current password, so wrong guesses here are
    # counted and locked exactly like on the login screen. Without this, someone
    # using an unlocked computer could guess the password here without limit.
    try:
        name = login(username, old_password, users_file, now)
    except AccountLockedError as error:
        raise AccountError([str(error)]) from None
    except LoginError:
        raise AccountError([WRONG_CURRENT_PASSWORD_MESSAGE]) from None

    data = _load_accounts(users_file)  # Reload: login() may have just saved the file.
    data["users"][name]["password_hash"] = passwords.hash_password(new_password)
    file_storage.write_json(users_file, data)


@cache
def _dummy_hash() -> str:
    """Return a real bcrypt hash of a throwaway password, made once and then reused.

    When a username doesn't exist we still check the password against this, so the
    reply takes as long as a real check. Otherwise a fast reply would reveal
    "this username doesn't exist" (a timing attack). It is built on first use, not at
    import, so it uses the same BCRYPT_ROUNDS as real hashes and costs nothing until needed.
    """
    return passwords.hash_password("not-a-real-password-0")


def _load_accounts(users_file: Path) -> dict[str, Any]:
    """Load users.json and make sure both top-level sections exist."""
    data = file_storage.read_json(users_file)
    data.setdefault("users", {})
    data.setdefault("login_attempts", {})
    return data


def _is_locked(attempts: dict[str, Any], now: datetime) -> bool:
    """Return True if this name's lock time hasn't passed yet."""
    locked_until = attempts.get("locked_until")
    return locked_until is not None and now < datetime.fromisoformat(locked_until)


def _record_failure(data: dict[str, Any], name: str, now: datetime) -> bool:
    """Add one failed attempt for `name`. Return True if this failure locks it.

    When the limit is reached, the counter goes back to 0 and the lock end time is
    saved, so after the lock the user gets a fresh set of attempts.
    """
    entry = data["login_attempts"].setdefault(name, {"failed": 0, "locked_until": None})
    entry["failed"] += 1

    if entry["failed"] >= config.MAX_LOGIN_ATTEMPTS:
        entry["failed"] = 0
        entry["locked_until"] = (now + timedelta(minutes=config.LOCKOUT_MINUTES)).isoformat()
        return True
    return False
