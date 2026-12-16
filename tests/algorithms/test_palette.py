"""Tests for algorithms/palette.py: the main colors of a picture (K-Means)."""

import colorsys

import pytest

from tracker.algorithms.contrast import AA_LARGE_TEXT, contrast_ratio, parse_hex
from tracker.algorithms.palette import (
    MAX_SATURATION,
    MIN_LIGHTNESS_ON_DARK,
    MIN_LIGHTNESS_ON_LIGHT,
    Swatch,
    _colorfulness,
    _distance_squared,
    _initial_centers,
    _mean,
    _most_colorful,
    _nearest,
    _to_rgb,
    base_accent,
    extract_palette,
    fit_lightness,
    pick_accent,
    soften,
    to_hex,
)

RED = (200, 30, 40)
BLUE = (20, 40, 180)
WHITE = (255, 255, 255)
BLACK = (0, 0, 0)

# ---------------- extract_palette: normal pictures ----------------


def test_two_color_picture_gives_both_colors_half_each() -> None:
    pixels = [RED] * 50 + [BLUE] * 50
    palette = extract_palette(pixels, count=2)
    assert sorted(swatch.color for swatch in palette) == sorted([RED, BLUE])
    assert [swatch.share for swatch in palette] == [0.5, 0.5]


def test_biggest_share_comes_first() -> None:
    palette = extract_palette([BLUE] * 10 + [RED] * 30, count=2)
    assert palette == [Swatch(RED, 0.75), Swatch(BLUE, 0.25)]


def test_shades_of_one_color_merge_into_their_average() -> None:
    # Two clumps: dark reds around (190, 30, 40) and blues around (20, 40, 190).
    reds = [(180, 30, 40), (200, 30, 40)] * 10
    blues = [(20, 40, 180), (20, 40, 200)] * 10
    palette = extract_palette(reds + blues, count=2)
    assert sorted(swatch.color for swatch in palette) == [(20, 40, 190), (190, 30, 40)]


def test_shares_add_up_to_one() -> None:
    pixels = [(r, (r * 7) % 256, (r * 13) % 256) for r in range(256)]
    palette = extract_palette(pixels, count=5)
    assert len(palette) == 5
    assert sum(swatch.share for swatch in palette) == pytest.approx(1)


def test_colors_are_whole_numbers_from_0_to_255() -> None:
    pixels = [(r, 255 - r, (r * 3) % 256) for r in range(0, 256, 3)]
    for swatch in extract_palette(pixels, count=4):
        assert all(isinstance(channel, int) and 0 <= channel <= 255 for channel in swatch.color)


def test_same_pixels_always_give_the_same_palette() -> None:
    pixels = [((i * 37) % 256, (i * 91) % 256, (i * 53) % 256) for i in range(500)]
    assert extract_palette(pixels) == extract_palette(list(pixels))


def test_default_is_five_colors() -> None:
    pixels = [(i, i, i) for i in range(0, 250, 10)]  # 25 different greys
    assert len(extract_palette(pixels)) == 5


# ---------------- extract_palette: edge cases ----------------


def test_no_pixels_gives_an_empty_palette() -> None:
    assert extract_palette([]) == []


def test_one_color_picture_gives_one_swatch() -> None:
    assert extract_palette([WHITE] * 20) == [Swatch(WHITE, 1.0)]


def test_one_pixel() -> None:
    assert extract_palette([RED]) == [Swatch(RED, 1.0)]


def test_asking_for_more_colors_than_the_picture_has() -> None:
    palette = extract_palette([RED, BLUE, RED], count=5)
    assert palette == [Swatch(RED, 2 / 3), Swatch(BLUE, 1 / 3)]


@pytest.mark.parametrize("count", [0, -1])
def test_count_below_one_is_refused(count: int) -> None:
    with pytest.raises(ValueError, match="at least 1"):
        extract_palette([RED], count=count)


def test_stops_after_max_rounds() -> None:
    # With 0 rounds the centers never move, but every pixel is still counted once.
    pixels = [(r, r, r) for r in range(100)]
    palette = extract_palette(pixels, count=3, max_rounds=0)
    assert sum(swatch.share for swatch in palette) == pytest.approx(1)


# ---------------- the helpers ----------------


def test_distance_squared() -> None:
    assert _distance_squared((0, 0, 0), (1, 2, 2)) == 9  # the real distance is 3
    assert _distance_squared((5, 5, 5), (5, 5, 5)) == 0


