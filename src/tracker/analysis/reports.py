"""The weekly report (one summary per active category), and correlation between two fields.

This is the first module that joins the layers together:
- core/ gives the user's categories and entries;
- algorithms/ computes streaks and weekly totals;
- this module puts the results into a WeeklyReport.

It returns DATA, not sentences. The CLI turns it into English text (ui/),
the web app (Phase 3) will show it in Arabic, and the AI review (Phase 4)
will send these summed-up numbers to Claude instead of the raw entries.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta

import pandas as pd

from tracker.algorithms import stats, streaks
from tracker.algorithms.correlation import Correlation, correlate
from tracker.core import categories, entries
from tracker.core.entries import Entry
from tracker.core.templates import Category, Field

ONE_WEEK = timedelta(days=stats.DAYS_PER_WEEK)
# Same-day values of these types are averaged in the daily table, not added up.
AVERAGED_TYPES = ("scale", "yes/no")
# A number field in this unit is time spent on an activity (every activity template
# has "duration" in minutes).
TIME_UNIT = "minutes"


@dataclass(frozen=True)
class FieldSummary:
    """One field's main number this week and last week.

    The main number depends on the field type:
    - number: the week's total (minutes studied), plus `per_day`;
    - scale: the average (focus 3.8 out of 5);
    - yes/no: the share of "yes" from 0 to 1 (0.71 = goal met 71% of the time).
    None means "no data", never zero.
    """

    name: str
    type: str
    unit: str | None
    value: float | None
    previous: float | None
    change_pct: float | None
    per_day: float | None = None  # number fields only: total / days with a value


@dataclass(frozen=True)
class CategorySummary:
    """One category in the report. Streaks count up to today, not to the week's end."""

    name: str
    days_logged: int  # different days with at least one entry this week (0 to 7)
    current_streak: int
    longest_streak: int
    fields: tuple[FieldSummary, ...]  # text fields are left out: they can't be summed


@dataclass(frozen=True)
class WeeklyReport:
    """The whole report: which week, and a summary for every active category."""

    week_start: date
    week_end: date
    today: date  # lets the UI say "so far" when the week isn't over yet
    categories: tuple[CategorySummary, ...]


def build_weekly_report(
    username: str, week: date | None = None, now: datetime | None = None
) -> WeeklyReport:
    """Build the report for the week that contains `week`, compared with the week before.

    Without `week`, the report covers the last COMPLETE week: comparing two days of
    this week with a full week would look like a big drop every Monday.
    `now` is only passed by tests, to pin the clock.
    """
    today = entries.today(username, now)
    start = stats.week_start(week) if week else stats.week_start(today) - ONE_WEEK
    all_entries = entries.list_entries(username)
    totals = stats.weekly_totals(stats.to_frame(_records(all_entries)))

    summaries = tuple(
        _summarize_category(category, all_entries, totals, start, today)
        for category in categories.list_categories(username)  # active ones, in the user's order
    )
    return WeeklyReport(start, start + ONE_WEEK - timedelta(days=1), today, summaries)


@dataclass(frozen=True)
class WeekPoint:
    """One week of a field's trend: the week's first day and its main number (None = no data)."""

    week: date
    value: float | None


def field_trend(
    username: str, category: Category, field: Field, last_week: date, weeks: int = 12
) -> tuple[WeekPoint, ...]:
    """The field's main number (see FieldSummary) for `weeks` weeks, oldest first,
    ending with the week that contains `last_week`.

    Every week is in the result, even an empty one (value None), so a chart keeps
    a steady time axis and a gap shows as a gap instead of being squeezed out.
    """
    if weeks < 1:
        return ()
    end = stats.week_start(last_week)
    own = [entry for entry in entries.list_entries(username) if entry.category == category.name]
    totals = stats.weekly_totals(stats.to_frame(_records(own)))
    starts = [end - ONE_WEEK * back for back in range(weeks - 1, -1, -1)]
    return tuple(
        WeekPoint(start, _main_number(totals, start, category.name, field)) for start in starts
    )


@dataclass(frozen=True)
class TimeShare:
    """Minutes one path took in a period (only fields measured in minutes count)."""

    category: str
    minutes: float


def is_time(field: Field) -> bool:
    """True for a number field measured in minutes: time spent on an activity.

    Sleep is in hours on purpose: it isn't time spent on an activity, so it stays out.
    """
    return field.type == "number" and field.unit == TIME_UNIT


