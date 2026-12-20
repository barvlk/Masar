"""Tests for analysis/reports.py: the weekly report built from real saved entries.

conftest.py points the data folder at a temporary folder for every test.
Calendar used here (weeks start on Sunday):
    Nov 29 (Sun) - Dec 5 (Sat)   the week before last
    Dec 6  (Sun) - Dec 12 (Sat)  last complete week  <- the default report
    Dec 13 (Sun) - Dec 19 (Sat)  this week; today is Monday Dec 14
"""

from datetime import UTC, date, datetime, timedelta

import pytest
from support.old_study import add_study_with_yes_no
from support.users import make_accounts

from tracker import config
from tracker.analysis import reports
from tracker.analysis.reports import CategorySummary, FieldSummary
from tracker.core import categories, entries
from tracker.core.templates import Category, Field

# 06:00 UTC = 09:00 in Riyadh, Monday Dec 14.
NOW = datetime(2026, 12, 14, 6, 0, tzinfo=UTC)
TODAY = date(2026, 12, 14)
LAST_WEEK = date(2026, 12, 6)
WEEK_BEFORE = date(2026, 11, 29)


@pytest.fixture(autouse=True)
def ali_categories() -> None:
    """Every test starts with user 'ali' having Study and Sleep, in that order."""
    make_accounts("ali", "sara")
    add_study_with_yes_no("ali")  # Study with its yes/no field, see tests/support
    categories.add_template("ali", "Sleep")


def log(category: str, day: date, user: str = "ali", **values: str) -> None:
    """Save one entry for `user` on `day`."""
    entries.add_entry(user, category, values, entry_date=day, now=NOW)


def report(week: date | None = None, now: datetime = NOW) -> reports.WeeklyReport:
    """Build ali's report with the clock pinned."""
    return reports.build_weekly_report("ali", week=week, now=now)


def category(name: str, week: date | None = None) -> CategorySummary:
    """Return one category's summary from ali's report."""
    [summary] = [c for c in report(week).categories if c.name == name]
    return summary


def field(category_name: str, field_name: str, week: date | None = None) -> FieldSummary:
    """Return one field's summary from ali's report."""
    [summary] = [f for f in category(category_name, week).fields if f.name == field_name]
    return summary


# ---------------- which week ----------------


def test_default_is_the_last_complete_week() -> None:
    result = report()
    assert (result.week_start, result.week_end, result.today) == (
        LAST_WEEK,
        date(2026, 12, 12),
        TODAY,
    )


@pytest.mark.parametrize(
    ("now", "expected_start"),
    [
        (datetime(2026, 12, 13, 6, 0, tzinfo=UTC), LAST_WEEK),  # Sunday: last week just ended
        (datetime(2026, 12, 19, 6, 0, tzinfo=UTC), LAST_WEEK),  # Saturday: this week not over
        (datetime(2026, 12, 12, 6, 0, tzinfo=UTC), WEEK_BEFORE),  # Saturday the week before
    ],
)
def test_default_week_on_the_edges(now: datetime, expected_start: date) -> None:
    assert report(now=now).week_start == expected_start


def test_any_day_picks_its_whole_week() -> None:
    result = report(week=date(2026, 12, 16))  # a Wednesday
    assert (result.week_start, result.week_end) == (date(2026, 12, 13), date(2026, 12, 19))


def test_today_follows_the_users_time_zone() -> None:
    # 21:30 UTC on Sunday Dec 13 is already 00:30 Monday Dec 14 in Riyadh...
    late_sunday_utc = datetime(2026, 12, 13, 21, 30, tzinfo=UTC)
    assert report(now=late_sunday_utc).today == TODAY
    # ...but still Sunday in London.
    entries.set_timezone("ali", "Europe/London")
    assert report(now=late_sunday_utc).today == date(2026, 12, 13)


# ---------------- which categories ----------------


def test_new_user_with_no_categories() -> None:
    result = reports.build_weekly_report("newbie", now=NOW)
    assert result.categories == ()


def test_active_categories_in_the_users_order() -> None:
    categories.add_template("ali", "Gym")
    categories.archive_category("ali", "Sleep")
    assert [c.name for c in report().categories] == ["Study", "Gym"]


def test_category_with_no_entries_is_still_shown() -> None:
    summary = category("Sleep")
    assert (summary.days_logged, summary.current_streak, summary.longest_streak) == (0, 0, 0)
    assert all(f.value is None and f.previous is None for f in summary.fields)


def test_text_fields_are_left_out() -> None:
    assert [f.name for f in category("Study").fields] == ["duration", "focus", "goal_met"]


# ---------------- the main number per field type ----------------


def test_number_field_is_the_total_with_a_per_day_average() -> None:
    log("Study", date(2026, 12, 7), duration="60")
    log("Study", date(2026, 12, 7), duration="30")  # a 2nd session the same day
    log("Study", date(2026, 12, 8), duration="30")
    summary = field("Study", "duration")
    assert (summary.value, summary.per_day, summary.unit) == (120, 60, "minutes")


