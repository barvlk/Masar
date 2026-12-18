"""Check and convert what the user typed, based on the field's type.

Everything typed in the terminal arrives as text, even "45". parse_value checks
that the text fits the field type and converts it: "45" -> 45.0, "yes" -> True.

Text is stored exactly as typed. Making it safe for a specific output
(HTML, CSV opened in Excel) happens when it is shown or exported, not here.
"""

import re
from collections.abc import Callable

from tracker import config
from tracker.core import units

FieldValue = float | int | bool | str

REQUIRED_ERROR = "A value is required."
NUMBER_ERROR = "Enter a number, like 45 or 7.5."
NEGATIVE_ERROR = "The number can't be negative."
ZERO_ERROR = "The number must be above 0."  # known units: 0 minutes isn't an activity
# Filled with the field's own limit (24 for hours, 1,440 for minutes...): see core/units.py.
NUMBER_TOO_BIG_ERROR = "The number can be at most {maximum}."
SCALE_ERROR = f"Enter a whole number from {config.SCALE_MIN} to {config.SCALE_MAX}."
YES_NO_ERROR = "Enter yes or no (y/n)."
TEXT_TOO_LONG_ERROR = f"Text can be at most {config.TEXT_MAX_LENGTH} characters."

# The only number forms we accept: digits with an optional decimal point ("." or the
# Arabic "٫"), and an optional "-" so a negative gets its own clear message below.
# This is an allowlist: float() also reads "1e308", "1_000", "+5", "nan" and "inf",
# and we'd rather list what IS allowed than chase every odd form it isn't.
# \d matches any Unicode digit, so Arabic digits like "٤٥" pass, and float() reads them too.
_NUMBER_PATTERN = re.compile(r"-?(\d+([.٫]\d*)?|[.٫]\d+)")

_YES = {"y", "yes", "true"}
_NO = {"n", "no", "false"}


class ValidationError(Exception):
    """Raised when a typed value doesn't fit its field. The message is safe to show the user."""


def parse_value(field_type: str, raw: str, unit: str | None = None) -> FieldValue:
    """Check `raw` against `field_type` and return it converted to the right Python type.

    number -> float, scale -> int, yes/no -> bool, text -> str.
    `unit` (numbers only) sets the largest value: 24 for hours, 1,440 for minutes, and
    config.NUMBER_MAX for a unit we don't know or no unit (core/units.py).
    Raises ValidationError if the value is wrong, and ValueError if `field_type`
    itself is unknown (that is a bug in our code, not a user mistake).
    """
    parser = _PARSERS.get(field_type)
    if parser is None:
        raise ValueError(f"Unknown field type: {field_type!r}")

    text = raw.strip()
    if not text:
        raise ValidationError(REQUIRED_ERROR)
    if field_type == "number":
        # The only type with a limit that depends on the field, so it gets it here.
        return _parse_number(text, units.max_for(unit), units.allows_zero(unit))
    return parser(text)


def parse_number(raw: str, maximum: float) -> float:
    """A number from 0 to `maximum`, for limits no field unit gives (a WEEKLY goal: 7 days).

    The same forms and messages as a number field (Arabic digits work too).
    """
    text = raw.strip()
    if not text:
        raise ValidationError(REQUIRED_ERROR)
    return _parse_number(text, maximum)


def format_limit(number: float) -> str:
    """A limit for a message: 1440.0 -> "1,440", 7.5 -> "7.5"."""
    return f"{number:,.0f}" if number == int(number) else f"{number:,}"


def _parse_number(text: str, maximum: float = config.NUMBER_MAX, allow_zero: bool = True) -> float:
    """Return a float from 0 (or above 0) to `maximum`. Accepts Arabic digits like "٧٫٥"."""
    if not _NUMBER_PATTERN.fullmatch(text):
        raise ValidationError(NUMBER_ERROR)

    # Python already reads Arabic digits (float("٤٥") == 45.0), but not the
    # Arabic decimal separator "٫", so we swap it for a dot.
    number = float(text.replace("٫", "."))
    if number < 0:
        raise ValidationError(NEGATIVE_ERROR)
    if number == 0 and not allow_zero:
        raise ValidationError(ZERO_ERROR)
    # Without a maximum, two values like 1e308 add up to inf, and every total and
    # average in the reports breaks. A very long run of digits also becomes inf
    # inside float(), and this check catches that too (inf > any maximum).
    if number > maximum:
        raise ValidationError(NUMBER_TOO_BIG_ERROR.format(maximum=format_limit(maximum)))
    return number


def _parse_scale(text: str) -> int:
    """Return a whole number between SCALE_MIN and SCALE_MAX."""
    try:
        # int() refuses "3.5", which is what we want: a scale has no halves.
        number = int(text)
    except ValueError:
        raise ValidationError(SCALE_ERROR) from None

    if not config.SCALE_MIN <= number <= config.SCALE_MAX:
        raise ValidationError(SCALE_ERROR)
    return number


def _parse_yes_no(text: str) -> bool:
    """Return True for y/yes/true and False for n/no/false, ignoring case."""
    answer = text.lower()
    if answer in _YES:
        return True
    if answer in _NO:
        return False
    raise ValidationError(YES_NO_ERROR)


def _parse_text(text: str) -> str:
    """Return the text (already stripped) if it isn't too long."""
    if len(text) > config.TEXT_MAX_LENGTH:
        raise ValidationError(TEXT_TOO_LONG_ERROR)
    return text


# Dispatch table: each field type points to the function that handles it.
# Adding a new type means adding one line here; parse_value doesn't change.
_PARSERS: dict[str, Callable[[str], FieldValue]] = {
    "number": _parse_number,
    "text": _parse_text,
    "yes/no": _parse_yes_no,
    "scale": _parse_scale,
}
