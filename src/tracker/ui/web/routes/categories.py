"""The categories page (/categories): your categories, the template gallery with live
search, your own custom categories, and the archive.

All the rules live in core/: categories.py (add, archive, restore, checks),
suggestions.py (search and suggestions) and profile.py. This file only turns
requests into calls and answers into HTML.

Every change (add, archive, restore) answers with the WHOLE page body (#categories-body)
and a toast. Re-drawing the body keeps every part in step (a template added from the
gallery leaves the gallery and joins "your categories") without the page reloading.
"""

import re
from collections.abc import Callable
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from tracker import config
from tracker.core import categories, goals, profile, suggestions
from tracker.core import templates as category_templates
from tracker.core.categories import CategoryError, CategoryNotFoundError
from tracker.core.templates import Category, Field
from tracker.ui.web import auth, goal_view, labels
from tracker.ui.web.formatting import format_total, isolate
from tracker.ui.web.templating import FORM_ERROR_STATUS, is_htmx, lang_for, templates

router = APIRouter(prefix="/categories")

CurrentUser = Depends(auth.current_user)


@router.get("", response_class=HTMLResponse)
def categories_page(request: Request, username: str = CurrentUser) -> HTMLResponse:
    """The full page."""
    return templates.TemplateResponse(
        request,
        "categories.html",
        {**_body_context(username, lang_for(request)), "active_nav": "categories"},
    )


@router.get("/search", response_class=HTMLResponse)
def search(request: Request, q: str = "", username: str = CurrentUser) -> HTMLResponse:
    """Live search (HTMX, on every key): matching templates, or the suggestions when empty."""
    return templates.TemplateResponse(
        request,
        "partials/template_results.html",
        _results_context(username, q[:60], lang_for(request)),
    )


@router.post("/templates", response_class=HTMLResponse)
async def add_template(request: Request, username: str = CurrentUser) -> HTMLResponse:
    """Add a template to the user's categories."""
    form = await request.form()
    name = str(form.get("name", ""))
    try:
        # core refuses a name the user already has, under any of its names (Sleep = نوم).
        added = categories.add_template(username, name)
    except CategoryError as error:
        return _body(
            request,
            username,
            error=_error(error, request),
            add_open=True,
            restore=_restorable(error),
        )
    lang = lang_for(request)
    toast = labels.t("categories.added", lang, name=isolate(_title(added, lang)))
    # The gallery stays open, so the next one is one tap away too.
    return _body(request, username, toast=toast, add_open=True)


@router.get("/custom", response_class=HTMLResponse)
def custom_form(request: Request, name: str = "", username: str = CurrentUser) -> HTMLResponse:
    """The "build your own category" window, with the searched name already filled in."""
    context = {"name": name[: config.CATEGORY_NAME_MAX_LENGTH], "rows": [("", "number", "", None)]}
    return _builder(request, context)


