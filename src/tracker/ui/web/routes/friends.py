"""The friends pages: the list (/friends), and one page per friend (/friends/<username>).

/friends: add a friend by username, answer requests, remove a friend.
/friends/<username>: which of your paths this friend can see, and what they share with you.

All the rules live in core/friends.py and core/sharing.py. This file only turns
requests into calls and answers into HTML. Every change answers with the whole page body
and a toast, like My paths, so what is shown always agrees.

Privacy: the page never tells whether a username exists. A sent request gets the same
sentence whatever happened, and there is no list of sent requests.
"""

from collections.abc import Callable

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from tracker import config
from tracker.auth import rules
from tracker.core import friends, sharing
from tracker.core.categories import CategoryError
from tracker.core.friends import FriendError, Person
from tracker.core.sharing import SharedResource, SharingError
from tracker.ui.web import auth, labels
from tracker.ui.web.formatting import count_phrase, isolate
from tracker.ui.web.links import host, safe_link
from tracker.ui.web.templating import FORM_ERROR_STATUS, is_htmx, lang_for, templates

router = APIRouter(prefix="/friends")

CurrentUser = Depends(auth.current_user)


@router.get("", response_class=HTMLResponse)
def friends_page(request: Request, username: str = CurrentUser) -> HTMLResponse:
    """The full page."""
    context = {**_body_context(username), "active_nav": "friends"}
    return templates.TemplateResponse(request, "friends.html", context)


@router.post("/request", response_class=HTMLResponse)
async def send_request(request: Request, username: str = CurrentUser) -> Response:
    """Ask someone to be friends, by username.

    Limited per ACCOUNT (not per IP: only logged-in users get here), so nobody can fill
    someone's page with requests or try long lists of names.
    """
    form = await request.form()
    typed = str(form.get("username", "")).strip()
    lang = lang_for(request)
    limiter = request.app.state.friend_limiter
    if not limiter.allow(username):
        response = _again(request, username, typed, labels.t("friends.too_many", lang), 429)
        response.headers["Retry-After"] = str(limiter.retry_after(username))
        return response
    if not typed:
        return _again(request, username, typed, labels.t("friends.name_missing", lang))
    try:
        friends_now = friends.send_request(username, typed)
    except FriendError as error:
        return _again(request, username, typed, labels.friend_message(str(error), lang))
    if friends_now:  # they had already asked: their name is on this user's page anyway
        toast = labels.t("friends.added", lang, name=isolate(_shown_name(username, typed)))
    else:
        toast = labels.t("friends.sent", lang, name=isolate(rules.normalize_username(typed)))
    return _done(request, username, toast)


@router.post("/accept", response_class=HTMLResponse)
async def accept(request: Request, username: str = CurrentUser) -> Response:
    """Accept a request someone sent this user."""
    other = str((await request.form()).get("username", ""))
    try:
        friends.accept_request(username, other)
    except FriendError:
        raise _not_there() from None
    name = isolate(_shown_name(username, other))
    return _done(request, username, labels.t("friends.added", lang_for(request), name=name))


@router.post("/decline", response_class=HTMLResponse)
async def decline(request: Request, username: str = CurrentUser) -> Response:
    """Refuse a request. The other person is not told."""
    other = str((await request.form()).get("username", ""))
    try:
        friends.decline_request(username, other)
    except FriendError:
        raise _not_there() from None
    return _done(request, username, labels.t("friends.declined", lang_for(request)))


@router.post("/remove", response_class=HTMLResponse)
async def remove(request: Request, username: str = CurrentUser) -> Response:
    """End a friendship (the page asked to confirm first)."""
    other = str((await request.form()).get("username", ""))
    name = isolate(_shown_name(username, other))  # read first: after it, there is no friend
    try:
        friends.remove_friend(username, other)
    except FriendError:
        raise _not_there() from None
    return _done(request, username, labels.t("friends.removed", lang_for(request), name=name))


# ---------------- one friend: what we share ----------------


@router.get("/{friend}", response_class=HTMLResponse)
def friend_page(request: Request, friend: str, username: str = CurrentUser) -> HTMLResponse:
    """The page of one friend. 404 for anyone else, real or not."""
    context = {**_friend_context(request, username, friend), "active_nav": "friends"}
    return templates.TemplateResponse(request, "friend.html", context)


@router.post("/{friend}/share", response_class=HTMLResponse)
async def share(request: Request, friend: str, username: str = CurrentUser) -> Response:
    """Let this friend see the resources of one of my paths."""
    return await _change_share(request, username, friend, sharing.share_path, "sharing.started")


