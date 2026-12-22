"""The library: resources (videos, courses, books, people) the user saves for a category.

Saved in the database, table `resources` (storage/database.py), one row per resource:
    id, user_id, category_id, title, url, rating, note, kind, subject, archived
An empty link, note, kind or subject is saved as NULL ("nothing") and comes back as ""
(or None for the kind).

A resource is linked to its path by the path's id (category_id), never by its name.

Archive first, delete second: archiving is one tap and can be undone (restore); only an
archived resource can be deleted for good. So a resource is never lost by one tap.

Entries can name the resource they used (table entry_resources): "used 3 times, last
time yesterday" on the library card comes from there (usage).

Every function takes the username, and every query filters on that user: nobody can
see, rate or delete someone else's resource, even by guessing its id.

Security rule (CLAUDE.md): a link must start with http:// or https://.
A link like "javascript:alert(1)" looks harmless, but when a web page shows it
as a clickable link, clicking it RUNS code inside our site, with the user's
session (XSS). Allowing only http(s) blocks that whole family of tricks
(javascript:, data:, file:, vbscript:, ...).
"""

from dataclasses import dataclass
from datetime import date
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from sqlalchemy import ColumnElement, Connection, Row, and_, delete, func, insert, select, update

from tracker import config
from tracker.algorithms import ranking
from tracker.auth import rules
from tracker.core import categories
from tracker.core.templates import Category
from tracker.core.validation import ValidationError, parse_value
from tracker.storage import database as db

# Two messages, not one "1-100 characters": an empty title needs "write one", not a
# number range that doesn't say what went wrong.
TITLE_EMPTY_ERROR = "Write a title for the resource."
TITLE_TOO_LONG_ERROR = f"A title can be at most {config.RESOURCE_TITLE_MAX_LENGTH} characters."
URL_SCHEME_ERROR = "A link must start with http:// or https://"
URL_INVALID_ERROR = "That doesn't look like a full link, e.g. https://example.com"
URL_TOO_LONG_ERROR = f"A link can be at most {config.URL_MAX_LENGTH} characters."
NOTE_TOO_LONG_ERROR = f"A note can be at most {config.TEXT_MAX_LENGTH} characters."
RESOURCE_NOT_FOUND_ERROR = "No resource found with that id."
KIND_ERROR = "Pick one of the resource kinds."
SUBJECT_TOO_LONG_ERROR = f"A subject can be at most {config.SUBJECT_MAX_LENGTH} characters."
SUBJECT_NOT_ALLOWED_ERROR = "Only a path with a subject field can name a subject."
ARCHIVED_RESOURCE_ERROR = "That resource is archived: restore it first."
DELETE_ACTIVE_ERROR = "Archive a resource before deleting it for good."
OTHER_PATH_ERROR = "That resource belongs to another path."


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
    # Added later (migration 0008), with defaults so older code that builds a Resource
    # by hand keeps working.
    kind: str | None = None
    subject: str = ""
    archived: bool = False
    path_archived: bool = False  # its PATH is archived (read from the join, not saved here)

    @property
    def hidden(self) -> bool:
        """True if it belongs in the archive view: archived itself, or its path is."""
        return self.archived or self.path_archived


@dataclass(frozen=True)
class Usage:
    """How often entries used one resource, and the date of the latest of them."""

    count: int
    last: date


# ---------------- add / list / rate / delete ----------------


def add_resource(
    username: str,
    category_name: str,
    title: str,
    url: str = "",
    rating: str = "",
    note: str = "",
    kind: str = "",
    subject: str = "",
) -> Resource:
    """Check what the user typed and save a new resource. Return it.

    Only the title is required. The category must exist and not be archived
    (get_category raises CategoryError otherwise). A subject is only accepted for a
    path that has a "subject" field (Study).
    """
    category = categories.get_category(username, category_name)
    resource = Resource(
        resource_id=uuid4().hex,
        category=category.name,  # the saved spelling, e.g. "study" -> "Study"
        title=clean_title(title),
        url=validate_url(url),
        rating=parse_rating(rating),
        note=clean_note(note),
        kind=parse_kind(kind),
        subject=check_subject(category, subject),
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
                kind=resource.kind,
                subject=resource.subject or None,
            )
        )
    return resource


