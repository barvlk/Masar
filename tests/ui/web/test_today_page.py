"""Tests for the Today page: real paths, real entries, the quick log, the week, the quote."""

import re
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from support.cli_session import PASSWORD
from support.users import new_account
from support.web_client import make_client, plain, use_appearance

from tracker.core import categories, entries
from tracker.ui.web import labels
from tracker.ui.web.appearance import Appearance
from tracker.ui.web.routes.today import card_id
from tracker.ui.web.templating import STATIC_DIR

STUDY = {"_category": "Study"}


def log(client: TestClient, **values: str):
    """Post the quick log for Study (ali's path) with the given field values."""
    return client.post("/today/log", data={**STUDY, **values})


# ---------------- the page ----------------


def test_today_is_the_home_page(client: TestClient) -> None:
    assert client.get("/", follow_redirects=False).headers["location"] == "/today"
    html = client.get("/today").text
    assert 'href="/today" aria-current="page"' in html


def test_today_needs_login() -> None:
    assert make_client().get("/today", follow_redirects=False).status_code == 303


def test_my_real_paths_are_shown(client: TestClient) -> None:
    categories.add_template("ali", "Water")
    html = client.get("/today").text
    assert "مذاكرة" in html
    assert "شرب الماء" in html


def test_archived_paths_are_not_shown(client: TestClient) -> None:
    categories.archive_category("ali", "Study")
    html = client.get("/today").text
    assert "مذاكرة" not in html
    assert "ما عندك مسارات للحين" in html  # the empty state, with a way to add one
    assert 'href="/categories"' in html


def test_a_quote_of_the_day(client: TestClient) -> None:
    assert 'id="quote"' in client.get("/today").text


def test_tapping_the_quote_loads_another(client: TestClient) -> None:
    first = client.get("/today/quote", params={"n": 0}).text
    second = client.get("/today/quote", params={"n": 1}).text
    assert first != second
    assert 'hx-get="/today/quote?n=1"' in first
    assert "<html" not in first  # a fragment, swapped into the page


def test_quote_number_must_be_a_number(client: TestClient) -> None:
    """Refused with 400, not FastAPI's usual 422: in Masar 422 means "a form came back
    with messages", which HTMX swaps into the page (errors.validation_error_handler)."""
    response = client.get("/today/quote", params={"n": "abc"})
    assert response.status_code == 400
    assert "ما قدرنا نكمل الطلب" in response.text  # a short text, never FastAPI's JSON


# ---------------- the week, from real entries ----------------


def test_week_counts_my_real_days(client: TestClient) -> None:
    today = entries.today("ali")
    entries.add_entry("ali", "Study", {"duration": "30"})
    html = client.get("/today").text
    logged_days = 1
    if today.weekday() != 6:  # not Sunday: yesterday is in this week too
        entries.add_entry("ali", "Study", {"duration": "30"}, today - timedelta(days=1))
        logged_days = 2
        html = client.get("/today").text
    assert f"{logged_days} من 7 أيام" in html


def test_entries_of_archived_paths_do_not_light_the_week(client: TestClient) -> None:
    entries.add_entry("ali", "Study", {"duration": "30"})
    categories.archive_category("ali", "Study")
    assert "0 من 7 أيام" in client.get("/today").text


# ---------------- quick log ----------------


def test_log_window_shows_presets_for_the_main_field(client: TestClient) -> None:
    html = client.get("/today/log", params={"category": "Study"}).text
    for minutes in ("15", "30", "45", "60", "90"):
        assert f'value="{minutes}"' in html
    assert "رقم آخر" in html
    assert 'name="_category" value="Study"' in html
    assert "<html" not in html


def test_log_window_fills_in_the_last_subject(client: TestClient) -> None:
    entries.add_entry("ali", "Study", {"subject": "رياضيات", "duration": "60"})
    assert 'value="رياضيات"' in client.get("/today/log", params={"category": "Study"}).text


