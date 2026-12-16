"""The FastAPI application: builds the app and puts every protection in place, once.

Run it locally (MASAR_DEV=1 allows plain http and a temporary key):
    MASAR_DEV=1 uvicorn tracker.ui.web.app:create_app --factory --reload

--factory: uvicorn calls create_app() itself. There is no app built at import time,
so importing this module (in tests) never needs the secret key.
"""

import logging
import os
import secrets
from collections.abc import Awaitable, Callable

from fastapi import Depends, FastAPI, Request
from fastapi.responses import PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from tracker import config
from tracker.core import backgrounds
from tracker.ui.web import auth, csrf
from tracker.ui.web.rate_limit import RateLimiter
from tracker.ui.web.routes import auth as auth_routes
from tracker.ui.web.routes import categories, design, email_links, settings, today
from tracker.ui.web.templating import STATIC_DIR, templates

SESSION_COOKIE = "masar-session"

# Sent with every response. Each one switches off a browser feature we don't use,
# so an attacker can't use it either.
SECURITY_HEADERS = {
    # Content Security Policy: only our own scripts, styles, fonts and images may load.
    # No inline <script>, no other sites, nobody may show our pages inside a frame.
    # 'unsafe-inline' for styles only: base.html writes the user's checked sizes in a <style>.
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; font-src 'self'; connect-src 'self'; object-src 'none'; "
        "form-action 'self'; frame-ancestors 'none'; base-uri 'self'"
    ),
    "X-Content-Type-Options": "nosniff",  # a file is what its type says, never guessed
    "X-Frame-Options": "DENY",  # older browsers: no framing (clickjacking)
    "Referrer-Policy": "same-origin",  # our URLs aren't sent to other sites
}

# The biggest body any request may have: one background picture plus room for the
# form around it (field names, boundaries). Nothing else we receive comes near this.
MAX_REQUEST_BYTES = backgrounds.MAX_UPLOAD_BYTES + 64 * 1024

logger = logging.getLogger(__name__)


