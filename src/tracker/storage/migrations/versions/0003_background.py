"""The page background in user_settings: background_kind and background_value.

Existing rows get "none" (the theme's soft gradient), so nobody's look changes.

Revision ID: 0003
Revises: 0002
Created: 2026-12-16
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the two columns and the rules that keep them consistent."""
    # batch_alter_table: SQLite can't add CHECK rules to an existing table, so Alembic
    # rebuilds it (copy, swap). On Postgres it is a plain ALTER TABLE.
    with op.batch_alter_table("user_settings") as batch:
        batch.add_column(
            sa.Column("background_kind", sa.String(10), nullable=False, server_default="none")
        )
        batch.add_column(sa.Column("background_value", sa.String(64), nullable=True))
        batch.create_check_constraint(
            "background_known", "background_kind IN ('none', 'upload', 'gallery', 'daily')"
        )
        batch.create_check_constraint(
            "background_value_when_needed",
            "(background_kind IN ('upload', 'gallery')) = (background_value IS NOT NULL)",
        )


def downgrade() -> None:
    """Undo: the rules and the columns removed (uploaded files stay on disk)."""
    with op.batch_alter_table("user_settings") as batch:
        batch.drop_constraint("background_value_when_needed", type_="check")
        batch.drop_constraint("background_known", type_="check")
        batch.drop_column("background_value")
        batch.drop_column("background_kind")