def test_two_taps_save_a_real_entry(client: TestClient) -> None:
    """Pick 45, press save: a real entry, the card says 45 minutes, the week lights up."""
    response = log(client, duration="45")
    assert response.status_code == 200
    assert response.headers["HX-Trigger"] == "log-saved"
    assert f'id="{card_id("Study")}"' in response.text
    assert "اليوم: 45 دقيقة" in response.text
    assert 'id="week-path"' in response.text and 'hx-swap-oob="true"' in response.text
    assert 'hx-swap-oob="beforeend:#toasts"' in response.text
    saved = entries.list_entries("ali", "Study")
    assert [entry.values["duration"] for entry in saved] == [45.0]


def test_card_adds_up_todays_sessions(client: TestClient) -> None:
    log(client, duration="30")
    assert "اليوم: 75 دقيقة" in log(client, duration="45").text


def test_other_number_and_arabic_digits(client: TestClient) -> None:
    assert "اليوم: 25 دقيقة" in log(client, duration="other", duration__other="٢٥").text


def test_streak_shows_after_logging(client: TestClient) -> None:
    entries.add_entry("ali", "Study", {"duration": "30"}, entries.today("ali") - timedelta(days=1))
    assert "سلسلة يومين" in log(client, duration="30").text


def test_empty_save_comes_back_into_the_window(client: TestClient) -> None:
    response = client.post("/today/log", data=STUDY)
    assert response.headers["HX-Retarget"] == "#log-dialog-body"
    assert "HX-Trigger" not in response.headers
    assert labels.t("quicklog.need_value", "ar") in response.text
    assert entries.list_entries("ali") == []


def test_bad_value_names_the_field_and_keeps_what_was_typed(client: TestClient) -> None:
    response = log(client, duration="other", duration__other="abc", subject="فيزياء")
    assert "المدة: اكتب رقم أكبر من 0 وحتى 1,440 دقيقة" in response.text
    assert 'value="abc"' in response.text
    assert 'value="فيزياء"' in response.text


def test_typed_text_is_escaped(client: TestClient) -> None:
    response = log(client, duration="other", duration__other="x", subject="<script>x</script>")
    assert "<script>x</script>" not in response.text


def test_custom_arabic_path_works_end_to_end(client: TestClient) -> None:
    fields = categories.fields_from_labels([("الصفحات", "number", "صفحة")])
    categories.add_custom_category("ali", "قراءتي", fields)
    html = client.get("/today").text
    assert "قراءتي" in html
    assert re.search(r"/today/log\?category=%D9%82", html)  # the Arabic name, URL-encoded
    response = client.post("/today/log", data={"_category": "قراءتي", "field_1": "20"})
    # A unit the user typed is shown safely, with the field name (bug 6).
    assert "اليوم، الصفحات: 20" in plain(response.text)


# ---------------- safety ----------------


@pytest.mark.parametrize("name", ["Nope", "../../etc", ""])
def test_unknown_path_is_404(client: TestClient, name: str) -> None:
    assert client.get("/today/log", params={"category": name}).status_code == 404
    assert client.post("/today/log", data={"_category": name, "duration": "5"}).status_code == 404


def test_i_cannot_log_into_someone_elses_path(client: TestClient) -> None:
    new_account("sara", PASSWORD)
    categories.add_template("sara", "Water")
    assert client.post("/today/log", data={"_category": "Water", "cups": "3"}).status_code == 404
    assert entries.list_entries("sara") == []


def test_archived_path_cannot_be_logged(client: TestClient) -> None:
    categories.archive_category("ali", "Study")
    assert log(client, duration="30").status_code == 404


def test_logging_needs_the_csrf_token(client: TestClient) -> None:
    del client.headers["X-CSRF-Token"]
    assert log(client, duration="30").status_code == 403


# ---------------- English ----------------


def test_today_in_english(client: TestClient) -> None:
    use_appearance(client, Appearance(language="en"))
    html = client.get("/today").text
    assert "Your week" in html
    assert "My paths" in html
    assert "Study" in html
    assert "Today: 45 min" in log(client, duration="45").text


# ---------------- bug 1: today's entries (see, edit, delete) ----------------


def add(minutes: str = "45", **extra: str):
    """A real Study entry for ali, today."""
    return entries.add_entry("ali", "Study", {"duration": minutes, **extra})


