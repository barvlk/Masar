"""Rules every form follows (tasks 3.2, 4.1, 4.3 of the QA round, 2026-12-20).

- novalidate: the browser's own bubbles ("Please fill out this field", in the
  browser's language and look) never show; the server checks and answers in the
  page's language, next to the box.
- a message goes as soon as its box is changed (app.js).
- deleting asks in our own window, not the browser's confirm().
"""

import re

import pytest
from fastapi.testclient import TestClient

from tracker.ui.web.templating import STATIC_DIR, TEMPLATES_DIR

FORMS = [
    (path.relative_to(TEMPLATES_DIR).as_posix(), match.group(0))
    for path in sorted(TEMPLATES_DIR.rglob("*.html"))
    for match in re.finditer(r"<form\b[^>]*>", path.read_text(encoding="utf-8"))
]


def app_js() -> str:
    return (STATIC_DIR / "js" / "app.js").read_text(encoding="utf-8")


def test_the_forms_were_found() -> None:
    assert len(FORMS) >= 20


@pytest.mark.parametrize(("template", "tag"), FORMS)
def test_every_form_leaves_checking_to_the_server(template: str, tag: str) -> None:
    assert "novalidate" in tag, template


def test_limits_stay_as_hints(client: TestClient) -> None:
    """novalidate keeps maxlength: the box still stops at the limit."""
    html = client.get("/library/new").text
    assert 'name="title"' in html and "maxlength=" in html


def test_the_goal_box_sends_what_was_typed(client: TestClient) -> None:
    """A type="number" box sends a half-typed "1e" as EMPTY, and an empty goal means
    "remove it". A text box sends "1e", and the server answers with a message."""
    html = client.get("/categories").text
    assert 'type="text" name="goal"' in html
    assert 'type="number"' not in html


def test_an_empty_login_is_answered_in_words(anon: TestClient) -> None:
    response = anon.post("/login", data={"username": "", "password": ""})
    assert response.status_code == 422
    assert "اكتب اسم المستخدم وكلمة المرور." in response.text


def test_a_changed_box_loses_its_message() -> None:
    """Task 3.2: the quick log's "-5" message stayed after fixing it to 15."""
    js = app_js()
    assert 'document.addEventListener("input"' in js
    assert 'box.closest("fieldset, .field")' in js  # the group's shared message too
    assert ".form-error:not(.field-error)" in js  # and the form's general one


def test_deleting_asks_in_our_own_window(client: TestClient) -> None:
    """Task 4.3: our <dialog> instead of the browser's confirm()."""
    js = app_js()
    assert '"htmx:confirm"' in js and "issueRequest(true)" in js
    html = client.get("/today").text
    assert 'id="confirm-dialog"' in html
    assert "data-confirm-question" in html and "data-close-dialog autofocus" in html
