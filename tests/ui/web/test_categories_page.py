"""Tests for the categories page: list, live search, templates, custom categories, archive."""

import re

import pytest
from fastapi.testclient import TestClient
from support.users import new_account
from support.web_client import make_client, plain, use_appearance

from tracker.core import categories, profile
from tracker.ui.web.appearance import Appearance

PASSWORD = "MySecret123"


def custom(client: TestClient, name: str, *rows: tuple[str, str, str]):
    """Post the custom-category form with (label, type, unit) rows."""
    data = {
        "name": name,
        "field_label": [row[0] for row in rows],
        "field_type": [row[1] for row in rows],
        "field_unit": [row[2] for row in rows],
    }
    return client.post("/categories/custom", data=data)


# ---------------- the page ----------------


def test_page_lists_my_categories_in_arabic(client: TestClient) -> None:
    html = plain(client.get("/categories").text)
    assert '<h3 class="tile__title">مذاكرة</h3>' in html  # ali has the Study template
    assert 'href="/categories" aria-current="page"' in html


def test_page_needs_login() -> None:
    assert make_client().get("/categories", follow_redirects=False).status_code == 303


def test_fields_are_shown_as_chips(client: TestClient) -> None:
    html = client.get("/categories").text
    for label in ("المدة", "المادة", "التركيز"):
        assert label in html


def test_empty_state_when_there_is_nothing(client: TestClient) -> None:
    categories.archive_category("ali", "Study")
    assert "ما عندك مسارات للحين" in client.get("/categories").text


# ---------------- gallery and live search ----------------


def test_suggestions_leave_out_what_i_have(client: TestClient) -> None:
    html = client.get("/categories/search", params={"q": ""}).text
    assert "مقترح لك" in html
    assert '"name": "Study"' not in html


def test_women_see_period_tracking_first(client: TestClient) -> None:
    profile.save_profile("ali", profile.Profile("علياء", 1999, "female"))
    html = client.get("/categories/search").text
    first = re.search(r'"name": "(\w+)"', html).group(1)
    assert first == "Period"


@pytest.mark.parametrize(
    ("query", "title"),
    [("قراءه", "قراءة"), ("دورتي الشهرية", "الدورة الشهرية"), ("ابي اشرب ماء", "شرب الماء")],
)
def test_live_search_finds_templates(client: TestClient, query: str, title: str) -> None:
    html = client.get("/categories/search", params={"q": query}).text
    assert "لقينا لك" in html
    assert f"<strong>{title}</strong>" in html


def test_no_template_offers_a_custom_category_with_that_name(client: TestClient) -> None:
    html = client.get("/categories/search", params={"q": "طبخ"}).text
    assert "ما عندنا قالب جاهز" in html
    assert "/categories/custom?name=%D8%B7%D8%A8%D8%AE" in html  # "طبخ", URL-encoded


def test_template_i_have_is_shown_but_disabled(client: TestClient) -> None:
    html = client.get("/categories/search", params={"q": "مذاكرة"}).text
    assert re.search(r"disabled\s+hx-post", html)
    assert "عندك" in html


def test_examples_in_the_page_are_neutral(client: TestClient) -> None:
    """The user asked: no period-tracking example in the placeholders."""
    page = client.get("/categories").text
    window = client.get("/categories/custom").text
    assert "دورتي" not in page
    assert "دورتي" not in window
    assert "الألم" not in window


def test_add_list_is_folded_by_default(client: TestClient) -> None:
    """One row until pressed, so it doesn't take space (the user's request)."""
    html = client.get("/categories").text
    assert '<details class="card add-category">' in html


def test_add_list_is_open_when_there_is_nothing_yet(client: TestClient) -> None:
    """A new user with no paths needs the suggestions right away."""
    categories.archive_category("ali", "Study")
    assert '<details class="card add-category" open>' in client.get("/categories").text


def test_add_list_stays_open_after_adding_from_it(client: TestClient) -> None:
    html = client.post("/categories/templates", data={"name": "Reading"}).text
    assert '<details class="card add-category" open>' in html


def test_add_list_closes_after_archiving(client: TestClient) -> None:
    client.post("/categories/templates", data={"name": "Reading"})
    html = client.post("/categories/archive", data={"name": "Reading"}).text
    assert '<details class="card add-category">' in html


