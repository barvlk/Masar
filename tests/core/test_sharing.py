"""Tests for core/sharing.py: who sees whose resources. Privacy first: most tests are
about what must NOT be seen."""

from dataclasses import fields

import pytest
from sqlalchemy import delete, func, insert, select, update
from support.users import PASSWORD, make_accounts

from tracker.auth import accounts
from tracker.core import categories, entries, friends, resources, sharing
from tracker.core.categories import CategoryError
from tracker.core.sharing import MyPath, SharedResource, SharingError
from tracker.storage import database as db


@pytest.fixture(autouse=True)
def ali_and_sara_are_friends() -> None:
    """ali has Study and Gym with resources; sara is his friend; omar is nobody's."""
    make_accounts("ali", "sara", "omar")
    friends.send_request("ali", "sara")
    friends.accept_request("sara", "ali")
    for path in ("Study", "Gym"):
        categories.add_template("ali", path)
    resources.add_resource(
        "ali",
        "Study",
        "Calculus",
        url="https://example.com",
        rating="4",
        note="my private note",
        kind="book",
        subject="Math",
    )
    resources.add_resource("ali", "Study", "Algebra", rating="5")
    resources.add_resource("ali", "Gym", "Squats")


def seen(viewer: str = "sara", owner: str = "ali") -> dict[str, list[str]]:
    """What `viewer` sees of `owner`: path name -> titles."""
    found = sharing.shared_with_me(viewer, owner)
    return {path: [item.title for item in items] for path, items in found}


def id_of(title: str, owner: str = "ali") -> str:
    """The id of the owner's resource with this title."""
    found = resources.list_resources(owner, include_archived=True)
    return next(item.resource_id for item in found if item.title == title)


def shares_count() -> int:
    with db.get_engine().connect() as conn:
        return conn.execute(select(func.count()).select_from(db.shared_lists)).scalar()


# ---------------- sharing ----------------


def test_nothing_is_shared_by_being_friends() -> None:
    assert seen() == {}
    assert [path.shared for path in sharing.my_paths("ali", "sara")] == [False, False]


def test_a_friend_sees_the_shared_path_only_best_rated_first() -> None:
    assert sharing.share_path("ali", " study ", "sara") == "Study"
    assert seen() == {"Study": ["Algebra", "Calculus"]}
    assert sharing.my_paths("ali", "sara") == [
        MyPath("Study", resources=2, shared=True),
        MyPath("Gym", resources=1, shared=False),
    ]


def test_a_friend_never_gets_the_note() -> None:
    sharing.share_path("ali", "Study", "sara")
    [(_path, items)] = sharing.shared_with_me("sara", "ali")
    assert items[1] == SharedResource(
        id_of("Calculus"), "Calculus", "https://example.com", 4, "book", "Math"
    )
    assert "private" not in repr(items)
    # A new field here is a decision about privacy: change this list only on purpose.
    names = [f.name for f in fields(SharedResource)]
    assert names == ["resource_id", "title", "url", "rating", "kind", "subject"]


def test_sharing_goes_one_way() -> None:
    sharing.share_path("ali", "Study", "sara")
    assert seen(viewer="ali", owner="sara") == {}


def test_sharing_twice_keeps_one_share() -> None:
    sharing.share_path("ali", "Study", "sara")
    sharing.share_path("ali", "Study", "sara")
    assert shares_count() == 1


def test_an_empty_path_is_shared_and_fills_up_later() -> None:
    categories.add_template("ali", "Courses")
    sharing.share_path("ali", "Courses", "sara")
    assert seen() == {"Courses": []}
    resources.add_resource("ali", "Courses", "CS50P")
    assert seen() == {"Courses": ["CS50P"]}


# ---------------- what must not work ----------------


