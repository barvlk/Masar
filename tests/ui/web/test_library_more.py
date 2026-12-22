"""Tests for the library review round (items 1-12): the 422 on edit, the path filter,
security, the look, kinds, the archive, "to try", search, subjects, and entries that
name the resource they used. Earlier library tests are in test_library_page.py.
"""

import json
import re
from html import unescape
from html.parser import HTMLParser

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert, select
from support.users import PASSWORD, new_account
from support.web_client import plain

from tracker.core import categories, entries, resources
from tracker.core.templates import Field
from tracker.storage import database as db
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
    assert "انتقل «Calculus» للأرشيف" in plain(html)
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
    assert "رجع «Calculus» للمكتبة" in plain(html)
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
    none = plain(client.get("/library", params={"q": "physics"}).text)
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


@pytest.mark.parametrize(
    "page", ["/today", "/categories", "/settings", "/library", "/library?archived=1"]
)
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


# ---------------- the archive's path filters ----------------


def filter_titles(html: str) -> list[str]:
    """The names in the path filter row (the first <nav class="filters">), in order."""
    html = plain(html)
    row = html[html.index('<nav class="filters"') :]
    row = row[: row.index("</nav>")]
    links = re.findall(r"<a class=\"filter[^\"]*\"[^>]*>(.*?)</a>", row, re.DOTALL)
    # Drop the icons (<svg>...</svg>) and spaces: keep the shown name only.
    return [unescape(re.sub(r"<svg.*?</svg>", "", link, flags=re.DOTALL)).strip() for link in links]


def old_archived_path(name: str) -> None:
    """An archived custom path saved before names were checked against the templates'
    Arabic titles (like the real "نوم" next to Sleep). The app can't make one any
    more, so it is written straight into the test's database."""
    with db.get_engine().begin() as conn:
        user = conn.execute(select(db.users.c.id).where(db.users.c.username == "ali")).scalar()
        path_id = conn.execute(
            insert(db.categories).values(
                user_id=user,
                name=name,
                name_key=categories.name_key(name),
                archived=True,
                position=99,
            )
        ).inserted_primary_key[0]
        conn.execute(
            insert(db.fields).values(category_id=path_id, key="hours", type="number", position=0)
        )


def old_path_resource(title: str) -> None:
    """A resource in the old archived path "نوم" (written straight in, like the path)."""
    with db.get_engine().begin() as conn:
        user = conn.execute(select(db.users.c.id).where(db.users.c.username == "ali")).scalar()
        old = conn.execute(select(db.categories.c.id).where(db.categories.c.name == "نوم")).scalar()
        conn.execute(
            insert(db.resources).values(id="b" * 32, user_id=user, category_id=old, title=title)
        )


def archived_resource(title: str, path: str = "Study") -> resources.Resource:
    """One of ali's resources, moved to the archive."""
    item = add(title, path=path)
    return resources.archive_resource("ali", item.resource_id)


def test_the_archive_lists_only_paths_with_archived_resources(client: TestClient) -> None:
    categories.add_template("ali", "Gym")  # active, nothing archived
    categories.add_template("ali", "Courses")
    categories.archive_category("ali", "Courses")  # archived, but no resources
    archived_resource("Old notes")  # Study: an archived resource
    titles = filter_titles(client.get("/library?archived=1").text)
    assert titles == ["الكل", "مذاكرة", "اخفِ المؤرشفة"]


def test_an_archived_path_is_named_as_archived(client: TestClient) -> None:
    categories.add_template("ali", "Gym")
    add("Squats", path="Gym")
    categories.archive_category("ali", "Gym")  # its resource is in the archive now
    assert "النادي (مؤرشف)" in filter_titles(client.get("/library?archived=1").text)


def test_the_archive_never_shows_one_name_twice(client: TestClient) -> None:
    """The real case: Sleep (shown "نوم") is active, an old path named "نوم" is archived."""
    categories.add_template("ali", "Sleep")
    old_archived_path("نوم")
    archived_resource("Bedtime app", path="Sleep")
    old_path_resource("Old tip")
    titles = filter_titles(client.get("/library?archived=1").text)
    assert len(titles) == len(set(titles))
    assert "نوم" in titles and "نوم (مؤرشف)" in titles


def test_each_archive_filter_returns_only_its_own_resources(client: TestClient) -> None:
    categories.add_template("ali", "Sleep")
    old_archived_path("نوم")
    archived_resource("Bedtime app", path="Sleep")
    old_path_resource("Old tip")
    add("Calculus")  # active: never in the archive
    sleep = client.get("/library", params={"path": "Sleep", "archived": "1"}).text
    old = client.get("/library", params={"path": "نوم", "archived": "1"}).text
    assert "Bedtime app" in sleep and "Old tip" not in sleep and "Calculus" not in sleep
    assert "Old tip" in old and "Bedtime app" not in old and "Calculus" not in old


