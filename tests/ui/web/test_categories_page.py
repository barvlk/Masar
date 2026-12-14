"""Tests for the categories page: list, live search, templates, custom categories, archive."""

import re

import pytest
from fastapi.testclient import TestClient
from support.web_client import make_client, use_appearance

from tracker.auth import accounts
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
    html = client.get("/categories").text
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
    assert '<h3 class="tile__title">قراءة</h3>' in response.text
    assert "انضاف قراءة" in response.text  # the toast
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


def test_empty_rows_are_ignored(client: TestClient) -> None:
    custom(client, "قراءتي", ("الصفحات", "number", ""), ("", "text", ""))
    assert len(categories.get_category("ali", "قراءتي").fields) == 1


def test_custom_mistake_comes_back_into_the_window(client: TestClient) -> None:
    response = custom(client, "", ("الألم", "scale", ""))
    assert response.headers["HX-Retarget"] == "#category-dialog-body"
    assert "اسم المسار من 1 إلى" in response.text
    assert 'value="الألم"' in response.text  # what was typed is kept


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
    archived = client.post("/categories/archive", data={"name": "Study"}).text
    assert "مذاكرة انتقل للأرشيف" in archived
    assert 'class="card archive"' in archived
    assert categories.list_categories("ali") == []

    restored = client.post("/categories/restore", data={"name": "Study"}).text
    assert "رجع مذاكرة" in restored
    assert [c.name for c in categories.list_categories("ali")] == ["Study"]


def test_archive_asks_first(client: TestClient) -> None:
    assert "hx-confirm=" in client.get("/categories").text


def test_unknown_category_is_an_error_not_a_crash(client: TestClient) -> None:
    assert "ما عندك مسار اسمه" in client.post("/categories/archive", data={"name": "Nope"}).text


# ---------------- safety ----------------


def test_i_never_see_or_change_someone_elses_categories(client: TestClient) -> None:
    accounts.create_account("sara", PASSWORD)
    categories.add_template("sara", "Gym")
    assert "جيم</h3>" not in client.get("/categories").text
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
    html = client.get("/categories").text
    assert '<h3 class="tile__title">Study</h3>' in html
    assert "Duration" in html  # the field chip, translated
    assert "Add a path" in html


def test_english_search_and_messages(client: TestClient) -> None:
    use_appearance(client, Appearance(language="en"))
    html = client.get("/categories/search", params={"q": "sleep"}).text
    assert "<strong>Sleep</strong>" in html
    added = client.post("/categories/templates", data={"name": "Study"}).text
    assert "You already have a path named Study." in added
