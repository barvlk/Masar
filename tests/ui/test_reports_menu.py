"""Tests for ui/reports_menu.py: report text, saved charts and correlation, end to end.

The CLI uses the real clock, so dates here are counted back from entries.today().
"""

import re
from datetime import date, timedelta
from pathlib import Path

import pytest
from support.cli_session import LOGIN, LOGOUT_QUIT, MENU_REPORTS, PASSWORD, run_session
from support.old_study import add_study_with_yes_no

from tracker import config
from tracker.algorithms import stats
from tracker.algorithms.correlation import Correlation
from tracker.analysis.reports import CategorySummary, FieldSummary, WeeklyReport
from tracker.auth import accounts
from tracker.core import categories, entries
from tracker.core.templates import Field
from tracker.ui import reports_menu, texts

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
CHART_NAME = r"masar-chart-\d{8}-\d{6}-[0-9a-f]{6}\.png"

WEEKLY, FIELD_CHART, TIME_CHART, CORRELATION = "1", "2", "3", "4"
BACK = "0"


def reports(*steps: str) -> list[str]:
    """Log in, open Reports, do `steps`, go back, log out and quit."""
    return [*LOGIN, MENU_REPORTS, *steps, BACK, *LOGOUT_QUIT]


def last_week_day(offset: int = 1) -> date:
    """A day inside the last complete week (offset 0 = its Sunday)."""
    this_week = stats.week_start(entries.today("ali"))
    return this_week - timedelta(days=7) + timedelta(days=offset)


def log(day: date, category: str = "Study", **values: str) -> None:
    """Save one entry for ali."""
    entries.add_entry("ali", category, values, entry_date=day)


def saved_charts(folder: Path) -> list[Path]:
    """Every file in `folder` (charts are the only thing saved there)."""
    return sorted(folder.iterdir()) if folder.exists() else []


@pytest.fixture
def ali() -> str:
    """Here 'ali' has a Study path WITH its yes/no field, to check how yes/no is reported."""
    accounts.create_account("ali", PASSWORD)
    add_study_with_yes_no("ali")
    return "ali"


# ---------------- weekly report ----------------


def test_weekly_report_for_the_last_full_week(ali: str) -> None:
    log(last_week_day(1), duration="60", focus="4", goal_met="yes")
    log(last_week_day(2), duration="30", focus="5", goal_met="no")
    console = run_session(reports(WEEKLY, ""))
    assert "Study - 2/7 days" in console.screen
    assert "  duration     90 minutes, 45 a day" in console.screen
    assert "  focus        4.5 / 5" in console.screen
    assert "  goal_met     50% yes" in console.screen


def test_weekly_report_for_a_chosen_week_re_asks_bad_dates(ali: str) -> None:
    future = (entries.today("ali") + timedelta(days=3)).isoformat()
    day = last_week_day(3)
    console = run_session(reports(WEEKLY, "next monday", future, day.isoformat()))
    assert texts.BAD_DATE in console.screen
    assert texts.FUTURE_DATE in console.screen
    assert f"Week of {stats.week_start(day):%b %d}" in console.screen


def week_report(*fields: FieldSummary, today: date = date(2026, 12, 14)) -> WeeklyReport:
    """A hand-made report: one Study category holding `fields`."""
    study = CategorySummary(
        "Study", days_logged=4, current_streak=3, longest_streak=5, fields=fields
    )
    return WeeklyReport(date(2026, 12, 6), date(2026, 12, 12), today, (study,))


def test_format_report_lines() -> None:
    report = week_report(
        FieldSummary("duration", "number", "minutes", 420, 180, 133.33, per_day=105),
        FieldSummary("focus", "scale", None, 3.8, 4.0, -5.0),
        FieldSummary("goal_met", "yes/no", None, 0.75, 0.5, 50.0),
        FieldSummary("hours", "number", "hours", None, None, None),
    )
    assert reports_menu.format_report(report) == [
        "\nWeek of Dec 06 - Dec 12, 2026",
        "Study - 4/7 days - streak 3 (best 5)",
        "  duration     420 minutes, 105 a day   (last week 180, +133%)",
        "  focus        3.8 / 5   (last week 4 / 5, -5%)",
        "  goal_met     75% yes   (last week 50% yes, +25 pts)",  # points, not +50%
        "  hours        no data",
    ]


def test_format_report_edge_cases() -> None:
    report = week_report(
        FieldSummary("duration", "number", "minutes", 60, 0, None, per_day=60),  # last week 0
        FieldSummary("focus", "scale", None, None, 4.0, None),  # nothing this week
        today=date(2026, 12, 10),  # the week isn't over yet
    )
    lines = reports_menu.format_report(report)
    assert lines[0].endswith(texts.REPORT_SO_FAR)
    assert lines[2] == "  duration     60 minutes, 60 a day   (last week 0)"
    assert lines[3] == "  focus        no data   (last week 4 / 5)"


def test_format_report_with_no_categories() -> None:
    empty = WeeklyReport(date(2026, 12, 6), date(2026, 12, 12), date(2026, 12, 14), ())
    assert reports_menu.format_report(empty)[1] == texts.NO_REPORT_CATEGORIES


