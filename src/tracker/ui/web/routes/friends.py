"""The friends page (/friends): add a friend by username, answer requests, remove a friend.

All the rules live in core/friends.py. This file only turns requests into calls and
answers into HTML. Every change answers with the whole page body (#friends-body) and a
toast, like My paths, so the lists always agree.

Privacy: the page never tells whether a username exists. A sent request gets the same
sentence whatever happened, and there is no list of sent requests.
"""

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from tracker import config
from tracker.auth import rules
from tracker.core import friends
from tracker.core.friends import FriendError
from tracker.ui.web import auth, labels
from tracker.ui.web.formatting import isolate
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
