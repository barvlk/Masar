"""Tests for the library page (/library), step L2: showing the library.

The rules (checks, owners, order) are tested in tests/core/test_resources.py; here we
test what the page shows, and that it shows ONLY the logged-in user's resources.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update
from support.users import PASSWORD, new_account
from support.web_client import make_client, plain

from tracker.core import categories, resources
from tracker.storage import database as db
from tracker.ui.web import labels


def add(title: str, path: str = "Study", **fields: str) -> resources.Resource:
    return resources.add_resource("ali", path, title, **fields)


def test_the_library_is_in_the_menu_and_opens(client: TestClient) -> None:
    html = client.get("/library").text
    assert 'href="/library" aria-current="page"' in html
    assert '<h1 class="page-header__title">المكتبة</h1>' in html


def test_the_library_needs_a_login() -> None:
    response = make_client().get("/library", follow_redirects=False)
    assert response.headers["location"] == "/login?next=%2Flibrary"


def test_an_empty_library_says_so(client: TestClient) -> None:
    assert "مكتبتك فاضية للحين." in client.get("/library").text


def test_resources_come_best_rated_first(client: TestClient) -> None:
    add("Okay video", rating="3")
    add("Not tried yet")
    add("Great course", rating="5")
    html = client.get("/library").text
    great, okay, unrated = (
        html.index("Great course"),
        html.index("Okay video"),
        html.index("Not tried yet"),
    )
    assert great < okay < unrated
    assert 'aria-label="التقييم 5 من 5"' in html
    assert 'aria-label="بدون تقييم"' in html


def test_a_card_shows_its_link_site_note_and_path(client: TestClient) -> None:
    add("Calculus", url="https://www.youtube.com/watch?v=x", note="الدرس الثالث")
    html = client.get("/library").text
    assert (
        'href="https://www.youtube.com/watch?v=x" target="_blank" rel="noopener noreferrer"' in html
    )
    assert "youtube.com" in html
    assert "الدرس الثالث" in html
    assert "مذاكرة" in html  # the path, by its shown name


def test_the_path_filter_shows_one_path(client: TestClient) -> None:
    categories.add_template("ali", "Gym")
    add("Calculus")
    add("Squat form", path="Gym")
    html = client.get("/library", params={"path": "Gym"}).text
    assert "Squat form" in html and "Calculus" not in html


def test_an_arabic_path_name_works_in_the_filter(client: TestClient) -> None:
    categories.add_custom_category(
        "ali", "مذاكرة عربي", [categories.Field("pages", "number", "pages")]
    )
    resources.add_resource("ali", "مذاكرة عربي", "النحو الواضح")
    add("Calculus")
    html = client.get("/library", params={"path": "مذاكرة عربي"}).text
    assert "النحو الواضح" in html and "Calculus" not in html
    # The filter link escapes the Arabic name and the space (urlencode).
    assert "path=%D9%85%D8%B0%D8%A7%D9%83%D8%B1%D8%A9+%D8%B9%D8%B1%D8%A8%D9%8A" in html


def test_an_unknown_path_shows_everything(client: TestClient) -> None:
    add("Calculus")
    assert "Calculus" in client.get("/library", params={"path": "Nope"}).text


def test_an_archived_paths_resources_are_hidden_until_asked(client: TestClient) -> None:
    categories.add_template("ali", "Gym")
    add("Squat form", path="Gym")
    categories.archive_category("ali", "Gym")
    assert "Squat form" not in client.get("/library").text
    html = client.get("/library", params={"archived": "1"}).text
    assert "Squat form" in html and "مؤرشف" in html


def test_i_never_see_someone_elses_resources(client: TestClient) -> None:
    new_account("sara", PASSWORD)
    categories.add_template("sara", "Study")
    resources.add_resource("sara", "Study", "Sara's secret notes")
    html = client.get("/library").text
    assert "Sara's secret notes" not in html
    assert "Sara's secret notes" not in client.get("/library", params={"path": "Study"}).text


def test_titles_and_notes_are_escaped(client: TestClient) -> None:
    """XSS: what the user typed is shown as text, never run as HTML."""
    add("<script>alert(1)</script>", note="<img src=x onerror=alert(1)>")
    html = client.get("/library").text
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html
    assert "<img src=x" not in html


def test_a_bad_link_in_the_database_is_never_clickable(client: TestClient) -> None:
    """Defense in depth: even if "javascript:" reached the database by another road,
    the page shows it as text, not in href."""
    saved = add("Old import")
    with db.get_engine().begin() as conn:
        conn.execute(
            update(db.resources)
            .where(db.resources.c.id == saved.resource_id)
            .values(url="javascript:alert(1)")
        )
    html = client.get("/library").text
    assert 'href="javascript:' not in html
    assert "Old import" in html


# ---------------- L3: adding a resource ----------------


def post(client: TestClient, **fields: str):
    """POST the add form directly (no page involved), with Study as the default path."""
    data = {"path": "Study", "title": "", "url": "", "rating": "", "note": "", **fields}
    return client.post("/library/new", data=data)


def test_the_add_window_opens_with_my_active_paths(client: TestClient) -> None:
    categories.add_template("ali", "Gym")
    categories.archive_category("ali", "Gym")
    window = client.get("/library/new").text
    assert 'method="post" action="/library/new"' in window
    assert 'name="csrf_token"' in window
    assert '<option value="Study"' in window
    assert '<option value="Gym"' not in window  # archived: can't take new resources


def test_the_filtered_path_is_already_picked(client: TestClient) -> None:
    categories.add_template("ali", "Gym")
    window = client.get("/library/new", params={"path": "Gym"}).text
    option = window[window.index('<option value="Gym"') :]
    assert "selected>" in option[: option.index(">") + 1]


def test_adding_saves_redraws_and_closes_the_window(client: TestClient) -> None:
    response = post(client, title="Calculus", url="https://example.com", rating="4", note="جميل")
    assert response.headers["HX-Trigger"] == "close-dialog"
    assert 'id="library-body"' in response.text
    assert "انضاف «Calculus» للمكتبة" in plain(response.text)  # the toast
    saved = resources.list_resources("ali")
    assert [(r.title, r.url, r.rating, r.note) for r in saved] == [
        ("Calculus", "https://example.com", 4, "جميل")
    ]


def test_only_the_title_is_needed(client: TestClient) -> None:
    post(client, title="Something to try")
    assert [r.title for r in resources.list_resources("ali")] == ["Something to try"]


def test_each_mistake_shows_under_its_own_field(client: TestClient) -> None:
    response = post(client, title="", url="javascript:alert(1)", rating="9")
    assert response.headers["HX-Retarget"] == "#resource-dialog-body"
    html = response.text
    assert 'id="error-title"' in html and "اكتب عنوان للمصدر." in html
    assert (
        'id="error-url"' in html
        and labels.resource_message(resources.URL_SCHEME_ERROR, "ar") in html
    )
    assert 'id="error-rating"' in html
    assert 'value="javascript:alert(1)"' in html  # what was typed stays, escaped
    assert resources.list_resources("ali") == []


def test_a_path_that_is_not_mine_is_refused(client: TestClient) -> None:
    new_account("sara", PASSWORD)
    categories.add_template("sara", "Water")
    response = post(client, path="Water", title="Hydration")
    assert 'id="error-path"' in response.text
    assert resources.list_resources("ali") == []
    assert resources.list_resources("sara") == []


def test_adding_needs_the_csrf_token(client: TestClient) -> None:
    del client.headers["X-CSRF-Token"]
    assert post(client, title="Calculus").status_code == 403
    assert resources.list_resources("ali") == []


def test_a_plain_post_saves_and_goes_back_to_the_library(client: TestClient) -> None:
    del client.headers["HX-Request"]
    response = client.post(
        "/library/new", data={"path": "Study", "title": "Calculus"}, follow_redirects=False
    )
    assert response.status_code == 303 and response.headers["location"] == "/library"
    assert [r.title for r in resources.list_resources("ali")] == ["Calculus"]


def test_after_adding_the_new_resources_path_is_shown(client: TestClient) -> None:
    """The Gym filter was open, the new resource is for Study: Study is shown."""
    categories.add_template("ali", "Gym")
    html = post(client, title="Calculus", _filter="Gym").text
    assert "Calculus" in html


def test_without_paths_the_library_points_to_my_paths(client: TestClient) -> None:
    categories.archive_category("ali", "Study")
    html = client.get("/library").text
    assert "كل مصدر يكون لمسار" in html and 'href="/categories"' in html
    assert 'hx-get="/library/new"' not in html


def test_an_archive_full_of_resources_is_not_an_empty_library(client: TestClient) -> None:
    add("Calculus")
    categories.archive_category("ali", "Study")
    assert "مكتبتك فاضية" not in client.get("/library").text


# ---------------- the examples follow the chosen path ----------------


def test_every_template_has_its_own_examples() -> None:
    """A new template without examples would quietly get the general ones: catch it."""
    from tracker.core.templates import TEMPLATE_TITLES
    from tracker.ui.web import labels

    assert set(labels.LIBRARY_EXAMPLES) == set(TEMPLATE_TITLES)


def test_the_boxes_start_with_the_chosen_paths_examples(client: TestClient) -> None:
    categories.add_template("ali", "Gym")
    window = client.get("/library/new", params={"path": "Gym"}).text
    assert 'placeholder="طريقة السكوات الصحيحة"' in window
    assert 'placeholder="خلّ الظهر مستقيم، وانزل ببطء"' in window


def test_each_path_carries_its_examples_for_the_switch(client: TestClient) -> None:
    categories.add_template("ali", "Gym")
    window = client.get("/library/new").text
    assert 'data-title-example="شرح التفاضل - قناة الرياضيات"' in window  # Study
    assert 'data-title-example="طريقة السكوات الصحيحة"' in window  # Gym
    assert "data-resource-path" in window


def test_a_path_i_built_gets_the_general_examples(client: TestClient) -> None:
    categories.add_custom_category("ali", "خط عربي", [categories.Field("pages", "number", "pages")])
    window = client.get("/library/new", params={"path": "خط عربي"}).text
    assert 'placeholder="مثل: شرح التفاضل - القناة الفلانية"' in window


# ---------------- L4: rate, edit, delete ----------------


def edit_data(**fields: str) -> dict[str, str]:
    """The whole edit form (it sends every field), Study by default."""
    return {"path": "Study", "title": "Calculus", "url": "", "rating": "", "note": "", **fields}


def test_a_card_has_stars_to_tap_and_edit_archive_buttons(client: TestClient) -> None:
    item = add("Calculus", rating="3")
    html = client.get("/library").text
    assert f'hx-post="/library/{item.resource_id}/rate"' in html
    assert 'aria-label="قيّمه 5 من 5"' in html
    assert f'hx-get="/library/{item.resource_id}/edit"' in html
    # Archive is one tap; delete only exists in the archive (and asks there).
    assert f'hx-post="/library/{item.resource_id}/archive"' in html
    assert f'hx-post="/library/{item.resource_id}/delete"' not in html
    assert "hx-confirm=" not in html


def test_tapping_a_star_saves_the_rating_and_reorders(client: TestClient) -> None:
    first = add("Was the best", rating="4")
    second = add("Now the best", rating="2")
    html = client.post(f"/library/{second.resource_id}/rate", data={"rating": "5"}).text
    assert "انحفظ تقييمك" in html
    assert html.index("Now the best") < html.index("Was the best")
    assert {r.resource_id: r.rating for r in resources.list_resources("ali")} == {
        first.resource_id: 4,
        second.resource_id: 5,
    }


def test_a_rating_outside_1_to_5_is_refused(client: TestClient) -> None:
    item = add("Calculus", rating="3")
    for bad in ("0", "6", "abc"):
        response = client.post(f"/library/{item.resource_id}/rate", data={"rating": bad})
        assert response.status_code == 400
    assert resources.list_resources("ali")[0].rating == 3


def test_the_edit_window_starts_with_the_details(client: TestClient) -> None:
    item = add("Calculus", url="https://example.com", rating="4", note="جميل")
    window = client.get(f"/library/{item.resource_id}/edit").text
    assert f'action="/library/{item.resource_id}/edit"' in window
    assert 'value="Calculus"' in window and 'value="https://example.com"' in window
    assert "جميل</textarea>" in window
    assert 'id="rating-4" value="4" checked' in window
    assert "عدّل المصدر" in window


def test_editing_saves_every_field(client: TestClient) -> None:
    categories.add_template("ali", "Gym")
    item = add("Calculs", url="https://a.example", note="old")
    response = client.post(
        f"/library/{item.resource_id}/edit",
        data=edit_data(path="Gym", title="Calculus", rating="5"),
    )
    assert response.headers["HX-Trigger"] == "close-dialog"
    saved = resources.list_resources("ali")[0]
    # The emptied link and note are gone: the form sends every field.
    assert (saved.category, saved.title, saved.url, saved.rating, saved.note) == (
        "Gym",
        "Calculus",
        "",
        5,
        "",
    )


def test_a_bad_edit_comes_back_into_the_window(client: TestClient) -> None:
    item = add("Calculus", url="https://a.example")
    response = client.post(
        f"/library/{item.resource_id}/edit", data=edit_data(url="javascript:alert(1)")
    )
    assert response.headers["HX-Retarget"] == "#resource-dialog-body"
    assert 'id="error-url"' in response.text
    assert resources.list_resources("ali")[0].url == "https://a.example"


def test_deleting_from_the_archive_removes_it(client: TestClient) -> None:
    item = add("Calculus")
    resources.archive_resource("ali", item.resource_id)
    html = client.post(f"/library/{item.resource_id}/delete", data={"_archived": "1"}).text
    assert "انحذف «Calculus» نهائيًا" in plain(html)
    assert resources.list_resources("ali", include_archived=True) == []


def test_the_open_filter_comes_back_after_a_change(client: TestClient) -> None:
    categories.add_template("ali", "Gym")
    item = add("Squat form", path="Gym")
    add("Calculus")
    html = client.post(
        f"/library/{item.resource_id}/rate", data={"rating": "4", "_filter": "Gym"}
    ).text
    assert "Squat form" in html and "Calculus" not in html


def test_an_archived_paths_resource_can_be_rated_not_edited(client: TestClient) -> None:
    categories.add_template("ali", "Gym")
    item = add("Squat form", path="Gym")
    categories.archive_category("ali", "Gym")
    html = client.get("/library", params={"archived": "1"}).text
    assert f'/library/{item.resource_id}/rate"' in html
    assert f'/library/{item.resource_id}/edit"' not in html


@pytest.mark.parametrize(
    ("method", "action"),
    [("get", "edit"), ("post", "edit"), ("post", "rate"), ("post", "delete")],
)
def test_someone_elses_resource_is_404_and_untouched(
    client: TestClient, method: str, action: str
) -> None:
    new_account("sara", PASSWORD)
    categories.add_template("sara", "Study")
    hers = resources.add_resource("sara", "Study", "Sara's notes", rating="2")
    url = f"/library/{hers.resource_id}/{action}"
    response = client.get(url) if method == "get" else client.post(url, data=edit_data(rating="5"))
    assert response.status_code == 404
    assert [(r.title, r.rating) for r in resources.list_resources("sara")] == [("Sara's notes", 2)]


@pytest.mark.parametrize("bad_id", ["123", "../../etc", "X" * 32, "a" * 33])
def test_a_malformed_id_is_404(client: TestClient, bad_id: str) -> None:
    assert client.post(f"/library/{bad_id}/delete").status_code == 404


@pytest.mark.parametrize("action", ["edit", "rate", "delete"])
def test_changes_need_the_csrf_token(client: TestClient, action: str) -> None:
    item = add("Calculus", rating="3")
    del client.headers["X-CSRF-Token"]
    response = client.post(f"/library/{item.resource_id}/{action}", data=edit_data(rating="5"))
    assert response.status_code == 403
    assert [(r.title, r.rating) for r in resources.list_resources("ali")] == [("Calculus", 3)]


def test_plain_posts_go_back_to_the_library(client: TestClient) -> None:
    item = add("Calculus")
    del client.headers["HX-Request"]
    response = client.post(
        f"/library/{item.resource_id}/rate", data={"rating": "4"}, follow_redirects=False
    )
    assert response.status_code == 303 and response.headers["location"] == "/library"
    assert resources.list_resources("ali")[0].rating == 4


def test_a_path_with_nothing_yet_offers_to_add_one_there(client: TestClient) -> None:
    """Task 4.7: the library has resources, but none in this path: add one right here."""
    categories.add_template("ali", "Gym")
    add("Squats video", path="Gym")
    html = client.get("/library?path=Study").text
    assert "أضف أول مصدر" in html
    assert 'hx-get="/library/new?path=Study"' in html


def test_the_archive_view_offers_no_add_button(client: TestClient) -> None:
    add("Old video")
    html = client.get("/library?archived=1").text
    assert "أضف أول مصدر" not in html
