"""The settings page (/settings): every option that changes how Masar looks, in one place.

Changing an option previews it at once (app.js), but nothing is kept until "حفظ".
The save button only appears when something differs from what is saved.
Saved in a cookie for now; step D7 moves it into the user's settings in the database.
⚠️ Like every changing request, the POST will need the CSRF token from step B2.
"""

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from tracker.ui.web import appearance, labels
from tracker.ui.web.templating import appearance_for, templates

router = APIRouter(prefix="/settings")


@router.get("", response_class=HTMLResponse)
def settings_page(request: Request) -> HTMLResponse:
    """Render the settings page, with the saved choices already selected."""
    return templates.TemplateResponse(
        request,
        "settings.html",
        {
            "active_nav": "settings",
            "themes": [("system", "تلقائي"), ("dark", "ليلي"), ("light", "نهاري")],
            "font_sizes": list(
                zip(appearance.FONT_SCALES, ("صغير", "عادي", "كبير", "أكبر"), strict=True)
            ),
            "overlay_range": appearance.OVERLAY_RANGE,
            "blur_range": appearance.BLUR_RANGE,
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
    response.set_cookie(
        appearance.COOKIE_NAME,
        appearance.to_cookie(new),
        max_age=appearance.COOKIE_MAX_AGE,
        httponly=True,  # page scripts never need to read it, so they can't
        samesite="lax",  # not sent along with forms posted from other sites
        # secure=True comes with the session settings in B2 (HTTPS in production).
        # This cookie holds no secret, only how the page looks.
    )
    response.headers["HX-Trigger"] = "settings-saved"
    if new.digits != old.digits:
        response.headers["HX-Refresh"] = "true"
    return response
