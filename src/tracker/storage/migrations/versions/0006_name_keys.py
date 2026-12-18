"""Path names compared the way people write Arabic: categories.name_key recomputed.

name_key is what UNIQUE(user_id, name_key) checks, so one user can't have the same
path name twice. Until now it was only strip + casefold. From now on it also joins
runs of spaces and makes the Arabic letters people write in more than one way the
same (أ إ آ ٱ -> ا, ة -> ه, ى -> ي, short-vowel marks and "ـ" removed). The name
itself is NOT changed: only the hidden comparison key.

If two of a user's existing paths would get the same new key, nothing is changed and
the migration stops with their names: which one to keep is the user's decision, not
a migration's.

The function below is a COPY of core/categories.name_key on purpose: a migration must
keep doing what it did when it was written, even if the app's code changes later.

Revision ID: 0006
Revises: 0005
Created: 2026-12-18
"""

import re
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SAME_LETTER = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ة": "ه", "ى": "ي"})
_MARKS = re.compile("[\\u064B-\\u0652\\u0670\\u0640]")


def _new_key(name: str) -> str:
    """The key as core/categories.name_key computed it on 2026-12-18."""
    text = re.sub(" {2,}", " ", name.strip()).casefold()
    return _MARKS.sub("", text).translate(_SAME_LETTER)


def _old_key(name: str) -> str:
    """The key before this migration (for downgrade)."""
    return name.strip().casefold()


def _recompute(make_key) -> None:  # noqa: ANN001 (a plain function, local to this file)
    """Give every path its key from `make_key`, after checking no user gets a clash."""
    conn = op.get_bind()
    rows = conn.execute(sa.text("SELECT id, user_id, name FROM categories")).all()
    seen: dict[tuple[int, str], str] = {}
    clashes = []
    for row in rows:
        key = (row.user_id, make_key(row.name))
        if key in seen:
            clashes.append(f"user {row.user_id}: {seen[key]!r} and {row.name!r}")
        seen[key] = row.name
    if clashes:
        raise RuntimeError(
            "These paths would have the same name, so nothing was changed. Rename or "
            "archive one of each pair first: " + "; ".join(clashes)
        )
    # Bound parameters (:key, :id), never names pasted into the SQL text.
    for row in rows:
        conn.execute(
            sa.text("UPDATE categories SET name_key = :key WHERE id = :id"),
            {"key": make_key(row.name), "id": row.id},
        )


def upgrade() -> None:
    """Recompute every path's name_key with the new rules."""
    _recompute(_new_key)


def downgrade() -> None:
    """Back to strip + casefold."""
    _recompute(_old_key)
