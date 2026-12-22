"""Accounts: sign-up, login, email verification, password change and reset, with lockout.

Accounts live in the database (storage/database.py):
    users           one row per account: username, email (required, unique),
                    email_verified_at, bcrypt password hash, created_at
    email_tokens    one-time links sent by email (auth/email_tokens.py)
    sessions        web logins (auth/sessions.py); a password change deletes them all
    login_attempts  failed tries per name: {failed, locked_until, last_failed}
Plain passwords are never saved: only their bcrypt hashes. A forgotten password is
reset with a link sent to the account's email (the only way back in).

Every change runs inside a transaction (`engine.begin()`): either all of it is saved,
or none of it. The slow bcrypt checks run OUTSIDE transactions, so a login never
keeps the database busy while it hashes.
"""

import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import cache
from typing import Any

from sqlalchemy import Connection, and_, delete, insert, or_, select, update
from sqlalchemy.exc import IntegrityError

from tracker import config
from tracker.auth import email_tokens, passwords, rules, sessions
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
# Shown clearly at sign-up (the user's choice). It does reveal that the address has an
# account, like USERNAME_TAKEN_MESSAGE does for names; the sign-up rate limit slows
# down anyone trying many addresses. "Forgot password" never reveals it.
EMAIL_TAKEN_MESSAGE = "This email is already used by another account."
RESET_LINK_INVALID_MESSAGE = "This link has expired or was already used. Ask for a new one."
ALREADY_VERIFIED_MESSAGE = "This email is already confirmed."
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
    `retry_after` is how many seconds the lock still lasts (for the web's Retry-After).
    """

    def __init__(self, message: str, retry_after: int) -> None:
        super().__init__(message)
        self.retry_after = retry_after


@dataclass(frozen=True)
class _StoredUser:
    """One account as read from the database (only used inside this module)."""

    id: int
    username: str
    password_hash: str


def create_account(username: str, password: str, email: str, now: datetime | None = None) -> str:
    """Create a new account (email NOT verified yet). Return its normalized username.

    Raises AccountError listing every problem: a rule broken by the username, password
    or email, or a username / email that is already taken (both case-insensitive).
    """
    name = rules.normalize_username(username)
    address = rules.normalize_email(email)
    errors = (
        rules.validate_username(name)
        + rules.validate_password(password)
        + rules.validate_email(address)
    )
    if errors:
        raise AccountError(errors)
    # Checked before hashing, so a taken name answers fast and costs no bcrypt work.
    taken = _taken_messages(name, address)
    if taken:
        raise AccountError(taken)

    password_hash = passwords.hash_password(password)
    try:
        with db.get_engine().begin() as conn:
            conn.execute(
                insert(db.users).values(
                    username=name,
                    email=address,
                    password_hash=password_hash,
                    created_at=_utc(now),
                )
            )
            # Failed attempts made before this name existed shouldn't lock out its new owner.
            conn.execute(delete(db.login_attempts).where(db.login_attempts.c.username == name))
    except IntegrityError:
        # Two sign-ups with the same name or email at the same moment: both passed the
        # check above, but the UNIQUE rules in the database let only one in.
        raise AccountError(_taken_messages(name, address) or [USERNAME_TAKEN_MESSAGE]) from None
    return name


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
        # ON DELETE CASCADE removes the sessions, email links, paths and settings too.
        conn.execute(delete(db.users).where(db.users.c.id == user.id))
        conn.execute(delete(db.login_attempts).where(db.login_attempts.c.username == user.username))


def account_summary(username: str) -> dict[str, Any]:
    """Return safe-to-share facts about an account (for data export).

    Never includes the password hash: it is useless to the user, and a leaked export
    could let someone try to crack it offline.
    Raises AccountError if the account doesn't exist.
    """
    name = rules.normalize_username(username)
    users = db.users.c
    with db.get_engine().connect() as conn:
        row = conn.execute(
            select(users.email, users.email_verified_at, users.created_at).where(
                users.username == name
            )
        ).first()
    if row is None:
        raise AccountError([LOGIN_FAILED_MESSAGE])
    return {
        "username": name,
        "email": row.email,
        "email_verified": row.email_verified_at is not None,
        "created_at": db.as_utc(row.created_at).isoformat(),
    }


# ---------------- email: verification and password reset ----------------


def verification_link_token(username: str, now: datetime | None = None) -> tuple[str, str] | None:
    """Make a new "confirm your email" token. Return (token, address) to email it.

    None if the account doesn't exist or is already verified (nothing to send).
    A new token cancels the previous one, so only the latest email's link works.
    """
    now = _utc(now)
    with db.get_engine().begin() as conn:
        row = _email_row(conn, username)
        if row is None or row.email_verified_at is not None:
            return None
        token = email_tokens.create_token(conn, row.id, email_tokens.VERIFY, row.email, now)
    return token, row.email


def verify_email(token: object, now: datetime | None = None) -> str | None:
    """Use a "confirm your email" link. Return the username, or None if the link is bad.

    Using the link and marking the address verified happen in ONE transaction.
    """
    now = _utc(now)
    with db.get_engine().begin() as conn:
        used = email_tokens.use_token(conn, token, email_tokens.VERIFY, now)
        if used is None:
            return None
        conn.execute(
            update(db.users).where(db.users.c.id == used.user_id).values(email_verified_at=now)
        )
        return conn.execute(
            select(db.users.c.username).where(db.users.c.id == used.user_id)
        ).scalar_one()


def change_unverified_email(
    username: str, new_email: str, now: datetime | None = None
) -> tuple[str, str]:
    """Fix a mistyped address BEFORE it is verified. Return (token, address) to email.

    Only allowed while unverified: until then the account can do nothing else, and a
    typo would lock its owner out forever. (Changing a VERIFIED address would need the
    password, and isn't offered.) Raises AccountError on a bad or taken address.
    """
    now = _utc(now)
    name = rules.normalize_username(username)
    address = rules.normalize_email(new_email)
    errors = rules.validate_email(address)
    if errors:
        raise AccountError(errors)
    try:
        with db.get_engine().begin() as conn:
            row = _email_row(conn, name)
            if row is None:
                raise AccountError([LOGIN_FAILED_MESSAGE])
            if row.email_verified_at is not None:
                raise AccountError([ALREADY_VERIFIED_MESSAGE])
            if address != row.email and _email_owner(conn, address) is not None:
                raise AccountError([EMAIL_TAKEN_MESSAGE])
            conn.execute(update(db.users).where(db.users.c.id == row.id).values(email=address))
            # Links sent to the old address die with it (they're also checked by address).
            conn.execute(delete(db.email_tokens).where(db.email_tokens.c.user_id == row.id))
            token = email_tokens.create_token(conn, row.id, email_tokens.VERIFY, address, now)
    except IntegrityError:
        raise AccountError([EMAIL_TAKEN_MESSAGE]) from None
    return token, address


def password_reset_token(email: str, now: datetime | None = None) -> tuple[str, str] | None:
    """Make a "reset your password" token for the account with this email.

    Returns (token, address) to email, or None if no account has this address. The
    CALLER must answer the same way in both cases ("if it's registered, a link is on
    its way"), so the page never reveals which addresses have an account.
    Unverified addresses get a link too: opening it proves the address is theirs.
    """
    now = _utc(now)
    address = rules.normalize_email(email)
    if rules.validate_email(address):
        return None
    with db.get_engine().begin() as conn:
        user_id = _email_owner(conn, address)
        if user_id is None:
            return None
        token = email_tokens.create_token(conn, user_id, email_tokens.RESET, address, now)
    return token, address


def reset_link_is_valid(token: object, now: datetime | None = None) -> bool:
    """True if this reset link would still work. Uses nothing up (see email_tokens.is_usable)."""
    with db.get_engine().connect() as conn:
        return email_tokens.is_usable(conn, token, email_tokens.RESET, _utc(now))


def reset_password(
    token: object, new_password: str, now: datetime | None = None
) -> tuple[str, str]:
    """Set a new password with a reset link. Return (username, email) for the warning email.

    In ONE transaction: the link is used up, the password replaced, every session
    ended (whoever was logged in is out), the lockout counter cleared, and the email
    marked verified (only its owner could open the link).
    The new password is checked FIRST, so a weak one doesn't waste the link.
    Raises AccountError for a weak password or a bad, expired or used link.
    """
    errors = rules.validate_password(new_password)
    if errors:
        raise AccountError(errors)
    now = _utc(now)
    new_hash = passwords.hash_password(new_password)  # slow: done before the transaction
    users = db.users.c
    with db.get_engine().begin() as conn:
        used = email_tokens.use_token(conn, token, email_tokens.RESET, now)
        if used is None:
            raise AccountError([RESET_LINK_INVALID_MESSAGE])
        row = conn.execute(
            select(users.username, users.email_verified_at).where(users.id == used.user_id)
        ).one()
        conn.execute(
            update(db.users)
            .where(users.id == used.user_id)
            .values(password_hash=new_hash, email_verified_at=row.email_verified_at or now)
        )
        sessions.delete_user_sessions(conn, used.user_id)
        conn.execute(delete(db.login_attempts).where(db.login_attempts.c.username == row.username))
    return row.username, used.email


# ---------------- helpers ----------------


def _check_with_lockout(
    username: str,
    check: Callable[[_StoredUser | None], bool],
    failed_message: str,
    now: datetime | None,
) -> _StoredUser:
    """Run a secret check (the password) behind the lockout.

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
        left = db.as_utc(attempts.locked_until) - now
        raise AccountLockedError(ACCOUNT_LOCKED_MESSAGE, math.ceil(left.total_seconds()))

    user = _load_user(name)
    if check(user) and user is not None:
        if attempts:  # Only write if there is a counter to clear.
            with db.get_engine().begin() as conn:
                conn.execute(delete(db.login_attempts).where(db.login_attempts.c.username == name))
        return user

    # Failures are counted for ANY well-formed name, existing or not, so the
    # "locked" message can't be used to discover which accounts exist.
    if _record_failure(name, now):
        raise AccountLockedError(ACCOUNT_LOCKED_MESSAGE, config.LOCKOUT_MINUTES * 60)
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
    """Read one account, or None if the name is free."""
    with db.get_engine().connect() as conn:
        row = conn.execute(select(db.users).where(db.users.c.username == name)).first()
    if row is None:
        return None
    return _StoredUser(row.id, row.username, row.password_hash)


def _taken_messages(name: str, address: str) -> list[str]:
    """The "already taken" messages for this username and email (empty if both are free)."""
    with db.get_engine().connect() as conn:
        name_taken = conn.execute(select(db.users.c.id).where(db.users.c.username == name)).first()
        email_taken = _email_owner(conn, address)
    messages = []
    if name_taken is not None:
        messages.append(USERNAME_TAKEN_MESSAGE)
    if email_taken is not None:
        messages.append(EMAIL_TAKEN_MESSAGE)
    return messages


def _email_owner(conn: Connection, address: str) -> int | None:
    """The id of the account using this (normalized) address, or None."""
    return conn.execute(
        select(db.users.c.id).where(db.users.c.email == address)
    ).scalar_one_or_none()


def _email_row(conn: Connection, username: str) -> Any:
    """The account's id, email and email_verified_at, or None if there is no such account."""
    users = db.users.c
    return conn.execute(
        select(users.id, users.email, users.email_verified_at).where(
            users.username == rules.normalize_username(username)
        )
    ).first()


def _utc(now: datetime | None) -> datetime:
    """`now` (or the real time) in UTC: SQLite keeps no time zone, so we always save UTC."""
    return (now or datetime.now(UTC)).astimezone(UTC)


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
