"""Tests for core/validation.py: checking and converting typed values by field type."""

import math
import re

import pytest

from tracker import config
from tracker.core import validation
from tracker.core.validation import ValidationError, parse_value

# ---------------- general ----------------


def test_every_field_type_has_a_parser() -> None:
    """If a type is added to config but not to the dispatch table, this fails."""
    assert set(config.FIELD_TYPES) == set(validation._PARSERS)


def test_unknown_field_type_is_a_programming_error() -> None:
    """A wrong type name is our bug, so it raises ValueError, not ValidationError."""
    with pytest.raises(ValueError, match="Unknown field type") as error:
        parse_value("numbr", "5")
    assert not isinstance(error.value, ValidationError)


@pytest.mark.parametrize("field_type", config.FIELD_TYPES)
@pytest.mark.parametrize("raw", ["", "   "])
def test_empty_value_is_rejected_for_every_type(field_type: str, raw: str) -> None:
    """Nothing (or only spaces) is never a valid value."""
    with pytest.raises(ValidationError, match=re.escape(validation.REQUIRED_ERROR)):
        parse_value(field_type, raw)


# ---------------- number ----------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("45", 45.0),
        ("7.5", 7.5),
        (" 45 ", 45.0),
        ("0", 0.0),
        ("٤٥", 45.0),  # Arabic digits
        ("٧٫٥", 7.5),  # Arabic digits + Arabic decimal separator
    ],
)
def test_valid_numbers_become_floats(raw: str, expected: float) -> None:
    """Numbers are returned as floats, whatever digits the user typed."""
    result = parse_value("number", raw)
    assert result == expected
    assert isinstance(result, float)


@pytest.mark.parametrize(
    "raw",
    [
        *["abc", "4,5", "12abc", "nan", "NaN", "inf", "-inf", "infinity"],
        # Python's float() reads these too, but nobody types them on purpose.
        *["1e3", "1E3", "1e308", "1_000", "0x10", "+5", "5..5", ".", "٫"],
    ],
)
def test_non_numbers_are_rejected(raw: str) -> None:
    """Letters, commas, and the special floats nan/inf are not real measurements."""
    with pytest.raises(ValidationError, match=re.escape(validation.NUMBER_ERROR)):
        parse_value("number", raw)


@pytest.mark.parametrize("raw", ["-5", "-0.5"])
def test_negative_numbers_are_rejected(raw: str) -> None:
    """Durations, hours and counts can't be below zero."""
    with pytest.raises(ValidationError, match=re.escape(validation.NEGATIVE_ERROR)):
        parse_value("number", raw)


@pytest.mark.parametrize("raw", ["1000000", "1000000.0", ".5", "5.", "١٠٠٠٠٠٠"])
def test_edge_number_forms_are_accepted(raw: str) -> None:
    """The maximum itself is allowed, and a missing digit before/after the point is fine."""
    assert parse_value("number", raw) <= config.NUMBER_MAX


@pytest.mark.parametrize("raw", ["1000000.5", "99999999", "9" * 400])
def test_numbers_above_the_maximum_are_rejected(raw: str) -> None:
    """Huge values are refused with a clear message (400 nines would even become inf)."""
    with pytest.raises(ValidationError, match="at most 1,000,000"):
        parse_value("number", raw)


# ---------------- limits per unit (core/units.py) ----------------


@pytest.mark.parametrize(
    ("unit", "raw"),
    [("hours", "0.5"), ("hours", "24"), ("hours", "7.5"), ("hours", "٢٤"), ("minutes", "1440")],
)
def test_decimals_and_the_exact_limit_are_accepted(unit: str, raw: str) -> None:
    assert 0 < parse_value("number", raw, unit) <= config.UNIT_MAX[unit]


@pytest.mark.parametrize(
    "unit", ["hours", "minutes", "دقايق", "ساعات", "cups", "pages", "lessons", "steps"]
)
@pytest.mark.parametrize("raw", ["0", "0.0", "٠", ".0"])
def test_zero_is_refused_for_known_units(unit: str, raw: str) -> None:
    """The bug: "0 minutes of study" was saved and counted the day in the streak."""
    with pytest.raises(ValidationError, match=re.escape(validation.ZERO_ERROR)):
        parse_value("number", raw, unit)


@pytest.mark.parametrize("unit", ["سجارة", "km", None])
def test_zero_is_fine_for_the_user_s_own_units(unit: str | None) -> None:
    """0 cigarettes can be the best answer of the day."""
    assert parse_value("number", "0", unit) == 0


