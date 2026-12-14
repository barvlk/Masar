"""Tests for algorithms/stats.py: weekly totals, the wide table and % change."""

import math
from datetime import date

import pandas as pd
import pytest

from tracker import config
from tracker.algorithms import stats

# 2026-12-13 is a Sunday, so with WEEK_START = Sunday it starts a new week.
SAT = date(2026, 12, 12)
SUN = date(2026, 12, 13)
MON = date(2026, 12, 14)
LAST_SUN = date(2026, 12, 6)


def frame_of(*records: stats.Record) -> pd.DataFrame:
    """Shortcut: build the long table from records written in the test."""
    return stats.to_frame(records)


def row_of(table: pd.DataFrame, **match: object) -> pd.Series:
    """Return the only row of `table` whose columns equal the given values."""
    mask = pd.Series(True, index=table.index)
    for column, value in match.items():
        mask &= table[column] == value
    rows = table[mask]
    assert len(rows) == 1, f"expected one row for {match}, got {len(rows)}"
    return rows.iloc[0]


# ---------------- to_frame ----------------


def test_to_frame_keeps_numbers_and_scales() -> None:
    frame = frame_of((SUN, "Study", "duration", 90), (SUN, "Study", "focus", 4))
    assert list(frame.columns) == stats.LONG_COLUMNS
    assert list(frame["value"]) == [90.0, 4.0]


def test_to_frame_turns_yes_no_into_one_and_zero() -> None:
    frame = frame_of((SUN, "Study", "goal_met", True), (MON, "Study", "goal_met", False))
    assert list(frame["value"]) == [1.0, 0.0]


def test_to_frame_drops_text() -> None:
    frame = frame_of((SUN, "Study", "subject", "Math"), (SUN, "Study", "duration", 30))
    assert list(frame["field"]) == ["duration"]


def test_to_frame_with_no_records_is_empty_but_has_columns() -> None:
    frame = stats.to_frame([])
    assert frame.empty
    assert list(frame.columns) == stats.LONG_COLUMNS


# ---------------- week_start ----------------


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        (SUN, SUN),  # Sunday starts its own week
        (MON, SUN),
        (date(2026, 12, 19), SUN),  # Saturday is the last day of that week
        (SAT, LAST_SUN),  # the Saturday before belongs to the previous week
        (date(2027, 1, 1), date(2026, 12, 27)),  # a week across the new year
    ],
)
def test_week_start_is_the_sunday_before(day: date, expected: date) -> None:
    assert stats.week_start(day) == expected


def test_week_start_follows_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "WEEK_START", 0)  # Monday
    assert stats.week_start(SUN) == date(2026, 12, 7)
    assert stats.week_start(MON) == MON


# ---------------- weekly_totals ----------------


def test_weekly_totals_with_no_data() -> None:
    totals = stats.weekly_totals(stats.to_frame([]))
    assert totals.empty
    assert list(totals.columns) == stats.WEEKLY_COLUMNS


def test_weekly_totals_one_day() -> None:
    totals = stats.weekly_totals(frame_of((MON, "Study", "duration", 60)))
    row = row_of(totals, field="duration")
    assert (row["week"], row["total"], row["average"], row["entries"]) == (SUN, 60, 60, 1)


def test_weekly_totals_adds_up_a_week() -> None:
    frame = frame_of(
        (SUN, "Study", "duration", 60),
        (MON, "Study", "duration", 30),
        (MON, "Study", "duration", 30),
    )
    row = row_of(stats.weekly_totals(frame), week=SUN)
    assert (row["total"], row["average"], row["entries"]) == (120, 40, 3)


def test_weekly_totals_split_at_the_week_boundary() -> None:
    # Saturday and Sunday are next to each other but in different weeks.
    frame = frame_of((SAT, "Sleep", "hours", 7), (SUN, "Sleep", "hours", 8))
    totals = stats.weekly_totals(frame)
    assert row_of(totals, week=LAST_SUN)["total"] == 7
    assert row_of(totals, week=SUN)["total"] == 8


def test_weekly_totals_skip_empty_weeks() -> None:
    # Data three weeks apart: the weeks in between have no rows.
    frame = frame_of((date(2026, 11, 22), "Gym", "duration", 45), (SUN, "Gym", "duration", 50))
    assert list(stats.weekly_totals(frame)["week"]) == [date(2026, 11, 22), SUN]


def test_weekly_totals_keep_categories_and_fields_apart() -> None:
    frame = frame_of(
        (SUN, "Study", "duration", 60),
        (SUN, "Gym", "duration", 40),
        (SUN, "Study", "focus", 4),
    )
    totals = stats.weekly_totals(frame)
    assert len(totals) == 3
    assert row_of(totals, category="Gym", field="duration")["total"] == 40


def test_weekly_average_of_yes_no_is_the_success_rate() -> None:
    frame = frame_of(
        (SUN, "Study", "goal_met", True),
        (MON, "Study", "goal_met", True),
        (date(2026, 12, 15), "Study", "goal_met", False),
        (date(2026, 12, 16), "Study", "goal_met", True),
    )
    row = row_of(stats.weekly_totals(frame), field="goal_met")
    assert row["total"] == 3  # days the goal was met
    assert row["average"] == 0.75  # 75% of the days


# ---------------- daily_table ----------------


