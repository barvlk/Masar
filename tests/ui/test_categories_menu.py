"""Tests for ui/categories_menu.py: the template list never offers what core would refuse."""

import pytest
from support.cli_session import FakeConsole
from support.users import make_accounts

from tracker.core import categories
from tracker.core.categories import CategoryError
from tracker.core.templates import Field
from tracker.ui import categories_menu, texts


@pytest.fixture(autouse=True)
def ali_account() -> None:
    """Paths belong to an account, so 'ali' exists in every test."""
    make_accounts("ali")


def template_options(console: FakeConsole) -> list[str]:
    """The numbered template names the menu showed (without the "0) Back" line)."""
    return [
        line.split(") ", 1)[1] for line in console.shown if line[:1].isdigit() and line[0] != "0"
    ]


@pytest.mark.parametrize("taken", ["study", "STUDY", " Study "])
def test_a_taken_name_in_any_case_is_not_offered(taken: str) -> None:
    # core treats "study" and "Study" as the same name, so the menu must too.
    categories.add_custom_category("ali", taken, [Field("x", "number")])
    console = FakeConsole(["0"])
    categories_menu.add_templates(console, "ali")
    assert "Study" not in template_options(console)
    assert "Gym" in template_options(console)


def test_an_archived_name_in_another_case_is_not_offered() -> None:
    categories.add_custom_category("ali", "gym", [Field("x", "number")])
    categories.archive_category("ali", "gym")
    console = FakeConsole(["0"])
    categories_menu.add_templates(console, "ali")
    assert "Gym" not in template_options(console)


def test_a_refused_template_shows_the_message_instead_of_crashing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Safety net: whatever core refuses for any reason is shown, never a crash.
    def refuse(username: str, template_name: str) -> None:
        raise CategoryError("You already have a category named Study.")

    monkeypatch.setattr(categories, "add_template", refuse)
    console = FakeConsole(["1", "0"])  # pick the first template, then Back
    categories_menu.add_templates(console, "ali")
    assert "You already have a category named Study." in console.shown
    assert console.answers == []  # the menu went on and Back was used


def test_picking_a_template_still_adds_it() -> None:
    console = FakeConsole(["1", "0"])
    categories_menu.add_templates(console, "ali")
    assert texts.ADDED.format(name="Study") in console.shown
    assert [c.name for c in categories.list_categories("ali")] == ["Study"]
