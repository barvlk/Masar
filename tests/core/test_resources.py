"""Tests for core/resources.py: the library, its link rule, ranking and isolation.

conftest.py gives every test its own empty database (in a temporary folder).
"""

import pytest
from sqlalchemy import func, insert, select, update
from sqlalchemy.exc import IntegrityError
from support.users import PASSWORD, make_accounts

from tracker import config
from tracker.auth import accounts
from tracker.core import categories, resources
from tracker.core.categories import CategoryError
from tracker.core.resources import Resource, ResourceError
from tracker.storage import database as db


@pytest.fixture(autouse=True)
def ali_categories() -> None:
    """Every test starts with user 'ali' having the Study and Gym templates."""
    make_accounts("ali", "sara")
    categories.add_template("ali", "Study")
    categories.add_template("ali", "Gym")


def add(title: str = "Calculus intro", **fields: str) -> Resource:
    """Add a Study resource for ali with the given fields."""
    return resources.add_resource("ali", "Study", title, **fields)


def titles(items: list[Resource]) -> list[str]:
    """Return just the titles, so expected orders are easy to read."""
    return [item.title for item in items]


# ---------------- add_resource ----------------


def test_add_with_every_field() -> None:
    saved = add(url="https://example.com/x", rating="5", note="Clear examples")
    assert saved == Resource(
        resource_id=saved.resource_id,
        category="Study",
        title="Calculus intro",
        url="https://example.com/x",
        rating=5,
        note="Clear examples",
    )
    assert resources.list_resources("ali") == [saved]


def test_only_the_title_is_required() -> None:
    saved = add("A book from the library")
    assert (saved.url, saved.rating, saved.note) == ("", None, "")


def test_text_is_trimmed_and_category_takes_the_saved_spelling() -> None:
    saved = resources.add_resource("ali", "  study ", "  Notes  ", note="  good  ")
    assert (saved.category, saved.title, saved.note) == ("Study", "Notes", "good")


def test_each_resource_gets_its_own_id() -> None:
    assert add("A").resource_id != add("B").resource_id


def test_arabic_text_is_kept() -> None:
    saved = add("شرح التفاضل", note="ممتاز")
    assert resources.list_resources("ali")[0].title == "شرح التفاضل"
    assert saved.note == "ممتاز"


@pytest.mark.parametrize("title", ["", "   ", "\t \n"])
def test_an_empty_title_asks_for_one(title: str) -> None:
    with pytest.raises(ResourceError, match=resources.TITLE_EMPTY_ERROR):
        add(title)


def test_a_too_long_title_says_the_limit() -> None:
    with pytest.raises(ResourceError, match=resources.TITLE_TOO_LONG_ERROR):
        add("x" * (config.RESOURCE_TITLE_MAX_LENGTH + 1))


def test_title_at_the_max_length_is_fine() -> None:
    assert add("x" * config.RESOURCE_TITLE_MAX_LENGTH).title.startswith("x")


def test_long_note_is_refused() -> None:
    with pytest.raises(ResourceError, match=resources.NOTE_TOO_LONG_ERROR):
        add(note="x" * (config.TEXT_MAX_LENGTH + 1))


@pytest.mark.parametrize("rating", ["0", "6", "4.5", "great", "-1"])
def test_bad_ratings_are_refused(rating: str) -> None:
    with pytest.raises(ResourceError, match="rating"):
        add(rating=rating)


def test_rating_accepts_arabic_digits() -> None:
    assert add(rating="٤").rating == 4


def test_unknown_category_is_refused() -> None:
    with pytest.raises(CategoryError):
        resources.add_resource("ali", "Cooking", "Recipes")


def test_archived_category_is_refused() -> None:
    categories.archive_category("ali", "Gym")
    with pytest.raises(CategoryError):
        resources.add_resource("ali", "Gym", "Leg day video")


def test_nothing_is_saved_when_input_is_bad() -> None:
    with pytest.raises(ResourceError):
        add(url="javascript:alert(1)")
    assert resources.list_resources("ali") == []