def test_daily_table_with_no_data_is_empty() -> None:
    assert stats.daily_table(stats.to_frame([])).empty


def test_daily_table_one_row_per_day_one_column_per_field() -> None:
    frame = frame_of(
        (SUN, "Sleep", "hours", 7),
        (SUN, "Study", "duration", 90),
        (MON, "Study", "duration", 60),
    )
    table = stats.daily_table(frame)
    assert list(table.index) == [SUN, MON]
    assert set(table.columns) == {("Sleep", "hours"), ("Study", "duration")}
    assert table.loc[MON, ("Study", "duration")] == 60


def test_daily_table_leaves_missing_days_empty_not_zero() -> None:
    frame = frame_of((SUN, "Sleep", "hours", 7), (MON, "Study", "duration", 60))
    table = stats.daily_table(frame)
    assert math.isnan(table.loc[MON, ("Sleep", "hours")])


def test_daily_table_adds_up_the_same_day() -> None:
    frame = frame_of((SUN, "Study", "duration", 60), (SUN, "Study", "duration", 30))
    assert stats.daily_table(frame).loc[SUN, ("Study", "duration")] == 90


def test_daily_table_averages_the_listed_fields() -> None:
    # Two study sessions in one day: minutes add up, but focus 4 and 5 is 4.5, not 9.
    frame = frame_of(
        (SUN, "Study", "duration", 60),
        (SUN, "Study", "focus", 4),
        (SUN, "Study", "duration", 30),
        (SUN, "Study", "focus", 5),
    )
    table = stats.daily_table(frame, average=[("Study", "focus")])
    assert table.loc[SUN, ("Study", "focus")] == 4.5
    assert table.loc[SUN, ("Study", "duration")] == 90


def test_daily_table_average_keeps_missing_days_empty() -> None:
    frame = frame_of((SUN, "Study", "focus", 4), (MON, "Sleep", "hours", 7))
    table = stats.daily_table(frame, average=[("Study", "focus")])
    assert math.isnan(table.loc[MON, ("Study", "focus")])


def test_daily_table_average_accepts_a_generator() -> None:
    frame = frame_of((SUN, "Study", "focus", 4), (SUN, "Study", "focus", 5))
    columns = (column for column in [("Gym", "x"), ("Study", "focus")])
    assert stats.daily_table(frame, average=columns).loc[SUN, ("Study", "focus")] == 4.5


def test_daily_table_average_ignores_unknown_fields() -> None:
    frame = frame_of((SUN, "Study", "duration", 60), (SUN, "Study", "duration", 30))
    table = stats.daily_table(frame, average=[("Nope", "nothing")])
    assert table.loc[SUN, ("Study", "duration")] == 90


# ---------------- percent_change ----------------


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        (100, 150, 50.0),  # up
        (100, 50, -50.0),  # down
        (80, 80, 0.0),  # same
        (60, 0, -100.0),  # stopped completely
        (3, 4, pytest.approx(33.333, rel=1e-3)),  # not a round number
    ],
)
def test_percent_change(old: float, new: float, expected: float) -> None:
    assert stats.percent_change(old, new) == expected


def test_percent_change_from_zero_is_none() -> None:
    assert stats.percent_change(0, 90) is None
    assert stats.percent_change(0, 0) is None


# ---------------- compare_weeks ----------------


def test_compare_weeks_with_no_data() -> None:
    result = stats.compare_weeks(stats.to_frame([]), MON)
    assert result.empty
    assert list(result.columns) == stats.COMPARE_COLUMNS


def test_compare_weeks_previous_and_current() -> None:
    frame = frame_of((LAST_SUN, "Study", "duration", 100), (MON, "Study", "duration", 150))
    row = row_of(stats.compare_weeks(frame, MON), field="duration")
    assert (row["previous"], row["current"], row["change_pct"]) == (100, 150, 50)


def test_compare_weeks_accepts_any_day_of_the_week() -> None:
    frame = frame_of((LAST_SUN, "Study", "duration", 100), (MON, "Study", "duration", 150))
    from_sunday = stats.compare_weeks(frame, SUN)
    from_saturday = stats.compare_weeks(frame, date(2026, 12, 19))
    pd.testing.assert_frame_equal(from_sunday, from_saturday)


def test_compare_weeks_field_only_in_the_current_week() -> None:
    row = row_of(stats.compare_weeks(frame_of((MON, "Gym", "duration", 40)), MON), field="duration")
    assert (row["previous"], row["current"]) == (0, 40)
    assert math.isnan(row["change_pct"])  # from 0: no meaningful %


def test_compare_weeks_field_only_in_the_previous_week() -> None:
    frame = frame_of((SAT, "Sleep", "hours", 7))
    row = row_of(stats.compare_weeks(frame, MON), field="hours")
    assert (row["previous"], row["current"], row["change_pct"]) == (7, 0, -100)


def test_compare_weeks_ignores_older_weeks() -> None:
    old = date(2026, 11, 22)
    frame = frame_of((old, "Study", "duration", 999), (MON, "Study", "duration", 60))
    row = row_of(stats.compare_weeks(frame, MON), field="duration")
    assert row["previous"] == 0


def test_compare_weeks_with_no_data_in_either_week() -> None:
    frame = frame_of((date(2026, 11, 1), "Study", "duration", 60))
    assert stats.compare_weeks(frame, MON).empty
