"""The "link between two fields" section on the Reports page (step R4).

Do two fields go up and down together, like sleep hours and study focus? The math
is Phase 2's (algorithms/correlation.py, through analysis/reports.field_correlation).
This module only:
- lists the fields that can be compared, and picks two by default;
- says the result in plain words ("when sleep goes up, focus tends to go up too"),
  never "because of": a correlation is not a cause;
- places one dot per day for a small scatter chart (inline SVG, like the trend).

All history is used, not one week: the more shared days, the more r can be trusted,
and under CORRELATION_MIN_DAYS shared days there is no result at all, only how many
days are still needed.
"""

from dataclasses import dataclass

from tracker import config
from tracker.algorithms.correlation import strength
from tracker.analysis import reports
from tracker.analysis.reports import DayPair
from tracker.core import categories
from tracker.core.templates import Category, Field
from tracker.ui.web import labels
from tracker.ui.web.formatting import format_number, format_total, isolate

COMPARABLE = ("number", "scale", "yes/no")
SEPARATOR = "/"  # in ?x=Sleep/hours; field keys never hold "/", path names may

# The scatter's drawing area, in SVG units (the SVG scales to the page width).
WIDTH = 640
HEIGHT = 260
LEFT = 44  # room for the y numbers
RIGHT = 12
TOP = 12
BOTTOM = 30  # room for the x numbers
DOT_RADIUS = 4.5


@dataclass(frozen=True)
class Choice:
    """One field that can be compared: its address value, its title, and the field."""

    value: str
    title: str
    path: Category
    field: Field


def build_link(username: str, x: str, y: str, lang: str) -> dict | None:
    """The section's context: both pickers, the result in words, and the scatter.

    None when there aren't two fields to compare. An unknown choice (an old link, a
    typo) falls back to the default, like the trend's field does.
    """
    choices = _choices(username, lang)
    if len(choices) < 2:
        return None
    first = _find(choices, x) or _default_first(choices)
    second = _find(choices, y) or _default_second(choices, first)
    context = {
        "options": [{"value": choice.value, "title": choice.title} for choice in choices],
        "x": first.value,
        "y": second.value,
        "x_title": first.title,
        "y_title": second.title,
        "min_days": config.CORRELATION_MIN_DAYS,
    }
    if first == second:
        return context | {"state": "same", "headline": labels.t("link.same", lang)}

    columns = (first.path.name, first.field.name), (second.path.name, second.field.name)
    result = reports.field_correlation(username, *columns)
    context["days"] = result.days
    if not result.enough_days:
        return context | {
            "state": "few",
            "headline": labels.t(
                "link.few",
                lang,
                need=format_number(config.CORRELATION_MIN_DAYS),
                have=format_number(result.days),
            ),
            # How far along: a bar toward the days needed, like a goal.
            "progress": round(result.days / config.CORRELATION_MIN_DAYS * 100),
        }
    pairs = reports.field_pairs(username, *columns)
    chart = scatter(pairs, first.field, second.field, first.title, second.title, lang)
    if result.r is None:  # a field that never changes: nothing to compare
        return context | {"state": "flat", "headline": labels.t("link.flat", lang), **chart}
    return context | {
        "state": "result",
        "headline": headline(result.r, first.title, second.title, lang),
        "detail": labels.t(
            "link.detail", lang, r=f"{result.r:+.2f}", days=format_number(result.days)
        ),
        # A small r on few days can be luck: say so instead of hiding it.
        "maybe_luck": result.strength != "none" and not result.is_clear,
        **chart,
    }


def headline(r: float, first: str, second: str, lang: str) -> str:
    """The result in one sentence, from the size and the sign of r.

    "Strong / moderate / weak" come from correlation.strength; the sign says whether
    the second field goes up or down when the first one goes up.
    """
    size = strength(r)
    if size == "none":
        return labels.t("link.none", lang, x=first, y=second)
    key = "link.together" if r > 0 else "link.opposite"
    return labels.t(key, lang, size=labels.t(f"link.{size}", lang), x=first, y=second)


