"""The library page (/library): the resources the user saved for each path.

All the rules live in core/resources.py (checks, the link rule, who owns what) and the
order in algorithms/ranking.py (best rated first). This file only turns a request into
calls and the answer into HTML.

L2 (this step) only SHOWS the library. The filters are plain links with a query string
(?path=Study&archived=1): opening one is a normal GET, so it works without JavaScript,
can be bookmarked, and changes nothing. Adding, rating, editing and deleting come next.
"""

from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from tracker import config
from tracker.core import categories, resources
from tracker.core.resources import Resource
from tracker.core.templates import Category
from tracker.ui.web import auth, labels
from tracker.ui.web.templating import lang_for, templates

router = APIRouter(prefix="/library")

CurrentUser = Depends(auth.current_user)


@router.get("", response_class=HTMLResponse)
def library_page(
    request: Request, path: str = "", archived: bool = False, username: str = CurrentUser
) -> HTMLResponse:
    """The whole library, or one path's resources (?path=), archived paths' too (?archived=1).

    A `path` that isn't one of the user's paths is ignored (the whole library is shown):
    it can only come from an old bookmark or an edited address.
    """
    lang = lang_for(request)
    paths = categories.list_categories(username, include_archived=archived)
    chosen = _chosen_path(paths, path)
    found = resources.list_resources(
        username, chosen.name if chosen else None, include_archived=archived
    )
    by_name = {item.name: item for item in paths}
    context = {
        "active_nav": "library",
        "filters": [_filter(item, chosen, archived, lang) for item in paths],
        "all_href": _href(None, archived),
        "chosen": chosen.name if chosen else None,
        "archived": archived,
        # The switch keeps the chosen path, so "show archived" doesn't lose the filter.
        "archived_href": _href(chosen.name if chosen else None, not archived),
        "has_any": bool(found) or bool(resources.list_resources(username)),
        "resources": [_card(item, by_name.get(item.category), lang) for item in found],
    }
    return templates.TemplateResponse(request, "library.html", context)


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
