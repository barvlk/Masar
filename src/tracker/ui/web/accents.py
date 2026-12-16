"""One base color in, the theme's accent colors out, for the dark AND the light theme.

theme.css gives each theme three accent colors:
- --accent: the fill of a primary button (its label is --on-accent);
- --accent-text: the accent used AS text or an icon, on the page, cards and inputs;
- --accent-soft: the faint glow behind the selected item (normal text sits on it).

When the user takes the accent from their background (or picks one), these three are
replaced and everything else in the theme stays. Every color made here passes the same
contrast pairs that tests/ui/web/test_theme.py checks for theme.css itself.
"""

from dataclasses import dataclass
from functools import lru_cache

from tracker.algorithms.contrast import (
    AA_LARGE_TEXT,
    AA_NORMAL_TEXT,
    RGB,
    contrast_ratio,
    parse_hex,
)
from tracker.algorithms.palette import fit_lightness, to_hex

# The theme.css colors each accent must stand out against
# (tests/ui/web/test_accents.py checks they are the same as in the file).
THEME_COLORS: dict[str, dict[str, str]] = {
    "dark": {
        "bg": "#12141C",
        "surface": "#1A1D28",
        "surface-2": "#232736",
        "text": "#E8E4DC",
        "on-accent": "#12141C",
    },
    "light": {
        "bg": "#F4EEE4",
        "surface": "#FBF8F3",
        "surface-2": "#EDE5D8",
        "text": "#1C2738",
        "on-accent": "#1C2738",
    },
}
# How much of the accent goes into the soft glow (the rest is the page color).
# The same amounts as the theme's own: amber -> #2E2A26 on ink, peach -> #F3DFD2 on beige.
SOFT_MIX = {"dark": 0.13, "light": 0.35}
SOFT_STEP = 0.01


@dataclass(frozen=True)
class ThemeAccent:
    """The three accent colors of one theme, each "#RRGGBB"."""

    accent: str
    accent_text: str
    accent_soft: str


@dataclass(frozen=True)
class Accents:
    """The accent colors for both themes."""

    dark: ThemeAccent
    light: ThemeAccent


@lru_cache(maxsize=256)
def accents_from(base: str) -> Accents | None:
    """Return both themes' accents made from the base color "#RRGGBB", or None.

    None only if no lighter or darker version of it can pass (practically never).
    Cached: the same base always gives the same colors, and every page asks.
    """
    color = parse_hex(base)
    dark = _for_theme(color, "dark")
    light = _for_theme(color, "light")
    if dark is None or light is None:
        return None
    return Accents(dark=dark, light=light)


def _for_theme(base: RGB, theme: str) -> ThemeAccent | None:
    """Fit the base color to one theme: the fill, the text color, then the soft glow."""
    colors = THEME_COLORS[theme]
    # As text, the accent is shown on the page, on cards and on inputs: all three must pass.
    pages = [colors["bg"], colors["surface"], colors["surface-2"]]
    accent_text = fit_lightness(base, pages, AA_NORMAL_TEXT)
    # As a button fill, its label (--on-accent) must be readable on it.
    accent = fit_lightness(base, [colors["on-accent"]], AA_NORMAL_TEXT)
    if accent_text is None or accent is None:
        return None
    return ThemeAccent(accent, accent_text, _soft(accent, accent_text, theme))


def _soft(accent: str, accent_text: str, theme: str) -> str:
    """A faint mix of the accent into the page color that text and icons still pass on.

    Starts at the theme's own mix (SOFT_MIX) and fades it toward the plain page color
    until normal text passes (4.5:1) and the accent icon passes (3:1). The plain page
    color always passes both, so this always ends.
    """
    colors = THEME_COLORS[theme]
    page = parse_hex(colors["bg"])
    share = SOFT_MIX[theme]
    while True:
        soft = to_hex(_mix(parse_hex(accent), page, share))
        if share <= 0 or (
            contrast_ratio(colors["text"], soft) >= AA_NORMAL_TEXT
            and contrast_ratio(accent_text, soft) >= AA_LARGE_TEXT
        ):
            return soft
        share = max(0.0, share - SOFT_STEP)


def _mix(first: RGB, second: RGB, share: float) -> RGB:
    """`share` of `first` and the rest of `second`, channel by channel (0.13 = 13%)."""
    red, green, blue = (
        round(a * share + b * (1 - share)) for a, b in zip(first, second, strict=True)
    )
    return (red, green, blue)
