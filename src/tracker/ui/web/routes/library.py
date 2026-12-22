"""The library page (/library): the resources the user saved for each path.

All the rules live in core/resources.py (checks, the link rule, who owns what, the
archive) and the order in algorithms/ranking.py (best rated first). This file only
turns a request into calls and the answer into HTML.

What is shown (the "view") comes from the address: ?path=Study&kind=book&q=calc&archived=1.
Opening one is a plain GET, so it works without JavaScript, can be bookmarked, and
changes nothing. Every change (add, rate, edit, archive, restore, delete) answers with
the library's body (#library-body) and a toast; redrawing the whole list keeps the order
right after a rating changes. Each change sends the open view back (_filter, _kind, _q,
_archived), so the library comes back the way it was.

Under the user's own resources: what their friends share (core/sharing.py). Copying one
opens the add window already filled; saving it is an ordinary add, with every check.
"""

import re
from dataclasses import dataclass, replace
from datetime import date
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from starlette.datastructures import FormData

from tracker import config
from tracker.auth import rules
from tracker.core import categories, entries, friends, resources, sharing
from tracker.core.categories import CategoryError
from tracker.core.resources import Resource, ResourceError, Usage
from tracker.core.sharing import FromFriend, SharingError
from tracker.core.templates import Category
from tracker.ui.web import auth, labels
from tracker.ui.web.cards import shared_card
from tracker.ui.web.formatting import count_phrase, isolate
from tracker.ui.web.links import host, safe_link
from tracker.ui.web.templating import FORM_ERROR_STATUS, is_htmx, lang_for, templates

router = APIRouter(prefix="/library")

CurrentUser = Depends(auth.current_user)

# A resource id is 32 hex characters (uuid4().hex, core/resources.py). Anything else in
# the address is refused before touching the database (defense in depth).
_RESOURCE_ID = re.compile(r"[0-9a-f]{32}")
FIELDS = ("path", "title", "url", "rating", "note", "kind", "subject")

# Where a message can go in the add window: one per field, or "form" for the whole form.
FORM_PARTS = ("form", *FIELDS)

# The values that mean "yes" for a flag in the address or a form (?archived=1).
_YES = frozenset({"1", "true", "on", "yes"})
SEARCH_MAX_LENGTH = 100  # longer is cut: a search box, not a place to paste a book


@dataclass(frozen=True)
class View:
    """What the library shows: a path, a kind, a search, and the archive or not.

    "" means "no filter" for path, kind and query.
    """

    path: str = ""
    kind: str = ""
    query: str = ""
    archived: bool = False


def flag(raw: object) -> bool:
    """True only for a "yes" value ("1", "true", "on", "yes"); anything else is False.

    The list's hx-vals always sends _archived, "" when the archive isn't open. FastAPI's
    own bool type refuses "" with a 422, which broke the edit button (a GET puts the
    values in the address). Reading the text ourselves accepts "", junk and a missing
    value alike: they all just mean "not the archive".
    """
    return str(raw or "").strip().lower() in _YES


def _view_from(path: object, kind: object, query: object, archived: object) -> View:
    """A View from raw text (the address or a form): trimmed, the search cut to size."""
    return View(
        path=str(path or "").strip(),
        kind=str(kind or "").strip(),
        query=str(query or "").strip()[:SEARCH_MAX_LENGTH],
        archived=flag(archived),
    )


def _view_in(form: FormData) -> View:
    """The open view, as a change request sends it back (hidden fields / hx-vals)."""
    return _view_from(form.get("_filter"), form.get("_kind"), form.get("_q"), form.get("_archived"))


# ---------------- the page ----------------


