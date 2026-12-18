"""Tests for the Reports page (/reports, step R1): the address, the menu, the page."""

from datetime import timedelta

from fastapi.testclient import TestClient
from support.web_client import use_appearance

from tracker.core import categories, entries, goals
from tracker.ui.web.appearance import Appearance


def this_week() -> str:
    return goals.week_start(entries.today("ali")).isoformat()


def test_reports_page_opens(client: TestClient) -> None:
    response = client.get("/reports")
    assert response.status_code == 200
    assert "التقارير" in response.text
    assert "مذاكرة" in response.text  # ali's Study card


def test_logged_out_visitor_is_sent_to_login(anon: TestClient) -> None:
    response = anon.get("/reports", follow_redirects=False)
    assert response.status_code in (303, 307)
    assert "/login" in response.headers["location"]


def test_menu_links_to_reports_and_marks_it(client: TestClient) -> None:
    html = client.get("/reports").text
    assert 'href="/reports" aria-current="page"' in html
    assert 'href="/reports"' in client.get("/today").text


def test_a_bad_week_goes_back_to_the_default(client: TestClient) -> None:
    for bad in ("nonsense", "2026-13-40", "<script>"):
        response = client.get("/reports", params={"week": bad}, follow_redirects=False)
        assert response.status_code == 303
        assert response.headers["location"] == "/reports"


def test_a_day_inside_a_week_goes_to_its_first_day(client: TestClient) -> None:
    start = goals.week_start(entries.today("ali")) - timedelta(days=7)
    middle = (start + timedelta(days=3)).isoformat()
    response = client.get("/reports", params={"week": middle}, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == f"/reports?week={start.isoformat()}"


def test_a_future_week_goes_to_this_week(client: TestClient) -> None:
    future = (goals.week_start(entries.today("ali")) + timedelta(days=21)).isoformat()
    response = client.get("/reports", params={"week": future}, follow_redirects=False)
    assert response.headers["location"] == f"/reports?week={this_week()}"


def test_this_week_says_so_far_and_has_no_next_arrow(client: TestClient) -> None:
    html = client.get("/reports", params={"week": this_week()}).text
    assert "هذا الأسبوع، للحين" in html
    assert "الأسبوع اللي بعده" not in html
    assert "الأسبوع اللي قبله" in html


def test_last_week_has_both_arrows(client: TestClient) -> None:
    html = client.get("/reports").text
    assert "الأسبوع اللي بعده" in html
    assert f'href="/reports?week={this_week()}"' in html


def test_numbers_and_change_show_on_the_page(client: TestClient) -> None:
    start = goals.week_start(entries.today("ali"))
    entries.add_entry("ali", "Study", {"duration": "60"}, start - timedelta(days=14))
    entries.add_entry("ali", "Study", {"duration": "90"}, start - timedelta(days=7))
    html = client.get("/reports").text
    assert "1.5 ساعة" in html
    assert "↑ 50%" in html
    assert "1 من 7 أيام" in html


def test_path_names_are_escaped(client: TestClient) -> None:
    from tracker.core.templates import Field

    categories.add_custom_category("ali", "<b>x</b>", [Field("pages", "number")])
    html = client.get("/reports").text
    assert "&lt;b&gt;x&lt;/b&gt;" in html
    assert "<b>x</b>" not in html


def test_no_paths_shows_a_hint(client: TestClient) -> None:
    categories.archive_category("ali", "Study")
    html = client.get("/reports").text
    assert "ما عندك مسارات" in html


def test_english_page(client: TestClient) -> None:
    html = use_appearance(client, Appearance(language="en")).get("/reports").text
    assert "Reports" in html
    assert "Previous week" in html
    assert "التقارير" not in html
