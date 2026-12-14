"""Accounts: sign-up, login, password change and recovery, with lockout.

Accounts are saved in data/users.json with this shape:
    {
      "users": {"ali": {"password_hash": "$2b$...", "recovery_codes": ["$2b$...", ...],
                        "created_at": "<UTC time>"}},
      "login_attempts": {"ali": {"failed": 2, "locked_until": null,
                                 "last_failed": "<UTC time>"}}
    }
Attempt records are deleted once they are LOCKOUT_MINUTES old and not locked.
Plain passwords and recovery codes are never saved: only their bcrypt hashes.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import cache
from pathlib import Path
from typing import Any

from tracker import config
from tracker.auth import passwords, recovery, rules
from tracker.storage import file_storage

# One message for "no such user" AND "wrong password", so attackers can't
# find out which usernames exist.
LOGIN_FAILED_MESSAGE = "Wrong username or password."
ACCOUNT_LOCKED_MESSAGE = f"Too many failed attempts. Try again in {config.LOCKOUT_MINUTES} minutes."
USERNAME_TAKEN_MESSAGE = "This username is already taken."
# The user is already logged in when changing a password, so this message can be specific.
WRONG_CURRENT_PASSWORD_MESSAGE = "Current password is wrong."
SAME_PASSWORD_MESSAGE = "New password must be different from the current one."
# Same idea as LOGIN_FAILED_MESSAGE: never reveal whether the username exists.
RECOVERY_FAILED_MESSAGE = "Wrong username or recovery code."
DELETE_CONFIRMATION_MESSAGE = "To confirm, type your username exactly."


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


@dataclass(frozen=True)
class NewAccount:
    """What create_account returns: the username and its recovery codes.

    This is the ONLY time the codes exist as plain text. Show them to the user once.
    """

    username: str
    recovery_codes: tuple[str, ...]


def create_account(username: str, password: str, users_file: Path | None = None) -> NewAccount:
    """Create a new account. Return its normalized username and fresh recovery codes.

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

    codes = recovery.generate_codes()
    data["users"][name] = {
        "password_hash": passwords.hash_password(password),
        "recovery_codes": recovery.hash_codes(codes),
        "created_at": datetime.now(UTC).isoformat(),
    }
    # Failed attempts recorded before this name existed shouldn't lock out its new owner.
    data["login_attempts"].pop(name, None)
    file_storage.write_json(users_file, data)
    return NewAccount(name, tuple(codes))


def login(
    username: str,
    password: str,
    users_file: Path | None = None,
    now: datetime | None = None,
) -> str:
    """Check the username and password. Return the normalized username on success.

    Raises LoginError with a generic message on any failure, and AccountLockedError
    after too many wrong tries in a row. `now` is only passed by tests.
    """

    def password_matches(user: dict[str, Any] | None) -> bool:
        # bcrypt runs even for a missing user (against a dummy hash), so the
        # timing is the same and doesn't reveal whether the name exists.
        stored_hash = user["password_hash"] if user else _dummy_hash()
        return passwords.verify_password(password, stored_hash)

    name, _ = _check_with_lockout(
        username, password_matches, LOGIN_FAILED_MESSAGE, users_file or config.USERS_FILE, now
    )
    return name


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

    name = _confirm_password(username, old_password, users_file, now)
    data = _load_accounts(users_file)  # Reload: login() may have just saved the file.
    data["users"][name]["password_hash"] = passwords.hash_password(new_password)
    file_storage.write_json(users_file, data)


def recover_account(
    username: str,
    code: str,
    new_password: str,
    users_file: Path | None = None,
    now: datetime | None = None,
) -> int:
    """Set a new password using a recovery code. Return how many codes are left.

    The used code is deleted, so it can never work twice. Wrong codes count toward
    the same lockout as wrong passwords; otherwise attackers would guess codes instead.
    Raises AccountError with a generic message on any failure.
    """
    users_file = users_file or config.USERS_FILE
    errors = rules.validate_password(new_password)
    if errors:
        raise AccountError(errors)

    matched_index: int | None = None

    def code_matches(user: dict[str, Any] | None) -> bool:
        nonlocal matched_index  # Lets this inner function set the variable above.
        code_hashes = user.get("recovery_codes", []) if user else []
        matched_index = recovery.find_matching_code(code, code_hashes, _dummy_hash())
        return matched_index is not None

    try:
        name, data = _check_with_lockout(
            username, code_matches, RECOVERY_FAILED_MESSAGE, users_file, now
        )
    except LoginError as error:  # Also catches AccountLockedError (it's a subclass).
        raise AccountError([str(error)]) from None

    user = data["users"][name]
    del user["recovery_codes"][matched_index]
    user["password_hash"] = passwords.hash_password(new_password)
    file_storage.write_json(users_file, data)
    return len(user["recovery_codes"])


def regenerate_recovery_codes(
    username: str,
    password: str,
    users_file: Path | None = None,
    now: datetime | None = None,
) -> list[str]:
    """Replace all of the user's recovery codes with new ones, and return the new codes.

    For when codes run out or get lost. Needs the current password; old codes stop working.
    """
    users_file = users_file or config.USERS_FILE
    name = _confirm_password(username, password, users_file, now)

    codes = recovery.generate_codes()
    data = _load_accounts(users_file)
    data["users"][name]["recovery_codes"] = recovery.hash_codes(codes)
    file_storage.write_json(users_file, data)
    return codes


