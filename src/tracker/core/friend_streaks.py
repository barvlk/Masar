"""Streaks with friends: two friends keep one streak, each on a path of their own.

A day counts only if BOTH logged in their path that day. The counting itself is the same
algorithms/streaks.current_streak as everywhere: it just gets the days both logged.

Saved in the table `friend_streaks` (storage/database.py), one row per streak:
    friendship_id, inviter_id, inviter_path_id   the invitation
    friend_path_id, started_on                   filled when the friend accepts

Privacy, because a streak tells a friend on WHICH days you logged:
- It needs both people: one invites, the other accepts. Either one can stop it.
- Days before the acceptance never count, so accepting reveals nothing of the past.
- A friend gets the count and "logged today or not": never an entry or a number in it.
- Each one sees their OWN path's name. Only an invitation shows the inviter's path name.

Every function takes the logged-in user first and only finds streaks that user is part of,
so a guessed id is simply "not found".
"""

from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import ColumnElement, Row, Select, and_, delete, insert, or_, select, update
from sqlalchemy.exc import IntegrityError

from tracker.algorithms.streaks import current_streak
from tracker.auth import rules
from tracker.core import categories, entries, friends
from tracker.core.friends import ACCEPTED, Person
from tracker.storage import database as db

ALREADY_ERROR = "You already have a streak or an invitation with this friend on that path."
NOT_FOUND_ERROR = "That streak or invitation isn't there any more."


class StreakError(Exception):
    """Raised when a streak action isn't possible. The message is safe to show the user."""


@dataclass(frozen=True)
class Invitation:
    """A streak still waiting for one of the two to accept."""

    streak_id: int
    friend: Person
    path: str  # the inviter's path name
    sent_by_me: bool


@dataclass(frozen=True)
class FriendStreak:
    """One running streak, as THIS user sees it."""

    streak_id: int
    friend: Person
    path: str  # this user's own path name
    days: int
    i_logged: bool  # today
    friend_logged: bool  # today, by the friend's own clock


# ---------------- invite / accept / stop ----------------


def invite(username: str, friend: str, path_name: str) -> str:
    """Invite a friend to keep a streak with this user's path. Return the path's name.

    Raises CategoryError if it isn't this user's active path, FriendError if the two
    aren't friends, StreakError if this path already has a streak or a waiting
    invitation with this friend.
    """
    path = categories.get_category(username, path_name)  # own + not archived
    try:
        with db.get_engine().begin() as conn:
            friendship, me, _them = friends.friendship_with(conn, username, friend)
            path_id = conn.execute(_path_id(me, path.name)).scalar()
            if path_id is None:
                raise categories.CategoryNotFoundError(path.name)  # deleted a moment ago
            if conn.execute(_using(friendship, path_id)).first():
                raise StreakError(ALREADY_ERROR)
            conn.execute(
                insert(db.friend_streaks).values(
                    friendship_id=friendship, inviter_id=me, inviter_path_id=path_id
                )
            )
    except IntegrityError:  # a double click: the other request saved it first
        raise StreakError(ALREADY_ERROR) from None
    return path.name


def accept(username: str, streak_id: int, path_name: str, now: datetime | None = None) -> str:
    """Accept an invitation, with one of this user's own paths. Return the path's name.

    The streak starts today, by the clock of whichever of the two is behind, so the
    first day can count for both. Nobody can accept an invitation they sent.
    `now` is only passed by tests, to pin the clock.
    """
    path = categories.get_category(username, path_name)
    waiting = next(
        (item for item in list_invitations(username) if item.streak_id == streak_id), None
    )
    if waiting is None or waiting.sent_by_me:
        raise StreakError(NOT_FOUND_ERROR)
    start = _shared_today(username, waiting.friend.username, now)
    streaks = db.friend_streaks.c
    try:
        with db.get_engine().begin() as conn:
            friendship, me, _them = friends.friendship_with(conn, username, waiting.friend.username)
            path_id = conn.execute(_path_id(me, path.name)).scalar()
            if path_id is None:
                raise categories.CategoryNotFoundError(path.name)
            # You invited each other on the same path: accepting one answers both, so my
            # own waiting invitation goes away instead of blocking this one.
            conn.execute(
                delete(db.friend_streaks).where(
                    streaks.friendship_id == friendship,
                    streaks.inviter_path_id == path_id,
                    streaks.friend_path_id.is_(None),
                )
            )
            if conn.execute(_using(friendship, path_id)).first():
                raise StreakError(ALREADY_ERROR)
            changed = conn.execute(
                update(db.friend_streaks)
                .where(
                    streaks.id == streak_id,
                    streaks.friendship_id == friendship,
                    streaks.inviter_id != me,
                    streaks.friend_path_id.is_(None),  # still waiting
                )
                .values(friend_path_id=path_id, started_on=start)
            )
            if changed.rowcount != 1:
                raise StreakError(NOT_FOUND_ERROR)  # cancelled a moment ago
    except IntegrityError:
        raise StreakError(ALREADY_ERROR) from None
    return path.name