@router.get("", response_class=HTMLResponse)
def library_page(
    request: Request,
    path: str = "",
    kind: str = "",
    q: str = "",
    archived: str = "",
    username: str = CurrentUser,
) -> Response:
    """The library for the view in the address.

    A `path` that isn't one of the user's paths (an old bookmark, a typo) sends the
    browser to the same view without it (303), so the address always says what is shown.
    An ARCHIVED path's resources live in the archive: its address opens the archive.
    An unknown kind is dropped the same way.
    """
    view = _view_from(path, kind, q, archived)
    fixed = _fixed_view(username, view)
    if fixed != view:
        return RedirectResponse(_page_url(fixed), status_code=303)
    context = {"active_nav": "library", **_body(username, view, lang_for(request))}
    return templates.TemplateResponse(request, "library.html", context)


def _fixed_view(username: str, view: View) -> View:
    """The view with an unknown path or kind removed (or the archive opened, see above)."""
    if view.kind and view.kind not in config.RESOURCE_KINDS:
        view = replace(view, kind="")
    if view.path:
        found = _chosen_path(categories.list_categories(username, include_archived=True), view.path)
        if found is None:
            view = replace(view, path="")
        elif found.archived and not view.archived:
            view = replace(view, path=found.name, archived=True)
    return view


# ---------------- add and edit ----------------


@router.get("/new", response_class=HTMLResponse)
def new_form(request: Request, path: str = "", username: str = CurrentUser) -> HTMLResponse:
    """The "add a resource" window, with the filtered path (if any) already picked."""
    chosen = _chosen_path(categories.list_categories(username), path)
    typed = dict.fromkeys(FIELDS, "") | {"path": chosen.name if chosen else ""}
    return _form(request, username, typed, {}, View(path=chosen.name if chosen else ""))


@router.post("/new", response_class=HTMLResponse)
async def add(request: Request, username: str = CurrentUser) -> Response:
    """Save a new resource, then redraw the library (closing the window) with a toast.

    Every field is checked first, so each mistake is shown under its own field, and
    all of them at once (not one per try). core/resources.add_resource checks them all
    again anyway: this first pass only decides WHERE each message goes.
    """
    lang = lang_for(request)
    form = await request.form()
    typed = {key: str(form.get(key, "")) for key in FIELDS}
    view = _view_in(form)
    errors = _field_errors(username, typed, lang)
    saved = None
    if not errors and is_htmx(request):
        # Only with HTMX: a plain post has no window to show the warning in, so it
        # just saves (a same title is allowed; the warning is a help, not a rule).
        warning = _same_title_warning(username, typed, form, lang)
        if warning:
            return _form_again(_form(request, username, typed, {}, view, same_title=warning))
    if not errors:
        try:
            saved = resources.add_resource(username, **_details(typed))
        except (ResourceError, CategoryError) as error:  # e.g. the path was archived meanwhile
            errors = {"form": _message(str(error), lang)}
    if not is_htmx(request):
        return RedirectResponse("/library", status_code=303)  # plain post: no HTMX
    if saved is None:
        return _form_again(_form(request, username, typed, errors, view))
    # A new resource is never archived: leave the archive. Keep the path filter unless
    # the new resource isn't in it (then show its path), and drop a kind or a search
    # that would hide it, so the user sees what they just added.
    shown = View(
        path=view.path if not view.path or _same(view.path, saved.category) else saved.category
    )
    toast = labels.t("library.added", lang, title=isolate(saved.title))
    return _body_response(request, username, shown, toast, close=True)


@router.get("/copy/{owner}/{resource_id}", response_class=HTMLResponse)
def copy_form(
    request: Request, owner: str, resource_id: str, username: str = CurrentUser
) -> HTMLResponse:
    """The add window, filled from a resource a friend shares. Opening it saves nothing.

    The friendship and the share are checked here, now. Saving then goes to POST /new like
    any new resource, so the copy is the user's own and stays if the friend stops sharing.
    The friend's rating isn't filled in: the rating is the user's opinion, after trying it.
    """
    lang = lang_for(request)
    try:
        path, item = sharing.shared_resource(username, owner, resource_id)
    except SharingError:  # stopped, archived, no longer friends, or never shared
        raise HTTPException(status_code=404, headers={"HX-Refresh": "true"}) from None
    params = request.query_params
    view = _view_from(params.get("_filter"), params.get("_kind"), params.get("_q"), "")
    # Their "Study" goes to my "Study"; without one, the open filter's path; else I pick.
    mine = categories.list_categories(username)
    chosen = _chosen_path(mine, path) or _chosen_path(mine, view.path)
    typed = {
        "path": chosen.name if chosen else "",
        "title": item.title,
        "url": safe_link(item.url) or "",
        "rating": "",
        "note": "",
        "kind": item.kind or "",
        "subject": item.subject,
    }
    name = next(
        person.display_name
        for person in friends.list_friends(username)
        if person.username == rules.normalize_username(owner)
    )
    copied_from = labels.t("library.copied_from", lang, name=isolate(name))
    return _form(request, username, typed, {}, view, copied_from=copied_from)


