"""The settings page (/settings): how Masar looks, and the user's account.

Changing an option previews it at once (app.js), but nothing is kept until "حفظ".
The save button only appears when something differs from what is saved.
Saved with the account (user_settings) and in a cookie for the login pages.

The background picture has its own forms (a file can't go through the HTMX save):
upload and remove are plain forms that redirect back here with a message.
The checks on the file itself are in core/backgrounds.py.

Also here: POST /appearance/theme and /appearance/language, the sun/moon and language
buttons on the login pages. They are on a PUBLIC router (no login needed: you choose
them before logging in), and like every POST they are CSRF-checked app-wide.
"""

from datetime import date

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from tracker.core import backgrounds, profile, user_settings
from tracker.storage import file_storage
from tracker.ui.web import appearance, auth, labels
from tracker.ui.web.templating import appearance_for, background_url_for, templates

router = APIRouter(prefix="/settings")
public_router = APIRouter()

FONT_SIZE_KEYS = ("small", "medium", "large")  # labels.py: settings.font.small, ...

UPLOAD_PATH = "/settings/background"
# app.py sends a picture that is too big to even read here (see refuse_huge_bodies).
TOO_BIG_URL = "/settings?upload=too_big"
# The background messages that are errors (the others are good news).
BACKGROUND_ERRORS = frozenset({"too_big", "too_many_pixels", "not_an_image", "too_often"})


@router.get("", response_class=HTMLResponse)
def settings_page(request: Request, username: str = Depends(auth.current_user)) -> HTMLResponse:
    """Render the settings page, with the saved choices already selected."""
    saved = profile.get_profile(username)
    notice = auth.take_notice(request) or ""
    if request.query_params.get("upload") == "too_big":  # a fixed value, never echoed
        notice = "settings.background.too_big"
    return templates.TemplateResponse(
        request,
        "settings.html",
        {
            "active_nav": "settings",
            "themes": appearance.THEMES,
            "font_sizes": list(zip(appearance.FONT_SCALES, FONT_SIZE_KEYS, strict=True)),
            "username": username,  # the login name is shown here only
            "profile": saved,
            "age": profile.age(saved, date.today()) if saved else None,
            "background_url": background_url_for(request),
            "background_notice": notice if notice.startswith("settings.background.") else None,
            "background_error": notice.removeprefix("settings.background.") in BACKGROUND_ERRORS,
            "max_upload_bytes": backgrounds.MAX_UPLOAD_BYTES,
        },
    )


@router.post("/background")
async def upload_background(
    request: Request, username: str = Depends(auth.current_user)
) -> Response:
    """Save the uploaded picture as the user's background, then go back to the settings.

    The CSRF check already parsed the form, and app.py already refused a body over the
    limit. Reading at most MAX_UPLOAD_BYTES + 1 bytes is enough to know "too big".
    """
    if not request.app.state.upload_limiter.allow(f"upload:{username}"):
        return _back_to_settings(request, "too_often")
    picture = (await request.form()).get("picture")
    if not isinstance(picture, UploadFile):  # no file at all, or a text field instead
        return _back_to_settings(request, "not_an_image")
    data = await picture.read(backgrounds.MAX_UPLOAD_BYTES + 1)
    _keep_current_look(request, username)
    try:
        # Redrawing a picture takes a moment: run it on a worker thread, so the server
        # keeps answering other visitors meanwhile.
        await run_in_threadpool(backgrounds.save_upload, username, data)
    except backgrounds.BackgroundError as refused:
        return _back_to_settings(request, refused.reason)
    return _back_to_settings(request, "saved")


@router.post("/background/remove")
def remove_background(request: Request, username: str = Depends(auth.current_user)) -> Response:
    """Go back to the theme's own background; the uploaded file is deleted."""
    backgrounds.remove_upload(username)
    return _back_to_settings(request, "removed")


@router.get("/background/mine")
def my_background(username: str = Depends(auth.current_user)) -> Response:
    """Send the logged-in user's OWN picture.

    No name or number in the address: who you are comes from the session, so there
    is nothing to change in the URL to see someone else's picture.
    """
    path = backgrounds.uploaded_file(username)
    if path is None:
        return Response(status_code=404)
    return Response(
        file_storage.read_bytes(path),
        media_type="image/webp",
        # private: only this browser may keep it, never a shared cache on the way.
        # A new upload has a new name, and the page asks for ?v=<name>, so a day is safe.
        headers={"Cache-Control": "private, max-age=86400"},
    )


@router.post("/appearance", response_class=HTMLResponse)
async def save_appearance(request: Request) -> HTMLResponse:
    """Check the submitted choices, save them (account + cookie), and answer with a toast.

    Every value goes through appearance.from_mapping, so a tampered form can only
    ever save allowed values. Every word is drawn by the server, so when the language
    changes the page must be drawn again: HX-Refresh asks HTMX to reload it.
    """
    old = appearance_for(request)
    form = await request.form()
    new = appearance.from_mapping({key: str(value) for key, value in form.items()})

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


def _back_to_settings(request: Request, result: str) -> RedirectResponse:
    """Redirect to the settings page (303: "go and GET it") with a one-time message."""
    auth.set_notice(request, f"settings.background.{result}")
    return RedirectResponse("/settings#background", status_code=303)


def _keep_current_look(request: Request, username: str) -> None:
    """Save the look the user sees now into their account, if it was never saved.

    The first background save creates the account's settings row, and a new row holds
    the DEFAULT look. Someone who only chose a theme in the cookie would suddenly lose
    it. Saving what they see first keeps the page exactly as it was.
    """
    if user_settings.get_appearance(username) is None:
        now = appearance_for(request)
        user_settings.save_appearance(username, now.theme, now.font_scale, now.language)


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
