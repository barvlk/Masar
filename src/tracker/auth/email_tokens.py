"""One-time links sent by email: confirm an address ("verify") or set a new password ("reset").

The rules every link follows:
- The token is 32 random bytes from `secrets` (made for security; `random` is guessable).
- Only its sha256 is stored, like sessions: a leaked database holds no working link.
  (sha256, not bcrypt: a 32-byte random token can't be guessed, so slow hashing adds nothing.)
- It expires (24 hours to verify, 30 minutes to reset).
- It works ONCE: using it deletes it, in the same query that checks it.
- A new link of the same kind replaces the old ones: only the latest email works.
- It belongs to the address it was sent to: after an email change, old links are dead.

These functions take the caller's connection, so using a link and acting on it
(changing the password, marking the email verified) happen in ONE transaction.
"""

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import Connection, delete, insert, select

from tracker import config
from tracker.storage import database as db

VERIFY = "verify"
RESET = "reset"

_LIFETIMES = {
    VERIFY: timedelta(hours=config.EMAIL_VERIFY_HOURS),
    RESET: timedelta(minutes=config.PASSWORD_RESET_MINUTES),
}


@dataclass(frozen=True)
class UsedToken:
    """Who a used link belonged to: the account and the address it was sent to."""

    user_id: int
    email: str


def create_token(conn: Connection, user_id: int, purpose: str, email: str, now: datetime) -> str:
    """Make a new link token for this user and purpose, and return it (for the email).

    Old tokens of the same purpose are deleted first ("a new link cancels the old"),
    and expired tokens of everyone are cleaned up, so the table can't grow forever.
    """
    tokens = db.email_tokens.c
    conn.execute(delete(db.email_tokens).where(tokens.expires_at <= now))
    conn.execute(
        delete(db.email_tokens).where(tokens.user_id == user_id, tokens.purpose == purpose)
    )
    token = secrets.token_urlsafe(32)
    conn.execute(
        insert(db.email_tokens).values(
            id=_fingerprint(token),
            user_id=user_id,
            purpose=purpose,
            email=email,
            expires_at=now + _LIFETIMES[purpose],
        )
    )
    return token


def use_token(conn: Connection, token: object, purpose: str, now: datetime) -> UsedToken | None:
    """Spend a token: return whose it was, or None if it's unknown, expired or already used.

    The DELETE is the check: two requests with the same link at the same moment both
    try to delete the row, and the database lets exactly one of them succeed.
    A link sent to an address the account no longer has is refused too.
    """
    if not isinstance(token, str) or not token:
        return None
    tokens = db.email_tokens.c
    token_id = _fingerprint(token)
    row = conn.execute(
        select(tokens.user_id, tokens.email, tokens.expires_at).where(
            tokens.id == token_id, tokens.purpose == purpose
        )
    ).first()
    if row is None:
        return None
    spent = conn.execute(delete(db.email_tokens).where(tokens.id == token_id))
    if spent.rowcount != 1:  # someone else used it a moment ago
        return None
    if db.as_utc(row.expires_at) <= now:
        return None  # expired: deleted above anyway, it was useless
    current_email = conn.execute(
        select(db.users.c.email).where(db.users.c.id == row.user_id)
    ).scalar_one_or_none()
    if current_email != row.email:
        return None
    return UsedToken(row.user_id, row.email)


def is_usable(conn: Connection, token: object, purpose: str, now: datetime) -> bool:
    """True if use_token would accept this token right now. Spends nothing.

    Lets the reset page say "this link has expired" BEFORE the user types a new
    password. The real check is still use_token, when the form is sent.
    """
    if not isinstance(token, str) or not token:
        return False
    tokens, users = db.email_tokens.c, db.users.c
    row = conn.execute(
        select(tokens.expires_at)
        .join(db.users, users.id == tokens.user_id)
        .where(
            tokens.id == _fingerprint(token),
            tokens.purpose == purpose,
            tokens.email == users.email,  # still the account's current address
        )
    ).first()
    return row is not None and db.as_utc(row.expires_at) > now


def _fingerprint(token: str) -> str:
    """The sha256 of the token, as 64 hex characters: what the database stores."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
