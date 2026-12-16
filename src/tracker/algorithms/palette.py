"""The main colors of a picture, found with K-Means clustering.

Every pixel is a point in a 3D "color room": red, green and blue are its three
coordinates. Pixels of similar color sit close together and form clumps.
K-Means finds K clumps and returns the center (the average color) of each one,
with its share of the picture. Those are the picture's main colors.

The steps:
1. Start with K centers (see _initial_centers).
2. Send every pixel to its nearest center.
3. Move every center to the average of the pixels it got.
4. Repeat 2 and 3 until the centers stop moving (or MAX_ROUNDS is reached).

Then pick_accent turns those colors into ONE accent color the theme can use:
the most colorful one, calmed down, then made lighter or darker step by step
until it passes WCAG contrast against the page background.

Pure functions: a list of pixels in, colors out. Shrinking the picture
(a few thousand pixels are plenty) is done by the caller with Pillow, so this
file never touches images or files and is easy to test.
"""

import colorsys
from collections.abc import Sequence
from dataclasses import dataclass

from tracker.algorithms.contrast import AA_NORMAL_TEXT, RGB, contrast_ratio

DEFAULT_COLORS = 5  # fewer mixes colors into a muddy average, more gives near-duplicates
MAX_ROUNDS = 20  # K-Means usually settles in a few rounds; this is only a safety stop

# Choosing and calming the accent color.
MIN_SHARE = 0.05  # a color must cover 5% of the picture: not a tiny spot in a corner
MIN_COLORFULNESS = 0.1  # below this a color is (nearly) grey: no good as an accent
MAX_SATURATION = 0.6  # the theme's own accents are about 0.65: keep picture colors as calm
LIGHTNESS_STEP = 0.01  # small steps, so we stop at the color closest to the original
# The lowest lightness an accent may start from. Without it, a dark picture color that
# barely passes looks muddy. 0.7 on dark pages glows like the theme's amber (0.73);
# 0.3 on light pages keeps it rich, not near-black.
MIN_LIGHTNESS_ON_DARK = 0.7
MIN_LIGHTNESS_ON_LIGHT = 0.3

# While the algorithm runs, centers are averages, so they have decimals: (120.5, 30.25, 77.0).
Point = tuple[float, float, float]


@dataclass(frozen=True)
class Swatch:
    """One main color of the picture and how much of the picture it covers (0 to 1)."""

    color: RGB
    share: float


def extract_palette(
    pixels: Sequence[RGB], count: int = DEFAULT_COLORS, max_rounds: int = MAX_ROUNDS
) -> list[Swatch]:
    """Return up to `count` main colors of `pixels`, the biggest share first.

    Fewer colors come back when the picture has fewer different colors than `count`.
    An empty list of pixels gives an empty palette. The same pixels always give the
    same answer (no randomness), so the colors don't change every time a page loads.
    """
    if count < 1:
        raise ValueError("count must be at least 1")
    if not pixels:
        return []

    centers = _initial_centers(pixels, count)
    for _ in range(max_rounds):
        groups = _group_by_nearest(pixels, centers)
        # A center that got no pixels stays where it is (there is no average of nothing).
        moved = [
            _mean(group) if group else center for group, center in zip(groups, centers, strict=True)
        ]
        if moved == centers:  # nothing moved: the clumps are found
            break
        centers = moved

    groups = _group_by_nearest(pixels, centers)
    swatches = [
        Swatch(color=_to_rgb(center), share=len(group) / len(pixels))
        for center, group in zip(centers, groups, strict=True)
        if group  # an empty center is not a color of the picture
    ]
    # Biggest share first. Equal shares are ordered by color, so the order is always the same.
    swatches.sort(key=lambda swatch: (-swatch.share, swatch.color))
    return swatches


def _initial_centers(pixels: Sequence[RGB], count: int) -> list[Point]:
    """Pick the starting centers, spread out over the picture's colors ("farthest point").

    The first center is the first pixel. Each next one is the color FARTHEST from all
    the centers picked so far. Usual K-Means starts at random, which gives a slightly
    different palette on every run; this way the answer is always the same.
    """
    # Each different color once, in the order it first appears (dict keeps order).
    distinct = list(dict.fromkeys(pixels))
    if len(distinct) <= count:
        return [_to_point(color) for color in distinct]

    centers = [_to_point(distinct[0])]
    # For every color: its distance to the NEAREST center so far. Kept up to date,
    # so each new pick costs one pass over the colors instead of one pass per center.
    nearest = [_distance_squared(_to_point(color), centers[0]) for color in distinct]
    while len(centers) < count:
        farthest = max(range(len(distinct)), key=nearest.__getitem__)
        new_center = _to_point(distinct[farthest])
        centers.append(new_center)
        for index, color in enumerate(distinct):
            nearest[index] = min(nearest[index], _distance_squared(_to_point(color), new_center))
    return centers


def _group_by_nearest(pixels: Sequence[RGB], centers: list[Point]) -> list[list[RGB]]:
    """Return one list per center, holding the pixels nearest to that center."""
    groups: list[list[RGB]] = [[] for _ in centers]
    for pixel in pixels:
        groups[_nearest(_to_point(pixel), centers)].append(pixel)
    return groups


def _nearest(point: Point, centers: list[Point]) -> int:
    """Return the index of the center closest to `point` (the first one on a tie)."""
    best_index = 0
    best_distance = _distance_squared(point, centers[0])
    for index in range(1, len(centers)):
        distance = _distance_squared(point, centers[index])
        if distance < best_distance:  # "<", not "<=": on a tie the earlier center wins
            best_index, best_distance = index, distance
    return best_index


