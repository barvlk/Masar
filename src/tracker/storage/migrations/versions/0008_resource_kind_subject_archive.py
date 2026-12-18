"""Library resources get a kind, a subject and an archive: three new columns.

- kind: "explainer", "exercise", "person" or "book" (config.RESOURCE_KINDS), or NULL.
- subject: the subject a resource explains ("رياضيات"), or NULL.
- archived: an archived resource leaves the library; only an archived one can be
  deleted for good (so one tap can never lose a resource).

Existing resources are NOT changed: they get NULL kind, NULL subject and
archived = false, which is exactly how they behaved before.

The kind list is COPIED here on purpose: a migration must keep doing what it did when
it was written, even if config.RESOURCE_KINDS changes later.

Revision ID: 0008
Revises: 0007
Created: 2026-12-18
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

KINDS = ("explainer", "exercise", "person", "book")


def upgrade() -> None:
    """Add resources.kind, resources.subject and resources.archived."""
    # batch_alter_table: SQLite can't add a CHECK to an existing table, so Alembic
    # rebuilds it (copy, swap) behind the scenes. On Postgres these are plain ALTERs.
    with op.batch_alter_table("resources") as batch:
        batch.add_column(sa.Column("kind", sa.String(20), nullable=True))
        batch.add_column(sa.Column("subject", sa.String(100), nullable=True))
        # server_default: the rows already there get "false" from the database itself.
        batch.add_column(
            sa.Column("archived", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        batch.create_check_constraint(
            "kind_known", "kind IS NULL OR kind IN (" + ", ".join(f"'{k}'" for k in KINDS) + ")"
        )


def downgrade() -> None:
    """Remove the three columns (kinds, subjects and the archive are lost)."""
    with op.batch_alter_table("resources") as batch:
        batch.drop_constraint("kind_known", type_="check")
        batch.drop_column("archived")
        batch.drop_column("subject")
        batch.drop_column("kind")
