"""Tests for ui/library_menu.py: browse, add (with re-asking), rate and delete, end to end."""

from pathlib import Path

from support.cli_session import LOGIN, LOGOUT_QUIT, MENU_LIBRARY, PASSWORD, run_session

from tracker.auth import accounts
from tracker.core import categories, resources
from tracker.core.resources import Resource
from tracker.ui import library_menu, texts

BROWSE, ADD, RATE, DELETE = "1", "2", "3", "4"
BACK = "0"


def library(*steps: str) -> list[str]:
    """Log in, open Library, do `steps`, go back, log out and quit."""
    return [*LOGIN, MENU_LIBRARY, *steps, BACK, *LOGOUT_QUIT]


def saved(**fields: str) -> Resource:
    """Add a Study resource for ali directly (not through the menu)."""
    return resources.add_resource("ali", "Study", **fields)


# ---------------- add ----------------


def test_add_with_every_detail(ali: str) -> None:
    run_session(library(ADD, "1", "Calculus intro", "https://example.com/x", "5", "Clear"))
    [resource] = resources.list_resources("ali")
    assert (resource.category, resource.title, resource.url) == (
        "Study",
        "Calculus intro",
        "https://example.com/x",
    )
    assert (resource.rating, resource.note) == (5, "Clear")


def test_only_the_title_is_needed(ali: str) -> None:
    run_session(library(ADD, "1", "A book", "", "", ""))
    [resource] = resources.list_resources("ali")
    assert (resource.url, resource.rating, resource.note) == ("", None, "")


def test_wrong_answers_are_asked_again_without_losing_the_rest(ali: str) -> None:
    console = run_session(
        library(
            ADD,
            "1",
            "   ",  # empty title
            "Video",
            "javascript:alert(1)",  # dangerous link
            "java\tscript:alert(1)",  # hidden trick
            "https://example.com/v",
            "9",  # bad rating
            "4",
            "Good",
        )
    )
    assert resources.TITLE_ERROR in console.screen
    assert resources.URL_SCHEME_ERROR in console.screen
    assert resources.URL_INVALID_ERROR in console.screen
    assert "rating:" in console.screen
    [resource] = resources.list_resources("ali")
    assert (resource.title, resource.url, resource.rating) == ("Video", "https://example.com/v", 4)


def test_dangerous_link_is_never_saved(ali: str) -> None:
    run_session(library(ADD, "1", "Trap", "javascript:alert(1)", "https://safe.example", "", ""))
    assert all("javascript" not in r.url for r in resources.list_resources("ali"))


def test_add_needs_a_category(tmp_path: Path) -> None:
    accounts.create_account("ali", PASSWORD)
    console = run_session(library(ADD))
    assert texts.NO_CATEGORIES in console.screen


# ---------------- browse ----------------


def test_browse_all_best_rated_first_with_link_and_note(ali: str) -> None:
    saved(title="Okay one", rating="3")
    saved(title="Best one", url="https://example.com", rating="5", note="Clear examples")
    saved(title="Untried")
    console = run_session(library(BROWSE, "1"))  # All categories
    start = console.shown.index("1. [5/5] Best one (Study)")
    assert console.shown[start : start + 6] == [
        "1. [5/5] Best one (Study)",
        "     https://example.com",
        "     Clear examples",
        "2. [3/5] Okay one (Study)",
        "3. [not rated] Untried (Study)",
        texts.LIBRARY_TITLE,  # then back to the library menu
    ]


def test_browse_one_category(ali: str) -> None:
    categories.add_template("ali", "Gym")
    saved(title="Notes")
    resources.add_resource("ali", "Gym", "Squat guide")
    console = run_session(library(BROWSE, "3"))  # All, Study, Gym -> Gym
    assert "1. [not rated] Squat guide (Gym)" in console.screen
    assert "Notes" not in console.screen


def test_browse_hides_archived_categories(ali: str) -> None:
    categories.add_template("ali", "Gym")
    resources.add_resource("ali", "Gym", "Squat guide")
    categories.archive_category("ali", "Gym")
    console = run_session(library(BROWSE, "1"))
    assert texts.NO_RESOURCES in console.screen


def test_browse_empty_library(ali: str) -> None:
    console = run_session(library(BROWSE, "1"))
    assert texts.NO_RESOURCES in console.screen


# ---------------- rate ----------------


def test_rate_after_trying(ali: str) -> None:
    saved(title="Untried")
    console = run_session(library(RATE, "1", "six", "4"))
    assert "rating:" in console.screen  # "six" was asked again
    assert resources.list_resources("ali")[0].rating == 4


def test_empty_rating_removes_it(ali: str) -> None:
    saved(title="Rated", rating="2")
    run_session(library(RATE, "1", ""))
    assert resources.list_resources("ali")[0].rating is None


def test_rate_with_nothing_to_rate(ali: str) -> None:
    console = run_session(library(RATE))
    assert texts.NO_RESOURCES in console.screen


# ---------------- delete ----------------


def test_delete_after_yes(ali: str) -> None:
    saved(title="Old link")
    console = run_session(library(DELETE, "1", "y"))
    assert texts.CONFIRM_DELETE_RESOURCE.format(title="Old link") + texts.YES_NO in console.prompts
    assert resources.list_resources("ali") == []


def test_anything_but_yes_keeps_it(ali: str) -> None:
    saved(title="Keep me")
    console = run_session(library(DELETE, "1", "n"))
    assert texts.CANCELLED in console.screen
    assert [r.title for r in resources.list_resources("ali")] == ["Keep me"]


# ---------------- describe_resource ----------------


def test_describe_resource_skips_empty_link_and_note() -> None:
    resource = Resource("id", "Study", "Notes", url="", rating=None, note="")
    assert library_menu.describe_resource(resource, 7) == ["7. [not rated] Notes (Study)"]
