"""Ready-made category templates (Study, Gym, Sleep, ...) that users can pick from.

This module only holds fixed data; it saves nothing. Saving a user's chosen
categories is the job of categories.py.

Field names are stored in entries.csv, so they must never change once released:
renaming "duration" would split old entries from new ones.
"""

from dataclasses import dataclass

UNKNOWN_TEMPLATE_ERROR = "Unknown template: {name}"


@dataclass(frozen=True)
class Field:
    """One thing a category tracks, such as "duration" in minutes.

    frozen=True makes it read-only, so a shared template can't be changed by accident.
    """

    name: str  # English snake_case key saved in entries.csv, e.g. "goal_met"
    type: str  # One of config.FIELD_TYPES: "number", "text", "yes/no", "scale"
    unit: str | None = None  # Only for numbers, e.g. "minutes", shown next to the value
    # What the user sees, when they named the field themselves (any language: "الألم").
    # Template fields leave it empty: the interface translates their key instead.
    # Saved files from before labels existed have no "label" key, and still load (default None).
    label: str | None = None


@dataclass(frozen=True)
class Category:
    """A named group of fields, such as Study or Gym."""

    name: str
    fields: tuple[Field, ...]  # A tuple, not a list, so it can't be changed either
    # Archived = hidden from daily use but kept, so old entries still read correctly.
    archived: bool = False
    # A target for one NUMBER field (e.g. 120 minutes of study a day). Whether it is
    # reached is computed from the entries (core/goals.py), never asked. None = no goal.
    goal: float | None = None
    # "day" (a daily goal) or "week" (a weekly one, e.g. 5 lessons a week).
    goal_period: str = "day"
    # Which number field the goal counts (its key). None = the main field
    # (core/quick_log.main_field), the first number field.
    goal_field: str | None = None


# Every activity uses the same "duration" field in minutes, so Phase 2 can compare
# time spent across categories. Sleep uses "hours" instead: it isn't time spent on an activity.
_DURATION = Field("duration", "number", "minutes")

_TEMPLATES: tuple[Category, ...] = (
    Category(
        "Study",
        (
            Field("subject", "text"),
            _DURATION,
            Field("focus", "scale"),
            # No "goal met?" question any more: set a daily goal and it is computed.
        ),
    ),
    Category(
        "Gym",
        (
            Field("workout", "text"),
            _DURATION,
            Field("intensity", "scale"),
        ),
    ),
    Category(
        "Sleep",
        (
            Field("hours", "number", "hours"),
            Field("quality", "scale"),
        ),
    ),
    Category(
        "Courses",
        (
            Field("course", "text"),
            Field("lessons", "number", "lessons"),
            _DURATION,
        ),
    ),
    Category(
        "Gaming",
        (
            Field("game", "text"),
            _DURATION,
        ),
    ),
    Category(
        "Outings",
        (
            Field("place", "text"),
            _DURATION,
            Field("enjoyment", "scale"),
        ),
    ),
    Category(
        "Reading",
        (
            Field("book", "text"),
            Field("pages", "number", "pages"),
            Field("enjoyment", "scale"),
        ),
    ),
    Category(
        "Water",
        (Field("cups", "number", "cups"),),
    ),
    Category(
        "Walking",
        (
            Field("steps", "number", "steps"),
            _DURATION,
        ),
    ),
    # Period tracking: everything is a 1-5 score logged per day. The first field
    # (flow) is the one the quick log opens with.
    Category(
        "Period",
        (
            Field("flow", "scale"),
            Field("pain", "scale"),
            Field("mood", "scale"),
            Field("note", "text"),
        ),
    ),
)


def list_templates() -> list[str]:
    """Return the names of all templates, in display order."""
    return [template.name for template in _TEMPLATES]


# The names each template is shown with (Arabic, English). They live here, in core, and
# not only in the web's labels.py, because they are part of a path's NAME: "Sleep" is
# shown as "نوم", so a custom path called "نوم" next to it is the same name to the user.
# core/categories checks every name against these, whatever interface adds the path.
TEMPLATE_TITLES: dict[str, tuple[str, str]] = {
    "Study": ("مذاكرة", "Study"),
    "Gym": ("النادي", "Gym"),
    "Sleep": ("نوم", "Sleep"),
    "Courses": ("دورات", "Courses"),
    "Gaming": ("لعب", "Gaming"),
    "Outings": ("طلعات", "Outings"),
    "Reading": ("قراءة", "Reading"),
    "Water": ("شرب الماء", "Water"),
    "Walking": ("مشي", "Walking"),
    "Period": ("الدورة الشهرية", "Period"),
}


def all_titles(name: str) -> tuple[str, ...]:
    """Every name a path goes by: its saved name, plus a template's shown names.

    "Sleep" -> ("Sleep", "نوم", "Sleep"); a custom "قراءة كتب" -> ("قراءة كتب",).
    """
    return (name, *TEMPLATE_TITLES.get(name, ()))


def get_template(name: str) -> Category:
    """Return the template with this name, ignoring case and outer spaces.

    Raises ValueError if there is no such template.
    """
    wanted = name.strip().lower()
    for template in _TEMPLATES:
        if template.name.lower() == wanted:
            return template
    raise ValueError(UNKNOWN_TEMPLATE_ERROR.format(name=name))
