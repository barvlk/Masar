"""What a field's unit means for its numbers: the largest sensible value, and whether it is time.

A template field stores a unit KEY ("hours"). A path the user built stores the unit as
they typed it ("ساعات", "hrs", "Minutes"). unit_key() turns both into the same key, so
"30 hours of sleep" is refused whichever way the unit was written.
A custom field with no unit but a unit's NAME ("الساعات") counts as that unit too, see
field_unit(): what the page calls "ساعة" must have the limits of hours.
The limits themselves live in config.UNIT_MAX and config.GOAL_MAX (one place only).
"""

from typing import Protocol

from tracker import config


class _HasUnit(Protocol):
    """Anything with a unit and a label: core/templates.Field. (A Protocol, not an
    import, because templates.py must not depend on this module's users.)"""

    unit: str | None
    label: str | None


# What people type for the units we know -> our key. Compared after strip + casefold,
# so "Hours", " hours " and "HOURS" all match. Arabic spellings with and without hamza/ta
# marbuta, because people type both.
_ALIASES: dict[str, str] = {
    **dict.fromkeys(("hours", "hour", "hrs", "hr", "h", "ساعة", "ساعه", "ساعات", "س"), "hours"),
    **dict.fromkeys(
        ("minutes", "minute", "mins", "min", "دقيقة", "دقيقه", "دقائق", "دقايق", "د"), "minutes"
    ),
    **dict.fromkeys(("lessons", "lesson", "درس", "دروس"), "lessons"),
    **dict.fromkeys(("pages", "page", "صفحة", "صفحه", "صفحات"), "pages"),
    **dict.fromkeys(("cups", "cup", "كوب", "أكواب", "اكواب"), "cups"),
    **dict.fromkeys(("steps", "step", "خطوة", "خطوه", "خطوات"), "steps"),
}

# A typical daily goal per unit, shown as the example in the goal box (placeholder).
_GOAL_EXAMPLES: dict[str, int] = {
    "minutes": 120,
    "hours": 8,
    "lessons": 2,
    "pages": 20,
    "cups": 8,
    "steps": 8_000,
}


def unit_key(unit: str | None) -> str | None:
    """Return our key for `unit` ("ساعات" -> "hours"), or None if we don't know it."""
    if unit is None:
        return None
    return _ALIASES.get(unit.strip().casefold())


def max_for(unit: str | None) -> float:
    """The largest value one entry may have in this unit (goals: goal_max)."""
    key = unit_key(unit)
    # An unknown unit (or none) still has the general ceiling, so totals never overflow.
    return config.UNIT_MAX.get(key, config.NUMBER_MAX) if key else config.NUMBER_MAX


def is_time(unit: str | None) -> bool:
    """True for hours and minutes: their daily TOTAL can't pass the limit either."""
    return unit_key(unit) in config.TIME_UNITS


def allows_zero(unit: str | None) -> bool:
    """False for the units we know (0 minutes, 0 cups, 0 pages isn't something you did).

    True for a unit the user made up, or no unit: it may well mean "0 is the goal"
    (0 cigarettes, 0 sodas), or a side count like "breaks: 0".
    """
    return unit_key(unit) is None


def in_range(number: float, unit: str | None) -> bool:
    """True if `number` is a value this unit accepts (the same rules as validation)."""
    smallest_ok = number >= 0 if allows_zero(unit) else number > 0
    return smallest_ok and number <= max_for(unit)


def goal_example(unit: str | None) -> int | None:
    """A typical daily goal in this unit (for the placeholder), or None if unknown."""
    key = unit_key(unit)
    return _GOAL_EXAMPLES.get(key) if key else None


def field_unit(field: _HasUnit) -> str | None:
    """The unit this field's numbers are in: its own, or (none given) the one its name says.

    Template "hours" -> "hours". A custom field typed "ساعات" -> "hours". A custom field
    with NO unit called "الساعات" -> "hours" too: the page already calls its numbers
    "ساعة", so its limits, example and checks must be those of hours (before, it said
    "ساعة" but accepted a goal of 1,000,000). Anything else -> the unit as typed.
    Every check and limit goes through this, so templates and custom paths agree.
    """
    key = unit_key(field.unit)
    if key is None and field.unit is None and field.label:
        key = unit_key(_without_al(field.label))
    return key or field.unit


def goal_max(unit: str | None, period: str) -> float:
    """The largest goal in this unit for a "day" or a "week" (config.GOAL_MAX)."""
    key = unit_key(unit)
    daily, weekly = (
        config.GOAL_MAX.get(key, config.GOAL_MAX_OTHER) if key else config.GOAL_MAX_OTHER
    )
    return weekly if period == "week" else daily


def _without_al(word: str) -> str:
    """ "الساعات" -> "ساعات": the Arabic "the" removed, to recognize a unit word."""
    word = word.strip()
    return word[2:] if word.startswith("ال") and len(word) > 3 else word