def scatter(
    pairs: tuple[DayPair, ...],
    x_field: Field,
    y_field: Field,
    x_title: str,
    y_title: str,
    lang: str,
) -> dict:
    """One dot per day: where it goes, and a tooltip with the day and both values.

    The x axis runs left to right in both languages, like a number line; the text
    is placed with text-anchor="middle", which doesn't depend on the direction.
    """
    x_ends = _range([pair.first for pair in pairs], x_field)
    y_ends = _range([pair.second for pair in pairs], y_field)
    x_low, x_high = _padded(x_ends)
    y_low, y_high = _padded(y_ends)

    def x_of(value: float) -> float:
        return LEFT + (value - x_low) / (x_high - x_low) * (WIDTH - LEFT - RIGHT)

    def y_of(value: float) -> float:
        return HEIGHT - BOTTOM - (value - y_low) / (y_high - y_low) * (HEIGHT - TOP - BOTTOM)

    return {
        "width": WIDTH,
        "height": HEIGHT,
        "plot": {"left": LEFT, "right": WIDTH - RIGHT, "top": TOP, "bottom": HEIGHT - BOTTOM},
        "radius": DOT_RADIUS,
        "dots": [
            {
                "x": round(x_of(pair.first), 1),
                "y": round(y_of(pair.second), 1),
                "tooltip": labels.t(
                    "link.dot",
                    lang,
                    day=f"{pair.day.day} {labels.month_name(pair.day.month, lang)}",
                    x=x_title,
                    x_value=_value(pair.first, x_field, lang),
                    y=y_title,
                    y_value=_value(pair.second, y_field, lang),
                ),
            }
            for pair in pairs
        ],
        "x_ticks": [
            {"at": round(x_of(value), 1), "label": _tick(value, x_field, lang)}
            for value in _ticks(*x_ends)
        ],
        "y_ticks": [
            {"at": round(y_of(value), 1), "label": _tick(value, y_field, lang)}
            for value in _ticks(*y_ends)
        ],
    }


# ---------------- choices ----------------


def _choices(username: str, lang: str) -> list[Choice]:
    """Every number, scale and yes/no field of the user's active paths, in order."""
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
        if field.type in COMPARABLE
    ]


def _find(choices: list[Choice], value: str) -> Choice | None:
    """The choice with this address value, or None."""
    return next((choice for choice in choices if choice.value == value), None)


def _default_first(choices: list[Choice]) -> Choice:
    """Sleep hours if the user tracks sleep (the classic question), else the first field."""
    return _find(choices, f"Sleep{SEPARATOR}hours") or choices[0]


def _default_second(choices: list[Choice], first: Choice) -> Choice:
    """The first field of ANOTHER path: comparing two paths is the interesting question."""
    other = next((choice for choice in choices if choice.path.name != first.path.name), None)
    return other or next(choice for choice in choices if choice != first)


# ---------------- the axes ----------------


def _range(values: list[float], field: Field) -> tuple[float, float]:
    """The values an axis must show (its ticks go here): fixed for a scale (1-5) and
    yes/no (0-1), else the data's smallest and biggest value."""
    if field.type == "scale":
        return 1, 5
    if field.type == "yes/no":
        return 0, 1
    low, high = min(values, default=0), max(values, default=1)
    if low == high:  # one value only: give it some room on both sides
        low, high = low - 1, high + 1
    return low, high


def _padded(ends: tuple[float, float]) -> tuple[float, float]:
    """The axis a little wider than its ticks, so the edge dots never sit on the frame."""
    low, high = ends
    margin = (high - low) * 0.08
    return low - margin, high + margin


def _ticks(low: float, high: float) -> list[float]:
    """Three ticks: both ends and the middle (enough to read a scatter's spread)."""
    return [low, (low + high) / 2, high]


def _tick(value: float, field: Field, lang: str) -> str:
    """A tick's text: yes/no ends say no/yes, anything else is the number."""
    if field.type == "yes/no":
        if value == 0:
            return labels.t("no", lang)
        if value == 1:
            return labels.t("yes", lang)
        return ""
    return format_number(round(value, 1))


def _value(value: float, field: Field, lang: str) -> str:
    """A day's value in words for the tooltip."""
    if field.type == "yes/no":
        return labels.t("yes" if value >= 0.5 else "no", lang)
    if field.type == "scale":
        return labels.t("reports.out_of_5", lang, value=format_number(round(value, 1)))
    return format_total(value, field, lang)