# ---------------- adding ----------------


def test_add_template_in_one_tap(client: TestClient) -> None:
    response = client.post("/categories/templates", data={"name": "Reading"})
    html = plain(response.text)
    assert '<h3 class="tile__title">قراءة</h3>' in html
    assert "انضاف قراءة" in html  # the toast
    assert categories.get_category("ali", "Reading")


def test_adding_a_template_twice_shows_an_arabic_error(client: TestClient) -> None:
    response = client.post("/categories/templates", data={"name": "Study"})
    assert "عندك مسار اسمه مذاكرة." in response.text


def test_custom_window_is_filled_with_the_searched_name(client: TestClient) -> None:
    html = client.get("/categories/custom", params={"name": "دورتي"}).text
    assert 'value="دورتي"' in html
    assert 'name="field_label"' in html


def test_custom_category_with_arabic_fields(client: TestClient) -> None:
    response = custom(
        client,
        "دورتي الشهرية",
        ("الألم", "scale", "ignored"),
        ("عدد الحبوب", "number", "حبة"),
    )
    assert response.headers["HX-Trigger"] == "close-dialog"
    saved = categories.get_category("ali", "دورتي الشهرية")
    assert [(f.label, f.type, f.unit) for f in saved.fields] == [
        ("الألم", "scale", None),  # a unit is kept for numbers only
        ("عدد الحبوب", "number", "حبة"),
    ]


def test_row_without_a_name_gets_its_own_message(client: TestClient) -> None:
    """Bug 3: an empty field name used to say "a path needs 1-10 fields", which was wrong:
    the field is there, only its name is missing. Now the row itself says so."""
    response = custom(client, "قراءتي", ("الصفحات", "number", ""), ("", "text", ""))
    assert "اكتب اسم الحقل، أو شيل الحقل." in response.text
    assert "المسار يحتاج من 1 إلى" not in response.text  # not the "1-10 fields" message
    # The empty box (the 2nd row) is the red one, pointing at its own message.
    assert 'aria-invalid="true" aria-describedby="row-error-2"' in response.text
    assert 'id="row-error-2"' in response.text
    assert 'value="الصفحات"' in response.text  # the good row is kept as typed
    with pytest.raises(categories.CategoryError):
        categories.get_category("ali", "قراءتي")  # nothing was saved


def test_only_the_wrong_row_is_marked(client: TestClient) -> None:
    response = custom(client, "قراءتي", ("الصفحات", "number", ""), ("", "text", ""))
    assert response.text.count('aria-invalid="true"') == 1


def test_missing_path_name_is_marked_on_the_name(client: TestClient) -> None:
    response = custom(client, "", ("الألم", "scale", ""))
    assert response.headers["HX-Retarget"] == "#category-dialog-body"
    assert "اكتب اسم المسار." in response.text
    assert 'aria-describedby="name-error"' in response.text
    assert 'value="الألم"' in response.text  # what was typed is kept


def test_whole_path_problems_still_show_at_the_top(client: TestClient) -> None:
    """A duplicate name is about the path, not one box: it stays at the top."""
    response = custom(client, "Study", ("x", "text", ""))
    assert "عندك مسار اسمه مذاكرة." in response.text


def test_two_fields_with_one_name_are_refused(client: TestClient) -> None:
    response = custom(client, "صحة", ("الألم", "scale", ""), ("الألم", "text", ""))
    assert "فيه حقلين بنفس الاسم: الألم." in response.text


def test_category_name_is_escaped_everywhere(client: TestClient) -> None:
    custom(client, "<script>x</script>", ("a", "text", ""))
    html = client.get("/categories").text
    assert "<script>x</script>" not in html
    assert "&lt;script&gt;x&lt;/script&gt;" in html


# ---------------- archive / restore ----------------


def test_archive_then_restore(client: TestClient) -> None:
    archived = plain(client.post("/categories/archive", data={"name": "Study"}).text)
    assert "مذاكرة انتقل للأرشيف" in archived
    assert 'class="card archive"' in archived
    assert categories.list_categories("ali") == []

    restored = plain(client.post("/categories/restore", data={"name": "Study"}).text)
    assert "رجع مذاكرة" in restored
    assert [c.name for c in categories.list_categories("ali")] == ["Study"]


