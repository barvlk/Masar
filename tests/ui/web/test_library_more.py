"""Tests for the library review round (items 1-12): the 422 on edit, the path filter,
security, the look, kinds, the archive, "to try", search, subjects, and entries that
name the resource they used. Earlier library tests are in test_library_page.py.
"""

import json
import re
from html import unescape

import pytest
from fastapi.testclient import TestClient
from support.users import PASSWORD, new_account

from tracker.core import categories, entries, resources
from tracker.core.templates import Field
from tracker.ui.web import labels, templating


def add(title: str, path: str = "Study", **fields: str) -> resources.Resource:
    """One of ali's resources (Study by default)."""
    return resources.add_resource("ali", path, title, **fields)


def form(**fields: str) -> dict[str, str]:
    """The whole add/edit form, Study by default."""
    blank = {"path": "Study", "title": "", "url": "", "rating": "", "note": ""}
    return blank | {"kind": "", "subject": ""} | fields


# ---------------- 1. the edit button's 422 ----------------


def test_edit_with_empty_view_values_is_200(client: TestClient) -> None:
    """What htmx really sends: the list's hx-vals, empty, in the address."""
    item = add("Calculus")
    url = f"/library/{item.resource_id}/edit?_archived=&_filter=&_kind=&_q="
    response = client.get(url)
    assert response.status_code == 200
    assert 'value="Calculus"' in response.text


def test_edit_keeps_the_open_view_in_its_hidden_fields(client: TestClient) -> None:
    item = add("Calculus", kind="book")
    url = f"/library/{item.resource_id}/edit?_filter=Study&_kind=book&_q=calc&_archived=yes"
    html = client.get(url).text
    assert '<input type="hidden" name="_filter" value="Study">' in html
    assert '<input type="hidden" name="_kind" value="book">' in html
    assert '<input type="hidden" name="_q" value="calc">' in html
    assert '<input type="hidden" name="_archived" value="1">' in html


def test_the_edit_url_htmx_builds_from_the_page_works(client: TestClient) -> None:
    """Read the hx-vals the page really draws, build the GET like htmx does, open it.

    The old tests opened the edit URL without the values, so they never saw the 422.
    """
    item = add("Calculus")
    html = client.get("/library").text
    raw = re.search(r"hx-vals='([^']*)'\s+hx-target=\"#library-body\"", html).group(1)
    values = json.loads(unescape(raw))
    response = client.get(f"/library/{item.resource_id}/edit", params=values)
    assert response.status_code == 200


@pytest.mark.parametrize("value", ["", "xyz", "0", "1", "true"])
def test_the_archived_flag_never_gives_422(client: TestClient, value: str) -> None:
    assert client.get("/library", params={"archived": value}).status_code == 200


@pytest.mark.parametrize("action", ["rate", "archive"])
def test_posts_with_empty_view_values_work(client: TestClient, action: str) -> None:
    item = add("Calculus")
    data = {"rating": "4", "_filter": "", "_archived": "", "_kind": "", "_q": ""}
    assert client.post(f"/library/{item.resource_id}/{action}", data=data).status_code == 200


# ---------------- 2. the path filter ----------------


