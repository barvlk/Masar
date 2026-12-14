"""Tests for the web app skeleton: the design page, HTMX partials, static files, templating."""

import os
import re
from datetime import date

import pytest
from fastapi.testclient import TestClient
from support.web_client import use_appearance

from tracker.core.entries import Entry
from tracker.ui.web import appearance, labels
from tracker.ui.web.routes import design
from tracker.ui.web.templating import icon, templates


def test_design_page_is_arabic_and_right_to_left(client: TestClient) -> None:
    response = client.get("/design")
    assert response.status_code == 200
    assert '<html lang="ar" dir="rtl"' in response.text


def test_design_page_marks_the_current_nav_item(client: TestClient) -> None:
    assert 'aria-current="page"' in client.get("/design").text


def test_quote_partial_is_only_a_fragment(client: TestClient) -> None:
    """HTMX swaps this into the page, so it must not be a whole page."""
    response = client.get("/design/quote", params={"n": 1})
    assert response.status_code == 200
    assert 'id="quote"' in response.text
    assert "<html" not in response.text


@pytest.mark.parametrize("n", [0, 3, -1, 99])
def test_any_quote_number_works(client: TestClient, n: int) -> None:
    """Numbers wrap around the list, so no number can crash the page."""
    assert client.get("/design/quote", params={"n": n}).status_code == 200


def test_quote_number_must_be_a_number(client: TestClient) -> None:
    """FastAPI checks the type from the function's type hint (n: int)."""
    assert client.get("/design/quote", params={"n": "abc"}).status_code == 422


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


# ---------------- signature element: "خط الأسبوع" ----------------


def test_design_page_shows_the_week_path_only(client: TestClient) -> None:
    html = client.get("/design").text
    assert "أسبوعك" in html
    assert "طريق الهدف" not in html  # the ideas we didn't pick are gone


def test_sample_week_is_drawn_right_to_left() -> None:
    """Sunday sits on the right (biggest x), Saturday on the left."""
    days = design._sample_week_context("ar")["week_days"]
    xs = [day["x"] for day in days]
    assert xs == sorted(xs, reverse=True)


def test_sample_week_states() -> None:
    """Logged days are done, an empty past day is missed, days after today are future."""
    days = design._sample_week_context("ar")["week_days"]
    assert [day["state"] for day in days] == [
        *["done", "done", "missed", "done", "done"],
        *["future", "future"],
    ]


def test_line_lights_up_only_between_two_logged_days() -> None:
    segments = design._sample_week_context("ar")["week_segments"]
    # Sun-Mon done, Mon-Tue no (Tue missed), Tue-Wed no, Wed-Thu done, then future.
    assert [segment["done"] for segment in segments] == [True, False, False, True, False, False]


# ---------------- quick log ----------------


