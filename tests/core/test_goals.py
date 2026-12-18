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
    assert categories.get_category("ali", "Study").goal == 120.0


def test_arabic_digits_work() -> None:
    assert categories.set_daily_goal("ali", "Study", "٩٠").goal == 90.0


def test_empty_removes_the_goal() -> None:
    categories.set_daily_goal("ali", "Study", "120")
    categories.set_daily_goal("ali", "Study", "")
    assert categories.get_category("ali", "Study").goal is None


@pytest.mark.parametrize("bad", ["0", "-5", "abc", "1e9", "2000000", "721"])
def test_bad_goals_are_refused(bad: str) -> None:
    """Study counts minutes: a daily goal above 12 hours (720) is refused too
    (config.GOAL_MAX: a goal is for EVERY day, so it must be one a person can keep)."""
    with pytest.raises(categories.GoalValueError, match="at most 720") as caught:
        categories.set_daily_goal("ali", "Study", bad)
    assert caught.value.maximum == 720
    assert caught.value.unit == "minutes"


def test_a_goal_error_is_still_a_category_error() -> None:
    """Callers that only know CategoryError keep working."""
    with pytest.raises(CategoryError):
        categories.set_daily_goal("ali", "Study", "0")


@pytest.mark.parametrize(
    ("goal", "ok"), [("12", True), ("8.5", True), ("12.5", False), ("30", False)]
)
def test_a_sleep_goal_follows_the_hours_limit(goal: str, ok: bool) -> None:
    """The bug: a daily sleep goal of 30 hours was accepted. A goal: 12 hours at most."""
    categories.add_template("ali", "Sleep")
    if ok:
        assert categories.set_daily_goal("ali", "Sleep", goal).goal == float(goal)
    else:
        with pytest.raises(categories.GoalValueError, match="at most 12"):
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
    assert categories.get_category("sara", "Study").goal is None


def test_new_study_template_has_no_goal_question() -> None:
    """The manual "goal met?" question was replaced by the computed goal."""
    assert "goal_met" not in [field.name for field in STUDY.fields]


# ---------------- daily_progress ----------------


def test_no_goal_means_no_progress() -> None:
    assert goals.daily_progress(STUDY, [entry(60)], DAY) is None


def test_sessions_of_the_day_add_up() -> None:
    path = Category("Study", STUDY.fields, goal=120)
    progress = goals.daily_progress(path, [entry(40), entry(40), entry(45)], DAY)
    assert progress.done == 125
    assert progress.reached
    assert progress.ratio == 1.0  # over the goal still shows a full bar


def test_half_way() -> None:
    path = Category("Study", STUDY.fields, goal=120)
    progress = goals.daily_progress(path, [entry(60)], DAY)
    assert (progress.done, progress.reached, progress.ratio) == (60, False, 0.5)


def test_other_days_and_paths_do_not_count() -> None:
    path = Category("Study", STUDY.fields, goal=120)
    others = [entry(90, date(2026, 12, 14)), entry(90, category="Gym")]
    assert goals.daily_progress(path, others, DAY).done == 0


def test_entries_without_the_main_field_count_as_nothing() -> None:
    path = Category("Study", STUDY.fields, goal=30)
    note_only = Entry("x", DAY, "Study", {"subject": "رياضيات"})
    assert goals.daily_progress(path, [note_only], DAY).done == 0


def test_custom_path_goal() -> None:
    path = Category("قراءتي", (Field("field_1", "number", "صفحة", "الصفحات"),), goal=20)
    pages = Entry("p", DAY, "قراءتي", {"field_1": 25.0})
    assert goals.daily_progress(path, [pages], DAY).reached


# ---------------- weekly goals, and which field counts (items 6 and 8) ----------------


def two_numbers() -> None:
    """A custom path with two number fields: pages and minutes."""
    categories.add_custom_category(
        "ali",
        "قراءة",
        [
            Field("pages", "number", "pages", "الصفحات"),
            Field("minutes", "number", "minutes", "الوقت"),
        ],
    )


def test_a_weekly_goal_is_saved_with_its_period() -> None:
    path = categories.set_goal("ali", "Study", "600", "week")
    assert (path.goal, path.goal_period) == (600.0, "week")


def test_a_weekly_goal_adds_up_the_week_so_far() -> None:
    """Monday 15 Dec 2026 is not the week's start: Saturday 12 Dec is (config.WEEK_START)."""
    categories.set_goal("ali", "Study", "300", "week")
    path = categories.get_category("ali", "Study")
    first = goals.week_start(DAY)
    history = [entry(100, first), entry(50, DAY), entry(999, date(2026, 12, 1))]
    progress = goals.goal_progress(path, history, DAY)
    assert (progress.done, progress.goal, progress.period) == (150, 300, "week")


def test_a_daily_goal_still_counts_one_day_only() -> None:
    categories.set_daily_goal("ali", "Study", "60")
    path = categories.get_category("ali", "Study")
    progress = goals.goal_progress(path, [entry(40, goals.week_start(DAY)), entry(20)], DAY)
    assert progress.done == 20


def test_a_weekly_goal_may_be_up_to_seven_days_worth() -> None:
    """Minutes: at most 720 a day (12 hours) and 5040 a week (84 hours)."""
    assert categories.set_goal("ali", "Study", "5040", "week").goal == 5040
    with pytest.raises(categories.GoalValueError) as error:
        categories.set_goal("ali", "Study", "5041", "week")
    assert error.value.maximum == 5040 and error.value.period == "week"
    with pytest.raises(categories.GoalValueError):
        categories.set_goal("ali", "Study", "721", "day")


def test_an_unknown_period_is_refused() -> None:
    with pytest.raises(CategoryError):
        categories.set_goal("ali", "Study", "60", "month")


def test_the_user_picks_which_number_field_counts() -> None:
    two_numbers()
    path = categories.set_goal("ali", "قراءة", "30", "day", "minutes")
    assert path.goal_field == "minutes"
    assert goals.goal_field(path).name == "minutes"
    reading = [Entry("r1", DAY, "قراءة", {"pages": 12.0, "minutes": 25.0})]
    assert goals.goal_progress(path, reading, DAY).done == 25


def test_the_field_limit_follows_the_chosen_field() -> None:
    """500 a day: fine as minutes (at most 720), too many pages (at most 300)."""
    two_numbers()
    assert categories.set_goal("ali", "قراءة", "500", "day", "minutes").goal == 500
    with pytest.raises(categories.GoalValueError):
        categories.set_goal("ali", "قراءة", "500", "day", "pages")


def test_a_text_field_cannot_carry_the_goal() -> None:
    categories.add_custom_category(
        "ali", "مشاوير", [Field("place", "text", None, "المكان"), Field("km", "number", None, "كم")]
    )
    with pytest.raises(CategoryError):
        categories.set_goal("ali", "مشاوير", "5", "day", "place")


def test_without_a_choice_the_first_number_field_counts() -> None:
    """A path that starts with a text field: its goal counts the first number field."""
    categories.add_custom_category(
        "ali", "مشاوير", [Field("place", "text", None, "المكان"), Field("km", "number", None, "كم")]
    )
    path = categories.set_goal("ali", "مشاوير", "5")
    assert goals.goal_field(path).name == "km"


def test_an_unknown_field_key_is_refused() -> None:
    two_numbers()
    with pytest.raises(CategoryError):
        categories.set_goal("ali", "قراءة", "5", "day", "../../etc")