@router.get("/{resource_id}/edit", response_class=HTMLResponse)
def edit_form(
    request: Request,
    resource_id: str,
    username: str = CurrentUser,
) -> HTMLResponse:
    """The edit window, filled with the resource's current details.

    The pencil button inherits the list's hx-vals, so the open view arrives here in the
    address (?_filter=&_kind=&_q=&_archived=, often empty) and travels on in the form's
    hidden fields. They are read from request.query_params, as plain text, on purpose:
    an empty value must never be a 422.
    """
    item = _users_resource(username, resource_id)
    if item.hidden:
        raise HTTPException(status_code=404)  # the archive is read-only: no edit window
    typed = {
        "path": item.category,
        "title": item.title,
        "url": item.url,
        "rating": "" if item.rating is None else str(item.rating),
        "note": item.note,
        "kind": item.kind or "",
        "subject": item.subject,
    }
    params = request.query_params
    view = _view_from(
        params.get("_filter"), params.get("_kind"), params.get("_q"), params.get("_archived")
    )
    return _form(request, username, typed, {}, view, resource_id)


@router.post("/{resource_id}/edit", response_class=HTMLResponse)
async def edit(request: Request, resource_id: str, username: str = CurrentUser) -> Response:
    """Save the edited details (every field: an emptied link or note is removed).

    Checked like adding: each mistake under its field first, then
    core/resources.update_resource checks everything again, including the owner.
    """
    item = _users_resource(username, resource_id)
    lang = lang_for(request)
    form = await request.form()
    typed = {key: str(form.get(key, "")) for key in FIELDS}
    view = _view_in(form)
    errors = _field_errors(username, typed, lang)
    # Warn only if the title or the path changed: saving a note on a resource that
    # already shared its title shouldn't ask again every time.
    changed = not (_same(typed["title"], item.title) and _same(typed["path"], item.category))
    if not errors and changed and is_htmx(request):
        warning = _same_title_warning(username, typed, form, lang, item.resource_id)
        if warning:
            return _form_again(
                _form(request, username, typed, {}, view, resource_id, same_title=warning)
            )
    if not errors:
        try:
            resources.update_resource(username, item.resource_id, **_details(typed))
        except (ResourceError, CategoryError) as error:
            errors = {"form": _message(str(error), lang)}
    if not is_htmx(request):
        return RedirectResponse("/library", status_code=303)
    if errors:
        return _form_again(_form(request, username, typed, errors, view, resource_id))
    toast = labels.t("library.updated", lang)
    return _body_response(request, username, view, toast, close=True)


# ---------------- rate, archive, restore, delete ----------------


@router.post("/{resource_id}/rate", response_class=HTMLResponse)
async def rate(request: Request, resource_id: str, username: str = CurrentUser) -> Response:
    """Set the rating from a tapped star, then redraw the list (its order may change).

    A rated resource leaves "to try" and joins the list, in its place by rating.
    """
    item = _users_resource(username, resource_id)
    form = await request.form()
    try:
        resources.rate_resource(username, item.resource_id, str(form.get("rating", "")))
    except ResourceError:
        # Only a hand-made request sends a rating outside 1-5: the stars can't.
        raise HTTPException(status_code=400) from None
    return _after_change(request, username, form, "library.rated")