# ---------------- charts ----------------


def test_field_chart_is_saved_as_a_png(ali: str, tmp_path: Path) -> None:
    log(entries.today("ali"), duration="45")
    folder = tmp_path / "charts"
    console = run_session(reports(FIELD_CHART, "1", "", str(folder)))  # Study: duration, 30 days
    [chart] = saved_charts(folder)
    assert chart.read_bytes().startswith(PNG_SIGNATURE)
    assert texts.CHART_SAVED.format(path=chart) in console.screen


def test_chart_file_name_has_no_user_text(tmp_path: Path) -> None:
    # A category name with path tricks in it must never become part of the file path.
    accounts.create_account("ali", PASSWORD)
    fields = [Field("time", "number", "minutes")]
    categories.add_custom_category("ali", "../../evil", fields)
    log(entries.today("ali"), category="../../evil", time="30")

    folder = tmp_path / "charts"
    run_session(reports(TIME_CHART, "", str(folder)))
    [chart] = saved_charts(folder)
    assert chart.parent == folder
    assert re.fullmatch(CHART_NAME, chart.name)
    # Nothing written anywhere else (tmp_path/data is the test's own data folder, see conftest).
    assert set(tmp_path.iterdir()) == {folder, tmp_path / "data"}


def test_no_data_means_no_chart_and_no_folder_question(ali: str, tmp_path: Path) -> None:
    console = run_session(reports(FIELD_CHART, "1", ""))
    assert texts.NO_CHART_DATA in console.screen
    assert not any("Folder" in prompt for prompt in console.prompts)


def test_chart_days_are_re_asked_until_valid(ali: str, tmp_path: Path) -> None:
    log(entries.today("ali"), duration="45")
    folder = tmp_path / "charts"
    console = run_session(reports(TIME_CHART, "0", "abc", "999", "7", str(folder)))
    assert console.screen.count(texts.BAD_DAYS.format(most=365)) == 3
    assert len(saved_charts(folder)) == 1


def test_save_failure_is_reported_not_crashed(ali: str, tmp_path: Path) -> None:
    log(entries.today("ali"), duration="45")
    not_a_folder = tmp_path / "file.txt"
    not_a_folder.write_text("x")
    console = run_session(reports(TIME_CHART, "", str(not_a_folder / "charts")))
    assert "Couldn't save there" in console.screen


def test_no_chartable_fields(tmp_path: Path) -> None:
    accounts.create_account("ali", PASSWORD)
    categories.add_custom_category("ali", "Diary", [Field("note", "text")])
    console = run_session(reports(FIELD_CHART))
    assert texts.NO_CHARTABLE_FIELDS in console.screen


# ---------------- correlation ----------------


def test_correlation_asks_for_more_days(ali: str) -> None:
    log(entries.today("ali"), duration="45", focus="3")
    console = run_session(reports(CORRELATION, "1", "1"))  # duration, then focus
    needed = config.CORRELATION_MIN_DAYS
    assert texts.NEED_MORE_DAYS.format(needed=needed, have=1, more=needed - 1) in console.screen


def test_correlation_result_end_to_end(ali: str) -> None:
    today = entries.today("ali")
    for i in range(config.CORRELATION_MIN_DAYS):
        minutes = 30 + 10 * (i % 4)
        log(today - timedelta(days=i), duration=str(minutes), focus=str(1 + i % 4))
    console = run_session(reports(CORRELATION, "1", "1"))
    assert "Study: duration  and  Study: focus" in console.screen
    assert f"r = +1.00 (strong), based on {config.CORRELATION_MIN_DAYS} days." in console.screen
    assert texts.LINK_UP in console.screen
    assert texts.NOT_CAUSE in console.screen


def test_second_field_list_leaves_out_the_first(ali: str) -> None:
    console = run_session(reports(CORRELATION, "2", "0"))  # pick focus, then back
    second_menu = console.screen.split(texts.SECOND_FIELD)[1]
    assert "Study: focus" not in second_menu
    assert "Study: duration" in second_menu


def test_need_two_fields_to_compare(tmp_path: Path) -> None:
    accounts.create_account("ali", PASSWORD)
    categories.add_template("ali", "Gaming")  # only one number field
    console = run_session(reports(CORRELATION))
    assert texts.NEED_TWO_FIELDS in console.screen


@pytest.mark.parametrize(
    ("result", "expected"),
    [
        (Correlation(r=-0.62, days=30), [texts.LINK_DOWN, texts.CLEAR, texts.NOT_CAUSE]),
        (Correlation(r=0.4, days=14), [texts.LINK_UP, texts.NOT_CLEAR, texts.NOT_CAUSE]),
        (Correlation(r=0.05, days=40), [texts.NO_LINK, texts.NOT_CAUSE]),
        (Correlation(r=None, days=20), [texts.NO_VARIATION]),
    ],
)
def test_format_correlation(result: Correlation, expected: list[str]) -> None:
    lines = reports_menu.format_correlation("A: x", "B: y", result)
    assert lines[-len(expected) :] == expected
