"""Weekly stats: totals per week, a wide day-by-field table, and % change.

Pure functions: records come in, tables and numbers come out. Nothing here
reads files or knows about Entry objects; the reports step (Phase 2, step 6)
turns entries into records and passes them in.

A record is a plain tuple: (date, category, field, value).
Only values we can do math on are kept:
- number and scale stay numbers;
- yes/no becomes 1 (yes) or 0 (no), so the weekly average is the success rate;
- text is dropped.
"""

from collections.abc import Iterable
from datetime import date, timedelta

import pandas as pd

from tracker import config

Record = tuple[date, str, str, float | int | bool | str]
# A column of the wide daily table: (category, field).
Column = tuple[str, str]

# Columns of the long table built by to_frame (same idea as entries.csv).
LONG_COLUMNS: list[str] = ["date", "category", "field", "value"]
# Columns of the table returned by weekly_totals.
WEEKLY_COLUMNS: list[str] = ["week", "category", "field", "total", "average", "entries"]
# Columns of the table returned by compare_weeks.
COMPARE_COLUMNS: list[str] = ["category", "field", "previous", "current", "change_pct"]

DAYS_PER_WEEK = 7


def to_frame(records: Iterable[Record]) -> pd.DataFrame:
    """Build a long table (one row per value) from records, keeping numeric values only."""
    rows = []
    for day, category, field, value in records:
        number = _as_number(value)
        if number is not None:
            rows.append((day, category, field, number))
    # astype: an empty table would otherwise have no number type for "value".
    return pd.DataFrame(rows, columns=LONG_COLUMNS).astype({"value": "float64"})


def week_start(day: date) -> date:
    """Return the first day (config.WEEK_START) of the week that contains `day`."""
    # How many days we are past the start of the week. % 7 wraps negatives:
    # with Sunday (6) as start, Monday (0) gives (0 - 6) % 7 = 1 day past Sunday.
    days_since_start = (day.weekday() - config.WEEK_START) % DAYS_PER_WEEK
    return day - timedelta(days=days_since_start)


def weekly_totals(frame: pd.DataFrame) -> pd.DataFrame:
    """For each week, category and field: the total, the average and how many values.

    The week is named by its first day. Weeks with no values have no row.
    """
    if frame.empty:
        return _empty(WEEKLY_COLUMNS)

    # assign adds a new column without changing the original frame.
    with_week = frame.assign(week=frame["date"].map(week_start))
    # groupby: split the rows into groups with the same (week, category, field),
    # then agg: compute one number per group for each new column.
    grouped = with_week.groupby(["week", "category", "field"])["value"]
    totals = grouped.agg(total="sum", average="mean", entries="count")
    # reset_index turns the group keys back into normal columns.
    return totals.reset_index()


def daily_table(frame: pd.DataFrame, average: Iterable[Column] = ()) -> pd.DataFrame:
    """Turn the long table into a wide one: one row per day, one column per field.

    Columns are (category, field) pairs, e.g. table[("Sleep", "hours")].
    Several values on the same day are added up (two study sessions = one total),
    except for the columns listed in `average`, which take the mean instead.
    Pass scale and yes/no fields there: focus 4 and 5 on one day is 4.5, not 9.
    A field with no value that day stays empty (NaN), not 0: "not logged" is not "zero".
    """
    if frame.empty:
        return pd.DataFrame()

    # pivot_table: rows from "date", columns from (category, field), cells from "value".
    # aggfunc decides what to do when one cell gets several values.
    sums = _pivot(frame, "sum")
    # Build the set once: a generator could only be read once.
    to_average = set(average)
    averaged = [column for column in sums.columns if column in to_average]
    if averaged:
        # Same rows and columns in both tables, so we can swap whole columns.
        sums[averaged] = _pivot(frame, "mean")[averaged]
    return sums


def percent_change(old: float, new: float) -> float | None:
    """Return how much `new` changed from `old`, in percent (50.0 means +50%).

    Returns None when `old` is 0: going from 0 to anything has no meaningful %.
    """
    if old == 0:
        return None
    return (new - old) / old * 100


def compare_weeks(frame: pd.DataFrame, day: date) -> pd.DataFrame:
    """Compare each field's total in the week of `day` with the week before.

    A field missing in one of the two weeks counts as a total of 0 there.
    `change_pct` is empty (NaN) when the previous week was 0 (see percent_change).
    Which week to compare (a full week or the current one) is the caller's choice.
    """
    current_week = week_start(day)
    previous_week = current_week - timedelta(days=DAYS_PER_WEEK)

    totals = weekly_totals(frame)
    # concat with a dict puts the two weeks side by side, matched by (category, field).
    both = pd.concat(
        {
            "previous": _totals_of_week(totals, previous_week),
            "current": _totals_of_week(totals, current_week),
        },
        axis="columns",
    )
    if both.empty:
        return _empty(COMPARE_COLUMNS)

    # A field that appears in only one week gets NaN in the other: its total there is 0.
    both = both.fillna(0.0)
    changes = [
        percent_change(old, new) for old, new in zip(both["previous"], both["current"], strict=True)
    ]
    # dtype="float64" turns None into NaN every time. Without it, a column of only
    # None would stay None while a mixed column becomes NaN: two types for one meaning.
    both["change_pct"] = pd.Series(changes, index=both.index, dtype="float64")
    return both.reset_index()


# ---------------- helpers ----------------


def _as_number(value: float | int | bool | str) -> float | None:
    """Return the value as a float, or None if it is text."""
    # bool must be checked first: in Python True is also an int (True + True == 2).
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, int | float):
        return float(value)
    return None


def _pivot(frame: pd.DataFrame, aggfunc: str) -> pd.DataFrame:
    """Return the wide daily table, combining same-day values with `aggfunc`."""
    return frame.pivot_table(
        index="date", columns=["category", "field"], values="value", aggfunc=aggfunc
    )


def _totals_of_week(totals: pd.DataFrame, week: date) -> pd.Series:
    """Return the totals of one week, indexed by (category, field)."""
    one_week = totals[totals["week"] == week]
    return one_week.set_index(["category", "field"])["total"]


def _empty(columns: list[str]) -> pd.DataFrame:
    """Return an empty table with the given columns, so callers never crash on no data."""
    return pd.DataFrame(columns=columns)
