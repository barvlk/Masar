"""Tests for one friend's page (/friends/<username>): sharing a path's resources.
The privacy rules themselves: tests/core/test_sharing.py. Strangers: test_access_control.py."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update
from support.users import make_accounts
from support.web_client import plain, use_appearance

from tracker.core import categories, friends, profile, resources, sharing
from tracker.storage import database as db
from tracker.ui.web.appearance import Appearance

PAGE = "/friends/sara"


@pytest.fixture(autouse=True)
def sara_is_my_friend(client: TestClient) -> None:
    """ali (logged in, has Study) and sara (has Gym with one resource) are friends."""
    make_accounts("sara")
    profile.save_profile("sara", profile.Profile("سارة", 2003, "female"))
    friends.send_request("sara", "ali")
    friends.accept_request("ali", "sara")
    categories.add_template("sara", "Gym")
    resources.add_resource(
        "sara", "Gym", "Squats", url="https://www.example.com/x", rating="4", note="her note"
    )


def shared_paths() -> list[str]:
    """What sara sees of ali."""
    return [path for path, _items in sharing.shared_with_me("sara", "ali")]


def test_the_friends_list_opens_the_page(client: TestClient) -> None:
    assert 'href="/friends/sara"' in client.get("/friends").text
    html = client.get(PAGE).text
    assert "<title>سارة · مسار</title>" in html and "@sara" in html
    assert 'href="/friends" aria-current="page"' in html


def test_someone_only_asking_has_no_page(client: TestClient) -> None:
    make_accounts("omar")
    friends.send_request("omar", "ali")
    assert "/friends/omar" not in client.get("/friends").text
    assert client.get("/friends/omar").status_code == 404


def test_nothing_is_shared_at_first_and_the_page_says_what_would_be(client: TestClient) -> None:
    html = plain(client.get(PAGE).text)
    assert "ملاحظاتك وتسجيلاتك وأهدافك ما تطلع أبدًا" in html
    assert f'action="{PAGE}/share"' in html and f'action="{PAGE}/stop"' not in html
    assert "ما فيه شي مشارك معك للحين." in html
    assert "Squats" not in html


def test_share_then_stop(client: TestClient) -> None:
    resources.add_resource("ali", "Study", "Calculus")
    shared = plain(client.post(f"{PAGE}/share", data={"path": "Study"}).text)
    assert "صارت مصادر مذاكرة تطلع عند سارة" in shared
    assert "مصدر واحد" in shared and f'action="{PAGE}/stop"' in shared
    assert shared_paths() == ["Study"]

    stopped = plain(client.post(f"{PAGE}/stop", data={"path": "Study"}).text)
    assert "وقفت مشاركة مذاكرة مع سارة" in stopped
    assert shared_paths() == []


def test_i_see_what_she_shares_read_only_and_without_the_note(client: TestClient) -> None:
    sharing.share_path("sara", "Gym", "ali")
    html = client.get(PAGE).text
    theirs = html[html.index('id="theirs-title"') :]
    assert "<bdi>النادي</bdi>" in theirs
    link = 'href="https://www.example.com/x" target="_blank" rel="noopener noreferrer"'
    assert link in theirs and ">example.com<" in theirs
    assert "التقييم 4 من 5" in theirs
    assert "her note" not in html
    section = theirs[: theirs.index("</section>")]
    assert "hx-post" not in section and "<button" not in section


def test_her_text_is_escaped(client: TestClient) -> None:
    evil = "<script>alert(1)</script>"
    path = categories.add_custom_category(
        "sara", "<b>bold</b>", categories.fields_from_labels([("x", "number", None)])
    )
    resources.add_resource("sara", path.name, evil)
    sharing.share_path("sara", path.name, "ali")
    html = client.get(PAGE).text
    assert "<script>alert" not in html and "<b>bold" not in html
    assert "&lt;script&gt;alert(1)" in html and "&lt;b&gt;bold" in html


def test_a_dangerous_link_from_a_friend_is_not_a_link(client: TestClient) -> None:
    """Saving refuses it, but if one ever got into the database it must not run HERE."""
    with db.get_engine().begin() as conn:
        conn.execute(update(db.resources).values(url="javascript:alert(1)"))
    sharing.share_path("sara", "Gym", "ali")
    html = client.get(PAGE).text
    assert "Squats" in html and "javascript:" not in html


@pytest.mark.parametrize("path", ["Gym", "Nope", ""])
def test_a_path_i_do_not_have_is_404(client: TestClient, path: str) -> None:
    response = client.post(f"{PAGE}/share", data={"path": path})
    assert response.status_code == 404 and response.headers["HX-Refresh"] == "true"
    assert shared_paths() == []


@pytest.mark.parametrize("action", ["share", "stop"])
def test_changes_need_the_csrf_token(client: TestClient, action: str) -> None:
    del client.headers["X-CSRF-Token"]
    assert client.post(f"{PAGE}/{action}", data={"path": "Study"}).status_code == 403
    assert shared_paths() == []


def test_the_page_closes_when_the_friendship_ends(client: TestClient) -> None:
    sharing.share_path("sara", "Gym", "ali")
    friends.remove_friend("sara", "ali")
    assert client.get(PAGE).status_code == 404


def test_without_htmx_it_still_works(client: TestClient) -> None:
    del client.headers["HX-Request"]
    response = client.post(f"{PAGE}/share", data={"path": "Study"}, follow_redirects=False)
    assert (response.status_code, response.headers["location"]) == (303, PAGE)
    assert shared_paths() == ["Study"]


def test_english_page(client: TestClient) -> None:
    html = use_appearance(client, Appearance(language="en")).get(PAGE).text
    assert "What you share" in html and "Shared with you" in html
    assert "0 resources" in html
    assert "تشارك" not in html
