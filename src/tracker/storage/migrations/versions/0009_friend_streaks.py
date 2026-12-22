"""Streaks with friends: one new table, friend_streaks. Nothing existing is touched.

One row per streak two friends keep together: the friendship, who invited, the path of
each, and the day it started. friend_path_id and started_on stay NULL until the friend
accepts.

Revision ID: 0009
Revises: 0008
Created: 2026-12-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create friend_streaks."""
    op.create_table(
        "friend_streaks",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("friendship_id", sa.Integer(), nullable=False),
        sa.Column("inviter_id", sa.Integer(), nullable=False),
        sa.Column("inviter_path_id", sa.Integer(), nullable=False),
        sa.Column("friend_path_id", sa.Integer(), nullable=True),
        sa.Column("started_on", sa.Date(), nullable=True),
        sa.CheckConstraint(
            "(friend_path_id IS NULL) = (started_on IS NULL)", name="accepted_has_path_and_start"
        ),
        sa.CheckConstraint("friend_path_id <> inviter_path_id", name="two_different_paths"),
        sa.ForeignKeyConstraint(["friendship_id"], ["friendships.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["inviter_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["inviter_path_id"], ["categories.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["friend_path_id"], ["categories.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("friendship_id", "inviter_path_id", name="one_streak_per_inviter_path"),
        sa.UniqueConstraint("friendship_id", "friend_path_id", name="one_streak_per_friend_path"),
    )


def downgrade() -> None:
    """Drop friend_streaks (the streaks are lost; entries stay)."""
    op.drop_table("friend_streaks")
