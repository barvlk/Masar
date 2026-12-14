"""The settings page (/settings): how Masar looks, and the user's account.

Changing an option previews it at once (app.js), but nothing is kept until "حفظ".
The save button only appears when something differs from what is saved.
Saved in a cookie for now; step D7 moves it into the user's settings in the database.

Also here: POST /appearance/theme, the sun/moon buttons on the login pages. It is on
a PUBLIC router (no login needed: you choose the theme before logging in), and like
every POST it is CSRF-checked by the app-wide dependency.
"""

from datetime import date

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, Response

from tracker.core import profile
from tracker.ui.web import appearance, auth, labels
from tracker.ui.web.templating import appearance_for, templates

router = APIRouter(prefix="/settings")
public_router = APIRouter()

FONT_SIZE_LABELS = ("صغير", "وسط", "كبير")
GENDER_LABELS = {"male": "ذكر", "female": "أنثى"}


@router.get("", response_class=HTMLResponse)
def settings_page(request: Request, username: str = Depends(auth.current_user)) -> HTMLResponse:
    """Render the settings page, with the saved choices already selected."""
    saved = profile.get_profile(username)
    return templates.TemplateResponse(
        request,
        "settings.html",
        {
            "active_nav": "settings",
            "themes": [("system", "تلقائي"), ("dark", "ليلي"), ("light", "نهاري")],
            "font_sizes": list(zip(appearance.FONT_SCALES, FONT_SIZE_LABELS, strict=True)),
            "username": username,  # the login name is shown here only
            "profile": saved,
            "age": profile.age(saved, date.today()) if saved else None,
            "gender_label": GENDER_LABELS.get(saved.gender, "") if saved else "",
        },
    )


@router.post("/appearance", response_class=HTMLResponse)
async def save_appearance(request: Request) -> HTMLResponse:
    """Check the submitted choices, save them in the cookie, and answer with a toast.

    Every value goes through appearance.from_mapping, so a tampered form can only
    ever save allowed values. Digits are drawn by the server, so when they change
    the page must be drawn again: HX-Refresh asks HTMX to reload it.
    """
    old = appearance_for(request)
    form = await request.form()
    new = appearance.from_mapping({key: str(value) for key, value in form.items()})

    response = templates.TemplateResponse(request, "partials/toast.html", {"message": labels.SAVED})
    appearance.set_cookie(response, new)
    response.headers["HX-Trigger"] = "settings-saved"
    if new.digits != old.digits:
        response.headers["HX-Refresh"] = "true"
    return response


@public_router.post("/appearance/theme")
async def save_theme(request: Request) -> Response:
    """Save only the theme (the sun/moon buttons). The page already switched it with JS,
    so the answer has no content (204): there is nothing to swap in."""
    form = await request.form()
    chosen = appearance.with_theme(appearance_for(request), str(form.get("theme", "")))
    response = Response(status_code=204)
    appearance.set_cookie(response, chosen)
    return response
