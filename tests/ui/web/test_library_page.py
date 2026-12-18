"""Tests for the library page (/library), step L2: showing the library.

The rules (checks, owners, order) are tested in tests/core/test_resources.py; here we
test what the page shows, and that it shows ONLY the logged-in user's resources.
"""

from fastapi.testclient import TestClient
from sqlalchemy import update
from support.users import PASSWORD, new_account
from support.web_client import make_client

from tracker.core import categories, resources
from tracker.storage import database as db


def add(title: str, path: str = "Study", **fields: str) -> resources.Resource:
    return resources.add_resource("ali", path, title, **fields)


def test_the_library_is_in_the_menu_and_opens(client: TestClient) -> None:
    html = client.get("/library").text
    assert 'href="/library" aria-current="page"' in html
    assert '<h1 class="page-header__title">المكتبة</h1>' in html


def test_the_library_needs_a_login() -> None:
    response = make_client().get("/library", follow_redirects=False)
    assert response.headers["location"] == "/login"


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
    assert "انضاف «Calculus» للمكتبة" in response.text  # the toast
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
    assert 'id="error-title"' in html and "العنوان من 1 إلى" in html
    assert 'id="error-url"' in html and "الرابط لازم يبدأ بـ http:// أو https://" in html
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
