"""Tests for ui/web/formatting.py: one look for every number and value on the site."""

import pytest

from tracker.core.templates import Field
from tracker.ui.web.formatting import (
    count_phrase,
    format_amount,
    format_goal_pair,
    format_number,
    format_total,
    format_value,
)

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


def test_a_unit_the_user_typed_is_shown_safely() -> None:
    """We can't know the plural of a unit the user typed ("2 حبة"?), so the field is named."""
    pills = Field("field_1", "number", "حبة", "عدد الحبوب")
    assert format_value(2.0, pills, "ar") == "عدد الحبوب: 2"
    assert format_amount(2.0, pills, "ar") == "2"  # where the name is already on screen


def test_yes_no_in_each_language() -> None:
    goal = Field("goal_met", "yes/no")
    assert (format_value(True, goal, "ar"), format_value(False, goal, "ar")) == ("نعم", "لا")
    assert (format_value(True, goal, "en"), format_value(False, goal, "en")) == ("Yes", "No")


def test_users_own_text_is_never_changed() -> None:
    assert format_value("CS50", Field("subject", "text"), "ar") == "CS50"


# ---------------- count_phrase: the number and the counted noun ----------------


@pytest.mark.parametrize(
    ("count", "unit", "expected"),
    [
        # days (masculine)
        (1, "day", "يوم واحد"),
        (2, "day", "يومين"),
        (3, "day", "3 أيام"),
        (10, "day", "10 أيام"),
        (11, "day", "11 يوم"),
        (30, "day", "30 يوم"),
        # minutes (feminine: "واحدة")
        (1, "minutes", "دقيقة واحدة"),
        (2, "minutes", "دقيقتين"),
        (5, "minutes", "5 دقائق"),
        (45, "minutes", "45 دقيقة"),
        # others
        (2, "cups", "كوبين"),
        (3, "cups", "3 أكواب"),
        (1, "time", "مرة واحدة"),
        (2, "time", "مرتين"),
        (4, "time", "4 مرات"),
        (7, "hours", "7 ساعات"),
        (2, "pages", "صفحتين"),
        (1, "steps", "خطوة واحدة"),
        (1000, "steps", "1,000 خطوة"),
        # zero and fractions use the singular
        (0, "minutes", "0 دقيقة"),
        (7.5, "hours", "7.5 ساعة"),
        (2.5, "cups", "2.5 كوب"),
    ],
)
def test_arabic_count_phrases(count: float, unit: str, expected: str) -> None:
    assert count_phrase(count, unit, "ar") == expected


@pytest.mark.parametrize(
    ("count", "unit", "expected"),
    [(1, "day", "1 day"), (2, "day", "2 days"), (45, "minutes", "45 min"), (1, "cups", "1 cup")],
)
def test_english_count_phrases(count: float, unit: str, expected: str) -> None:
    assert count_phrase(count, unit, "en") == expected


def test_unknown_unit_has_no_phrase() -> None:
    assert count_phrase(2, "حبة", "ar") is None


def test_known_units_in_values() -> None:
    cups = Field("cups", "number", "cups")
    assert format_value(2.0, cups, "ar") == "كوبين"
    assert format_value(1.0, MINUTES, "ar") == "دقيقة واحدة"


# ---------------- format_total (improvement 4: the week's line) ----------------


@pytest.mark.parametrize(
    ("minutes", "expected"),
    [(45, "45 دقيقة"), (60, "ساعة واحدة"), (120, "ساعتين"), (240, "4 ساعات"), (150, "2.5 ساعة")],
)
def test_minutes_become_hours_from_an_hour(minutes: float, expected: str) -> None:
    assert format_total(minutes, MINUTES, "ar") == expected


def test_other_units_are_counted_as_usual() -> None:
    assert format_total(3, Field("cups", "number", "cups"), "ar") == "3 أكواب"
    assert format_total(240, MINUTES, "en") == "4 h"


# ---------------- goal progress in one unit (item 5) ----------------


@pytest.mark.parametrize(
    ("done", "goal", "expected"),
    [
        (0, 120, ("0", "ساعتين")),
        (45, 120, ("45 دقيقة", "ساعتين")),
        (90, 120, ("1.5 ساعة", "ساعتين")),
        (20, 45, ("20", "45 دقيقة")),  # under an hour: minutes, as before
    ],
)
def test_goal_pair_speaks_hours_for_long_goals(done: float, goal: float, expected) -> None:  # noqa: ANN001
    minutes = Field("duration", "number", "minutes")
    assert format_goal_pair(done, goal, minutes, "ar") == expected
