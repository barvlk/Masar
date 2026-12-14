"""How numbers and values look on screen: the ONE place that formats them for the web.

Numbers always use Western digits (1 2 3), in both languages: the user chose a
language setting instead of a digit setting. Input still accepts Arabic digits too
(core/validation.py reads "٤٥"), so nobody has to switch keyboards.

Text the user typed (a subject, a note) is never changed.
"""

from tracker.core.templates import Field
from tracker.core.validation import FieldValue
from tracker.ui.web import labels

MAX_DECIMALS = 2  # 7.333333 shows as 7.33: more is noise on a screen


def format_number(value: float) -> str:
    """Return a number for display: 45.0 -> "45", 7.5 -> "7.5", 1234 -> "1,234".

    Whole numbers lose their ".0", others keep at most two decimals, and big ones
    get a thousands separator.
    """
    rounded = round(float(value), MAX_DECIMALS)
    if rounded.is_integer():
        return f"{int(rounded):,}"  # ":," adds the thousands separator
    # "g" would switch to 1e+06 for big numbers, so we format with 2 decimals
    # and then strip the zeros we don't need: "7.50" -> "7.5".
    return f"{rounded:,.{MAX_DECIMALS}f}".rstrip("0").rstrip(".")


def format_value(value: FieldValue, field: Field, lang: str) -> str:
    """Return a saved value the way the user should read it, in `lang`.

    number: "45 دقيقة" / "45 min" (with its unit), scale: "4", yes/no: "نعم" / "Yes",
    text: as typed.
    """
    if isinstance(value, bool):  # bool first: True is also an int in Python
        return labels.t("yes" if value else "no", lang)
    if isinstance(value, str):
        return value  # the user's own text, never changed
    number = format_number(value)
    unit = labels.unit_label(field.unit, lang)
    return f"{number} {unit}" if unit else number