@pytest.fixture(autouse=True)
def fresh_demo_entries(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test starts from the same demo data: one earlier Study entry."""
    start = [Entry("demo0", date(2026, 12, 13), "Study", {"subject": "رياضيات"})]
    monkeypatch.setattr(design, "_demo_entries", start)


def test_log_window_shows_presets_for_the_main_field(client: TestClient) -> None:
    html = client.get("/design/log/study").text
    for minutes in ("15", "30", "45", "60", "90"):
        assert f'value="{minutes}"' in html
    assert "رقم آخر" in html
    assert "<html" not in html  # a fragment for the window, not a page


def test_log_window_hides_the_other_fields_under_more_details(client: TestClient) -> None:
    html = client.get("/design/log/study").text
    details = html[html.index("<details") :]
    assert 'name="subject"' in details
    assert 'name="focus"' in details


def test_log_window_fills_in_the_last_subject(client: TestClient) -> None:
    assert 'value="رياضيات"' in client.get("/design/log/study").text


def test_unknown_category_is_404(client: TestClient) -> None:
    assert client.get("/design/log/../../etc").status_code == 404
    assert client.get("/design/log/nope").status_code == 404


def test_two_taps_save_and_update_the_card(client: TestClient) -> None:
    """Pick 45, press save: the card says 45 minutes, a toast appears, the window closes."""
    response = client.post("/design/log/study", data={"duration": "45"})
    assert response.status_code == 200
    assert response.headers["HX-Trigger"] == "log-saved"
    assert 'id="card-study"' in response.text
    assert "45 دقيقة" in response.text
    assert 'hx-swap-oob="beforeend:#toasts"' in response.text


def test_other_number_is_used_when_chosen(client: TestClient) -> None:
    data = {"duration": "other", "duration__other": "25"}
    assert "25 دقيقة" in client.post("/design/log/study", data=data).text


def test_card_adds_up_todays_sessions(client: TestClient) -> None:
    client.post("/design/log/study", data={"duration": "30"})
    assert "75 دقيقة" in client.post("/design/log/study", data={"duration": "45"}).text


def test_empty_save_comes_back_into_the_window_with_a_message(client: TestClient) -> None:
    response = client.post("/design/log/study", data={})
    assert response.headers["HX-Retarget"] == "#log-dialog-body"
    assert "HX-Trigger" not in response.headers  # the window stays open
    assert labels.t("quicklog.need_value", "ar") in response.text


def test_bad_value_names_the_field_and_keeps_what_was_typed(client: TestClient) -> None:
    data = {"duration": "other", "duration__other": "abc", "subject": "فيزياء"}
    html = client.post("/design/log/study", data=data).text
    assert labels.t("quicklog.bad_value", "ar", field="المدة") in html
    assert 'value="abc"' in html
    assert 'value="فيزياء"' in html


def test_typed_text_is_escaped(client: TestClient) -> None:
    """A subject with HTML in it comes back as text, never as a tag."""
    data = {"duration": "other", "duration__other": "x", "subject": "<script>x</script>"}
    html = client.post("/design/log/study", data=data).text
    assert "<script>x</script>" not in html
    assert "&lt;script&gt;" in html


# ---------------- language ----------------


@pytest.fixture
def english(client: TestClient) -> TestClient:
    """The logged-in test browser, after choosing English in Settings."""
    return use_appearance(client, appearance.Appearance(language="en"))


def test_arabic_and_right_to_left_by_default(client: TestClient) -> None:
    html = client.get("/design").text
    assert '<html lang="ar" dir="rtl"' in html
    assert "4 من 7 أيام" in html


def test_english_is_left_to_right(english: TestClient) -> None:
    html = english.get("/design").text
    assert '<html lang="en" dir="ltr"' in html
    assert "4 of 7 days" in html
    assert "Your week" in html


def test_english_week_starts_on_the_left(english: TestClient) -> None:
    """Sunday is where the reader starts: right in Arabic, left in English."""
    arabic = [day["x"] for day in design._sample_week_context("ar")["week_days"]]
    english_xs = [day["x"] for day in design._sample_week_context("en")["week_days"]]
    assert arabic == sorted(arabic, reverse=True)
    assert english_xs == sorted(english_xs)


def test_quick_log_in_english(english: TestClient) -> None:
    html = english.get("/design/log/study").text
    assert "45 min" in html
    assert "Other number" in html
    assert 'value="45"' in html  # the data never changes with the language


def test_saved_card_in_english(english: TestClient) -> None:
    assert "Today: 45 min" in english.post("/design/log/study", data={"duration": "45"}).text


def test_typing_arabic_digits_is_still_accepted(client: TestClient) -> None:
    data = {"duration": "other", "duration__other": "٢٥"}
    assert "25 دقيقة" in client.post("/design/log/study", data=data).text


def test_tampered_language_cookie_is_ignored_and_never_echoed(client: TestClient) -> None:
    client.cookies.set(appearance.COOKIE_NAME, 'language:"><script>x</script>')
    html = client.get("/design").text
    assert '<html lang="ar" dir="rtl"' in html
    assert "<script>x</script>" not in html


def test_no_arabic_indic_digits_anywhere(client: TestClient) -> None:
    """Western digits only, in both languages."""
    html = client.get("/design").text
    assert not any("\u0660" <= char <= "\u0669" for char in html)


# ---------------- quote (review round 2) ----------------


def test_quote_is_above_the_week_path_without_a_card(client: TestClient) -> None:
    html = client.get("/design").text
    assert html.index('id="quote"') < html.index("أسبوعك")
    assert 'class="quote swap-in"' in html  # plain text on the page, not a "card"


def test_quote_has_no_source_line(client: TestClient) -> None:
    html = client.get("/design").text
    assert "مثل عربي" not in html
    assert "قول مأثور" not in html


def test_tapping_the_quote_loads_the_next_one(client: TestClient) -> None:
    """The quote itself is the button: it asks for the next quote and replaces itself."""
    html = client.get("/design/quote", params={"n": 0}).text
    assert html.lstrip().startswith("<button")
    assert 'hx-get="/design/quote?n=1"' in html
    assert 'hx-target="this"' in html


def test_quotes_change_in_turn(client: TestClient) -> None:
    texts = {client.get("/design/quote", params={"n": n}).text for n in range(3)}
    assert len(texts) == 3


def test_quote_has_no_hint_text(client: TestClient) -> None:
    """Removed at the user's request: the quote alone, no "tap for another" line."""
    assert "اضغط لاقتباس ثاني" not in client.get("/design").text


def test_button_examples_are_back(client: TestClient) -> None:
    assert "الأزرار" in client.get("/design").text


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
