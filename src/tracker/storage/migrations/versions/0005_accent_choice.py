"""Backgrounds removed (user decision 2026-12-16); the accent is one of 8 colors + amber.

The user tried the background pictures and didn't like them, so 0003 and 0004 are
undone here: the background columns and the accent mode/color columns are dropped,
and one column `accent` takes their place. Migrations already applied are never
edited or deleted: a NEW migration undoes them, so every database follows the same path.

Everyone starts on "amber" (the theme's own): nobody had picked a color they could keep.

Revision ID: 0005
Revises: 0004
Created: 2026-12-16
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ACCENT_NAMES = ("amber", "red", "orange", "yellow", "green", "teal", "blue", "purple", "pink")


def upgrade() -> None:
    """Drop the background and old accent columns, add `accent`."""
    with op.batch_alter_table("user_settings") as batch:
        batch.drop_constraint("accent_color_hex", type_="check")
        batch.drop_constraint("accent_color_when_needed", type_="check")
        batch.drop_constraint("accent_mode_known", type_="check")
        batch.drop_constraint("background_value_when_needed", type_="check")
        batch.drop_constraint("background_known", type_="check")
        batch.drop_column("accent_color")
        batch.drop_column("accent_mode")
        batch.drop_column("background_value")
        batch.drop_column("background_kind")
        batch.add_column(sa.Column("accent", sa.String(10), nullable=False, server_default="amber"))
        names = ", ".join(repr(name) for name in ACCENT_NAMES)
        batch.create_check_constraint("accent_known", f"accent IN ({names})")


def downgrade() -> None:
    """Undo: `accent` removed, the 0003/0004 columns back with their defaults."""
    with op.batch_alter_table("user_settings") as batch:
        batch.drop_constraint("accent_known", type_="check")
        batch.drop_column("accent")
        batch.add_column(
            sa.Column("background_kind", sa.String(10), nullable=False, server_default="none")
        )
        batch.add_column(sa.Column("background_value", sa.String(64), nullable=True))
        batch.add_column(
            sa.Column("accent_mode", sa.String(10), nullable=False, server_default="theme")
        )
        batch.add_column(sa.Column("accent_color", sa.String(7), nullable=True))
        batch.create_check_constraint(
            "background_known", "background_kind IN ('none', 'upload', 'gallery', 'daily')"
        )
        batch.create_check_constraint(
            "background_value_when_needed",
            "(background_kind IN ('upload', 'gallery')) = (background_value IS NOT NULL)",
        )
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