def stop(username: str, streak_id: int) -> None:
    """End a streak, or cancel / decline an invitation: for both, at once.

    One function for all of them, because the result is the same: the row is gone.
    Nobody's entries are touched.
    """
    with db.get_engine().begin() as conn:
        # The row must belong to a friendship this user is part of.
        mine = select(db.friendships.c.id).where(_part_of(username))
        removed = conn.execute(
            delete(db.friend_streaks).where(
                db.friend_streaks.c.id == streak_id,
                db.friend_streaks.c.friendship_id.in_(mine),
            )
        )
        if removed.rowcount != 1:
            raise StreakError(NOT_FOUND_ERROR)


# ---------------- lists ----------------


def list_invitations(username: str) -> list[Invitation]:
    """The waiting invitations, received and sent, oldest first."""
    return [
        Invitation(row.id, _person(row), row.inviter_path, sent_by_me=row.i_invited)
        for row in _rows(username, accepted=False)
    ]


def list_streaks(username: str, now: datetime | None = None) -> list[FriendStreak]:
    """The running streaks, longest first, then by the friend's name."""
    found = []
    for row in _rows(username, accepted=True):
        if row.i_invited:
            my_path, my_name, their_path = row.inviter_path_id, row.inviter_path, row.friend_path_id
        else:
            my_path, my_name, their_path = row.friend_path_id, row.friend_path, row.inviter_path_id
        my_days = _logged_days(my_path, row.started_on)
        their_days = _logged_days(their_path, row.started_on)
        found.append(
            FriendStreak(
                streak_id=row.id,
                friend=_person(row),
                path=my_name,
                # & keeps only the days found in both sets.
                days=current_streak(
                    my_days & their_days, _shared_today(username, row.username, now)
                ),
                i_logged=entries.today(username, now) in my_days,
                friend_logged=entries.today(row.username, now) in their_days,
            )
        )
    return sorted(found, key=lambda item: (-item.days, item.friend.display_name.casefold()))


# ---------------- helpers ----------------


def _rows(username: str, accepted: bool) -> list[Row]:
    """This user's streaks (or waiting invitations), with both paths and the friend.

    Checked here, every time: the two are friends now, and neither path is archived. An
    archived path hides its streak from both; restoring the path brings it back.
    """
    streaks, friendships, users = db.friend_streaks.c, db.friendships.c, db.users.c
    inviter_path = db.categories.alias("inviter_path")
    friend_path = db.categories.alias("friend_path")
    query = (
        select(
            streaks.id,
            streaks.inviter_path_id,
            streaks.friend_path_id,
            streaks.started_on,
            inviter_path.c.name.label("inviter_path"),
            friend_path.c.name.label("friend_path"),
            users.username,
            users.display_name,
            # The joined user is the OTHER one: if they didn't invite, I did.
            (streaks.inviter_id != users.id).label("i_invited"),
        )
        .select_from(db.friend_streaks)
        .join(db.friendships, friendships.id == streaks.friendship_id)
        .join(inviter_path, inviter_path.c.id == streaks.inviter_path_id)
        # LEFT join: an invitation has no friend's path yet.
        .outerjoin(friend_path, friend_path.c.id == streaks.friend_path_id)
        .join(
            db.users,
            and_(
                or_(users.id == friendships.user_low, users.id == friendships.user_high),
                users.username != rules.normalize_username(username),
            ),
        )
        .where(
            _part_of(username),
            friendships.status == ACCEPTED,
            inviter_path.c.archived.is_(False),
        )
        .order_by(streaks.id)
    )
    if accepted:
        query = query.where(friend_path.c.archived.is_(False))
    else:
        query = query.where(streaks.friend_path_id.is_(None))
    with db.get_engine().connect() as conn:
        return list(conn.execute(query))


def _part_of(username: str) -> ColumnElement[bool]:
    """The condition for the friendships this user is one of the two in."""
    me = (
        select(db.users.c.id)
        .where(db.users.c.username == rules.normalize_username(username))
        .scalar_subquery()
    )
    return or_(db.friendships.c.user_low == me, db.friendships.c.user_high == me)


def _using(friendship: int, path_id: int) -> Select:
    """The streaks and invitations of this friendship that already use this path."""
    streaks = db.friend_streaks.c
    return select(streaks.id).where(
        streaks.friendship_id == friendship,
        or_(streaks.inviter_path_id == path_id, streaks.friend_path_id == path_id),
    )


def _path_id(user_id: int, path_name: str) -> Select:
    """The id of this user's own path, by its saved name."""
    paths = db.categories.c
    return select(paths.id).where(paths.user_id == user_id, paths.name == path_name)


def _logged_days(path_id: int, start: date) -> set[date]:
    """The days with at least one entry in this path, from the streak's first day on."""
    logged = db.entries.c
    with db.get_engine().connect() as conn:
        return set(
            conn.execute(
                select(logged.date)
                .where(logged.category_id == path_id, logged.date >= start)
                .distinct()
            ).scalars()
        )


def _shared_today(username: str, friend: str, now: datetime | None) -> date:
    """The earlier of the two people's "today" (they may live in different time zones).

    The streak is counted up to it, so both see the same number, and it never breaks
    while one of them still has time to log.
    """
    return min(entries.today(username, now), entries.today(friend, now))


def _person(row: Row) -> Person:
    """The friend on this row. An account made in the CLI has no display name."""
    return Person(row.username, row.display_name or row.username)
