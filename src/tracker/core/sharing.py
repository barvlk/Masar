"""Sharing: a user lets ONE friend see the resources of ONE of their paths, read only.

Saved in the table `shared_lists` (storage/database.py), one row per path + friend:
    owner_id, category_id   whose path, and which one
    shared_with_id          the friend who may look
    status                  always "accepted" here: only the owner can share, so the
                            share itself is the owner's yes
Only the resources are shared: never entries, goals or anything else of the path.

This is the first code that shows one user something of another's, so the rules are
checked when LOOKING, every time (_visible), not only when sharing: the two are friends
now, the owner shares this path with this friend, and the path isn't archived. A share
left behind by mistake would still show nothing.

What a friend gets is a SharedResource, which has no note: notes were written for
oneself. The query doesn't even read them.

It does have the resource's id, so a friend can say WHICH one to copy (shared_resource).
Knowing an id opens nothing: every function in core/resources.py also asks whose it is,
and shared_resource checks the friendship and the share again.
"""

from dataclasses import dataclass

from sqlalchemy import ColumnElement, Connection, and_, delete, func, insert, or_, select
from sqlalchemy.exc import IntegrityError

from tracker.algorithms import ranking
from tracker.auth import rules
from tracker.core import categories, friends
from tracker.core.friends import ACCEPTED, NOT_FRIENDS_ERROR, Person
from tracker.storage import database as db

NOT_SHARED_ERROR = "That resource isn't shared with you."


class SharingError(Exception):
    """Raised when something can't be shared. The message is safe to show the user."""


@dataclass(frozen=True)
class SharedResource:
    """What a friend sees of one resource. No note, on purpose.

    It has a title and a rating, so it fits algorithms.ranking.Rated.
    """

    resource_id: str
    title: str
    url: str
    rating: int | None
    kind: str | None
    subject: str


@dataclass(frozen=True)
class FromFriend:
    """One resource in "from your friends": whose it is, and in which of THEIR paths."""

    owner: Person
    path: str
    item: SharedResource

    # The two names algorithms.ranking.Rated asks for, so a mixed list can be ranked.
    @property
    def title(self) -> str:
        return self.item.title

    @property
    def rating(self) -> int | None:
        return self.item.rating


@dataclass(frozen=True)
class MyPath:
    """One of the user's own paths, on the page of one friend."""

    name: str
    resources: int  # how many the friend sees, or would see
    shared: bool


# ---------------- the owner's side ----------------


def share_path(username: str, path_name: str, friend: str) -> str:
    """Let `friend` see the resources of this user's path. Return the path's saved name.

    Sharing twice changes nothing. Raises CategoryError if the user has no such active
    path, SharingError if `friend` isn't their friend.
    """
    path = categories.get_category(username, path_name)  # own + not archived
    try:
        with db.get_engine().begin() as conn:
            me, them = _friends_ids(conn, username, friend)
            path_id = _path_id(conn, me, path.name)
            already = conn.execute(select(db.shared_lists.c.id).where(_share(path_id, them)))
            if path_id is not None and already.first() is None:
                conn.execute(
                    insert(db.shared_lists).values(
                        owner_id=me, category_id=path_id, shared_with_id=them, status=ACCEPTED
                    )
                )
    except IntegrityError:
        pass  # a double click: the same share was saved a moment ago, which is the goal
    return path.name


def stop_sharing(username: str, path_name: str, friend: str) -> str:
    """Take the path back from `friend`, at once. Return the path's saved name.

    Stopping what isn't shared changes nothing: the result is what the user wanted.
    """
    path = categories.get_category(username, path_name)
    with db.get_engine().begin() as conn:
        me, them = _friends_ids(conn, username, friend)
        conn.execute(delete(db.shared_lists).where(_share(_path_id(conn, me, path.name), them)))
    return path.name


def my_paths(username: str, friend: str) -> list[MyPath]:
    """The user's active paths, in their own order, and which ones `friend` can see."""
    paths, items, shares = db.categories.c, db.resources.c, db.shared_lists.c
    with db.get_engine().connect() as conn:
        me, them = _friends_ids(conn, username, friend)
        rows = conn.execute(
            select(
                paths.name,
                func.count(items.id).label("resources"),
                # In its own small query: a join would mix it up with the count.
                select(shares.id)
                .where(shares.category_id == paths.id, shares.shared_with_id == them)
                .exists()
                .label("shared"),
            )
            .select_from(db.categories)
            # LEFT join: a path with no resources still shows, with 0.
            .outerjoin(db.resources, and_(items.category_id == paths.id, items.archived.is_(False)))
            .where(paths.user_id == me, paths.archived.is_(False))
            .group_by(paths.id, paths.name, paths.position)
            .order_by(paths.position)
        ).all()
    return [MyPath(row.name, row.resources, bool(row.shared)) for row in rows]