# ---------------- validate_url: the security rule ----------------


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com",
        "http://example.com/page?id=7#part",
        "HTTPS://Example.com",  # the scheme is case-insensitive
        "https://www.youtube.com/watch?v=abc",
        "https://example.com:8080/x",
        "https://مثال.السعودية/درس",  # Arabic domains and paths are real links
    ],
)
def test_http_and_https_links_are_accepted(url: str) -> None:
    assert resources.validate_url(url) == url


def test_outer_spaces_are_removed_and_empty_means_no_link() -> None:
    assert resources.validate_url("  https://example.com  ") == "https://example.com"
    assert resources.validate_url("") == ""
    assert resources.validate_url("   ") == ""


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",  # runs code when clicked (XSS)
        "JavaScript:alert(1)",  # upper case must not slip through
        "  javascript:alert(1)",  # outer spaces must not hide it
        "data:text/html,<script>alert(1)</script>",  # a whole page inside the link
        "vbscript:msgbox(1)",
        "file:///C:/Windows/system.ini",  # files on the user's own computer
        "ftp://example.com/file",
        "example.com",  # no scheme at all
        "//example.com",
        "mailto:someone@example.com",
    ],
)
def test_other_schemes_are_refused(url: str) -> None:
    with pytest.raises(ResourceError, match=resources.URL_SCHEME_ERROR):
        resources.validate_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "java\tscript:alert(1)",  # browsers drop the tab and run "javascript:"
        "java\nscript:alert(1)",
        "https://exa mple.com",  # a space inside
        "https://example.com/\x00",  # an invisible control character
        "https://",  # no host
        "https:example.com",  # no // so no host
        "http://[abc",  # broken: urlsplit itself fails
    ],
)
def test_broken_or_hidden_tricks_are_refused(url: str) -> None:
    with pytest.raises(ResourceError, match=resources.URL_INVALID_ERROR):
        resources.validate_url(url)


def test_too_long_link_is_refused() -> None:
    url = "https://example.com/" + "a" * config.URL_MAX_LENGTH
    with pytest.raises(ResourceError, match=resources.URL_TOO_LONG_ERROR):
        resources.validate_url(url)


# ---------------- list_resources ----------------


def test_empty_library() -> None:
    assert resources.list_resources("ali") == []


def test_list_is_ranked_best_first_unrated_last() -> None:
    add("Okay", rating="3")
    add("Untried")
    add("Best", rating="5")
    assert titles(resources.list_resources("ali")) == ["Best", "Okay", "Untried"]


def test_list_one_category_ignoring_case() -> None:
    add("Study notes")
    resources.add_resource("ali", "Gym", "Squat guide")
    assert titles(resources.list_resources("ali", " gym ")) == ["Squat guide"]


def test_archived_category_resources_are_hidden_but_kept() -> None:
    add("Study notes")
    resources.add_resource("ali", "Gym", "Squat guide")
    categories.archive_category("ali", "Gym")

    assert titles(resources.list_resources("ali")) == ["Study notes"]
    assert titles(resources.list_resources("ali", include_archived=True)) == [
        "Squat guide",
        "Study notes",
    ]

    categories.restore_category("ali", "Gym")
    assert len(resources.list_resources("ali")) == 2  # back after restoring


# ---------------- rate_resource ----------------


def test_rate_after_trying() -> None:
    saved = add("Untried")
    rated = resources.rate_resource("ali", saved.resource_id, "4")
    assert rated.rating == 4
    assert resources.list_resources("ali")[0].rating == 4


def test_empty_rating_removes_it() -> None:
    saved = add(rating="2")
    assert resources.rate_resource("ali", saved.resource_id, "").rating is None


def test_rating_changes_only_that_resource() -> None:
    first, second = add("A", rating="1"), add("B", rating="1")
    resources.rate_resource("ali", first.resource_id, "5")
    assert {r.title: r.rating for r in resources.list_resources("ali")} == {"A": 5, "B": 1}
    assert second.rating == 1


def test_bad_new_rating_changes_nothing() -> None:
    saved = add(rating="3")
    with pytest.raises(ResourceError):
        resources.rate_resource("ali", saved.resource_id, "9")
    assert resources.list_resources("ali")[0].rating == 3


def test_rate_unknown_resource() -> None:
    with pytest.raises(ResourceError, match=resources.RESOURCE_NOT_FOUND_ERROR):
        resources.rate_resource("ali", "no-such-id", "3")