def list_resources(
    username: str, category_name: str | None = None, include_archived: bool = False
) -> list[Resource]:
    """Return the user's resources, best rated first (see algorithms.ranking).

    Pass `category_name` to get one category only (compared like names are).
    Archived resources, and the resources of archived categories, are hidden unless
    `include_archived` is True, the same way archived categories are hidden from daily use.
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
        conditions.append(db.resources.c.archived.is_(False))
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
    kind: str = "",
    subject: str = "",
) -> Resource:
    """Replace a resource's details with what the edit form sent, and return it.

    The form sends EVERY field, so an emptied link, note, kind or subject is removed.
    Everything is checked exactly like add_resource (the link rule too), and the new
    path must be one of the user's ACTIVE paths. Raises ResourceError if the resource
    isn't this user's (a guessed id of someone else's resource is simply "not found"),
    or if it is archived (restore it first: the archive is read-only).
    """
    category = categories.get_category(username, category_name)  # own + not archived
    details = {
        "title": clean_title(title),
        "url": validate_url(url) or None,  # "" is saved as NULL: "no link"
        "rating": parse_rating(rating),
        "note": clean_note(note) or None,
        "kind": parse_kind(kind),
        "subject": check_subject(category, subject) or None,
    }
    with db.get_engine().begin() as conn:
        if _get(conn, username, resource_id).archived:
            raise ResourceError(ARCHIVED_RESOURCE_ERROR)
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


def archive_resource(username: str, resource_id: str) -> Resource:
    """Move a resource to the archive (out of the library). Nothing is lost: see restore."""
    return _set_archived(username, resource_id, archived=True)


def restore_resource(username: str, resource_id: str) -> Resource:
    """Bring an archived resource back into the library."""
    return _set_archived(username, resource_id, archived=False)


def delete_resource(username: str, resource_id: str) -> None:
    """Delete one ARCHIVED resource for good. Other resources are untouched.

    An active resource is refused (DELETE_ACTIVE_ERROR): deleting is the second step,
    after archiving, so one tap can never lose a resource and its note.
    """
    with db.get_engine().begin() as conn:
        if not _get(conn, username, resource_id).archived:
            raise ResourceError(DELETE_ACTIVE_ERROR)
        conn.execute(delete(db.resources).where(_mine(conn, username, resource_id)))


# ---------------- search, subjects ----------------


def matches(resource: Resource, query: str) -> bool:
    """True if `query` is in the resource's title, note or subject ("" matches everything).

    Compared with the same key as names (categories.name_key): case, extra spaces,
    short-vowel marks and أ/إ/آ, ة/ه, ى/ي don't matter, so "مذاكره" finds "مذاكرة".
    The subject counts too: "رياضيات" finds a resource whose subject is رياضيات.

    A plain Python "in" on text, not SQL LIKE: "%" and "_" are ordinary characters
    here (no escaping needed), so searching "%" finds only a "%" in the text.
    """
    return text_matches(query, resource.title, resource.note, resource.subject)


def text_matches(query: str, *texts: str) -> bool:
    """True if `query` is in any of the texts, compared as `matches` explains.

    Apart from `matches` because a friend's shared resource is searched too, and it has
    no note.
    """
    wanted = categories.name_key(query)
    return not wanted or any(wanted in categories.name_key(text) for text in texts)


def same_title(
    username: str, category_name: str, title: str, exclude_id: str = ""
) -> Resource | None:
    """Another of the user's resources in this path with the same title, or None.

    Compared with name_key ("Calculus " = "calculus"), archived ones too: a title in
    the archive is still "already saved". `exclude_id` skips the resource being edited.
    A same title is ALLOWED (two books can share a name): this only lets the page warn.
    """
    wanted = categories.name_key(title)
    for item in list_resources(username, category_name, include_archived=True):
        if item.resource_id != exclude_id and categories.name_key(item.title) == wanted:
            return item
    return None


def has_subject_field(category: Category) -> bool:
    """True if this path has a "subject" field (Study does), so its resources can name one."""
    return any(field.name == config.SUBJECT_FIELD_KEY for field in category.fields)


def best_per_subject(found: list[Resource]) -> list[tuple[str, Resource]]:
    """For each subject, its best rated resource: [(subject, resource), ...] by subject.

    Unrated resources don't count (not tried yet). "رياضيات" and "رياضيات " are one
    subject (name_key); it is shown the way it was first written. `found` must already be
    ranked (list_resources does it), so the first one seen per subject is its best.
    """
    best: dict[str, tuple[str, Resource]] = {}
    for resource in found:
        key = categories.name_key(resource.subject)
        if key and resource.rating is not None and key not in best:
            best[key] = (resource.subject, resource)
    return sorted(best.values(), key=lambda pair: categories.name_key(pair[0]))


def known_subjects(username: str) -> list[str]:
    """Every subject the user wrote, in Study entries or on resources, once each.

    Offered as suggestions when naming a resource's subject, so the same subject is
    written the same way (and "رياضيات"/"رياضيات " still count as one: name_key).
    """
    values, fields, paths = db.entry_values.c, db.fields.c, db.categories.c
    with db.get_engine().connect() as conn:
        user_id = _user_id(conn, username)
        from_entries = conn.execute(
            select(values.value_text)
            .join(db.fields, fields.id == values.field_id)
            .join(db.categories, paths.id == fields.category_id)
            .where(paths.user_id == user_id, fields.key == config.SUBJECT_FIELD_KEY)
        ).scalars()
        from_resources = conn.execute(
            select(db.resources.c.subject).where(db.resources.c.user_id == user_id)
        ).scalars()
        seen: dict[str, str] = {}
        for subject in [*from_entries, *from_resources]:
            if subject and subject.strip():
                seen.setdefault(categories.name_key(subject), subject.strip())
    return sorted(seen.values(), key=categories.name_key)


# ---------------- entries that used a resource ----------------


def entry_resource(username: str, entry_id: str) -> str:
    """The id of the resource this entry used, or "" if none (or not this user's)."""
    links, entries = db.entry_resources.c, db.entries.c
    with db.get_engine().connect() as conn:
        found = conn.execute(
            select(links.resource_id)
            .join(db.entries, entries.id == links.entry_id)
            .where(links.entry_id == entry_id, entries.user_id == _user_id(conn, username))
        ).scalar()
    return found or ""


def check_link(username: str, category_name: str, resource_id: str, current: str = "") -> None:
    """Raise ResourceError unless an entry of this path may use this resource.

    It must be this user's, of the SAME path, and not archived (except the one the
    entry already uses: editing an old entry keeps its link). "" (no resource) is fine.
    Called BEFORE saving the entry, so a bad resource never leaves half a save.
    """
    if not resource_id:
        return
    with db.get_engine().connect() as conn:
        resource = _get(conn, username, resource_id)
    if categories.name_key(resource.category) != categories.name_key(category_name):
        raise ResourceError(OTHER_PATH_ERROR)
    if resource.hidden and resource_id != current:
        raise ResourceError(ARCHIVED_RESOURCE_ERROR)


def set_entry_resource(username: str, entry_id: str, resource_id: str) -> None:
    """Make this entry use this resource ("" = none), replacing any earlier link.

    The entry and the resource must both be this user's: an id of someone else's
    entry or resource changes nothing and raises ResourceError.
    """
    entries, links = db.entries.c, db.entry_resources.c
    with db.get_engine().begin() as conn:
        user_id = _user_id(conn, username)
        owned = conn.execute(
            select(entries.id).where(entries.id == entry_id, entries.user_id == user_id)
        ).scalar()
        if owned is None:
            raise ResourceError(RESOURCE_NOT_FOUND_ERROR)
        if resource_id:
            _get(conn, username, resource_id)  # raises if it isn't this user's
        conn.execute(delete(db.entry_resources).where(links.entry_id == entry_id))
        if resource_id:
            conn.execute(
                insert(db.entry_resources).values(entry_id=entry_id, resource_id=resource_id)
            )


def usage(username: str) -> dict[str, Usage]:
    """{resource id: Usage} for every resource of this user that an entry used.

    One query: the database counts the entries and finds the latest date per resource.
    """
    links, entries = db.entry_resources.c, db.entries.c
    with db.get_engine().connect() as conn:
        rows = conn.execute(
            select(links.resource_id, func.count(), func.max(entries.date))
            .join(db.entries, entries.id == links.entry_id)
            .where(entries.user_id == _user_id(conn, username))
            .group_by(links.resource_id)
        ).all()
    return {resource_id: Usage(count, last) for resource_id, count, last in rows}


def export_rows(username: str) -> list[dict[str, str]]:
    """All the user's resources (archived ones too) as rows of config.RESOURCE_EXPORT_COLUMNS.

    The columns resources.csv had, in the same places, then the newer ones at the end.
    """
    return [
        {
            "resource_id": resource.resource_id,
            "category": resource.category,
            "title": resource.title,
            "url": resource.url,
            "rating": "" if resource.rating is None else str(resource.rating),
            "note": resource.note,
            "kind": resource.kind or "",
            "subject": resource.subject,
            "archived": "yes" if resource.archived else "no",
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
    """Return the title without outer spaces, or raise ResourceError if empty or too long.

    Only spaces counts as empty: strip() removes them first.
    """
    title = raw.strip()
    if not title:
        raise ResourceError(TITLE_EMPTY_ERROR)
    if len(title) > config.RESOURCE_TITLE_MAX_LENGTH:
        raise ResourceError(TITLE_TOO_LONG_ERROR)
    return title


def clean_note(raw: str) -> str:
    """Return the note without outer spaces ("" is fine), or raise if too long."""
    note = raw.strip()
    if len(note) > config.TEXT_MAX_LENGTH:
        raise ResourceError(NOTE_TOO_LONG_ERROR)
    return note


def parse_kind(raw: str) -> str | None:
    """Return the kind key ("book"...), or None if left empty. Anything else is refused."""
    kind = raw.strip()
    if not kind:
        return None
    if kind not in config.RESOURCE_KINDS:
        raise ResourceError(KIND_ERROR)
    return kind


def clean_subject(raw: str) -> str:
    """Return the subject without outer spaces ("" is fine), or raise if too long."""
    subject = " ".join(raw.split())  # inner runs of spaces too: one way to write it
    if len(subject) > config.SUBJECT_MAX_LENGTH:
        raise ResourceError(SUBJECT_TOO_LONG_ERROR)
    return subject


def check_subject(category: Category, raw: str) -> str:
    """The cleaned subject, refused for a path that has no "subject" field."""
    subject = clean_subject(raw)
    if subject and not has_subject_field(category):
        raise ResourceError(SUBJECT_NOT_ALLOWED_ERROR)
    return subject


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


def _get(conn: Connection, username: str, resource_id: str) -> Resource:
    """This user's resource with this id, or ResourceError (someone else's = not found)."""
    found = _load_resources(conn, username, db.resources.c.id == resource_id)
    if not found:
        raise ResourceError(RESOURCE_NOT_FOUND_ERROR)
    return found[0]


def _set_archived(username: str, resource_id: str, archived: bool) -> Resource:
    """Archive or restore one of this user's resources, and return it."""
    with db.get_engine().begin() as conn:
        changed = conn.execute(
            update(db.resources).where(_mine(conn, username, resource_id)).values(archived=archived)
        )
        if changed.rowcount != 1:
            raise ResourceError(RESOURCE_NOT_FOUND_ERROR)
        return _get(conn, username, resource_id)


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
        select(resources, paths.name.label("category"), paths.archived.label("path_archived"))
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
        kind=row.kind,
        subject=row.subject or "",
        archived=bool(row.archived),
        path_archived=bool(row.path_archived),
    )
