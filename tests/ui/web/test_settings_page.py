"""Tests for the settings page: appearance options, saving, and applying them to every page."""

import re

import pytest
from fastapi.testclient import TestClient

from tracker.ui.web import appearance
from tracker.ui.web.app import create_app
from tracker.ui.web.appearance import Appearance

CHOICES = {
    "theme": "light",
    "font_scale": "1.125",
    "overlay": "0.5",
    "blur": "10",
    "digits": "latin",
}


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())


def client_with(chosen: Appearance) -> TestClient:
    """A test browser that already saved `chosen` in Settings."""
    return TestClient(create_app(), cookies={appearance.COOKIE_NAME: appearance.to_cookie(chosen)})


def test_settings_page_has_every_look_option(client: TestClient) -> None:
    html = client.get("/settings").text
    for name in ("theme", "font_scale", "digits", "overlay", "blur"):
        assert f'name="{name}"' in html


def test_settings_is_the_current_nav_item(client: TestClient) -> None:
    html = client.get("/settings").text
    assert 'href="/settings" aria-current="page"' in html


def test_saved_choices_come_back_selected() -> None:
    html = client_with(Appearance(theme="dark", font_scale=1.25)).get("/settings").text
    # \s+ = any spaces or new lines between the attributes.
    assert re.search(r'value="dark"\s+checked', html)
    assert re.search(r'value="1.25"\s+checked', html)
    assert not re.search(r'value="light"\s+checked', html)


def test_save_bar_is_there_but_hidden_until_a_change(client: TestClient) -> None:
    """The bar starts without "is-visible"; app.js adds it only when something changes."""
    html = client.get("/settings").text
    assert 'class="save-bar" data-save-bar' in html
    assert "is-visible" not in html


def test_appearance_options_left_the_design_page(client: TestClient) -> None:
    assert 'name="font_scale"' not in client.get("/design").text


# ---------------- saving ----------------


def test_save_sets_the_cookie_and_answers_with_a_toast(client: TestClient) -> None:
    response = client.post("/settings/appearance", data=CHOICES)
    assert response.status_code == 200
    assert response.headers["HX-Trigger"] == "settings-saved"
    assert 'class="toast"' in response.text
    saved = appearance.from_cookie(response.cookies[appearance.COOKIE_NAME])
    assert saved == Appearance("light", 1.125, 0.5, 10, "latin")


def test_cookie_is_http_only_and_same_site_lax(client: TestClient) -> None:
    header = client.post("/settings/appearance", data=CHOICES).headers["set-cookie"]
    assert "HttpOnly" in header
    assert "SameSite=lax" in header


def test_tampered_form_can_only_save_allowed_values(client: TestClient) -> None:
    data = {"theme": "<b>", "font_scale": "9", "overlay": "5", "blur": "-3", "digits": "x"}
    response = client.post("/settings/appearance", data=data)
    assert appearance.from_cookie(response.cookies[appearance.COOKIE_NAME]) == appearance.DEFAULT


def test_changing_digits_reloads_the_page(client: TestClient) -> None:
    """Numbers are drawn by the server, so new digits need a fresh page."""
    response = client.post("/settings/appearance", data={**CHOICES, "digits": "arabic"})
    assert response.headers["HX-Refresh"] == "true"


def test_other_changes_do_not_reload(client: TestClient) -> None:
    assert "HX-Refresh" not in client.post("/settings/appearance", data=CHOICES).headers


# ---------------- applied on every page ----------------


@pytest.mark.parametrize("page", ["/design", "/settings"])
def test_saved_look_is_applied_before_the_first_paint(page: str) -> None:
    html = client_with(Appearance("light", 1.25, 0.4, 12, "latin")).get(page).text
    assert 'data-theme="light"' in html
    assert "--font-scale: 1.25;" in html
    assert "--overlay-opacity: 0.4;" in html
    assert "--bg-blur: 12px;" in html


def test_system_theme_leaves_the_choice_to_the_device(client: TestClient) -> None:
    """No data-theme from the server: theme-init.js reads the device setting."""
    assert "data-theme=" not in client.get("/design").text


def test_tampered_cookie_never_reaches_the_css() -> None:
    """Values written into <style> are checked numbers, so CSS or HTML can't sneak in."""
    evil = "font_scale:1;}body{display:none|blur:1px;color:red|theme:</style><script>"
    html = TestClient(create_app(), cookies={appearance.COOKIE_NAME: evil}).get("/design").text
    assert "display:none" not in html
    assert "<script>" not in html.split("</style>")[0]
    assert "--font-scale: 1.0;" in html
