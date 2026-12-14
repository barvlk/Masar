"""CLI screens for reports: the weekly report, two charts, and correlation.

The numbers come from analysis/ (reports.py, charts.py); this module only asks
questions and turns the results into English text, using texts.py.
"""

from datetime import datetime
from uuid import uuid4

from tracker import config
from tracker.algorithms.correlation import Correlation
from tracker.analysis import charts, reports
from tracker.analysis.reports import CategorySummary, FieldSummary, WeeklyReport
from tracker.core import categories, entries
from tracker.core.templates import Category, Field
from tracker.storage import file_storage
from tracker.ui import texts
from tracker.ui.console import Console
from tracker.ui.prompts import ask_folder, ask_past_date, choose

_MAX_CHART_DAYS = 365
_CORRELATION_TYPES = ("number", "scale", "yes/no")
# (category, field) as used by analysis/: e.g. (Study category, focus field).
_FieldChoice = tuple[Category, Field]


def reports_menu(console: Console, username: str) -> None:
    """Show the reports menu until the user goes back."""
    options = [texts.WEEKLY_REPORT, texts.FIELD_CHART, texts.TIME_CHART, texts.CORRELATION]
    actions = [weekly_report, field_chart, time_chart, correlation]
    while True:
        choice = choose(console, texts.REPORTS_TITLE, options)
        if choice is None:
            return
        actions[choice](console, username)


# ---------------- weekly report ----------------


def weekly_report(console: Console, username: str) -> None:
    """Ask which week (Enter = last full week) and print its report."""
    week = ask_past_date(console, texts.REPORT_WEEK, entries.today(username))
    for line in format_report(reports.build_weekly_report(username, week)):
        console.show(line)


def format_report(report: WeeklyReport) -> list[str]:
    """Turn a WeeklyReport into the lines shown on screen."""
    header = texts.REPORT_HEADER.format(start=report.week_start, end=report.week_end)
    if report.today <= report.week_end:
        header += texts.REPORT_SO_FAR  # the week isn't over: numbers will still grow
    lines = [header]
    if not report.categories:
        lines.append(texts.NO_REPORT_CATEGORIES)
    for summary in report.categories:
        lines.extend(_category_lines(summary))
    return lines


def _category_lines(summary: CategorySummary) -> list[str]:
    """The heading line of one category, then one line per field."""
    heading = texts.REPORT_CATEGORY.format(
        name=summary.name,
        days=summary.days_logged,
        streak=summary.current_streak,
        best=summary.longest_streak,
    )
    fields = [
        texts.REPORT_FIELD.format(name=field.name, value=_field_text(field))
        for field in summary.fields
    ]
    return [heading, *fields]


def _field_text(field: FieldSummary) -> str:
    """One field's value, then last week's value and the change, e.g.
    "420 minutes, 105 a day   (last week 180, +133%)".
    """
    text = texts.NO_DATA if field.value is None else _main_value(field)
    if field.previous is None:
        return text
    previous = _show_value(field, field.previous)
    change = _change_text(field)
    if change is None:
        return text + texts.LAST_WEEK.format(value=previous)
    return text + texts.LAST_WEEK_CHANGE.format(value=previous, change=change)


def _main_value(field: FieldSummary) -> str:
    """This week's value with its unit, plus the per-day value for numbers."""
    assert field.value is not None  # checked by the caller
    text = _show_value(field, field.value)
    if field.type == "number":
        if field.unit:
            text += f" {field.unit}"
        if field.per_day is not None:
            text += texts.PER_DAY.format(value=_number(field.per_day))
    return text


def _show_value(field: FieldSummary, value: float) -> str:
    """A value the way its type is read: "4.2 / 5", "75% yes", or a plain number."""
    if field.type == "scale":
        return texts.SCALE_VALUE.format(value=_number(value))
    if field.type == "yes/no":
        return texts.YES_SHARE.format(value=round(value * 100))
    return _number(value)


def _change_text(field: FieldSummary) -> str | None:
    """ "+133%" for numbers and scales; "+25 pts" for yes/no; None if it can't be compared.

    yes/no is a share already (50% -> 75%), so "+50%" would be confusing ("50% of what?").
    The difference in percentage points says it plainly.
    """
    if field.value is None or field.previous is None:
        return None
    if field.type == "yes/no":
        return texts.POINTS.format(value=round((field.value - field.previous) * 100))
    if field.change_pct is None:
        return None  # last week was 0: no meaningful %
    return f"{field.change_pct:+.0f}%"


def _number(value: float) -> str:
    """Short number text: 105.0 -> "105", 7.25 -> "7.2"."""
    rounded = round(value, 1)
    return str(int(rounded)) if rounded.is_integer() else str(rounded)


# ---------------- charts ----------------


