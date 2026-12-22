"""Email pages: "confirm your email" (and its gate), "forgot password" and "new password".

All the real work is in auth/accounts.py; emails are written by services/notices.py
and sent by services/mailer.py. Kept apart from routes/auth.py so each file stays short.

Three habits on every page here:
- Emails are sent AFTER the reply (BackgroundTasks): the page doesn't wait for the
  mail server, and a slow or failing server can't reveal anything through timing.
- Anything that sends an email is rate limited per IP AND per destination address,
  so nobody can flood someone's inbox, even by changing IP.
- A link in an email only OPENS a page with a button. The change happens on the POST.
  Why: mail scanners and link previews open (GET) every link they see; if opening
  were enough, a scanner could use up a reset link before its owner does.
"""

from collections.abc import Callable

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from tracker import config
from tracker.auth import accounts, rules
from tracker.services import notices
from tracker.ui.web import auth, labels
from tracker.ui.web.rate_limit import client_ip
from tracker.ui.web.templating import FORM_ERROR_STATUS, lang_for, templates

router = APIRouter()

FORGOT_PATH = "/forgot"


# ---------------- the gate: an account whose email isn't confirmed yet ----------------


@router.get(auth.VERIFY_PENDING_PATH, response_class=HTMLResponse)
def verify_pending_page(request: Request, username: str = Depends(auth.logged_in_user)) -> Response:
    """The only page an unconfirmed account can see: "check your inbox", with resend,
    "typed the wrong email?" and log out."""
    if request.state.email_verified:
        return RedirectResponse(auth.HOME_PATH, status_code=303)
    return _pending_page(request, username, notice=auth.take_notice(request))


@router.post(f"{auth.VERIFY_PENDING_PATH}/resend", response_class=HTMLResponse)
def resend_verification(
    request: Request, background: BackgroundTasks, username: str = Depends(auth.logged_in_user)
) -> Response:
    """Send a fresh confirmation link. The new link cancels the older ones."""
    if request.state.email_verified:
        return RedirectResponse(auth.HOME_PATH, status_code=303)
    address = accounts.account_summary(username)["email"]
    if not _may_send_to(request, address):
        return _pending_page(
            request, username, 429, error=labels.t("rate_limited", lang_for(request))
        )
    made = accounts.verification_link_token(username)
    if made:
        _send_later(background, notices.verification_message, *made, lang_for(request))
    auth.set_notice(request, "pending.sent")
    return RedirectResponse(auth.VERIFY_PENDING_PATH, status_code=303)


@router.post(f"{auth.VERIFY_PENDING_PATH}/change", response_class=HTMLResponse)
async def change_email(
    request: Request, background: BackgroundTasks, username: str = Depends(auth.logged_in_user)
) -> Response:
    """Fix a mistyped address (only before it's confirmed), and send the link to the new one."""
    if request.state.email_verified:
        return RedirectResponse(auth.HOME_PATH, status_code=303)
    lang = lang_for(request)
    new_email = str((await request.form()).get("email", ""))
    if not _may_send_to(request, rules.normalize_email(new_email)):
        return _pending_page(request, username, 429, error=labels.t("rate_limited", lang))
    try:
        made = accounts.change_unverified_email(username, new_email)
    except accounts.AccountError as error:
        messages = [labels.account_message(message, lang) for message in error.messages]
        return _pending_page(
            request, username, FORM_ERROR_STATUS, errors=messages, typed_email=new_email
        )
    _send_later(background, notices.verification_message, *made, lang)
    auth.set_notice(request, "pending.changed")
    return RedirectResponse(auth.VERIFY_PENDING_PATH, status_code=303)


# ---------------- the link in the "confirm your email" message ----------------


@router.get(notices.VERIFY_PATH, response_class=HTMLResponse)
def verify_link_page(request: Request, token: str = "") -> Response:
    """Opened from the email: show a button. Nothing changes until it is pressed."""
    return _render(request, "auth/verify_confirm.html", token=token)


@router.post(notices.VERIFY_PATH, response_class=HTMLResponse)
async def verify_link_submit(request: Request) -> Response:
    """Use the link: mark the email confirmed. Works whether or not this browser is logged in."""
    token = str((await request.form()).get("token", ""))
    username = accounts.verify_email(token)
    if username is None:
        if auth.session_user(request):
            return _bad_link_while_logged_in(request)
        return _message(
            request,
            400,
            "confirm.invalid_title",
            "confirm.invalid_text",
            auth.LOGIN_PATH,
            "forgot.back",
        )
    if auth.session_user(request) == username:
        # Confirmed from the same browser: straight in. (The next request reads the
        # account again, so the gate is already open.)
        return RedirectResponse(auth.HOME_PATH, status_code=303)
    return _message(
        request, 200, "confirm.done_title", "confirm.done_text", auth.LOGIN_PATH, "signup.login"
    )


def _bad_link_while_logged_in(request: Request) -> Response:
    """A dead confirmation link, opened by someone who is logged in.

    The "log in and ask for a new link" page would be confusing here: they ARE logged
    in. So: back to the gate, which says why and has the "send again" button. Most
    often the link was simply replaced by a newer one ("send again" was pressed).
    Already confirmed? Then there is nothing to do: straight to the app.
    """
    if request.state.email_verified:
        return RedirectResponse(auth.HOME_PATH, status_code=303)
    auth.set_notice(request, "pending.link_invalid")
    return RedirectResponse(auth.VERIFY_PENDING_PATH, status_code=303)


