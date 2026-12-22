"""The trend chart on the Reports page (step R2): one field, week by week, as an SVG.

Why SVG built here and not analysis/charts.py (matplotlib)? matplotlib can't join
Arabic letters or write right-to-left, and a PNG can't follow the theme. An SVG
inside the page uses the theme's CSS variables (night/day, the chosen accent), is
sharp at any size, and needs no JavaScript.

This module does the arithmetic (where each column goes, how tall it is, which
ticks the axis gets) and returns plain numbers and words. templates/partials/
trend_chart.html only draws them. analysis/reports.field_trend gives the data.

The chart: one column per week (a total for number fields, the average for a
scale), the week shown above highlighted and labeled, the weekly goal as a dashed
line, a tooltip (<title>) on every week, and a table of the same numbers for screen
readers. Time runs right-to-left in Arabic, like "your week" on Today.
"""

import math
from dataclasses import dataclass
from datetime import date

from tracker.analysis import reports
from tracker.analysis.reports import WeekPoint
from tracker.core import categories, entries, goals
from tracker.core.templates import Category, Field
from tracker.ui.web import labels
from tracker.ui.web.formatting import format_number, format_total, isolate

WEEKS = 12
CHARTABLE = ("number", "scale")
SEPARATOR = "/"  # in ?trend=Study/duration; field keys never hold "/", path names may

# The drawing area, in SVG units (the SVG scales to the page width).
WIDTH = 640
HEIGHT = 220
TOP = 24  # room for the value on the highlighted column
BOTTOM = 26  # room for the week labels
GUTTER = 34  # room for the tick labels, on the reading-start side
BAR_MAX = 24  # columns are thin, never filling their slot
CORNER = 4  # the rounded top of a column
MIN_LABEL_SPACE = 44  # narrower slots label every other week


@dataclass(frozen=True)
class Choice:
    """One field the user can chart: its address value and its "path: field" title."""

    value: str
    title: str
    path: Category
    field: Field


def build_trend(username: str, chosen: str, shown_week: date, lang: str) -> dict | None:
    """The chart's context: the picker's options, the chosen one, and the drawing.

    None when the user has no number or scale field at all. An unknown `chosen`
    (an old link, a typo) falls back to the default, like the week does.
    """
    choices = _choices(username, lang)
    if not choices:
        return None
    picked = next((choice for choice in choices if choice.value == chosen), None)
    picked = picked or _default(username, choices)
    points = reports.field_trend(username, picked.path, picked.field, shown_week, WEEKS)
    return {
        "options": [{"value": choice.value, "title": choice.title} for choice in choices],
        "chosen": picked.value,
        "title": picked.title,
        **draw(points, picked.field, _weekly_goal(picked), shown_week, lang),
    }


def draw(
    points: tuple[WeekPoint, ...], field: Field, goal: float | None, shown_week: date, lang: str
) -> dict:
    """Every position and word the template needs, from the weekly points."""
    rtl = lang != "en"
    divisor, unit = _axis_unit(field, points, goal, lang)
    top_value = _axis_top(field, points, goal, divisor)
    plot_left, plot_right = (8, WIDTH - GUTTER) if rtl else (GUTTER, WIDTH - 8)
    base = HEIGHT - BOTTOM
    band = (plot_right - plot_left) / len(points)
    every = 1 if band >= MIN_LABEL_SPACE else 2

    def y_of(value: float) -> float:
        return base - (value / divisor) / top_value * (base - TOP)

    def center(index: int) -> float:
        # Oldest week at the reading start: the right in Arabic, the left in English.
        offset = band * (index + 0.5)
        return plot_right - offset if rtl else plot_left + offset

    width = min(BAR_MAX, band * 0.6)
    columns = []
    for index, point in enumerate(points):
        current = point.week == goals.week_start(shown_week)
        x = center(index)
        # Every other label from the newest week back, so the newest is always named.
        labeled = (len(points) - 1 - index) % every == 0
        column = {
            "x": round(x, 1),
            "hit_x": round(x - band / 2, 1),
            "hit_w": round(band, 1),
            "current": current,
            "week_label": f"{point.week.day}/{point.week.month}" if labeled else "",
            "tooltip": f"{_week_name(point.week, lang)}: {_value_text(point.value, field, lang)}",
            "path": "",
            "value_label": "",
            "value_y": 0.0,
        }
        if point.value is not None and point.value > 0:
            top = y_of(point.value)
            column["path"] = _column_path(x - width / 2, top, width, base)
            if current:
                column["value_label"] = _value_text(point.value, field, lang)
                column["value_y"] = round(top - 6, 1)
        columns.append(column)

    tick_x = WIDTH - GUTTER + 6 if rtl else GUTTER - 6
    step = top_value / 3 if field.type != "scale" else 1
    ticks = [step * n for n in range(int(round(top_value / step)) + 1)]
    return {
        "width": WIDTH,
        "height": HEIGHT,
        "base": base,
        "plot_left": plot_left,
        "plot_right": plot_right,
        "unit": unit,
        "columns": columns,
        "ticks": [
            {"y": round(y_of(tick * divisor), 1), "label": format_number(round(tick, 2))}
            for tick in ticks
        ],
        "tick_x": tick_x,
        # SVG text follows the page's direction: in RTL, "end" is the LEFT edge of the
        # text. So "end" makes the tick numbers grow away from the plot in both languages.
        "tick_anchor": "end",
        "goal": _goal_line(goal, field, y_of(goal or 0), (plot_left, plot_right), rtl, lang),
        "empty": all(point.value is None for point in points),
        "rows": [
            {"week": _week_name(point.week, lang), "value": _value_text(point.value, field, lang)}
            for point in reversed(points)  # the table reads newest first
        ],
    }


