"""Tests for ui/web/trend_view.py: the trend chart's numbers and positions, without HTML."""

from datetime import date, timedelta

import pytest
from support.users import PASSWORD, new_account
from support.web_client import plain

from tracker.analysis.reports import WeekPoint
from tracker.core import categories, entries, goals
from tracker.core.templates import Field
from tracker.ui.web import trend_view
from tracker.ui.web.trend_view import draw, nice_top

MINUTES = Field("duration", "number", "minutes")
FOCUS = Field("focus", "scale")
SHOWN = date(2026, 12, 13)


def points(*values: float | None) -> tuple[WeekPoint, ...]:
    """Weekly points ending on SHOWN, oldest first."""
    count = len(values)
    return tuple(
        WeekPoint(SHOWN - timedelta(days=7 * (count - 1 - n)), value)
        for n, value in enumerate(values)
    )


# ---------------- the axis ----------------


@pytest.mark.parametrize(
    ("biggest", "top"),
    [(0, 3), (2.6, 3), (5, 6), (8.7, 15), (12, 15), (40, 60), (100, 150), (1234, 1500)],
)
def test_the_axis_top_is_a_round_number_above_the_biggest(biggest: float, top: float) -> None:
    assert nice_top(biggest) == top


def test_minutes_are_drawn_in_hours_once_a_week_reaches_one() -> None:
    chart = draw(points(120, 300), MINUTES, None, SHOWN, "en")
    assert plain(chart["unit"]) == "Unit: h"
    assert [tick["label"] for tick in chart["ticks"]] == ["0", "2", "4", "6"]


def test_small_minutes_stay_minutes() -> None:
    chart = draw(points(20, 45), MINUTES, None, SHOWN, "en")
    assert plain(chart["unit"]) == "Unit: min"


def test_a_scale_always_goes_to_5() -> None:
    chart = draw(points(2, 3.5), FOCUS, None, SHOWN, "ar")
    assert [tick["label"] for tick in chart["ticks"]] == ["0", "1", "2", "3", "4", "5"]
    assert chart["unit"] == "متوسط التقييم من 5"


# ---------------- the columns ----------------


def test_an_empty_week_has_no_column_but_keeps_its_place() -> None:
    chart = draw(points(60, None, 90), MINUTES, None, SHOWN, "en")
    assert [bool(column["path"]) for column in chart["columns"]] == [True, False, True]
    assert "Nothing logged" in chart["columns"][1]["tooltip"]


def test_only_the_shown_week_is_labeled_with_its_value() -> None:
    chart = draw(points(60, 90, 120), MINUTES, None, SHOWN, "en")
    assert [column["value_label"] for column in chart["columns"]] == ["", "", "2 h"]
    assert [column["current"] for column in chart["columns"]] == [False, False, True]


def test_a_taller_week_is_a_taller_column() -> None:
    chart = draw(points(30, 90), MINUTES, None, SHOWN, "en")
    tops = [
        float(column["path"].split("Q")[1].split(",")[1].split()[0]) for column in chart["columns"]
    ]
    assert tops[1] < tops[0]  # SVG y grows downward: smaller y = taller column


def test_time_runs_right_to_left_in_arabic() -> None:
    arabic = draw(points(60, 90), MINUTES, None, SHOWN, "ar")["columns"]
    english = draw(points(60, 90), MINUTES, None, SHOWN, "en")["columns"]
    assert arabic[0]["x"] > arabic[1]["x"]  # the oldest week on the right
    assert english[0]["x"] < english[1]["x"]


def test_columns_are_thin() -> None:
    chart = draw(points(60), MINUTES, None, SHOWN, "en")  # one week: a very wide slot
    path = chart["columns"][0]["path"]
    left = float(path.split(",")[0][1:])
    right = float(path.split("H")[1].split()[0]) + trend_view.CORNER
    assert right - left <= trend_view.BAR_MAX + 0.2


def test_narrow_slots_label_every_other_week_and_always_the_newest() -> None:
    many = points(*[60.0] * 30)
    labels = [column["week_label"] for column in draw(many, MINUTES, None, SHOWN, "en")["columns"]]
    assert labels[-1] == "13/12"
    assert labels[-2] == ""


def test_the_goal_line_is_named_with_its_number() -> None:
    chart = draw(points(300, 400), MINUTES, 600, SHOWN, "en")
    assert chart["goal"]["label"] == "Goal 10 h"
    assert chart["ticks"][-1]["label"] == "15"  # the axis makes room for the goal


def test_the_table_has_every_week_newest_first() -> None:
    rows = draw(points(None, 60), MINUTES, None, SHOWN, "en")["rows"]
    assert rows == [
        {"week": "Week of 13 Dec", "value": "1 h"},
        {"week": "Week of 6 Dec", "value": "Nothing logged"},
    ]


# ---------------- choices, from real data ----------------


@pytest.fixture
def ali() -> date:
    new_account("ali", PASSWORD)
    categories.add_template("ali", "Study")
    categories.add_template("ali", "Gym")
    return goals.week_start(entries.today("ali"))


def test_choices_are_number_and_scale_fields_only(ali: date) -> None:
    trend = trend_view.build_trend("ali", "", ali, "en")
    values = [option["value"] for option in trend["options"]]
    assert values == ["Study/duration", "Study/focus", "Gym/duration", "Gym/intensity"]


def test_default_is_the_path_logged_last(ali: date) -> None:
    entries.add_entry("ali", "Study", {"duration": "30"}, ali - timedelta(days=3))
    entries.add_entry("ali", "Gym", {"duration": "45"}, ali - timedelta(days=1))
    assert trend_view.build_trend("ali", "", ali, "en")["chosen"] == "Gym/duration"


def test_an_unknown_choice_falls_back_to_the_default(ali: date) -> None:
    for bad in ("Nope/duration", "Study/subject", "Study", "../x"):
        assert trend_view.build_trend("ali", bad, ali, "en")["chosen"] == "Study/duration"


def test_a_chosen_field_is_kept(ali: date) -> None:
    assert trend_view.build_trend("ali", "Gym/intensity", ali, "en")["chosen"] == "Gym/intensity"


def test_only_a_weekly_goal_on_that_field_is_drawn(ali: date) -> None:
    entries.add_entry("ali", "Study", {"duration": "30"}, ali)
    categories.set_goal("ali", "Study", "60")  # daily: not drawn on weekly totals
    assert trend_view.build_trend("ali", "Study/duration", ali, "en")["goal"] is None
    categories.set_goal("ali", "Study", "300", period="week")
    assert trend_view.build_trend("ali", "Study/duration", ali, "en")["goal"] is not None
    assert trend_view.build_trend("ali", "Study/focus", ali, "en")["goal"] is None


def test_no_chartable_field_means_no_chart() -> None:
    new_account("ali", PASSWORD)
    categories.add_custom_category("ali", "Diary", [Field("note", "text")])
    assert trend_view.build_trend("ali", "", SHOWN, "en") is None


def test_nothing_in_12_weeks_is_empty(ali: date) -> None:
    entries.add_entry("ali", "Study", {"duration": "30"}, ali - timedelta(days=7 * 20))
    assert trend_view.build_trend("ali", "Study/duration", ali, "en")["empty"] is True