def test_card_opens_todays_entries(client: TestClient) -> None:
    add()
    html = client.get("/today").text
    assert "/today/entries?category=Study" in html
    assert "تسجيلات اليوم" in html


def test_list_shows_each_entry_with_edit_and_delete(client: TestClient) -> None:
    entry = add("45", subject="رياضيات")
    html = plain(client.get("/today/entries", params={"category": "Study"}).text)
    assert "المادة: رياضيات · المدة: 45 دقيقة" in html  # the path's field order
    assert f"/today/entries/{entry.entry_id}/edit" in html
    assert f"/today/entries/{entry.entry_id}/delete" in html
    assert "hx-confirm=" in html  # delete asks first


def test_list_of_yesterday_entries_is_not_today(client: TestClient) -> None:
    entries.add_entry("ali", "Study", {"duration": "30"}, entries.today("ali") - timedelta(days=1))
    assert "ما فيه تسجيلات اليوم" in client.get("/today/entries?category=Study").text


def test_edit_window_starts_with_the_entry_values(client: TestClient) -> None:
    entry = add("37", subject="فيزياء")
    html = client.get(f"/today/entries/{entry.entry_id}/edit").text
    assert re.search(r'value="other"\s+checked', html)  # 37 isn't a preset: "other"
    assert 'value="37"' in html
    assert 'value="فيزياء"' in html
    assert f'hx-post="/today/entries/{entry.entry_id}/edit"' in html
    assert 'name="_category"' not in html


def test_edit_saves_and_redraws_card_and_week(client: TestClient) -> None:
    entry = add("45", subject="رياضيات")
    response = client.post(f"/today/entries/{entry.entry_id}/edit", data={"duration": "60"})
    assert "المدة: 60 دقيقة" in plain(response.text)  # the list
    assert "اليوم: 60 دقيقة" in response.text  # the card, out of band
    assert 'id="week-path"' in response.text
    assert "انحفظ التعديل" in response.text
    # The subject was emptied in the form, so it is removed from the entry.
    assert entries.get_entry("ali", entry.entry_id).values == {"duration": 60.0}


def test_edit_with_nothing_left_is_refused(client: TestClient) -> None:
    entry = add("45")
    response = client.post(f"/today/entries/{entry.entry_id}/edit", data={})
    assert labels.t("quicklog.need_value", "ar") in response.text
    assert entries.get_entry("ali", entry.entry_id).values == {"duration": 45.0}


def test_delete_removes_and_redraws(client: TestClient) -> None:
    entry = add("45")
    response = client.post(f"/today/entries/{entry.entry_id}/delete")
    assert "ما فيه تسجيلات اليوم" in response.text
    assert "ما سجّلت اليوم" in response.text  # the card, back to empty
    assert "0 من 7 أيام" in response.text  # the week, out of band
    assert entries.list_entries("ali") == []


@pytest.mark.parametrize("action", ["edit", "delete", "undo"])
def test_someone_elses_entry_is_404_and_untouched(client: TestClient, action: str) -> None:
    """Security: an id from another user's data is unknown in mine."""
    new_account("sara", PASSWORD)
    categories.add_template("sara", "Study")
    theirs = entries.add_entry("sara", "Study", {"duration": "45"})
    assert client.get(f"/today/entries/{theirs.entry_id}/edit").status_code == 404
    response = client.post(f"/today/entries/{theirs.entry_id}/{action}", data={"duration": "1"})
    assert response.status_code == 404
    assert entries.get_entry("sara", theirs.entry_id).values == {"duration": 45.0}


def test_entry_of_an_archived_path_cannot_be_changed(client: TestClient) -> None:
    entry = add("45")
    categories.archive_category("ali", "Study")
    assert client.post(f"/today/entries/{entry.entry_id}/delete").status_code == 404
    assert entries.get_entry("ali", entry.entry_id)


@pytest.mark.parametrize("action", ["edit", "delete"])
def test_edit_and_delete_need_the_csrf_token(client: TestClient, action: str) -> None:
    entry = add("45")
    del client.headers["X-CSRF-Token"]
    response = client.post(f"/today/entries/{entry.entry_id}/{action}", data={"duration": "1"})
    assert response.status_code == 403
    assert entries.get_entry("ali", entry.entry_id).values == {"duration": 45.0}


