"""Friends: ask, accept, decline, remove. A friendship always needs BOTH people.

Saved in the table `friendships` (storage/database.py), ONE row per two people:
    user_low, user_high   the two user ids, the smaller one first
    requested_by          who asked (so only the OTHER one may accept)
    status                "pending" until accepted, then "accepted"
Smaller id first means "ali + sara" and "sara + ali" are the same row, so the
database itself refuses a second one. A declined or ended friendship is deleted.

Being friends shows nothing by itself: a friend sees only what is shared on purpose.

Privacy: nothing here tells whether a username exists. Asking for a name nobody has
looks exactly like asking for a real one, and there is no "requests I sent" list,
because a name appearing in it would give the answer away.

Every function takes the logged-in user first, and only touches rows that user is part of.
"""

from dataclasses import dataclass

from sqlalchemy import ColumnElement, Connection, and_, delete, insert, or_, select, update
from sqlalchemy.exc import IntegrityError

from tracker.auth import rules
from tracker.storage import database as db

PENDING = "pending"
ACCEPTED = "accepted"

INVALID_NAME_ERROR = "That is not a valid username."
YOURSELF_ERROR = "You can't add yourself."
ALREADY_FRIENDS_ERROR = "You are already friends."
NO_REQUEST_ERROR = "There is no friend request from that person."
NOT_FRIENDS_ERROR = "That person is not in your friends."


class FriendError(Exception):
    """Raised when a friend action isn't possible. The message is safe to show the user."""


@dataclass(frozen=True)
class Person:
    """Someone on a friends list: the only two things others may see about an account."""

    username: str
    display_name: str


# ---------------- ask / accept / decline / remove ----------------


def send_request(username: str, other: str) -> bool:
    """Ask `other` to be friends. Return True only if you two are friends right away.

    That happens when `other` had already asked you: both want it, so it is accepted.
    Otherwise the answer is always False: request saved, already waiting, or no such
    user. The page must show one message for all three ("if the name exists...").

    Raises FriendError only for things that say nothing about other accounts: a badly
    formed name, your own name, or someone who already is your friend.
    """
    name = rules.normalize_username(other)
    if rules.validate_username(name):
        raise FriendError(INVALID_NAME_ERROR)
    if name == rules.normalize_username(username):
        raise FriendError(YOURSELF_ERROR)
    try:
        return _ask(username, name)
    except IntegrityError:
        # Between our look and our insert, a row for the same pair was added (you both
        # asked at the same moment, or a double click). Look again: now it is found.
        return _ask(username, name)


def accept_request(username: str, other: str) -> None:
    """Accept the request `other` sent you. Raises FriendError if there is none.

    A request YOU sent is not "from other", so nobody can accept their own request.
    """
    with db.get_engine().begin() as conn:
        me, them = _both_ids(conn, username, other, NO_REQUEST_ERROR)
        changed = conn.execute(
            update(db.friendships).where(_request_from(me, them)).values(status=ACCEPTED)
        )
        if changed.rowcount == 0:
            raise FriendError(NO_REQUEST_ERROR)


def decline_request(username: str, other: str) -> None:
    """Refuse the request `other` sent you, by deleting it. They are not told."""
    with db.get_engine().begin() as conn:
        me, them = _both_ids(conn, username, other, NO_REQUEST_ERROR)
        removed = conn.execute(delete(db.friendships).where(_request_from(me, them)))
        if removed.rowcount == 0:
            raise FriendError(NO_REQUEST_ERROR)


def remove_friend(username: str, other: str) -> None:
    """End the friendship, for both, with every list shared between the two.

    One transaction: a friendship can't be gone while its shares still work. Their
    streaks together go too: the database deletes them with the friendship (CASCADE).
    """
    with db.get_engine().begin() as conn:
        me, them = _both_ids(conn, username, other, NOT_FRIENDS_ERROR)
        removed = conn.execute(
            delete(db.friendships).where(_pair(me, them), db.friendships.c.status == ACCEPTED)
        )
        if removed.rowcount == 0:
            raise FriendError(NOT_FRIENDS_ERROR)
        shares = db.shared_lists.c
        conn.execute(
            delete(db.shared_lists).where(
                or_(
                    and_(shares.owner_id == me, shares.shared_with_id == them),
                    and_(shares.owner_id == them, shares.shared_with_id == me),
                )
            )
        )


