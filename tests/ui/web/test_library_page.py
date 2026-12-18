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