def test_an_unknown_path_goes_to_all(client: TestClient) -> None:
    response = client.get("/library?path=xyz", follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"] == "/library"


def test_an_unknown_path_keeps_the_other_filters(client: TestClient) -> None:
    response = client.get("/library?path=xyz&kind=book&archived=1", follow_redirects=False)
    assert response.headers["location"] == "/library?kind=book&archived=1"


def test_an_archived_paths_address_opens_the_archive(client: TestClient) -> None:
    categories.add_template("ali", "Gym")
    categories.archive_category("ali", "Gym")
    response = client.get("/library?path=gym", follow_redirects=False)
    assert response.headers["location"] == "/library?path=Gym&archived=1"


def test_an_unknown_kind_is_dropped(client: TestClient) -> None:
    response = client.get("/library?kind=video", follow_redirects=False)
    assert response.headers["location"] == "/library"


def test_a_custom_arabic_path_filters_by_its_name(client: TestClient) -> None:
    categories.add_custom_category("ali", "قراءة", [Field("pages", "number")])
    add("كتاب جميل", path="قراءة")
    add("Calculus")
    html = client.get("/library", params={"path": "قراءه"}).text  # ة/ه: the same path
    assert "كتاب جميل" in html and "Calculus" not in html


def test_nothing_can_be_added_to_an_archived_path(client: TestClient) -> None:
    categories.add_template("ali", "Gym")
    categories.archive_category("ali", "Gym")
    html = client.post("/library/new", data=form(path="Gym", title="Squats")).text
    assert 'id="error-path"' in html
    assert resources.list_resources("ali", include_archived=True) == []


def test_nothing_can_be_added_to_someone_elses_path(client: TestClient) -> None:
    new_account("sara", PASSWORD)
    categories.add_template("sara", "Water")  # ali has no Water path
    html = client.post("/library/new", data=form(path="Water", title="Bottle")).text
    assert 'id="error-path"' in html
    assert resources.list_resources("sara") == []
    assert resources.list_resources("ali") == []


# ---------------- 3. security ----------------


@pytest.mark.parametrize(
    ("method", "action"),
    [
        ("get", "edit"),
        ("post", "edit"),
        ("post", "rate"),
        ("post", "archive"),
        ("post", "restore"),
        ("post", "delete"),
    ],
)
def test_someone_elses_resource_is_always_404(client: TestClient, method: str, action: str) -> None:
    new_account("sara", PASSWORD)
    categories.add_template("sara", "Study")
    hers = resources.add_resource("sara", "Study", "Sara's notes", rating="2")
    resources.archive_resource("sara", hers.resource_id)  # so even delete would be allowed
    url = f"/library/{hers.resource_id}/{action}"
    data = form(title="Mine now", rating="5")
    response = client.get(url) if method == "get" else client.post(url, data=data)
    assert response.status_code == 404
    [kept] = resources.list_resources("sara", include_archived=True)
    assert (kept.title, kept.rating, kept.archived) == ("Sara's notes", 2, True)


def test_titles_notes_and_subjects_are_escaped_everywhere(client: TestClient) -> None:
    evil = '<script>alert("x")</script>'
    item = add(evil, note=f"{evil} ' \"", subject=evil, rating="4")
    page = client.get("/library").text
    window = client.get(f"/library/{item.resource_id}/edit").text
    resources.archive_resource("ali", item.resource_id)
    archive = client.get("/library?archived=1").text  # the delete button's hx-confirm
    for html in (page, window, archive):
        assert "<script>alert" not in html
        assert "&lt;script&gt;alert(&#34;x&#34;)&lt;/script&gt;" in html


def test_a_search_is_escaped(client: TestClient) -> None:
    add("Calculus")
    html = client.get("/library", params={"q": '"><script>x</script>'}).text
    assert "<script>x</script>" not in html
    assert "&lt;script&gt;x&lt;/script&gt;" in html


# ---------------- 4-6. the look ----------------


def test_the_add_button_stays_on_one_line(client: TestClient) -> None:
    assert 'class="btn btn--primary btn--nowrap"' in client.get("/library").text


def test_the_rating_and_kind_choices_share_one_row(client: TestClient) -> None:
    html = client.get("/library/new").text
    assert html.count('class="chips chips--row"') == 2  # kinds, rating


def test_an_english_link_in_an_arabic_message_is_isolated(client: TestClient) -> None:
    """U+2066 ... U+2069 (like <bdi dir="ltr">) keep "http:// أو https://" in order."""
    html = client.post("/library/new", data=form(title="X", url="ftp://x.com")).text
    assert "⁦http://⁩ أو ⁦https://⁩" in html
    assert labels.ltr("x") == "⁦x⁩"


# ---------------- 7. kinds ----------------


def test_a_kind_is_saved_shown_and_filtered(client: TestClient) -> None:
    client.post("/library/new", data=form(title="Atomic Habits", kind="book"))
    add("Calculus video", kind="explainer")
    [book] = [item for item in resources.list_resources("ali") if item.kind == "book"]
    assert book.title == "Atomic Habits"
    html = client.get("/library", params={"kind": "book"}).text
    assert "Atomic Habits" in html and "Calculus video" not in html
    assert 'class="resource__kind" title="كتاب"' in html  # the kind's icon on the card
    assert re.search(r'href="/library\?kind=book"\s+aria-current="true"', html)


def test_an_unknown_kind_is_refused_under_its_field(client: TestClient) -> None:
    html = client.post("/library/new", data=form(title="X", kind="video")).text
    assert 'id="error-kind"' in html and "اختر واحد من الأنواع." in html
    assert resources.list_resources("ali") == []


# ---------------- 8. the archive ----------------


def test_archiving_moves_a_resource_to_the_archive(client: TestClient) -> None:
    item = add("Calculus")
    html = client.post(f"/library/{item.resource_id}/archive").text
    assert "انتقل «Calculus» للأرشيف" in html
    assert resources.list_resources("ali") == []
    archive = client.get("/library?archived=1").text
    assert "Calculus" in archive
    assert f'hx-post="/library/{item.resource_id}/restore"' in archive
    assert f'hx-post="/library/{item.resource_id}/delete"' in archive
    assert "hx-confirm=" in archive  # deleting for good still asks
    assert f"/library/{item.resource_id}/edit" not in archive  # the archive is read-only


def test_restoring_brings_it_back(client: TestClient) -> None:
    item = add("Calculus")
    resources.archive_resource("ali", item.resource_id)
    html = client.post(f"/library/{item.resource_id}/restore", data={"_archived": "1"}).text
    assert "رجع «Calculus» للمكتبة" in html
    assert [r.title for r in resources.list_resources("ali")] == ["Calculus"]


def test_an_active_resource_cannot_be_deleted(client: TestClient) -> None:
    item = add("Calculus")
    assert client.post(f"/library/{item.resource_id}/delete").status_code == 400
    assert [r.title for r in resources.list_resources("ali")] == ["Calculus"]


def test_an_archived_resource_has_no_edit_window(client: TestClient) -> None:
    item = add("Calculus")
    resources.archive_resource("ali", item.resource_id)
    assert client.get(f"/library/{item.resource_id}/edit").status_code == 404
    response = client.post(f"/library/{item.resource_id}/edit", data=form(title="New"))
    assert "هذا المصدر مؤرشف" in response.text
    assert resources.list_resources("ali", include_archived=True)[0].title == "Calculus"


@pytest.mark.parametrize("action", ["archive", "restore"])
def test_archive_and_restore_need_the_csrf_token(client: TestClient, action: str) -> None:
    item = add("Calculus")
    del client.headers["X-CSRF-Token"]
    assert client.post(f"/library/{item.resource_id}/{action}").status_code == 403
    assert not resources.list_resources("ali")[0].archived


# ---------------- 9. to try ----------------


def test_unrated_resources_wait_in_to_try(client: TestClient) -> None:
    add("Rated", rating="4")
    untried = add("Not tried yet")
    html = client.get("/library").text
    section = html[html.index('id="to-try-title"') :]
    assert "Not tried yet" in section and "Rated" not in section
    assert "جربته؟ قيّمه" in section
    # Rated: it leaves "to try".
    after = client.post(f"/library/{untried.resource_id}/rate", data={"rating": "5"}).text
    assert 'id="to-try-title"' not in after


# ---------------- 10. search ----------------


def test_search_finds_titles_and_notes(client: TestClient) -> None:
    add("Calculus", note="أفضل شرح للمذاكرة")
    add("Squats")
    assert "Calculus" in client.get("/library", params={"q": "calc"}).text
    by_note = client.get("/library", params={"q": "مذاكره"}).text  # ة/ه don't matter
    assert "Calculus" in by_note and "Squats" not in by_note
    none = client.get("/library", params={"q": "physics"}).text
    assert "ما لقينا شي فيه «physics»." in none


def test_the_search_survives_a_change(client: TestClient) -> None:
    item = add("Calculus")
    add("Squats")
    data = {"rating": "3", "_q": "calc"}
    response = client.post(f"/library/{item.resource_id}/rate", data=data)
    assert "Calculus" in response.text and "Squats" not in response.text
    assert response.headers["HX-Push-Url"] == "/library?q=calc"


# ---------------- 11. subjects ----------------


def test_the_subject_box_is_for_study_only(client: TestClient) -> None:
    categories.add_template("ali", "Gym")
    study = client.get("/library/new?path=Study").text
    gym = client.get("/library/new?path=Gym").text
    assert "data-subject-field>" in study
    assert "data-subject-field hidden>" in gym and "disabled" in gym
    assert '<option value="Study"' in study and "data-has-subject" in study


def test_a_subject_on_a_path_without_one_is_refused(client: TestClient) -> None:
    categories.add_template("ali", "Gym")
    html = client.post("/library/new", data=form(path="Gym", title="X", subject="رياضيات")).text
    assert 'id="error-subject"' in html
    assert resources.list_resources("ali") == []


def test_known_subjects_are_suggested(client: TestClient) -> None:
    entries.add_entry("ali", "Study", {"subject": "رياضيات", "duration": "30"})
    assert '<option value="رياضيات">' in client.get("/library/new").text


def test_the_best_resource_per_subject_is_shown(client: TestClient) -> None:
    client.post("/library/new", data=form(title="Okay", subject="رياضيات", rating="3"))
    client.post("/library/new", data=form(title="Great", subject="رياضيات", rating="5"))
    html = client.get("/library").text
    best = html[html.index('id="best-title"') : html.index("</section>")]
    assert "رياضيات" in best and "Great" in best and "Okay" not in best


# ---------------- 12. entries name the resource they used ----------------


def log(client: TestClient, **data: str):
    """Send the Today quick log for Study."""
    return client.post("/today/log", data={"_category": "Study", "duration": "30", **data})


def test_the_quick_log_offers_the_paths_resources(client: TestClient) -> None:
    categories.add_template("ali", "Gym")
    study = add("Calculus")
    add("Squats", path="Gym")
    archived = add("Old notes")
    resources.archive_resource("ali", archived.resource_id)
    html = client.get("/today/log", params={"category": "Study"}).text
    assert 'name="_resource"' in html
    assert f'value="{study.resource_id}"' in html
    assert "Squats" not in html and "Old notes" not in html


def test_logging_with_a_resource_counts_on_its_card(client: TestClient) -> None:
    item = add("Calculus", rating="4")
    assert log(client, _resource=item.resource_id).status_code == 200
    log(client, _resource=item.resource_id)
    html = client.get("/library").text
    assert "استخدمته مرتين · آخر مرة اليوم" in html


def test_a_resource_of_another_path_is_refused_and_nothing_saved(client: TestClient) -> None:
    categories.add_template("ali", "Gym")
    squats = add("Squats", path="Gym")
    response = log(client, _resource=squats.resource_id)
    assert response.headers["HX-Retarget"] == "#log-dialog-body"
    assert "هذا المصدر لمسار ثاني." in response.text
    assert entries.list_entries("ali") == []


def test_someone_elses_resource_cannot_be_logged(client: TestClient) -> None:
    new_account("sara", PASSWORD)
    categories.add_template("sara", "Study")
    hers = resources.add_resource("sara", "Study", "Sara's notes")
    log(client, _resource=hers.resource_id)
    assert entries.list_entries("ali") == []
    assert resources.usage("sara") == {}


def test_editing_an_entry_changes_or_removes_its_resource(client: TestClient) -> None:
    first, second = add("First"), add("Second")
    log(client, _resource=first.resource_id)
    [entry] = entries.list_entries("ali")
    window = client.get(f"/today/entries/{entry.entry_id}/edit").text
    assert f'value="{first.resource_id}" selected' in window
    url = f"/today/entries/{entry.entry_id}/edit"
    client.post(url, data={"duration": "30", "_resource": second.resource_id})
    assert resources.entry_resource("ali", entry.entry_id) == second.resource_id
    client.post(url, data={"duration": "30", "_resource": ""})
    assert resources.entry_resource("ali", entry.entry_id) == ""


# ---------------- every page still opens ----------------


@pytest.mark.parametrize("page", ["/today", "/categories", "/settings", "/library"])
def test_every_page_still_opens(client: TestClient, page: str) -> None:
    add("Calculus", kind="book", subject="رياضيات", rating="4")
    assert client.get(page).status_code == 200


def test_hidden_elements_stay_hidden_whatever_their_class() -> None:
    """.field sets display: flex, which beat the browser's own [hidden] rule, so the
    subject box showed up empty for Gym. Our CSS must say [hidden] wins."""
    css = (templating.STATIC_DIR / "css" / "components.css").read_text(encoding="utf-8")
    assert re.search(r"\[hidden\]\s*\{\s*display:\s*none\s*!important;", css)


def test_the_library_search_does_not_reuse_my_paths_search_class(client: TestClient) -> None:
    """Both pages had a ".search": the library's rules (flex: 1 1 16rem) turned My paths'
    search box into a huge circle. Each page now has its own class, defined once."""
    css = (templating.STATIC_DIR / "css" / "components.css").read_text(encoding="utf-8")
    assert len(re.findall(r"^\.search \{", css, re.MULTILINE)) == 1
    add("Calculus")
    assert 'class="library-search"' in client.get("/library").text
    assert 'class="search"' in client.get("/categories").text
