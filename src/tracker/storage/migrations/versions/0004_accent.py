"""Where the accent color comes from: user_settings.accent_mode and accent_color.

Existing rows get "theme" (the theme's own amber/peach), so nobody's colors change.

Revision ID: 0004
Revises: 0003
Created: 2026-12-16
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the two columns and the rules that keep them consistent."""
    with op.batch_alter_table("user_settings") as batch:
        batch.add_column(
            sa.Column("accent_mode", sa.String(10), nullable=False, server_default="theme")
        )
        batch.add_column(sa.Column("accent_color", sa.String(7), nullable=True))
        batch.create_check_constraint(
            "accent_mode_known", "accent_mode IN ('theme', 'auto', 'custom')"
        )
        batch.create_check_constraint(
            "accent_color_when_needed",
            "(accent_mode <> 'custom' OR accent_color IS NOT NULL)"
            " AND (accent_mode <> 'theme' OR accent_color IS NULL)",
        )
        batch.create_check_constraint(
            "accent_color_hex", "accent_color IS NULL OR length(accent_color) = 7"
        )


def downgrade() -> None:
    """Undo: the rules and the columns removed."""
    with op.batch_alter_table("user_settings") as batch:
        batch.drop_constraint("accent_color_hex", type_="check")
        batch.drop_constraint("accent_color_when_needed", type_="check")
        batch.drop_constraint("accent_mode_known", type_="check")
        batch.drop_column("accent_color")
        batch.drop_column("accent_mode")
