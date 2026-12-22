"""Tests for core/friend_streaks.py: a day counts only if both logged, and only with both
people's yes."""

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from support.users import PASSWORD, make_accounts

from tracker.auth import accounts
from tracker.core import categories, entries, friend_streaks, friends
from tracker.core.categories import CategoryError
from tracker.core.friend_streaks import StreakError
from tracker.core.friends import FriendError
from tracker.storage import database as db

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)  # 15:00 in Riyadh, the default zone
START = date(2026, 12, 10)


@pytest.fixture(autouse=True)
def ali_and_sara_are_friends() -> None:
    """ali and sara are friends with Gym and Study each; omar is nobody's friend."""
    make_accounts("ali", "sara", "omar")
    befriend("ali", "sara")
    for name in ("ali", "sara", "omar"):
        categories.add_template(name, "Gym")
        categories.add_template(name, "Study")


def befriend(one: str, other: str) -> None:
    friends.send_request(one, other)
    friends.accept_request(other, one)


def invited(viewer: str = "sara") -> int:
    """The id of the viewer's only waiting invitation."""
    [found] = friend_streaks.list_invitations(viewer)
    return found.streak_id


def start_streak() -> int:
    """ali invites sara on Gym, she accepts with her Gym on START. Return the id."""
    friend_streaks.invite("ali", "sara", "Gym")
    streak_id = invited()
    friend_streaks.accept("sara", streak_id, "Gym", now=NOW)
    return streak_id


def log(username: str, *offsets: int, path: str = "Gym") -> None:
    """Log the path on START + each offset."""
    raw = {"Gym": {"duration": "30"}, "Study": {"subject": "Math"}}[path]
    for offset in offsets:
        day = START + timedelta(days=offset)
        entries.add_entry(username, path, raw, entry_date=day, now=NOW + timedelta(days=60))


def days(viewer: str = "ali", after: int = 0) -> int:
    """The streak the viewer sees `after` days from START."""
    [found] = friend_streaks.list_streaks(viewer, now=NOW + timedelta(days=after))
    return found.days


def rows() -> int:
    with db.get_engine().connect() as conn:
        return conn.execute(select(func.count()).select_from(db.friend_streaks)).scalar()


# ---------------- counting ----------------


def test_only_days_both_logged_count() -> None:
    start_streak()
    log("ali", 0, 1, 2)
    log("sara", 1, 2)
    assert days(after=2) == 2
    assert days("sara", after=2) == 2  # the same number for both


def test_a_day_one_of_them_missed_breaks_it() -> None:
    start_streak()
    log("ali", 0, 1, 2, 3)
    log("sara", 0, 1, 3)
    assert days(after=3) == 1


def test_today_is_not_over_yet() -> None:
    start_streak()
    log("ali", 0, 1)
    log("sara", 0)
    [seen] = friend_streaks.list_streaks("ali", now=NOW + timedelta(days=1))
    assert (seen.days, seen.i_logged, seen.friend_logged) == (1, True, False)
    [seen] = friend_streaks.list_streaks("sara", now=NOW + timedelta(days=1))
    assert (seen.days, seen.i_logged, seen.friend_logged) == (1, False, True)
    assert days(after=2) == 0  # yesterday passed without sara


def test_days_before_accepting_never_count() -> None:
    log("ali", -2, -1)
    log("sara", -2, -1)
    start_streak()
    assert days() == 0
    log("ali", 0)
    log("sara", 0)
    assert days() == 1


def test_other_paths_do_not_count() -> None:
    start_streak()
    log("ali", 0)
    log("sara", 0, path="Study")
    assert days() == 0


def test_two_time_zones_see_one_number() -> None:
    """22:00 UTC on the 11th: already the 12th in Riyadh, still the 11th in London.

    sara can still log the 11th, so the streak isn't broken for ali either.
    """
    entries.set_timezone("sara", "Europe/London")
    start_streak()
    log("ali", 0, 1)
    log("sara", 0)
    late = datetime(2026, 12, 11, 22, 0, tzinfo=UTC)
    for viewer in ("ali", "sara"):
        [seen] = friend_streaks.list_streaks(viewer, now=late)
        assert seen.days == 1


def test_longest_first() -> None:
    start_streak()
    friend_streaks.invite("sara", "ali", "Study")
    friend_streaks.accept("ali", invited("ali"), "Study", now=NOW)
    for name in ("ali", "sara"):
        log(name, 0, path="Study")
    assert [(s.path, s.days) for s in friend_streaks.list_streaks("ali", NOW)] == [
        ("Study", 1),
        ("Gym", 0),
    ]


# ---------------- both must say yes ----------------


def test_an_invitation_is_not_a_streak() -> None:
    assert friend_streaks.invite("ali", "sara", " gym ") == "Gym"
    assert friend_streaks.list_streaks("ali") == friend_streaks.list_streaks("sara") == []
    [mine] = friend_streaks.list_invitations("ali")
    [hers] = friend_streaks.list_invitations("sara")
    assert (mine.sent_by_me, mine.friend.username, mine.path) == (True, "sara", "Gym")
    assert (hers.sent_by_me, hers.friend.username, hers.path) == (False, "ali", "Gym")


def test_nobody_accepts_their_own_invitation() -> None:
    friend_streaks.invite("ali", "sara", "Gym")
    with pytest.raises(StreakError):
        friend_streaks.accept("ali", invited("ali"), "Study")