def test_scale_field_is_the_average() -> None:
    for day, focus in [(7, "4"), (8, "5"), (9, "3")]:
        log("Study", date(2026, 12, day), focus=focus)
    summary = field("Study", "focus")
    assert summary.value == 4.0
    assert summary.per_day is None  # only number fields get a per-day value


def test_yes_no_field_is_the_share_of_yes() -> None:
    for day, met in [(7, "yes"), (8, "yes"), (9, "no"), (10, "yes")]:
        log("Study", date(2026, 12, day), goal_met=met)
    assert field("Study", "goal_met").value == 0.75


def test_numbers_are_plain_python_floats() -> None:
    log("Study", date(2026, 12, 7), duration="45")
    assert type(field("Study", "duration").value) is float


# ---------------- week boundaries ----------------


def test_only_the_reports_week_counts() -> None:
    log("Sleep", date(2026, 12, 5), hours="6")  # Saturday of the week before
    log("Sleep", date(2026, 12, 6), hours="7")  # Sunday: first day of the week
    log("Sleep", date(2026, 12, 12), hours="8")  # Saturday: last day of the week
    log("Sleep", date(2026, 12, 13), hours="9")  # Sunday: next week
    summary = field("Sleep", "hours")
    assert (summary.value, summary.previous) == (15, 6)


# ---------------- comparing with the week before ----------------


def test_change_from_the_week_before() -> None:
    log("Study", date(2026, 12, 1), duration="100", focus="4")
    log("Study", date(2026, 12, 8), duration="150", focus="3")
    assert field("Study", "duration").change_pct == 50
    assert field("Study", "focus").change_pct == -25  # averages are compared for scales


def test_no_data_the_week_before_gives_no_change() -> None:
    log("Study", date(2026, 12, 8), duration="60")
    summary = field("Study", "duration")
    assert (summary.value, summary.previous, summary.change_pct) == (60, None, None)


def test_no_data_this_week_is_none_not_zero() -> None:
    log("Study", date(2026, 12, 1), duration="100")
    summary = field("Study", "duration")
    assert (summary.value, summary.previous, summary.change_pct) == (None, 100, None)
    assert summary.per_day is None


# ---------------- days logged and streaks ----------------


def test_days_logged_counts_each_day_once() -> None:
    log("Study", date(2026, 12, 7), duration="60")
    log("Study", date(2026, 12, 7), duration="30")
    log("Study", date(2026, 12, 9), subject="Math")  # a text-only entry still counts
    assert category("Study").days_logged == 2


def test_streaks_count_up_to_today_not_the_week_end() -> None:
    # An older run of 4 days, then Dec 12, 13 and 14 (today).
    for day in [1, 2, 3, 4, 12, 13, 14]:
        log("Sleep", date(2026, 12, day), hours="7")
    summary = category("Sleep")
    assert (summary.current_streak, summary.longest_streak) == (3, 4)


def test_categories_do_not_mix() -> None:
    log("Study", date(2026, 12, 7), duration="60")
    assert category("Sleep").days_logged == 0
    assert category("Study").days_logged == 1


# ---------------- field_correlation ----------------

SLEEP_HOURS = ("Sleep", "hours")
STUDY_FOCUS = ("Study", "focus")


def log_days(count: int) -> None:
    """Log `count` days ending today: hours 5,6,7,5,6,7... and focus = hours - 3."""
    for i in range(count):
        hours = 5 + i % 3
        day = TODAY - timedelta(days=i)
        log("Sleep", day, hours=str(hours))
        log("Study", day, focus=str(hours - 3))


def test_correlation_needs_enough_shared_days() -> None:
    log_days(config.CORRELATION_MIN_DAYS - 1)
    result = reports.field_correlation("ali", SLEEP_HOURS, STUDY_FOCUS)
    assert (result.r, result.days) == (None, config.CORRELATION_MIN_DAYS - 1)


def test_correlation_over_all_history() -> None:
    log_days(config.CORRELATION_MIN_DAYS + 6)  # older than any one week
    result = reports.field_correlation("ali", SLEEP_HOURS, STUDY_FOCUS)
    assert result.days == config.CORRELATION_MIN_DAYS + 6
    assert result.r == pytest.approx(1.0)


def test_correlation_averages_same_day_scale_values() -> None:
    # A 2nd focus entry with the same value on some days: the average keeps the
    # perfect line, while adding them up (e.g. 3 + 3 = 6) would break it.
    log_days(config.CORRELATION_MIN_DAYS)
    for i in range(0, config.CORRELATION_MIN_DAYS, 4):
        log("Study", TODAY - timedelta(days=i), focus=str(5 + i % 3 - 3))
    result = reports.field_correlation("ali", SLEEP_HOURS, STUDY_FOCUS)
    assert result.r == pytest.approx(1.0)


def test_correlation_with_no_data() -> None:
    result = reports.field_correlation("ali", SLEEP_HOURS, STUDY_FOCUS)
    assert (result.r, result.days) == (None, 0)


# ---------------- isolation ----------------


