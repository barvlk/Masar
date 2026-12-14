"""The library: resources (videos, courses, books, people) the user saves for a category.

Saved in data/users/<username>/resources.csv, one row per resource:
    resource_id, category, title,          url,                   rating, note
    9c1e...,     Study,    Calculus intro, https://example.com/x, 5,      Clear examples

Every function takes the username and only touches that user's file.

Security rule (CLAUDE.md): a link must start with http:// or https://.
A link like "javascript:alert(1)" looks harmless, but when a web page shows it
as a clickable link, clicking it RUNS code inside our site, with the user's
session (XSS). Allowing only http(s) blocks that whole family of tricks
(javascript:, data:, file:, vbscript:, ...).
"""

from dataclasses import dataclass
from urllib.parse import urlsplit
from uuid import uuid4

from tracker import config
from tracker.algorithms import ranking
from tracker.core import categories
from tracker.core.validation import ValidationError, parse_value
from tracker.storage import file_storage

RESOURCES_FILENAME = "resources.csv"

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
        title=_clean_title(title),
        url=validate_url(url),
        rating=_parse_rating(rating),
        note=_clean_note(note),
    )
    rows = _read_rows(username)
    rows.append(_to_row(resource))
    _write_rows(username, rows)
    return resource


def list_resources(
    username: str, category_name: str | None = None, include_archived: bool = False
) -> list[Resource]:
    """Return the user's resources, best rated first (see algorithms.ranking).

    Pass `category_name` to get one category only (case is ignored).
    Resources of archived categories are hidden unless `include_archived` is True,
    the same way archived categories are hidden from daily use.
    """
    resources = [_from_row(row) for row in _read_rows(username)]
    if category_name is not None:
        wanted = category_name.strip().casefold()
        resources = [r for r in resources if r.category.casefold() == wanted]
    if not include_archived:
        archived = {c.name for c in categories.list_archived_categories(username)}
        resources = [r for r in resources if r.category not in archived]
    return ranking.rank(resources)


def rate_resource(username: str, resource_id: str, rating: str) -> Resource:
    """Set or change a resource's rating (e.g. after trying it). "" removes the rating."""
    new_rating = _parse_rating(rating)
    rows = _read_rows(username)
    for row in rows:
        if row["resource_id"] == resource_id:
            row["rating"] = _rating_to_text(new_rating)
            _write_rows(username, rows)
            return _from_row(row)
    raise ResourceError(RESOURCE_NOT_FOUND_ERROR)


def delete_resource(username: str, resource_id: str) -> None:
    """Delete one resource for good. Other resources are untouched."""
    rows = _read_rows(username)
    remaining = [row for row in rows if row["resource_id"] != resource_id]
    if len(remaining) == len(rows):
        raise ResourceError(RESOURCE_NOT_FOUND_ERROR)
    _write_rows(username, remaining)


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


def _clean_title(raw: str) -> str:
    """Return the title without outer spaces, or raise ResourceError if empty or too long."""
    title = raw.strip()
    if not 1 <= len(title) <= config.RESOURCE_TITLE_MAX_LENGTH:
        raise ResourceError(TITLE_ERROR)
    return title


def _clean_note(raw: str) -> str:
    """Return the note without outer spaces ("" is fine), or raise if too long."""
    note = raw.strip()
    if len(note) > config.TEXT_MAX_LENGTH:
        raise ResourceError(NOTE_TOO_LONG_ERROR)
    return note


def _parse_rating(raw: str) -> int | None:
    """Return the rating 1-5, or None if left empty (not rated yet)."""
    if not raw.strip():
        return None
    try:
        # Same rules as a scale field: a whole number from 1 to 5 (Arabic digits work too).
        return int(parse_value("scale", raw))
    except ValidationError as error:
        raise ResourceError(f"rating: {error}") from None


# ---------------- rows <-> resources ----------------


def _to_row(resource: Resource) -> dict[str, str]:
    """Turn a Resource into one CSV row (every value as text)."""
    return {
        "resource_id": resource.resource_id,
        "category": resource.category,
        "title": resource.title,
        "url": resource.url,
        "rating": _rating_to_text(resource.rating),
        "note": resource.note,
    }


def _from_row(row: dict[str, str]) -> Resource:
    """Turn one CSV row back into a Resource."""
    return Resource(
        resource_id=row["resource_id"],
        category=row["category"],
        title=row["title"],
        url=row["url"],
        rating=int(row["rating"]) if row["rating"] else None,
        note=row["note"],
    )


def _rating_to_text(rating: int | None) -> str:
    """None is saved as an empty cell, so "not rated" is never confused with a number."""
    return "" if rating is None else str(rating)


# ---------------- files ----------------


def _read_rows(username: str) -> list[dict[str, str]]:
    """Load all rows of this user's resources.csv ([] if there are none yet)."""
    path = file_storage.user_file(username, RESOURCES_FILENAME)
    return file_storage.read_csv(path, config.RESOURCE_COLUMNS)


def _write_rows(username: str, rows: list[dict[str, str]]) -> None:
    """Save all rows of this user's resources.csv, replacing the old file safely."""
    path = file_storage.user_file(username, RESOURCES_FILENAME)
    file_storage.write_csv(path, config.RESOURCE_COLUMNS, rows)
