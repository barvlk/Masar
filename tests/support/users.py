"""Make test accounts. Paths, settings and entries belong to a real account in the
database, so a test that gives "ali" a path must create "ali" first.

Every account needs an email now. Tests get "<name>@example.com" (example.com is
reserved for examples: it can never be a real person's inbox), already confirmed,
because most tests are about something else than the email gate.

Not a test file itself (no test_ prefix), so pytest doesn't collect it.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import update

from tracker.auth import accounts, sessions
from tracker.storage import database

PASSWORD = "MySecret123"


def email_of(name: str) -> str:
    """The email every test account `name` gets."""
    return f"{name}@example.com"


def new_account(name: str, password: str = PASSWORD, *, verified: bool = True) -> str:
    """Create the account `name` with email_of(name); confirmed unless verified=False."""
    username = accounts.create_account(name, password, email_of(name.strip()))
    if verified:
        mark_verified(username)
    return username


def mark_verified(username: str) -> None:
    """Mark the account's email as confirmed, as if its link had been opened."""
    with database.get_engine().begin() as conn:
        conn.execute(
            update(database.users)
            .where(database.users.c.username == username)
            .values(email_verified_at=datetime.now(UTC))
        )


def backdate_account(username: str, days: int = 60) -> None:
    """Pretend the account was made `days` ago (Reports offers no week before that)."""
    with database.get_engine().begin() as conn:
        conn.execute(
            update(database.users)
            .where(database.users.c.username == username)
            .values(created_at=datetime.now(UTC) - timedelta(days=days))
        )


def make_accounts(*names: str) -> None:
    """Create a confirmed account for each name (all with PASSWORD), skipping names that exist."""
    for name in names:
        try:
            accounts.account_summary(name)
        except accounts.AccountError:  # no such account yet
            new_account(name)


def username_of(token: object, now: datetime | None = None) -> str | None:
    """Who this session token belongs to, or None (a shorter way to ask session_account)."""
    account = sessions.session_account(token, now)
    return account.username if account else None
