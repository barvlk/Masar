"""The server's own checks, tested with direct requests (no page, no browser checks).

Everything a page does in the browser (type="number", min/max, required) is only a
help: anyone can send a request by hand. So each test here POSTs straight to the
server, the way a hand-made request would, and then looks in the DATABASE to make
sure nothing changed. The page's HTML is never used to decide if a test passes.

Run this file alone:   venv\\Scripts\\python -m pytest tests/ui/web/test_backend_validation.py -v
"""

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from support.users import PASSWORD, new_account
from support.web_client import log_in, make_client

from tracker.core import categories, entries
from tracker.core.templates import Field
from tracker.ui.web import csrf


def count_paths(username: str) -> int:
    """How many paths the user has in the database, archived ones too."""
    return len(categories.list_categories(username, include_archived=True))


def custom(client: TestClient, name: str, label: str = "كتب", unit: str = ""):
    """POST the "new path" form directly, with one number field."""
    data = {"name": name, "field_label": label, "field_type": "number", "field_unit": unit}
    return client.post("/categories/custom", data=data)


def set_goal(client: TestClient, name: str, goal: str, period: str = "day", field: str = ""):
    """POST a goal directly, as the My paths form would (or a hand-made request)."""
    data = {"name": name, "goal": goal, "period": period, "field": field}
    return client.post("/categories/goal", data=data)


# ---------------- 1. the same name twice ----------------


@pytest.mark.parametrize(
    "again",
    [
        "قراءة",  # exactly the same
        "  قراءة  ",  # spaces around
        "قراءه",  # ة written as ه
        "قِراءة",  # with a short-vowel mark
    ],
)
def test_a_name_i_already_have_is_refused(client: TestClient, again: str) -> None:
    custom(client, "قراءة")
    before = count_paths("ali")
    custom(client, again)
    assert count_paths("ali") == before  # the database has no second one


def test_inner_spaces_make_no_new_name(client: TestClient) -> None:
    custom(client, "قراءة كتب")
    before = count_paths("ali")
    custom(client, "قراءة    كتب")
    assert count_paths("ali") == before


def test_a_templates_arabic_name_is_taken_too(client: TestClient) -> None:
    """Your case: Sleep is SHOWN as "نوم", so a custom "نوم" next to it is refused."""
    client.post("/categories/templates", data={"name": "Sleep"})
    before = count_paths("ali")
    custom(client, "نوم", label="الساعات")
    assert count_paths("ali") == before


def test_the_template_after_a_custom_path_with_its_name_is_refused(client: TestClient) -> None:
    """The other way round: a custom "نوم" first, then the Sleep template."""
    custom(client, "نوم", label="الساعات")
    before = count_paths("ali")
    client.post("/categories/templates", data={"name": "Sleep"})
    assert count_paths("ali") == before


def test_an_archived_name_is_refused_and_offered_back(client: TestClient) -> None:
    custom(client, "قراءة")
    categories.archive_category("ali", "قراءة")
    before = count_paths("ali")
    response = custom(client, "قراءة")
    assert count_paths("ali") == before
    assert "/categories/restore" in response.text  # the "restore it" button


def test_the_core_refuses_too_without_the_web(client: TestClient) -> None:
    """The check lives in core/categories, so any interface (CLI too) gets it."""
    categories.add_template("ali", "Sleep")
    with pytest.raises(categories.CategoryError):
        categories.add_custom_category("ali", "نوم", [Field("h", "number", None, "الساعات")])


# ---------------- 2. goal values ----------------


@pytest.mark.parametrize("bad", ["-5", "0", "abc", "1e3", "", "  "])
def test_a_goal_that_is_not_a_positive_number_sets_nothing(client: TestClient, bad: str) -> None:
    """Empty is special: it REMOVES the goal (on purpose). Here there was none anyway."""
    set_goal(client, "Study", bad)
    assert categories.get_category("ali", "Study").goal is None


