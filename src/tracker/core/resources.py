"""The library: resources (videos, courses, books, people) the user saves for a category.

Saved in the database, table `resources` (storage/database.py), one row per resource:
    id, user_id, category_id, title, url, rating, note
An empty link or note is saved as NULL ("nothing") and comes back as "".

Every function takes the username, and every query filters on that user: nobody can
see, rate or delete someone else's resource, even by guessing its id.

Security rule (CLAUDE.md): a link must start with http:// or https://.
A link like "javascript:alert(1)" looks harmless, but when a web page shows it
as a clickable link, clicking it RUNS code inside our site, with the user's
session (XSS). Allowing only http(s) blocks that whole family of tricks
(javascript:, data:, file:, vbscript:, ...).
"""

from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from sqlalchemy import ColumnElement, Connection, Row, and_, delete, insert, select, update

from tracker import config
from tracker.algorithms import ranking
from tracker.auth import rules
from tracker.core import categories
from tracker.core.validation import ValidationError, parse_value
from tracker.storage import database as db

TITLE_ERROR = f"Title must be 1-{config.RESOURCE_TITLE_MAX_LENGTH} characters long."
URL_SCHEME_ERROR = "A link must start with http:// or https://"
URL_INVALID_ERROR = "That doesn't look like a full link, e.g. https://example.com"
URL_TOO_LONG_ERROR = f"A link can be at most {config.URL_MAX_LENGTH} characters."
NOTE_TOO_LONG_ERROR = f"A note can be at most {config.TEXT_MAX_LENGTH} characters."
RESOURCE_NOT_FOUND_ERROR = "No resource found with that id."


class ResourceError(Exception):
    """Raised when a resource can't be saved or found. The message is safe to show the user."""


@dataclass(frozen=True)
class Resource:
    """One saved resource. `url` and `note` may be "" and `rating` may be None (not rated yet).

    It has a title and a rating, so it fits algorithms.ranking.Rated.
    """

    resource_id: str
    category: str
    title: str
    url: str
    rating: int | None
    note: str


# ---------------- add / list / rate / delete ----------------


def add_resource(
    username: str,
    category_name: str,
    title: str,
    url: str = "",
    rating: str = "",
    note: str = "",
) -> Resource:
    """Check what the user typed and save a new resource. Return it.

    Only the title is required. The category must exist and not be archived
    (get_category raises CategoryError otherwise).
    """
    category = categories.get_category(username, category_name)
    resource = Resource(
        resource_id=uuid4().hex,
        category=category.name,  # the saved spelling, e.g. "study" -> "Study"
        title=clean_title(title),
        url=validate_url(url),
        rating=parse_rating(rating),
        note=clean_note(note),
    )
    with db.get_engine().begin() as conn:
        user_id = _user_id(conn, username)
        path = _path_id(conn, username, category.name)
        conn.execute(
            insert(db.resources).values(
                id=resource.resource_id,
                user_id=user_id,
                category_id=path,
                title=resource.title,
                url=resource.url or None,  # "" is saved as NULL: "no link"
                rating=resource.rating,
                note=resource.note or None,
            )
        )
    return resource


def list_resources(
    username: str, category_name: str | None = None, include_archived: bool = False
) -> list[Resource]:
    """Return the user's resources, best rated first (see algorithms.ranking).

    Pass `category_name` to get one category only (case is ignored).
    Resources of archived categories are hidden unless `include_archived` is True,
    the same way archived categories are hidden from daily use.
    """
    paths = db.categories.c
    conditions = []
    if category_name is not None:
        # The same comparison key the path was saved with (core/categories.name_key):
        # "مذاكرة" and "مذاكره" are one path. A plain strip + casefold here missed
        # every custom path with ة, أ, ى... since migration 0006 changed the keys.
        conditions.append(paths.name_key == categories.name_key(category_name))
    if not include_archived:
        conditions.append(paths.archived.is_(False))
    with db.get_engine().connect() as conn:
        found = _load_resources(conn, username, *conditions)
    # The order is decided by our own ranking algorithm (Phase 2), not by SQL.
    return ranking.rank(found)


def update_resource(
    username: str,
    resource_id: str,
    category_name: str,
    title: str,
    url: str = "",
    rating: str = "",
    note: str = "",
) -> Resource:
    """Replace a resource's details with what the edit form sent, and return it.

    The form sends EVERY field, so an emptied link or note is removed ("" -> NULL).
    Everything is checked exactly like add_resource (the link rule too), and the new
    path must be one of the user's ACTIVE paths. Raises ResourceError if the resource
    isn't this user's (a guessed id of someone else's resource is simply "not found").
    """
    category = categories.get_category(username, category_name)  # own + not archived
    details = {
        "title": clean_title(title),
        "url": validate_url(url) or None,  # "" is saved as NULL: "no link"
        "rating": parse_rating(rating),
        "note": clean_note(note) or None,
    }
    with db.get_engine().begin() as conn:
        path_id = _path_id(conn, username, category.name)
        # _mine: this id AND this user, in the same WHERE. Changed rows = 0 means it is
        # not ours (or doesn't exist): nothing is changed and the caller is told.
        changed = conn.execute(
            update(db.resources)
            .where(_mine(conn, username, resource_id))
            .values(category_id=path_id, **details)
        )
        if changed.rowcount != 1:
            raise ResourceError(RESOURCE_NOT_FOUND_ERROR)
        return _load_resources(conn, username, db.resources.c.id == resource_id)[0]


def rate_resource(username: str, resource_id: str, rating: str) -> Resource:
    """Set or change a resource's rating (e.g. after trying it). "" removes the rating."""
    new_rating = parse_rating(rating)
    with db.get_engine().begin() as conn:
        changed = conn.execute(
            update(db.resources).where(_mine(conn, username, resource_id)).values(rating=new_rating)
        )
        if changed.rowcount != 1:
            raise ResourceError(RESOURCE_NOT_FOUND_ERROR)
        return _load_resources(conn, username, db.resources.c.id == resource_id)[0]