@router.post("/{resource_id}/archive", response_class=HTMLResponse)
async def archive(request: Request, resource_id: str, username: str = CurrentUser) -> Response:
    """Move a resource to the archive. One tap, no question: it can be restored."""
    item = _users_resource(username, resource_id)
    form = await request.form()
    resources.archive_resource(username, item.resource_id)
    return _after_change(
        request, username, form, "library.archived_toast", title=isolate(item.title)
    )


@router.post("/{resource_id}/restore", response_class=HTMLResponse)
async def restore(request: Request, resource_id: str, username: str = CurrentUser) -> Response:
    """Bring an archived resource back into the library."""
    item = _users_resource(username, resource_id)
    form = await request.form()
    resources.restore_resource(username, item.resource_id)
    return _after_change(request, username, form, "library.restored", title=isolate(item.title))


@router.post("/{resource_id}/delete", response_class=HTMLResponse)
async def delete(request: Request, resource_id: str, username: str = CurrentUser) -> Response:
    """Delete an ARCHIVED resource for good (the page asked to confirm first).

    An active one is refused with 400: the button only exists in the archive, so only
    a hand-made request can try, and core refuses it anyway (DELETE_ACTIVE_ERROR).
    """
    item = _users_resource(username, resource_id)
    form = await request.form()
    try:
        resources.delete_resource(username, item.resource_id)
    except ResourceError:
        raise HTTPException(status_code=400) from None
    return _after_change(request, username, form, "library.deleted", title=isolate(item.title))


def _users_resource(username: str, resource_id: str) -> Resource:
    """This user's resource with this id (archived ones too), or 404.

    Someone else's id is "not found", exactly like an id that doesn't exist: the answer
    never tells whether the resource exists for another user.
    """
    if not _RESOURCE_ID.fullmatch(resource_id):
        raise HTTPException(status_code=404)
    for item in resources.list_resources(username, include_archived=True):
        if item.resource_id == resource_id:
            return item
    raise HTTPException(status_code=404)


# ---------------- answers ----------------


def _after_change(
    request: Request, username: str, form: FormData, message_key: str, **params: str
) -> Response:
    """The answer to a one-tap change: the redrawn library with a toast, or a redirect."""
    if not is_htmx(request):
        return RedirectResponse("/library", status_code=303)
    toast = labels.t(message_key, lang_for(request), **params)
    return _body_response(request, username, _view_in(form), toast)


def _body_response(
    request: Request, username: str, view: View, toast: str, close: bool = False
) -> HTMLResponse:
    """The library's body for this view, with a toast; `close` also closes the window.

    HX-Push-Url keeps the address in step with what is shown (a reload shows the same).
    """
    view = _fixed_view(username, view)
    context = {**_body(username, view, lang_for(request)), "toast": toast}
    response = templates.TemplateResponse(request, "partials/library_body.html", context)
    response.headers["HX-Push-Url"] = _page_url(view)
    if close:
        response.headers["HX-Trigger"] = "close-dialog"
    return response


def _same_title_warning(
    username: str, typed: dict, form: FormData, lang: str, exclude_id: str = ""
) -> str | None:
    """The "you already have one with this title" warning, or None to save now.

    None when there is no other resource with this title in this path, or when the
    user already saw the warning FOR THIS TITLE: the form then carries it back in
    _allow_same_title. Tied to the title, so changing it to another taken title
    warns again instead of slipping through.
    """
    other = resources.same_title(username, typed["path"], typed["title"], exclude_id)
    if other is None or _same(str(form.get("_allow_same_title", "")), typed["title"]):
        return None
    key = "library.same_title_archived" if other.hidden else "library.same_title"
    return labels.t(key, lang)


def _form_again(response: HTMLResponse) -> HTMLResponse:
    """Send a form with mistakes back into the window, not onto the library.

    422: nothing was saved, the form comes back (templating.FORM_ERROR_STATUS). The
    same-title question counts too: it waits for an answer, nothing is saved yet.
    """
    response.status_code = FORM_ERROR_STATUS
    response.headers["HX-Retarget"] = "#resource-dialog-body"
    response.headers["HX-Reswap"] = "innerHTML"
    return response


