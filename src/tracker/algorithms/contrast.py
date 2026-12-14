"""Color contrast, the way WCAG 2.1 measures it.

The contrast ratio tells how easy text is to read on a background:
1:1 means the same color (unreadable), 21:1 is black on white.
WCAG AA asks for at least 4.5:1 for normal text and 3:1 for large text
and for icons or borders that carry meaning.

Pure functions: colors in, numbers out. The theme test uses them to check
every text/background pair in theme.css, and palette.py (step D7) will use
them to fix colors taken from a background picture.
"""

import re

RGB = tuple[int, int, int]

AA_NORMAL_TEXT = 4.5
AA_LARGE_TEXT = 3.0  # also the minimum for icons and other meaningful shapes

_HEX_PATTERN = re.compile(r"#([0-9a-fA-F]{6})")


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
