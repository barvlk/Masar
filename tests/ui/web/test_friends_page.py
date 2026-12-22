"""Tests for the friends page (/friends). The rules themselves: tests/core/test_friends.py.
Other people's requests and friends are 404: test_access_control.py."""

import pytest
from fastapi.testclient import TestClient
from support.users import make_accounts
from support.web_client import make_client, plain, use_appearance

from tracker import config
from tracker.core import friends, profile
from tracker.ui.web import labels
from tracker.ui.web.appearance import Appearance
from tracker.ui.web.formatting import isolate


@pytest.fixture(autouse=True)
def others() -> None:
    make_accounts("sara", "omar")
    profile.save_profile("sara", profile.Profile("سارة", 2003, "female"))


def ask(client: TestClient, name: str):
    return client.post("/friends/request", data={"username": name})


def names(people: list[friends.Person]) -> list[str]:
    return [person.username for person in people]


# ---------------- the page ----------------


def test_the_page_opens_from_the_menu(client: TestClient) -> None:
    html = client.get("/friends").text
    assert "<title>الأصحاب · مسار</title>" in html
    assert 'href="/friends" aria-current="page"' in html
    assert "ما عندك أصحاب هنا للحين." in html
    assert "طلبات جاتك" not in html  # the section shows only when there are requests


def test_the_page_needs_a_login() -> None:
    response = make_client().get("/friends", follow_redirects=False)
    assert response.headers["location"] == "/login?next=%2Ffriends"


def test_english_page(client: TestClient) -> None:
    friends.send_request("sara", "ali")
    html = use_appearance(client, Appearance(language="en")).get("/friends").text
    assert "Requests for you" in html and "Add a friend" in html
    assert "أصحاب" not in html


def test_a_shown_name_is_escaped_and_isolated(client: TestClient) -> None:
    evil = '<img src=x onerror="a">'
    profile.save_profile("sara", profile.Profile(evil, 2003, "female"))
    friends.send_request("sara", "ali")
    asking = client.get("/friends").text
    friended = client.post("/friends/accept", data={"username": "sara"}).text
    for html in (asking, friended):
        assert "<img" not in html
        assert "<bdi>&lt;img src=x" in html


# ---------------- sending ----------------


def test_a_real_and_an_unknown_name_get_the_same_answer(client: TestClient) -> None:
    """The whole answer is compared, not only the toast: nothing may give it away."""
    real, unknown = ask(client, "sara"), ask(client, "sora")
    assert real.status_code == unknown.status_code == 200
    assert f"إذا فيه حساب باسم {isolate('sara')}، بيوصله طلبك." in real.text
    assert real.text.replace("sara", "NAME") == unknown.text.replace("sora", "NAME")
    # Nor does the page afterwards show who was asked.
    assert "sara" not in client.get("/friends").text


def test_a_sent_request_reaches_the_other_person(client: TestClient) -> None:
    ask(client, " SARA ")
    assert names(friends.list_requests("sara")) == ["ali"]


def test_asking_someone_who_asked_me_makes_us_friends(client: TestClient) -> None:
    friends.send_request("sara", "ali")
    assert "انضاف سارة لأصحابك" in plain(ask(client, "sara").text)
    assert names(friends.list_friends("ali")) == ["sara"]


@pytest.mark.parametrize(
    ("typed", "message"),
    [
        ("", labels.t("friends.name_missing", "ar")),
        ("ali", labels.friend_message(friends.YOURSELF_ERROR, "ar")),
        ("no", labels.friend_message(friends.INVALID_NAME_ERROR, "ar")),
        ("omar", labels.friend_message(friends.ALREADY_FRIENDS_ERROR, "ar")),
    ],
)
def test_a_mistake_is_explained_under_the_box(client: TestClient, typed: str, message: str) -> None:
    friends.send_request("omar", "ali")
    friends.accept_request("ali", "omar")
    response = ask(client, typed)
    assert response.status_code == 422
    assert f'id="friend-error" role="alert">{message}<' in response.text
    assert f'name="username" value="{typed}"' in response.text  # what was typed stays
    assert 'aria-invalid="true"' in response.text


def test_every_message_the_page_shows_is_translated() -> None:
    for message in (
        friends.INVALID_NAME_ERROR,
        friends.YOURSELF_ERROR,
        friends.ALREADY_FRIENDS_ERROR,
    ):
        assert labels.friend_message(message, "ar") != message
        assert labels.friend_message(message, "en") == message


def test_too_many_requests_are_stopped(client: TestClient) -> None:
    limit, window = config.FRIEND_RATE_LIMIT
    for number in range(limit):
        assert ask(client, f"guess{number}").status_code == 200
    refused = ask(client, "sara")
    assert refused.status_code == 429
    assert 0 < int(refused.headers["Retry-After"]) <= window
    assert labels.t("friends.too_many", "ar") in refused.text
    assert friends.list_requests("sara") == []
    # HTMX must put this answer in the page, or the button would seem to do nothing.
    assert '{"code": "429", "swap": true}' in client.get("/friends").text


# ---------------- answering and removing ----------------


def test_a_request_can_be_accepted(client: TestClient) -> None:
    friends.send_request("sara", "ali")
    html = client.get("/friends").text
    assert "طلبات جاتك" in html and "سارة" in html and "@sara" in html
    after = plain(client.post("/friends/accept", data={"username": "sara"}).text)
    assert "انضاف سارة لأصحابك" in after
    assert "طلبات جاتك" not in after
    assert names(friends.list_friends("ali")) == ["sara"]


def test_a_request_can_be_declined(client: TestClient) -> None:
    friends.send_request("sara", "ali")
    after = client.post("/friends/decline", data={"username": "sara"}).text
    assert "انرفض الطلب" in after and "سارة" not in after
    assert friends.list_requests("ali") == friends.list_friends("ali") == []


def test_removing_a_friend_asks_first(client: TestClient) -> None:
    friends.send_request("sara", "ali")
    friends.accept_request("ali", "sara")
    html = client.get("/friends").text
    assert f"تحذف {isolate('سارة')} من أصحابك؟" in html and "data-confirm-danger" in html
    after = client.post("/friends/remove", data={"username": "sara"}).text
    assert "انحذف سارة من أصحابك" in plain(after)
    assert friends.list_friends("sara") == []


def test_i_cannot_accept_the_request_i_sent(client: TestClient) -> None:
    ask(client, "sara")
    response = client.post("/friends/accept", data={"username": "sara"})
    assert response.status_code == 404
    assert response.headers["HX-Refresh"] == "true"
    assert friends.list_friends("ali") == []


@pytest.mark.parametrize("action", ["request", "accept", "decline", "remove"])
def test_changes_need_the_csrf_token(client: TestClient, action: str) -> None:
    friends.send_request("sara", "ali")
    del client.headers["X-CSRF-Token"]
    response = client.post(f"/friends/{action}", data={"username": "sara"})
    assert response.status_code == 403
    assert names(friends.list_requests("ali")) == ["sara"]


def test_without_htmx_the_form_still_works(client: TestClient) -> None:
    del client.headers["HX-Request"]
    response = client.post("/friends/request", data={"username": "sara"}, follow_redirects=False)
    assert (response.status_code, response.headers["location"]) == (303, "/friends")
    assert names(friends.list_requests("sara")) == ["ali"]