# ---------------- choices ----------------


def _choices(username: str, lang: str) -> list[Choice]:
    """Every number and scale field of the user's active paths, in the user's order."""
    return [
        Choice(
            value=f"{path.name}{SEPARATOR}{field.name}",
            # Both names may be the user's own words: each keeps its own direction.
            title=f"{isolate(labels.category_name(path.name, lang))}: "
            f"{isolate(labels.field_title(field, lang))}",
            path=path,
            field=field,
        )
        for path in categories.list_categories(username)
        for field in path.fields
        if field.type in CHARTABLE
    ]


def _default(username: str, choices: list[Choice]) -> Choice:
    """The path the user logged in last, on the field its goal counts (else the first)."""
    logged = entries.list_entries(username)
    if logged:
        latest = max(logged, key=lambda entry: entry.date).category
        for choice in choices:
            if choice.path.name == latest and choice.field == goals.goal_field(choice.path):
                return choice
        for choice in choices:
            if choice.path.name == latest:
                return choice
    return choices[0]


def _weekly_goal(choice: Choice) -> float | None:
    """The goal to draw: only a WEEKLY goal on this very field (a daily goal is per day,
    so it doesn't belong on a weekly total)."""
    path = choice.path
    if path.goal is None or path.goal_period != "week":
        return None
    return path.goal if goals.goal_field(path) == choice.field else None


# ---------------- the axis ----------------


def _axis_unit(
    field: Field, points: tuple[WeekPoint, ...], goal: float | None, lang: str
) -> tuple[float, str]:
    """What the axis counts in: minutes become hours once a week reaches an hour.

    Returns (divide values by this, the caption above the chart, "" for none).
    """
    if field.type == "scale":
        return 1, labels.t("trend.scale_caption", lang)
    biggest = max([point.value or 0 for point in points] + [goal or 0])
    unit = "hours" if field.unit == "minutes" and biggest >= 60 else field.unit
    name = labels.unit_label(unit, lang)
    return (60 if unit != field.unit else 1), (
        # isolate: a unit the user typed ("pages") keeps its own direction in the sentence.
        labels.t("trend.unit", lang, unit=isolate(name)) if name else ""
    )


def _axis_top(
    field: Field, points: tuple[WeekPoint, ...], goal: float | None, divisor: float
) -> float:
    """The axis's top value (in the axis unit): 5 for a scale, else a round number
    a little above the biggest week (or the goal), split into 3 clean steps."""
    if field.type == "scale":
        return 5
    biggest = max([point.value or 0 for point in points] + [goal or 0]) / divisor
    return nice_top(biggest)


def nice_top(biggest: float) -> float:
    """The smallest of 3 x (1, 2, 2.5 or 5 x a power of ten) that holds `biggest`.

    So the ticks are 0 / 2 / 4 / 6, or 0 / 50 / 100 / 150: numbers people read
    at a glance. Nothing logged yet still gets an axis (0 / 1 / 2 / 3).
    """
    if biggest <= 0:
        return 3
    power = 10 ** math.floor(math.log10(biggest / 3))
    for multiple in (1, 2, 2.5, 5, 10):
        if multiple * power * 3 >= biggest:
            return multiple * power * 3
    return 30 * power  # unreachable: 10 x power x 3 always holds it


# ---------------- small helpers ----------------


def _column_path(left: float, top: float, width: float, base: float) -> str:
    """An SVG path: a column with a rounded top and a square foot on the baseline."""
    radius = min(CORNER, width / 2, base - top)
    right = left + width
    return (
        f"M{left:.1f},{base:.1f} V{top + radius:.1f} "
        f"Q{left:.1f},{top:.1f} {left + radius:.1f},{top:.1f} "
        f"H{right - radius:.1f} Q{right:.1f},{top:.1f} {right:.1f},{top + radius:.1f} "
        f"V{base:.1f} Z"
    )


def _goal_line(
    goal: float | None,
    field: Field,
    goal_y: float,
    plot: tuple[float, float],
    rtl: bool,
    lang: str,
) -> dict | None:
    """The dashed weekly-goal line and its name + number, or None without a goal."""
    if goal is None:
        return None
    plot_left, plot_right = plot
    return {
        "y": round(goal_y, 1),
        "x1": plot_left,
        "x2": plot_right,
        # The words sit at the OLDEST end (the reading start), just above the line: the
        # newest end already has the shown week's number. "start" grows them into the
        # plot in both directions (SVG text follows the page direction).
        "label_x": plot_right - 2 if rtl else plot_left + 2,
        "anchor": "start",
        "label": labels.t("trend.goal", lang, goal=format_total(goal, field, lang)),
    }


def _value_text(value: float | None, field: Field, lang: str) -> str:
    """A week's number in words: "5 ساعات", "3.8 من 5", or "ما سجلت"."""
    if value is None:
        return labels.t("reports.nothing", lang)
    if field.type == "scale":
        return labels.t("reports.out_of_5", lang, value=format_number(round(value, 1)))
    return format_total(value, field, lang)


def _week_name(start: date, lang: str) -> str:
    """ "أسبوع 6 ديسمبر" / "Week of 6 Dec"."""
    return labels.t(
        "trend.week_of", lang, day=f"{start.day} {labels.month_name(start.month, lang)}"
    )