def test_archive_asks_first(client: TestClient) -> None:
    assert "hx-confirm=" in client.get("/categories").text


def test_unknown_category_is_404_and_reloads_the_page(client: TestClient) -> None:
    """Only an outdated page can name a path that is gone: HTMX reloads it."""
    response = client.post("/categories/archive", data={"name": "Nope"})
    assert response.status_code == 404
    assert response.headers["HX-Refresh"] == "true"


# ---------------- safety ----------------


def test_i_never_see_or_change_someone_elses_categories(client: TestClient) -> None:
    new_account("sara", PASSWORD)
    categories.add_template("sara", "Gym")
    assert "النادي</h3>" not in client.get("/categories").text
    client.post("/categories/archive", data={"name": "Gym"})
    assert [c.name for c in categories.list_categories("sara")] == ["Gym"]


@pytest.mark.parametrize(
    "path", ["/categories/templates", "/categories/custom", "/categories/archive"]
)
def test_changes_need_the_csrf_token(client: TestClient, path: str) -> None:
    del client.headers["X-CSRF-Token"]
    assert client.post(path, data={"name": "Reading"}).status_code == 403


# ---------------- English ----------------


def test_categories_page_in_english(client: TestClient) -> None:
    use_appearance(client, Appearance(language="en"))
    html = plain(client.get("/categories").text)
    assert '<h3 class="tile__title">Study</h3>' in html
    assert "Duration" in html  # the field chip, translated
    assert "Add a path" in html


def test_english_search_and_messages(client: TestClient) -> None:
    use_appearance(client, Appearance(language="en"))
    html = client.get("/categories/search", params={"q": "sleep"}).text
    assert "<strong>Sleep</strong>" in html
    added = client.post("/categories/templates", data={"name": "Study"}).text
    assert "You already have a path named Study." in added


# ---------------- daily goals ----------------


def test_tile_offers_a_daily_goal_for_number_paths(client: TestClient) -> None:
    html = client.get("/categories").text
    assert "بدون هدف" in html
    assert 'hx-post="/categories/goal"' in html


def test_set_a_goal(client: TestClient) -> None:
    response = client.post("/categories/goal", data={"name": "Study", "goal": "120"})
    # 120 minutes are said in hours, like the Today card (item 5).
    assert "الهدف: ساعتين باليوم" in response.text
    assert "انحفظ الهدف" in response.text
    assert categories.get_category("ali", "Study").goal == 120.0


def test_remove_a_goal(client: TestClient) -> None:
    categories.set_daily_goal("ali", "Study", "120")
    response = client.post("/categories/goal", data={"name": "Study", "goal": ""})
    assert "انشال الهدف" in response.text
    assert categories.get_category("ali", "Study").goal is None


def test_bad_goal_shows_an_arabic_message(client: TestClient) -> None:
    response = client.post("/categories/goal", data={"name": "Study", "goal": "-5"})
    assert "الهدف لازم يكون أكبر من 0 وبحد أقصى 720 دقيقة باليوم" in response.text


def test_a_sleep_goal_above_12_hours_is_refused(client: TestClient) -> None:
    categories.add_template("ali", "Sleep")
    response = client.post("/categories/goal", data={"name": "Sleep", "goal": "30"})
    assert "وبحد أقصى 12 ساعة باليوم" in response.text
    assert categories.get_category("ali", "Sleep").goal is None


def test_the_goal_example_follows_the_unit(client: TestClient) -> None:
    """The bug: Sleep's goal box suggested "120", copied from Study's minutes."""
    categories.add_template("ali", "Sleep")
    html = client.get("/categories").text
    assert 'placeholder="120"' in html  # Study: minutes
    assert 'placeholder="8"' in html  # Sleep: hours


def test_no_goal_line_for_a_path_without_a_number(client: TestClient) -> None:
    custom(client, "مزاجي", ("المزاج", "scale", ""))
    html = plain(client.get("/categories").text)
    tile = html[html.index("مزاجي</h3>") :]
    tile = tile[: tile.index("</article>")]
    assert "goal-editor" not in tile


def test_cannot_set_someone_elses_goal(client: TestClient) -> None:
    new_account("sara", PASSWORD)
    categories.add_template("sara", "Gym")
    client.post("/categories/goal", data={"name": "Gym", "goal": "60"})
    assert categories.get_category("sara", "Gym").goal is None