def test_distance_is_the_same_both_ways() -> None:
    assert _distance_squared(RED, BLUE) == _distance_squared(BLUE, RED)


def test_nearest_picks_the_closest_center() -> None:
    centers = [(0.0, 0.0, 0.0), (255.0, 255.0, 255.0)]
    assert _nearest((10.0, 10.0, 10.0), centers) == 0
    assert _nearest((240.0, 240.0, 240.0), centers) == 1


def test_nearest_on_a_tie_picks_the_first_center() -> None:
    centers = [(0.0, 0.0, 0.0), (20.0, 0.0, 0.0)]
    assert _nearest((10.0, 0.0, 0.0), centers) == 0


def test_mean_averages_each_channel() -> None:
    assert _mean([(0, 10, 100), (10, 30, 200)]) == (5, 20, 150)


def test_to_rgb_rounds_and_keeps_the_range() -> None:
    assert _to_rgb((12.4, 12.6, 0.0)) == (12, 13, 0)
    assert _to_rgb((-3.0, 300.0, 255.0)) == (0, 255, 255)


def test_initial_centers_start_far_apart() -> None:
    # Black first (the first pixel), then white: the color farthest from black.
    pixels = [BLACK, (10, 10, 10), (20, 20, 20), WHITE, (240, 240, 240)]
    assert _initial_centers(pixels, 2) == [(0, 0, 0), (255, 255, 255)]


def test_initial_centers_use_each_color_once() -> None:
    assert _initial_centers([RED, RED, BLUE], 5) == [(200, 30, 40), (20, 40, 180)]


# ---------------- pick_accent ----------------

DARK_BG = "#12141C"  # the dark theme's page color
LIGHT_BG = "#F4EEE4"  # the light theme's page color
AMBER = (225, 191, 136)  # from the "pier in golden fog" photo


def _hue(color: str) -> float:
    """Hue of a "#RRGGBB" color in degrees (0-360)."""
    red, green, blue = (channel / 255 for channel in parse_hex(color))
    return colorsys.rgb_to_hls(red, green, blue)[0] * 360


def _saturation(color: tuple[int, int, int]) -> float:
    """Saturation (HSL) of a 0-255 color, from 0 to 1."""
    red, green, blue = (channel / 255 for channel in color)
    return colorsys.rgb_to_hls(red, green, blue)[2]


@pytest.mark.parametrize("background", [DARK_BG, LIGHT_BG])
def test_accent_always_passes_contrast(background: str) -> None:
    palette = [Swatch(AMBER, 0.4), Swatch((20, 40, 180), 0.3), Swatch((128, 128, 128), 0.3)]
    accent = pick_accent(palette, background)
    assert accent is not None
    assert contrast_ratio(accent, background) >= 4.5


def test_dark_background_gets_a_lighter_color_and_light_background_a_darker_one() -> None:
    palette = [Swatch((150, 110, 60), 1.0)]
    on_dark, on_light = pick_accent(palette, DARK_BG), pick_accent(palette, LIGHT_BG)
    assert on_dark is not None and on_light is not None
    assert sum(parse_hex(on_dark)) > sum(parse_hex(on_light))


@pytest.mark.parametrize("background", [DARK_BG, LIGHT_BG])
def test_the_kind_of_color_stays_the_same(background: str) -> None:
    accent = pick_accent([Swatch(AMBER, 1.0)], background)
    assert accent is not None
    assert _hue(accent) == pytest.approx(_hue(to_hex(AMBER)), abs=3)  # amber stays amber


def test_a_color_that_already_passes_is_not_changed() -> None:
    calm = (220, 190, 160)  # saturation 0.46 (under the cap) and passes on DARK_BG already
    assert pick_accent([Swatch(calm, 1.0)], DARK_BG) == to_hex(calm)


def test_a_grey_picture_gives_no_accent() -> None:
    palette = [Swatch((30, 30, 30), 0.5), Swatch((200, 200, 205), 0.5)]
    assert pick_accent(palette, DARK_BG) is None


def test_an_empty_palette_gives_no_accent() -> None:
    assert pick_accent([], DARK_BG) is None


def test_a_lower_minimum_can_be_asked() -> None:
    accent = pick_accent([Swatch((150, 110, 60), 1.0)], DARK_BG, minimum=AA_LARGE_TEXT)
    assert accent is not None
    assert contrast_ratio(accent, DARK_BG) >= AA_LARGE_TEXT