@router.post("/custom", response_class=HTMLResponse)
async def add_custom(request: Request, username: str = CurrentUser) -> Response:
    """Save a custom category. On a mistake, the window comes back with what was typed.

    The form sends one label, type and unit per field row, in order (getlist keeps
    them lined up). A unit is kept for number fields only, whatever the form sent.
    Each row is checked on its own first, so a row with an empty name gets ITS OWN
    message ("type a field name") on that row, instead of a vague count error.
    """
    lang = lang_for(request)
    form = await request.form()
    name = str(form.get("name", ""))
    rows = list(
        zip(
            [str(value) for value in form.getlist("field_label")],
            [str(value) for value in form.getlist("field_type")],
            [str(value) for value in form.getlist("field_unit")],
            strict=False,  # a tampered form may send uneven lists: extra values are dropped
        )
    )
    name_error = None if name.strip() else labels.t("builder.name_missing", lang)
    # With one row only, "or remove the field" would be wrong: the last one can't go.
    missing = "builder.field_name_missing_only" if len(rows) == 1 else "builder.field_name_missing"
    row_errors = [
        None if label.strip() else labels.t(missing, lang) for label, _type, _unit in rows
    ]
    if name_error or any(row_errors):
        if not is_htmx(request):
            return RedirectResponse("/categories", status_code=303)
        return _builder_again(request, name, rows, row_errors, name_error=name_error)

    specs = [
        (label, field_type, unit if field_type == "number" else None)
        for label, field_type, unit in rows
    ]
    try:
        fields = categories.fields_from_labels(specs)
        added = categories.add_custom_category(username, name, fields)
    except CategoryError as error:
        if not is_htmx(request):
            return RedirectResponse("/categories", status_code=303)
        message = _error(error, request)
        if _is_about_the_name(error):
            # Next to the name box (and focused by app.js), not at the top of the window,
            # where it was out of sight while the user was down at the button.
            restore = _restorable(error)
            return _builder_again(request, name, rows, row_errors, message, restore=restore)
        return _builder_again(request, name, rows, row_errors, error=message)
    if not is_htmx(request):
        return RedirectResponse("/categories", status_code=303)  # plain post: no HTMX
    toast = labels.t("categories.added", lang_for(request), name=isolate(added.name))
    response = _body(request, username, toast=toast)
    response.headers["HX-Trigger"] = "close-dialog"
    return response


@router.post("/goal", response_class=HTMLResponse)
async def set_goal(request: Request, username: str = CurrentUser) -> Response:
    """Set or remove (empty goal) a path's daily goal, then redraw the body + a toast."""
    form = await request.form()
    goal = str(form.get("goal", ""))
    name = str(form.get("name", ""))
    period = str(form.get("period", categories.DAILY))
    field_key = str(form.get("field", ""))
    try:
        changed = categories.set_goal(username, name, goal, period, field_key)
    except CategoryNotFoundError:
        raise _no_such_path() from None
    except CategoryError as error:
        if not is_htmx(request):
            return RedirectResponse("/categories", status_code=303)
        # The message goes INSIDE that path's tile, its goal form stays open, and what
        # was typed stays in the box (before, the form closed and the message was at the
        # top of the page, far from the box it was about).
        goal_error = {"name": name, "message": _error(error, request), "typed": goal}
        return _body(request, username, goal_error=goal_error)
    if not is_htmx(request):
        return RedirectResponse("/categories", status_code=303)
    key = "goal.saved" if changed.goal is not None else "goal.removed"
    return _body(request, username, toast=labels.t(key, lang_for(request)))


@router.post("/archive", response_class=HTMLResponse)
async def archive(request: Request, username: str = CurrentUser) -> HTMLResponse:
    """Move a category to the archive. Its entries are kept, and reports stay correct."""
    return await _change(request, username, categories.archive_category, "categories.archived")


@router.post("/restore", response_class=HTMLResponse)
async def restore(request: Request, username: str = CurrentUser) -> HTMLResponse:
    """Bring a category back from the archive, in its old place."""
    return await _change(request, username, categories.restore_category, "categories.restored")


@router.post("/delete", response_class=HTMLResponse)
async def delete(request: Request, username: str = CurrentUser) -> HTMLResponse:
    """Delete an ARCHIVED path for good, with its entries and its library resources.

    Offered only in the archive, behind a confirmation window that says what goes with
    it; core/categories.delete_category also refuses an active path, whatever is sent.
    """
    form = await request.form()
    name = str(form.get("name", ""))
    lang = lang_for(request)
    try:
        # Read first, for the toast: after the delete there is no name to show.
        path = categories.get_category(username, name, include_archived=True)
        categories.delete_category(username, name)
    except CategoryNotFoundError:
        raise _no_such_path() from None
    except CategoryError as error:
        return _body(request, username, error=_error(error, request))
    toast = labels.t("categories.deleted", lang, name=isolate(_title(path, lang)))
    return _body(request, username, toast=toast)


# ---------------- helpers ----------------


