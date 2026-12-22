"""Text the user typed keeps its own direction on our right-to-left pages (task 3.1).

The bug: a subject like 'TEST_123 <b>test</b>' showed as '<TEST_123 <b>test</b' because
the ">" at its end took the Arabic page's direction, jumped to the other side and was
drawn mirrored. Text alone in the page is wrapped in <bdi> (or has dir="auto");
text inside one of our sentences or a select option is wrapped in the invisible
Unicode isolate pair (formatting.isolate).
"""

import re

from fastapi.testclient import TestClient

from tracker.core import categories, entries, resources
from tracker.core.templates import Field
from tracker.ui.web.formatting import isolate
from tracker.ui.web.templating import STATIC_DIR

MIXED = "TEST_123 <b>test</b>"
# How autoescape writes it in the HTML: the tags are harmless text.
MIXED_HTML = "TEST_123 &lt;b&gt;test&lt;/b&gt;"


def test_isolate_wraps_text_in_the_unicode_isolate_pair() -> None:
    assert isolate("abc") == "⁨abc⁩"


def test_isolate_changes_nothing_else() -> None:
    assert isolate(MIXED).strip("⁨⁩") == MIXED


def test_a_typed_subject_is_isolated_in_todays_entries(client: TestClient) -> None:
    entries.add_entry("ali", "Study", {"subject": MIXED, "duration": "45"})
    html = client.get("/today/entries?category=Study").text
    assert isolate(MIXED_HTML) in html
    assert "<b>" not in html  # still escaped: isolating never turns text into HTML


def test_a_custom_path_name_is_isolated_on_its_card(client: TestClient) -> None:
    categories.add_custom_category("ali", MIXED, [Field("pages", "number")])
    html = client.get("/today").text
    assert f"<bdi>{MIXED_HTML}</bdi>" in html


def test_path_and_field_names_are_isolated_on_my_paths(client: TestClient) -> None:
    fields = categories.fields_from_labels([("pages (EN)", "number", None)])
    categories.add_custom_category("ali", "Side Project", fields)
    html = client.get("/categories").text
    assert '<h3 class="tile__title"><bdi>Side Project</bdi></h3>' in html
    assert "<bdi>pages (EN)</bdi></li>" in html


def test_library_titles_and_notes_keep_their_direction(client: TestClient) -> None:
    resources.add_resource("ali", "Study", MIXED, note="A note (in English).")
    html = client.get("/library").text
    assert f"<bdi>{MIXED_HTML}</bdi>" in html
    assert '<p class="resource__note" dir="auto">A note (in English).</p>' in html


def test_the_user_writes_in_their_own_direction(client: TestClient) -> None:
    """Text boxes take the direction of what is typed (dir="auto")."""
    form = client.get("/library/new").text
    assert 'name="title" value="" dir="auto"' in form
    assert '<textarea class="input" name="note" dir="auto"' in form


def test_chart_choices_isolate_both_names(client: TestClient) -> None:
    """In a <select> option <bdi> can't be used: the isolate pair goes around each name."""
    categories.add_custom_category("ali", "Side Project", [Field("pages", "number")])
    entries.add_entry("ali", "Side Project", {"pages": "20"})
    html = client.get("/reports").text
    assert f"{isolate('Side Project')}: \u2068" in html  # both names isolated


def test_the_display_name_is_isolated_in_the_sidebar(client: TestClient) -> None:
    html = client.get("/settings").text
    assert '<span class="muted"><bdi>' in html


def test_every_library_toast_isolates_the_title(client: TestClient) -> None:
    """Added, archived, restored, deleted: the title sits inside our Arabic sentence."""
    data = {"path": "Study", "title": MIXED}
    toast = client.post("/library/new", data=data).text
    assert f"انضاف «{isolate(MIXED_HTML)}» للمكتبة" in toast
    [item] = resources.list_resources("ali")
    for action, sentence in [
        ("archive", "انتقل «{}» للأرشيف"),
        ("restore", "رجع «{}» للمكتبة"),
        ("archive", "انتقل «{}» للأرشيف"),
        ("delete", "انحذف «{}» نهائيًا"),
    ]:
        toast = client.post(f"/library/{item.resource_id}/{action}").text
        assert sentence.format(isolate(MIXED_HTML)) in toast


def test_an_empty_box_follows_the_page_not_auto(client: TestClient) -> None:
    """dir="auto" on an empty box means left-to-right: the Arabic example jumped left."""
    css = (STATIC_DIR / "css" / "components.css").read_text(encoding="utf-8")
    rule = css[css.index('.input[dir="auto"]:placeholder-shown {') :]
    assert "direction: inherit;" in rule[: rule.index("}")]
    # The rule needs a placeholder: every dir="auto" box must have one, even a blank one.
    for page in ("/library/new", "/categories/custom", "/today/log?category=Study"):
        html = client.get(page).text
        boxes = re.findall(r'<(?:input|textarea)[^>]*dir="auto"[^>]*>', html)
        assert boxes and all("placeholder=" in box for box in boxes)