@pytest.mark.parametrize(
    ("unit", "raw", "shown"),
    [("hours", "30", "24"), ("hours", "24.01", "24"), ("minutes", "2000", "1,440")],
)
def test_above_the_unit_limit_is_refused_with_the_limit(unit: str, raw: str, shown: str) -> None:
    with pytest.raises(ValidationError, match=f"at most {shown}"):
        parse_value("number", raw, unit)


@pytest.mark.parametrize("unit", ["ساعات", " Hours ", "hrs", "ساعه"])
def test_typed_units_get_the_same_limit(unit: str) -> None:
    """A path the user built may write the unit any way: hours are still at most 24."""
    with pytest.raises(ValidationError, match="at most 24"):
        parse_value("number", "30", unit)


@pytest.mark.parametrize("unit", ["hours", "minutes"])
def test_negative_and_text_are_still_refused_with_a_unit(unit: str) -> None:
    with pytest.raises(ValidationError, match=re.escape(validation.NEGATIVE_ERROR)):
        parse_value("number", "-1", unit)
    with pytest.raises(ValidationError, match=re.escape(validation.NUMBER_ERROR)):
        parse_value("number", "eight", unit)


def test_an_unknown_unit_keeps_the_general_ceiling() -> None:
    assert parse_value("number", "5000", "km") == 5000
    with pytest.raises(ValidationError, match="at most 1,000,000"):
        parse_value("number", "1000001", "km")


@pytest.mark.parametrize(("number", "shown"), [(24, "24"), (1440.0, "1,440"), (7.5, "7.5")])
def test_format_limit(number: float, shown: str) -> None:
    assert validation.format_limit(number) == shown


def test_two_maximum_values_still_add_up_to_a_real_number() -> None:
    """The bug: two accepted values (1e308 each) summed to inf in the weekly report."""
    biggest = parse_value("number", str(config.NUMBER_MAX))
    assert isinstance(biggest, float)
    assert math.isfinite(biggest + biggest)


# ---------------- scale ----------------


@pytest.mark.parametrize(("raw", "expected"), [("1", 1), ("3", 3), ("5", 5), ("٣", 3), (" 4 ", 4)])
def test_valid_scale_values_become_ints(raw: str, expected: int) -> None:
    """Whole numbers 1-5 are accepted and returned as int."""
    result = parse_value("scale", raw)
    assert result == expected
    assert isinstance(result, int)


@pytest.mark.parametrize("raw", ["0", "6", "-1", "3.5", "three", "nan"])
def test_invalid_scale_values_are_rejected(raw: str) -> None:
    """Outside 1-5, halves, and words are all rejected."""
    with pytest.raises(ValidationError, match=re.escape(validation.SCALE_ERROR)):
        parse_value("scale", raw)


# ---------------- yes/no ----------------


@pytest.mark.parametrize("raw", ["y", "yes", "YES", "Yes", "true", " y "])
def test_yes_answers_become_true(raw: str) -> None:
    """Every common "yes" spelling, in any case, gives True."""
    assert parse_value("yes/no", raw) is True


@pytest.mark.parametrize("raw", ["n", "no", "NO", "false"])
def test_no_answers_become_false(raw: str) -> None:
    """Every common "no" spelling, in any case, gives False."""
    assert parse_value("yes/no", raw) is False


@pytest.mark.parametrize("raw", ["maybe", "1", "0", "yess", "نعم"])
def test_unclear_answers_are_rejected(raw: str) -> None:
    """Anything that isn't clearly yes or no is rejected instead of guessed."""
    with pytest.raises(ValidationError, match=re.escape(validation.YES_NO_ERROR)):
        parse_value("yes/no", raw)


# ---------------- text ----------------


def test_text_is_stripped_and_kept() -> None:
    """Outer spaces are removed; the rest is stored exactly as typed."""
    assert parse_value("text", "  Calculus 1  ") == "Calculus 1"


def test_arabic_text_is_accepted() -> None:
    """Text fields take any language."""
    assert parse_value("text", "تفاضل وتكامل") == "تفاضل وتكامل"


def test_text_at_the_limit_is_accepted() -> None:
    """Exactly TEXT_MAX_LENGTH characters is still fine."""
    text = "a" * config.TEXT_MAX_LENGTH
    assert parse_value("text", text) == text


def test_text_over_the_limit_is_rejected() -> None:
    """One character over the limit is rejected."""
    with pytest.raises(ValidationError, match=re.escape(validation.TEXT_TOO_LONG_ERROR)):
        parse_value("text", "a" * (config.TEXT_MAX_LENGTH + 1))


def test_formula_like_text_is_stored_as_typed() -> None:
    """Input is not escaped here; CSV export will neutralize it (validate in, escape out)."""
    assert parse_value("text", "=1+2") == "=1+2"
