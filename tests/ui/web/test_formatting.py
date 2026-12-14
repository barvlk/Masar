"""Tests for ui/web/formatting.py: one look for every number on the site."""

import pytest

from tracker.core.templates import Field
from tracker.ui.web import labels
from tracker.ui.web.formatting import (
    ARABIC,
    LATIN,
    clean_digits,
    format_number,
    format_value,
)

MINUTES = Field("duration", "number", "minutes")

# ---------------- format_number ----------------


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
def test_latin_by_default(value: float, expected: str) -> None:
    assert format_number(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (45, "٤٥"),
        (7.5, "٧٫٥"),  # Arabic decimal separator
        (1234.5, "١٬٢٣٤٫٥"),  # Arabic thousands separator
        (0, "٠"),
    ],
)
def test_arabic_digits_when_chosen(value: float, expected: str) -> None:
    assert format_number(value, ARABIC) == expected


def test_unknown_style_falls_back_to_latin() -> None:
    assert format_number(45, "roman") == "45"


# ---------------- clean_digits ----------------


@pytest.mark.parametrize("choice", [LATIN, ARABIC])
def test_known_styles_are_kept(choice: str) -> None:
    assert clean_digits(choice) == choice


@pytest.mark.parametrize("bad", [None, "", "ARABIC", "<script>", "latin "])
def test_anything_else_is_latin(bad: str | None) -> None:
    """The cookie comes from the browser: never trust it, never echo it."""
    assert clean_digits(bad) == LATIN


# ---------------- format_value ----------------


def test_number_with_its_unit() -> None:
    assert format_value(45.0, MINUTES) == "45 دقيقة"
    assert format_value(45.0, MINUTES, ARABIC) == "٤٥ دقيقة"


def test_number_without_a_unit() -> None:
    assert format_value(3.0, Field("pages", "number")) == "3"


def test_scale_follows_the_digit_style() -> None:
    assert format_value(4, Field("focus", "scale"), ARABIC) == "٤"


def test_yes_no_in_arabic_words() -> None:
    goal = Field("goal_met", "yes/no")
    assert format_value(True, goal) == labels.YES
    assert format_value(False, goal) == labels.NO


def test_users_own_text_is_never_changed() -> None:
    """Typed "CS50" stays "CS50", even with Arabic digits on."""
    assert format_value("CS50", Field("subject", "text"), ARABIC) == "CS50"