@pytest.mark.parametrize("other", ["omar", "nobody", "../sara", ""])
def test_nothing_works_with_someone_who_is_not_a_friend(other: str) -> None:
    """A stranger and an unknown name get the same answer."""
    for action in (
        lambda: sharing.share_path("ali", "Study", other),
        lambda: sharing.stop_sharing("ali", "Study", other),
        lambda: sharing.my_paths("ali", other),
        lambda: sharing.shared_with_me("ali", other),
    ):
        with pytest.raises(SharingError, match=friends.NOT_FRIENDS_ERROR):
            action()
    assert shares_count() == 0


def test_a_waiting_request_is_not_enough() -> None:
    friends.send_request("omar", "ali")
    with pytest.raises(SharingError):
        sharing.share_path("ali", "Study", "omar")
    with pytest.raises(SharingError):
        sharing.shared_with_me("omar", "ali")


def test_another_friend_of_mine_sees_nothing_of_her_share() -> None:
    friends.send_request("omar", "ali")
    friends.accept_request("ali", "omar")
    sharing.share_path("ali", "Study", "sara")
    assert seen(viewer="omar") == {}
    assert not any(path.shared for path in sharing.my_paths("ali", "omar"))


def test_i_cannot_share_a_path_that_is_not_mine() -> None:
    with pytest.raises(CategoryError):
        sharing.share_path("sara", "Study", "ali")  # Study is ali's
    assert shares_count() == 0


def test_a_friend_cannot_stop_or_change_my_share() -> None:
    sharing.share_path("ali", "Study", "sara")
    categories.add_template("sara", "Study")  # the same name, but hers
    sharing.stop_sharing("sara", "Study", "ali")
    assert "Study" in seen()


# ---------------- stopping ----------------


def test_stopping_hides_it_at_once() -> None:
    sharing.share_path("ali", "Study", "sara")
    sharing.share_path("ali", "Gym", "sara")
    sharing.stop_sharing("ali", "Study", "sara")
    assert seen() == {"Gym": ["Squats"]}


def test_stopping_what_is_not_shared_is_fine() -> None:
    assert sharing.stop_sharing("ali", "Study", "sara") == "Study"


def test_ending_the_friendship_ends_the_shares_for_good() -> None:
    sharing.share_path("ali", "Study", "sara")
    friends.remove_friend("sara", "ali")
    with pytest.raises(SharingError):
        seen()
    # Friends again: nothing comes back by itself.
    friends.send_request("ali", "sara")
    friends.accept_request("sara", "ali")
    assert seen() == {}


def test_a_share_left_without_a_friendship_shows_nothing() -> None:
    """Checked when looking, not only when sharing: even a leftover row opens nothing."""
    sharing.share_path("ali", "Study", "sara")
    with db.get_engine().begin() as conn:
        conn.execute(delete(db.friendships))
    assert shares_count() == 1
    with pytest.raises(SharingError):
        seen()


def test_a_share_that_is_not_accepted_shows_nothing() -> None:
    sharing.share_path("ali", "Study", "sara")
    with db.get_engine().begin() as conn:
        conn.execute(update(db.shared_lists).values(status="pending"))
    assert seen() == {}


def test_a_share_naming_the_wrong_owner_shows_nothing() -> None:
    """A row saying "sara shares ali's path with ali" (no code writes it) opens nothing."""
    with db.get_engine().begin() as conn:
        ids = dict(conn.execute(select(db.users.c.username, db.users.c.id)).tuples().all())
        path = conn.execute(select(db.categories.c.id)).scalars().first()
        conn.execute(
            insert(db.shared_lists).values(
                owner_id=ids["sara"], category_id=path, shared_with_id=ids["ali"], status="accepted"
            )
        )
    assert seen(viewer="ali", owner="sara") == {}


# ---------------- archive, delete ----------------


def test_an_archived_resource_is_hidden_and_not_counted() -> None:
    sharing.share_path("ali", "Study", "sara")
    [first, _second] = resources.list_resources("ali", "Study")
    resources.archive_resource("ali", first.resource_id)
    assert seen() == {"Study": ["Calculus"]}
    assert sharing.my_paths("ali", "sara")[0].resources == 1