def test_another_users_entries_never_appear() -> None:
    add_study_with_yes_no("sara")
    log("Study", date(2026, 12, 7), user="sara", duration="500")
    assert field("Study", "duration").value is None
    sara = reports.build_weekly_report("sara", now=NOW)
    assert sara.categories[0].fields[0].value == 500


# ---------------- field_trend: one field over several weeks ----------------


def study() -> Category:
    return categories.get_category("ali", "Study")


def field_of(path: Category, name: str) -> Field:
    return next(field for field in path.fields if field.name == name)


def test_trend_has_every_week_oldest_first_with_gaps_as_none() -> None:
    log("Study", WEEK_BEFORE, duration="30")
    log("Study", WEEK_BEFORE + timedelta(days=1), duration="20")  # same week: 50
    log("Study", TODAY, duration="90")
    path = study()
    trend = reports.field_trend("ali", path, field_of(path, "duration"), TODAY, weeks=4)
    assert [point.week for point in trend] == [
        date(2026, 11, 22),
        WEEK_BEFORE,
        LAST_WEEK,
        date(2026, 12, 13),
    ]
    assert [point.value for point in trend] == [None, 50.0, None, 90.0]


def test_trend_of_a_scale_is_the_weekly_average() -> None:
    log("Study", LAST_WEEK, focus="3")
    log("Study", LAST_WEEK + timedelta(days=2), focus="4")
    path = study()
    trend = reports.field_trend("ali", path, field_of(path, "focus"), LAST_WEEK, weeks=1)
    assert trend[0].value == 3.5


def test_trend_mid_week_day_ends_on_that_week() -> None:
    path = study()
    trend = reports.field_trend(
        "ali", path, field_of(path, "duration"), LAST_WEEK + timedelta(days=3), weeks=2
    )
    assert trend[-1].week == LAST_WEEK


def test_trend_with_no_weeks_is_empty() -> None:
    path = study()
    assert reports.field_trend("ali", path, field_of(path, "duration"), TODAY, weeks=0) == ()


def test_trend_never_counts_another_users_entries() -> None:
    categories.add_template("sara", "Study")
    log("Study", LAST_WEEK, user="sara", duration="500")
    path = study()
    trend = reports.field_trend("ali", path, field_of(path, "duration"), LAST_WEEK, weeks=1)
    assert trend[0].value is None


# ---------------- time_split: where the week's time went ----------------


def test_time_split_adds_minutes_per_path_biggest_first() -> None:
    categories.add_template("ali", "Gym")
    log("Study", LAST_WEEK, duration="30")
    log("Study", LAST_WEEK + timedelta(days=1), duration="20")
    log("Gym", LAST_WEEK + timedelta(days=2), duration="90")
    shares = reports.time_split("ali", LAST_WEEK, LAST_WEEK + timedelta(days=6))
    assert shares == (reports.TimeShare("Gym", 90.0), reports.TimeShare("Study", 50.0))


def test_time_split_leaves_out_sleep_hours_and_other_weeks() -> None:
    log("Sleep", LAST_WEEK, hours="8")  # hours: not time spent on an activity
    log("Study", WEEK_BEFORE, duration="60")  # outside the period
    assert reports.time_split("ali", LAST_WEEK, LAST_WEEK + timedelta(days=6)) == ()


def test_time_split_skips_archived_paths_and_other_users() -> None:
    categories.add_template("sara", "Study")
    log("Study", LAST_WEEK, user="sara", duration="500")
    log("Study", LAST_WEEK, duration="40")
    categories.archive_category("ali", "Study")
    assert reports.time_split("ali", LAST_WEEK, LAST_WEEK + timedelta(days=6)) == ()


# ---------------- field_pairs: the days behind a correlation ----------------


def test_pairs_are_the_days_with_both_fields() -> None:
    log("Sleep", LAST_WEEK, hours="7")
    log("Study", LAST_WEEK, duration="60")
    log("Sleep", LAST_WEEK + timedelta(days=1), hours="8")  # no study that day
    log("Study", LAST_WEEK + timedelta(days=2), duration="30")  # no sleep that day
    pairs = reports.field_pairs("ali", ("Sleep", "hours"), ("Study", "duration"))
    assert pairs == (reports.DayPair(LAST_WEEK, 7.0, 60.0),)


def test_pairs_average_a_scale_on_the_same_day() -> None:
    log("Sleep", LAST_WEEK, hours="7")
    log("Study", LAST_WEEK, focus="4")
    log("Study", LAST_WEEK, focus="5")
    pairs = reports.field_pairs("ali", ("Sleep", "hours"), ("Study", "focus"))
    assert pairs == (reports.DayPair(LAST_WEEK, 7.0, 4.5),)


def test_pairs_of_the_same_field_or_an_unknown_one_are_empty() -> None:
    log("Sleep", LAST_WEEK, hours="7")
    assert reports.field_pairs("ali", ("Sleep", "hours"), ("Sleep", "hours")) == ()
    assert reports.field_pairs("ali", ("Sleep", "hours"), ("Nope", "x")) == ()
