"""Tests for ui/web/week_view.py: this week's days, from real dates."""

from datetime import date, timedelta

import pytest

from tracker.ui.web.week_view import WEEKDAY_NAMES, build_week, week_start

THURSDAY = date(2026, 12, 17)
SUNDAY = date(2026, 12, 13)


def states(logged: list[date], today: date = THURSDAY) -> list[str]:
    return [day["state"] for day in build_week(logged, today, "ar")["week_days"]]


@pytest.mark.parametrize("day", [SUNDAY + timedelta(days=n) for n in range(7)])
def test_the_week_starts_on_sunday(day: date) -> None:
    assert week_start(day) == SUNDAY


def test_states_done_missed_future() -> None:
    logged = [SUNDAY, SUNDAY + timedelta(days=1), THURSDAY]
    assert states(logged) == ["done", "done", "missed", "missed", "done", "future", "future"]


def test_nothing_logged_yet() -> None:
    assert states([]) == ["missed"] * 5 + ["future"] * 2  # Sun..Thu passed, Fri+Sat to come


def test_last_week_and_next_week_do_not_count() -> None:
    assert states([SUNDAY - timedelta(days=1), SUNDAY + timedelta(days=7)]).count("done") == 0


def test_today_is_marked_and_named() -> None:
    days = build_week([], THURSDAY, "ar")["week_days"]
    assert [day["name"] for day in days if day["is_today"]] == ["خميس"]
    assert days[0]["name"] == "أحد"


def test_english_names() -> None:
    days = build_week([], THURSDAY, "en")["week_days"]
    assert [day["name"] for day in days] == ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]


def test_line_lights_up_only_between_two_logged_days() -> None:
    logged = [SUNDAY, SUNDAY + timedelta(days=1), SUNDAY + timedelta(days=3), THURSDAY]
    segments = build_week(logged, THURSDAY, "ar")["week_segments"]
    assert [segment["done"] for segment in segments] == [True, False, False, True, False, False]


def test_count_of_logged_days() -> None:
    assert build_week([SUNDAY, SUNDAY, THURSDAY], THURSDAY, "ar")["week_logged_days"] == 2


def test_the_week_starts_where_the_reader_starts() -> None:
    """Sunday on the right in Arabic, on the left in English."""
    arabic = [day["x"] for day in build_week([], THURSDAY, "ar")["week_days"]]
    english = [day["x"] for day in build_week([], THURSDAY, "en")["week_days"]]
    assert arabic == sorted(arabic, reverse=True)
    assert english == sorted(english)


def test_monday_is_written_with_a_plain_alif() -> None:
    """ "اثنين" (همزة وصل), not "إثنين"."""
    assert WEEKDAY_NAMES["ar"][0] == "اثنين"
    assert not any(name.startswith("إ") for name in WEEKDAY_NAMES["ar"])


@pytest.mark.parametrize(
    ("logged", "spoken"),
    [(0, "0 يوم"), (1, "يوم واحد"), (2, "يومين"), (3, "3 أيام"), (7, "7 أيام")],
)
def test_the_week_count_is_said_in_proper_arabic(logged: int, spoken: str) -> None:
    """The old label said "2 أيام"; the count now goes through count_phrase like the rest."""
    first = week_start(date(2026, 12, 18))
    days = [first + timedelta(days=offset) for offset in range(logged)]
    week = build_week(days, first + timedelta(days=6), "ar")
    assert week["week_aria"] == f"سجّلت {spoken} من 7 هذا الأسبوع"