# ---------------- bug 2: save waits for a value ----------------


def test_save_starts_disabled_when_adding(client: TestClient) -> None:
    html = client.get("/today/log", params={"category": "Study"}).text
    assert 'data-needs-value="main"' in html
    assert re.search(r"data-save\s+disabled>", html)


def test_save_starts_enabled_when_editing(client: TestClient) -> None:
    entry = add("45")
    html = client.get(f"/today/entries/{entry.entry_id}/edit").text
    assert 'data-needs-value="any"' in html
    assert not re.search(r"data-save\s+disabled>", html)


def test_empty_save_message_sits_under_the_field(client: TestClient) -> None:
    html = client.post("/today/log", data=STUDY).text
    assert 'class="form-error field-error"' in html
    assert html.index("quick-log__main") < html.index("field-error")


# ---------------- bug 5: pages that aren't built yet ----------------


def test_unbuilt_pages_are_marked_soon_and_not_links(client: TestClient) -> None:
    html = client.get("/today").text
    assert 'href="#"' not in html
    assert html.count('aria-disabled="true"') == 1  # friends (reports is built: R1)
    assert html.count("قريبًا") == 1
    for built in ("/today", "/categories", "/library", "/reports", "/settings"):
        assert f'href="{built}"' in html


# ---------------- bug 7: numbers read left to right ----------------


def test_number_boxes_are_left_to_right(client: TestClient, anon: TestClient) -> None:
    """On an Arabic page, "-3" showed as "3-". Every number box is dir="ltr"."""
    pages = [
        client.get("/today/log", params={"category": "Study"}).text,
        anon.get("/signup").text,
    ]
    for html in pages:
        for box in re.findall(r"<input[^>]*inputmode=[^>]*>", html):
            assert 'dir="ltr"' in box, box


# ---------------- daily goals ----------------


def test_without_a_goal_the_card_offers_to_set_one(client: TestClient) -> None:
    html = client.get("/today").text
    assert "حدد هدف" in html
    assert "<progress" not in html


def test_goal_progress_on_the_card(client: TestClient) -> None:
    categories.set_daily_goal("ali", "Study", "120")
    html = log(client, duration="45").text
    assert '<progress class="goal__bar" value="45.0" max="120.0">' in html
    # A 120-minute goal is said in hours; what's done keeps its own unit.
    assert "45 دقيقة من ساعتين" in html
    assert "حققت هدف اليوم" not in html


def test_goal_reached_after_several_sessions(client: TestClient) -> None:
    categories.set_daily_goal("ali", "Study", "120")
    log(client, duration="60")
    html = log(client, duration="60").text
    assert "goal--reached" in html
    assert "حققت هدف اليوم · ساعتين من ساعتين" in html


def test_old_goal_question_disappears_once_there_is_a_goal(anon: TestClient) -> None:
    """An account made before goals still has the manual question; a goal replaces it."""
    from support.old_study import add_study_with_yes_no
    from support.web_client import log_in

    new_account("omar", PASSWORD)
    add_study_with_yes_no("omar")
    log_in(anon, "omar")
    assert 'name="goal_met"' in anon.get("/today/log?category=Study").text
    categories.set_daily_goal("omar", "Study", "60")
    assert 'name="goal_met"' not in anon.get("/today/log?category=Study").text


def test_new_study_has_no_goal_question(client: TestClient) -> None:
    assert 'name="goal_met"' not in client.get("/today/log?category=Study").text


# ---------------- improvement 2: undo in the "saved" toast ----------------


def test_saved_toast_offers_undo_for_the_new_entry(client: TestClient) -> None:
    html = log(client, duration="45").text
    [saved] = entries.list_entries("ali")
    assert f'hx-post="/today/entries/{saved.entry_id}/undo"' in html
    assert f'hx-target="#{card_id("Study")}"' in html
    assert "toast--action" in html  # stays longer, so there is time to press it


