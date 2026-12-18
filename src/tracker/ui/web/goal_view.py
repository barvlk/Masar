"""What a goal form shows: the path's number fields and daily / weekly, ready to draw.

Shared by the goal window on the Today page and the goal fold on My paths, so both
forms offer the same choices, with the same unit words, examples and limits.
The rules themselves (above 0, within the unit's limit) are in core/categories.set_goal.
"""

from tracker.core import categories, goals, units, validation
from tracker.core.templates import Category
from tracker.ui.web import labels


def plain_number(number: float) -> str:
    """A number as a type="number" box reads it: 120.0 -> "120", 7.5 -> "7.5".

    No thousands comma ("1,000" is not a number to the browser) and no "1e+06".
    """
    return str(int(number)) if float(number).is_integer() else str(number)


def goal_choices(path: Category, field_key: str | None, period: str, lang: str) -> dict:
    """What a goal form offers: its number fields and the two periods, with the current
    choices marked. Shared by the Today window and the My paths tile.

    Each field carries its unit word and example, so the page can switch them when
    another field is picked (app.js); without JS, the server's choice is shown.
    """
    numbers = [field for field in path.fields if field.type == "number"]
    fields = [
        {
            "key": field.name,
            "label": labels.field_title(field, lang),
            "unit": labels.amount_word(field, lang),  # one word per unit: "ساعة", "دقيقة"
            # The example follows the unit: 8 hours, 120 minutes (it was always "120").
            # Example and limits from the unit the user SEES ("الساعات" -> hours).
            "example": units.goal_example(units.field_unit(field)) or "",
            # Both limits travel with the field, so app.js can switch them on a change.
            "max_day": plain_number(units.goal_max(units.field_unit(field), "day")),
            "max_week": plain_number(units.goal_max(units.field_unit(field), "week")),
            "chosen": field.name == field_key,
        }
        for field in numbers
    ]
    if fields and not any(field["chosen"] for field in fields):
        fields[0]["chosen"] = True  # a tampered or old key: fall back to the main field
    chosen = next((field for field in fields if field["chosen"]), None)
    weekly = period == categories.WEEKLY
    return {
        "goal_fields": fields,
        "goal_max": (chosen["max_week"] if weekly else chosen["max_day"]) if chosen else "",
        "goal_unit": chosen["unit"] if chosen else "",
        "goal_example": chosen["example"] if chosen else "",
        "weekly": weekly,
        "per": labels.t("goal.per_week" if weekly else "goal.per_day", lang),
        "per_day": labels.t("goal.per_day", lang),
        "per_week": labels.t("goal.per_week", lang),
        "over_limit": _over_limit(path, lang),
    }


def _over_limit(path: Category, lang: str) -> str | None:
    """A note when the SAVED goal is above today's limit (saved before the limits got
    smaller, like 800 minutes a day). The goal is kept and still shown: only a new one
    must fit. None when there is no goal or it fits."""
    if path.goal is None:
        return None
    unit = units.field_unit(goals.goal_field(path))
    maximum = units.goal_max(unit, path.goal_period)
    if path.goal <= maximum:
        return None
    per = labels.t("goal.per_week" if path.goal_period == "week" else "goal.per_day", lang)
    return labels.t(
        "goal.over_limit",
        lang,
        maximum=validation.format_limit(maximum),
        unit=labels.unit_label(unit, lang),
        per=per,
    )