# ---------------- what the page shows ----------------


def _body(username: str, view: View, lang: str) -> dict:
    """Everything the library's body shows for this view."""
    all_paths = categories.list_categories(username, include_archived=True)
    everything = resources.list_resources(username, include_archived=True)
    # The library filters by the user's ACTIVE paths. The archive filters only by the
    # paths that really have something in the archive: listing every path there (all
    # of them, archived ones too) showed empty filters, and the template path "Sleep"
    # next to an old archived path named "نوم", both shown as "نوم".
    paths = _archive_paths(all_paths, everything) if view.archived else _active(all_paths)
    # The chosen path is looked up among ALL the paths, and kept in the row even if
    # it has nothing here, so the row always shows which filter is open.
    chosen = _chosen_path(all_paths if view.archived else paths, view.path)
    if chosen is not None and chosen not in paths:
        paths = [*paths, chosen]
    in_view = [
        item
        for item in everything
        # The archive shows archived things only; the library, active things only.
        if item.hidden == view.archived
        and (chosen is None or _same(item.category, chosen.name))
        and (not view.kind or item.kind == view.kind)
        and resources.matches(item, view.query)
    ]
    used = resources.usage(username)
    today = entries.today(username)

    def card(item: Resource) -> dict:
        return _card(item, used.get(item.resource_id), today, lang)

    # The library splits "to try" (not rated yet) from the rest; the archive doesn't.
    rated = in_view if view.archived else [item for item in in_view if item.rating is not None]
    to_try = [] if view.archived else [item for item in in_view if item.rating is None]
    best = [] if view.archived else resources.best_per_subject(in_view)
    return {
        "view": view,
        "filters": [_filter(item, chosen, view, lang) for item in paths],
        "all_href": _page_url(replace(view, path="")),
        "kinds": [_kind_filter(kind, view, lang) for kind in config.RESOURCE_KINDS],
        "all_kinds_href": _page_url(replace(view, kind="")),
        "chosen": chosen.name if chosen else None,
        "archived": view.archived,
        # The switch keeps the other filters, so opening the archive loses nothing.
        "archived_href": _page_url(replace(view, archived=not view.archived)),
        "clear_search_href": _page_url(replace(view, query="")),
        # Archived ones count too: an archive full of resources isn't an EMPTY library.
        "has_any": bool(everything),
        # A resource needs an active path to belong to.
        "can_add": bool(categories.list_categories(username)),
        "best": [
            {
                "subject": subject,
                "title": item.title,
                "url": safe_link(item.url),
                "rating": item.rating,
            }
            for subject, item in best
        ],
        "resources": [card(item) for item in rated],
        "to_try": [card(item) for item in to_try],
        "from_friends": [] if view.archived else _from_friends(username, view, chosen, lang),
        "toast": None,
    }


def _from_friends(username: str, view: View, chosen: Category | None, lang: str) -> list[dict]:
    """The cards of what friends share, under the same path, kind and search filters."""
    can_copy = bool(categories.list_categories(username))  # a copy needs a path to live in
    return [
        shared_card(
            found.item,
            lang,
            source=labels.t(
                "library.from_friend",
                lang,
                name=isolate(found.owner.display_name),
                path=isolate(labels.category_name(found.path, lang)),
            ),
            copy_href=_copy_href(found) if can_copy else None,
        )
        for found in sharing.from_friends(username)
        if (chosen is None or _same(found.path, chosen.name))
        and (not view.kind or found.item.kind == view.kind)
        and resources.text_matches(view.query, found.item.title, found.item.subject)
    ]


def _copy_href(found: FromFriend) -> str:
    """The address of the copy window. A username and a hex id: nothing to escape."""
    return f"/library/copy/{found.owner.username}/{found.item.resource_id}"


def _active(paths: list[Category]) -> list[Category]:
    """Only the paths that aren't archived."""
    return [item for item in paths if not item.archived]


