"""Account pages: sign up, log in, log out. All the real work is done by auth/accounts.py.

These are plain HTML forms (no HTMX): they work even without JavaScript, and a
successful login ends with a redirect, so pressing refresh can't send the password again.
Every POST is CSRF-checked by the app-wide dependency (csrf.verify_csrf), including
the login form itself: otherwise an evil site could log you in to ITS account.
"""

from datetime import date

from fastapi import APIRouter, BackgroundTasks, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from tracker import config
from tracker.auth import accounts, rules
from tracker.core import profile
from tracker.services import notices
from tracker.ui.web import auth, labels
from tracker.ui.web.rate_limit import client_ip
from tracker.ui.web.templating import lang_for, templates

router = APIRouter()

HOME_PATH = auth.HOME_PATH
# The sign-up fields that are sent back into the form after a mistake. Never the passwords.
SIGNUP_FIELDS = ("display_name", "age", "gender", "username", "email")
GENDER_CHOICES = config.GENDERS  # shown as t("gender.male") / t("gender.female")


@router.get("/")
def home(request: Request) -> RedirectResponse:
    """The site's front door: today's page if logged in, the login page if not."""
    target = HOME_PATH if auth.session_user(request) else auth.LOGIN_PATH
    return RedirectResponse(target, status_code=303)


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request) -> Response:
    """Show the login form.

    If this browser is already logged in, the page says WHO is logged in, with
    "continue" and "not you? log out". It never silently opens that account: on a
    shared device, the next person must see it's someone else's account.
    """
    return _render(request, "auth/login.html", notice=auth.take_notice(request))


@router.post("/login", response_class=HTMLResponse)
async def login_submit(request: Request) -> Response:
    """Check the username and password, then start the session.

    Every failure shows the same message (wrong name or wrong password), so the
    page never reveals which usernames exist. accounts.login() also counts the
    failures and locks the name after 5.
    """
    form = await request.form()
    lang = lang_for(request)
    username = str(form.get("username", ""))
    if not request.app.state.login_limiter.allow(client_ip(request)):
        return _render(
            request, "auth/login.html", 429, error=labels.t("rate_limited", lang), username=username
        )
    try:
        name = accounts.login(username, str(form.get("password", "")))
    except accounts.AccountLockedError:
        return _render(
            request, "auth/login.html", 400, error=labels.t("login.locked", lang), username=username
        )
    except accounts.LoginError:
        return _render(
            request, "auth/login.html", 400, error=labels.t("login.failed", lang), username=username
        )
    auth.log_in(request, name)
    # 303 "See Other": the browser follows it with a GET, so refresh won't re-post the form.
    return RedirectResponse(HOME_PATH, status_code=303)


@router.get("/signup", response_class=HTMLResponse)
def signup_page(request: Request) -> Response:
    """Show the sign-up form (or, like /login, who is already logged in on this device)."""
    return _render(request, "auth/signup.html")


@router.post("/signup", response_class=HTMLResponse)
async def signup_submit(request: Request, background: BackgroundTasks) -> Response:
    """Create the account, log in, and email the confirmation link.

    The new account lands on the "check your inbox" page: until the email is
    confirmed it can do nothing else (auth.current_user enforces that everywhere).
    """
    form = await request.form()
    lang = lang_for(request)
    typed = {name: str(form.get(name, "")) for name in SIGNUP_FIELDS}  # sent back on errors
    if not request.app.state.signup_limiter.allow(client_ip(request)):
        errors = [labels.t("rate_limited", lang)]
        return _render(request, "auth/signup.html", 429, errors=errors, **typed)

    # Check EVERYTHING before creating anything, and show every problem at once.
    errors = _signup_errors(
        typed, str(form.get("password", "")), str(form.get("password_confirm", "")), lang
    )
    if errors:
        return _render(request, "auth/signup.html", 400, errors=errors, **typed)
    new_profile = profile.build_profile(
        typed["display_name"], typed["age"], typed["gender"], date.today()
    )
    try:
        username = accounts.create_account(
            typed["username"], str(form.get("password", "")), typed["email"]
        )
    except accounts.AccountError as error:  # left here: the name or the email is taken
        messages = [labels.account_message(message, lang) for message in error.messages]
        return _render(request, "auth/signup.html", 400, errors=messages, **typed)
    profile.save_profile(username, new_profile)

    made = accounts.verification_link_token(username)
    if made:  # sent after the reply, so the page doesn't wait for the mail server
        background.add_task(notices.send_quietly, notices.verification_message, *made, lang)
    auth.log_in(request, username)
    auth.show_welcome(request)  # the "أهلًا مجيد" message, once the email is confirmed
    return RedirectResponse(auth.VERIFY_PENDING_PATH, status_code=303)


@router.post("/logout")
def logout(request: Request) -> RedirectResponse:
    """End the session. A POST (with CSRF), not a link: a GET link could be triggered by
    any other site (an <img src="masar/logout">) and log you out without asking."""
    auth.log_out(request)
    return RedirectResponse(auth.LOGIN_PATH, status_code=303)


def _signup_errors(typed: dict[str, str], password: str, confirm: str, lang: str) -> list[str]:
    """Every problem with the sign-up form, in the visitor's language, creating nothing."""
    errors = rules.validate_username(rules.normalize_username(typed["username"]))
    errors += rules.validate_email(rules.normalize_email(typed["email"]))
    errors += rules.validate_password(password)
    try:
        profile.build_profile(typed["display_name"], typed["age"], typed["gender"], date.today())
    except profile.ProfileError as error:
        errors += error.messages
    messages = [labels.account_message(message, lang) for message in errors]
    if password != confirm:
        messages.append(labels.t("signup.passwords_differ", lang))
    return messages


def _render(request: Request, template: str, status: int = 200, **context: object) -> Response:
    """Render an account page. Missing values get safe defaults, so templates stay simple."""
    # The typed values go under "form", not loose: the shared context (templating.py)
    # already has a "display_name" (the logged-in user's), and loose names would clash.
    typed = {name: context.pop(name, "") for name in SIGNUP_FIELDS}
    defaults = {"error": None, "errors": [], "notice": None, "genders": GENDER_CHOICES}
    context["form"] = typed
    return templates.TemplateResponse(
        request, template, {**defaults, **context}, status_code=status
    )
