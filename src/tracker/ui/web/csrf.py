"""CSRF protection: every request that changes something must prove it came from OUR page.

The attack (Cross-Site Request Forgery): you are logged in to Masar, then visit an evil
site. It holds a hidden form that posts to masar/settings/... Your browser sends your
session cookie with it, so without protection the server would obey.

The defense ("synchronizer token"): the session holds a random secret token, and our
pages put the same token in every form (a hidden field) and every HTMX request (a
header). The evil site can't read our pages, so it can't know the token, and its
request is refused. SameSite=Lax on the cookie is a second layer, not a replacement.
"""

import secrets

from fastapi import Request

SESSION_KEY = "csrf"
FORM_FIELD = "csrf_token"
HEADER = "X-CSRF-Token"
# GET and HEAD must never change anything, so only these methods are checked.
UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


class CsrfError(Exception):
    """Raised when a changing request has no token or the wrong one. app.py turns it
    into a clear page (or, for HTMX, a reload that fetches a fresh token)."""


def csrf_token(request: Request) -> str:
    """Return this session's token, creating one on first use."""
    token = request.session.get(SESSION_KEY)
    if not isinstance(token, str):
        token = _new_token()
        request.session[SESSION_KEY] = token
    return token


def rotate_token(request: Request) -> None:
    """Give the session a fresh token. Done at login, so a token seen before login is useless."""
    request.session[SESSION_KEY] = _new_token()


async def verify_csrf(request: Request) -> None:
    """FastAPI dependency for the WHOLE app: refuse a changing request without the right token.

    The usual innocent cause: an old page. Sending a form again after logging in
    (refresh, back button) carries the token from BEFORE the login, which was replaced.

    It is added once in create_app(), so a new route can't forget it.
    The token can come in the header (HTMX) or in the form (plain HTML forms).
    """
    if request.method not in UNSAFE_METHODS:
        return
    expected = request.session.get(SESSION_KEY)
    sent = request.headers.get(HEADER)
    if sent is None:
        form = await request.form()  # Starlette keeps the parsed form, so the route can read it too
        sent = form.get(FORM_FIELD)
    # compare_digest takes the same time however many characters match, so the
    # token can't be guessed one character at a time by measuring reply times.
    valid = isinstance(expected, str) and isinstance(sent, str)
    if not valid or not secrets.compare_digest(sent, expected):
        raise CsrfError


def _new_token() -> str:
    """32 random bytes from `secrets` (made for security, unlike `random`), as URL-safe text."""
    return secrets.token_urlsafe(32)
