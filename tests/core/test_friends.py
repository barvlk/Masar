"""Tests for core/friends.py: both must agree, names are never given away, users stay apart."""

import pytest
from sqlalchemy import func, insert, select
from sqlalchemy.engine import Row
from support.users import PASSWORD, make_accounts

from tracker.auth import accounts
from tracker.core import categories, friends, profile
from tracker.core.friends import FriendError, Person
from tracker.storage import database as db


@pytest.fixture(autouse=True)
def three_users() -> None:
    """ali, sara and omar. ali has the smallest id, omar the biggest."""
    make_accounts("ali", "sara", "omar")


def names(people: list[Person]) -> list[str]:
    """Just the usernames, so expected lists are easy to read."""
    return [person.username for person in people]


def rows() -> list[Row]:
    """Every row of the friendships table."""
    with db.get_engine().connect() as conn:
        return list(conn.execute(select(db.friendships)))


def befriend(first: str, second: str) -> None:
    """Make two users friends, the normal way."""
    friends.send_request(first, second)
    friends.accept_request(second, first)


def user_id(username: str) -> int:
    with db.get_engine().connect() as conn:
        return conn.execute(select(db.users.c.id).where(db.users.c.username == username)).scalar()


def share(owner: str, with_whom: str) -> None:
    """Put a shared list in the database (core/sharing.py comes in the next step)."""
    category = categories.add_template(owner, "Study")
    with db.get_engine().begin() as conn:
        path = conn.execute(
            select(db.categories.c.id).where(
                db.categories.c.user_id == user_id(owner), db.categories.c.name == category.name
            )
        ).scalar()
        conn.execute(
            insert(db.shared_lists).values(
                owner_id=user_id(owner), category_id=path, shared_with_id=user_id(with_whom)
            )
        )


def shares_count() -> int:
    with db.get_engine().connect() as conn:
        return conn.execute(select(func.count()).select_from(db.shared_lists)).scalar()


# ---------------- asking ----------------


# Both orders: the asker has the smaller id, then the bigger one.
@pytest.mark.parametrize(("asker", "asked"), [("ali", "sara"), ("sara", "ali")])
def test_a_request_waits_for_the_other_person(asker: str, asked: str) -> None:
    assert friends.send_request(asker, asked) is False
    assert names(friends.list_requests(asked)) == [asker]
    assert friends.list_friends(asker) == friends.list_friends(asked) == []


def test_the_asker_sees_no_list_of_sent_requests() -> None:
    friends.send_request("ali", "sara")
    assert friends.list_requests("ali") == []


def test_a_name_nobody_has_looks_like_a_real_one() -> None:
    """Otherwise anyone could try names and learn who has an account."""
    assert friends.send_request("ali", "nobody") == friends.send_request("ali", "sara")
    assert len(rows()) == 1  # nothing was saved for "nobody"


def test_the_name_may_be_typed_loosely() -> None:
    friends.send_request("ali", "  SARA ")
    assert names(friends.list_requests("sara")) == ["ali"]


@pytest.mark.parametrize("name", ["", "ab", "../sara", "سارة", "a" * 21])
def test_a_badly_formed_name_is_refused(name: str) -> None:
    with pytest.raises(FriendError, match=friends.INVALID_NAME_ERROR):
        friends.send_request("ali", name)


@pytest.mark.parametrize("name", ["ali", " ALI "])
def test_i_cannot_add_myself(name: str) -> None:
    with pytest.raises(FriendError, match=friends.YOURSELF_ERROR):
        friends.send_request("ali", name)
    assert rows() == []


def test_asking_twice_keeps_one_request() -> None:
    friends.send_request("ali", "sara")
    assert friends.send_request("ali", "sara") is False
    assert len(rows()) == 1


def test_asking_each_other_makes_friends_at_once() -> None:
    friends.send_request("ali", "sara")
    assert friends.send_request("sara", "ali") is True
    assert names(friends.list_friends("ali")) == ["sara"]
    assert names(friends.list_friends("sara")) == ["ali"]
    assert len(rows()) == 1


def test_asking_a_friend_again_says_so() -> None:
    befriend("ali", "sara")
    with pytest.raises(FriendError, match=friends.ALREADY_FRIENDS_ERROR):
        friends.send_request("ali", "sara")


def test_two_requests_at_the_same_moment(monkeypatch: pytest.MonkeyPatch) -> None:
    """sara's request is saved after ali's looked for a row, just before ali's is added."""
    real_insert = friends.insert

    def insert_after_sara(table):
        monkeypatch.setattr(friends, "insert", real_insert)  # only the first time
        monkeypatch.setattr(friends, "_ask", ask_after_the_clash)
        raise friends.IntegrityError("UNIQUE", {}, Exception())

    real_ask = friends._ask

    def ask_after_the_clash(username: str, other: str) -> bool:
        with db.get_engine().begin() as conn:
            low, high = sorted((user_id("ali"), user_id("sara")))
            row = {"user_low": low, "user_high": high, "requested_by": user_id("sara")}
            conn.execute(insert(db.friendships).values(status="pending", **row))
        return real_ask(username, other)

    monkeypatch.setattr(friends, "insert", insert_after_sara)
    assert friends.send_request("ali", "sara") is True  # both asked: friends
    assert len(rows()) == 1


