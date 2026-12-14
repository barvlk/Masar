"""Tests for algorithms/streaks.py: normal cases and edge cases."""

from datetime import date, timedelta

import pytest

from tracker.algorithms.streaks import current_streak, longest_streak

TODAY = date(2026, 12, 14)


def days_ago(*offsets: int) -> list[date]:
    """Build dates counted back from TODAY: days_ago(0, 1) is today and yesterday."""
    return [TODAY - timedelta(days=offset) for offset in offsets]


# ---------------- current_streak ----------------


def test_no_data_means_no_streak() -> None:
    assert current_streak([], TODAY) == 0


def test_only_today_is_one() -> None:
    assert current_streak(days_ago(0), TODAY) == 1


def test_consecutive_days_up_to_today() -> None:
    assert current_streak(days_ago(0, 1, 2, 3), TODAY) == 4


def test_yesterday_keeps_the_streak_alive() -> None:
    # Not logged today yet: the day is not over, so the streak is not broken.
    assert current_streak(days_ago(1, 2, 3), TODAY) == 3


def test_two_days_ago_breaks_the_streak() -> None:
    assert current_streak(days_ago(2, 3, 4), TODAY) == 0


def test_a_gap_stops_the_count() -> None:
    # Today, yesterday, then a missing day, then older days that must not count.
    assert current_streak(days_ago(0, 1, 3, 4, 5), TODAY) == 2


def test_same_day_twice_counts_once() -> None:
    assert current_streak(days_ago(0, 0, 1, 1), TODAY) == 2


def test_order_does_not_matter() -> None:
    assert current_streak(days_ago(2, 0, 1), TODAY) == 3


def test_future_dates_are_ignored() -> None:
    tomorrow = TODAY + timedelta(days=1)
    assert current_streak([tomorrow, *days_ago(0)], TODAY) == 1
    assert current_streak([tomorrow], TODAY) == 0


def test_accepts_any_iterable() -> None:
    # A generator can only be read once; the function must still work.
    assert current_streak((day for day in days_ago(0, 1)), TODAY) == 2


@pytest.mark.parametrize(
    ("dates", "today", "expected"),
    [
        # Across the end of a month.
        ([date(2026, 11, 29), date(2026, 11, 30), date(2026, 12, 1)], date(2026, 12, 1), 3),
        # Across the end of a year.
        ([date(2025, 12, 31), date(2026, 1, 1)], date(2026, 1, 1), 2),
        # Across 29 February in a leap year (2028).
        ([date(2028, 2, 28), date(2028, 2, 29), date(2028, 3, 1)], date(2028, 3, 1), 3),
    ],
)
def test_streak_crosses_month_and_year(dates: list[date], today: date, expected: int) -> None:
    assert current_streak(dates, today) == expected


# ---------------- longest_streak ----------------


def test_longest_with_no_data_is_zero() -> None:
    assert longest_streak([], TODAY) == 0


def test_longest_with_one_day_is_one() -> None:
    assert longest_streak(days_ago(10), TODAY) == 1


def test_longest_all_consecutive() -> None:
    assert longest_streak(days_ago(0, 1, 2, 3, 4), TODAY) == 5


def test_longest_in_the_past_beats_the_current_one() -> None:
    # Example from the explanation: days 1, 2, 3, 5, 6.
    dates = [date(2026, 12, day) for day in (1, 2, 3, 5, 6)]
    assert longest_streak(dates, TODAY) == 3
    assert current_streak(dates, date(2026, 12, 6)) == 2


def test_longest_with_no_two_days_in_a_row() -> None:
    assert longest_streak(days_ago(0, 2, 4, 6), TODAY) == 1


def test_longest_ignores_duplicates_and_order() -> None:
    assert longest_streak(days_ago(3, 1, 2, 2, 1, 9), TODAY) == 3


def test_longest_last_run_is_the_longest() -> None:
    # The best run is at the end: it must still be counted after the loop.
    assert longest_streak(days_ago(10, 4, 3, 2, 1), TODAY) == 4


def test_longest_accepts_any_iterable() -> None:
    assert longest_streak((day for day in days_ago(0, 1, 2)), TODAY) == 3


def test_longest_ignores_future_dates() -> None:
    """The bug: after a time zone change, "tomorrow" made the best streak 4 while the run was 3."""
    tomorrow = TODAY + timedelta(days=1)
    assert longest_streak([*days_ago(0, 1, 2), tomorrow], TODAY) == 3
    assert longest_streak([tomorrow], TODAY) == 0


def test_longest_is_never_shorter_than_current() -> None:
    """Both functions follow the same rule for dates, so their numbers never disagree."""
    dates = [*days_ago(0, 1, 2), TODAY + timedelta(days=1), TODAY + timedelta(days=2)]
    assert longest_streak(dates, TODAY) >= current_streak(dates, TODAY)
    assert longest_streak(dates, TODAY) == current_streak(dates, TODAY) == 3