def create_app(secret_key: str | None = None, dev: bool | None = None) -> FastAPI:
    """Build and return the web app.

    secret_key / dev: tests pass them directly. The real server reads them from the
    environment (MASAR_SECRET_KEY, MASAR_DEV), never from the code.
    """
    if dev is None:
        dev = os.environ.get("MASAR_DEV") == "1"
    secret_key = secret_key or _secret_key_from_environment(dev)

    # dependencies=[...] runs for EVERY route: no route can forget the CSRF check.
    # The automatic API docs pages (/docs, /redoc, /openapi.json) are switched off:
    # this is a website, not a public API, so there is no reason to list our routes.
    app = FastAPI(
        title="Masar",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        dependencies=[Depends(csrf.verify_csrf)],
    )

    # The signed session cookie. max_age is renewed on every response, so it works
    # as an idle timeout: 30 days without a request and the session is gone.
    app.add_middleware(
        SessionMiddleware,
        secret_key=secret_key,
        session_cookie=SESSION_COOKIE,
        max_age=config.SESSION_IDLE_DAYS * 24 * 60 * 60,
        same_site="lax",  # not sent with forms posted from other sites
        https_only=not dev,  # "Secure": only over HTTPS (plain http is allowed in dev only)
    )  # HttpOnly is always on in SessionMiddleware: page scripts can't read the cookie.

    @app.middleware("http")
    async def add_security_headers(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        """Add the security headers, and stop browsers from storing private pages."""
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        if response.headers.get("content-type", "").startswith("text/html"):
            # After logout, the back button must not show a cached private page.
            response.headers.setdefault("Cache-Control", "no-store")
        elif request.url.path.startswith("/static/"):
            # The browser may keep CSS/JS/fonts, but must ask before using them. If the
            # file didn't change, the answer is a tiny "304 Not Modified", not the file.
            response.headers.setdefault("Cache-Control", "no-cache")
        return response

    @app.middleware("http")
    async def refuse_huge_bodies(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        """Refuse a body bigger than MAX_REQUEST_BYTES, BEFORE anything reads it.

        Why here and not in the route: the CSRF check reads the whole form (file
        included) before any route runs. Without this, a 1 GB "picture" would be
        written to the server's disk first and refused only afterwards.
        """
        if request.method in csrf.UNSAFE_METHODS:
            length = request.headers.get("content-length")
            if length is None and "transfer-encoding" in request.headers:
                # A body sent in pieces has no size up front. Browsers always send the
                # size for forms, so only unusual clients are refused.
                return PlainTextResponse("Length Required", status_code=411)
            if length is not None and (not length.isdigit() or int(length) > MAX_REQUEST_BYTES):
                if request.url.path == settings.UPLOAD_PATH:
                    # Back to the settings page with a clear message, not a bare error.
                    return RedirectResponse(settings.TOO_BIG_URL, status_code=303)
                return PlainTextResponse("Request too large", status_code=413)
        return await call_next(request)

    app.add_exception_handler(auth.LoginRequiredError, auth.login_required_handler)
    app.add_exception_handler(auth.EmailNotVerifiedError, auth.email_not_verified_handler)
    app.add_exception_handler(csrf.CsrfError, _csrf_failed)

    # One limiter per form, kept on the app (not global), so each test app starts fresh.
    app.state.login_limiter = RateLimiter(*config.LOGIN_RATE_LIMIT)
    app.state.signup_limiter = RateLimiter(*config.SIGNUP_RATE_LIMIT)
    # Emails ("forgot password", "send the link again"): per IP AND per address/account,
    # so nobody can flood someone's inbox, even while changing IP.
    app.state.email_ip_limiter = RateLimiter(*config.EMAIL_IP_RATE_LIMIT)
    app.state.email_address_limiter = RateLimiter(*config.EMAIL_ADDRESS_RATE_LIMIT)
    app.state.upload_limiter = RateLimiter(*config.UPLOAD_RATE_LIMIT)  # per account

    # Files in static/ (CSS, fonts, icons, htmx) are served as they are, under /static/...
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    app.include_router(auth_routes.router)
    # Public too: the gate pages check the session themselves (auth.logged_in_user),
    # and the links in emails must work from any browser.
    app.include_router(email_links.router)
    app.include_router(settings.public_router)  # the sun/moon buttons work before login
    # Private pages: Depends(current_user) sends anyone without a session to /login.
    private = [Depends(auth.current_user)]
    app.include_router(design.router, dependencies=private)
    app.include_router(settings.router, dependencies=private)
    app.include_router(categories.router, dependencies=private)
    app.include_router(today.router, dependencies=private)
    return app


async def _csrf_failed(request: Request, _error: csrf.CsrfError) -> Response:
    """Refuse the request with a page that explains it, instead of raw JSON.

    HTMX: the page in the browser holds an outdated token, so we ask HTMX to reload
    it (HX-Refresh); the reloaded page carries the current token.
    Nothing was changed, and the session is untouched: a logged-in user stays logged in.
    """
    if request.headers.get("HX-Request"):
        return Response(status_code=403, headers={"HX-Refresh": "true"})
    return templates.TemplateResponse(request, "errors/csrf.html", status_code=403)


def _secret_key_from_environment(dev: bool) -> str:
    """Return MASAR_SECRET_KEY. Without it: a temporary key in dev, a hard stop otherwise.

    Refusing to start is on purpose. A missing or guessable key in production would let
    anyone sign their own session cookie and log in as any user.
    """
    key = os.environ.get("MASAR_SECRET_KEY")
    if key:
        return key
    if dev:
        logger.warning("MASAR_SECRET_KEY not set: using a temporary key (sessions end on restart).")
        return secrets.token_hex(32)
    raise RuntimeError("MASAR_SECRET_KEY is not set. See .env.example.")
