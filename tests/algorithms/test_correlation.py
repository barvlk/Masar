"""Tests for algorithms/correlation.py: r, minimum days, strength and clarity."""

from datetime import date, timedelta

import pandas as pd
import pytest

from tracker import config
from tracker.algorithms import stats
from tracker.algorithms.correlation import (
    SAME_FIELD_ERROR,
    Correlation,
    correlate,
    min_clear_r,
    strength,
)

START = date(2026, 11, 1)
SLEEP: stats.Column = ("Sleep", "hours")
STUDY: stats.Column = ("Study", "duration")
FOCUS: stats.Column = ("Study", "focus")


def table_of(columns: dict[stats.Column, list[float | None]]) -> pd.DataFrame:
    """Build the daily table: the i-th value of each list is logged on START + i days.

    None means "not logged that day".
    """
    records = [
        (START + timedelta(days=i), category, field, value)
        for (category, field), values in columns.items()
        for i, value in enumerate(values)
        if value is not None
    ]
    return stats.daily_table(stats.to_frame(records))


# ---------------- correlate: the value of r ----------------


def test_straight_line_up_is_plus_one() -> None:
    hours = [float(i) for i in range(14)]
    table = table_of({SLEEP: hours, STUDY: [2 * h + 3 for h in hours]})
    result = correlate(table, SLEEP, STUDY)
    assert result.r == pytest.approx(1.0)
    assert result.strength == "strong"
    assert result.is_clear


def test_straight_line_down_is_minus_one() -> None:
    hours = [float(i) for i in range(14)]
    table = table_of({SLEEP: hours, STUDY: [100 - 5 * h for h in hours]})
    assert correlate(table, SLEEP, STUDY).r == pytest.approx(-1.0)


def test_example_worked_out_by_hand() -> None:
    # x = 1,2,3,4 and y = 2,1,4,3. Both means are 2.5.
    # Distances from the mean: x -1.5,-0.5,0.5,1.5 and y -0.5,-1.5,1.5,0.5.
    # Sum of products = 3, sum of squares = 5 for each, so r = 3 / sqrt(5 * 5) = 0.6.
    # Repeating the same 4 days 4 times keeps r the same and gives 16 days.
    table = table_of({SLEEP: [1, 2, 3, 4] * 4, STUDY: [2, 1, 4, 3] * 4})
    result = correlate(table, SLEEP, STUDY)
    assert result.r == pytest.approx(0.6)
    assert result.days == 16


def test_order_of_the_two_fields_does_not_matter() -> None:
    table = table_of({SLEEP: [1, 2, 3, 4] * 4, STUDY: [2, 1, 4, 3] * 4})
    assert correlate(table, SLEEP, STUDY) == correlate(table, STUDY, SLEEP)


def test_two_fields_of_the_same_category_are_allowed() -> None:
    minutes = [float(30 + i) for i in range(14)]
    table = table_of({STUDY: minutes, FOCUS: [m / 10 for m in minutes]})
    assert correlate(table, STUDY, FOCUS).r == pytest.approx(1.0)


# ---------------- correlate: not enough data ----------------


def test_fewer_days_than_the_minimum_gives_no_r() -> None:
    hours = [float(i) for i in range(config.CORRELATION_MIN_DAYS - 1)]
    result = correlate(table_of({SLEEP: hours, STUDY: hours}), SLEEP, STUDY)
    assert result == Correlation(r=None, days=config.CORRELATION_MIN_DAYS - 1)
    assert not result.enough_days
    assert result.strength is None
    assert not result.is_clear


def test_exactly_the_minimum_is_enough() -> None:
    hours = [float(i) for i in range(config.CORRELATION_MIN_DAYS)]
    result = correlate(table_of({SLEEP: hours, STUDY: hours}), SLEEP, STUDY)
    assert result.enough_days
    assert result.r == pytest.approx(1.0)


def test_only_days_with_both_fields_count() -> None:
    # Sleep logged on 20 days, study on the first 14 only: 14 shared days.
    hours = [float(i % 5) for i in range(20)]
    minutes = [h * 10 for h in hours[:14]] + [None] * 6
    result = correlate(table_of({SLEEP: hours, STUDY: minutes}), SLEEP, STUDY)
    assert result.days == 14
    assert result.r == pytest.approx(1.0)


def test_missing_days_are_skipped_not_counted_as_zero() -> None:
    # Study is missing every 3rd day (8 of 24). If those days counted as 0,
    # they would break the perfect line and r would drop well below 1.
    hours = [float(5 + i % 4) for i in range(24)]
    minutes = [None if i % 3 == 0 else h * 10 for i, h in enumerate(hours)]
    result = correlate(table_of({SLEEP: hours, STUDY: minutes}), SLEEP, STUDY)
    assert result.days == 16
    assert result.r == pytest.approx(1.0)


def test_a_field_that_never_changes_gives_no_r() -> None:
    # Always 8 hours of sleep: nothing to compare, and the math would divide by 0.
    table = table_of({SLEEP: [8.0] * 14, STUDY: [float(i) for i in range(14)]})
    result = correlate(table, SLEEP, STUDY)
    assert result.r is None
    assert result.enough_days  # the days are there, the field just never changed


def test_a_field_with_no_data_gives_zero_days() -> None:
    table = table_of({SLEEP: [float(i) for i in range(14)]})
    assert correlate(table, SLEEP, STUDY) == Correlation(r=None, days=0)


def test_an_empty_table_gives_zero_days() -> None:
    assert correlate(pd.DataFrame(), SLEEP, STUDY) == Correlation(r=None, days=0)


def test_the_same_field_twice_is_refused() -> None:
    table = table_of({SLEEP: [float(i) for i in range(14)]})
    with pytest.raises(ValueError, match=SAME_FIELD_ERROR):
        correlate(table, SLEEP, SLEEP)


def test_minimum_days_follows_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "CORRELATION_MIN_DAYS", 3)
    table = table_of({SLEEP: [1.0, 2.0, 3.0], STUDY: [2.0, 4.0, 6.0]})
    assert correlate(table, SLEEP, STUDY).r == pytest.approx(1.0)


# ---------------- strength ----------------


@pytest.mark.parametrize(
    ("r", "expected"),
    [
        (0.0, "none"),
        (0.09, "none"),
        (0.1, "weak"),
        (-0.29, "weak"),
        (0.3, "moderate"),
        (-0.49, "moderate"),
        (0.5, "strong"),
        (-0.8, "strong"),
        (1.0, "strong"),
    ],
)
def test_strength_uses_the_size_not_the_sign(r: float, expected: str) -> None:
    assert strength(r) == expected


# ---------------- min_clear_r and is_clear ----------------


def test_min_clear_r_known_values() -> None:
    assert min_clear_r(14) == pytest.approx(0.5)
    assert min_clear_r(30) == pytest.approx(0.354, abs=1e-3)


def test_more_days_need_a_smaller_r() -> None:
    assert min_clear_r(10) > min_clear_r(14) > min_clear_r(30) > min_clear_r(100)


def test_the_same_r_becomes_clear_with_more_days() -> None:
    assert not Correlation(r=0.45, days=14).is_clear
    assert Correlation(r=0.45, days=30).is_clear
    assert Correlation(r=-0.45, days=30).is_clear  # a negative link can be clear too
