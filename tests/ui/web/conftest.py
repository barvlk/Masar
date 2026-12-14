"""Fixtures for the web tests: test browsers, logged out and logged in.

Every test app has its own fixed secret key and dev mode (plain http, so the test
browser keeps the session cookie). Data goes to tmp_path, set up by tests/conftest.py.
The helpers themselves live in tests/support/web_client.py.
"""

import pytest
from fastapi.testclient import TestClient
from support.web_client import csrf_from, log_in, make_client

from tracker.ui.web import csrf


@pytest.fixture
def anon() -> TestClient:
    """A visitor who is NOT logged in, with a valid CSRF token for the login/sign-up forms."""
    client = make_client()
    client.headers[csrf.HEADER] = csrf_from(client.get("/login").text)
    return client


@pytest.fixture
def client(ali: str) -> TestClient:
    """A test browser logged in as 'ali' (who has the Study template), CSRF token included."""
    browser = make_client()
    log_in(browser, ali)
    return browser