# ---------------- lists ----------------


def list_friends(username: str) -> list[Person]:
    """Your friends, sorted by the name shown."""
    return _people(username, db.friendships.c.status == ACCEPTED)


def list_requests(username: str) -> list[Person]:
    """The people waiting for YOUR answer, sorted by the name shown.

    Requests you sent are not here, and no function returns them (see the top of the file).
    """
    return _people(
        username,
        and_(
            db.friendships.c.status == PENDING,
            # In a pair, "asked by the other person" = the asker is the row's other user.
            db.friendships.c.requested_by == db.users.c.id,
        ),
    )


def friendship_with(conn: Connection, username: str, other: str) -> tuple[int, int, int]:
    """(friendship id, my id, their id) if the two are friends NOW, else FriendError.

    For core/friend_streaks.py, inside its own transaction. A stranger, a waiting request
    and an unknown name all get the same error.
    """
    me, them = _both_ids(conn, username, other, NOT_FRIENDS_ERROR)
    found = conn.execute(
        select(db.friendships.c.id).where(_pair(me, them), db.friendships.c.status == ACCEPTED)
    ).scalar()
    if found is None:
        raise FriendError(NOT_FRIENDS_ERROR)
    return found, me, them


# ---------------- helpers ----------------


def _ask(username: str, other: str) -> bool:
    """One try at send_request, in one transaction. Names are already checked."""
    with db.get_engine().begin() as conn:
        me = _my_id(conn, username)
        them = _find_id(conn, other)
        if them is None:
            return False  # said nowhere: the caller can't tell this from a saved request
        row = conn.execute(select(db.friendships).where(_pair(me, them))).first()
        if row is None:
            conn.execute(
                insert(db.friendships).values(
                    user_low=min(me, them),
                    user_high=max(me, them),
                    requested_by=me,
                    status=PENDING,
                )
            )
            return False
        if row.status == ACCEPTED:
            raise FriendError(ALREADY_FRIENDS_ERROR)
        if row.requested_by == me:
            return False  # already asked, still waiting: asking twice changes nothing
        conn.execute(
            update(db.friendships).where(db.friendships.c.id == row.id).values(status=ACCEPTED)
        )
        return True


def _people(username: str, condition: ColumnElement[bool]) -> list[Person]:
    """The other person of each of this user's friendship rows that fit `condition`."""
    friendships, users = db.friendships.c, db.users.c
    with db.get_engine().connect() as conn:
        me = _my_id(conn, username)
        rows = conn.execute(
            select(users.username, users.display_name)
            .select_from(db.friendships)
            # Join the row's OTHER user: one of its two ids, and not me.
            .join(
                db.users,
                and_(
                    or_(users.id == friendships.user_low, users.id == friendships.user_high),
                    users.id != me,
                ),
            )
            .where(or_(friendships.user_low == me, friendships.user_high == me), condition)
        ).all()
    # An account made in the CLI has no display name: show its username.
    people = [Person(row.username, row.display_name or row.username) for row in rows]
    return sorted(people, key=lambda person: (person.display_name.casefold(), person.username))


def _pair(me: int, them: int) -> ColumnElement[bool]:
    """The condition for THE row of these two people, whoever asked."""
    friendships = db.friendships.c
    return and_(
        friendships.user_low == min(me, them),
        friendships.user_high == max(me, them),
    )


def _request_from(me: int, them: int) -> ColumnElement[bool]:
    """The condition for a waiting request that `them` sent to `me`."""
    friendships = db.friendships.c
    return and_(
        _pair(me, them),
        friendships.status == PENDING,
        friendships.requested_by == them,
    )


def _both_ids(conn: Connection, username: str, other: str, error: str) -> tuple[int, int]:
    """Both user ids. An unknown `other` gives `error`, the same as "nothing between you"."""
    them = _find_id(conn, other)
    if them is None:
        raise FriendError(error)
    return _my_id(conn, username), them


def _my_id(conn: Connection, username: str) -> int:
    """The logged-in user's id. Raises LookupError if the account is gone."""
    user_id = _find_id(conn, username)
    if user_id is None:
        raise LookupError(username)
    return user_id


def _find_id(conn: Connection, username: str) -> int | None:
    """The id of this username, or None if nobody has it."""
    return conn.execute(
        select(db.users.c.id).where(db.users.c.username == rules.normalize_username(username))
    ).scalar()
