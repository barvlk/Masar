"""Who may reach what: user B never reaches user A's data, and an old cookie opens nothing.

Each page's own test file checks its own rules. This file is the one place that walks
through EVERY address that names a record, a resource or a path, so a new one that
forgets the check is easy to notice (add it to the lists here).

ali is the logged-in user (B); sara owns the data (A).
"""

from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient
from support.users import PASSWORD, make_accounts, new_account
from support.web_client import make_client

from tracker.core import categories, entries, friends, resources
from tracker.ui.web.app import SESSION_COOKIE


@dataclass
class Sara:
    """The ids of what sara owns."""

    entry: str
    resource: str


@pytest.fixture
def sara() -> Sara:
    """sara: an active path (Water) with a record and a resource, and an archived one (Gym)."""
    new_account("sara", PASSWORD)
    categories.add_template("sara", "Water")
    categories.set_goal("sara", "Water", "8")
    categories.add_template("sara", "Gym")
    categories.archive_category("sara", "Gym")
    entry = entries.add_entry("sara", "Water", {"cups": "3"})
    resource = resources.add_resource("sara", "Water", "Sara's notes", rating="2")
    make_accounts("omar", "huda")
    friends.send_request("omar", "sara")
    friends.send_request("huda", "sara")
    friends.accept_request("sara", "huda")
    return Sara(entry.entry_id, resource.resource_id)


def everything_of_sara() -> tuple:
    """All of sara's data, to compare before and after."""
    return (
        categories.list_categories("sara"),
        categories.list_archived_categories("sara"),
        entries.list_entries("sara"),
        resources.list_resources("sara", include_archived=True),
        friends.list_friends("sara"),
        friends.list_requests("sara"),
    )


# (method, address, form). {entry} and {resource} are filled with sara's real ids.
RECORDS = [
    ("GET", "/today/entries/{entry}/edit", {}),
    ("POST", "/today/entries/{entry}/edit", {"cups": "1"}),
    ("POST", "/today/entries/{entry}/delete", {}),
    ("POST", "/today/entries/{entry}/undo", {}),
]
RESOURCES = [
    ("GET", "/library/{resource}/edit", {}),
    ("POST", "/library/{resource}/edit", {"path": "Study", "title": "Mine now"}),
    ("POST", "/library/{resource}/rate", {"rating": "5"}),
    ("POST", "/library/{resource}/archive", {}),
    ("POST", "/library/{resource}/restore", {}),
    ("POST", "/library/{resource}/delete", {}),
]
PATHS = [
    ("GET", "/today/log?category=Water", {}),
    ("POST", "/today/log", {"_category": "Water", "cups": "3"}),
    ("GET", "/today/goal?category=Water", {}),
    ("POST", "/today/goal", {"_category": "Water", "goal": "1"}),
    ("GET", "/today/entries?category=Water", {}),
    ("POST", "/categories/goal", {"name": "Water", "goal": "1"}),
    ("POST", "/categories/archive", {"name": "Water"}),
    ("POST", "/categories/restore", {"name": "Gym"}),
    ("POST", "/categories/delete", {"name": "Gym"}),
]
# omar asked sara, and sara is huda's friend: neither has anything to do with ali.
FRIENDS = [
    ("POST", "/friends/accept", {"username": "omar"}),
    ("POST", "/friends/decline", {"username": "omar"}),
    ("POST", "/friends/remove", {"username": "sara"}),
    ("POST", "/friends/remove", {"username": "huda"}),
    ("GET", "/friends/sara", {}),
    ("GET", "/friends/nobody", {}),
    ("GET", f"/library/copy/sara/{'0' * 32}", {}),
    ("POST", "/friends/sara/share", {"path": "Study"}),
    ("POST", "/friends/sara/stop", {"path": "Water"}),
]


@pytest.mark.parametrize("as_htmx", [True, False], ids=["htmx", "plain"])
@pytest.mark.parametrize(("method", "address", "form"), RECORDS + RESOURCES + PATHS + FRIENDS)
def test_someone_elses_data_is_404_and_untouched(
    client: TestClient, sara: Sara, method: str, address: str, form: dict, as_htmx: bool
) -> None:
    if not as_htmx:
        del client.headers["HX-Request"]
    before = everything_of_sara()
    url = address.format(entry=sara.entry, resource=sara.resource)
    response = client.request(method, url, data=form or None, follow_redirects=False)
    assert response.status_code == 404
    assert "Sara" not in response.text
    assert everything_of_sara() == before


def test_her_path_and_a_path_nobody_has_get_the_same_answer(client: TestClient, sara: Sara) -> None:
    """Otherwise the answer itself would tell that another user has this path."""
    hers = client.post("/categories/archive", data={"name": "Water"})
    nobodys = client.post("/categories/archive", data={"name": "Nothing"})
    assert (hers.status_code, hers.text) == (nobodys.status_code, nobodys.text)
    # A real user only gets here from an outdated page, so HTMX reloads it.
    assert hers.headers["HX-Refresh"] == "true"


# ---------------- an old cookie after logout ----------------


@pytest.mark.parametrize(
    "page",
    ["/today", "/categories", "/library", "/reports", "/friends", "/settings", "/verify-email"],
)
def test_the_old_cookie_opens_no_page_after_logout(client: TestClient, page: str) -> None:
    old_cookie = client.cookies[SESSION_COOKIE]
    client.post("/logout")
    copy = make_client()
    copy.cookies.set(SESSION_COOKIE, old_cookie)
    response = copy.get(page, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].split("?")[0] == "/login"


def test_the_old_cookie_changes_nothing_after_logout(client: TestClient) -> None:
    """Even with its matching CSRF token, copied along with it."""
    old_cookie = client.cookies[SESSION_COOKIE]
    copy = make_client()
    copy.headers.update({"X-CSRF-Token": client.headers["X-CSRF-Token"]})
    client.post("/logout")
    copy.cookies.set(SESSION_COOKIE, old_cookie)
    copy.post("/categories/archive", data={"name": "Study"}, follow_redirects=False)
    assert [path.name for path in categories.list_categories("ali")] == ["Study"]
