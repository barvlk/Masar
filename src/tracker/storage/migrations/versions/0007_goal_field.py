"""Goals choose their field: goals.field_id (and weekly goals are used from now on).

A path with more than one number field (Sleep: hours and nap; Courses: lessons and
minutes) let the goal count only the FIRST number field. Now the user picks the field.
NULL means "the main field", so every existing goal keeps counting what it counted.

The `period` column already allowed "week" (planned in step C3), so weekly goals need
no change to the table.

Revision ID: 0007
Revises: 0006
Created: 2026-12-18
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add goals.field_id, a nullable link to fields.id."""
    # batch_alter_table: SQLite can't add a foreign key to an existing table, so Alembic
    # rebuilds the table (copy, swap) behind the scenes. On Postgres it is a plain ALTER.
    with op.batch_alter_table("goals") as batch:
        batch.add_column(sa.Column("field_id", sa.Integer(), nullable=True))
        batch.create_foreign_key(
            "fk_goals_field_id_fields", "fields", ["field_id"], ["id"], ondelete="SET NULL"
        )


def downgrade() -> None:
    """Remove goals.field_id. Weekly goals have no place before this step: removed too."""
    op.execute("DELETE FROM goals WHERE period = 'week'")
    with op.batch_alter_table("goals") as batch:
        batch.drop_constraint("fk_goals_field_id_fields", type_="foreignkey")
        batch.drop_column("field_id")