def test_undo_deletes_the_entry_and_redraws(client: TestClient) -> None:
    log(client, duration="45")
    [saved] = entries.list_entries("ali")
    response = client.post(f"/today/entries/{saved.entry_id}/undo")
    assert entries.list_entries("ali") == []
    assert "ما سجّلت اليوم" in response.text  # the card
    assert "0 من 7 أيام" in response.text  # the week, out of band
    assert "اتلغى التسجيل" in response.text  # the new toast
    assert "/undo" not in response.text  # no "undo the undo"


def test_undo_only_touches_my_own_entries(client: TestClient) -> None:
    new_account("sara", PASSWORD)
    categories.add_template("sara", "Study")
    theirs = entries.add_entry("sara", "Study", {"duration": "45"})
    assert client.post(f"/today/entries/{theirs.entry_id}/undo").status_code == 404
    assert entries.get_entry("sara", theirs.entry_id)


def test_undo_needs_the_csrf_token(client: TestClient) -> None:
    log(client, duration="45")
    [saved] = entries.list_entries("ali")
    del client.headers["X-CSRF-Token"]
    assert client.post(f"/today/entries/{saved.entry_id}/undo").status_code == 403
    assert entries.list_entries("ali") == [saved]


def test_other_toasts_have_no_undo(client: TestClient) -> None:
    """Only a fresh quick log can be undone; settings and edits just say "saved"."""
    html = client.post("/settings/appearance", data={"theme": "light"}).text
    assert "toast__undo" not in html


# ---------------- improvement 3: preset buttons from my own entries ----------------


def test_buttons_learn_my_usual_durations(client: TestClient) -> None:
    for _ in range(5):
        add("40")
    html = client.get("/today/log", params={"category": "Study"}).text
    assert 'value="40"' in html  # my usual 40 minutes is a button now
    assert "40 دقيقة" in html


def test_new_users_get_the_usual_buttons(client: TestClient) -> None:
    html = client.get("/today/log", params={"category": "Study"}).text
    assert 'value="40"' not in html
    assert 'value="45"' in html


def test_editing_my_usual_value_shows_its_button(client: TestClient) -> None:
    """40 is a personal button now, so editing a 40 shows that button, not "other"."""
    for _ in range(5):
        add("40")
    entry = entries.list_entries("ali")[0]
    html = client.get(f"/today/entries/{entry.entry_id}/edit").text
    assert re.search(r'value="40"\s+checked', html)
    assert not re.search(r'value="other"\s+checked', html)


# ---------------- a daily goal, set from the Today page ----------------


def test_set_a_goal_opens_a_window_from_the_card(client: TestClient) -> None:
    html = client.get("/today").text
    assert "/today/goal?category=Study" in html
    window = plain(client.get("/today/goal", params={"category": "Study"}).text)
    assert "الهدف: مذاكرة" in window
    assert 'name="goal"' in window and 'dir="ltr"' in window


def test_saving_a_goal_redraws_the_card(client: TestClient) -> None:
    add("45")
    response = client.post("/today/goal", data={"_category": "Study", "goal": "120"})
    assert response.headers["HX-Trigger"] == "close-dialog"
    assert "45 دقيقة من ساعتين" in response.text
    assert "انحفظ الهدف" in response.text
    assert categories.get_category("ali", "Study").goal == 120.0


def test_goal_window_shows_the_current_goal_and_can_remove_it(client: TestClient) -> None:
    categories.set_daily_goal("ali", "Study", "90")
    window = client.get("/today/goal", params={"category": "Study"}).text
    assert 'value="90"' in window
    assert "شيل الهدف" in window
    client.post("/today/goal", data={"_category": "Study", "goal": ""})
    assert categories.get_category("ali", "Study").goal is None


def test_bad_goal_comes_back_into_the_window(client: TestClient) -> None:
    response = client.post("/today/goal", data={"_category": "Study", "goal": "-3"})
    assert response.headers["HX-Retarget"] == "#log-dialog-body"
    assert "الهدف لازم يكون أكبر من 0 وبحد أقصى 720 دقيقة باليوم" in response.text
    assert 'value="-3"' in response.text  # what was typed is kept


def test_goal_of_someone_elses_path_is_404(client: TestClient) -> None:
    new_account("sara", PASSWORD)
    categories.add_template("sara", "Water")
    assert client.post("/today/goal", data={"_category": "Water", "goal": "8"}).status_code == 404
    assert categories.get_category("sara", "Water").goal is None


