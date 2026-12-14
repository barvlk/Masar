"""How numbers and values look on screen: the ONE place that formats them for the web.

Every number the user sees goes through format_number(), so the whole site uses
the same digits: Latin (1 2 3) by default, or Arabic-Indic (١ ٢ ٣) if the user
picks them. Only the LOOK changes. Stored data is always plain Latin digits,
and input accepts both kinds (core/validation.py already reads "٤٥").

Text the user typed (a subject, a note) is never touched: if they wrote "CS50",
it stays "CS50" even with Arabic digits on.
"""

from tracker.core.templates import Field
from tracker.core.validation import FieldValue
from tracker.ui.web import labels

LATIN = "latin"
ARABIC = "arabic"
DIGIT_STYLES = (LATIN, ARABIC)
DEFAULT_DIGITS = LATIN

# str.maketrans builds a "swap table": each character on the left becomes the one
# on the right. "." becomes the Arabic decimal separator "٫" and "," the Arabic
# thousands separator "٬", so 1,234.5 reads ١٬٢٣٤٫٥.
_TO_ARABIC = str.maketrans("0123456789.,", "٠١٢٣٤٥٦٧٨٩٫٬")

MAX_DECIMALS = 2  # 7.333333 shows as 7.33: more is noise on a screen


def clean_digits(choice: str | None) -> str:
    """Return a valid digit style. Anything unknown (or a tampered cookie) falls back to Latin.

    The value comes from the browser, so it is never trusted: only the two known
    words are accepted, everything else means "the default".
    """
    return choice if choice in DIGIT_STYLES else DEFAULT_DIGITS


def format_number(value: float, digits: str = DEFAULT_DIGITS) -> str:
    """Return a number for display: 45.0 -> "45", 7.5 -> "7.5", 1234 -> "1,234".

    Whole numbers lose their ".0", others keep at most two decimals, big ones get
    a thousands separator. Then the digits are swapped if the user chose Arabic.
    """
    rounded = round(float(value), MAX_DECIMALS)
    if rounded.is_integer():
        text = f"{int(rounded):,}"  # ":," adds the thousands separator
    else:
        # "g" would switch to 1e+06 for big numbers, so we format with 2 decimals
        # and then strip the zeros we don't need: "7.50" -> "7.5".
        text = f"{rounded:,.{MAX_DECIMALS}f}".rstrip("0").rstrip(".")
    return text.translate(_TO_ARABIC) if clean_digits(digits) == ARABIC else text


def format_value(value: FieldValue, field: Field, digits: str = DEFAULT_DIGITS) -> str:
    """Return a saved value the way the user should read it.

    number: "45 دقيقة" (with its unit), scale: "4", yes/no: "نعم"/"لا", text: as typed.
    """
    if isinstance(value, bool):  # bool first: True is also an int in Python
        return labels.YES if value else labels.NO
    if isinstance(value, str):
        return value  # the user's own text, never changed
    number = format_number(value, digits)
    unit = labels.unit_label(field.unit)
    return f"{number} {unit}" if unit else number
