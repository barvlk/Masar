"""Tests for ui/web/appearance.py: appearance settings and their checks."""

import pytest

from tracker.ui.web import appearance
from tracker.ui.web.appearance import (
    DEFAULT,
    Appearance,
    from_cookie,
    from_mapping,
    to_cookie,
    with_language,
    with_theme,
)


def test_nothing_saved_means_defaults() -> None:
    assert from_cookie(None) == DEFAULT
    assert from_cookie("") == DEFAULT


def test_defaults_match_the_design() -> None:
    """Follow the device's theme, 16px text (medium), Arabic."""
    assert Appearance("system", 1.0, "ar") == DEFAULT


def test_three_font_sizes() -> None:
    """Small, medium, large."""
    assert appearance.FONT_SCALES == (0.875, 1.0, 1.125)


def test_cookie_round_trip() -> None:
    chosen = Appearance("light", 1.125, "en")
    assert from_cookie(to_cookie(chosen)) == chosen


def test_cookie_uses_only_cookie_safe_characters() -> None:
    """No "=", ",", ";", spaces or quotes, which would break or be quoted in a cookie."""
    value = to_cookie(Appearance("dark", 1.125, "en"))
    assert not set(value) & set('=,; "')


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("theme", "purple"),
        ("theme", '"><script>'),
        ("font_scale", "1.25"),  # the old "larger" size is gone
        ("font_scale", "3"),
        ("font_scale", "abc"),
        ("font_scale", "nan"),
        ("language", "fr"),
        ("language", "EN"),
    ],
)
def test_a_bad_value_falls_back_to_its_default(field: str, bad: str) -> None:
    result = from_mapping({field: bad})
    assert getattr(result, field) == getattr(DEFAULT, field)


def test_one_bad_value_keeps_the_good_ones() -> None:
    result = from_mapping({"theme": "light", "font_scale": "999"})
    assert result.theme == "light"
    assert result.font_scale == DEFAULT.font_scale


def test_old_cookie_with_removed_options_still_works() -> None:
    """Cookies from before (overlay, blur, digits) still load: the extra parts are ignored."""
    old = "theme:dark|font_scale:1.125|overlay:0.5|blur:10|digits:arabic"
    assert from_cookie(old) == Appearance("dark", 1.125, "ar")


def test_damaged_cookie_does_not_crash() -> None:
    assert from_cookie("garbage|::|theme") == DEFAULT
    assert from_cookie("theme:light|nonsense").theme == "light"


@pytest.mark.parametrize("scale", appearance.FONT_SCALES)
def test_every_font_size_is_accepted(scale: float) -> None:
    assert from_mapping({"font_scale": str(scale)}).font_scale == scale


def test_with_theme_changes_only_the_theme() -> None:
    chosen = Appearance("dark", 1.125, "en")
    assert with_theme(chosen, "light") == Appearance("light", 1.125, "en")


def test_with_language_changes_only_the_language() -> None:
    chosen = Appearance("dark", 1.125, "ar")
    assert with_language(chosen, "en") == Appearance("dark", 1.125, "en")
    assert with_language(chosen, "<script>").language == "ar"


def test_with_theme_refuses_unknown_themes() -> None:
    assert with_theme(DEFAULT, "<script>").theme == DEFAULT.theme