def test_goal_from_today_needs_the_csrf_token(client: TestClient) -> None:
    del client.headers["X-CSRF-Token"]
    response = client.post("/today/goal", data={"_category": "Study", "goal": "60"})
    assert response.status_code == 403


# ---------------- improvement 4: this week's line on the card ----------------


def test_week_total_on_the_card(client: TestClient) -> None:
    add("120")
    add("120")
    assert "الأسبوع: 4 ساعات" in client.get("/today").text


def test_no_week_line_before_any_entry(client: TestClient) -> None:
    assert "الأسبوع:" not in client.get("/today").text


def test_week_line_for_a_path_without_a_number_counts_days(client: TestClient) -> None:
    fields = categories.fields_from_labels([("المزاج", "scale", None)])
    categories.add_custom_category("ali", "مزاجي", fields)
    entries.add_entry("ali", "مزاجي", {"field_1": "4"})
    assert "الأسبوع: يوم واحد" in client.get("/today").text


# ---------------- improvement 6: the quote, for screen readers ----------------


def test_quote_says_what_pressing_does_without_hiding_the_quote(client: TestClient) -> None:
    html = client.get("/today/quote", params={"n": 0}).text
    assert '<span class="visually-hidden"> · اقتباس جديد</span>' in html
    assert "aria-label" not in html  # it would REPLACE the quote for screen readers
    assert 'class="quote__text"' in html


# ---------------- improvement 7: nothing jumps, nothing covers the cards ----------------


def _css_block(css: str, selector: str) -> str:
    start = css.index(f"\n{selector} {{") + 1
    return css[start : css.index("}", start)]


def test_window_grows_downward_and_keeps_scrollbar_space() -> None:
    from tracker.ui.web.templating import STATIC_DIR

    css = (STATIC_DIR / "css" / "components.css").read_text(encoding="utf-8")
    sheet = _css_block(css, ".sheet")
    assert "margin-block: 8vh auto" in sheet  # anchored near the top, not centered
    assert "scrollbar-gutter: stable" in sheet


def test_toasts_sit_at_the_top() -> None:
    from tracker.ui.web.templating import STATIC_DIR

    css = (STATIC_DIR / "css" / "components.css").read_text(encoding="utf-8")
    toasts = _css_block(css, ".toasts")
    assert "inset-block-start" in toasts and "inset-block-end" not in toasts


# ---------------- limits per unit (core/units.py) ----------------


def log_sleep(client: TestClient, hours: str):
    return client.post(
        "/today/log", data={"_category": "Sleep", "hours": "other", "hours__other": hours}
    )


@pytest.mark.parametrize(
    ("hours", "saved"),
    [("-1", False), ("0", False), ("24", True), ("24.5", False), ("abc", False), ("7.5", True)],
)
def test_sleep_hours_follow_the_hours_limit(client: TestClient, hours: str, saved: bool) -> None:
    """The bugs: 30 hours (and 0 hours) of sleep were accepted. Now above 0 up to 24."""
    categories.add_template("ali", "Sleep")
    response = log_sleep(client, hours)
    assert bool(entries.list_entries("ali", "Sleep")) is saved
    if not saved:
        assert "اكتب رقم أكبر من 0 وحتى 24 ساعة" in response.text
        assert response.headers["HX-Retarget"] == "#log-dialog-body"


def test_the_day_s_total_can_t_pass_24_hours(client: TestClient) -> None:
    """20 hours, then another 10 the same day: the second one is refused, with numbers."""
    categories.add_template("ali", "Sleep")
    log_sleep(client, "20")
    response = log_sleep(client, "10")
    assert "بيصير 30 ساعة" in response.text
    assert "أكثر من 24" in response.text
    assert "مسجّل قبل: 20" in response.text
    assert len(entries.list_entries("ali", "Sleep")) == 1
    log_sleep(client, "4")  # 20 + 4 = 24 exactly: fine
    assert len(entries.list_entries("ali", "Sleep")) == 2


