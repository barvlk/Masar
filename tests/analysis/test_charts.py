"""Tests for analysis/charts.py: we test the numbers inside the figure, not its pixels.

conftest.py points the data folder at a temporary folder for every test.
Today is Monday Dec 14 (Riyadh); the default period is the 30 days Nov 15 - Dec 14.
"""

import math
from datetime import UTC, date, datetime, timedelta

import pytest
from matplotlib.axes import Axes
from matplotlib.figure import Figure
from support.old_study import add_study_with_yes_no
from support.users import make_accounts

from tracker.analysis import charts
from tracker.analysis.charts import ChartError
from tracker.core import categories, entries
from tracker.core.categories import CategoryError
from tracker.core.templates import Field

NOW = datetime(2026, 12, 14, 6, 0, tzinfo=UTC)
TODAY = date(2026, 12, 14)
FIRST_DAY = TODAY - timedelta(days=29)  # the 30-day period starts here


@pytest.fixture(autouse=True)
def ali_categories() -> None:
    """Every test starts with user 'ali' having Study, Sleep and Gym."""
    make_accounts("ali", "sara")
    add_study_with_yes_no("ali")  # Study with its yes/no field, see tests/support
    for template in ("Sleep", "Gym"):
        categories.add_template("ali", template)


def log(category: str, day: date, user: str = "ali", **values: str) -> None:
    """Save one entry for `user` on `day`."""
    entries.add_entry(user, category, values, entry_date=day, now=NOW)


def only_axes(figure: Figure | None) -> Axes:
    """Every chart here has exactly one plot area; return it."""
    assert figure is not None
    [axes] = figure.axes
    return axes


def line_points(figure: Figure | None) -> dict[date, float]:
    """Return {day: value} for every day drawn in a line chart (NaN = gap)."""
    [line] = only_axes(figure).lines
    return dict(zip(line.get_xdata(), line.get_ydata(), strict=True))


def bars(figure: Figure | None) -> list[tuple[str, float]]:
    """Return (category, minutes) per bar, top to bottom."""
    axes = only_axes(figure)
    names = [label.get_text() for label in axes.get_yticklabels()]
    widths = [patch.get_width() for patch in axes.patches]
    return list(zip(names, widths, strict=True))


# ---------------- field_chart ----------------


def test_no_data_gives_no_chart() -> None:
    assert charts.field_chart("ali", "Sleep", "hours", now=NOW) is None


def test_data_only_before_the_period_gives_no_chart() -> None:
    log("Sleep", FIRST_DAY - timedelta(days=1), hours="7")
    assert charts.field_chart("ali", "Sleep", "hours", now=NOW) is None


def test_every_day_of_the_period_is_on_the_line() -> None:
    log("Sleep", TODAY, hours="7")
    points = line_points(charts.field_chart("ali", "Sleep", "hours", now=NOW))
    assert len(points) == 30
    assert (min(points), max(points)) == (FIRST_DAY, TODAY)


def test_missing_days_are_gaps_not_zero() -> None:
    log("Sleep", FIRST_DAY, hours="6")  # the first day of the period counts
    log("Sleep", TODAY, hours="8")
    points = line_points(charts.field_chart("ali", "Sleep", "hours", now=NOW))
    assert (points[FIRST_DAY], points[TODAY]) == (6, 8)
    assert math.isnan(points[TODAY - timedelta(days=1)])


def test_same_day_numbers_add_up() -> None:
    log("Study", TODAY, duration="60")
    log("Study", TODAY, duration="30")
    points = line_points(charts.field_chart("ali", "Study", "duration", now=NOW))
    assert points[TODAY] == 90


def test_same_day_scales_are_averaged() -> None:
    log("Study", TODAY, focus="4")
    log("Study", TODAY, focus="5")
    points = line_points(charts.field_chart("ali", "Study", "focus", now=NOW))
    assert points[TODAY] == 4.5


def test_shorter_period() -> None:
    log("Sleep", TODAY - timedelta(days=7), hours="6")  # just outside 7 days
    log("Sleep", TODAY, hours="8")
    points = line_points(charts.field_chart("ali", "Sleep", "hours", days=7, now=NOW))
    assert len(points) == 7
    assert TODAY - timedelta(days=7) not in points


def test_scale_axis_is_always_one_to_five() -> None:
    log("Study", TODAY, focus="3")
    axes = only_axes(charts.field_chart("ali", "Study", "focus", now=NOW))
    assert axes.get_ylim() == pytest.approx((0.7, 5.3))
    assert list(axes.get_yticks()) == [1, 2, 3, 4, 5]


def test_number_axis_starts_at_zero() -> None:
    log("Sleep", TODAY, hours="7")
    axes = only_axes(charts.field_chart("ali", "Sleep", "hours", now=NOW))
    assert axes.get_ylim()[0] == 0
    assert axes.get_ylim()[1] > 7  # the highest value is not cut off


def test_title_and_unit() -> None:
    log("Sleep", TODAY, hours="7")
    axes = only_axes(charts.field_chart("ali", "Sleep", "hours", now=NOW))
    assert axes.get_title(loc="left") == "Sleep: hours"
    assert axes.get_ylabel() == "hours"


def test_names_ignore_case() -> None:
    log("Sleep", TODAY, hours="7")
    assert charts.field_chart("ali", "sleep", "HOURS", now=NOW) is not None


