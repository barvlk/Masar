"""Tests for the error pages (ui/web/errors.py): 404, 405, 500 in the app's own look.

Before: every error was raw JSON ({"detail":"Not Found"}), in English, with no way back.
"""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError
from support.web_client import TEST_SECRET, use_appearance

from tracker.core import resources
from tracker.ui.web import auth, errors
from tracker.ui.web.app import create_app
from tracker.ui.web.appearance import Appearance


def test_a_missing_page_is_the_apps_own_page(anon: TestClient) -> None:
    response = anon.get("/no-such-page")
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("text/html")
    html = response.text
    assert "<title>الصفحة مو موجودة · مسار</title>" in html
    assert 'dir="rtl"' in html
    assert 'href="/"' in html and "ارجع للرئيسية" in html  # a way back
    assert '"detail"' not in html


def test_the_error_page_follows_the_chosen_language(anon: TestClient) -> None:
    use_appearance(anon, Appearance(language="en"))
    html = anon.get("/no-such-page").text
    assert "<title>Page not found · Masar</title>" in html and 'dir="ltr"' in html


def test_error_pages_have_the_security_headers(anon: TestClient) -> None:
    headers = anon.get("/no-such-page").headers
    assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]
    assert headers["Cache-Control"] == "no-store"


def test_htmx_gets_a_short_text_not_a_page(client: TestClient) -> None:
    """HTMX doesn't put a 404 in the page, so a full page would be wasted."""
    response = client.get("/no-such-page")  # the client sends HX-Request
    assert response.status_code == 404
    assert response.text == "الصفحة مو موجودة"


def test_a_program_asking_for_json_gets_json(anon: TestClient) -> None:
    response = anon.get("/no-such-page", headers={"Accept": "application/json"})
    assert response.status_code == 404
    assert response.json() == {"detail": "Not Found"}


def test_a_browser_never_gets_json(anon: TestClient) -> None:
    browser_accept = "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8"
    response = anon.get("/no-such-page", headers={"Accept": browser_accept})
    assert response.headers["content-type"].startswith("text/html")


def test_a_wrong_method_keeps_its_allow_header(anon: TestClient) -> None:
    """GET /logout (a POST-only address): the general page, and the Allow header HTTP needs."""
    response = anon.get("/logout")
    assert response.status_code == 405
    assert response.headers["allow"] == "POST"
    assert "ما قدرنا نكمل الطلب" in response.text


def test_someone_elses_entry_shows_the_404_page(client: TestClient) -> None:
    del client.headers["HX-Request"]
    response = client.get("/today/entries/not-mine/edit")
    assert response.status_code == 404
    assert "الصفحة مو موجودة" in response.text


def test_the_page_never_shows_the_errors_details(anon: TestClient) -> None:
    html = anon.get("/no-such-page").text
    assert "Not Found" not in html  # the exception's own text stays out of the page


# ---------------- crashes (500) ----------------


def crashing_app() -> FastAPI:
    """The real app plus one address that crashes, with a secret in its error message."""
    app = create_app(secret_key=TEST_SECRET, dev=True)

    @app.get("/boom")
    def boom() -> None:
        raise RuntimeError("secret detail: database password is hunter2")

    return app


def crash(**headers: str):
    # raise_server_exceptions=False: answer like the real server (which logs the error)
    # instead of raising it inside the test.
    browser = TestClient(crashing_app(), raise_server_exceptions=False)
    return browser.get("/boom", headers=headers)


def test_a_crash_is_the_apps_own_500_page() -> None:
    response = crash()
    assert response.status_code == 500
    assert "<title>صار خطأ عندنا · مسار</title>" in response.text
    assert 'href="/"' in response.text


def test_a_crash_never_shows_its_details() -> None:
    html = crash().text
    assert "hunter2" not in html and "RuntimeError" not in html and "Traceback" not in html


@pytest.mark.parametrize(
    "headers", [{}, {"HX-Request": "true"}, {"Accept": "application/json"}], ids=str
)
def test_a_database_error_on_a_real_page_shows_nothing_of_it(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, headers: dict
) -> None:
    """The worst leak: SQLAlchemy's error text holds the query, its values and file paths."""

    def broken(*_args: object, **_kwargs: object) -> None:
        raise OperationalError(
            "SELECT secret FROM users", {"name": "ali"}, Exception("C:/masar.db")
        )

    monkeypatch.setattr(resources, "list_resources", broken)
    browser = TestClient(client.app, raise_server_exceptions=False, cookies=client.cookies)
    response = browser.get("/library", headers=headers)
    assert response.status_code == 500
    sent = response.text + str(response.headers)
    for detail in ("SELECT", "secret", "masar.db", "OperationalError", "sqlalche", "Traceback"):
        assert detail not in sent


def test_a_crash_page_has_the_security_headers() -> None:
    """The crash answer skips every middleware, so it adds the headers itself."""
    headers = crash().headers
    assert "script-src 'self'" in headers["Content-Security-Policy"]
    assert headers["X-Frame-Options"] == "DENY"
    assert headers["Cache-Control"] == "no-store"


def test_the_crash_page_needs_no_database(monkeypatch: pytest.MonkeyPatch) -> None:
    """A crash is often the database being down: the page must not ask it anything."""

    def database_down(*_args: object) -> None:
        raise RuntimeError("database is down")

    monkeypatch.setattr(auth, "session_user", database_down)
    response = crash()
    assert response.status_code == 500 and "صار خطأ عندنا" in response.text


def test_the_crash_page_follows_the_cookies_language() -> None:
    browser = TestClient(crashing_app(), raise_server_exceptions=False)
    use_appearance(browser, Appearance(language="en"))
    assert "Something went wrong on our side" in browser.get("/boom").text


def test_if_even_the_page_fails_plain_text_is_sent(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(_name: str) -> None:
        raise RuntimeError("template folder missing")

    monkeypatch.setattr(errors.templates.env, "get_template", broken)
    response = crash()
    assert response.status_code == 500
    assert response.text == "500 Internal Server Error"


def test_htmx_crash_is_a_short_text() -> None:
    response = crash(**{"HX-Request": "true"})
    assert response.status_code == 500 and response.text == "صار خطأ عندنا"


@pytest.mark.parametrize(
    ("status", "key"),
    [(404, "error.not_found"), (500, "error.server"), (503, "error.server"), (405, "error.other")],
)
def test_each_status_has_its_words(status: int, key: str) -> None:
    assert errors.page_key(status) == key
