"""Who is logged in: logging in and out of the web session, and guarding private pages.

Two layers:
- A SIGNED cookie (Starlette's SessionMiddleware): the server signs its content with
  the secret key, so the browser can read it but can't change it. It holds the CSRF
  token, the session token, and small flags. Never a password, and not the username.
- The session itself lives on the SERVER (auth/sessions.py, the `sessions` table).
  The cookie's token only points at it. Logging out deletes the row, so the token,
  and any copy of it, stops working at once.

Private pages declare `Depends(current_user)`. Without a valid session, the visitor is
sent to /login instead of seeing the page.
"""

from fastapi import Request
from fastapi.responses import RedirectResponse, Response

from tracker.auth import sessions
from tracker.ui.web import csrf

SESSION_TOKEN = "sid"
SESSION_WELCOME = "welcome"
LOGIN_PATH = "/login"


class LoginRequiredError(Exception):
    """Raised by current_user() when nobody is logged in. Turned into a redirect to /login."""


def current_user(request: Request) -> str:
    """FastAPI dependency: return the logged-in username, or raise LoginRequiredError.

    The session is looked up in the database on every request, so a session that was
    logged out, expired, or whose account was deleted stops working at once.
    """
    name = session_user(request)
    if name is None:
        if SESSION_TOKEN in request.session:
            # A dead token: forget it. (Visitors with no token keep their CSRF token,
            # so the login form they are looking at still works.)
            request.session.clear()
        raise LoginRequiredError
    return name


def session_user(request: Request) -> str | None:
    """Return who is logged in, or None. The page and the sidebar both ask, so the answer
    is kept on `request.state` and the database is asked only once per request."""
    if not hasattr(request.state, "user"):
        request.state.user = sessions.session_username(request.session.get(SESSION_TOKEN))
    return request.state.user


def log_in(request: Request, username: str) -> None:
    """Start a fresh session for `username` (whose password was just checked).

    clear() first: nothing from before the login (another user, old flags) is carried over.
    A brand-new server session, so a token from before can't be reused ("session fixation").
    Then a new CSRF token, so a token seen before the login is worthless after it.
    """
    request.session.clear()
    request.session[SESSION_TOKEN] = sessions.start_session(username)
    request.state.user = username
    csrf.rotate_token(request)


def show_welcome(request: Request) -> None:
    """Ask the next page to greet the user (once, right after sign-up)."""
    request.session[SESSION_WELCOME] = True


def take_welcome(request: Request) -> bool:
    """True once if a welcome is waiting; pop() removes it, so it is shown only once."""
    return bool(request.session.pop(SESSION_WELCOME, False))


def log_out(request: Request) -> None:
    """End the session: delete it on the server FIRST, then empty the cookie.

    Deleting on the server is what really logs out: even a copy of the cookie is dead now.
    """
    sessions.end_session(request.session.get(SESSION_TOKEN))
    request.session.clear()
    request.state.user = None


async def login_required_handler(request: Request, _error: LoginRequiredError) -> Response:
    """Send a visitor without a session to the login page.

    A normal page load gets a redirect. An HTMX request would put the whole login
    page INSIDE the part it was updating, so instead it gets "HX-Redirect", which
    tells HTMX to move the whole window to /login.
    """
    if request.headers.get("HX-Request"):
        return Response(status_code=200, headers={"HX-Redirect": LOGIN_PATH})
    return RedirectResponse(LOGIN_PATH, status_code=303)