def test_an_archived_path_is_hidden_until_restored() -> None:
    sharing.share_path("ali", "Study", "sara")
    categories.archive_category("ali", "Study")
    assert seen() == {}
    assert [path.name for path in sharing.my_paths("ali", "sara")] == ["Gym"]
    with pytest.raises(CategoryError):
        sharing.share_path("ali", "Study", "sara")
    categories.restore_category("ali", "Study")
    assert "Study" in seen()


def test_deleting_the_path_or_the_account_deletes_the_shares() -> None:
    sharing.share_path("ali", "Study", "sara")
    categories.archive_category("ali", "Study")
    categories.delete_category("ali", "Study")
    assert shares_count() == 0
    sharing.share_path("ali", "Gym", "sara")
    accounts.delete_account("ali", PASSWORD, "ali")
    assert shares_count() == 0


def test_entries_are_never_part_of_a_share() -> None:
    entries.add_entry("ali", "Study", {"duration": "45", "subject": "secret subject"})
    sharing.share_path("ali", "Study", "sara")
    assert "secret" not in repr(sharing.shared_with_me("sara", "ali"))
    assert entries.list_entries("sara") == []


# ---------------- from all my friends, and copying one ----------------


def test_from_friends_mixes_all_friends_best_rated_first() -> None:
    friends.send_request("omar", "sara")
    friends.accept_request("sara", "omar")
    categories.add_template("omar", "Gym")
    resources.add_resource("omar", "Gym", "Bench", rating="5")
    resources.add_resource("omar", "Gym", "Not rated")
    sharing.share_path("omar", "Gym", "sara")
    sharing.share_path("ali", "Study", "sara")
    found = sharing.from_friends("sara")
    assert [(f.owner.username, f.path, f.title) for f in found] == [
        ("ali", "Study", "Algebra"),
        ("omar", "Gym", "Bench"),
        ("ali", "Study", "Calculus"),
        ("omar", "Gym", "Not rated"),
    ]


def test_from_friends_is_empty_without_shares_or_friends() -> None:
    assert sharing.from_friends("sara") == []
    assert sharing.from_friends("omar") == []


def test_one_shared_resource_by_its_id() -> None:
    sharing.share_path("ali", "Study", "sara")
    path, item = sharing.shared_resource("sara", "ali", id_of("Algebra"))
    assert (path, item.title, item.rating) == ("Study", "Algebra", 5)


@pytest.mark.parametrize("title", ["Squats", "Algebra"])
def test_knowing_an_id_is_not_enough(title: str) -> None:
    """Squats is in a path that isn't shared; Algebra's share was stopped."""
    sharing.share_path("ali", "Study", "sara")
    sharing.stop_sharing("ali", "Study", "sara")
    with pytest.raises(SharingError):
        sharing.shared_resource("sara", "ali", id_of(title))


def test_an_archived_resource_or_an_ended_friendship_cannot_be_copied() -> None:
    sharing.share_path("ali", "Study", "sara")
    resources.archive_resource("ali", id_of("Algebra"))
    with pytest.raises(SharingError):
        sharing.shared_resource("sara", "ali", id_of("Algebra"))
    friends.remove_friend("ali", "sara")
    with pytest.raises(SharingError):
        sharing.shared_resource("sara", "ali", id_of("Calculus"))


def test_a_shared_id_changes_nothing_of_the_owners() -> None:
    """The friend now knows the id: every change with it must still be refused."""
    sharing.share_path("ali", "Study", "sara")
    known = id_of("Calculus")
    for change in (
        lambda: resources.rate_resource("sara", known, "1"),
        lambda: resources.archive_resource("sara", known),
        lambda: resources.delete_resource("sara", known),
    ):
        with pytest.raises(resources.ResourceError):
            change()
    assert seen() == {"Study": ["Algebra", "Calculus"]}
