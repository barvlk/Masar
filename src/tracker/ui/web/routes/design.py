"""The design workbench (/design): components on their own, to check the look.

Not in the menu: the real pages (Today, My paths, Settings) use these components with
real data. This page keeps the button set and a sample week, to try style changes
without needing entries. It must be hidden in production (IDEAS.md).
"""

from datetime import date, timedelta

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from tracker.ui.web import labels, week_view
from tracker.ui.web.templating import lang_for, templates

router = APIRouter(prefix="/design")

# A sample week: Thursday plays "today"; Sunday, Monday, Wednesday and Thursday were logged.
SAMPLE_TODAY = date(2026, 12, 17)
SAMPLE_LOGGED = [SAMPLE_TODAY - timedelta(days=n) for n in (4, 3, 1, 0)]


@router.get("", response_class=HTMLResponse)
def design_page(request: Request) -> HTMLResponse:
    """The workbench page."""
    lang = lang_for(request)
    return templates.TemplateResponse(
        request,
        "design.html",
        {**week_view.build_week(SAMPLE_LOGGED, SAMPLE_TODAY, lang), "active_nav": ""},
    )


@router.get("/toast", response_class=HTMLResponse)
def toast(request: Request) -> HTMLResponse:
    """One toast message (an HTMX partial), for the "save" example button."""
    message = labels.t("saved", lang_for(request))
    return templates.TemplateResponse(request, "partials/toast.html", {"message": message})
