"""Tests for ui/web/appearance.py: appearance settings and their checks."""

import pytest

from tracker.ui.web import appearance
from tracker.ui.web.appearance import DEFAULT, Appearance, from_cookie, from_mapping, to_cookie


def test_nothing_saved_means_defaults() -> None:
    assert from_cookie(None) == DEFAULT
    assert from_cookie("") == DEFAULT


def test_defaults_match_the_design() -> None:
    """Follow the device's theme, 16px text, Latin digits."""
    assert Appearance("system", 1.0, 0.72, 6, "latin") == DEFAULT


def test_cookie_round_trip() -> None:
    chosen = Appearance("light", 1.125, 0.5, 10, "arabic")
    assert from_cookie(to_cookie(chosen)) == chosen


def test_cookie_uses_only_cookie_safe_characters() -> None:
    """No "=", ",", ";", spaces or quotes, which would break or be quoted in a cookie."""
    value = to_cookie(Appearance("dark", 1.25, 0.95, 16, "arabic"))
    assert not set(value) & set('=,; "')


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("theme", "purple"),
        ("theme", '"><script>'),
        ("font_scale", "3"),  # not one of the four sizes
        ("font_scale", "abc"),
        ("overlay", "0.1"),  # below the range
        ("overlay", "2"),
        ("overlay", "nan"),
        ("blur", "-1"),
        ("blur", "100"),
        ("blur", "inf"),
        ("digits", "roman"),
    ],
)
def test_a_bad_value_falls_back_to_its_default(field: str, bad: str) -> None:
    result = from_mapping({field: bad})
    assert getattr(result, field) == getattr(DEFAULT, field)


def test_one_bad_value_keeps_the_good_ones() -> None:
    result = from_mapping({"theme": "light", "blur": "999"})
    assert result.theme == "light"
    assert result.blur == DEFAULT.blur


def test_range_edges_are_allowed() -> None:
    low = from_mapping({"overlay": "0.3", "blur": "0"})
    high = from_mapping({"overlay": "0.95", "blur": "16"})
    assert (low.overlay, low.blur) == (0.3, 0)
    assert (high.overlay, high.blur) == (0.95, 16)


def test_damaged_cookie_does_not_crash() -> None:
    assert from_cookie("garbage|::|theme") == DEFAULT
    assert from_cookie("theme:light|nonsense").theme == "light"


@pytest.mark.parametrize("scale", appearance.FONT_SCALES)
def test_every_font_size_is_accepted(scale: float) -> None:
    assert from_mapping({"font_scale": str(scale)}).font_scale == scale
