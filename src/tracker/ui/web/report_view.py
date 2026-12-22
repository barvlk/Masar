"""The weekly summary on the Reports page (step R1), as ready-to-show text and numbers.

analysis/reports.build_weekly_report already computes the numbers (Phase 2): each
path's totals, the change from the week before, the days logged, the streaks. This
module only turns that DATA into what the page shows, in the user's language:
"6 ساعات", "↑ 20%", "5 من 7 أيام". Every decision is made here, so it is tested
without HTML (like week_view.py for "your week").

Which week: the address may ask for one (?week=2026-12-06). Without it, the LAST
COMPLETE week is shown: two days of this week against a full week would always look
like a big drop on a Monday. This week can still be opened (marked "so far").
No week before the account's first one (first_week): there is nothing to see there.
"""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from tracker.analysis import reports
from tracker.analysis.reports import CategorySummary, FieldSummary, TimeShare, WeeklyReport
from tracker.auth import accounts
from tracker.core import categories, entries, goals
from tracker.core.entries import Entry
from tracker.core.templates import Category, Field
from tracker.ui.web import labels
from tracker.ui.web.formatting import count_phrase, format_number, format_total

ONE_WEEK = timedelta(days=7)
# A change smaller than this (in %) is shown as "about the same": +0.4% is noise.
SAME_BELOW = 1.0
# Time is added up in minutes (reports.is_time); this lets format_total word it.
MINUTES_FIELD = Field("duration", "number", "minutes")


def first_week(username: str) -> date:
    """The oldest week the Reports page offers: the one the account was made in.

    In the user's own time zone (an account made late on Saturday night in Riyadh is
    still that week there, though it may be Sunday already somewhere else).
    If an entry is older (brought over from the Phase 1-2 files, which came before the
    database), that entry's week instead: those entries must stay reachable.
    """
    created = datetime.fromisoformat(accounts.account_summary(username)["created_at"])
    first_day = created.astimezone(ZoneInfo(entries.get_timezone(username))).date()
    oldest = min((entry.date for entry in entries.list_entries(username)), default=first_day)
    return goals.week_start(min(first_day, oldest))


def build_report(username: str, wanted: date | None, lang: str, first: date | None = None) -> dict:
    """Everything templates/reports.html needs for the week that contains `wanted`.

    `wanted` is None for the default week (the last complete one). A week after this
    one, or before first_week, can't be asked for: the route sends those elsewhere
    (see routes/reports.py). `first`: first_week(username), if the caller has it already.
    """
    first = first or first_week(username)
    report = reports.build_weekly_report(username, wanted)
    if report.week_start < first:
        # The default week (last week) can be older than a brand-new account: open on
        # the account's first week instead of a week it never had.
        report = reports.build_weekly_report(username, first)
    this_week = goals.week_start(report.today)
    if wanted is None and not _any_logged(report):
        # A new user has nothing last week: open on this week rather than an empty page.
        current = reports.build_weekly_report(username, this_week)
        if _any_logged(current):
            report = current
    all_entries = entries.list_entries(username)
    paths = {path.name: path for path in categories.list_categories(username)}
    return {
        "week_title": week_title(report.week_start, report.week_end, lang),
        "week_start": report.week_start,
        "so_far": report.week_start == this_week,  # this week isn't over yet
        # None on the first week: the arrow is shown switched off (nothing older to see).
        "previous_href": _href(report.week_start - ONE_WEEK) if report.week_start > first else None,
        # No "next" after this week: the future has nothing to show.
        "next_href": _href(report.week_start + ONE_WEEK) if report.week_start < this_week else None,
        "cards": [
            _card(summary, paths[summary.name], all_entries, report, lang)
            for summary in report.categories
        ],
        "split": time_split_view(
            reports.time_split(username, report.week_start, report.week_end), lang
        ),
    }


def time_split_view(shares: tuple[TimeShare, ...], lang: str) -> dict | None:
    """ "Where your time went": one row per path, biggest first, or None without time.

    Each bar's length is relative to the BIGGEST path (it fills the row), so the
    lengths compare well; the share of the week's total is written next to it.
    """
    if not shares:
        return None
    total = sum(share.minutes for share in shares)
    biggest = shares[0].minutes
    return {
        "total": format_total(total, MINUTES_FIELD, lang),
        "rows": [
            {
                "title": labels.category_name(share.category, lang),
                "icon": labels.CATEGORY_ICONS.get(share.category, labels.DEFAULT_CATEGORY_ICON),
                "time": format_total(share.minutes, MINUTES_FIELD, lang),
                "percent": f"{format_number(round(share.minutes / total * 100))}%",
                # Never under 2%: a tiny share still shows a sliver, not nothing.
                "width": max(2, round(share.minutes / biggest * 100)),
            }
            for share in shares
        ],
    }


def week_title(start: date, end: date, lang: str) -> str:
    """ "7 - 13 ديسمبر", or "28 نوفمبر - 4 ديسمبر" across two months (the year too
    when the week crosses into a new year)."""
    if start.year != end.year:
        return f"{_day_month(start, lang)} {start.year} - {_day_month(end, lang)} {end.year}"
    if start.month != end.month:
        return f"{_day_month(start, lang)} - {_day_month(end, lang)}"
    return f"{start.day} - {_day_month(end, lang)}"


def streak_line(current: int, longest: int, lang: str) -> str | None:
    """ "السلسلة الآن: 3 أيام · الأطول: 7 أيام", or None if the path was never logged.

    Both count up to TODAY (not the week's end): a streak is about now.
    """
    if longest == 0:
        return None
    return labels.t(
        "reports.streak",
        lang,
        current=count_phrase(current, "day", lang) or format_number(current),
        longest=count_phrase(longest, "day", lang) or format_number(longest),
    )