def time_split(username: str, start: date, end: date) -> tuple[TimeShare, ...]:
    """Minutes per active path from `start` to `end` (both included), biggest first.

    Paths with no time in the period are left out: an empty bar tells nothing.
    analysis/charts.time_split_chart (CLI) and the Reports page both use this.
    """
    all_entries = entries.list_entries(username)
    shares = []
    for category in categories.list_categories(username):  # active ones only
        time_fields = [field.name for field in category.fields if is_time(field)]
        minutes = sum(
            float(entry.values[name])
            for entry in all_entries
            if entry.category == category.name and start <= entry.date <= end
            for name in time_fields
            if name in entry.values
        )
        if minutes > 0:
            shares.append(TimeShare(category.name, minutes))
    # sorted is stable: equal times keep the user's path order.
    return tuple(sorted(shares, key=lambda share: share.minutes, reverse=True))


def field_correlation(username: str, first: stats.Column, second: stats.Column) -> Correlation:
    """Correlate two fields, e.g. ("Sleep", "hours") and ("Study", "focus"), over all history.

    All history, not one week: the more shared days, the more the result can be trusted.
    Same-day scale and yes/no values are averaged (focus 4 and 5 is 4.5, not 9).
    """
    return correlate(_daily_table(username), first, second)


@dataclass(frozen=True)
class DayPair:
    """One day where both compared fields were logged."""

    day: date
    first: float
    second: float


def field_pairs(username: str, first: stats.Column, second: stats.Column) -> tuple[DayPair, ...]:
    """Every day where BOTH fields were logged, with their values, oldest first.

    The same days and numbers field_correlation uses, so a scatter of them shows
    exactly what r was computed from.
    """
    table = _daily_table(username)
    if first == second or first not in table.columns or second not in table.columns:
        return ()
    pairs = table[[first, second]].dropna()
    # itertuples gives (index, first, second); the index is the date.
    return tuple(DayPair(day, float(x), float(y)) for day, x, y in pairs.itertuples())


# ---------------- one category ----------------


def _summarize_category(
    category: Category,
    all_entries: list[Entry],
    totals: pd.DataFrame,
    start: date,
    today: date,
) -> CategorySummary:
    """Summarize one category for the week starting on `start`."""
    own = [entry for entry in all_entries if entry.category == category.name]
    this_week = [entry for entry in own if _in_week(entry.date, start)]
    dates = [entry.date for entry in own]

    fields = tuple(
        _summarize_field(category.name, field, totals, this_week, start)
        for field in category.fields
        if field.type != "text"
    )
    return CategorySummary(
        name=category.name,
        days_logged=len({entry.date for entry in this_week}),  # a set counts each day once
        current_streak=streaks.current_streak(dates, today),
        longest_streak=streaks.longest_streak(dates, today),
        fields=fields,
    )


def _summarize_field(
    category_name: str,
    field: Field,
    totals: pd.DataFrame,
    this_week: list[Entry],
    start: date,
) -> FieldSummary:
    """Pick the main number of one field for this week and the week before."""
    value = _main_number(totals, start, category_name, field)
    previous = _main_number(totals, start - ONE_WEEK, category_name, field)
    # No % without both weeks; percent_change itself handles a previous value of 0.
    change = None if value is None or previous is None else stats.percent_change(previous, value)

    per_day = None
    if field.type == "number" and value is not None:
        days = {entry.date for entry in this_week if field.name in entry.values}
        per_day = value / len(days)

    return FieldSummary(field.name, field.type, field.unit, value, previous, change, per_day)


def _main_number(
    totals: pd.DataFrame, week: date, category_name: str, field: Field
) -> float | None:
    """Return the field's main number for one week (see FieldSummary), or None if no data."""
    rows = totals[
        (totals["week"] == week)
        & (totals["category"] == category_name)
        & (totals["field"] == field.name)
    ]
    if rows.empty:
        return None
    # A number field is summed up; a scale or yes/no field is averaged.
    column = "total" if field.type == "number" else "average"
    # float(): turn pandas' number type into a plain Python float (cleaner to show and save).
    return float(rows.iloc[0][column])


# ---------------- helpers ----------------


def _daily_table(username: str) -> pd.DataFrame:
    """The wide daily table of all the user's history (see stats.daily_table).

    Same-day scale and yes/no values are averaged (focus 4 and 5 is 4.5, not 9).
    """
    averaged = [
        (category.name, field.name)
        # include_archived: old entries of an archived category keep their real types.
        for category in categories.list_categories(username, include_archived=True)
        for field in category.fields
        if field.type in AVERAGED_TYPES
    ]
    frame = stats.to_frame(_records(entries.list_entries(username)))
    return stats.daily_table(frame, average=averaged)


def _records(all_entries: Iterable[Entry]) -> list[stats.Record]:
    """Turn entries into the plain (date, category, field, value) tuples stats expects."""
    return [
        (entry.date, entry.category, field_name, value)
        for entry in all_entries
        for field_name, value in entry.values.items()
    ]


def _in_week(day: date, start: date) -> bool:
    """True if `day` is in the 7 days starting on `start`."""
    return start <= day < start + ONE_WEEK
