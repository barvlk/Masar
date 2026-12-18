"""What a goal form shows: the path's number fields and daily / weekly, ready to draw.

Shared by the goal window on the Today page and the goal fold on My paths, so both
forms offer the same choices, with the same unit words, examples and limits.
The rules themselves (above 0, within the unit's limit) are in core/categories.set_goal.
"""

from tracker.core import categories, units
from tracker.core.templates import Category, Field
from tracker.ui.web import labels


def plain_number(number: float) -> str:
    """A number as a type="number" box reads it: 120.0 -> "120", 7.5 -> "7.5".

    No thousands comma ("1,000" is not a number to the browser) and no "1e+06".
    """
    return str(int(number)) if float(number).is_integer() else str(number)


def _field(path: Category, key: str) -> Field:
    """The path's field with this key."""
    return next(field for field in path.fields if field.name == key)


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
            "example": units.goal_example(field.unit) or "",
            # The largest goal for ONE day; a weekly goal allows 7 times it (app.js).
            "max": plain_number(units.max_for(field.unit)),
            "chosen": field.name == field_key,
        }
        for field in numbers
    ]
    if fields and not any(field["chosen"] for field in fields):
        fields[0]["chosen"] = True  # a tampered or old key: fall back to the main field
    chosen = next((field for field in fields if field["chosen"]), None)
    weekly = period == categories.WEEKLY
    days = 7 if weekly else 1
    return {
        "goal_fields": fields,
        "goal_max": plain_number(units.max_for(_field(path, chosen["key"]).unit) * days)
        if chosen
        else "",
        "goal_unit": chosen["unit"] if chosen else "",
        "goal_example": chosen["example"] if chosen else "",
        "weekly": weekly,
        "per": labels.t("goal.per_week" if weekly else "goal.per_day", lang),
        "per_day": labels.t("goal.per_day", lang),
        "per_week": labels.t("goal.per_week", lang),
    }