def change_badge(change_pct: float | None, lang: str) -> dict:
    """The change from last week as {"text", "direction"} ("up", "down", "same", "none").

    None (no data last week, or last week was 0) says so in words instead of a number.
    The arrow tells the direction; the CSS only colors it gently (more isn't always
    better: more screen time is not a win), so no red/green "judgment" colors.
    """
    if change_pct is None:
        return {"text": labels.t("reports.no_compare", lang), "direction": "none"}
    if abs(change_pct) < SAME_BELOW:
        return {"text": labels.t("reports.same", lang), "direction": "same"}
    arrow, direction = ("↑", "up") if change_pct > 0 else ("↓", "down")
    return {"text": f"{arrow} {format_number(round(abs(change_pct)))}%", "direction": direction}


def field_value(summary: FieldSummary, field: Field, lang: str) -> str | None:
    """A field's main number this week, worded by its type, or None if no data.

    number: the total in the friendliest unit ("6 ساعات"); scale: the average out of 5
    ("3.8 من 5"); yes/no: the share of "yes" days ("71% من الأيام").
    """
    if summary.value is None:
        return None
    if summary.type == "number":
        return format_total(summary.value, field, lang)
    if summary.type == "scale":
        return labels.t("reports.out_of_5", lang, value=format_number(round(summary.value, 1)))
    return labels.t("reports.yes_share", lang, percent=format_number(round(summary.value * 100)))


# ---------------- one path ----------------


def _card(
    summary: CategorySummary,
    path: Category,
    all_entries: list[Entry],
    report: WeeklyReport,
    lang: str,
) -> dict:
    """One path's card: its name, days logged, each field's number and change, its goal."""
    fields = {field.name: field for field in path.fields}
    # Nothing at all the week before: say it once for the card, not on every row.
    no_compare = all(item.previous is None for item in summary.fields)
    rows = [
        _row(item, fields[item.name], lang, compare=not no_compare)
        for item in summary.fields
        # A field with nothing this week AND last week has nothing to say.
        if item.value is not None or item.previous is not None
    ]
    return {
        "title": labels.category_name(path.name, lang),
        "icon": labels.CATEGORY_ICONS.get(path.name, labels.DEFAULT_CATEGORY_ICON),
        "days": labels.t("reports.days", lang, days=format_number(summary.days_logged), total="7"),
        "empty": summary.days_logged == 0,
        "no_compare": labels.t("reports.no_compare", lang)
        if no_compare and summary.days_logged
        else None,
        "rows": rows,
        # A goal line on an empty week only repeats "nothing logged".
        "goal": None if summary.days_logged == 0 else _goal_line(path, all_entries, report, lang),
        "streak": streak_line(summary.current_streak, summary.longest_streak, lang),
    }


def _row(summary: FieldSummary, field: Field, lang: str, compare: bool = True) -> dict:
    """One field's line: its name, this week's number (or "nothing"), and the change.

    compare=False leaves the change out (the card already says there's nothing to
    compare with). "a day" is left out when it equals the total (one day logged).
    """
    value = field_value(summary, field, lang)
    per_day = None
    if (
        summary.per_day is not None
        and field.type == "number"
        and round(summary.per_day, 1) != round(summary.value or 0, 1)
    ):
        per_day = labels.t(
            "reports.per_day", lang, value=format_total(round(summary.per_day, 1), field, lang)
        )
    return {
        "label": labels.field_title(field, lang),
        "value": value or labels.t("reports.nothing", lang),
        "per_day": per_day,
        # No arrow when this week is empty: "↓ 100%" would only repeat "nothing".
        "change": change_badge(summary.change_pct, lang) if value is not None and compare else None,
    }


def _goal_line(
    path: Category, all_entries: list[Entry], report: WeeklyReport, lang: str
) -> str | None:
    """How the goal went this week, or None if the path has no goal.

    Daily goal: on how many days it was reached, out of the days that have passed.
    Weekly goal: the week's total against it (up to today in an unfinished week).
    """
    if path.goal is None:
        return None
    last = min(report.week_end, report.today)
    if last < report.week_start:  # can't happen from the page, but never divide by 0
        return None
    if path.goal_period == "week":
        progress = goals.goal_progress(path, all_entries, last)
        key = "reports.week_goal_reached" if progress.reached else "reports.week_goal"
        field = goals.goal_field(path)
        return labels.t(
            key,
            lang,
            done=format_total(progress.done, field, lang),
            goal=format_total(progress.goal, field, lang),
        )
    passed = (last - report.week_start).days + 1
    reached = sum(
        goals.goal_progress(path, all_entries, report.week_start + timedelta(days=n)).reached
        for n in range(passed)
    )
    if reached == 0:
        return labels.t("reports.day_goal_none", lang)
    return labels.t(
        "reports.day_goal",
        lang,
        days=count_phrase(reached, "day", lang) or format_number(reached),
        total=format_number(passed),
    )


# ---------------- small helpers ----------------


def _any_logged(report: WeeklyReport) -> bool:
    """True if any path has at least one entry in the report's week."""
    return any(summary.days_logged for summary in report.categories)


def _day_month(day: date, lang: str) -> str:
    """ "13 ديسمبر" / "13 Dec"."""
    return f"{day.day} {labels.month_name(day.month, lang)}"


def _href(start: date) -> str:
    """The Reports address for the week starting on `start`."""
    return f"/reports?week={start.isoformat()}"