# ---------------- answering ----------------


def test_accepting_makes_both_friends() -> None:
    befriend("ali", "sara")
    assert names(friends.list_friends("ali")) == ["sara"]
    assert names(friends.list_friends("sara")) == ["ali"]
    assert friends.list_requests("sara") == []


def test_i_cannot_accept_my_own_request() -> None:
    """The most important rule: a friendship can't be made by one side."""
    friends.send_request("ali", "sara")
    with pytest.raises(FriendError, match=friends.NO_REQUEST_ERROR):
        friends.accept_request("ali", "sara")
    assert friends.list_friends("ali") == []


def test_declining_deletes_the_request_and_allows_a_new_one() -> None:
    friends.send_request("ali", "sara")
    friends.decline_request("sara", "ali")
    assert rows() == []
    friends.send_request("ali", "sara")
    assert names(friends.list_requests("sara")) == ["ali"]


def test_i_cannot_decline_a_request_i_sent() -> None:
    friends.send_request("ali", "sara")
    with pytest.raises(FriendError, match=friends.NO_REQUEST_ERROR):
        friends.decline_request("ali", "sara")
    assert names(friends.list_requests("sara")) == ["ali"]


@pytest.mark.parametrize("answer", [friends.accept_request, friends.decline_request])
@pytest.mark.parametrize("name", ["sara", "nobody", "../sara"])
def test_answering_a_request_that_is_not_there(answer, name: str) -> None:
    """A real name and an unknown one get the same message."""
    with pytest.raises(FriendError, match=friends.NO_REQUEST_ERROR):
        answer("ali", name)


def test_declining_does_not_end_a_friendship() -> None:
    befriend("ali", "sara")
    with pytest.raises(FriendError, match=friends.NO_REQUEST_ERROR):
        friends.decline_request("sara", "ali")
    assert names(friends.list_friends("ali")) == ["sara"]


# ---------------- removing ----------------


@pytest.mark.parametrize(("who", "other"), [("ali", "sara"), ("sara", "ali")])
def test_either_one_can_end_it_for_both(who: str, other: str) -> None:
    befriend("ali", "sara")
    friends.remove_friend(who, other)
    assert friends.list_friends("ali") == friends.list_friends("sara") == []


def test_ending_it_stops_the_shares_between_the_two_only() -> None:
    befriend("ali", "sara")
    befriend("ali", "omar")
    share("ali", "sara")
    share("sara", "ali")
    share("omar", "ali")
    friends.remove_friend("ali", "sara")
    assert shares_count() == 1  # omar's share stays
    assert names(friends.list_friends("ali")) == ["omar"]


@pytest.mark.parametrize("name", ["sara", "nobody"])
def test_removing_someone_who_is_not_a_friend(name: str) -> None:
    friends.send_request("ali", "sara")  # a waiting request isn't a friendship
    with pytest.raises(FriendError, match=friends.NOT_FRIENDS_ERROR):
        friends.remove_friend("ali", name)
    assert len(rows()) == 1


# ---------------- other people, names, deleted accounts ----------------


def test_a_third_person_sees_and_changes_nothing() -> None:
    befriend("ali", "sara")
    assert friends.list_friends("omar") == friends.list_requests("omar") == []
    with pytest.raises(FriendError):
        friends.remove_friend("omar", "sara")
    assert names(friends.list_friends("ali")) == ["sara"]


def test_a_third_person_cannot_answer_for_me() -> None:
    friends.send_request("ali", "sara")
    with pytest.raises(FriendError):
        friends.accept_request("omar", "ali")
    assert friends.list_friends("ali") == []


def test_only_the_username_and_the_shown_name_are_given() -> None:
    profile.save_profile("sara", profile.Profile("سارة", 2003, "female"))
    befriend("ali", "sara")
    assert friends.list_friends("ali") == [Person("sara", "سارة")]
    assert friends.list_friends("sara") == [Person("ali", "ali")]  # no profile: the username


def test_friends_are_sorted_by_the_shown_name() -> None:
    profile.save_profile("sara", profile.Profile("Zain", 2003, "female"))
    profile.save_profile("omar", profile.Profile("adam", 2003, "male"))
    befriend("ali", "sara")
    befriend("omar", "ali")
    assert names(friends.list_friends("ali")) == ["omar", "sara"]


def test_a_deleted_account_leaves_every_list() -> None:
    befriend("ali", "sara")
    friends.send_request("omar", "sara")
    accounts.delete_account("sara", PASSWORD, "sara")
    assert friends.list_friends("ali") == []
    assert rows() == []


def test_an_account_that_is_gone_cannot_ask() -> None:
    with pytest.raises(LookupError):
        friends.send_request("ghost", "ali")
