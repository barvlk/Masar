"""Server-side login sessions: the server remembers who is logged in, not the cookie.

Before, the signed cookie held the username itself. A copied cookie kept working for
30 days, and logging out couldn't stop it: the server had no record to delete.
Now the cookie holds only a long random token, and the `sessions` table holds the
token's sha256 fingerprint, its user, and two times. Logging out deletes the row,
so the token (and any copy of it) stops working at once.

Why sha256 and not bcrypt like passwords? bcrypt is slow ON PURPOSE because passwords
are short and guessable. A token is 32 random bytes: nobody can guess it, so a fast
hash is enough. We still hash it, so a leaked database holds no usable tokens.
"""

import hashlib
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import Connection, delete, insert, or_, select, update

from tracker import config
from tracker.auth import rules
from tracker.storage import database as db

# last_seen is saved at most this often, not on every request. For a 30-day idle
# timeout, a few minutes of precision is plenty, and it saves a write on every page.
TOUCH_EVERY = timedelta(minutes=5)


def start_session(username: str, now: datetime | None = None) -> str:
    """Start a session for an existing account and return its token (for the cookie).

    Call it only after the password was checked. Raises LookupError if the account
    doesn't exist. Expired sessions of everyone are cleaned up here, in one query.
    """
    now = _utc(now)
    name = rules.normalize_username(username)
    token = secrets.token_urlsafe(32)  # 32 random bytes from `secrets` (made for security)
    with db.get_engine().begin() as conn:
        _remove_expired(conn, now)
        user_id = conn.execute(
            select(db.users.c.id).where(db.users.c.username == name)
        ).scalar_one_or_none()
        if user_id is None:
            raise LookupError(name)
        conn.execute(
            insert(db.sessions).values(
                id=_fingerprint(token), user_id=user_id, created_at=now, last_seen=now
            )
        )
    return token


@dataclass(frozen=True)
class SessionAccount:
    """Who a live session belongs to, and whether their email is confirmed yet."""

    username: str
    email_verified: bool


def session_username(token: object, now: datetime | None = None) -> str | None:
    """Return the username this token belongs to, or None if it's not a live session."""
    account = session_account(token, now)
    return account.username if account else None


def session_account(token: object, now: datetime | None = None) -> SessionAccount | None:
    """Return who this token belongs to (and if their email is verified), or None.

    `token` is whatever was in the cookie (maybe nothing, maybe junk), so its type is
    checked first. An expired session is deleted when it is found. One query answers
    both "who" and "verified", because the web asks on every request.
    """
    if not isinstance(token, str) or not token:
        return None
    now = _utc(now)
    session_id = _fingerprint(token)
    query = (
        select(
            db.users.c.username,
            db.users.c.email_verified_at,
            db.sessions.c.created_at,
            db.sessions.c.last_seen,
        )
        .join(db.users)  # the foreign key tells SQLAlchemy how the two tables connect
        .where(db.sessions.c.id == session_id)
    )
    with db.get_engine().begin() as conn:
        row = conn.execute(query).first()
        if row is None:
            return None
        created_at, last_seen = db.as_utc(row.created_at), db.as_utc(row.last_seen)
        if _is_expired(created_at, last_seen, now):
            conn.execute(delete(db.sessions).where(db.sessions.c.id == session_id))
            return None
        if now - last_seen >= TOUCH_EVERY:
            conn.execute(
                update(db.sessions).where(db.sessions.c.id == session_id).values(last_seen=now)
            )
    return SessionAccount(row.username, row.email_verified_at is not None)


def end_session(token: object) -> None:
    """Log out: delete this one session. Other devices of the same user stay logged in."""
    if isinstance(token, str) and token:
        with db.get_engine().begin() as conn:
            conn.execute(delete(db.sessions).where(db.sessions.c.id == _fingerprint(token)))


def delete_user_sessions(conn: Connection, user_id: int) -> None:
    """Log the user out EVERYWHERE, inside the caller's transaction.

    Used when the password changes: if someone else knew the old password and
    logged in, a new password alone wouldn't kick them out. This does.
    """
    conn.execute(delete(db.sessions).where(db.sessions.c.user_id == user_id))


# ---------------- helpers ----------------


def _fingerprint(token: str) -> str:
    """The sha256 of the token, as 64 hex characters: what the database stores."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _utc(now: datetime | None) -> datetime:
    """`now` (or the real time) in UTC: SQLite keeps no time zone, so we always save UTC."""
    return (now or datetime.now(UTC)).astimezone(UTC)


def _is_expired(created_at: datetime, last_seen: datetime, now: datetime) -> bool:
    """True after SESSION_IDLE_DAYS without a request, or SESSION_MAX_DAYS in total.

    The total limit means even a session used every day ends one day, so a stolen
    token can't live forever.
    """
    idle_limit = timedelta(days=config.SESSION_IDLE_DAYS)
    total_limit = timedelta(days=config.SESSION_MAX_DAYS)
    return now - last_seen >= idle_limit or now - created_at >= total_limit


def _remove_expired(conn: Connection, now: datetime) -> None:
    """Delete every expired session in ONE query, so the table can't grow forever."""
    columns = db.sessions.c
    conn.execute(
        delete(db.sessions).where(
            or_(
                columns.last_seen <= now - timedelta(days=config.SESSION_IDLE_DAYS),
                columns.created_at <= now - timedelta(days=config.SESSION_MAX_DAYS),
            )
        )
    )