def test_an_empty_goal_removes_the_one_there_is(client: TestClient) -> None:
    set_goal(client, "Study", "60")
    set_goal(client, "Study", "")
    assert categories.get_category("ali", "Study").goal is None


# (unit, template that has it, the limit for a day, the limit for a week)
LIMITS = [
    ("minutes", "Study", 720, 5040),
    ("hours", "Sleep", 12, 84),
    ("lessons", "Courses", 10, 50),
]


@pytest.mark.parametrize(("unit", "path", "day", "week"), LIMITS)
def test_the_limit_itself_is_allowed(
    client: TestClient, unit: str, path: str, day: int, week: int
) -> None:
    if path != "Study":
        categories.add_template("ali", path)
    field = "lessons" if unit == "lessons" else ""
    set_goal(client, path, str(day), "day", field)
    assert categories.get_category("ali", path).goal == day
    set_goal(client, path, str(week), "week", field)
    assert categories.get_category("ali", path).goal == week


@pytest.mark.parametrize(("unit", "path", "day", "week"), LIMITS)
def test_one_above_the_limit_is_refused(
    client: TestClient, unit: str, path: str, day: int, week: int
) -> None:
    if path != "Study":
        categories.add_template("ali", path)
    field = "lessons" if unit == "lessons" else ""
    set_goal(client, path, str(day + 1), "day", field)
    set_goal(client, path, str(week + 1), "week", field)
    assert categories.get_category("ali", path).goal is None


def test_a_custom_hours_field_gets_the_limits_of_hours(client: TestClient) -> None:
    """The bug: a custom "الساعات" field with no unit said "ساعة" but allowed 1,000,000."""
    custom(client, "نومي", label="الساعات")
    set_goal(client, "نومي", "13")
    assert categories.get_category("ali", "نومي").goal is None
    set_goal(client, "نومي", "8")
    assert categories.get_category("ali", "نومي").goal == 8


def test_an_unknown_period_is_refused(client: TestClient) -> None:
    set_goal(client, "Study", "60", "month")
    assert categories.get_category("ali", "Study").goal is None


# ---------------- 3. which field the goal counts ----------------


def two_number_fields() -> None:
    categories.add_custom_category(
        "ali",
        "قراءة",
        [
            Field("pages", "number", "pages", "الصفحات"),
            Field("minutes", "number", "minutes", "الوقت"),
        ],
    )


@pytest.mark.parametrize(
    "field",
    [
        "duration",  # a field of ANOTHER path (Study)
        "subject",  # Study's text field
        "../../etc",  # a made-up key
    ],
)
def test_a_field_that_is_not_this_paths_number_is_refused(client: TestClient, field: str) -> None:
    two_number_fields()
    set_goal(client, "قراءة", "30", "day", field)
    assert categories.get_category("ali", "قراءة").goal is None


def test_a_field_of_this_path_is_accepted(client: TestClient) -> None:
    two_number_fields()
    set_goal(client, "قراءة", "30", "day", "minutes")
    path = categories.get_category("ali", "قراءة")
    assert (path.goal, path.goal_field) == (30, "minutes")


# ---------------- 4. one user can't touch another's paths ----------------


@pytest.fixture
def sara_has_water() -> None:
    """A second user, with her own path and goal."""
    new_account("sara", PASSWORD)
    categories.add_template("sara", "Water")
    categories.set_daily_goal("sara", "Water", "8")


@pytest.mark.usefixtures("sara_has_water")
def test_i_cannot_change_someone_elses_goal(client: TestClient) -> None:
    set_goal(client, "Water", "1")
    client.post("/today/goal", data={"_category": "Water", "goal": "1"})
    assert categories.get_category("sara", "Water").goal == 8


@pytest.mark.usefixtures("sara_has_water")
def test_i_cannot_archive_someone_elses_path(client: TestClient) -> None:
    client.post("/categories/archive", data={"name": "Water"})
    assert categories.get_category("sara", "Water").archived is False


