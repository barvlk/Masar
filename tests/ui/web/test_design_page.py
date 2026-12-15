"""Tests for the web skeleton through the /design workbench: page shell, static files,
templating, language and direction. (The real pages have their own test files.)"""

import os
import re

import pytest
from fastapi.testclient import TestClient
from support.web_client import use_appearance

from tracker.ui.web import appearance
from tracker.ui.web.templating import icon, templates


def test_design_page_is_arabic_and_right_to_left(client: TestClient) -> None:
    response = client.get("/design")
    assert response.status_code == 200
    assert '<html lang="ar" dir="rtl"' in response.text


def test_design_page_has_the_sample_week_and_the_buttons(client: TestClient) -> None:
    html = client.get("/design").text
    assert "أسبوعك" in html
    assert "4 من 7 أيام" in html
    assert "الأزرار" in html


def test_design_page_is_not_in_the_menu(client: TestClient) -> None:
    assert 'href="/design"' not in client.get("/today").text


def test_toast_partial(client: TestClient) -> None:
    response = client.get("/design/toast")
    assert 'class="toast"' in response.text
    assert "<html" not in response.text


@pytest.mark.parametrize(
    "path",
    [
        "/static/css/theme.css",
        "/static/css/components.css",
        "/static/js/htmx.min.js",
        "/static/js/app.js",
        "/static/js/theme-init.js",
        "/static/fonts/ibm-plex-sans-arabic-arabic-400.woff2",
        "/static/icons/sun.svg",
    ],
)
def test_static_files_are_served_locally(client: TestClient, path: str) -> None:
    """Fonts, icons and htmx come from our own server, never a CDN."""
    assert client.get(path).status_code == 200


def test_api_docs_are_switched_off(client: TestClient) -> None:
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404


def test_page_loads_nothing_from_other_sites(client: TestClient) -> None:
    # xmlns in an SVG is a name (a namespace), not a link: the browser never loads it.
    html = client.get("/design").text.replace('xmlns="http://www.w3.org/2000/svg"', "")
    assert "http://" not in html
    assert "https://" not in html


# ---------------- templating ----------------


def test_autoescape_is_on() -> None:
    """User text like <script> must come out as harmless text (XSS defense)."""
    template = templates.env.from_string("<p>{{ name }}</p>")
    html = template.render(name='<script>alert("x")</script>')
    assert "<script>" not in html
    assert "&lt;script&gt;" in html


def test_icon_is_inline_svg_with_our_class() -> None:
    svg = str(icon("sun"))
    assert svg.startswith('<svg class="icon" aria-hidden="true"')
    assert "lucide" not in svg  # the license comment and Lucide's class were removed


@pytest.mark.parametrize("bad", ["../theme", "sun/../../x", "Sun", "sun.svg", ""])
def test_icon_refuses_names_that_could_leave_the_folder(bad: str) -> None:
    with pytest.raises(ValueError, match="Bad icon name"):
        icon(bad)


# ---------------- language and direction ----------------


def test_english_is_left_to_right(client: TestClient) -> None:
    html = use_appearance(client, appearance.Appearance(language="en")).get("/design").text
    assert '<html lang="en" dir="ltr"' in html
    assert "4 of 7 days" in html
    assert "Your week" in html


def test_tampered_language_cookie_is_ignored_and_never_echoed(client: TestClient) -> None:
    client.cookies.set(appearance.COOKIE_NAME, 'language:"><script>x</script>')
    html = client.get("/design").text
    assert '<html lang="ar" dir="rtl"' in html
    assert "<script>x</script>" not in html


def test_no_arabic_indic_digits_anywhere(client: TestClient) -> None:
    """Western digits only, in both languages."""
    html = client.get("/design").text
    assert not any("٠" <= char <= "٩" for char in html)


# ---------------- browser caching ----------------


def test_static_links_carry_a_content_fingerprint(client: TestClient) -> None:
    """A changed CSS file gets a new link, so no browser keeps showing the old one."""
    html = client.get("/design").text
    assert re.search(r'href="/static/css/theme\.css\?v=[0-9a-f]{10}"', html)
    assert re.search(r'src="/static/js/app\.js\?v=[0-9a-f]{10}"', html)


def test_fingerprint_changes_when_the_file_changes(tmp_path, monkeypatch) -> None:  # noqa: ANN001
    from tracker.ui.web import templating

    monkeypatch.setattr(templating, "STATIC_DIR", tmp_path)
    file = tmp_path / "a.css"
    file.write_text("body { color: red; }", encoding="utf-8")
    first = templating.static_url("a.css")
    file.write_text("body { color: blue; }", encoding="utf-8")
    os.utime(file, ns=(file.stat().st_atime_ns, file.stat().st_mtime_ns + 1_000_000))
    assert templating.static_url("a.css") != first


def test_static_files_must_be_checked_before_reuse(client: TestClient) -> None:
    assert client.get("/static/css/theme.css").headers["Cache-Control"] == "no-cache"


def test_static_url_refuses_paths_outside_static() -> None:
    from tracker.ui.web import templating

    with pytest.raises(ValueError, match="Not a static file"):
        templating.static_url("../app.py")
