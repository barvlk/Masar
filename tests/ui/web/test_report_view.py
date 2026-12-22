"""Tests for ui/web/report_view.py: the weekly summary's words and numbers, without HTML."""

from datetime import date, timedelta

import pytest
from support.users import backdate_account

from tracker.analysis.reports import FieldSummary, TimeShare
from tracker.core import categories, entries, goals
from tracker.core.templates import Field
from tracker.ui.web import report_view
from tracker.ui.web.report_view import change_badge, field_value, week_title

MINUTES = Field("duration", "number", "minutes")


# ---------------- the week's title ----------------


def test_a_week_inside_one_month() -> None:
    assert week_title(date(2026, 12, 6), date(2026, 12, 12), "ar") == "6 - 12 ديسمبر"
    assert week_title(date(2026, 12, 6), date(2026, 12, 12), "en") == "6 - 12 Dec"


def test_a_week_across_two_months() -> None:
    title = week_title(date(2026, 11, 29), date(2026, 12, 5), "ar")
    assert title == "29 نوفمبر - 5 ديسمبر"


def test_a_week_across_two_years_names_both() -> None:
    title = week_title(date(2026, 12, 27), date(2027, 1, 2), "en")
    assert title == "27 Dec 2026 - 2 Jan 2027"


# ---------------- the change from last week ----------------


@pytest.mark.parametrize(
    ("change", "text", "direction"),
    [
        (20.0, "↑ 20%", "up"),
        (-33.4, "↓ 33%", "down"),
        (150.0, "↑ 150%", "up"),
    ],
)
def test_change_has_an_arrow_and_a_rounded_percent(
    change: float, text: str, direction: str
) -> None:
    assert change_badge(change, "ar") == {"text": text, "direction": direction}


def test_a_tiny_change_is_about_the_same() -> None:
    """+0.4% is noise: no arrow for it."""
    assert change_badge(0.4, "en")["direction"] == "same"
    assert change_badge(-0.9, "en")["direction"] == "same"
    assert change_badge(0.0, "en")["direction"] == "same"


def test_no_comparison_says_so_in_words() -> None:
    badge = change_badge(None, "ar")
    assert badge["direction"] == "none"
    assert "%" not in badge["text"]


# ---------------- a field's number, by type ----------------


def summary(type_: str, value: float | None) -> FieldSummary:
    return FieldSummary("x", type_, None, value, None, None, None)


def test_minutes_total_reads_in_hours() -> None:
    assert field_value(summary("number", 360), MINUTES, "ar") == "6 ساعات"


def test_scale_is_an_average_out_of_5() -> None:
    assert field_value(summary("scale", 3.75), Field("focus", "scale"), "en") == "3.8 out of 5"


def test_yes_no_is_the_share_of_yes_days() -> None:
    assert field_value(summary("yes/no", 5 / 7), Field("done", "yes/no"), "en") == "71% of days"


def test_no_data_is_none() -> None:
    assert field_value(summary("number", None), MINUTES, "ar") is None


# ---------------- the whole report, from real entries ----------------


@pytest.fixture
def ali_study() -> date:
    """ali with Study; returns this week's first day (in ali's time zone)."""
    from support.users import PASSWORD, new_account

    new_account("ali", PASSWORD)
    categories.add_template("ali", "Study")
    return goals.week_start(entries.today("ali"))


def log(minutes: int, day: date, focus: int = 4) -> None:
    entries.add_entry("ali", "Study", {"duration": str(minutes), "focus": str(focus)}, day)


def test_default_is_last_complete_week_compared_with_the_one_before(ali_study: date) -> None:
    last_week = ali_study - timedelta(days=7)
    log(60, last_week - timedelta(days=7))  # the week before: 60
    log(45, last_week)
    log(45, last_week + timedelta(days=1))  # last week: 90 (+50%)
    report = report_view.build_report("ali", None, "en")

    assert report["so_far"] is False
    assert report["next_href"] == f"/reports?week={ali_study.isoformat()}"
    card = report["cards"][0]
    assert card["days"] == "2 of 7 days"
    duration = next(row for row in card["rows"] if row["label"] == "Duration")
    assert duration["value"] == "1.5 h"
    assert duration["change"] == {"text": "↑ 50%", "direction": "up"}
    assert duration["per_day"] == "about 45 min a day"


def test_this_week_is_so_far_and_has_no_next(ali_study: date) -> None:
    backdate_account("ali")
    report = report_view.build_report("ali", ali_study, "ar")
    assert report["so_far"] is True
    assert report["next_href"] is None
    assert report["previous_href"] == f"/reports?week={(ali_study - timedelta(days=7)).isoformat()}"


def test_an_empty_week_says_nothing_logged(ali_study: date) -> None:
    card = report_view.build_report("ali", None, "ar")["cards"][0]
    assert card["empty"] is True
    assert card["rows"] == []  # no data this week or the one before: nothing to show
    assert card["goal"] is None


def test_an_empty_week_after_a_busy_one_shows_nothing_without_an_arrow(ali_study: date) -> None:
    log(60, ali_study - timedelta(days=14))
    card = report_view.build_report("ali", None, "en")["cards"][0]
    duration = next(row for row in card["rows"] if row["label"] == "Duration")
    assert duration["value"] == "Nothing logged"
    assert duration["change"] is None