@pytest.mark.usefixtures("sara_has_water")
def test_i_cannot_log_into_someone_elses_path(client: TestClient) -> None:
    client.post("/today/log", data={"_category": "Water", "cups": "3"})
    assert entries.list_entries("sara") == []


@pytest.mark.usefixtures("sara_has_water")
def test_her_names_dont_block_mine(client: TestClient) -> None:
    """Names are unique PER USER: sara's Water doesn't stop ali from having one."""
    client.post("/categories/templates", data={"name": "Water"})
    assert categories.get_category("ali", "Water").name == "Water"


# ---------------- 5. no CSRF token, no change ----------------


@pytest.mark.parametrize(
    ("url", "data"),
    [
        ("/categories/custom", {"name": "قراءة", "field_label": "كتب", "field_type": "number"}),
        ("/categories/goal", {"name": "Study", "goal": "60"}),
        ("/categories/templates", {"name": "Sleep"}),
        ("/categories/archive", {"name": "Study"}),
        ("/today/goal", {"_category": "Study", "goal": "60"}),
        ("/today/log", {"_category": "Study", "duration": "30"}),
    ],
)
def test_without_the_csrf_token_nothing_changes(client: TestClient, url: str, data: dict) -> None:
    del client.headers[csrf.HEADER]
    paths_before = count_paths("ali")
    response = client.post(url, data=data)
    assert response.status_code == 403
    study = categories.get_category("ali", "Study", include_archived=True)
    assert (study.goal, study.archived) == (None, False)
    assert count_paths("ali") == paths_before
    assert entries.list_entries("ali") == []


def test_a_token_from_another_session_is_refused(client: TestClient) -> None:
    """A token is tied to its own session: sara's can't be used in ali's browser."""
    new_account("sara", PASSWORD)
    sara = make_client()
    log_in(sara, "sara")
    client.headers[csrf.HEADER] = sara.headers[csrf.HEADER]
    assert set_goal(client, "Study", "60").status_code == 403


# ---------------- 6. sleep past midnight (what the code does TODAY) ----------------
#
# An entry has a DATE, no time. The date is "today" in the user's time zone at the
# moment of logging (or a past day the user picks). So the rule "a night counts for
# the day you woke up" holds when you log in the morning, which the Sleep window asks
# for. These tests pin that behavior; they don't change it.

FRIDAY_0730_RIYADH = datetime(2026, 12, 18, 4, 30, tzinfo=UTC)  # 07:30 in Riyadh
THURSDAY_2330_RIYADH = datetime(2026, 12, 17, 20, 30, tzinfo=UTC)  # 23:30 in Riyadh


def test_sleep_logged_in_the_morning_counts_for_the_wake_up_day(client: TestClient) -> None:
    """Slept Thursday night, woke Friday, logged at 07:30: it is Friday's sleep."""
    categories.add_template("ali", "Sleep")
    saved = entries.add_entry("ali", "Sleep", {"hours": "7"}, now=FRIDAY_0730_RIYADH)
    assert saved.date.isoformat() == "2026-12-18"


def test_sleep_logged_before_bed_counts_for_that_evening(client: TestClient) -> None:
    """The code doesn't know when you slept: logged at 23:30 Thursday, it is Thursday's.
    That's why the Sleep window says "log it on the day you woke up"."""
    categories.add_template("ali", "Sleep")
    saved = entries.add_entry("ali", "Sleep", {"hours": "7"}, now=THURSDAY_2330_RIYADH)
    assert saved.date.isoformat() == "2026-12-17"


def test_the_day_follows_the_users_time_zone(client: TestClient) -> None:
    """At 23:30 in Riyadh it is still 20:30 in London: same moment, different "today"."""
    assert entries.today("ali", THURSDAY_2330_RIYADH).isoformat() == "2026-12-17"
    assert entries.today("ali", FRIDAY_0730_RIYADH).isoformat() == "2026-12-18"
