"""The user's saved look: theme, size, language, background and accent (`user_settings`).

Saved with the ACCOUNT, not the browser, so the user's choices follow them to every
device they log in on. (Before logging in, the browser cookie is used instead.)

This module only stores and reads. Which values are allowed is decided by the web's
appearance.from_mapping, which checks every value before saving and again after
reading. The database adds its own CHECK rules on theme and language as a last line.
"""

from sqlalchemy import insert, select, update

from tracker.auth import rules
from tracker.storage import database as db


def get_appearance(username: str) -> dict[str, str] | None:
    """Return the saved choices as text ({"theme": "dark", ...}), or None if never saved.

    Text, because that's what appearance.from_mapping checks (same as a form or a cookie).
    """
    settings, users = db.user_settings.c, db.users.c
    query = (
        select(settings.theme, settings.font_scale, settings.language)
        .join(db.users)
        .where(users.username == rules.normalize_username(username))
    )
    with db.get_engine().connect() as conn:
        row = conn.execute(query).first()
    if row is None:
        return None
    return {"theme": row.theme, "font_scale": str(row.font_scale), "language": row.language}


def save_appearance(username: str, theme: str, font_scale: float, language: str) -> None:
    """Save the user's choices (already checked by the caller). Raises LookupError if no account.

    One row per user: the first save inserts it, later saves update it.
    """
    _save(username, {"theme": theme, "font_scale": font_scale, "language": language})


def get_background(username: str) -> tuple[str, str | None]:
    """Return the saved background as (kind, value), or ("none", None) if never saved.

    kind is "none", "upload", "gallery" or "daily"; value is the uploaded file's name
    or the gallery picture's id (None for the others). core/backgrounds.py reads this.
    """
    settings, users = db.user_settings.c, db.users.c
    query = (
        select(settings.background_kind, settings.background_value)
        .join(db.users)
        .where(users.username == rules.normalize_username(username))
    )
    with db.get_engine().connect() as conn:
        row = conn.execute(query).first()
    if row is None:
        return ("none", None)
    return (row.background_kind, row.background_value)


def save_background(username: str, kind: str, value: str | None) -> None:
    """Save the background choice. Raises LookupError if no account.

    The database refuses an unknown kind, and an upload or gallery choice without
    a value (CHECK rules), so a mistake in a caller can't be stored.
    """
    _save(username, {"background_kind": kind, "background_value": value})


def get_accent(username: str) -> tuple[str, str | None]:
    """Return (mode, base color) of the accent, or ("theme", None) if never saved.

    mode is "theme", "auto" or "custom"; the color is "#RRGGBB" or None.
    """
    settings, users = db.user_settings.c, db.users.c
    query = (
        select(settings.accent_mode, settings.accent_color)
        .join(db.users)
        .where(users.username == rules.normalize_username(username))
    )
    with db.get_engine().connect() as conn:
        row = conn.execute(query).first()
    if row is None:
        return ("theme", None)
    return (row.accent_mode, row.accent_color)


def save_accent(username: str, mode: str, color: str | None) -> None:
    """Save where the accent comes from and its base color. Raises LookupError if no account.

    The database refuses an unknown mode, "custom" without a color and "theme" with one.
    """
    _save(username, {"accent_mode": mode, "accent_color": color})


def _save(username: str, values: dict[str, object]) -> None:
    """Write `values` into the user's settings row. Raises LookupError if no account.

    One row per user: the first save inserts it (the other columns get their
    defaults), later saves update only the columns given.
    """
    name = rules.normalize_username(username)
    with db.get_engine().begin() as conn:
        user_id = conn.execute(
            select(db.users.c.id).where(db.users.c.username == name)
        ).scalar_one_or_none()
        if user_id is None:
            raise LookupError(name)
        changed = conn.execute(
            update(db.user_settings).where(db.user_settings.c.user_id == user_id).values(values)
        )
        if changed.rowcount == 0:  # never saved before: no row to update yet
            conn.execute(insert(db.user_settings).values(user_id=user_id, **values))