def test_editing_doesn_t_count_the_old_value_twice(client: TestClient) -> None:
    """An entry of 20 hours changed to 22: the day has 22, not 42."""
    categories.add_template("ali", "Sleep")
    log_sleep(client, "20")
    entry = entries.list_entries("ali", "Sleep")[0]
    client.post(
        f"/today/entries/{entry.entry_id}/edit", data={"hours": "other", "hours__other": "22"}
    )
    assert entries.get_entry("ali", entry.entry_id).values["hours"] == 22


def test_the_box_shows_the_range_before_a_mistake(client: TestClient) -> None:
    categories.add_template("ali", "Sleep")
    html = client.get("/today/log", params={"category": "Sleep"}).text
    assert "(أكبر من 0 وحتى 24)" in html


def test_the_sleep_goal_window_suggests_hours(client: TestClient) -> None:
    categories.add_template("ali", "Sleep")
    html = client.get("/today/goal", params={"category": "Sleep"}).text
    assert 'placeholder="8"' in html
    assert 'placeholder="120"' not in html


def test_zero_minutes_of_study_is_not_saved_and_not_a_streak(client: TestClient) -> None:
    """The bug: 0 minutes counted the day in the streak and in "your week"."""
    response = log(client, duration="other", duration__other="0")
    assert "أكبر من 0" in response.text
    assert entries.list_entries("ali", "Study") == []


def test_water_cups_must_be_above_zero_too(client: TestClient) -> None:
    categories.add_template("ali", "Water")
    assert "(أكبر من 0 وحتى 50)" in client.get("/today/log", params={"category": "Water"}).text


# ---------------- batch 3: arrows, number keypad, weekday names ----------------


def test_every_number_box_opens_the_number_keypad(client: TestClient) -> None:
    """inputmode="decimal": a phone shows digits and a point, not letters."""
    html = client.get("/today/log", params={"category": "Study"}).text
    other = re.search(r'<input[^>]*name="duration__other"[^>]*>', html)
    assert other is not None
    assert 'inputmode="decimal"' in other.group(0)
    goal = client.get("/today/goal", params={"category": "Study"}).text
    assert re.search(r'<input[^>]*name="goal"[^>]*inputmode="decimal"', goal)


def test_the_more_arrow_is_ours_and_follows_the_reading_direction(client: TestClient) -> None:
    html = client.get("/today/log", params={"category": "Study"}).text
    summary = html[html.index('<summary class="more__toggle">') :]
    assert summary.index("<svg") < summary.index("</summary>")  # our chevron, not the ▶
    css = (STATIC_DIR / "css" / "components.css").read_text(encoding="utf-8")
    assert '[dir="rtl"] .more__toggle .icon' in css
    assert "scaleX(-1)" in css
    assert ".more[open] > .more__toggle .icon" in css


def test_one_back_icon_for_both_languages(client: TestClient) -> None:
    """The same icon in Arabic and English; CSS mirrors it on an Arabic page."""
    log(client, duration="45")
    entry = entries.list_entries("ali", "Study")[0]
    arabic = client.get(f"/today/entries/{entry.entry_id}/edit").text
    english = (
        use_appearance(client, Appearance(language="en"))
        .get(f"/today/entries/{entry.entry_id}/edit")
        .text
    )
    for html in (arabic, english):
        assert "btn--back" in html
    left = (STATIC_DIR / "icons" / "chevron-left.svg").read_text(encoding="utf-8")
    path = re.search(r'<path d="([^"]+)"', left).group(1)
    assert path in arabic and path in english


# ---------------- forms that work without HTMX (item 3) ----------------


@pytest.mark.parametrize(
    ("page", "action"),
    [
        ("/today/log?category=Study", "/today/log"),
        ("/today/goal?category=Study", "/today/goal"),
    ],
)
def test_today_forms_post_with_the_token_even_without_htmx(
    client: TestClient, page: str, action: str
) -> None:
    html = client.get(page).text
    form = html[html.index("<form") : html.index(">", html.index("<form"))]
    assert 'method="post"' in form and f'action="{action}"' in form
    assert 'name="csrf_token"' in html