def _archive_paths(paths: list[Category], everything: list[Resource]) -> list[Category]:
    """The paths that have at least one resource in the archive, in the user's order.

    Matched with name_key, the same key the database keeps unique per user, so two
    paths can never match one another ("Sleep" and "نوم" are different keys).
    """
    keys = {categories.name_key(item.category) for item in everything if item.hidden}
    return [item for item in paths if categories.name_key(item.name) in keys]


def _form(
    request: Request,
    username: str,
    typed: dict,
    errors: dict,
    view: View,
    resource_id: str | None = None,
    same_title: str | None = None,
    copied_from: str | None = None,
) -> HTMLResponse:
    """The add window (or, with `resource_id`, the edit window): the user's active paths
    to choose from, what was typed, and the messages. `same_title` is the warning that
    another resource of this path has the same title (saving again goes on), and
    `copied_from` the line saying which friend a copy comes from."""
    lang = lang_for(request)
    paths = categories.list_categories(username)
    # The examples follow the path: each option carries its own (app.js swaps them when
    # another path is picked), and the boxes start with the chosen path's.
    chosen = next((item for item in paths if item.name == typed["path"]), None)
    first = chosen or (paths[0] if paths else None)
    title_example, note_example = labels.library_examples(first.name if first else "", lang)
    context = {
        "paths": [_path_option(item, lang) for item in paths],
        "title_example": title_example,
        "note_example": note_example,
        # The subject box is only for a path with a "subject" field (app.js shows and
        # hides it when the path changes; the server refuses a subject elsewhere).
        "show_subject": bool(first and resources.has_subject_field(first)),
        "subjects": resources.known_subjects(username),
        "kinds": [
            {"value": kind, "title": labels.kind_name(kind, lang)} for kind in config.RESOURCE_KINDS
        ],
        "typed": typed,
        # Every field has a key (None = no mistake): the templates use StrictUndefined,
        # which turns a missing key into an error instead of silently showing nothing.
        "errors": {field: errors.get(field) for field in FORM_PARTS},
        "same_title": same_title,
        "copied_from": copied_from,
        "view": view,
        "editing": resource_id is not None,
        "action": f"/library/{resource_id}/edit" if resource_id else "/library/new",
        "title_max": config.RESOURCE_TITLE_MAX_LENGTH,
        "url_max": config.URL_MAX_LENGTH,
        "note_max": config.TEXT_MAX_LENGTH,
        "subject_max": config.SUBJECT_MAX_LENGTH,
    }
    return templates.TemplateResponse(request, "partials/resource_form.html", context)


def _path_option(path: Category, lang: str) -> dict:
    """One path in the add window's list, with the examples to show when it is picked."""
    title_example, note_example = labels.library_examples(path.name, lang)
    return {
        "value": path.name,
        "title": labels.category_name(path.name, lang),
        "title_example": title_example,
        "note_example": note_example,
        "has_subject": resources.has_subject_field(path),
    }


def _details(typed: dict) -> dict[str, str]:
    """The form's fields as core/resources.add_resource / update_resource arguments."""
    return {
        "category_name": typed["path"],
        "title": typed["title"],
        "url": typed["url"],
        "rating": typed["rating"],
        "note": typed["note"],
        "kind": typed["kind"],
        "subject": typed["subject"],
    }


def _field_errors(username: str, typed: dict, lang: str) -> dict[str, str]:
    """Check each field with core's own checks, and return {field: message} for the bad ones."""
    errors: dict[str, str] = {}
    try:
        path = categories.get_category(username, typed["path"])  # one of MY active paths
    except CategoryError:
        path = None
        errors["path"] = labels.t("library.pick_path", lang)
    checks = (
        ("title", resources.clean_title),
        ("url", resources.validate_url),
        ("rating", resources.parse_rating),
        ("note", resources.clean_note),
        ("kind", resources.parse_kind),
        # Without a valid path, only the length can be checked; with one, the path
        # must also have a subject field.
        (
            "subject",
            (lambda raw: resources.check_subject(path, raw)) if path else resources.clean_subject,
        ),
    )
    for field, check in checks:
        try:
            check(typed[field])
        except ResourceError as error:
            errors[field] = _message(str(error), lang)
    return errors