def test_goal_needs_the_csrf_token(client: TestClient) -> None:
    del client.headers["X-CSRF-Token"]
    assert client.post("/categories/goal", data={"name": "Study", "goal": "1"}).status_code == 403


# ---------------- same names, errors in place, the last field (fix batch 2) ----------------


def test_a_custom_path_can_t_take_a_template_s_arabic_name(client: TestClient) -> None:
    """The bug: "نوم" (custom) next to Sleep, which also shows as "نوم"."""
    categories.add_template("ali", "Sleep")
    response = custom(client, "  نوم ", ("الساعات", "number", "ساعة"))
    assert "عندك مسار اسمه" in response.text
    assert 'aria-invalid="true" aria-describedby="name-error"' in response.text  # next to the name
    assert [c.name for c in categories.list_categories("ali")].count("نوم") == 0


def test_a_template_can_t_join_a_custom_path_of_the_same_name(client: TestClient) -> None:
    custom(client, "نوم", ("الساعات", "number", "ساعة"))
    client.post("/categories/templates", data={"name": "Sleep"})
    assert "Sleep" not in [c.name for c in categories.list_categories("ali")]


@pytest.mark.parametrize("typed", ["study", " STUDY ", "مذاكرة", "  مذاكرة  "])
def test_same_name_ignores_spaces_case_and_language(client: TestClient, typed: str) -> None:
    response = custom(client, typed, ("x", "number", ""))
    assert "عندك مسار اسمه" in response.text


def test_extra_inner_spaces_are_the_same_name(client: TestClient) -> None:
    custom(client, "قراءة يومية", ("x", "number", ""))
    response = custom(client, "قراءة    يومية", ("x", "number", ""))
    assert "عندك مسار اسمه" in response.text


def test_search_for_a_name_i_have_offers_no_custom_button(client: TestClient) -> None:
    """Study is ali's: searching "مذاكرة" shows "you have it", not "make «مذاكرة»"."""
    html = plain(client.get("/categories/search", params={"q": "مذاكرة"}).text)
    assert "عندك مسار اسمه «مذاكرة»" in html
    assert "custom-cta" not in html
    other = client.get("/categories/search", params={"q": "رسم"}).text
    assert "custom-cta" in other


def test_a_goal_mistake_stays_in_its_tile_with_what_was_typed(client: TestClient) -> None:
    response = client.post("/categories/goal", data={"name": "Study", "goal": "5000"})
    html = response.text
    tile = html[html.index('value="Study"') :]
    tile = tile[: tile.index("</article>")]
    assert 'value="5000"' in tile  # what was typed stays
    assert 'aria-invalid="true"' in tile
    assert "وبحد أقصى 720 دقيقة" in tile
    assert '<p class="form-error" role="alert">' not in html  # not at the top any more
    start = html.rfind("<details", 0, html.index('value="Study"'))
    assert html[start : html.index(">", start)].endswith(" open")  # the fold stays open


def test_the_only_field_row_can_t_be_removed_and_isn_t_told_to(client: TestClient) -> None:
    response = custom(client, "قراءتي", ("", "number", ""))
    assert "اكتب اسم الحقل." in response.text
    assert "أو شيل الحقل" not in response.text
    assert "data-remove-field" in response.text
    row = response.text[response.text.index("data-remove-field") :]
    assert " disabled" in row[: row.index(">")]


def test_a_number_field_without_a_unit_names_itself(client: TestClient) -> None:
    """The bug: "الأسبوع: 2" and "باليوم" with nothing before it."""
    custom(client, "كتبي", ("كتب", "number", ""))
    html = client.get("/categories").text
    assert "<span data-goal-unit>كتب</span> <span data-goal-per>باليوم</span>" in html
    log = client.post(
        "/today/log", data={"_category": "كتبي", "field_1": "other", "field_1__other": "2"}
    )
    assert log.status_code == 200
    assert "الأسبوع، كتب: 2" in plain(client.get("/today").text)


# ---------------- goals on My paths: weekly, a field, and without HTMX ----------------


def test_goal_fold_offers_daily_or_weekly(client: TestClient) -> None:
    html = client.get("/categories").text
    assert 'value="week"' in html and 'name="goal"' in html
    assert 'action="/categories/goal"' in html and 'method="post"' in html