# ---------------- delete_resource ----------------


def test_delete_removes_only_that_resource() -> None:
    keep, remove = add("Keep"), add("Remove")
    resources.archive_resource("ali", remove.resource_id)  # archive first, then delete
    resources.delete_resource("ali", remove.resource_id)
    assert resources.list_resources("ali", include_archived=True) == [keep]


def test_an_active_resource_cannot_be_deleted() -> None:
    """Deleting is the second step: one tap can never lose a resource."""
    saved = add("Keep me")
    with pytest.raises(ResourceError, match=resources.DELETE_ACTIVE_ERROR):
        resources.delete_resource("ali", saved.resource_id)
    assert resources.list_resources("ali") == [saved]


def test_delete_unknown_resource() -> None:
    with pytest.raises(ResourceError, match=resources.RESOURCE_NOT_FOUND_ERROR):
        resources.delete_resource("ali", "no-such-id")


# ---------------- storage and isolation ----------------


def saved_rows() -> list[tuple]:
    """Every saved (title, url, rating, note), read straight from the database."""
    with db.get_engine().connect() as conn:
        resources_table = db.resources.c
        query = select(
            resources_table.title, resources_table.url, resources_table.rating, resources_table.note
        )
        return [tuple(row) for row in conn.execute(query)]


def resource_count() -> int:
    with db.get_engine().connect() as conn:
        return conn.execute(select(func.count()).select_from(db.resources)).scalar_one()


def test_saved_in_the_database() -> None:
    add("Notes", url="https://example.com", rating="4", note="Good")
    assert saved_rows() == [("Notes", "https://example.com", 4, "Good")]


def test_no_link_no_note_no_rating_are_saved_as_nothing_and_come_back_empty() -> None:
    """NULL means "nothing" in the database; the program still gets "" and None."""
    saved = add("Untried")
    assert saved_rows() == [("Untried", None, None, None)]
    [loaded] = resources.list_resources("ali")
    assert (loaded.url, loaded.rating, loaded.note) == ("", None, "")
    assert loaded == saved


def test_the_database_refuses_a_rating_out_of_range() -> None:
    """The 1-5 rule also lives in the database: even code that skips the check fails."""
    saved = add("Notes")
    with pytest.raises(IntegrityError), db.get_engine().begin() as conn:
        conn.execute(
            update(db.resources).where(db.resources.c.id == saved.resource_id).values(rating=6)
        )


def test_a_resource_must_belong_to_a_path() -> None:
    with pytest.raises(IntegrityError), db.get_engine().begin() as conn:
        user = conn.execute(select(db.users.c.id).where(db.users.c.username == "ali")).scalar()
        conn.execute(
            insert(db.resources).values(id="x" * 32, user_id=user, category_id=999, title="T")
        )


def test_rating_returns_the_updated_resource() -> None:
    saved = add("Notes", url="https://example.com")
    rated = resources.rate_resource("ali", saved.resource_id, "3")
    assert rated == Resource(saved.resource_id, "Study", "Notes", "https://example.com", 3, "")


def test_export_rows_keep_the_old_csv_columns() -> None:
    """Archived paths too, every value as text, "" for nothing."""
    first = add("Notes", rating="5")
    categories.archive_category("ali", "Study")
    assert resources.export_rows("ali") == [
        {
            "resource_id": first.resource_id,
            "category": "Study",
            "title": "Notes",
            "url": "",
            "rating": "5",
            "note": "",
            "kind": "",
            "subject": "",
            "archived": "no",
        }
    ]


def test_one_user_cannot_see_or_touch_anothers_library() -> None:
    saved = add("Ali's notes")
    categories.add_template("sara", "Study")

    assert resources.list_resources("sara") == []
    with pytest.raises(ResourceError):
        resources.delete_resource("sara", saved.resource_id)
    with pytest.raises(ResourceError):
        resources.rate_resource("sara", saved.resource_id, "1")
    with pytest.raises(ResourceError):
        resources.archive_resource("sara", saved.resource_id)
    assert resources.list_resources("ali") == [saved]


