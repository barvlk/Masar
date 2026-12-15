"""Accounts: sign-up, login, password change and recovery, with lockout.

Accounts live in the database (storage/database.py), in three tables:
    users           one row per account: username, bcrypt password hash, created_at
    recovery_codes  the account's recovery codes, as bcrypt hashes (a used one is deleted)
    sessions        web logins (auth/sessions.py); a password change deletes them all
    login_attempts  failed tries per name: {failed, locked_until, last_failed}
Plain passwords and recovery codes are never saved: only their bcrypt hashes.

Every change runs inside a transaction (`engine.begin()`): either all of it is saved,
or none of it. The slow bcrypt checks run OUTSIDE transactions, so a login never
keeps the database busy while it hashes.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import cache
from typing import Any

from sqlalchemy import Connection, and_, delete, func, insert, or_, select, update
from sqlalchemy.exc import IntegrityError

from tracker import config
from tracker.auth import passwords, recovery, rules, sessions
from tracker.storage import database as db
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


@dataclass(frozen=True)
class _StoredUser:
    """One account as read from the database (only used inside this module)."""

    id: int
    username: str
    password_hash: str
    # (row id, bcrypt hash) of each unused recovery code.
    recovery_codes: tuple[tuple[int, str], ...]


def create_account(username: str, password: str) -> NewAccount:
    """Create a new account. Return its normalized username and fresh recovery codes.

    Raises AccountError if the username or password breaks the rules,
    or if the username is already taken (case-insensitive).
    """
    name = rules.normalize_username(username)
    errors = rules.validate_username(name) + rules.validate_password(password)
    if errors:
        raise AccountError(errors)
    if _load_user(name) is not None:
        # Checked before hashing so a taken name answers fast and costs no bcrypt work.
        raise AccountError([USERNAME_TAKEN_MESSAGE])

    codes = recovery.generate_codes()
    password_hash = passwords.hash_password(password)
    code_hashes = recovery.hash_codes(codes)
    try:
        with db.get_engine().begin() as conn:
            user_id = conn.execute(
                insert(db.users).values(
                    username=name, password_hash=password_hash, created_at=datetime.now(UTC)
                )
            ).inserted_primary_key[0]
            _save_codes(conn, user_id, code_hashes)
            # Failed attempts made before this name existed shouldn't lock out its new owner.
            conn.execute(delete(db.login_attempts).where(db.login_attempts.c.username == name))
    except IntegrityError:
        # Two sign-ups with the same name at the same moment: both passed the check
        # above, but the UNIQUE rule in the database lets only one in.
        raise AccountError([USERNAME_TAKEN_MESSAGE]) from None
    return NewAccount(name, tuple(codes))


def login(username: str, password: str, now: datetime | None = None) -> str:
    """Check the username and password. Return the normalized username on success.

    Raises LoginError with a generic message on any failure, and AccountLockedError
    after too many wrong tries in a row. `now` is only passed by tests.
    """
    check = _password_check(password)
    return _check_with_lockout(username, check, LOGIN_FAILED_MESSAGE, now).username


def change_password(
    username: str, old_password: str, new_password: str, now: datetime | None = None
) -> None:
    """Replace the user's password, after checking the current one.

    Raises AccountError if the new password breaks the rules, equals the old one,
    or the current password is wrong (or the account is locked).
    Every web session of the user ends too (see _set_password_hash).
    """
    # Check the new password first: if it's weak, refuse before running bcrypt
    # or counting a failed attempt, since the request can't succeed anyway.
    errors = rules.validate_password(new_password)
    if new_password == old_password:
        errors.append(SAME_PASSWORD_MESSAGE)
    if errors:
        raise AccountError(errors)

    user = _confirm_password(username, old_password, now)
    _set_password_hash(user.id, passwords.hash_password(new_password))


def recover_account(
    username: str, code: str, new_password: str, now: datetime | None = None
) -> int:
    """Set a new password using a recovery code. Return how many codes are left.

    The used code is deleted, so it can never work twice. Wrong codes count toward
    the same lockout as wrong passwords; otherwise attackers would guess codes instead.
    Every web session ends: whoever got in with the old password is logged out.
    Raises AccountError with a generic message on any failure.
    """
    errors = rules.validate_password(new_password)
    if errors:
        raise AccountError(errors)

    matched_code_id: int | None = None

    def code_matches(user: _StoredUser | None) -> bool:
        nonlocal matched_code_id  # Lets this inner function set the variable above.
        stored = user.recovery_codes if user else ()
        index = recovery.find_matching_code(code, [h for _, h in stored], _dummy_hash())
        matched_code_id = None if index is None else stored[index][0]
        return matched_code_id is not None

    try:
        user = _check_with_lockout(username, code_matches, RECOVERY_FAILED_MESSAGE, now)
    except LoginError as error:  # Also catches AccountLockedError (it's a subclass).
        raise AccountError([str(error)]) from None

    new_hash = passwords.hash_password(new_password)
    codes = db.recovery_codes.c
    with db.get_engine().begin() as conn:
        used = conn.execute(
            delete(db.recovery_codes).where(codes.id == matched_code_id, codes.user_id == user.id)
        )
        # 0 rows deleted = the same code was used by another request a moment ago.
        # Refuse, so one code can never reset the password twice.
        if used.rowcount != 1:
            raise AccountError([RECOVERY_FAILED_MESSAGE])
        conn.execute(
            update(db.users).where(db.users.c.id == user.id).values(password_hash=new_hash)
        )
        sessions.delete_user_sessions(conn, user.id)
        return _count_codes(conn, user.id)


def regenerate_recovery_codes(
    username: str, password: str, now: datetime | None = None
) -> list[str]:
    """Replace all of the user's recovery codes with new ones, and return the new codes.

    For when codes run out or get lost. Needs the current password; old codes stop working.
    """
    user = _confirm_password(username, password, now)
    codes = recovery.generate_codes()
    code_hashes = recovery.hash_codes(codes)
    with db.get_engine().begin() as conn:
        conn.execute(delete(db.recovery_codes).where(db.recovery_codes.c.user_id == user.id))
        _save_codes(conn, user.id, code_hashes)
    return codes


def delete_account(
    username: str, password: str, confirmation: str, now: datetime | None = None
) -> None:
    """Permanently delete the account and ALL its data. There is no undo.

    Needs two confirmations: `confirmation` must be the username (stops accidents),
    and `password` must be right (stops someone else at an unlocked computer).
    Raises AccountError if either check fails; nothing is deleted then.
    """
    # Check the typed confirmation first: no bcrypt, no failed attempt counted.
    if rules.normalize_username(confirmation) != rules.normalize_username(username):
        raise AccountError([DELETE_CONFIRMATION_MESSAGE])
    user = _confirm_password(username, password, now)

    # Order matters. Delete the data folder FIRST, then the account. If we stop in
    # between, the worst case is an account with no data (the user can retry). The other
    # order could leave a data folder with no account, and someone who later signs up
    # with the same name would inherit the old user's data.
    file_storage.delete_user_folder(user.username)

    with db.get_engine().begin() as conn:
        # ON DELETE CASCADE removes the recovery codes and sessions (later, everything) too.
        conn.execute(delete(db.users).where(db.users.c.id == user.id))
        conn.execute(delete(db.login_attempts).where(db.login_attempts.c.username == user.username))


def account_summary(username: str) -> dict[str, Any]:
    """Return safe-to-share facts about an account (for data export).

    Never includes the password hash or recovery code hashes: they are useless to the
    user, and a leaked export could let someone try to crack them offline.
    Raises AccountError if the account doesn't exist.
    """
    name = rules.normalize_username(username)
    with db.get_engine().connect() as conn:
        row = conn.execute(
            select(db.users.c.id, db.users.c.created_at).where(db.users.c.username == name)
        ).first()
        if row is None:
            raise AccountError([LOGIN_FAILED_MESSAGE])
        codes_left = _count_codes(conn, row.id)
    return {
        "username": name,
        "created_at": db.as_utc(row.created_at).isoformat(),
        "recovery_codes_left": codes_left,
    }


# ---------------- helpers ----------------


def _check_with_lockout(
    username: str,
    check: Callable[[_StoredUser | None], bool],
    failed_message: str,
    now: datetime | None,
) -> _StoredUser:
    """Run a secret check (password or recovery code) behind the shared lockout.

    `check` gets the saved account, or None if the name doesn't exist, and must do the
    same slow work in both cases. Returns the account on success.
    All login-style protections live here, once: generic messages, timing, lockout.
    """
    # Always UTC: SQLite keeps no time zone, so every saved time must be in the same one.
    now = (now or datetime.now(UTC)).astimezone(UTC)
    name = rules.normalize_username(username)

    # A badly formed name can't belong to any account. We still run the check so the
    # reply time looks the same, but we don't record it (it could never be locked anyway).
    if rules.validate_username(name):
        check(None)
        raise LoginError(failed_message)

    with db.get_engine().connect() as conn:
        attempts = conn.execute(
            select(db.login_attempts).where(db.login_attempts.c.username == name)
        ).first()
    # While locked, even the right secret is refused. Otherwise an attacker could
    # keep guessing during the lock and still learn when a guess is correct.
    if attempts and _is_locked(attempts.locked_until, now):
        raise AccountLockedError(ACCOUNT_LOCKED_MESSAGE)

    user = _load_user(name)
    if check(user) and user is not None:
        if attempts:  # Only write if there is a counter to clear.
            with db.get_engine().begin() as conn:
                conn.execute(delete(db.login_attempts).where(db.login_attempts.c.username == name))
        return user

    # Failures are counted for ANY well-formed name, existing or not, so the
    # "locked" message can't be used to discover which accounts exist.
    if _record_failure(name, now):
        raise AccountLockedError(ACCOUNT_LOCKED_MESSAGE)
    raise LoginError(failed_message)


def _confirm_password(username: str, password: str, now: datetime | None) -> _StoredUser:
    """Check the current password of a logged-in user, through the shared lockout.

    Used before sensitive changes. Without the lockout, someone at an unlocked
    computer could guess the password here without limit. Raises AccountError.
    """
    try:
        return _check_with_lockout(username, _password_check(password), LOGIN_FAILED_MESSAGE, now)
    except AccountLockedError as error:
        raise AccountError([str(error)]) from None
    except LoginError:
        raise AccountError([WRONG_CURRENT_PASSWORD_MESSAGE]) from None


def _password_check(password: str) -> Callable[[_StoredUser | None], bool]:
    """Return a check (for _check_with_lockout) that compares `password` with the account's.

    bcrypt runs even for a missing user (against a dummy hash), so the timing is
    the same and doesn't reveal whether the name exists.
    """

    def password_matches(user: _StoredUser | None) -> bool:
        stored_hash = user.password_hash if user else _dummy_hash()
        return passwords.verify_password(password, stored_hash)

    return password_matches


@cache
def _dummy_hash() -> str:
    """Return a real bcrypt hash of a throwaway password, made once and then reused.

    When a username doesn't exist we still check the password against this, so the
    reply takes as long as a real check. Otherwise a fast reply would reveal
    "this username doesn't exist" (a timing attack). It is built on first use, not at
    import, so it uses the same BCRYPT_ROUNDS as real hashes and costs nothing until needed.
    """
    return passwords.hash_password("not-a-real-password-0")


def _load_user(name: str) -> _StoredUser | None:
    """Read one account and its unused recovery codes, or None if the name is free."""
    with db.get_engine().connect() as conn:
        row = conn.execute(select(db.users).where(db.users.c.username == name)).first()
        if row is None:
            return None
        codes = conn.execute(
            select(db.recovery_codes.c.id, db.recovery_codes.c.code_hash)
            .where(db.recovery_codes.c.user_id == row.id)
            .order_by(db.recovery_codes.c.id)
        ).all()
    return _StoredUser(row.id, row.username, row.password_hash, tuple(map(tuple, codes)))


def _save_codes(conn: Connection, user_id: int, code_hashes: list[str]) -> None:
    """Insert the recovery code hashes for one user (inside the caller's transaction)."""
    conn.execute(
        insert(db.recovery_codes), [{"user_id": user_id, "code_hash": h} for h in code_hashes]
    )


def _count_codes(conn: Connection, user_id: int) -> int:
    """Return how many unused recovery codes the user has."""
    return conn.execute(
        select(func.count())
        .select_from(db.recovery_codes)
        .where(db.recovery_codes.c.user_id == user_id)
    ).scalar_one()


def _set_password_hash(user_id: int, password_hash: str) -> None:
    """Save a new password hash for the user, and log them out everywhere.

    Both in ONE transaction: a new password with the old sessions still open would
    leave in anyone who used the old password.
    """
    with db.get_engine().begin() as conn:
        conn.execute(
            update(db.users).where(db.users.c.id == user_id).values(password_hash=password_hash)
        )
        sessions.delete_user_sessions(conn, user_id)


def _is_locked(locked_until: datetime | None, now: datetime) -> bool:
    """Return True if this name's lock time hasn't passed yet."""
    locked_until = db.as_utc(locked_until)
    return locked_until is not None and now < locked_until


def _record_failure(name: str, now: datetime) -> bool:
    """Add one failed attempt for `name`, in one transaction. Return True if it locks it.

    When the limit is reached, the counter goes back to 0 and the lock end time is
    saved, so after the lock the user gets a fresh set of attempts.
    """
    attempts = db.login_attempts.c
    with db.get_engine().begin() as conn:
        _remove_stale_attempts(conn, now)
        # "failed = failed + 1" is done BY the database, not read-add-write in Python.
        # So two wrong guesses arriving together both count; neither overwrites the other.
        added = conn.execute(
            update(db.login_attempts)
            .where(attempts.username == name)
            .values(failed=attempts.failed + 1, last_failed=now)
        )
        if added.rowcount == 0:  # First failure for this name: no row yet.
            conn.execute(insert(db.login_attempts).values(username=name, failed=1, last_failed=now))

        failed = conn.execute(select(attempts.failed).where(attempts.username == name)).scalar_one()
        if failed < config.MAX_LOGIN_ATTEMPTS:
            return False
        conn.execute(
            update(db.login_attempts)
            .where(attempts.username == name)
            .values(failed=0, locked_until=now + timedelta(minutes=config.LOCKOUT_MINUTES))
        )
        return True


def _remove_stale_attempts(conn: Connection, now: datetime) -> None:
    """Delete, in ONE query, the attempt records that no longer matter.

    Every wrong guess at a new name adds a row, so without this the table grows forever.
    A record is stale when it is not locked AND its last failure is LOCKOUT_MINUTES old:
    the same window as the lock, so a slow guesser still gets at most
    MAX_LOGIN_ATTEMPTS tries per LOCKOUT_MINUTES. (NULL last_failed = an old record.)
    """
    attempts = db.login_attempts.c
    window_start = now - timedelta(minutes=config.LOCKOUT_MINUTES)
    conn.execute(
        delete(db.login_attempts).where(
            and_(
                or_(attempts.locked_until.is_(None), attempts.locked_until <= now),
                or_(attempts.last_failed.is_(None), attempts.last_failed <= window_start),
            )
        )
    )
