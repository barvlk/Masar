"""Check and convert what the user typed, based on the field's type.

Everything typed in the terminal arrives as text, even "45". parse_value checks
that the text fits the field type and converts it: "45" -> 45.0, "yes" -> True.

Text is stored exactly as typed. Making it safe for a specific output
(HTML, CSV opened in Excel) happens when it is shown or exported, not here.
"""

import re
from collections.abc import Callable

from tracker import config

FieldValue = float | int | bool | str

REQUIRED_ERROR = "A value is required."
NUMBER_ERROR = "Enter a number, like 45 or 7.5."
NEGATIVE_ERROR = "The number can't be negative."
NUMBER_TOO_BIG_ERROR = f"The number can be at most {config.NUMBER_MAX:,}."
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


def parse_value(field_type: str, raw: str) -> FieldValue:
    """Check `raw` against `field_type` and return it converted to the right Python type.

    number -> float, scale -> int, yes/no -> bool, text -> str.
    Raises ValidationError if the value is wrong, and ValueError if `field_type`
    itself is unknown (that is a bug in our code, not a user mistake).
    """
    parser = _PARSERS.get(field_type)
    if parser is None:
        raise ValueError(f"Unknown field type: {field_type!r}")

    text = raw.strip()
    if not text:
        raise ValidationError(REQUIRED_ERROR)
    return parser(text)


def _parse_number(text: str) -> float:
    """Return a non-negative float up to NUMBER_MAX. Accepts Arabic digits like "٧٫٥"."""
    if not _NUMBER_PATTERN.fullmatch(text):
        raise ValidationError(NUMBER_ERROR)

    # Python already reads Arabic digits (float("٤٥") == 45.0), but not the
    # Arabic decimal separator "٫", so we swap it for a dot.
    number = float(text.replace("٫", "."))
    if number < 0:
        raise ValidationError(NEGATIVE_ERROR)
    # Without a maximum, two values like 1e308 add up to inf, and every total and
    # average in the reports breaks. A very long run of digits also becomes inf
    # inside float(), and this check catches that too (inf > NUMBER_MAX).
    if number > config.NUMBER_MAX:
        raise ValidationError(NUMBER_TOO_BIG_ERROR)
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