def test_the_open_archive_filter_stays_in_the_row(client: TestClient) -> None:
    """A path with nothing archived, opened by its address: still shown as chosen."""
    categories.add_template("ali", "Gym")
    archived_resource("Old notes")
    html = client.get("/library", params={"path": "Gym", "archived": "1"}).text
    assert "النادي" in filter_titles(html)
    assert "ما فيه مصادر هنا." in html


# ---------------- "to try" ----------------


def to_try_part(html: str) -> str:
    """The "to try" section (empty if there is none)."""
    return html[html.index('id="to-try-title"') :] if 'id="to-try-title"' in html else ""


def main_part(html: str) -> str:
    """The main list, before "to try"."""
    return html.split('id="to-try-title"')[0]


def test_an_unrated_resource_is_only_in_to_try(client: TestClient) -> None:
    add("Rated", rating="3")
    add("Untried")
    html = client.get("/library").text
    assert "Untried" in to_try_part(html) and "Untried" not in main_part(html)
    assert "Rated" in main_part(html) and "Rated" not in to_try_part(html)


def test_rating_from_the_card_moves_it_into_place(client: TestClient) -> None:
    add("Five", rating="5")
    add("Three", rating="3")
    item = add("Untried")
    html = client.post(f"/library/{item.resource_id}/rate", data={"rating": "4"}).text
    main = main_part(html)
    assert to_try_part(html) == ""
    assert main.index("Five") < main.index("Untried") < main.index("Three")


def test_rating_from_the_edit_window_moves_it_too(client: TestClient) -> None:
    add("Five", rating="5")
    item = add("Untried")
    html = client.post(
        f"/library/{item.resource_id}/edit", data=form(title="Untried", rating="5")
    ).text
    assert "Untried" in main_part(html) and to_try_part(html) == ""


def test_removing_the_rating_sends_it_back_to_to_try(client: TestClient) -> None:
    item = add("Was rated", rating="4")
    html = client.post(f"/library/{item.resource_id}/edit", data=form(title="Was rated")).text
    assert "Was rated" in to_try_part(html) and "Was rated" not in main_part(html)


@pytest.mark.parametrize(
    "params",
    [{"path": "Gym"}, {"kind": "book"}, {"q": "squat"}],
)
def test_the_filters_work_on_to_try_too(client: TestClient, params: dict[str, str]) -> None:
    categories.add_template("ali", "Gym")
    add("Squat guide", path="Gym", kind="book")
    add("Calculus notes", kind="explainer")
    part = to_try_part(client.get("/library", params=params).text)
    assert "Squat guide" in part and "Calculus notes" not in part


# ---------------- the path list in the add/edit window ----------------


class PathOptions(HTMLParser):
    """Collects each <option> of <select name="path"> as {attribute: value}.

    A real HTML parser reads attributes the way a browser does, so a glued
    "data-has-subjectselected" is seen as ONE unknown attribute, not two.
    """

    def __init__(self) -> None:
        super().__init__()
        self.options: dict[str, dict[str, str | None]] = {}
        self._in_path_select = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        found = dict(attrs)
        if tag == "select":
            self._in_path_select = found.get("name") == "path"
        elif tag == "option" and self._in_path_select:
            self.options[found["value"]] = found

    def handle_endtag(self, tag: str) -> None:
        if tag == "select":
            self._in_path_select = False


def path_options(html: str) -> dict[str, dict[str, str | None]]:
    """{path value: its <option>'s attributes} in the window's path list."""
    parser = PathOptions()
    parser.feed(html)
    return parser.options


def test_the_parser_sees_glued_attributes_as_one() -> None:
    """The bug's own HTML: proves these tests would have caught it."""
    glued = '<select name="path"><option value="Study" data-has-subjectselected></select>'
    assert path_options(glued)["Study"] == {"value": "Study", "data-has-subjectselected": None}


def test_the_edit_window_picks_the_resources_own_path(client: TestClient) -> None:
    categories.add_template("ali", "Sleep")  # listed before Study, so it would be "first"
    item = add("Calculus", subject="رياضيات")
    options = path_options(client.get(f"/library/{item.resource_id}/edit").text)
    assert "selected" in options["Study"] and "data-has-subject" in options["Study"]
    assert "selected" not in options["Sleep"] and "data-has-subject" not in options["Sleep"]
    assert all("data-has-subjectselected" not in attrs for attrs in options.values())