def _no_such_path() -> HTTPException:
    """404 for a path this user doesn't have: never existed, deleted, or someone else's.

    One answer for all three, so it never tells whether another user has that path.
    HX-Refresh: the buttons only name the user's own paths, so a real user gets here only
    from an old page (deleted in another tab). HTMX then reloads it, and it is correct.
    """
    return HTTPException(status_code=404, headers={"HX-Refresh": "true"})


async def _change(
    request: Request, username: str, action: Callable[[str, str], Category], message_key: str
) -> HTMLResponse:
    """Run archive or restore on the posted name and answer with the new body + a toast."""
    form = await request.form()
    try:
        changed = action(username, str(form.get("name", "")))
    except CategoryNotFoundError:
        raise _no_such_path() from None
    except CategoryError as error:
        return _body(request, username, error=_error(error, request))
    lang = lang_for(request)
    toast = labels.t(message_key, lang, name=isolate(_title(changed, lang)))
    response = _body(request, username, toast=toast)
    # "Restore it" can be pressed inside the new-path window: close it, the path is back.
    response.headers["HX-Trigger"] = "close-dialog"
    return response


def _body(
    request: Request,
    username: str,
    toast: str | None = None,
    error: str | None = None,
    add_open: bool = False,
    goal_error: dict | None = None,
    restore: str | None = None,
) -> HTMLResponse:
    """The page body, re-drawn, with an optional toast (good news) or error line.

    add_open keeps the "add" list unfolded (after adding from it).
    goal_error ({name, message, typed}) shows a goal mistake inside that path's tile.
    """
    context = {
        **_body_context(username, lang_for(request)),
        "toast": toast,
        "error": error,
        "add_open": add_open,
        "goal_error": goal_error,
        "restore_name": restore,
    }
    # A message means nothing was changed: 422, like every form that comes back
    # (templating.FORM_ERROR_STATUS). HTMX still puts it in the page.
    status = FORM_ERROR_STATUS if error or goal_error else 200
    return templates.TemplateResponse(
        request, "partials/categories_body.html", context, status_code=status
    )


def _restorable(error: CategoryError) -> str | None:
    """The archived path's name when `error` says the name is in the archive, else None.

    The page then shows a "restore it" button next to the message: the user almost
    always wants their old path back, not a second one with the same name.
    """
    return error.name if isinstance(error, categories.ArchivedNameError) else None


def _builder(request: Request, context: dict) -> HTMLResponse:
    """The custom-category window."""
    full = {
        "error": None,
        "name_error": None,
        "restore_name": None,
        "field_types": [
            (value, labels.field_type_label(value, lang_for(request)))
            for value in labels.FIELD_TYPES
        ],
        "max_fields": config.MAX_FIELDS_PER_CATEGORY,
        "max_length": config.FIELD_NAME_MAX_LENGTH,
        "name_max_length": config.CATEGORY_NAME_MAX_LENGTH,
        **context,
    }
    return templates.TemplateResponse(request, "partials/category_builder.html", full)


def _builder_again(
    request: Request,
    name: str,
    rows: list[tuple[str, str, str]],
    row_errors: list[str | None],
    name_error: str | None = None,
    error: str | None = None,
    restore: str | None = None,
) -> HTMLResponse:
    """The custom-category window again, with what was typed and each message in place:
    under the name, under the row it is about, or (for the whole path) at the top.
    HX-Retarget puts it back in the window instead of on the page body."""
    typed_rows = [(*row, row_error) for row, row_error in zip(rows, row_errors, strict=True)]
    context = {
        "name": name,
        "name_error": name_error,
        "rows": typed_rows or [("", "number", "", None)],
        "error": error,
        "restore_name": restore,
    }
    response = _builder(request, context)
    response.status_code = FORM_ERROR_STATUS  # nothing saved: the window comes back
    response.headers["HX-Retarget"] = "#category-dialog-body"
    response.headers["HX-Reswap"] = "innerHTML"
    return response


def _body_context(username: str, lang: str) -> dict:
    """Everything the page body shows: active categories, archive, gallery."""
    active = categories.list_categories(username)
    archived = categories.list_archived_categories(username)
    return {
        "active": [_card(category, lang) for category in active],
        "archived": [_card(category, lang) for category in archived],
        "toast": None,
        "error": None,
        "add_open": False,
        "goal_error": None,
        "restore_name": None,
        **_results_context(username, "", lang),
    }


