"""Charts: a field over time, and how time is split between categories.

Functions return a matplotlib Figure (or None when there is nothing to draw).
They never open a window and never save a file:
- the CLI turns the figure into PNG bytes (to_png) and saves them through
  storage/file_storage.py, the only module that writes files;
- the web app (Phase 3) can show the same Figure directly.

We use the object style (Figure()) instead of pyplot (plt.plot...): pyplot keeps
a hidden "current figure" for the whole program, which piles up in memory if not
closed, and may try to open a window. A Figure is a normal object that is freed
when we are done with it, and needs no screen.

User text (category names, units) is always drawn with parse_math=False:
matplotlib reads text between two "$" signs as a math formula, and a name like
"$x^$" would make drawing crash.

Known limit: matplotlib can't join Arabic letters or write right-to-left, so an
Arabic category name shows broken. See IDEAS.md (Phase 3).
"""

import io
from datetime import date, datetime, time, timedelta

import matplotlib.dates as mdates
import pandas as pd
from matplotlib.axes import Axes
from matplotlib.figure import Figure

from tracker import config
from tracker.algorithms import stats
from tracker.core import categories, entries
from tracker.core.templates import Category, Field

# The type every chart function returns. The UI uses this name, so it never
# imports matplotlib itself (only analysis/ knows how charts are drawn).
Chart = Figure

DEFAULT_DAYS = 30
# A field with this unit counts as "time spent" (every activity template has
# "duration" in minutes). Sleep is in hours on purpose: it isn't an activity.
TIME_UNIT = "minutes"
CHARTABLE_TYPES = ("number", "scale")

FIELD_NOT_FOUND_ERROR = "{category} has no field named {field}."
FIELD_TYPE_ERROR = "Only number and scale fields can be drawn over time."
DAYS_ERROR = "The period must be at least 1 day."

# Colors live here, in one place: one series hue, text inks, a quiet grid.
SERIES_COLOR = "#257de0"
TEXT_COLOR = "#191919"
SECONDARY_TEXT_COLOR = "#666666"
GRID_COLOR = "#e5e5e5"
SURFACE_COLOR = "#ffffff"

LINE_SIZE = (8, 4)  # inches; at 100 dpi this is an 800x400 image
BAR_HEIGHT_PER_ROW = 0.5  # inches per category, so many categories never squeeze


class ChartError(Exception):
    """Raised when a chart can't be drawn as asked. The message is safe to show the user."""


# ---------------- a field over time ----------------


def field_chart(
    username: str,
    category_name: str,
    field_name: str,
    days: int = DEFAULT_DAYS,
    now: datetime | None = None,
) -> Figure | None:
    """Draw one number or scale field, day by day, over the last `days` days.

    Days without a value break the line (they are not drawn as 0).
    Returns None if the field has no value in the period.
    """
    category = categories.get_category(username, category_name)
    field = _find_field(category, field_name)
    start, today = _period(username, days, now)

    records = [
        (entry.date, entry.category, field.name, entry.values[field.name])
        for entry in entries.list_entries(username, category.name)
        if start <= entry.date <= today and field.name in entry.values
    ]
    if not records:
        return None

    column = (category.name, field.name)
    # Same-day scale values are averaged (focus 4 and 5 -> 4.5); numbers are added up.
    average = [column] if field.type == "scale" else []
    table = stats.daily_table(stats.to_frame(records), average=average)
    # reindex: one row for EVERY day of the period; days with no value become NaN,
    # and matplotlib leaves a gap in the line at NaN.
    every_day = [start + timedelta(days=i) for i in range((today - start).days + 1)]
    series = table[column].reindex(every_day)

    figure = Figure(figsize=LINE_SIZE, layout="constrained")
    axes = figure.add_subplot()
    # A dot on every value, so a day with no neighbours still shows up.
    axes.plot(
        every_day, series.to_numpy(), color=SERIES_COLOR, linewidth=2, marker="o", markersize=6
    )
    _style_line_axes(axes, start, today)
    _set_y_range(axes, field, series)
    # parse_math=False: names and units are user text, never math formulas (see top).
    axes.set_title(f"{category.name}: {field.name}", loc="left", color=TEXT_COLOR, parse_math=False)
    axes.set_ylabel(field.unit or "", color=SECONDARY_TEXT_COLOR, parse_math=False)
    return figure


# ---------------- time split between categories ----------------


def time_split_chart(
    username: str, days: int = DEFAULT_DAYS, now: datetime | None = None
) -> Figure | None:
    """Draw the minutes spent per active category over the last `days` days.

    Ranked horizontal bars, largest on top: lengths on one baseline are easier
    to compare than the angles of a pie. Returns None if no time was logged.
    """
    start, today = _period(username, days, now)
    minutes = _minutes_per_category(username, start, today)
    if not minutes:
        return None

    # Largest first. Names are the y labels, minutes the bar lengths.
    ranked = sorted(minutes.items(), key=lambda item: item[1], reverse=True)
    names = [name for name, _ in ranked]
    values = [value for _, value in ranked]

    height = max(2.0, 1.0 + BAR_HEIGHT_PER_ROW * len(ranked))
    figure = Figure(figsize=(LINE_SIZE[0], height), layout="constrained")
    axes = figure.add_subplot()
    positions = range(len(ranked))
    bars = axes.barh(positions, values, height=0.6, color=SERIES_COLOR)
    axes.set_yticks(positions, names, parse_math=False)  # names are user text
    axes.invert_yaxis()  # barh draws the first bar at the bottom; we want it on top

    # The time is written at the end of each bar, so no x axis is needed.
    axes.bar_label(
        bars,
        labels=[format_minutes(value) for value in values],
        padding=4,
        color=TEXT_COLOR,
    )
    axes.margins(x=0.15, y=0.08)  # room for the longest label, and above/below the bars
    _style_bar_axes(axes)
    axes.set_title(f"Time per category, last {days} days", loc="left", color=TEXT_COLOR)
    return figure