def test_accepting_with_another_path_shows_each_their_own_name() -> None:
    friend_streaks.invite("ali", "sara", "Gym")
    friend_streaks.accept("sara", invited(), "Study", now=NOW)
    assert friend_streaks.list_streaks("ali")[0].path == "Gym"
    assert friend_streaks.list_streaks("sara")[0].path == "Study"
    assert friend_streaks.list_invitations("sara") == []


def test_accepting_twice_is_refused() -> None:
    streak_id = start_streak()
    with pytest.raises(StreakError):
        friend_streaks.accept("sara", streak_id, "Study")


def test_inviting_each_other_becomes_one_streak() -> None:
    friend_streaks.invite("ali", "sara", "Gym")
    friend_streaks.invite("sara", "ali", "Gym")
    first = next(i for i in friend_streaks.list_invitations("sara") if not i.sent_by_me)
    friend_streaks.accept("sara", first.streak_id, "Gym", now=NOW)
    assert rows() == 1
    assert len(friend_streaks.list_streaks("ali")) == 1


def test_one_streak_per_path_with_the_same_friend() -> None:
    friend_streaks.invite("ali", "sara", "Gym")
    with pytest.raises(StreakError):
        friend_streaks.invite("ali", "sara", "Gym")
    friend_streaks.accept("sara", invited(), "Gym", now=NOW)
    for one, other in (("ali", "sara"), ("sara", "ali")):
        with pytest.raises(StreakError):
            friend_streaks.invite(one, other, "Gym")
    # and her Gym can't be used for a second one either
    friend_streaks.invite("ali", "sara", "Study")
    with pytest.raises(StreakError):
        friend_streaks.accept("sara", invited(), "Gym", now=NOW)


def test_the_same_path_with_two_friends() -> None:
    befriend("ali", "omar")
    start_streak()
    friend_streaks.invite("ali", "omar", "Gym")
    friend_streaks.accept("omar", invited("omar"), "Gym", now=NOW)
    seen = {item.friend.username for item in friend_streaks.list_streaks("ali")}
    assert seen == {"sara", "omar"}
    assert len(friend_streaks.list_streaks("sara")) == 1  # not omar's


# ---------------- refused ----------------


@pytest.mark.parametrize("other", ["omar", "nobody", "ali", "../x"])
def test_only_friends_can_be_invited(other: str) -> None:
    with pytest.raises(FriendError):
        friend_streaks.invite("ali", other, "Gym")
    assert rows() == 0


def test_a_waiting_friend_request_is_not_enough() -> None:
    friends.send_request("ali", "omar")
    with pytest.raises(FriendError):
        friend_streaks.invite("ali", "omar", "Gym")


def test_only_my_own_active_path() -> None:
    categories.archive_category("ali", "Study")
    for path in ("Study", "Sleep", ""):
        with pytest.raises(CategoryError):
            friend_streaks.invite("ali", "sara", path)
    friend_streaks.invite("ali", "sara", "Gym")
    with pytest.raises(CategoryError):
        friend_streaks.accept("sara", invited(), "Sleep")


def test_a_stranger_can_do_nothing_with_an_id() -> None:
    friend_streaks.invite("ali", "sara", "Gym")
    streak_id = invited()
    with pytest.raises(StreakError):
        friend_streaks.accept("omar", streak_id, "Gym")
    with pytest.raises(StreakError):
        friend_streaks.stop("omar", streak_id)
    assert friend_streaks.list_invitations("omar") == friend_streaks.list_streaks("omar") == []
    assert rows() == 1


# ---------------- ending ----------------


@pytest.mark.parametrize("who", ["ali", "sara"])
def test_either_one_can_stop_and_no_entry_is_lost(who: str) -> None:
    streak_id = start_streak()
    log("ali", 0)
    friend_streaks.stop(who, streak_id)
    assert friend_streaks.list_streaks("ali") == friend_streaks.list_streaks("sara") == []
    assert len(entries.list_entries("ali")) == 1
    with pytest.raises(StreakError):
        friend_streaks.stop(who, streak_id)


@pytest.mark.parametrize("who", ["ali", "sara"])
def test_an_invitation_can_be_cancelled_or_declined(who: str) -> None:
    friend_streaks.invite("ali", "sara", "Gym")
    friend_streaks.stop(who, invited())
    assert rows() == 0


def test_ending_the_friendship_ends_the_streak() -> None:
    start_streak()
    friends.remove_friend("sara", "ali")
    assert rows() == 0
    befriend("ali", "sara")
    assert friend_streaks.list_streaks("ali") == []


@pytest.mark.parametrize("who", ["ali", "sara"])
def test_an_archived_path_hides_it_and_restoring_brings_it_back(who: str) -> None:
    start_streak()
    categories.archive_category(who, "Gym")
    assert friend_streaks.list_streaks("ali") == friend_streaks.list_streaks("sara") == []
    categories.restore_category(who, "Gym")
    assert len(friend_streaks.list_streaks("ali")) == 1


@pytest.mark.parametrize("who", ["ali", "sara"])
def test_deleting_a_path_or_an_account_removes_it(who: str) -> None:
    start_streak()
    categories.archive_category(who, "Gym")
    categories.delete_category(who, "Gym")
    assert rows() == 0
    friend_streaks.invite("ali", "sara", "Study")
    accounts.delete_account(who, PASSWORD, who)
    assert rows() == 0


def test_the_database_refuses_a_half_accepted_streak() -> None:
    friend_streaks.invite("ali", "sara", "Gym")
    refused = pytest.raises(IntegrityError, match="accepted_has_path_and_start")
    with refused, db.get_engine().begin() as conn:
        conn.execute(update(db.friend_streaks).values(started_on=START))
