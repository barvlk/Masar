"""Tests for daily goals: setting them on a path, and computing today's progress."""

import re
from datetime import date

import pytest
from support.users import make_accounts

from tracker.core import categories, goals
from tracker.core.categories import CategoryError
from tracker.core.entries import Entry
from tracker.core.templates import Category, Field, get_template

DAY = date(2026, 12, 15)
STUDY = get_template("Study")


@pytest.fixture(autouse=True)
def ali_has_study() -> None:
    make_accounts("ali", "sara")
    categories.add_template("ali", "Study")


def entry(minutes: float, day: date = DAY, category: str = "Study") -> Entry:
    return Entry(f"e{minutes}{day}", day, category, {"duration": minutes})


# ---------------- set_daily_goal ----------------


def test_set_and_read_back_a_goal() -> None:
    categories.set_daily_goal("ali", "Study", "120")
    assert categories.get_category("ali", "Study").daily_goal == 120.0


def test_arabic_digits_work() -> None:
    assert categories.set_daily_goal("ali", "Study", "٩٠").daily_goal == 90.0


def test_empty_removes_the_goal() -> None:
    categories.set_daily_goal("ali", "Study", "120")
    categories.set_daily_goal("ali", "Study", "")
    assert categories.get_category("ali", "Study").daily_goal is None


@pytest.mark.parametrize("bad", ["0", "-5", "abc", "1e9", "2000000", "1441"])
def test_bad_goals_are_refused(bad: str) -> None:
    """Study counts minutes: a goal above a whole day (1,440) is refused too."""
    with pytest.raises(categories.GoalValueError, match="at most 1,440") as caught:
        categories.set_daily_goal("ali", "Study", bad)
    assert caught.value.maximum == 1440
    assert caught.value.unit == "minutes"


def test_a_goal_error_is_still_a_category_error() -> None:
    """Callers that only know CategoryError keep working."""
    with pytest.raises(CategoryError):
        categories.set_daily_goal("ali", "Study", "0")


@pytest.mark.parametrize(
    ("goal", "ok"), [("24", True), ("8.5", True), ("24.5", False), ("30", False)]
)
def test_a_sleep_goal_follows_the_hours_limit(goal: str, ok: bool) -> None:
    """The bug: a daily sleep goal of 30 hours was accepted."""
    categories.add_template("ali", "Sleep")
    if ok:
        assert categories.set_daily_goal("ali", "Sleep", goal).daily_goal == float(goal)
    else:
        with pytest.raises(categories.GoalValueError, match="at most 24"):
            categories.set_daily_goal("ali", "Sleep", goal)


def test_a_path_without_a_number_main_field_has_no_goal() -> None:
    """A goal of "4 out of 5 focus a day" makes no sense: only number main fields."""
    fields = categories.fields_from_labels([("المزاج", "scale", None)])
    categories.add_custom_category("ali", "مزاجي", fields)
    with pytest.raises(CategoryError, match=re.escape(categories.GOAL_NEEDS_NUMBER_ERROR)):
        categories.set_daily_goal("ali", "مزاجي", "3")


def test_unknown_or_archived_path_is_refused() -> None:
    with pytest.raises(CategoryError):
        categories.set_daily_goal("ali", "Nope", "10")
    categories.archive_category("ali", "Study")
    with pytest.raises(CategoryError):
        categories.set_daily_goal("ali", "Study", "10")


def test_goals_are_per_user() -> None:
    categories.add_template("sara", "Study")
    categories.set_daily_goal("ali", "Study", "120")
    assert categories.get_category("sara", "Study").daily_goal is None


def test_new_study_template_has_no_goal_question() -> None:
    """The manual "goal met?" question was replaced by the computed goal."""
    assert "goal_met" not in [field.name for field in STUDY.fields]


# ---------------- daily_progress ----------------


def test_no_goal_means_no_progress() -> None:
    assert goals.daily_progress(STUDY, [entry(60)], DAY) is None


def test_sessions_of_the_day_add_up() -> None:
    path = Category("Study", STUDY.fields, daily_goal=120)
    progress = goals.daily_progress(path, [entry(40), entry(40), entry(45)], DAY)
    assert progress.done == 125
    assert progress.reached
    assert progress.ratio == 1.0  # over the goal still shows a full bar


def test_half_way() -> None:
    path = Category("Study", STUDY.fields, daily_goal=120)
    progress = goals.daily_progress(path, [entry(60)], DAY)
    assert (progress.done, progress.reached, progress.ratio) == (60, False, 0.5)


def test_other_days_and_paths_do_not_count() -> None:
    path = Category("Study", STUDY.fields, daily_goal=120)
    others = [entry(90, date(2026, 12, 14)), entry(90, category="Gym")]
    assert goals.daily_progress(path, others, DAY).done == 0


def test_entries_without_the_main_field_count_as_nothing() -> None:
    path = Category("Study", STUDY.fields, daily_goal=30)
    note_only = Entry("x", DAY, "Study", {"subject": "رياضيات"})
    assert goals.daily_progress(path, [note_only], DAY).done == 0


def test_custom_path_goal() -> None:
    path = Category("قراءتي", (Field("field_1", "number", "صفحة", "الصفحات"),), daily_goal=20)
    pages = Entry("p", DAY, "قراءتي", {"field_1": 25.0})
    assert goals.daily_progress(path, [pages], DAY).reached
