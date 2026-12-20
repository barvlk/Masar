"""Tests for ui/web/link_view.py: the link between two fields (R4), without HTML."""

from datetime import date, timedelta

import pytest
from support.users import PASSWORD, new_account

from tracker import config
from tracker.analysis.reports import DayPair
from tracker.core import categories, entries
from tracker.core.templates import Field
from tracker.ui.web import link_view
from tracker.ui.web.link_view import build_link, headline, scatter

HOURS = Field("hours", "number", "hours")
FOCUS = Field("focus", "scale")
DONE = Field("done", "yes/no")
DAY = date(2026, 12, 1)


@pytest.fixture
def ali() -> date:
    """ali with Study and Sleep; returns today in ali's time zone."""
    new_account("ali", PASSWORD)
    categories.add_template("ali", "Study")
    categories.add_template("ali", "Sleep")
    return entries.today("ali")


def log_days(today: date, count: int, together: bool = True) -> None:
    """`count` days of sleep and focus; together=True makes them rise and fall together."""
    for n in range(count):
        day = today - timedelta(days=n + 1)
        hours = 5 + n % 4  # 5, 6, 7, 8, 5, ...
        focus = (hours - 4) if together else (9 - hours)  # 1..4 or 4..1
        entries.add_entry("ali", "Sleep", {"hours": str(hours)}, day)
        entries.add_entry("ali", "Study", {"focus": str(focus)}, day)


# ---------------- choosing ----------------


def test_choices_are_number_scale_and_yes_no(ali: date) -> None:
    values = [option["value"] for option in build_link("ali", "", "", "en")["options"]]
    assert values == ["Study/duration", "Study/focus", "Sleep/hours", "Sleep/quality"]


def test_default_is_sleep_hours_with_a_field_of_another_path(ali: date) -> None:
    link = build_link("ali", "", "", "en")
    assert (link["x"], link["y"]) == ("Sleep/hours", "Study/duration")


def test_unknown_choices_fall_back_to_the_defaults(ali: date) -> None:
    link = build_link("ali", "Nope/x", "../etc", "en")
    assert (link["x"], link["y"]) == ("Sleep/hours", "Study/duration")


def test_the_same_field_twice_asks_for_two(ali: date) -> None:
    link = build_link("ali", "Sleep/hours", "Sleep/hours", "en")
    assert link["state"] == "same"
    assert "two different" in link["headline"]


def test_fewer_than_two_fields_means_no_section() -> None:
    new_account("ali", PASSWORD)
    categories.add_custom_category("ali", "Pages", [Field("pages", "number")])
    assert build_link("ali", "", "", "en") is None


# ---------------- the result ----------------


def test_few_days_says_how_many_are_needed(ali: date) -> None:
    log_days(ali, 5)
    link = build_link("ali", "Sleep/hours", "Study/focus", "en")
    assert link["state"] == "few"
    assert f"{config.CORRELATION_MIN_DAYS} days" in link["headline"]
    assert "5 so far" in link["headline"]
    assert link["progress"] == round(5 / config.CORRELATION_MIN_DAYS * 100)
    assert "dots" not in link  # no scatter before there is a result


def test_fields_moving_together_say_so(ali: date) -> None:
    log_days(ali, 20)
    link = build_link("ali", "Sleep/hours", "Study/focus", "en")
    assert link["state"] == "result"
    assert link["headline"].startswith("A strong link")
    assert "r = +1.00" in link["detail"]
    assert len(link["dots"]) == 20


def test_fields_moving_apart_say_opposite(ali: date) -> None:
    log_days(ali, 20, together=False)
    link = build_link("ali", "Sleep/hours", "Study/focus", "ar")
    assert "عكسية" in link["headline"]


def test_a_field_that_never_changes_is_flat(ali: date) -> None:
    for n in range(config.CORRELATION_MIN_DAYS):
        day = ali - timedelta(days=n + 1)
        entries.add_entry("ali", "Sleep", {"hours": "8"}, day)
        entries.add_entry("ali", "Study", {"focus": str(1 + n % 5)}, day)
    assert build_link("ali", "Sleep/hours", "Study/focus", "en")["state"] == "flat"


def test_other_users_days_never_count(ali: date) -> None:
    new_account("sara", PASSWORD)
    categories.add_template("sara", "Study")
    categories.add_template("sara", "Sleep")
    for n in range(20):
        day = ali - timedelta(days=n + 1)
        entries.add_entry("sara", "Sleep", {"hours": "7"}, day)
        entries.add_entry("sara", "Study", {"focus": "3"}, day)
    link = build_link("ali", "Sleep/hours", "Study/focus", "en")
    assert link["days"] == 0


@pytest.mark.parametrize(
    ("r", "start"),
    [
        (0.05, "No clear link"),
        (0.2, "A weak link"),
        (0.4, "A moderate link"),
        (-0.7, "A strong opposite"),
    ],
)
def test_headline_words_follow_r(r: float, start: str) -> None:
    assert headline(r, "Sleep", "Focus", "en").startswith(start)


# ---------------- the scatter ----------------


def test_a_bigger_value_is_further_right_and_higher() -> None:
    pairs = (DayPair(DAY, 5, 2), DayPair(DAY, 8, 4))
    dots = scatter(pairs, HOURS, FOCUS, "Sleep", "Focus", "en")["dots"]
    assert dots[1]["x"] > dots[0]["x"]
    assert dots[1]["y"] < dots[0]["y"]  # SVG y grows downward


def test_dots_stay_inside_the_plot() -> None:
    pairs = tuple(DayPair(DAY, hours, 3) for hours in (4, 6, 9))
    chart = scatter(pairs, HOURS, FOCUS, "Sleep", "Focus", "en")
    for dot in chart["dots"]:
        assert chart["plot"]["left"] < dot["x"] < chart["plot"]["right"]
        assert chart["plot"]["top"] <= dot["y"] <= chart["plot"]["bottom"]


def test_one_repeated_value_still_has_an_axis() -> None:
    chart = scatter((DayPair(DAY, 7, 3), DayPair(DAY, 7, 4)), HOURS, FOCUS, "a", "b", "en")
    assert [tick["label"] for tick in chart["x_ticks"]] == ["6", "7", "8"]


def test_a_scale_axis_is_1_to_5_and_yes_no_says_no_and_yes() -> None:
    chart = scatter((DayPair(DAY, 0, 2),), DONE, FOCUS, "Done", "Focus", "en")
    assert [tick["label"] for tick in chart["y_ticks"]] == ["1", "3", "5"]
    assert [tick["label"] for tick in chart["x_ticks"]] == ["No", "", "Yes"]


def test_the_tooltip_names_the_day_and_both_values() -> None:
    dots = scatter((DayPair(DAY, 7.5, 4),), HOURS, FOCUS, "Sleep", "Focus", "en")["dots"]
    assert dots[0]["tooltip"] == "1 Dec: Sleep 7.5 h, Focus 4 out of 5"


def test_module_constants_make_a_real_plot() -> None:
    assert link_view.LEFT < link_view.WIDTH - link_view.RIGHT