def delete_resource(username: str, resource_id: str) -> None:
    """Delete one resource for good. Other resources are untouched."""
    with db.get_engine().begin() as conn:
        deleted = conn.execute(delete(db.resources).where(_mine(conn, username, resource_id)))
    if deleted.rowcount != 1:
        raise ResourceError(RESOURCE_NOT_FOUND_ERROR)


def export_rows(username: str) -> list[dict[str, str]]:
    """All the user's resources (archived paths too) as rows of config.RESOURCE_COLUMNS.

    The same columns resources.csv had, so the exported file keeps its shape.
    """
    return [
        {
            "resource_id": resource.resource_id,
            "category": resource.category,
            "title": resource.title,
            "url": resource.url,
            "rating": "" if resource.rating is None else str(resource.rating),
            "note": resource.note,
        }
        for resource in list_resources(username, include_archived=True)
    ]


# ---------------- checking input ----------------


def validate_url(raw: str) -> str:
    """Return the link cleaned of outer spaces, or raise ResourceError. "" means no link.

    Accepted: http:// or https:// followed by a host, e.g. https://example.com/page.
    Refused: any other scheme (javascript:, data:, file:, ftp:...), a missing host,
    and spaces or invisible control characters inside the link.
    """
    url = raw.strip()
    if not url:
        return ""
    if len(url) > config.URL_MAX_LENGTH:
        raise ResourceError(URL_TOO_LONG_ERROR)
    # Browsers silently remove tabs and new lines inside links, so "java\tscript:"
    # would still run as "javascript:". Refusing any space or control character
    # closes that trick (a real space in a link should be written as %20).
    if any(char.isspace() or not char.isprintable() for char in url):
        raise ResourceError(URL_INVALID_ERROR)

    try:
        # urlsplit cuts "https://example.com/page" into scheme "https", host "example.com"...
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        # Broken links such as "http://[abc" make urlsplit itself fail.
        raise ResourceError(URL_INVALID_ERROR) from None

    # The scheme is case-insensitive: "HTTPS://" is fine, "JavaScript:" is still refused.
    if parts.scheme.lower() not in config.ALLOWED_URL_SCHEMES:
        raise ResourceError(URL_SCHEME_ERROR)
    if not host:
        raise ResourceError(URL_INVALID_ERROR)  # e.g. "https://" or "https:example.com"
    return url


def clean_title(raw: str) -> str:
    """Return the title without outer spaces, or raise ResourceError if empty or too long."""
    title = raw.strip()
    if not 1 <= len(title) <= config.RESOURCE_TITLE_MAX_LENGTH:
        raise ResourceError(TITLE_ERROR)
    return title


def clean_note(raw: str) -> str:
    """Return the note without outer spaces ("" is fine), or raise if too long."""
    note = raw.strip()
    if len(note) > config.TEXT_MAX_LENGTH:
        raise ResourceError(NOTE_TOO_LONG_ERROR)
    return note


def parse_rating(raw: str) -> int | None:
    """Return the rating 1-5, or None if left empty (not rated yet)."""
    if not raw.strip():
        return None
    try:
        # Same rules as a scale field: a whole number from 1 to 5 (Arabic digits work too).
        return int(parse_value("scale", raw))
    except ValidationError as error:
        raise ResourceError(f"rating: {error}") from None


# ---------------- the database ----------------


def _user_id(conn: Connection, username: str) -> int | None:
    """The id of this account, or None if there is no such account.

    A malformed name ("../sara") raises ValueError: it can only come from a bug or an
    attack, and both should be noticed (same rule as core/categories.py).
    """
    name = rules.normalize_username(username)
    if rules.validate_username(name):
        raise ValueError(f"Invalid username: {username!r}")
    return conn.execute(
        select(db.users.c.id).where(db.users.c.username == name)
    ).scalar_one_or_none()


def _path_id(conn: Connection, username: str, path_name: str) -> int:
    """The id of one of this user's paths, by its saved name (already checked to exist).

    Shared by add and update, so both find the path the same way, always within the
    user's own paths.
    """
    paths = db.categories.c
    return conn.execute(
        select(paths.id).where(paths.user_id == _user_id(conn, username), paths.name == path_name)
    ).scalar_one()


def _mine(conn: Connection, username: str, resource_id: str) -> ColumnElement[bool]:
    """The WHERE for "this resource, if it belongs to this user".

    Both parts together: a guessed id of someone else's resource matches nothing,
    so it is "not found", exactly like an id that doesn't exist.
    """
    return and_(
        db.resources.c.id == resource_id, db.resources.c.user_id == _user_id(conn, username)
    )


def _load_resources(
    conn: Connection, username: str, *conditions: ColumnElement[bool]
) -> list[Resource]:
    """This user's resources (matching `conditions`), with their path's name, in ONE query."""
    resources, paths = db.resources.c, db.categories.c
    query = (
        select(resources, paths.name.label("category"))
        .join(db.categories, paths.id == resources.category_id)
        # The user filter is what keeps users apart: only this user's rows can match.
        .where(resources.user_id == _user_id(conn, username), *conditions)
        .order_by(resources.id)  # a fixed order for ties; ranking.rank decides the rest
    )
    return [_from_database(row) for row in conn.execute(query)]


def _from_database(row: Row[Any]) -> Resource:
    """Turn a database row back into a Resource. NULL link or note become ""."""
    return Resource(
        resource_id=row.id,
        category=row.category,
        title=row.title,
        url=row.url or "",
        rating=row.rating,
        note=row.note or "",
    )
