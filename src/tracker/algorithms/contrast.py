"""Color contrast, the way WCAG 2.1 measures it.

The contrast ratio tells how easy text is to read on a background:
1:1 means the same color (unreadable), 21:1 is black on white.
WCAG AA asks for at least 4.5:1 for normal text and 3:1 for large text
and for icons or borders that carry meaning.

Pure functions: colors in, numbers out. The theme test uses them to check
every text/background pair in theme.css. fit_lightness makes any accent color
readable: ui/web/accents.py uses it for the accent colors the user can choose.
"""

import colorsys
import re
from collections.abc import Sequence

RGB = tuple[int, int, int]

AA_NORMAL_TEXT = 4.5
AA_LARGE_TEXT = 3.0  # also the minimum for icons and other meaningful shapes

_HEX_PATTERN = re.compile(r"#([0-9a-fA-F]{6})")

LIGHTNESS_STEP = 0.01  # small steps, so we stop at the color closest to the original
# The lowest lightness an accent may start from. Without it, a dark color that barely
# passes looks muddy. 0.7 on dark pages glows like the theme's amber (0.73);
# 0.3 on light pages keeps it rich, not near-black.
MIN_LIGHTNESS_ON_DARK = 0.7
MIN_LIGHTNESS_ON_LIGHT = 0.3


def parse_hex(color: str) -> RGB:
    """Turn "#E6EAF0" into (230, 234, 240). Only the 6-digit form is accepted."""
    match = _HEX_PATTERN.fullmatch(color.strip())
    if match is None:
        raise ValueError(f"Not a #RRGGBB color: {color!r}")
    digits = match.group(1)
    # Each pair of hex digits is one channel from 0 to 255: "E6" -> 230.
    return (int(digits[0:2], 16), int(digits[2:4], 16), int(digits[4:6], 16))


def relative_luminance(rgb: RGB) -> float:
    """Return how bright a color looks to the eye, from 0 (black) to 1 (white).

    Screens store colors "gamma encoded", so 128 is not half as bright as 255.
    Each channel is first turned back into real light (linear), then the three
    are mixed with weights: our eyes are most sensitive to green, least to blue.
    """
    red, green, blue = (_to_linear(channel) for channel in rgb)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast_ratio(first: str, second: str) -> float:
    """Return the WCAG contrast ratio between two "#RRGGBB" colors (1 to 21).

    The order doesn't matter: the brighter color always goes on top.
    """
    lighter, darker = sorted(
        (relative_luminance(parse_hex(first)), relative_luminance(parse_hex(second))),
        reverse=True,
    )
    # The + 0.05 stands for the glare of a real screen. It also avoids dividing by 0 for black.
    return (lighter + 0.05) / (darker + 0.05)


def passes_aa(foreground: str, background: str, minimum: float = AA_NORMAL_TEXT) -> bool:
    """Return True if the pair reaches `minimum` (4.5 for normal text by default)."""
    return contrast_ratio(foreground, background) >= minimum


def _to_linear(channel: int) -> float:
    """Undo the sRGB gamma curve for one 0-255 channel (formula from the WCAG spec)."""
    value = channel / 255
    if value <= 0.04045:
        return value / 12.92  # very dark values use a straight line
    return ((value + 0.055) / 1.055) ** 2.4


def to_hex(color: RGB) -> str:
    """Turn (231, 185, 141) into "#E7B98D", the form CSS and these functions use."""
    red, green, blue = color
    return f"#{red:02X}{green:02X}{blue:02X}"


def fit_lightness(color: RGB, backgrounds: Sequence[str], minimum: float) -> str | None:
    """Make `color` lighter (dark backgrounds) or darker (light ones) until it passes on ALL.

    Several backgrounds, because one accent is shown on the page, on cards and on inputs:
    it must be readable on every one of them. They must all be dark or all be light;
    the first one decides the direction.

    The color is described as HSL (hue, saturation, lightness) and only the lightness
    moves, so the kind of color stays: blue stays blue. A color darker than
    MIN_LIGHTNESS_ON_DARK / _ON_LIGHT is first raised to it, so it never looks muddy.
    Then it stops at the FIRST step that passes: the color closest to that start.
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
    red, green, blue = (
        min(255, max(0, round(channel * 255)))
        for channel in colorsys.hls_to_rgb(hue, lightness, saturation)
    )
    return (red, green, blue)
