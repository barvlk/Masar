"""The "your week" drawing: which days of this week were logged, as ready-to-draw numbers.

The template (partials/week_path.html) only places dots and lines; every decision is
made here, so it can be tested without HTML:
- the week starts on config.WEEK_START (Sunday), in the user's own time zone,
- a day is "done" if anything was logged that day, "missed" if it passed without,
  "future" if it hasn't come yet,
- the line between two days lights up only if both were logged,
- the first day sits where the reader starts: right in Arabic, left in English.
"""

from collections.abc import Iterable
from datetime import date, timedelta
from itertools import pairwise

from tracker.core.goals import week_start  # one definition of "this week", in core
from tracker.ui.web import labels
from tracker.ui.web.formatting import count_phrase

DAYS_IN_WEEK = 7
DAY_WIDTH = 100  # the SVG is 700 wide: one 100-wide column per day
CHART_WIDTH = DAY_WIDTH * DAYS_IN_WEEK

# Short day names, indexed by date.weekday() (Monday = 0 ... Sunday = 6).
WEEKDAY_NAMES = {
    "ar": ("اثنين", "ثلاثاء", "أربعاء", "خميس", "جمعة", "سبت", "أحد"),
    "en": ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"),
}


def build_week(logged: Iterable[date], today: date, lang: str) -> dict[str, object]:
    """Everything partials/week_path.html needs, for the week that contains `today`."""
    logged_days = set(logged)
    first = week_start(today)
    days = []
    for index in range(DAYS_IN_WEEK):
        day = first + timedelta(days=index)
        if day > today:
            state = "future"
        elif day in logged_days:
            state = "done"
        else:
            state = "missed"
        days.append(
            {
                "name": WEEKDAY_NAMES[lang][day.weekday()],
                "state": state,
                "is_today": day == today,
                "x": _day_x(index, lang),
            }
        )
    # A line segment joins day i to day i+1. It is "done" only when both days were logged.
    segments = [
        {"x1": left["x"], "x2": right["x"], "done": left["state"] == right["state"] == "done"}
        for left, right in pairwise(days)  # (Sun, Mon), (Mon, Tue), ...
    ]
    logged_count = sum(day["state"] == "done" for day in days)
    return {
        "week_days": days,
        "week_segments": segments,
        "week_logged_days": logged_count,
        # For screen readers: "سجّلت يومين من 7 هذا الأسبوع". count_phrase follows the
        # Arabic rules (1 يوم واحد, 2 يومين, 3-10 أيام, 11+ يوم): "2 أيام" was wrong.
        "week_aria": labels.t(
            "week.aria",
            lang,
            days=count_phrase(logged_count, "day", lang),
            total=DAYS_IN_WEEK,
        ),
        "chart_width": CHART_WIDTH,
    }


def _day_x(index: int, lang: str) -> float:
    """Where day `index` is centered: counted from the right in RTL, from the left in LTR."""
    from_start = (index + 0.5) * DAY_WIDTH
    return CHART_WIDTH - from_start if labels.DIRECTIONS[lang] == "rtl" else from_start
