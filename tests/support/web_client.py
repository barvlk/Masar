"""Helpers for the web tests: build a test browser, log it in, read CSRF tokens."""

import re

from fastapi.testclient import TestClient
from support.cli_session import PASSWORD

from tracker.ui.web import appearance, csrf
from tracker.ui.web.app import create_app

TEST_SECRET = "test-only-secret-key"


def make_client() -> TestClient:
    """A fresh app and a test browser talking to it (no real server is started)."""
    return TestClient(create_app(secret_key=TEST_SECRET, dev=True))


def csrf_from(html: str) -> str:
    """Read the CSRF token a page carries in <meta name="csrf-token">."""
    match = re.search(r'<meta name="csrf-token" content="([^"]+)"', html)
    assert match, "page has no CSRF token"
    return match.group(1)


def log_in(client: TestClient, username: str = "ali", password: str = PASSWORD) -> None:
    """Log the test browser in through the real login form, then keep the new CSRF token."""
    token = csrf_from(client.get("/login").text)
    client.post("/login", data={"username": username, "password": password, "csrf_token": token})
    # Login gives the session a new token, so read it again from an inside page.
    client.headers[csrf.HEADER] = csrf_from(client.get("/settings").text)
    # Act like HTMX, as the pages do: the token in a header, and HX-Request. Without it,
    # a form post is a plain one and gets a redirect (see templating.is_htmx).
    client.headers[HTMX_HEADER] = "true"


HTMX_HEADER = "HX-Request"


def use_appearance(client: TestClient, chosen: appearance.Appearance) -> TestClient:
    """Pretend this browser saved `chosen` in Settings (sets the appearance cookie)."""
    client.cookies.set(appearance.COOKIE_NAME, appearance.to_cookie(chosen))
    return client


def plain(html: str) -> str:
    """The HTML without the marks that isolate user text (<bdi> and the invisible pair).

    For tests about WHAT is written. That the marks are there is test_bidi.py's job.
    """
    return re.sub("</?bdi>|[\u2068\u2069]", "", html)
