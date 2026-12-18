"""The library page (/library): the resources the user saved for each path.

All the rules live in core/resources.py (checks, the link rule, who owns what) and the
order in algorithms/ranking.py (best rated first). This file only turns a request into
calls and the answer into HTML.

The filters are plain links with a query string (?path=Study&archived=1): opening one
is a normal GET, so it works without JavaScript, can be bookmarked, and changes nothing.
Adding (L3) answers with the library's body (#library-body) and a toast, like My paths.
Rating, editing and deleting come next (L4).
"""

from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from tracker import config
from tracker.core import categories, resources
from tracker.core.categories import CategoryError
from tracker.core.resources import Resource, ResourceError
from tracker.core.templates import Category
from tracker.ui.web import auth, labels
from tracker.ui.web.templating import is_htmx, lang_for, templates

router = APIRouter(prefix="/library")

CurrentUser = Depends(auth.current_user)

# Where a message can go in the add window: one per field, or "form" for the whole form.
FORM_PARTS = ("form", "path", "title", "url", "rating", "note")


@router.get("", response_class=HTMLResponse)
def library_page(
    request: Request, path: str = "", archived: bool = False, username: str = CurrentUser
) -> HTMLResponse:
    """The whole library, or one path's resources (?path=), archived paths' too (?archived=1).

    A `path` that isn't one of the user's paths is ignored (the whole library is shown):
    it can only come from an old bookmark or an edited address.
    """
    context = {"active_nav": "library", **_body(username, path, archived, lang_for(request))}
    return templates.TemplateResponse(request, "library.html", context)


@router.get("/new", response_class=HTMLResponse)
def new_form(request: Request, path: str = "", username: str = CurrentUser) -> HTMLResponse:
    """The "add a resource" window, with the filtered path (if any) already picked."""
    chosen = _chosen_path(categories.list_categories(username), path)
    typed = {
        "path": chosen.name if chosen else "",
        "title": "",
        "url": "",
        "rating": "",
        "note": "",
    }
    return _form(request, username, typed, {}, chosen.name if chosen else "")


@router.post("/new", response_class=HTMLResponse)
async def add(request: Request, username: str = CurrentUser) -> Response:
    """Save a new resource, then redraw the library (closing the window) with a toast.

    Every field is checked first, so each mistake is shown under its own field, and
    all of them at once (not one per try). core/resources.add_resource checks them all
    again anyway: this first pass only decides WHERE each message goes.
    """
    lang = lang_for(request)
    form = await request.form()
    typed = {key: str(form.get(key, "")) for key in ("path", "title", "url", "rating", "note")}
    shown_filter = str(form.get("_filter", ""))
    errors = _field_errors(username, typed, lang)
    saved = None
    if not errors:
        try:
            saved = resources.add_resource(
                username,
                typed["path"],
                typed["title"],
                typed["url"],
                typed["rating"],
                typed["note"],
            )
        except (ResourceError, CategoryError) as error:  # e.g. the path was archived meanwhile
            errors = {"form": _message(str(error), lang)}
    if not is_htmx(request):
        return RedirectResponse("/library", status_code=303)  # plain post: no HTMX
    if saved is None:
        response = _form(request, username, typed, errors, shown_filter)
        # The window, not the library, gets the answer (like the quick log).
        response.headers["HX-Retarget"] = "#resource-dialog-body"
        response.headers["HX-Reswap"] = "innerHTML"
        return response
    # Keep the open filter, unless the new resource isn't in it: then show its path,
    # so the user sees what they just added.
    shown = (
        shown_filter if not shown_filter or _same(shown_filter, saved.category) else saved.category
    )
    toast = labels.t("library.added", lang, title=saved.title)
    response = templates.TemplateResponse(
        request,
        "partials/library_body.html",
        {**_body(username, shown, False, lang), "toast": toast},
    )
    response.headers["HX-Trigger"] = "close-dialog"
    return response


def _body(username: str, path: str, archived: bool, lang: str) -> dict:
    """Everything the library's body shows, for the filter `path` (may be "")."""
    paths = categories.list_categories(username, include_archived=archived)
    chosen = _chosen_path(paths, path)
    found = resources.list_resources(
        username, chosen.name if chosen else None, include_archived=archived
    )
    by_name = {item.name: item for item in paths}
    return {
        "filters": [_filter(item, chosen, archived, lang) for item in paths],
        "all_href": _href(None, archived),
        "chosen": chosen.name if chosen else None,
        "archived": archived,
        # The switch keeps the chosen path, so "show archived" doesn't lose the filter.
        "archived_href": _href(chosen.name if chosen else None, not archived),
        # Archived ones count too: an archive full of resources isn't an EMPTY library.
        "has_any": bool(found) or bool(resources.list_resources(username, include_archived=True)),
        # A resource needs an active path to belong to.
        "can_add": any(not item.archived for item in paths),
        "resources": [_card(item, by_name.get(item.category), lang) for item in found],
        "toast": None,
    }


