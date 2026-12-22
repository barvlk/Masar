"""Error pages: what a visitor sees when something goes wrong (404, 405, 500...).

Without this, FastAPI answers every error with raw JSON like {"detail":"Not Found"}:
English, unstyled, with no way back, and it tells a stranger which framework we run.
Here every error gets ONE page in the app's own look and the visitor's language, with
a button back home. What went wrong stays in the server's log, never in the page.

Who gets what:
- a browser: the page (errors/error.html).
- HTMX (a click inside a page): a short text. HTMX doesn't put 4xx/5xx answers in
  the page (skeleton.html, responseHandling), so a full page would be wasted bytes.
- a program that asks only for JSON (Accept: application/json): JSON, like an API.
  Masar has no API today; this keeps the door open without changing anything for people.
"""

from typing import Any

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, Response
from starlette.exceptions import HTTPException

from tracker import config
from tracker.ui.web import appearance, labels
from tracker.ui.web.templating import is_htmx, templates

# Statuses that may not carry a body at all (HTTP rules): answered empty.
_NO_BODY = {204, 304}

ERROR_TEMPLATE = "errors/error.html"


def page_key(status: int) -> str:
    """The labels.py prefix for this status: its own words for 404 and 5xx, general ones else."""
    if status == 404:
        return "error.not_found"
    if status >= 500:
        return "error.server"
    return "error.other"


def wants_json(request: Request) -> bool:
    """True when the client asked for JSON and not for HTML (a program, not a browser).

    Browsers always list text/html in Accept when they open a page, so they never get JSON.
    """
    accept = request.headers.get("accept", "")
    return "application/json" in accept and "text/html" not in accept


async def http_error_handler(request: Request, error: HTTPException) -> Response:
    """Any HTTPException: a page that doesn't exist (404), a GET on a POST-only address
    (405), or a 404/400 raised by a route (someone else's entry, a bad rating...).

    The exception's own headers are kept (405 must say which methods are allowed).
    """
    status = error.status_code
    if status in _NO_BODY:
        return Response(status_code=status, headers=error.headers)
    if wants_json(request):
        return JSONResponse({"detail": error.detail}, status_code=status, headers=error.headers)
    key = page_key(status)
    if is_htmx(request):
        title = labels.t(f"{key}.title", _cookie_appearance(request).language)
        return PlainTextResponse(title, status_code=status, headers=error.headers)
    # A normal page render: it runs the context processor, so the page has the user's
    # theme, accent color and language from their account.
    return templates.TemplateResponse(
        request,
        ERROR_TEMPLATE,
        {"page": key, "status": status},
        status_code=status,
        headers=error.headers,
    )


async def validation_error_handler(request: Request, error: Exception) -> Response:
    """FastAPI's own check of a route's parameters failed (a typed value that isn't one).

    Answered as 400 "bad request", NOT FastAPI's usual 422: in Masar, 422 means "a form
    came back with messages for the user", and HTMX swaps it into the page
    (FORM_ERROR_STATUS). A raw list of failed checks must never land inside a card.
    """
    return await http_error_handler(request, HTTPException(status_code=400))


def server_error_response(request: Request) -> Response:
    """The page for a crash (500), built WITHOUT the database or the session.

    A crash is often the database itself being down, so this page may not depend on it:
    the language and theme come from the appearance cookie only, and no user is shown.
    If even this fails, a plain line of text: the error page must never error.
    """
    if wants_json(request):
        return JSONResponse({"detail": "Internal Server Error"}, status_code=500)
    if is_htmx(request):
        title = labels.t("error.server.title", _cookie_appearance(request).language)
        return PlainTextResponse(title, status_code=500)
    try:
        html = templates.env.get_template(ERROR_TEMPLATE).render(_offline_context(request))
    except Exception:  # noqa: BLE001 - last resort: anything here means "send plain text"
        return PlainTextResponse("500 Internal Server Error", status_code=500)
    return HTMLResponse(html, status_code=500)


def _cookie_appearance(request: Request) -> appearance.Appearance:
    """The visitor's look and language from the cookie alone (no database needed)."""
    return appearance.from_cookie(request.cookies.get(appearance.COOKIE_NAME))


def _offline_context(request: Request) -> dict[str, Any]:
    """Everything skeleton.html needs, made without the database or the session.

    The same names the context processor (templating._appearance_processor) gives every
    page, filled with safe defaults: no user, no CSRF token (the page has no form), the
    theme's own accent color.
    """
    chosen = _cookie_appearance(request)
    return {
        "request": request,
        "page": "error.server",
        "status": 500,
        "appearance": chosen,
        "lang": chosen.language,
        "dir": labels.DIRECTIONS[chosen.language],
        "timezone": config.DEFAULT_TIMEZONE,
        "csrf_token": "",
        "user": None,
        "display_name": None,
        "accents": None,
    }


# What app.py registers, in one place: (exception class, handler).
HANDLERS = (
    (HTTPException, http_error_handler),
    (RequestValidationError, validation_error_handler),
)