def delete_account(
    username: str,
    password: str,
    confirmation: str,
    users_file: Path | None = None,
    now: datetime | None = None,
) -> None:
    """Permanently delete the account and ALL its data. There is no undo.

    Needs two confirmations: `confirmation` must be the username (stops accidents),
    and `password` must be right (stops someone else at an unlocked computer).
    Raises AccountError if either check fails; nothing is deleted then.
    """
    users_file = users_file or config.USERS_FILE

    # Check the typed confirmation first: no bcrypt, no failed attempt counted.
    if rules.normalize_username(confirmation) != rules.normalize_username(username):
        raise AccountError([DELETE_CONFIRMATION_MESSAGE])
    name = _confirm_password(username, password, users_file, now)

    # Order matters. Delete the data folder FIRST, then the account. If we stop in
    # between, the worst case is an account with no data (the user can retry). The other
    # order could leave a data folder with no account, and someone who later signs up
    # with the same name would inherit the old user's data.
    file_storage.delete_user_folder(name)

    data = _load_accounts(users_file)
    del data["users"][name]
    data["login_attempts"].pop(name, None)
    file_storage.write_json(users_file, data)


def account_summary(username: str, users_file: Path | None = None) -> dict[str, Any]:
    """Return safe-to-share facts about an account (for data export).

    Never includes the password hash or recovery code hashes: they are useless to the
    user, and a leaked export could let someone try to crack them offline.
    Raises AccountError if the account doesn't exist.
    """
    users_file = users_file or config.USERS_FILE
    name = rules.normalize_username(username)
    user = _load_accounts(users_file)["users"].get(name)
    if user is None:
        raise AccountError([LOGIN_FAILED_MESSAGE])
    return {
        "username": name,
        "created_at": user["created_at"],
        "recovery_codes_left": len(user.get("recovery_codes", [])),
    }


# ---------------- helpers ----------------


def _check_with_lockout(
    username: str,
    check: Callable[[dict[str, Any] | None], bool],
    failed_message: str,
    users_file: Path,
    now: datetime | None,
) -> tuple[str, dict[str, Any]]:
    """Run a secret check (password or recovery code) behind the shared lockout.

    `check` gets the user's saved record, or None if the name doesn't exist, and must
    do the same slow work in both cases. Returns (username, accounts data) on success.
    All login-style protections live here, once: generic messages, timing, lockout.
    """
    now = now or datetime.now(UTC)
    name = rules.normalize_username(username)

    # A badly formed name can't belong to any account. We still run the check so the
    # reply time looks the same, but we don't record it (it could never be locked anyway).
    if rules.validate_username(name):
        check(None)
        raise LoginError(failed_message)

    data = _load_accounts(users_file)
    attempts = data["login_attempts"].get(name)
    # While locked, even the right secret is refused. Otherwise an attacker could
    # keep guessing during the lock and still learn when a guess is correct.
    if attempts and _is_locked(attempts, now):
        raise AccountLockedError(ACCOUNT_LOCKED_MESSAGE)

    user = data["users"].get(name)
    if check(user) and user is not None:
        if attempts:  # Only rewrite the file if there is a counter to clear.
            del data["login_attempts"][name]
            file_storage.write_json(users_file, data)
        return name, data

    # Failures are counted for ANY well-formed name, existing or not, so the
    # "locked" message can't be used to discover which accounts exist.
    just_locked = _record_failure(data, name, now)
    file_storage.write_json(users_file, data)
    if just_locked:
        raise AccountLockedError(ACCOUNT_LOCKED_MESSAGE)
    raise LoginError(failed_message)


def _confirm_password(username: str, password: str, users_file: Path, now: datetime | None) -> str:
    """Check the current password of a logged-in user, through login() and its lockout.

    Used before sensitive changes. Without the lockout, someone at an unlocked
    computer could guess the password here without limit. Raises AccountError.
    """
    try:
        return login(username, password, users_file, now)
    except AccountLockedError as error:
        raise AccountError([str(error)]) from None
    except LoginError:
        raise AccountError([WRONG_CURRENT_PASSWORD_MESSAGE]) from None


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


def _remove_stale_attempts(data: dict[str, Any], now: datetime) -> None:
    """Delete the attempt records that no longer matter.

    Every wrong guess at a new name adds a record, so without this users.json
    grows forever. Done on each failure, when the file is being written anyway.
    """
    attempts = data["login_attempts"]
    # Build the list first: deleting from a dict while looping over it raises an error.
    stale = [name for name, entry in attempts.items() if _is_stale(entry, now)]
    for name in stale:
        del attempts[name]


def _is_stale(entry: dict[str, Any], now: datetime) -> bool:
    """Return True if this record can be deleted without weakening the lockout.

    An active lock is never stale. Otherwise the record is stale once its last
    failure is LOCKOUT_MINUTES old. The same window as the lock, so a slow
    guesser still gets at most MAX_LOGIN_ATTEMPTS tries per LOCKOUT_MINUTES.
    """
    if _is_locked(entry, now):
        return False
    last_failed = entry.get("last_failed")
    if last_failed is None:
        # Saved by an older version that didn't keep the time: treat it as old.
        return True
    age = now - datetime.fromisoformat(last_failed)
    return age >= timedelta(minutes=config.LOCKOUT_MINUTES)


def _record_failure(data: dict[str, Any], name: str, now: datetime) -> bool:
    """Add one failed attempt for `name`. Return True if this failure locks it.

    When the limit is reached, the counter goes back to 0 and the lock end time is
    saved, so after the lock the user gets a fresh set of attempts.
    Stale records are removed first, so the file can't grow without limit.
    """
    _remove_stale_attempts(data, now)
    entry = data["login_attempts"].setdefault(name, {"failed": 0, "locked_until": None})
    entry["failed"] += 1
    entry["last_failed"] = now.isoformat()

    if entry["failed"] >= config.MAX_LOGIN_ATTEMPTS:
        entry["failed"] = 0
        entry["locked_until"] = (now + timedelta(minutes=config.LOCKOUT_MINUTES)).isoformat()
        return True
    return False
