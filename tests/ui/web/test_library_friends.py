"""Tests for "from your friends" in the library, and copying a friend's resource."""

import re

import pytest
from fastapi.testclient import TestClient
from support.users import make_accounts
from support.web_client import plain, use_appearance

from tracker.core import categories, friends, profile, resources, sharing
from tracker.ui.web.appearance import Appearance


@pytest.fixture(autouse=True)
def sara_shares_study(client: TestClient) -> None:
    """ali (logged in, has Study) is a friend of sara, who shares Study but not Gym."""
    make_accounts("sara")
    profile.save_profile("sara", profile.Profile("سارة", 2003, "female"))
    friends.send_request("sara", "ali")
    friends.accept_request("ali", "sara")
    for path in ("Study", "Gym"):
        categories.add_template("sara", path)
    resources.add_resource(
        "sara",
        "Study",
        "Khan Academy",
        url="https://www.khanacademy.org/math",
        rating="5",
        note="her note",
        kind="explainer",
        subject="رياضيات",
    )
    resources.add_resource("sara", "Gym", "Secret squats")
    sharing.share_path("sara", "Study", "ali")


def section(client: TestClient, address: str = "/library") -> str:
    """The "from your friends" part of the page, or "" if it isn't there."""
    html = client.get(address).text
    return html[html.index('id="from-friends-title"') :] if "from-friends-title" in html else ""


def copy_address(client: TestClient) -> str:
    """The address of the first copy button."""
    return re.search(r'hx-get="(/library/copy/[^"]+)"', section(client)).group(1)


def sent(html: str) -> dict[str, str]:
    """What the filled window would send, read from its HTML."""
    form = {
        name: re.search(rf'<input[^>]*name="{name}" value="([^"]*)"', html).group(1)
        for name in ("title", "url", "subject")
    }
    form["path"] = re.search(r'<option value="([^"]*)"[^>]* selected', html).group(1)
    form["kind"] = re.search(r'name="kind"[^>]*value="([^"]*)" checked', html).group(1)
    form["rating"] = re.search(r'name="rating"[^>]*value="([^"]*)" checked', html).group(1)
    return form


def test_the_library_shows_what_friends_share_and_only_that(client: TestClient) -> None:
    html = plain(section(client))
    assert "Khan Academy" in html and "من سارة · مذاكرة" in html
    assert "Secret squats" not in html and "her note" not in html
    assert "/rate" not in html and "/edit" not in html  # read only


def test_no_section_when_nothing_is_shared(client: TestClient) -> None:
    sharing.stop_sharing("sara", "Study", "ali")
    assert section(client) == ""


@pytest.mark.parametrize(
    ("query", "shown"),
    [
        ("path=Study", True),
        ("kind=explainer", True),
        ("kind=book", False),
        ("q=khan", True),
        ("q=رياضيات", True),
        ("q=note", False),  # a search must not tell what her note says
        ("archived=1", False),
    ],
)
def test_the_filters_apply_to_friends_too(client: TestClient, query: str, shown: bool) -> None:
    assert ("Khan Academy" in section(client, f"/library?{query}")) is shown


def test_the_path_filter_hides_other_paths(client: TestClient) -> None:
    categories.add_template("ali", "Gym")
    assert section(client, "/library?path=Gym") == ""


def test_copying_opens_a_filled_window_and_saves_nothing_yet(client: TestClient) -> None:
    html = client.get(copy_address(client)).text
    assert sent(html) == {
        "title": "Khan Academy",
        "url": "https://www.khanacademy.org/math",
        "subject": "رياضيات",
        "path": "Study",
        "kind": "explainer",
        "rating": "",  # her rating is not my opinion
    }
    assert "نسخة من مكتبة سارة" in plain(html) and "her note" not in html
    assert resources.list_resources("ali") == []


def test_the_copy_is_mine_and_stays_after_she_stops(client: TestClient) -> None:
    form = sent(client.get(copy_address(client)).text)
    saved = client.post("/library/new", data=form)
    assert saved.status_code == 200 and "انضاف «Khan Academy» للمكتبة" in plain(saved.text)
    friends.remove_friend("sara", "ali")
    [mine] = resources.list_resources("ali")
    assert (mine.title, mine.category, mine.rating, mine.note) == (
        "Khan Academy",
        "Study",
        None,
        "",
    )
    [hers] = resources.list_resources("sara", "Study")
    assert hers.resource_id != mine.resource_id and hers.rating == 5


def test_copying_twice_warns_first(client: TestClient) -> None:
    form = sent(client.get(copy_address(client)).text)
    client.post("/library/new", data=form)
    again = client.post("/library/new", data=form)
    assert again.status_code == 422 and "احفظه مع ذلك" in again.text
    assert len(resources.list_resources("ali")) == 1


def test_a_button_left_on_an_old_page_reloads_it(client: TestClient) -> None:
    address = copy_address(client)
    sharing.stop_sharing("sara", "Study", "ali")
    response = client.get(address)
    assert response.status_code == 404 and response.headers["HX-Refresh"] == "true"
    assert "Khan" not in response.text


def test_a_path_that_is_not_shared_cannot_be_copied_by_id(client: TestClient) -> None:
    [hidden] = resources.list_resources("sara", "Gym")
    response = client.get(f"/library/copy/sara/{hidden.resource_id}")
    assert response.status_code == 404 and "Secret" not in response.text


def test_without_a_path_there_is_no_copy_button(client: TestClient) -> None:
    categories.archive_category("ali", "Study")
    html = section(client)
    assert "Khan Academy" in html and "/library/copy/" not in html


def test_her_text_is_escaped_in_the_list_and_the_window(client: TestClient) -> None:
    [hers] = resources.list_resources("sara", "Study")
    resources.archive_resource("sara", hers.resource_id)
    resources.add_resource("sara", "Study", '"><script>alert(1)</script>')
    assert "<script>alert" not in section(client)
    assert "<script>alert" not in client.get(copy_address(client)).text


def test_english(client: TestClient) -> None:
    html = plain(section(use_appearance(client, Appearance(language="en"))))
    assert "From your friends" in html and "Copy to my library" in html