@pytest.mark.parametrize(("category", "field"), [("Study", "goal_met"), ("Study", "subject")])
def test_yes_no_and_text_fields_are_refused(category: str, field: str) -> None:
    with pytest.raises(ChartError, match=charts.FIELD_TYPE_ERROR):
        charts.field_chart("ali", category, field, now=NOW)


def test_unknown_field_is_refused() -> None:
    with pytest.raises(ChartError, match="Sleep has no field named naps"):
        charts.field_chart("ali", "Sleep", "naps", now=NOW)


def test_unknown_or_archived_category_is_refused() -> None:
    with pytest.raises(CategoryError):
        charts.field_chart("ali", "Cooking", "duration", now=NOW)
    categories.archive_category("ali", "Gym")
    with pytest.raises(CategoryError):
        charts.field_chart("ali", "Gym", "duration", now=NOW)


@pytest.mark.parametrize("days", [0, -5])
def test_period_must_be_at_least_one_day(days: int) -> None:
    with pytest.raises(ChartError, match=charts.DAYS_ERROR):
        charts.field_chart("ali", "Sleep", "hours", days=days, now=NOW)


# ---------------- time_split_chart ----------------


def test_no_time_logged_gives_no_chart() -> None:
    log("Sleep", TODAY, hours="8")  # hours are not "time spent"
    assert charts.time_split_chart("ali", now=NOW) is None


def test_minutes_are_added_up_and_ranked_largest_first() -> None:
    log("Gym", TODAY, duration="45")
    log("Study", TODAY, duration="60")
    log("Study", TODAY - timedelta(days=3), duration="90")
    assert bars(charts.time_split_chart("ali", now=NOW)) == [("Study", 150), ("Gym", 45)]


def test_bars_show_the_time_in_hours_and_minutes() -> None:
    log("Study", TODAY, duration="150")
    log("Gym", TODAY, duration="45")
    axes = only_axes(charts.time_split_chart("ali", now=NOW))
    assert [text.get_text() for text in axes.texts] == ["2h 30m", "45m"]


def test_only_minute_fields_count() -> None:
    categories.add_template("ali", "Courses")
    log("Courses", TODAY, lessons="3")  # a number field, but not minutes
    log("Sleep", TODAY, hours="8")
    log("Gym", TODAY, duration="40")
    assert bars(charts.time_split_chart("ali", now=NOW)) == [("Gym", 40)]


def test_custom_category_with_minutes_is_included() -> None:
    fields = [Field("pages", "number"), Field("time", "number", "minutes")]
    categories.add_custom_category("ali", "Reading", fields)
    log("Reading", TODAY, pages="40", time="25")
    assert bars(charts.time_split_chart("ali", now=NOW)) == [("Reading", 25)]


def test_archived_categories_and_old_entries_are_left_out() -> None:
    log("Gym", TODAY, duration="40")
    log("Study", FIRST_DAY - timedelta(days=1), duration="500")  # before the period
    log("Study", TODAY, duration="30")
    categories.archive_category("ali", "Gym")
    assert bars(charts.time_split_chart("ali", now=NOW)) == [("Study", 30)]


def test_title_names_the_period() -> None:
    log("Gym", TODAY, duration="40")
    axes = only_axes(charts.time_split_chart("ali", days=7, now=NOW))
    assert axes.get_title(loc="left") == "Time per category, last 7 days"


def test_another_users_time_never_appears() -> None:
    categories.add_template("sara", "Gym")
    log("Gym", TODAY, user="sara", duration="300")
    assert charts.time_split_chart("ali", now=NOW) is None


# ---------------- user text is never read as math ----------------


@pytest.mark.parametrize("name", ["$x^$", "a$\\frac$b", "Cost $5 and $10"])
def test_dollar_signs_in_names_do_not_crash(name: str) -> None:
    # matplotlib reads text between two "$" as a formula; a broken one used to crash.
    fields = [Field("time", "number", "minutes"), Field("cost", "number", "$x^$")]
    categories.add_custom_category("ali", name, fields)
    log(name, TODAY, time="30", cost="5")

    line = charts.field_chart("ali", name, "cost", now=NOW)  # user text in title and unit
    assert only_axes(line).get_title(loc="left") == f"{name}: cost"  # shown as typed
    assert only_axes(line).get_ylabel() == "$x^$"
    split = charts.time_split_chart("ali", now=NOW)  # user text in the bar labels
    assert [label.get_text() for label in only_axes(split).get_yticklabels()] == [name]
    for figure in (line, split):
        assert charts.to_png(figure).startswith(b"\x89PNG")  # drawing really happens here


# ---------------- format_minutes and to_png ----------------


@pytest.mark.parametrize(
    ("minutes", "expected"),
    [(0, "0m"), (45, "45m"), (60, "1h"), (450, "7h 30m"), (59.6, "1h"), (1501, "25h 1m")],
)
def test_format_minutes(minutes: float, expected: str) -> None:
    assert charts.format_minutes(minutes) == expected


def test_to_png_gives_real_png_bytes() -> None:
    log("Gym", TODAY, duration="40")
    png = charts.to_png(charts.time_split_chart("ali", now=NOW))
    # Every PNG file starts with these 8 bytes (its "signature").
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    assert len(png) > 1000
