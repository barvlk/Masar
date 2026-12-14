"""Who is logged in: logging in and out of the web session, and guarding private pages.

The session lives in a SIGNED cookie (Starlette's SessionMiddleware): the server signs
its content with the secret key, so the browser can read it but can't change it.
Editing "user": "ali" into "user": "sara" breaks the signature and the cookie is ignored.
It only holds the username and the CSRF token, never a password.

Private pages declare `Depends(current_user)`. Without a valid session, the visitor is
sent to /login instead of seeing the page.
"""

from fastapi import Request
from fastapi.responses import RedirectResponse, Response

from tracker.auth import accounts, rules
from tracker.ui.web import csrf

SESSION_USER = "user"
SESSION_WELCOME = "welcome"
LOGIN_PATH = "/login"


class LoginRequiredError(Exception):
    """Raised by current_user() when nobody is logged in. Turned into a redirect to /login."""


def current_user(request: Request) -> str:
    """FastAPI dependency: return the logged-in username, or raise LoginRequiredError.

    The account is checked again on every request, so a session whose account was
    deleted (in another window, or by the CLI) stops working at once.
    """
    name = request.session.get(SESSION_USER)
    if not isinstance(name, str) or rules.validate_username(name):
        raise LoginRequiredError
    try:
        accounts.account_summary(name)
    except accounts.AccountError:
        request.session.clear()
        raise LoginRequiredError from None
    return name


def session_user(request: Request) -> str | None:
    """Return the username in the session WITHOUT the checks: only for display (the sidebar)."""
    name = request.session.get(SESSION_USER)
    return name if isinstance(name, str) else None


def log_in(request: Request, username: str) -> None:
    """Start a fresh session for `username`.

    clear() first: nothing from before the login (another user, old flags) is carried over.
    Then a new CSRF token, so a token seen before the login is worthless after it.
    """
    request.session.clear()
    request.session[SESSION_USER] = username
    csrf.rotate_token(request)


def show_welcome(request: Request) -> None:
    """Ask the next page to greet the user (once, right after sign-up)."""
    request.session[SESSION_WELCOME] = True


def take_welcome(request: Request) -> bool:
    """True once if a welcome is waiting; pop() removes it, so it is shown only once."""
    return bool(request.session.pop(SESSION_WELCOME, False))


def log_out(request: Request) -> None:
    """End the session. The cookie's data is emptied, so the browser keeps nothing useful."""
    request.session.clear()


async def login_required_handler(request: Request, _error: LoginRequiredError) -> Response:
    """Send a visitor without a session to the login page.

    A normal page load gets a redirect. An HTMX request would put the whole login
    page INSIDE the part it was updating, so instead it gets "HX-Redirect", which
    tells HTMX to move the whole window to /login.
    """
    if request.headers.get("HX-Request"):
        return Response(status_code=200, headers={"HX-Redirect": LOGIN_PATH})
    return RedirectResponse(LOGIN_PATH, status_code=303)