@pytest.mark.parametrize("username", ["../ali", "ali/../sara", ".."])
def test_path_tricks_in_the_username_are_refused(username: str) -> None:
    with pytest.raises(ValueError):
        resources.list_resources(username)


def test_deleting_the_account_deletes_the_library() -> None:
    """One delete of the account, and the database removes its resources (CASCADE)."""
    add("Notes")
    categories.add_template("sara", "Study")
    resources.add_resource("sara", "Study", "Sara's notes")
    accounts.delete_account("ali", PASSWORD, "ali")
    assert resource_count() == 1  # only sara's is left
    assert titles(resources.list_resources("sara")) == ["Sara's notes"]


# ---------------- the path filter uses the same name key as paths ----------------


def test_a_custom_arabic_path_finds_its_resources() -> None:
    """The bug: since migration 0006 the key of "مذاكرة" is "مذاكره", but the filter
    still compared strip + casefold, so the list came back empty."""
    categories.add_custom_category(
        "ali", "مذاكرة عربي", [categories.Field("pages", "number", "pages")]
    )
    resources.add_resource("ali", "مذاكرة عربي", "النحو الواضح")
    assert titles(resources.list_resources("ali", "مذاكرة عربي")) == ["النحو الواضح"]
    # Written the other way (ه), it is still the same path.
    assert titles(resources.list_resources("ali", "مذاكره عربي")) == ["النحو الواضح"]


# ---------------- update_resource ----------------


def edit(resource: Resource, **changes: str) -> Resource:
    """Send the edit form for `resource`: every field, with `changes` applied."""
    fields = {
        "category_name": resource.category,
        "title": resource.title,
        "url": resource.url,
        "rating": "" if resource.rating is None else str(resource.rating),
        "note": resource.note,
        **changes,
    }
    return resources.update_resource("ali", resource.resource_id, **fields)


def test_edit_changes_every_detail() -> None:
    old = add("Calculs", url="https://a.example", rating="3", note="old")
    new = edit(old, title="Calculus", url="https://b.example", rating="5", note="great")
    assert (new.title, new.url, new.rating, new.note) == (
        "Calculus",
        "https://b.example",
        5,
        "great",
    )
    assert resources.list_resources("ali") == [new]  # saved, not only returned


def test_emptying_the_link_and_note_removes_them() -> None:
    old = add(url="https://a.example", note="old")
    new = edit(old, url="", note="", rating="")
    assert (new.url, new.note, new.rating) == ("", "", None)


def test_a_resource_can_move_to_another_path() -> None:
    old = add()
    moved = edit(old, category_name="Gym")
    assert moved.category == "Gym"
    assert resources.list_resources("ali", "Study") == []


@pytest.mark.parametrize(
    "bad",
    [
        {"title": ""},
        {"title": "x" * (config.RESOURCE_TITLE_MAX_LENGTH + 1)},
        {"url": "javascript:alert(1)"},
        {"url": "java\tscript:alert(1)"},
        {"rating": "6"},
        {"rating": "0"},
        {"note": "x" * (config.TEXT_MAX_LENGTH + 1)},
    ],
)
def test_bad_edits_are_refused_and_change_nothing(bad: dict[str, str]) -> None:
    old = add(url="https://a.example", rating="3")
    with pytest.raises(ResourceError):
        edit(old, **bad)
    assert resources.list_resources("ali") == [old]


def test_moving_to_an_archived_or_unknown_path_is_refused() -> None:
    old = add()
    categories.archive_category("ali", "Gym")
    for path in ("Gym", "Nope"):
        with pytest.raises(CategoryError):
            edit(old, category_name=path)
    assert resources.list_resources("ali") == [old]


def test_i_cannot_edit_someone_elses_resource() -> None:
    """sara knows (or guesses) the id of ali's resource: nothing changes."""
    mine = add()
    categories.add_template("sara", "Study")
    with pytest.raises(ResourceError):
        resources.update_resource("sara", mine.resource_id, "Study", "hacked")
    assert resources.list_resources("ali") == [mine]


def test_i_cannot_move_my_resource_into_someone_elses_path() -> None:
    """Only MY paths are looked up: sara's Water is "not found" for ali."""
    categories.add_template("sara", "Water")
    old = add()
    with pytest.raises(CategoryError):
        edit(old, category_name="Water")
