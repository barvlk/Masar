"""Tests for algorithms/palette.py: the main colors of a picture (K-Means)."""

import pytest

from tracker.algorithms.palette import (
    Swatch,
    _distance_squared,
    _initial_centers,
    _mean,
    _nearest,
    _to_rgb,
    extract_palette,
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
