"""The Reports page (/reports). Step R1: the weekly summary, numbers only.

The numbers come from analysis/reports.py (Phase 2) through ui/web/report_view.py;
this file only reads the address and answers with the page.

The week is in the address (?week=2026-12-06), so the arrows are plain links: they
work without JavaScript, can be bookmarked, and change nothing.
"""

from datetime import date
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from tracker.core import categories, entries, goals
from tracker.ui.web import auth, report_view, trend_view
from tracker.ui.web.templating import lang_for, templates

router = APIRouter(prefix="/reports")

CurrentUser = Depends(auth.current_user)


@router.get("", response_class=HTMLResponse)
def reports_page(
    request: Request, week: str = "", trend: str = "", username: str = CurrentUser
) -> Response:
    """The summary of one week (the last complete one by default).

    `trend` picks the chart's field ("Study/duration"); unknown means the default.
    `week` is read as plain text and checked here, never by FastAPI's date type: a
    bad value (an old link, a typo, "2026-13-40") is sent back to the default week
    (303) instead of an error page. A day in the middle of a week goes to that week's
    first day, and a week in the future goes to this week, so the address always
    says exactly which week is shown.
    """
    wanted = _parse_week(week)
    if week and wanted is None:
        return RedirectResponse(_address(None, trend), status_code=303)
    if wanted is not None:
        this_week = goals.week_start(entries.today(username))
        start = min(goals.week_start(wanted), this_week)
        if start != wanted:
            return RedirectResponse(_address(start, trend), status_code=303)
    lang = lang_for(request)
    report = report_view.build_report(username, wanted, lang)
    context = {
        "active_nav": "reports",
        "has_paths": bool(categories.list_categories(username)),
        # The chart ends on the week shown above, so both always talk about the same week.
        "trend": trend_view.build_trend(username, trend, report["week_start"], lang),
        **report,
    }
    return templates.TemplateResponse(request, "reports.html", context)


def _address(week: date | None, trend: str) -> str:
    """/reports with the week and the chart's field, keeping only what is set."""
    query = {"week": week.isoformat() if week else "", "trend": trend}
    kept = {key: value for key, value in query.items() if value}
    return f"/reports?{urlencode(kept)}" if kept else "/reports"


def _parse_week(raw: str) -> date | None:
    """The date in "YYYY-MM-DD", or None if it isn't one."""
    try:
        return date.fromisoformat(raw.strip())
    except ValueError:
        return None
