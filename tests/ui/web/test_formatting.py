"""Tests for ui/web/formatting.py: one look for every number and value on the site."""

import pytest

from tracker.core.templates import Field
from tracker.ui.web.formatting import format_number, format_value

MINUTES = Field("duration", "number", "minutes")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (45.0, "45"),  # no ".0"
        (45, "45"),
        (7.5, "7.5"),
        (7.25, "7.25"),
        (7.333333, "7.33"),  # at most two decimals
        (7.999, "8"),  # rounding can make it whole
        (0, "0"),
        (1234, "1,234"),  # thousands separator
        (1_000_000, "1,000,000"),
        (1234.5, "1,234.5"),
    ],
)
def test_numbers(value: float, expected: str) -> None:
    assert format_number(value) == expected


def test_numbers_use_western_digits_in_both_languages() -> None:
    """The digits setting was replaced by a language setting: always 0-9."""
    assert format_value(45.0, MINUTES, "ar") == "45 دقيقة"
    assert format_value(45.0, MINUTES, "en") == "45 min"


def test_number_without_a_unit() -> None:
    assert format_value(3.0, Field("pages_read", "number"), "en") == "3"


def test_users_own_unit_is_kept() -> None:
    assert format_value(2.0, Field("x", "number", "حبة"), "en") == "2 حبة"


def test_yes_no_in_each_language() -> None:
    goal = Field("goal_met", "yes/no")
    assert (format_value(True, goal, "ar"), format_value(False, goal, "ar")) == ("نعم", "لا")
    assert (format_value(True, goal, "en"), format_value(False, goal, "en")) == ("Yes", "No")


def test_users_own_text_is_never_changed() -> None:
    assert format_value("CS50", Field("subject", "text"), "ar") == "CS50"