def test_set_a_weekly_goal_from_the_tile(client: TestClient) -> None:
    response = client.post(
        "/categories/goal", data={"name": "Study", "goal": "600", "period": "week"}
    )
    assert "الهدف: 10 ساعات بالأسبوع" in response.text
    assert categories.get_category("ali", "Study").goal_period == "week"


def test_a_plain_goal_post_goes_back_to_my_paths(client: TestClient) -> None:
    del client.headers["HX-Request"]
    response = client.post(
        "/categories/goal", data={"name": "Study", "goal": "90"}, follow_redirects=False
    )
    assert response.status_code == 303 and response.headers["location"] == "/categories"
    assert categories.get_category("ali", "Study").goal == 90


def test_builder_form_works_without_htmx(client: TestClient) -> None:
    window = client.get("/categories/custom").text
    form = window[window.index("<form") : window.index(">", window.index("<form"))]
    assert 'method="post"' in form and 'action="/categories/custom"' in form
    assert 'name="csrf_token"' in window
    del client.headers["HX-Request"]
    response = client.post(
        "/categories/custom",
        data={"name": "كتبي", "field_label": "كتب", "field_type": "number", "field_unit": ""},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert categories.get_category("ali", "كتبي").name == "كتبي"


def test_a_field_called_hours_reads_like_the_hours_unit(client: TestClient) -> None:
    """Item 5: a custom field "الساعات" with no unit says "ساعة باليوم", like Sleep."""
    custom(client, "نومي", ("الساعات", "number", ""))
    html = client.get("/categories").text
    assert "<span data-goal-unit>ساعة</span>" in html


def test_same_name_written_another_way_is_refused_in_the_page(client: TestClient) -> None:
    custom(client, "مذاكرة عربي", ("كتب", "number", ""))
    response = custom(client, "مذاكره  عربي", ("كتب", "number", ""))
    assert "عندك مسار اسمه" in response.text


# ---------------- delete an archived path for good (task 4.5) ----------------


def test_the_archive_offers_delete_and_says_what_goes(client: TestClient) -> None:
    categories.archive_category("ali", "Study")
    html = client.get("/categories").text
    assert 'hx-post="/categories/delete"' in html
    assert "بتنحذف معه كل تسجيلاته ومصادره في المكتبة" in html
    assert 'data-confirm-yes="احذف نهائيًا" data-confirm-danger' in html


def test_active_paths_offer_no_delete(client: TestClient) -> None:
    assert 'hx-post="/categories/delete"' not in client.get("/categories").text


def test_deleting_an_archived_path_removes_it(client: TestClient) -> None:
    categories.archive_category("ali", "Study")
    response = client.post("/categories/delete", data={"name": "Study"})
    assert response.status_code == 200
    assert categories.list_categories("ali", include_archived=True) == []
    assert "نهائيًا" in response.text  # the toast


def test_an_active_path_is_not_deleted(client: TestClient) -> None:
    response = client.post("/categories/delete", data={"name": "Study"})
    assert response.status_code == 422  # the page comes back with the message
    assert [c.name for c in categories.list_categories("ali")] == ["Study"]


def test_someone_elses_path_is_not_deleted(client: TestClient) -> None:
    new_account("sara", PASSWORD)
    categories.add_template("sara", "Gym")
    categories.archive_category("sara", "Gym")
    assert client.post("/categories/delete", data={"name": "Gym"}).status_code == 404
    assert [c.name for c in categories.list_archived_categories("sara")] == ["Gym"]


def test_deleting_a_path_needs_the_csrf_token(client: TestClient) -> None:
    categories.archive_category("ali", "Study")
    del client.headers["X-CSRF-Token"]
    assert client.post("/categories/delete", data={"name": "Study"}).status_code == 403
    assert [c.name for c in categories.list_archived_categories("ali")] == ["Study"]


def test_the_goal_button_stays_on_one_line() -> None:
    """Task 3.4: "تعديل الهدف" wrapped onto two lines."""
    from tracker.ui.web.templating import STATIC_DIR

    css = (STATIC_DIR / "css" / "components.css").read_text(encoding="utf-8")
    block = css[css.index(".goal-editor__action {") :]
    assert "white-space: nowrap" in block[: block.index("}")]