def test_real_palette_from_a_photo() -> None:
    # extract_palette's result for the "pier in golden fog" photo (64 px wide).
    palette = [
        Swatch((178, 157, 121), 0.33),
        Swatch((212, 208, 193), 0.23),
        Swatch((225, 191, 136), 0.23),
        Swatch((124, 112, 95), 0.14),
        Swatch((57, 49, 43), 0.07),
    ]
    assert _most_colorful(palette) == (225, 191, 136)  # the amber, not the beige or brown
    for background in (DARK_BG, LIGHT_BG):
        accent = pick_accent(palette, background)
        assert accent is not None and contrast_ratio(accent, background) >= 4.5


# ---------------- choosing and calming ----------------


def test_most_colorful_skips_tiny_spots() -> None:
    palette = [Swatch((150, 120, 90), 0.97), Swatch((255, 0, 0), 0.03)]  # bright red: 3% only
    assert _most_colorful(palette) == (150, 120, 90)


def test_most_colorful_on_a_tie_prefers_the_bigger_share() -> None:
    palette = [Swatch((200, 100, 100), 0.6), Swatch((100, 200, 100), 0.4)]
    assert _most_colorful(palette) == (200, 100, 100)


def test_colorfulness() -> None:
    assert _colorfulness((90, 90, 90)) == 0  # any grey
    assert _colorfulness((255, 0, 0)) == 1  # pure red
    assert _colorfulness((20, 10, 10)) < 0.1  # near-black counts as grey


def test_soften_lowers_only_strong_colors() -> None:
    strong = (20, 40, 230)
    assert _saturation(strong) > MAX_SATURATION
    assert _saturation(soften(strong)) == pytest.approx(MAX_SATURATION, abs=0.02)
    calm = (180, 160, 140)
    assert soften(calm) == calm


def _lightness(color: str) -> float:
    """Lightness (HSL) of a "#RRGGBB" color, from 0 to 1."""
    red, green, blue = (channel / 255 for channel in parse_hex(color))
    return colorsys.rgb_to_hls(red, green, blue)[1]


def test_on_dark_pages_a_dull_color_is_lifted_to_glow() -> None:
    olive = (114, 134, 75)  # passes on DARK_BG already, but looks muddy as a button
    accent = fit_lightness(olive, [DARK_BG], 4.5)
    assert accent is not None
    # 0.005: the hex is rounded to whole numbers, which moves lightness a hair.
    assert _lightness(accent) >= MIN_LIGHTNESS_ON_DARK - 0.005
    assert _hue(accent) == pytest.approx(_hue(to_hex(olive)), abs=3)  # still olive


def test_on_light_pages_a_near_black_color_is_lifted_too() -> None:
    dark_green = (40, 48, 26)  # lightness 0.15: almost black on beige
    accent = fit_lightness(dark_green, [LIGHT_BG], 4.5)
    assert accent is not None
    assert _lightness(accent) == pytest.approx(MIN_LIGHTNESS_ON_LIGHT, abs=0.005)
    assert contrast_ratio(accent, LIGHT_BG) >= 4.5


def test_fit_lightness_gives_none_when_nothing_can_pass() -> None:
    # Mid grey: neither white nor black reaches 21:1 on it.
    assert fit_lightness((200, 150, 100), ["#777777"], minimum=21) is None


def test_to_hex() -> None:
    assert to_hex((231, 185, 141)) == "#E7B98D"
    assert to_hex((0, 5, 255)) == "#0005FF"


def test_fit_lightness_passes_on_every_background_given() -> None:
    # Page, card and input colors of the dark theme: the lightest one is the hardest.
    backgrounds = ["#12141C", "#1A1D28", "#232736"]
    accent = fit_lightness((90, 60, 140), backgrounds, 4.5)
    assert accent is not None
    assert all(contrast_ratio(accent, background) >= 4.5 for background in backgrounds)


def test_base_accent_is_the_calmed_most_colorful_swatch() -> None:
    palette = [Swatch((128, 128, 128), 0.6), Swatch((20, 40, 230), 0.4)]
    base = base_accent(palette)
    assert base == soften((20, 40, 230))


def test_base_accent_of_a_grey_picture_is_none() -> None:
    assert base_accent([Swatch((90, 90, 90), 1.0)]) is None