def _message(message: str, lang: str) -> str:
    """A message from core/resources.py (or categories.py), in `lang`."""
    return labels.resource_message(message, lang)


def _same(first: str, second: str) -> bool:
    """True if two path names are the same path (compared like names are)."""
    return categories.name_key(first) == categories.name_key(second)


def _chosen_path(paths: list[Category], wanted: str) -> Category | None:
    """The user's path named `wanted` (compared like names are: name_key), or None."""
    if not wanted.strip():
        return None
    key = categories.name_key(wanted)
    return next((item for item in paths if categories.name_key(item.name) == key), None)


def _filter(path: Category, chosen: Category | None, view: View, lang: str) -> dict:
    """One path filter link: the path's shown name, its icon, and whether it is chosen."""
    name = labels.category_name(path.name, lang)
    return {
        # An archived path says so in its name: "نوم (مؤرشف)" can't be mistaken for
        # the active "نوم" (the Sleep template) next to it.
        "title": labels.t("library.archived_path", lang, name=name) if path.archived else name,
        "icon": labels.CATEGORY_ICONS.get(path.name, labels.DEFAULT_CATEGORY_ICON),
        "href": _page_url(replace(view, path=path.name)),
        "current": chosen is not None and chosen.name == path.name,
        "archived": path.archived,
    }


def _kind_filter(kind: str, view: View, lang: str) -> dict:
    """One kind filter link."""
    return {
        "title": labels.kind_name(kind, lang),
        "icon": labels.RESOURCE_KIND_ICONS[kind],
        "href": _page_url(replace(view, kind=kind)),
        "current": view.kind == kind,
    }


def _page_url(view: View) -> str:
    """The library's address for this view ("/library?path=...&kind=..."), escaped.

    urlencode escapes an Arabic name, spaces or "&" in a search safely, and empty
    parts are left out, so the plain library is just "/library".
    """
    query = {
        "path": view.path,
        "kind": view.kind,
        "q": view.query,
        "archived": "1" if view.archived else "",
    }
    parts = urlencode({key: value for key, value in query.items() if value})
    return f"/library?{parts}" if parts else "/library"


def _card(item: Resource, used: Usage | None, today: date, lang: str) -> dict:
    """One resource, ready to draw."""
    return {
        "id": item.resource_id,
        "title": item.title,
        "url": safe_link(item.url),
        "host": host(item.url),
        "rating": item.rating,
        "rating_text": (
            labels.t("library.rating", lang, rating=item.rating)
            if item.rating
            else labels.t("library.unrated", lang)
        ),
        "note": item.note,
        "kind_title": labels.kind_name(item.kind, lang) if item.kind else None,
        "kind_icon": labels.RESOURCE_KIND_ICONS.get(item.kind or ""),
        "subject": item.subject,
        "used": _used_text(used, today, lang),
        "path_title": labels.category_name(item.category, lang),
        "path_icon": labels.CATEGORY_ICONS.get(item.category, labels.DEFAULT_CATEGORY_ICON),
        "path_archived": item.path_archived,
        "archived": item.archived,
        # The archive is read-only: an archived resource (or one of an archived path)
        # can't be edited, only restored or deleted.
        "can_edit": not item.hidden,
    }


def _used_text(used: Usage | None, today: date, lang: str) -> str | None:
    """ "Used 3 times · last yesterday", or None if no entry used it."""
    if used is None:
        return None
    days = (today - used.last).days
    if days <= 0:
        when = labels.t("library.today", lang)
    elif days == 1:
        when = labels.t("library.yesterday", lang)
    else:
        when = labels.t("library.days_ago", lang, days=count_phrase(days, "day", lang))
    return labels.t("library.used", lang, count=count_phrase(used.count, "time", lang), when=when)