def _distance_squared(first: Point, second: Point) -> float:
    """Return the straight-line distance between two colors, squared.

    The real distance is the square root of this. We only ever COMPARE distances,
    and the bigger of two distances also has the bigger square, so the slow
    square root can be skipped.
    """
    return (first[0] - second[0]) ** 2 + (first[1] - second[1]) ** 2 + (first[2] - second[2]) ** 2


def _mean(colors: list[RGB]) -> Point:
    """Return the average color of a non-empty list (each channel averaged on its own)."""
    size = len(colors)
    return (
        sum(color[0] for color in colors) / size,
        sum(color[1] for color in colors) / size,
        sum(color[2] for color in colors) / size,
    )


def _to_point(color: RGB) -> Point:
    """Turn a 0-255 color into a point with decimals, the form the centers use."""
    return (float(color[0]), float(color[1]), float(color[2]))


def _to_rgb(point: Point) -> RGB:
    """Round a center back to a real color: whole numbers from 0 to 255."""
    red, green, blue = (min(255, max(0, round(channel))) for channel in point)
    return (red, green, blue)


# ---------------- from the palette to one accent color ----------------


def pick_accent(
    palette: Sequence[Swatch], background: str, minimum: float = AA_NORMAL_TEXT
) -> str | None:
    """Return an accent color ("#RRGGBB") taken from `palette` that is readable on `background`.

    1. Take the most colorful swatch and calm it down (base_accent).
    2. Make it lighter or darker until it reaches `minimum` contrast (fit_lightness).
    None means no color in the picture can be used; the caller keeps the theme's own accent.
    """
    base = base_accent(palette)
    if base is None:
        return None
    return fit_lightness(base, [background], minimum)


def base_accent(palette: Sequence[Swatch]) -> RGB | None:
    """Return the picture's accent before any contrast fitting, or None if all is grey.

    The most colorful swatch (_most_colorful), calmed down (soften). Saved as it is,
    so each theme (dark, light) can fit its own lighter or darker version from it.
    """
    chosen = _most_colorful(palette)
    return soften(chosen) if chosen is not None else None


def to_hex(color: RGB) -> str:
    """Turn (231, 185, 141) into "#E7B98D", the form CSS and contrast.py use."""
    red, green, blue = color
    return f"#{red:02X}{green:02X}{blue:02X}"


def _most_colorful(palette: Sequence[Swatch]) -> RGB | None:
    """Return the most colorful swatch that covers enough of the picture, or None.

    On a tie max() keeps the earlier swatch, and the palette is sorted biggest share
    first, so the color that covers more of the picture is preferred.
    """
    candidates = [
        swatch.color
        for swatch in palette
        if swatch.share >= MIN_SHARE and _colorfulness(swatch.color) >= MIN_COLORFULNESS
    ]
    if not candidates:
        return None
    return max(candidates, key=_colorfulness)


def _colorfulness(color: RGB) -> float:
    """Return how far a color is from grey: 0 for any grey, up to 1 for pure red, green or blue.

    This is the gap between the strongest and the weakest channel. HSL's own saturation
    is NOT used here: it calls a near-black like (20, 10, 10) very saturated, though
    the eye sees almost black.
    """
    return (max(color) - min(color)) / 255


def soften(color: RGB) -> RGB:
    """Lower the saturation to MAX_SATURATION if it is higher. Hue and lightness stay."""
    hue, lightness, saturation = _to_hls(color)
    return _from_hls(hue, lightness, min(saturation, MAX_SATURATION))


def fit_lightness(color: RGB, backgrounds: Sequence[str], minimum: float) -> str | None:
    """Make `color` lighter (dark backgrounds) or darker (light ones) until it passes on ALL.

    Several backgrounds, because one accent is shown on the page, on cards and on inputs:
    it must be readable on every one of them. They must all be dark or all be light;
    the first one decides the direction.

    A color darker than MIN_LIGHTNESS_ON_DARK / _ON_LIGHT is first raised to it, so the
    accent never looks muddy. Then it stops at the FIRST step that passes: the color
    closest to that start. A color that is light enough and passes doesn't change.
    Returns None if even white or black doesn't reach `minimum`.
    """
    hue, lightness, saturation = _to_hls(color)
    # Move toward whichever end (white or black) stands out more on these backgrounds.
    first = backgrounds[0]
    lighter = contrast_ratio("#FFFFFF", first) >= contrast_ratio("#000000", first)
    lightness = max(lightness, MIN_LIGHTNESS_ON_DARK if lighter else MIN_LIGHTNESS_ON_LIGHT)
    step = LIGHTNESS_STEP if lighter else -LIGHTNESS_STEP
    while 0 <= lightness <= 1:
        candidate = to_hex(_from_hls(hue, lightness, saturation))
        # Checked on the ROUNDED color, the one that will really be shown.
        if all(contrast_ratio(candidate, background) >= minimum for background in backgrounds):
            return candidate
        lightness += step
    return None


def _to_hls(color: RGB) -> tuple[float, float, float]:
    """Return (hue, lightness, saturation), each from 0 to 1.

    colorsys (Python's standard library) says "HLS", not "HSL": the same three
    numbers in a different order. Hue is a turn of the color wheel (0 red, 1/3 green, 2/3 blue).
    """
    red, green, blue = (channel / 255 for channel in color)
    return colorsys.rgb_to_hls(red, green, blue)


def _from_hls(hue: float, lightness: float, saturation: float) -> RGB:
    """Return the 0-255 color for (hue, lightness, saturation), each from 0 to 1."""
    red, green, blue = colorsys.hls_to_rgb(hue, lightness, saturation)
    return _to_rgb((red * 255, green * 255, blue * 255))