def test_the_add_window_picks_the_filtered_path(client: TestClient) -> None:
    categories.add_template("ali", "Sleep")
    options = path_options(client.get("/library/new", params={"path": "Study"}).text)
    assert "selected" in options["Study"] and "data-has-subject" in options["Study"]
    assert "selected" not in options["Sleep"]


def test_a_path_without_subjects_is_picked_without_the_subject_mark(client: TestClient) -> None:
    categories.add_template("ali", "Gym")
    item = add("Squats", path="Gym")
    for url in (f"/library/{item.resource_id}/edit", "/library/new?path=Gym"):
        options = path_options(client.get(url).text)
        assert "selected" in options["Gym"] and "data-has-subject" not in options["Gym"]
        assert "selected" not in options["Study"] and "data-has-subject" in options["Study"]


# ---------------- search includes the subject ----------------


def test_the_search_finds_a_subject(client: TestClient) -> None:
    add("Lesson 3", subject="رياضيات")
    add("Squats note")
    html = client.get("/library", params={"q": "رياضيات"}).text
    assert "Lesson 3" in html and "Squats note" not in html
    assert 'placeholder="ابحث في المكتبة"' in html


def test_searching_percent_does_not_find_everything(client: TestClient) -> None:
    add("Calculus")
    html = plain(client.get("/library", params={"q": "%"}).text)
    assert "Calculus" not in html  # "%" is a plain character, not "anything"
    assert "ما لقينا شي فيه «%»." in html


# ---------------- same title: a warning, not a refusal ----------------


def test_a_same_title_warns_first_then_saves(client: TestClient) -> None:
    add("Calculus")
    first = client.post("/library/new", data=form(title="calculus "))
    assert first.headers["HX-Retarget"] == "#resource-dialog-body"
    assert "عندك مصدر بنفس الاسم في هذا المسار" in first.text
    assert 'name="_allow_same_title" value="calculus "' in first.text
    assert "احفظه مع ذلك" in first.text
    assert len(resources.list_resources("ali")) == 1  # nothing saved yet
    client.post("/library/new", data=form(title="calculus ", _allow_same_title="calculus "))
    assert len(resources.list_resources("ali")) == 2


def test_the_ok_is_for_that_title_only(client: TestClient) -> None:
    add("Calculus")
    add("Physics")
    response = client.post("/library/new", data=form(title="Physics", _allow_same_title="Calculus"))
    assert "عندك مصدر بنفس الاسم" in response.text
    assert len(resources.list_resources("ali")) == 2


def test_another_path_or_title_saves_without_a_warning(client: TestClient) -> None:
    categories.add_template("ali", "Gym")
    add("Calculus")
    client.post("/library/new", data=form(path="Gym", title="Calculus"))
    client.post("/library/new", data=form(title="Physics"))
    assert len(resources.list_resources("ali")) == 3


def test_an_archived_same_title_says_so(client: TestClient) -> None:
    item = add("Calculus")
    resources.archive_resource("ali", item.resource_id)
    response = client.post("/library/new", data=form(title="Calculus"))
    assert "(في الأرشيف)" in response.text


def test_editing_warns_only_when_the_title_or_path_changes(client: TestClient) -> None:
    add("Calculus")
    twin = add("Physics")
    url = f"/library/{twin.resource_id}/edit"
    renamed = client.post(url, data=form(title="Calculus"))
    assert "عندك مصدر بنفس الاسم" in renamed.text
    assert {r.title for r in resources.list_resources("ali")} == {"Calculus", "Physics"}
    client.post(url, data=form(title="Calculus", _allow_same_title="Calculus"))
    # Already twins: saving a new note doesn't ask again.
    again = client.post(url, data=form(title="Calculus", note="better"))
    assert "عندك مصدر بنفس الاسم" not in again.text
    assert [
        r.note for r in resources.list_resources("ali") if r.resource_id == twin.resource_id
    ] == ["better"]


# ---------------- the title messages ----------------


@pytest.mark.parametrize("title", ["", "    "])
def test_an_empty_title_asks_for_one(client: TestClient, title: str) -> None:
    html = client.post("/library/new", data=form(title=title)).text
    assert "اكتب عنوان للمصدر." in html and "بحد أقصى" not in html


def test_a_long_title_says_the_limit(client: TestClient) -> None:
    html = client.post("/library/new", data=form(title="x" * 101)).text
    assert "العنوان بحد أقصى 100 حرف." in html and "اكتب عنوان" not in html