def _form(
    request: Request, username: str, typed: dict, errors: dict, shown_filter: str
) -> HTMLResponse:
    """The add window: the user's active paths to choose from, what was typed, messages."""
    lang = lang_for(request)
    paths = categories.list_categories(username)
    # The examples follow the path: each option carries its own (app.js swaps them when
    # another path is picked), and the boxes start with the chosen path's.
    chosen = typed["path"] if any(item.name == typed["path"] for item in paths) else ""
    first = chosen or (paths[0].name if paths else "")
    title_example, note_example = labels.library_examples(first, lang)
    context = {
        "paths": [_path_option(item, lang) for item in paths],
        "title_example": title_example,
        "note_example": note_example,
        "typed": typed,
        # Every field has a key (None = no mistake): the templates use StrictUndefined,
        # which turns a missing key into an error instead of silently showing nothing.
        "errors": {field: errors.get(field) for field in FORM_PARTS},
        "filter": shown_filter,
        "title_max": config.RESOURCE_TITLE_MAX_LENGTH,
        "url_max": config.URL_MAX_LENGTH,
        "note_max": config.TEXT_MAX_LENGTH,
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
    }


def _field_errors(username: str, typed: dict, lang: str) -> dict[str, str]:
    """Check each field with core's own checks, and return {field: message} for the bad ones."""
    errors: dict[str, str] = {}
    try:
        categories.get_category(username, typed["path"])  # one of MY active paths
    except CategoryError:
        errors["path"] = labels.t("library.pick_path", lang)
    checks = (
        ("title", resources.clean_title),
        ("url", resources.validate_url),
        ("rating", resources.parse_rating),
        ("note", resources.clean_note),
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


def _filter(path: Category, chosen: Category | None, archived: bool, lang: str) -> dict:
    """One filter link: the path's shown name, its icon, and whether it is the chosen one."""
    return {
        "title": labels.category_name(path.name, lang),
        "icon": labels.CATEGORY_ICONS.get(path.name, labels.DEFAULT_CATEGORY_ICON),
        "href": _href(path.name, archived),
        "current": chosen is not None and chosen.name == path.name,
        "archived": path.archived,
    }


def _href(path_name: str | None, archived: bool) -> dict:
    """The filter's address as its parts; the template builds it with |urlencode,
    which escapes an Arabic name or one with spaces safely."""
    query: dict[str, str] = {}
    if path_name:
        query["path"] = path_name
    if archived:
        query["archived"] = "1"
    return query


def _card(item: Resource, path: Category | None, lang: str) -> dict:
    """One resource, ready to draw."""
    return {
        "id": item.resource_id,
        "title": item.title,
        "url": _safe_link(item.url),
        "host": _host(item.url),
        "rating": item.rating,
        "rating_text": (
            labels.t("library.rating", lang, rating=item.rating)
            if item.rating
            else labels.t("library.unrated", lang)
        ),
        "note": item.note,
        "path_title": labels.category_name(item.category, lang),
        "path_icon": labels.CATEGORY_ICONS.get(item.category, labels.DEFAULT_CATEGORY_ICON),
        "path_archived": bool(path and path.archived),
    }


def _safe_link(url: str) -> str | None:
    """The link to put in href, or None if it shouldn't be a link at all.

    core/resources.validate_url already allows only http(s) when saving. Checking again
    here is defense in depth: an href is where "javascript:" would RUN, so whatever
    reached the database by another road (an old import, a future bug) is shown as
    plain text instead of becoming a clickable link.
    """
    if not url:
        return None
    try:
        scheme = urlsplit(url).scheme.lower()
    except ValueError:
        return None
    return url if scheme in config.ALLOWED_URL_SCHEMES else None


def _host(url: str) -> str:
    """The site's name to show under the title ("youtube.com"), shorter than the link."""
    try:
        host = urlsplit(url).hostname or ""
    except ValueError:
        return ""
    return host.removeprefix("www.")