def test_a_daily_goal_counts_the_days_it_was_reached(ali_study: date) -> None:
    categories.set_goal("ali", "Study", "60")
    last_week = ali_study - timedelta(days=7)
    log(60, last_week)
    log(30, last_week + timedelta(days=1))
    log(40, last_week + timedelta(days=2))
    log(40, last_week + timedelta(days=2))  # two sessions the same day add up: 80
    card = report_view.build_report("ali", None, "en")["cards"][0]
    assert card["goal"] == "Goal reached on 2 days of 7"


def test_a_weekly_goal_shows_the_total_against_it(ali_study: date) -> None:
    categories.set_goal("ali", "Study", "120", period="week")
    last_week = ali_study - timedelta(days=7)
    log(90, last_week)
    log(60, last_week + timedelta(days=3))
    card = report_view.build_report("ali", None, "en")["cards"][0]
    assert card["goal"].startswith("Weekly goal reached")


def test_another_users_entries_never_count(ali_study: date) -> None:
    from support.users import PASSWORD, new_account

    new_account("sara", PASSWORD)
    categories.add_template("sara", "Study")
    entries.add_entry("sara", "Study", {"duration": "500"}, ali_study - timedelta(days=7))
    card = report_view.build_report("ali", None, "en")["cards"][0]
    assert card["empty"] is True
    assert card["rows"] == []


def test_a_daily_goal_never_reached_says_so_without_a_zero(ali_study: date) -> None:
    categories.set_goal("ali", "Study", "60")
    log(20, ali_study - timedelta(days=7))
    card = report_view.build_report("ali", None, "en")["cards"][0]
    assert card["goal"] == "Daily goal not reached this week"


def test_an_empty_week_hides_the_goal(ali_study: date) -> None:
    categories.set_goal("ali", "Study", "60")
    card = report_view.build_report("ali", None, "en")["cards"][0]
    assert card["goal"] is None


def test_one_day_hides_the_per_day_repeat(ali_study: date) -> None:
    log(60, ali_study - timedelta(days=14))
    log(90, ali_study - timedelta(days=7))
    card = report_view.build_report("ali", None, "en")["cards"][0]
    duration = next(row for row in card["rows"] if row["label"] == "Duration")
    assert duration["per_day"] is None  # "1.5 h" and "about 1.5 h a day" say the same


def test_nothing_the_week_before_is_said_once_on_the_card(ali_study: date) -> None:
    log(60, ali_study - timedelta(days=7))
    card = report_view.build_report("ali", None, "en")["cards"][0]
    assert card["no_compare"] == "Nothing to compare with"
    assert all(row["change"] is None for row in card["rows"])


def test_a_new_user_opens_on_this_week(ali_study: date) -> None:
    """Nothing last week, something this week: the default shows this week."""
    log(30, ali_study)
    report = report_view.build_report("ali", None, "en")
    assert report["so_far"] is True
    assert report["cards"][0]["days"] == "1 of 7 days"


def test_a_chosen_empty_week_stays_chosen(ali_study: date) -> None:
    backdate_account("ali")
    log(30, ali_study)
    last_week = ali_study - timedelta(days=7)
    assert report_view.build_report("ali", last_week, "en")["so_far"] is False


# ---------------- R3: streaks and where the time went ----------------


def test_a_card_shows_the_streak_now_and_the_longest(ali_study: date) -> None:
    log(30, ali_study - timedelta(days=7))
    card = report_view.build_report("ali", None, "en")["cards"][0]
    assert card["streak"].startswith("Streak now: ")
    assert "longest: 1 day" in card["streak"]


def test_a_path_never_logged_has_no_streak_line(ali_study: date) -> None:
    assert report_view.build_report("ali", None, "en")["cards"][0]["streak"] is None


def test_streak_line_words() -> None:
    assert report_view.streak_line(0, 0, "en") is None
    assert report_view.streak_line(3, 7, "en") == "Streak now: 3 days · longest: 7 days"


def test_time_split_rows_biggest_first_with_share_and_width() -> None:
    shares = (TimeShare("Gym", 90.0), TimeShare("Study", 30.0))
    split = report_view.time_split_view(shares, "en")
    assert split["total"] == "2 h"
    assert [row["title"] for row in split["rows"]] == ["Gym", "Study"]
    assert [row["percent"] for row in split["rows"]] == ["75%", "25%"]
    assert [row["width"] for row in split["rows"]] == [100, 33]  # relative to the biggest


def test_a_tiny_share_still_shows_a_sliver() -> None:
    split = report_view.time_split_view((TimeShare("Gym", 1000.0), TimeShare("Study", 1.0)), "en")
    assert split["rows"][1]["width"] == 2


def test_no_time_means_no_split() -> None:
    assert report_view.time_split_view((), "en") is None


def test_the_report_has_the_weeks_split(ali_study: date) -> None:
    log(45, ali_study - timedelta(days=7))
    split = report_view.build_report("ali", None, "en")["split"]
    assert split["rows"][0]["time"] == "45 min"
