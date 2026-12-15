"""Email for every account: users.email (required, unique), email_verified_at,
the email_tokens table for one-time links, and recovery codes removed.

"No account without an email" is enforced by the database (NOT NULL). Accounts made
before this migration have none, so it needs an address for each of them, given on
the command line so no real address is ever written in the code:

    python -m alembic -x email.<username>=<address> upgrade head

Given addresses start NOT verified: the owner confirms them like everyone else.
If any account is left without an address, the migration stops BEFORE changing anything.

Revision ID: 0002
Revises: 0001
Created: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op

from tracker.auth import rules

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

EMAIL_LENGTH = 254


def upgrade() -> None:
    """Add the email columns, fill them in, then make them required and unique."""
    # 0) Check FIRST, before changing anything: every account must have an address.
    #    (SQLite can't undo added columns if we stopped halfway, so stop before.)
    addresses = _email_for_every_account()

    # 1) Add the columns as OPTIONAL first: existing rows have no address yet.
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("email", sa.String(EMAIL_LENGTH), nullable=True))
        batch.add_column(sa.Column("email_verified_at", sa.DateTime(timezone=True)))

    # 2) Save each account's address. A bound parameter, like everywhere else:
    #    the address is data, never SQL.
    users = sa.table("users", sa.column("id"), sa.column("email"))
    connection = op.get_bind()
    for user_id, address in addresses.items():
        connection.execute(sa.update(users).where(users.c.id == user_id).values(email=address))

    # 3) Now every row has one: make it required and unique.
    with op.batch_alter_table("users") as batch:
        batch.alter_column("email", existing_type=sa.String(EMAIL_LENGTH), nullable=False)
        batch.create_unique_constraint("one_account_per_email", ["email"])

    op.create_table(
        "email_tokens",
        sa.Column("id", sa.String(64), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("purpose", sa.String(10), nullable=False),
        sa.Column("email", sa.String(EMAIL_LENGTH), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("purpose IN ('verify', 'reset')", name="purpose_known"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    # The user chose email as the only way back in: recovery codes are gone.
    op.drop_table("recovery_codes")


def downgrade() -> None:
    """Undo: recovery codes table back (empty), email table and columns removed."""
    op.create_table(
        "recovery_codes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("code_hash", sa.String(100), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.drop_table("email_tokens")
    with op.batch_alter_table("users") as batch:
        batch.drop_constraint("one_account_per_email", type_="unique")
        batch.drop_column("email_verified_at")
        batch.drop_column("email")


def _email_for_every_account() -> dict[int, str]:
    """{user id: address} from the -x email.<username>=<address> values.

    Raises (and the migration changes nothing) if any account is left without a
    valid address, or if two accounts were given the same one.
    """
    given = {
        key.removeprefix("email."): rules.normalize_email(value)
        for key, value in context.get_x_argument(as_dictionary=True).items()
        if key.startswith("email.")
    }
    users = sa.table("users", sa.column("id"), sa.column("username"))
    rows = op.get_bind().execute(sa.select(users.c.id, users.c.username)).all()
    addresses: dict[int, str] = {}
    missing: list[str] = []
    for user_id, username in rows:
        address = given.get(username, "")
        if not address or rules.validate_email(address):
            missing.append(username)
        else:
            addresses[user_id] = address
    if missing:
        example = " ".join(f"-x email.{name}=<address>" for name in missing)
        raise RuntimeError(
            f"Every account needs an email. Missing or invalid for: {', '.join(missing)}. "
            f"Run: python -m alembic {example} upgrade head"
        )
    if len(set(addresses.values())) != len(addresses):
        raise RuntimeError("Two accounts were given the same email: each needs its own.")
    return addresses