def field_chart(console: Console, username: str) -> None:
    """Pick a number or 1-5 field and a number of days, then save its chart."""
    choices = _field_choices(username, charts.CHARTABLE_TYPES)
    if not choices:
        console.show(texts.NO_CHARTABLE_FIELDS)
        return
    picked = _choose_field(console, texts.WHICH_FIELD, choices)
    if picked is None:
        return
    category, field = picked
    days = _ask_days(console)
    figure = charts.field_chart(username, category.name, field.name, days)
    _save_chart(console, figure)


def time_chart(console: Console, username: str) -> None:
    """Ask for a number of days, then save the time-per-category chart."""
    days = _ask_days(console)
    _save_chart(console, charts.time_split_chart(username, days))


def _ask_days(console: Console) -> int:
    """Ask how many days back to draw. Enter means the default (30). Re-asks until valid."""
    while True:
        raw = console.ask(texts.CHART_DAYS.format(default=charts.DEFAULT_DAYS)).strip()
        if not raw:
            return charts.DEFAULT_DAYS
        if raw.isdecimal() and 1 <= int(raw) <= _MAX_CHART_DAYS:
            return int(raw)
        console.show(texts.BAD_DAYS.format(most=_MAX_CHART_DAYS))


def _save_chart(console: Console, figure: charts.Chart | None) -> None:
    """Save the chart as a PNG in a folder the user picks, and show where."""
    if figure is None:
        console.show(texts.NO_CHART_DATA)
        return
    folder = ask_folder(console, texts.CHART_FOLDER)
    path = folder / _chart_file_name()
    try:
        file_storage.write_bytes(path, charts.to_png(figure))
    except OSError as error:  # e.g. the folder is read-only or the disk is full
        console.show(texts.SAVE_FAILED.format(reason=error.strerror or error))
        return
    console.show(texts.CHART_SAVED.format(path=path))


def _chart_file_name() -> str:
    """A new file name with NO text typed by the user in it.

    A category name could hold "/" or "..", which inside a path could point to
    another folder (path traversal). The time and a short random part keep names
    unique: masar-chart-20261214-093005-3f9a1c.png
    """
    return f"masar-chart-{datetime.now():%Y%m%d-%H%M%S}-{uuid4().hex[:6]}.png"


# ---------------- correlation ----------------


def correlation(console: Console, username: str) -> None:
    """Pick two fields and show whether they are linked, and how sure we can be."""
    choices = _field_choices(username, _CORRELATION_TYPES)
    if len(choices) < 2:
        console.show(texts.NEED_TWO_FIELDS)
        return
    first = _choose_field(console, texts.FIRST_FIELD, choices)
    if first is None:
        return
    second = _choose_field(console, texts.SECOND_FIELD, [c for c in choices if c != first])
    if second is None:
        return

    result = reports.field_correlation(username, _column(first), _column(second))
    for line in format_correlation(_label(first), _label(second), result):
        console.show(line)


def format_correlation(first: str, second: str, result: Correlation) -> list[str]:
    """Turn a Correlation into the lines shown on screen."""
    if result.r is None:
        if not result.enough_days:
            needed = config.CORRELATION_MIN_DAYS
            more = needed - result.days
            return [texts.NEED_MORE_DAYS.format(needed=needed, have=result.days, more=more)]
        return [texts.NO_VARIATION]

    lines = [
        texts.CORRELATION_RESULT.format(
            first=first, second=second, r=result.r, strength=result.strength, days=result.days
        )
    ]
    if result.strength == "none":
        lines.append(texts.NO_LINK)
    else:
        lines.append(texts.LINK_UP if result.r > 0 else texts.LINK_DOWN)
        lines.append(texts.CLEAR if result.is_clear else texts.NOT_CLEAR)
    lines.append(texts.NOT_CAUSE)
    return lines


# ---------------- picking a field ----------------


def _field_choices(username: str, types: tuple[str, ...]) -> list[_FieldChoice]:
    """Every (category, field) of the active categories whose type is in `types`."""
    return [
        (category, field)
        for category in categories.list_categories(username)
        for field in category.fields
        if field.type in types
    ]


def _choose_field(console: Console, title: str, choices: list[_FieldChoice]) -> _FieldChoice | None:
    """Show "Category: field" options and return the picked pair, or None for back."""
    index = choose(console, title, [_label(choice) for choice in choices])
    return None if index is None else choices[index]


def _label(choice: _FieldChoice) -> str:
    """ "Study: focus" """
    category, field = choice
    return texts.FIELD_LABEL.format(category=category.name, field=field.name)


def _column(choice: _FieldChoice) -> tuple[str, str]:
    """The (category name, field name) pair that analysis/ expects."""
    category, field = choice
    return (category.name, field.name)