def test_a_plain_post_saves_and_goes_back_to_today(client: TestClient) -> None:
    """HTMX didn't load: the browser posts the form itself, and gets the full page back."""
    del client.headers["HX-Request"]
    response = client.post("/today/log", data={**STUDY, "duration": "45"}, follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"] == "/today"
    assert len(entries.list_entries("ali")) == 1


def test_a_plain_post_still_needs_the_csrf_token(client: TestClient) -> None:
    del client.headers["HX-Request"]
    del client.headers["X-CSRF-Token"]
    response = client.post("/today/log", data={**STUDY, "duration": "45"})
    assert response.status_code == 403
    assert entries.list_entries("ali") == []


# ---------------- weekly goals and the goal's field, on the Today page ----------------


def test_goal_window_offers_daily_or_weekly_and_a_number_box(client: TestClient) -> None:
    window = client.get("/today/goal?category=Study").text
    assert 'name="period" id="goal-day" value="day"' in window
    assert 'name="period" id="goal-week" value="week"' in window
    # A text box with the number keypad; the server checks the limits (test_forms.py).
    box = window[window.index('name="goal"') - 80 : window.index('name="goal"') + 300]
    assert 'type="text"' in box and 'min="0.1"' in box and 'max="720"' in box
    assert 'step="any"' in box and 'inputmode="decimal"' in box


def test_a_weekly_goal_shows_this_weeks_progress(client: TestClient) -> None:
    response = client.post("/today/goal", data={**STUDY, "goal": "300", "period": "week"})
    assert response.status_code == 200
    html = log(client, duration="45").text
    assert "45 دقيقة من 5 ساعات هالأسبوع" in html


def test_a_weekly_goal_past_its_limit_comes_back_with_the_weekly_limit(client: TestClient) -> None:
    response = client.post("/today/goal", data={**STUDY, "goal": "20000", "period": "week"})
    assert "5,040 دقيقة بالأسبوع" in response.text
    assert "بالأسبوع" in response.text
    assert categories.get_category("ali", "Study").goal is None


def test_a_path_with_two_number_fields_asks_which_one(client: TestClient) -> None:
    from tracker.core.templates import Field

    categories.add_custom_category(
        "ali",
        "قراءة",
        [
            Field("pages", "number", "pages", "الصفحات"),
            Field("minutes", "number", "minutes", "الوقت"),
        ],
    )
    window = client.get("/today/goal?category=" + "قراءة").text
    assert '<select class="input" name="field"' in window
    assert 'value="minutes"' in window
    client.post("/today/goal", data={"_category": "قراءة", "goal": "30", "field": "minutes"})
    assert categories.get_category("ali", "قراءة").goal_field == "minutes"


# ---------------- the week, the card and sleep (items 4, 9, 10, 7) ----------------


def test_the_week_says_two_days_in_proper_arabic(client: TestClient) -> None:
    entries.add_entry("ali", "Study", {"duration": "30"}, entries.today("ali"))
    yesterday = entries.today("ali") - timedelta(days=1)
    from tracker.ui.web.week_view import week_start

    if yesterday >= week_start(entries.today("ali")):
        entries.add_entry("ali", "Study", {"duration": "30"}, yesterday)
        assert 'aria-label="سجّلت يومين من 7 هذا الأسبوع"' in client.get("/today").text
    else:  # today is the week's first day: only one day can be logged so far
        assert 'aria-label="سجّلت يوم واحد من 7 هذا الأسبوع"' in client.get("/today").text


def test_a_future_day_is_a_plain_faded_dot() -> None:
    css = (STATIC_DIR / "css" / "components.css").read_text(encoding="utf-8")
    rule = css[css.index(".sig-dot--future") :]
    rule = rule[: rule.index("}")]
    assert "opacity" in rule and "dasharray" not in rule


def test_the_card_button_has_a_name_that_says_what_it_opens(client: TestClient) -> None:
    html = client.get("/today").text
    assert 'aria-label="تسجيلات اليوم في مذاكرة: ' in html


def test_sleep_window_says_which_day_a_night_counts_for(client: TestClient) -> None:
    categories.add_template("ali", "Sleep")
    assert "سجّل نومك بيوم صحيانك" in client.get("/today/log?category=Sleep").text
    assert "سجّل نومك بيوم صحيانك" not in client.get("/today/log?category=Study").text