def _results_context(username: str, query: str, lang: str) -> dict:
    """The gallery: search results for `query`, or the profile-based suggestions."""
    taken = {c.name.casefold() for c in categories.list_categories(username, include_archived=True)}
    if query.strip():
        names = suggestions.search_templates(query)
        mode = "search"
    else:
        names = suggestions.suggested_templates(profile.get_profile(username), taken, date.today())
        mode = "suggested"
    return {
        "query": query.strip(),
        "mode": mode,
        "results": [_template_card(name, name.casefold() in taken, lang) for name in names],
        # The searched name is already one of the user's paths ("نوم" = Sleep too):
        # no "make «نوم» a custom path" button, which would only end in an error.
        "query_taken": bool(query.strip())
        and categories.same_name_path(username, query) is not None,
    }


def _card(category: Category, lang: str) -> dict:
    """One of the user's categories, ready to draw."""
    return {
        "name": category.name,  # the real name: sent back by the archive/restore buttons
        "title": _title(category, lang),
        "icon": labels.CATEGORY_ICONS.get(category.name, labels.DEFAULT_CATEGORY_ICON),
        "fields": [_field_chip(field, lang) for field in category.fields],
        **_goal_fields(category, lang),
    }


def _goal_fields(category: Category, lang: str) -> dict:
    """What the goal line of a tile needs. A path with at least one number field can
    have a goal ("120 minutes a day", "10 hours a week"); for the others it isn't shown."""
    can_have_goal = any(field.type == "number" for field in category.fields)
    goal = category.goal
    weekly = category.goal_period == categories.WEEKLY
    field = goals.goal_field(category)
    return {
        "can_have_goal": can_have_goal,
        "goal": goal_view.plain_number(goal) if goal is not None else "",
        # Said like the Today card: 120 minutes -> "ساعتين".
        "goal_text": format_total(goal, field, lang) if goal is not None else "",
        "goal_per": labels.t("goal.per_week" if weekly else "goal.per_day", lang),
        # The form's choices, the counted field picked (the chosen one, else the main).
        "goal_form": (
            goal_view.goal_choices(category, field.name, category.goal_period, lang)
            if can_have_goal
            else {}
        ),
    }


def _template_card(name: str, taken: bool, lang: str) -> dict:
    """One template in the gallery."""
    template = category_templates.get_template(name)
    return {
        **_card(template, lang),
        "blurb": labels.template_blurb(name, lang),
        "taken": taken,
    }


def _field_chip(field: Field, lang: str) -> dict:
    """A field as a small chip: its name and the icon of its type."""
    return {
        "title": labels.field_title(field, lang),
        "type": labels.field_type_label(field.type, lang),
        "icon": labels.field_type_icon(field.type),
    }


# Messages about the path's NAME (shown next to the name box, not at the top).
_NAME_MESSAGES = (
    categories.CATEGORY_NAME_ERROR,
    categories.CATEGORY_NAME_CHARS_ERROR,
    categories.CATEGORY_EXISTS_ERROR,
    categories.CATEGORY_IN_ARCHIVE_ERROR,
)


def _is_about_the_name(error: CategoryError) -> bool:
    """True if this error is about the path's name. "{name}" in a message matches any text."""
    for message in _NAME_MESSAGES:
        pattern = re.escape(message).replace(re.escape("{name}"), ".+")
        if re.fullmatch(pattern, str(error)):
            return True
    return False


def _error(error: CategoryError, request: Request) -> str:
    """A message from core/categories.py, in the visitor's language."""
    if isinstance(error, categories.GoalValueError):
        return labels.goal_message(error, lang_for(request))  # says the allowed range
    return labels.category_message(str(error), lang_for(request))


def _title(category: Category, lang: str) -> str:
    """What a category is called on screen (templates are translated, custom ones as typed)."""
    return labels.category_name(category.name, lang)
