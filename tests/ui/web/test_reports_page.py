"""Tests for the Reports page (/reports, step R1): the address, the menu, the page."""

from datetime import timedelta

from fastapi.testclient import TestClient
from support.users import backdate_account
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
    backdate_account("ali")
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
    backdate_account("ali")
    html = client.get("/reports").text
    assert "الأسبوع اللي بعده" in html
    assert f'href="/reports?week={this_week()}&amp;trend=' in html  # keeps the chart's field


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
    backdate_account("ali")
    html = use_appearance(client, Appearance(language="en")).get("/reports").text
    assert "Reports" in html
    assert "Previous week" in html
    assert "التقارير" not in html


# ---------------- the trend chart (R2) ----------------


def test_the_chart_is_on_the_page_with_a_table(client: TestClient) -> None:
    start = goals.week_start(entries.today("ali"))
    entries.add_entry("ali", "Study", {"duration": "90"}, start - timedelta(days=7))
    html = client.get("/reports").text
    assert "تطوّر الأسابيع" in html
    assert '<svg class="trend__chart"' in html
    assert "<title>أسبوع" in html  # a tooltip on every week
    assert "اعرض الأرقام" in html


def test_the_field_picker_keeps_the_choice_and_the_week(client: TestClient) -> None:
    backdate_account("ali")
    last = (goals.week_start(entries.today("ali")) - timedelta(days=7)).isoformat()
    html = client.get("/reports", params={"week": last, "trend": "Study/focus"}).text
    assert '<option value="Study/focus" selected>' in html
    assert f'<input type="hidden" name="week" value="{last}">' in html
    assert "&amp;trend=Study%2Ffocus" in html  # the arrows keep the field


def test_a_redirect_keeps_the_chosen_field(client: TestClient) -> None:
    backdate_account("ali")
    start = goals.week_start(entries.today("ali")) - timedelta(days=7)
    middle = (start + timedelta(days=2)).isoformat()
    response = client.get(
        "/reports", params={"week": middle, "trend": "Study/focus"}, follow_redirects=False
    )
    assert response.headers["location"] == f"/reports?week={start.isoformat()}&trend=Study%2Ffocus"


def test_field_names_in_the_chart_are_escaped(client: TestClient) -> None:
    from tracker.core.templates import Field

    categories.add_custom_category("ali", "<i>p</i>", [Field("pages", "number", label="<b>n</b>")])
    html = client.get("/reports", params={"trend": "<i>p</i>/pages"}).text
    assert "<b>n</b>" not in html
    assert "<i>p</i>" not in html


def test_picking_a_field_redraws_the_chart_without_a_button(client: TestClient) -> None:
    """The user's request: no "Show" button, the chart follows the select at once."""
    html = client.get("/reports").text
    form = html[
        html.index('<form class="trend__pick"') : html.index(
            "</form>", html.index('<form class="trend__pick"')
        )
    ]
    assert 'hx-trigger="change"' in form
    assert 'hx-select="#trend"' in form
    assert 'hx-select-oob="#week-switch"' in form  # the arrows keep the new field
    assert 'hx-push-url="true"' in form
    # The only button is the no-JavaScript fallback.
    assert form.count("<button") == 1
    assert "<noscript><button" in form
    assert 'id="trend"' in html
    assert 'id="week-switch"' in html


def test_the_htmx_request_answers_with_the_new_chart(client: TestClient) -> None:
    html = client.get(
        "/reports", params={"trend": "Study/focus"}, headers={"HX-Request": "true"}
    ).text
    assert '<option value="Study/focus" selected>' in html
    assert "متوسط التقييم من 5" in html or "لا يوجد تقرير" in html


def test_a_field_without_data_says_no_report(client: TestClient) -> None:
    """The user's request: an empty chart says so plainly, in a box the chart's size."""
    html = client.get("/reports", params={"trend": "Study/focus"}).text
    assert "لا يوجد تقرير" in html
    assert 'class="trend__none"' in html
    assert '<svg class="trend__chart"' not in html
    assert "اعرض الأرقام" not in html  # no table of empty weeks


# ---------------- R3 + R4 on the page ----------------


def test_time_split_and_streak_are_on_the_page(client: TestClient) -> None:
    start = goals.week_start(entries.today("ali"))
    entries.add_entry("ali", "Study", {"duration": "90"}, start - timedelta(days=7))
    html = client.get("/reports").text
    assert "وين راح وقتك" in html
    assert "100%" in html
    assert "السلسلة الآن" in html


def test_no_time_logged_means_no_split_section(client: TestClient) -> None:
    assert "وين راح وقتك" not in client.get("/reports").text


def test_link_section_is_on_the_page_and_never_says_cause(client: TestClient) -> None:
    html = client.get("/reports").text
    assert "العلاقة بين حقلين" in html
    assert "ما تعني إن واحد يسبب الثاني" in html
    assert 'hx-include="#trend-field"' in html  # picking a link keeps the trend field
    assert 'hx-include="#link-x, #link-y"' in html  # and the other way round


def test_link_choices_are_kept_by_arrows_and_redirects(client: TestClient) -> None:
    backdate_account("ali")
    start = goals.week_start(entries.today("ali")) - timedelta(days=7)
    html = client.get(
        "/reports", params={"week": start.isoformat(), "x": "Study/focus", "y": "Study/duration"}
    ).text
    assert '<select class="input" id="link-x" name="x">' in html
    assert "x=Study%2Ffocus&amp;y=Study%2Fduration" in html
    middle = (start + timedelta(days=2)).isoformat()
    response = client.get(
        "/reports", params={"week": middle, "x": "Study/focus"}, follow_redirects=False
    )
    assert response.headers["location"] == f"/reports?week={start.isoformat()}&x=Study%2Ffocus"


def test_link_field_names_are_escaped(client: TestClient) -> None:
    from tracker.core.templates import Field

    categories.add_custom_category("ali", "<i>p</i>", [Field("n", "number", label="<b>n</b>")])
    html = client.get("/reports", params={"x": "<i>p</i>/n"}).text
    assert "<b>n</b>" not in html
    assert "<i>p</i>" not in html


# ---------------- no week before the account (task 3.3) ----------------


def test_a_week_before_the_account_goes_to_its_first_week(client: TestClient) -> None:
    """?week=1900-01-01 used to show a week of 1899. The account was made today."""
    response = client.get("/reports?week=1900-01-01", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == f"/reports?week={this_week()}"


def test_the_first_week_switches_the_previous_arrow_off(client: TestClient) -> None:
    html = client.get(f"/reports?week={this_week()}").text
    assert 'aria-disabled="true"' in html and "ما فيه أسابيع قبل هذا" in html
    earlier = goals.week_start(entries.today("ali")) - timedelta(days=7)
    assert f"/reports?week={earlier.isoformat()}" not in html


def test_an_older_entry_keeps_its_week_open(client: TestClient) -> None:
    """Entries brought over from the old files can be older than the account."""
    old_day = entries.today("ali") - timedelta(days=60)
    entries.add_entry("ali", "Study", {"duration": "30"}, entry_date=old_day)
    week = goals.week_start(old_day).isoformat()
    assert client.get(f"/reports?week={week}", follow_redirects=False).status_code == 200