# ---------------- the friend's side ----------------


def shared_with_me(username: str, owner: str) -> list[tuple[str, list[SharedResource]]]:
    """What `owner` shares with this user: (path name, its resources, best rated first).

    A shared path with nothing in it yet is there too, with an empty list. Raises
    SharingError if the two aren't friends.
    """
    paths, items = db.categories.c, db.resources.c
    with db.get_engine().connect() as conn:
        me, them = _friends_ids(conn, username, owner)
        rows = conn.execute(
            # Column by column, NOT select(resources): the note never leaves the database.
            select(
                paths.name.label("path"),
                items.id,
                items.title,
                items.url,
                items.rating,
                items.kind,
                items.subject,
            )
            .select_from(db.shared_lists)
            .join(db.categories, db.shared_lists.c.category_id == paths.id)
            .outerjoin(db.resources, and_(items.category_id == paths.id, items.archived.is_(False)))
            .where(_visible(owner_id=them, viewer_id=me))
            .order_by(paths.position)
        ).all()
    found: dict[str, list[SharedResource]] = {}
    for row in rows:
        listed = found.setdefault(row.path, [])
        if row.id is not None:  # None: the LEFT join's empty row, a path with no resources
            listed.append(
                SharedResource(
                    row.id, row.title, row.url or "", row.rating, row.kind, row.subject or ""
                )
            )
    return [(path, ranking.rank(listed)) for path, listed in found.items()]


def from_friends(username: str) -> list[FromFriend]:
    """Everything all the user's friends share with them, in one list, best rated first.

    It asks shared_with_me friend by friend (a few small queries each) instead of one
    big query of its own, so the privacy rules are written in one place only.
    """
    found: list[FromFriend] = []
    for person in friends.list_friends(username):
        try:
            shared = shared_with_me(username, person.username)
        except SharingError:
            continue  # the friendship ended between the two lines above
        found += [FromFriend(person, path, item) for path, items in shared for item in items]
    return ranking.rank(found)


def shared_resource(username: str, owner: str, resource_id: str) -> tuple[str, SharedResource]:
    """One resource `owner` shares with this user, and its path's name: to copy it.

    Looked up among what the user may see right now, so a guessed id, a path that is no
    longer shared and an archived resource are all the same SharingError.
    """
    for path, items in shared_with_me(username, owner):
        for item in items:
            if item.resource_id == resource_id:
                return path, item
    raise SharingError(NOT_SHARED_ERROR)


# ---------------- helpers ----------------


def _visible(owner_id: int, viewer_id: int) -> ColumnElement[bool]:
    """The condition for a share that `viewer_id` may look at right now.

    The friendship is checked by _friends_ids, in the same transaction, before this.
    """
    shares, paths = db.shared_lists.c, db.categories.c
    return and_(
        shares.owner_id == owner_id,
        paths.user_id == owner_id,  # the path really is the owner's
        shares.shared_with_id == viewer_id,
        shares.status == ACCEPTED,
        paths.archived.is_(False),
    )


def _share(path_id: int | None, viewer_id: int) -> ColumnElement[bool]:
    """The condition for one share. The path's id already says whose it is."""
    shares = db.shared_lists.c
    return and_(shares.category_id == path_id, shares.shared_with_id == viewer_id)


def _friends_ids(conn: Connection, username: str, other: str) -> tuple[int, int]:
    """Both user ids, only if the two are friends NOW. Everything here starts with this.

    A stranger, a waiting request and a name nobody has all get the same error, so it
    never tells whether an account exists.
    """
    friendships = db.friendships.c
    me = _user_id(conn, username)
    them = _user_id(conn, other)
    if me is None:
        raise LookupError(username)
    if them is not None:
        friends = conn.execute(
            select(friendships.id).where(
                or_(
                    and_(friendships.user_low == me, friendships.user_high == them),
                    and_(friendships.user_low == them, friendships.user_high == me),
                ),
                friendships.status == ACCEPTED,
            )
        ).first()
        if friends:
            return me, them
    raise SharingError(NOT_FRIENDS_ERROR)


def _user_id(conn: Connection, username: str) -> int | None:
    """The id of this username, or None if nobody has it."""
    return conn.execute(
        select(db.users.c.id).where(db.users.c.username == rules.normalize_username(username))
    ).scalar()


def _path_id(conn: Connection, user_id: int, path_name: str) -> int | None:
    """The id of this user's path (a saved name), or None if it was deleted a moment ago."""
    paths = db.categories.c
    return conn.execute(
        select(paths.id).where(
            paths.user_id == user_id, paths.name_key == categories.name_key(path_name)
        )
    ).scalar()
