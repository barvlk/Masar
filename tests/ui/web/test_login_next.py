"""After logging in, the visitor goes back to the page they wanted (?next=), task 4.4.

The danger with ?next= is an "open redirect": a real link to OUR login page that sends
the visitor to another site after logging in. auth.safe_next lets only our own pages through.
"""

import pytest
from fastapi.testclient import TestClient
from support.cli_session import PASSWORD

from tracker.ui.web import auth


def log_in_with_next(anon: TestClient, next_path: str):
    data = {"username": "ali", "password": PASSWORD, "next": next_path}
    return anon.post("/login", data=data, follow_redirects=False)


# ---------------- where the visitor is sent ----------------


def test_a_private_page_sends_to_login_with_next(anon: TestClient, ali: str) -> None:
    response = anon.get("/library?path=Study", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/login?next=%2Flibrary%3Fpath%3DStudy"


def test_the_home_page_needs_no_next(anon: TestClient, ali: str) -> None:
    assert anon.get("/today", follow_redirects=False).headers["location"] == "/login"


def test_htmx_uses_the_page_in_the_window(anon: TestClient, ali: str) -> None:
    """HTMX asked for a piece (/today/log); the page to come back to is the window's."""
    headers = {"HX-Request": "true", "HX-Current-URL": "http://testserver/reports?week=2026-12-06"}
    response = anon.get("/today/log?category=Study", headers=headers)
    assert response.headers["HX-Redirect"] == "/login?next=%2Freports%3Fweek%3D2026-12-06"


def test_a_form_sent_without_a_session_has_no_next(anon: TestClient, ali: str) -> None:
    response = anon.post("/categories/archive", data={"name": "Study"}, follow_redirects=False)
    assert response.headers["location"] == "/login"


# ---------------- the login page keeps it ----------------


def test_the_login_form_carries_next(anon: TestClient) -> None:
    html = anon.get("/login?next=/library").text
    assert '<input type="hidden" name="next" value="/library">' in html


def test_a_bad_next_never_reaches_the_form(anon: TestClient) -> None:
    html = anon.get("/login?next=//evil.example").text
    assert 'name="next"' not in html


def test_logging_in_goes_back_to_next(anon: TestClient, ali: str) -> None:
    response = log_in_with_next(anon, "/library?path=Study")
    assert response.status_code == 303 and response.headers["location"] == "/library?path=Study"


def test_a_failed_login_keeps_next(anon: TestClient, ali: str) -> None:
    data = {"username": "ali", "password": "Wrong12345", "next": "/library"}
    html = anon.post("/login", data=data).text
    assert '<input type="hidden" name="next" value="/library">' in html


@pytest.mark.parametrize(
    "next_path",
    [
        "https://evil.example",  # another site
        "//evil.example",  # the same, without "https:"
        "/\\evil.example",  # browsers read "\" as "/"
        "javascript:alert(1)",  # not a page at all
        "evil.example",  # not starting with "/"
        "/library\r\nSet-Cookie: x=1",  # a line break could add a header
        "/login",  # the login page itself
        "",
    ],
)
def test_logging_in_never_leaves_the_site(anon: TestClient, ali: str, next_path: str) -> None:
    response = log_in_with_next(anon, next_path)
    assert response.headers["location"] == "/today"


# ---------------- safe_next on its own ----------------


@pytest.mark.parametrize(
    "raw", ["/today", "/library?path=Study&kind=video", "/reports?week=2026-12-06"]
)
def test_our_own_pages_are_accepted(raw: str) -> None:
    assert auth.safe_next(raw) == raw


@pytest.mark.parametrize(
    "raw",
    [
        None,
        42,
        "",
        "today",
        "//x.example",
        "/\\x.example",
        "/a\\b",
        "http://x.example/",
        "/ok\x00",
        "/ok\x7f",
        "/signup",
        "/login?next=/x",
        "/" + "a" * 2000,
    ],
)
def test_everything_else_is_refused(raw: object) -> None:
    assert auth.safe_next(raw) is None