# ---------------- forgot password ----------------


@router.get(FORGOT_PATH, response_class=HTMLResponse)
def forgot_page(request: Request) -> Response:
    """Ask for the account's email."""
    return _render(request, "auth/forgot.html")


@router.post(FORGOT_PATH, response_class=HTMLResponse)
async def forgot_submit(request: Request, background: BackgroundTasks) -> Response:
    """Email a reset link, if an account has this address.

    The answer is THE SAME whether the address is registered or not, so this page
    can't be used to find out who has an account here.
    """
    lang = lang_for(request)
    typed = str((await request.form()).get("email", ""))
    address = rules.normalize_email(typed)
    errors = rules.validate_email(address)
    if errors:  # a malformed address says nothing about who is registered
        messages = [labels.account_message(message, lang) for message in errors]
        return _render(
            request, "auth/forgot.html", FORM_ERROR_STATUS, errors=messages, typed_email=typed
        )
    if not _may_send_to(request, address):
        error = labels.t("rate_limited", lang)
        return _render(request, "auth/forgot.html", 429, errors=[error], typed_email=typed)
    made = accounts.password_reset_token(address)
    if made:
        _send_later(background, notices.reset_message, *made, lang)
    return _message(
        request,
        200,
        "forgot.sent_title",
        "forgot.sent",
        auth.LOGIN_PATH,
        "forgot.back",
        minutes=config.PASSWORD_RESET_MINUTES,
    )


# ---------------- the link in the "reset your password" message ----------------


@router.get(notices.RESET_PATH, response_class=HTMLResponse)
def reset_page(request: Request, token: str = "") -> Response:
    """Opened from the email: the new-password form, or "this link doesn't work".

    Checking the link here uses nothing up; only the POST does.
    """
    if not accounts.reset_link_is_valid(token):
        return _reset_invalid(request)
    return _render(request, "auth/reset.html", token=token)


@router.post(notices.RESET_PATH, response_class=HTMLResponse)
async def reset_submit(request: Request, background: BackgroundTasks) -> Response:
    """Set the new password, log out every device, and email a warning to the owner."""
    form = await request.form()
    lang = lang_for(request)
    token = str(form.get("token", ""))
    password = str(form.get("password", ""))
    if password != str(form.get("password_confirm", "")):
        errors = [labels.t("signup.passwords_differ", lang)]
        return _render(request, "auth/reset.html", FORM_ERROR_STATUS, token=token, errors=errors)
    try:
        username, address = accounts.reset_password(token, password)
    except accounts.AccountError as error:
        if accounts.RESET_LINK_INVALID_MESSAGE in error.messages:
            return _reset_invalid(request, 400)
        messages = [labels.account_message(message, lang) for message in error.messages]
        return _render(request, "auth/reset.html", FORM_ERROR_STATUS, token=token, errors=messages)
    # The warning goes to the owner, so a reset they didn't ask for doesn't go unnoticed.
    _send_later(background, notices.password_changed_message, username, address, lang)
    auth.log_out(request)  # this browser too: its server session was just deleted
    auth.set_notice(request, "login.password_changed")
    return RedirectResponse(auth.LOGIN_PATH, status_code=303)


# ---------------- helpers ----------------


def _may_send_to(request: Request, address: str) -> bool:
    """Rate limits for anything that sends an email: per IP, then per destination address."""
    state = request.app.state
    return state.email_ip_limiter.allow(client_ip(request)) and state.email_address_limiter.allow(
        f"to:{address}"
    )


def _send_later(
    background: BackgroundTasks, build: Callable[..., notices.Message], *args: str
) -> None:
    """Build and send a message after the reply is out. Failures are logged, never shown."""
    background.add_task(notices.send_quietly, build, *args)


def _pending_page(
    request: Request, username: str, status: int = 200, **context: object
) -> Response:
    """The "check your inbox" page for `username`, showing where the link was sent."""
    email = accounts.account_summary(username)["email"]
    return _render(request, "auth/verify_pending.html", status, email=email, **context)


def _reset_invalid(request: Request, status: int = 400) -> Response:
    """The "this reset link doesn't work" page, with a way to ask for a new one."""
    return _message(
        request,
        status,
        "reset.invalid_title",
        "reset.invalid_text",
        FORGOT_PATH,
        "reset.new_link",
        minutes=config.PASSWORD_RESET_MINUTES,
    )


def _message(
    request: Request,
    status: int,
    title: str,
    text: str,
    link: str,
    link_label: str,
    **params: object,
) -> Response:
    """A short page with a title, one sentence and one button (labels.py keys)."""
    lang = lang_for(request)
    return _render(
        request,
        "auth/message.html",
        status,
        title=labels.t(title, lang),
        text=labels.t(text, lang, **params),
        link=link,
        link_label=labels.t(link_label, lang),
    )


def _render(request: Request, template: str, status: int = 200, **context: object) -> Response:
    """Render an email page. Missing values get safe defaults, so templates stay simple."""
    defaults = {"errors": [], "error": None, "notice": None, "token": "", "typed_email": ""}
    return templates.TemplateResponse(
        request, template, {**defaults, **context}, status_code=status
    )