def format_minutes(minutes: float) -> str:
    """Write minutes the way people read them: 450 -> "7h 30m", 45 -> "45m", 120 -> "2h"."""
    hours, rest = divmod(round(minutes), 60)
    if hours and rest:
        return f"{hours}h {rest}m"
    return f"{hours}h" if hours else f"{rest}m"


# ---------------- export ----------------


def to_png(figure: Figure) -> bytes:
    """Return the figure as PNG image bytes, made in memory (no file is written here)."""
    buffer = io.BytesIO()
    figure.savefig(buffer, format="png", dpi=100, facecolor=SURFACE_COLOR)
    return buffer.getvalue()


# ---------------- helpers: data ----------------


def _find_field(category: Category, field_name: str) -> Field:
    """Return the category's field with this name, if it can be drawn over time."""
    wanted = field_name.strip().casefold()
    for field in category.fields:
        if field.name.casefold() == wanted:
            if field.type not in CHARTABLE_TYPES:
                raise ChartError(FIELD_TYPE_ERROR)
            return field
    raise ChartError(FIELD_NOT_FOUND_ERROR.format(category=category.name, field=field_name))


def _period(username: str, days: int, now: datetime | None) -> tuple[date, date]:
    """Return (first day, today) of the last `days` days, in the user's time zone."""
    if days < 1:
        raise ChartError(DAYS_ERROR)
    today = entries.today(username, now)
    return today - timedelta(days=days - 1), today


def _minutes_per_category(username: str, start: date, today: date) -> dict[str, float]:
    """Add up every "minutes" field per active category, between start and today.

    Categories with no time logged are left out: an empty bar tells nothing.
    """
    totals: dict[str, float] = {}
    for category in categories.list_categories(username):
        time_fields = [f.name for f in category.fields if _is_time(f)]
        minutes = sum(
            float(entry.values[name])
            for entry in entries.list_entries(username, category.name)
            if start <= entry.date <= today
            for name in time_fields
            if name in entry.values
        )
        if minutes > 0:
            totals[category.name] = minutes
    return totals


def _is_time(field: Field) -> bool:
    """True for a number field measured in minutes."""
    return field.type == "number" and field.unit == TIME_UNIT


# ---------------- helpers: looks ----------------


def _style_line_axes(axes: Axes, start: date, today: date) -> None:
    """Quiet axes for a line chart: light horizontal grid, no box, short dates."""
    _quiet_frame(axes)
    axes.grid(axis="y", color=GRID_COLOR, linewidth=1)
    axes.set_axisbelow(True)  # grid behind the line, not over it
    # Half a day of space on each side, so the first and last dots aren't cut.
    # datetime, not date: a date has no hours, so date - 12 hours changes nothing.
    half_day = timedelta(hours=12)
    axes.set_xlim(
        datetime.combine(start, time()) - half_day,
        datetime.combine(today, time()) + half_day,
    )
    axes.xaxis.set_major_locator(mdates.AutoDateLocator(maxticks=8))
    axes.xaxis.set_major_formatter(mdates.DateFormatter("%b %d"))


def _set_y_range(axes: Axes, field: Field, series: pd.Series) -> None:
    """Scale: always 1 to 5. Number: start at 0, so small changes don't look huge."""
    if field.type == "scale":
        axes.set_ylim(config.SCALE_MIN - 0.3, config.SCALE_MAX + 0.3)
        axes.set_yticks(range(config.SCALE_MIN, config.SCALE_MAX + 1))
    else:
        # 5% headroom over the highest value; at least 1 so an all-zero line is visible.
        top = max(float(series.max()) * 1.05, 1.0)
        axes.set_ylim(0, top)


def _style_bar_axes(axes: Axes) -> None:
    """Quiet axes for the bar chart: no box and no x axis (each bar has its label)."""
    _quiet_frame(axes)
    axes.spines["left"].set_visible(False)
    axes.spines["bottom"].set_visible(False)
    axes.tick_params(axis="x", bottom=False, labelbottom=False)
    axes.tick_params(axis="y", left=False, labelcolor=TEXT_COLOR)


def _quiet_frame(axes: Axes) -> None:
    """Remove the top and right lines and soften the rest: the data is the point."""
    axes.spines["top"].set_visible(False)
    axes.spines["right"].set_visible(False)
    for side in ("left", "bottom"):
        axes.spines[side].set_color(GRID_COLOR)
    axes.tick_params(colors=SECONDARY_TEXT_COLOR)
