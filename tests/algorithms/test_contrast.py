"""Tests for algorithms/contrast.py: WCAG contrast ratios."""

import colorsys

import pytest

from tracker.algorithms.contrast import (
    AA_LARGE_TEXT,
    MIN_LIGHTNESS_ON_DARK,
    MIN_LIGHTNESS_ON_LIGHT,
    contrast_ratio,
    fit_lightness,
    parse_hex,
    passes_aa,
    relative_luminance,
    to_hex,
)

# ---------------- parse_hex ----------------


def test_parse_hex_reads_each_channel() -> None:
    assert parse_hex("#E6EAF0") == (230, 234, 240)


def test_parse_hex_ignores_case_and_spaces() -> None:
    assert parse_hex("  #e6eaf0 ") == (230, 234, 240)


@pytest.mark.parametrize("bad", ["E6EAF0", "#FFF", "#GGGGGG", "#E6EAF0FF", "", "red"])
def test_parse_hex_refuses_other_forms(bad: str) -> None:
    with pytest.raises(ValueError, match="RRGGBB"):
        parse_hex(bad)


# ---------------- relative_luminance ----------------


def test_black_is_zero_and_white_is_one() -> None:
    assert relative_luminance((0, 0, 0)) == 0
    assert relative_luminance((255, 255, 255)) == pytest.approx(1)


def test_green_looks_brighter_than_blue() -> None:
    """Same strength, different color: the eye sees green as much brighter."""
    assert relative_luminance((0, 255, 0)) > relative_luminance((0, 0, 255))


def test_mid_gray_is_not_half() -> None:
    """Gamma: #808080 is only about 22% of white's light, not 50%."""
    assert relative_luminance((128, 128, 128)) == pytest.approx(0.2158, abs=1e-3)


# ---------------- contrast_ratio ----------------


def test_black_on_white_is_21() -> None:
    assert contrast_ratio("#000000", "#FFFFFF") == pytest.approx(21)


def test_same_color_is_1() -> None:
    assert contrast_ratio("#131B28", "#131B28") == pytest.approx(1)


def test_order_does_not_matter() -> None:
    assert contrast_ratio("#E6EAF0", "#131B28") == contrast_ratio("#131B28", "#E6EAF0")


def test_known_value_from_webaim() -> None:
    """#777777 on white is the classic "just fails" gray: 4.48:1 (WebAIM checker)."""
    assert contrast_ratio("#777777", "#FFFFFF") == pytest.approx(4.48, abs=0.01)


# ---------------- passes_aa ----------------


def test_passes_aa_for_normal_text() -> None:
    assert passes_aa("#767676", "#FFFFFF")  # 4.54: the lightest gray that passes
    assert not passes_aa("#777777", "#FFFFFF")  # 4.48: just fails


def test_large_text_needs_only_3() -> None:
    assert not passes_aa("#949494", "#FFFFFF")  # about 3.03
    assert passes_aa("#949494", "#FFFFFF", minimum=AA_LARGE_TEXT)


# ---------------- fit_lightness: making an accent readable ----------------

DARK_BG = "#12141C"  # the dark theme's page color
LIGHT_BG = "#F4EEE4"  # the light theme's page color


def _hls(color: str) -> tuple[float, float, float]:
    """(hue in degrees, lightness, saturation) of a "#RRGGBB" color."""
    red, green, blue = (channel / 255 for channel in parse_hex(color))
    hue, lightness, saturation = colorsys.rgb_to_hls(red, green, blue)
    return hue * 360, lightness, saturation


@pytest.mark.parametrize("background", [DARK_BG, LIGHT_BG])
def test_fit_lightness_passes(background: str) -> None:
    accent = fit_lightness((150, 110, 60), [background], 4.5)
    assert accent is not None
    assert contrast_ratio(accent, background) >= 4.5


def test_dark_pages_get_a_lighter_color_and_light_pages_a_darker_one() -> None:
    on_dark = fit_lightness((150, 110, 60), [DARK_BG], 4.5)
    on_light = fit_lightness((150, 110, 60), [LIGHT_BG], 4.5)
    assert on_dark is not None and on_light is not None
    assert sum(parse_hex(on_dark)) > sum(parse_hex(on_light))


@pytest.mark.parametrize("background", [DARK_BG, LIGHT_BG])
def test_the_kind_of_color_stays(background: str) -> None:
    amber = (225, 191, 136)
    accent = fit_lightness(amber, [background], 4.5)
    assert accent is not None
    assert _hls(accent)[0] == pytest.approx(_hls(to_hex(amber))[0], abs=3)


def test_a_color_that_already_passes_is_not_changed() -> None:
    calm = (220, 190, 160)  # light enough, and passes on DARK_BG already
    assert fit_lightness(calm, [DARK_BG], 4.5) == to_hex(calm)


def test_on_dark_pages_a_dull_color_is_lifted_to_glow() -> None:
    olive = (114, 134, 75)  # passes on DARK_BG already, but looks muddy as a button
    accent = fit_lightness(olive, [DARK_BG], 4.5)
    assert accent is not None
    # 0.005: the hex is rounded to whole numbers, which moves lightness a hair.
    assert _hls(accent)[1] >= MIN_LIGHTNESS_ON_DARK - 0.005


def test_on_light_pages_a_near_black_color_is_lifted_too() -> None:
    dark_green = (40, 48, 26)  # lightness 0.15: almost black on beige
    accent = fit_lightness(dark_green, [LIGHT_BG], 4.5)
    assert accent is not None
    assert _hls(accent)[1] == pytest.approx(MIN_LIGHTNESS_ON_LIGHT, abs=0.005)
    assert contrast_ratio(accent, LIGHT_BG) >= 4.5


def test_fit_lightness_passes_on_every_background_given() -> None:
    # Page, card and input colors of the dark theme: the lightest one is the hardest.
    backgrounds = ["#12141C", "#1A1D28", "#232736"]
    accent = fit_lightness((90, 60, 140), backgrounds, 4.5)
    assert accent is not None
    assert all(contrast_ratio(accent, background) >= 4.5 for background in backgrounds)


def test_a_lower_minimum_can_be_asked() -> None:
    accent = fit_lightness((150, 110, 60), [DARK_BG], AA_LARGE_TEXT)
    assert accent is not None
    assert contrast_ratio(accent, DARK_BG) >= AA_LARGE_TEXT


def test_fit_lightness_gives_none_when_nothing_can_pass() -> None:
    # Mid grey: neither white nor black reaches 21:1 on it.
    assert fit_lightness((200, 150, 100), ["#777777"], minimum=21) is None


def test_to_hex() -> None:
    assert to_hex((231, 185, 141)) == "#E7B98D"
    assert to_hex((0, 5, 255)) == "#0005FF"