@router.post("/{friend}/stop", response_class=HTMLResponse)
async def stop(request: Request, friend: str, username: str = CurrentUser) -> Response:
    """Take a path back from this friend, at once."""
    return await _change_share(request, username, friend, sharing.stop_sharing, "sharing.stopped")


async def _change_share(
    request: Request,
    username: str,
    friend: str,
    action: Callable[[str, str, str], str],
    message_key: str,
) -> Response:
    """Run share or stop on the posted path, and answer with the page body + a toast."""
    form = await request.form()
    lang = lang_for(request)
    try:
        path = action(username, str(form.get("path", "")), friend)
    except (SharingError, CategoryError):  # not a friend (any more), or not my active path
        raise _not_there() from None
    context = _friend_context(request, username, friend)
    if not is_htmx(request):
        return RedirectResponse(f"/friends/{context['friend'].username}", status_code=303)
    context["toast"] = labels.t(
        message_key,
        lang,
        path=isolate(labels.category_name(path, lang)),
        name=isolate(context["friend"].display_name),
    )
    return templates.TemplateResponse(request, "partials/friend_body.html", context)


def _friend_context(request: Request, username: str, friend: str) -> dict:
    """Everything one friend's page shows, or a 404 if they aren't friends."""
    lang = lang_for(request)
    try:
        mine = sharing.my_paths(username, friend)
        theirs = sharing.shared_with_me(username, friend)
    except SharingError:
        raise _not_there() from None
    name = rules.normalize_username(friend)
    return {
        "friend": Person(name, _shown_name(username, name)),
        "mine": [
            {
                **_path_look(path.name, lang),
                "name": path.name,
                "shared": path.shared,
                "count": count_phrase(path.resources, "resource", lang),
            }
            for path in mine
        ],
        "theirs": [
            {**_path_look(path, lang), "resources": [_card(item, lang) for item in items]}
            for path, items in theirs
        ],
        "toast": None,
    }


def _path_look(name: str, lang: str) -> dict:
    """How a path's name and icon are shown."""
    return {
        "title": labels.category_name(name, lang),
        "icon": labels.CATEGORY_ICONS.get(name, labels.DEFAULT_CATEGORY_ICON),
    }


def _card(item: SharedResource, lang: str) -> dict:
    """One of the friend's resources, ready to draw. Nothing on it can be pressed but the link."""
    return {
        "title": item.title,
        "url": safe_link(item.url),
        "host": host(item.url),
        "rating": item.rating,
        "kind_title": labels.kind_name(item.kind, lang) if item.kind else None,
        "kind_icon": labels.RESOURCE_KIND_ICONS.get(item.kind or ""),
        "subject": item.subject,
    }


# ---------------- helpers ----------------


def _not_there() -> HTTPException:
    """404: no such request or friend. The same for a real name and an unknown one.

    The buttons only name people on this user's page, so a real user gets here only from
    an old page (e.g. the request was cancelled meanwhile): HX-Refresh reloads it.
    """
    return HTTPException(status_code=404, headers={"HX-Refresh": "true"})


def _shown_name(username: str, other: str) -> str:
    """The name this user sees for a friend (the username itself if not a friend)."""
    name = rules.normalize_username(other)
    for person in friends.list_friends(username):
        if person.username == name:
            return person.display_name
    return name


def _again(
    request: Request, username: str, typed: str, error: str, status: int = FORM_ERROR_STATUS
) -> Response:
    """The page body again: nothing sent, the message under the box, what was typed kept."""
    if not is_htmx(request):
        return RedirectResponse("/friends", status_code=303)  # plain post: no HTMX
    context = {**_body_context(username), "error": error, "typed": typed}
    return templates.TemplateResponse(
        request, "partials/friends_body.html", context, status_code=status
    )


def _done(request: Request, username: str, toast: str) -> Response:
    """The page body after a change, with a toast."""
    if not is_htmx(request):
        return RedirectResponse("/friends", status_code=303)
    context = {**_body_context(username), "toast": toast}
    return templates.TemplateResponse(request, "partials/friends_body.html", context)


def _body_context(username: str) -> dict:
    """Everything the page body shows."""
    return {
        "requests": friends.list_requests(username),
        "friends": friends.list_friends(username),
        "name_max_length": config.USERNAME_MAX_LENGTH,
        "error": None,
        "typed": "",
        "toast": None,
    }
