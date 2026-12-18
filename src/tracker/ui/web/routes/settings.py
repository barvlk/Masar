"""The settings page (/settings): how Masar looks, and the user's account.

Changing an option previews it at once (app.js), but nothing is kept until "حفظ".
The save button only appears when something differs from what is saved.
Saved with the account (user_settings) and in a cookie for the login pages.
The accent color is saved with the account only (the login pages keep the theme's own).

Also here: POST /settings/password, to change the password (the current one first).

Also here: POST /appearance/theme and /appearance/language, the sun/moon and language
buttons on the login pages. They are on a PUBLIC router (no login needed: you choose
them before logging in), and like every POST they are CSRF-checked app-wide.
"""

from datetime import date

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from tracker.auth import accounts
from tracker.core import profile, user_settings
from tracker.services import notices
from tracker.ui.web import accents, appearance, auth, labels
from tracker.ui.web.templating import appearance_for, is_htmx, templates

router = APIRouter(prefix="/settings")
public_router = APIRouter()

FONT_SIZE_KEYS = ("small", "medium", "large")  # labels.py: settings.font.small, ...


@router.get("", response_class=HTMLResponse)
def settings_page(request: Request, username: str = Depends(auth.current_user)) -> HTMLResponse:
    """Render the settings page, with the saved choices already selected."""
    return _page(request, username)


@router.post("/password", response_class=HTMLResponse)
async def change_password(
    request: Request, background: BackgroundTasks, username: str = Depends(auth.current_user)
) -> Response:
    """Change the password after checking the current one (CLAUDE.md: the account is the
    user's own). The rules and the lockout live in auth/accounts.change_password:
    5 wrong "current password" tries lock the account, like the login form.

    On success: every session ends (this browser too), the owner gets a warning email
    (a stranger at an unlocked computer can't change it unnoticed), and we go to login.
    """
    lang = appearance_for(request).language
    form = await request.form()
    old = str(form.get("old_password", ""))
    new = str(form.get("new_password", ""))
    if new != str(form.get("new_password_confirm", "")):
        return _page(request, username, 400, [labels.t("signup.passwords_differ", lang)])
    try:
        accounts.change_password(username, old, new)
    except accounts.AccountError as error:
        messages = [labels.account_message(message, lang) for message in error.messages]
        return _page(request, username, 400, messages)
    address = accounts.account_summary(username)["email"]
    # After the reply, and quietly: a mail problem must not undo or hide the change.
    background.add_task(
        notices.send_quietly, notices.password_changed_message, username, address, lang
    )
    auth.log_out(request)  # its server session is already gone; empty the cookie too
    auth.set_notice(request, "login.password_changed")
    return RedirectResponse(auth.LOGIN_PATH, status_code=303)


def _page(
    request: Request, username: str, status: int = 200, password_errors: list[str] | None = None
) -> HTMLResponse:
    """The settings page; `password_errors` are shown in the change-password form."""
    saved = profile.get_profile(username)
    return templates.TemplateResponse(
        request,
        "settings.html",
        {
            "password_errors": password_errors or [],
            "active_nav": "settings",
            "themes": appearance.THEMES,
            "font_sizes": list(zip(appearance.FONT_SCALES, FONT_SIZE_KEYS, strict=True)),
            "username": username,  # the login name is shown here only
            "profile": saved,
            "age": profile.age(saved, date.today()) if saved else None,
            "accent": user_settings.get_accent(username),
            # Each choice with its colors, so the page can preview it before saving.
            "accent_choices": [
                (name, accents.accents_for_choice(name) or accents.THEME_OWN)
                for name in accents.NAMES
            ],
        },
        status_code=status,
    )


@router.post("/appearance", response_class=HTMLResponse)
async def save_appearance(request: Request) -> Response:
    """Check the submitted choices, save them (account + cookie), and answer with a toast.

    Every value goes through appearance.from_mapping, so a tampered form can only
    ever save allowed values. Every word is drawn by the server, so when the language
    changes the page must be drawn again: HX-Refresh asks HTMX to reload it.
    """
    old = appearance_for(request)
    form = await request.form()
    new = appearance.from_mapping({key: str(value) for key, value in form.items()})
    _keep_accent(request, str(form.get("accent", "")))
    if not is_htmx(request):
        # A plain form post (no HTMX): save, then show the settings page again.
        redirect = RedirectResponse("/settings", status_code=303)
        _keep(request, redirect, new)
        return redirect

    message = labels.t("saved", new.language)
    response = templates.TemplateResponse(request, "partials/toast.html", {"message": message})
    _keep(request, response, new)
    response.headers["HX-Trigger"] = "settings-saved"
    if new.language != old.language:
        response.headers["HX-Refresh"] = "true"
    return response


@public_router.post("/appearance/theme")
async def save_theme(request: Request) -> Response:
    """Save only the theme (the sun/moon buttons). The page already switched it with JS,
    so the answer has no content (204): there is nothing to swap in."""
    form = await request.form()
    chosen = appearance.with_theme(appearance_for(request), str(form.get("theme", "")))
    response = Response(status_code=204)
    _keep(request, response, chosen)
    return response


@public_router.post("/appearance/language")
async def save_language(request: Request) -> Response:
    """Save only the language (the switch on the login pages), then reload the page:
    every word comes from the server, so only a fresh page shows the new language."""
    form = await request.form()
    chosen = appearance.with_language(appearance_for(request), str(form.get("language", "")))
    response = Response(status_code=204, headers={"HX-Refresh": "true"})
    _keep(request, response, chosen)
    return response


def _keep_accent(request: Request, name: str) -> None:
    """Save the picked accent color, if it is one of the choices (else keep the old one).

    A tampered form can only ever save one of accents.NAMES; the database checks too.
    """
    user = auth.session_user(request)
    if user and name in accents.NAMES:
        user_settings.save_accent(user, name)


def _keep(request: Request, response: Response, chosen: appearance.Appearance) -> None:
    """Remember `chosen` everywhere it is read.

    - In the account, when someone is logged in: it follows them to every device.
    - In the cookie, always: the login pages (no account yet) use it, and it keeps
      the same look right after logging out.
    - On request.state: the rest of THIS request (the toast) already uses the new look.
    """
    user = auth.session_user(request)
    if user:
        user_settings.save_appearance(user, chosen.theme, chosen.font_scale, chosen.language)
    appearance.set_cookie(response, chosen)
    request.state.appearance = chosen
