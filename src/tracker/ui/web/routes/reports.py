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
from tracker.ui.web import auth, link_view, report_view, trend_view
from tracker.ui.web.templating import lang_for, templates

router = APIRouter(prefix="/reports")

CurrentUser = Depends(auth.current_user)


@router.get("", response_class=HTMLResponse)
def reports_page(
    request: Request,
    week: str = "",
    trend: str = "",
    x: str = "",
    y: str = "",
    username: str = CurrentUser,
) -> Response:
    """The summary of one week (the last complete one by default).

    `trend` picks the chart's field ("Study/duration"), `x` and `y` the two fields
    to link (R4); unknown means the default.
    `week` is read as plain text and checked here, never by FastAPI's date type: a
    bad value (an old link, a typo, "2026-13-40") is sent back to the default week
    (303) instead of an error page. A day in the middle of a week goes to that week's
    first day, a week in the future goes to this week, and a week before the account
    goes to its first week, so the address always says exactly which week is shown.
    """
    choices = {"trend": trend, "x": x, "y": y}
    first = report_view.first_week(username)  # the oldest week there is to show
    wanted = _parse_week(week)
    if week and wanted is None:
        return RedirectResponse(_address(None, choices), status_code=303)
    if wanted is not None:
        this_week = goals.week_start(entries.today(username))
        start = min(goals.week_start(wanted), this_week)
        # Nor before the account's first week (?week=1900-01-01 showed a week of 1899).
        start = max(start, first)
        if start != wanted:
            return RedirectResponse(_address(start, choices), status_code=303)
    lang = lang_for(request)
    report = report_view.build_report(username, wanted, lang, first)
    context = {
        "active_nav": "reports",
        "has_paths": bool(categories.list_categories(username)),
        # The chart ends on the week shown above, so both always talk about the same week.
        "trend": trend_view.build_trend(username, trend, report["week_start"], lang),
        "link": link_view.build_link(username, x, y, lang),
        **report,
    }
    # The week arrows keep what is picked below, so moving between weeks resets nothing.
    context["keep"] = _picked(context["trend"], context["link"])
    return templates.TemplateResponse(request, "reports.html", context)


def _picked(trend: dict | None, link: dict | None) -> dict[str, str]:
    """The fields picked in the trend and link sections, for the week arrows."""
    picked = {"trend": trend["chosen"]} if trend else {}
    if link:
        picked |= {"x": link["x"], "y": link["y"]}
    return picked


def _address(week: date | None, choices: dict[str, str]) -> str:
    """/reports with the week and the picked fields, keeping only what is set."""
    query = {"week": week.isoformat() if week else ""} | choices
    kept = {key: value for key, value in query.items() if value}
    return f"/reports?{urlencode(kept)}" if kept else "/reports"


def _parse_week(raw: str) -> date | None:
    """The date in "YYYY-MM-DD", or None if it isn't one."""
    try:
        return date.fromisoformat(raw.strip())
    except ValueError:
        return None
