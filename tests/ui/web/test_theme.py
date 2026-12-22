"""Tests for static/css/theme.css: every text/background pair passes WCAG AA, in both themes.

The test reads the real CSS file, so changing a color in theme.css re-runs the check.
Nobody has to remember to test contrast by hand.
"""

import re

import pytest

from tracker.algorithms.contrast import AA_LARGE_TEXT, AA_NORMAL_TEXT, contrast_ratio
from tracker.ui.web.templating import STATIC_DIR

THEME_CSS = (STATIC_DIR / "css" / "theme.css").read_text(encoding="utf-8")
COMPONENTS_CSS = (STATIC_DIR / "css" / "components.css").read_text(encoding="utf-8")

# The selector that opens each theme's color block in theme.css.
THEME_SELECTORS = {
    "dark": ':root,\n:root[data-theme="dark"] {',
    "light": ':root[data-theme="light"] {',
}

# (text color, background, minimum). 4.5 for text, 3 for icons (WCAG 1.4.11).
PAIRS = [
    *[("text", bg, AA_NORMAL_TEXT) for bg in ("bg", "surface", "surface-2", "accent-soft")],
    *[("text-muted", bg, AA_NORMAL_TEXT) for bg in ("bg", "surface", "surface-2")],
    *[("accent-text", bg, AA_NORMAL_TEXT) for bg in ("bg", "surface", "surface-2")],
    ("on-accent", "accent", AA_NORMAL_TEXT),  # the label on a primary button
    ("bg", "danger", AA_NORMAL_TEXT),  # the label on a "delete for good" button
    ("danger", "surface", AA_NORMAL_TEXT),
    ("success", "surface", AA_LARGE_TEXT),  # used for the toast's check icon
    ("accent-text", "accent-soft", AA_LARGE_TEXT),  # selected nav icon
]


def theme_colors(theme: str) -> dict[str, str]:
    """Return {"bg": "#131B28", ...}: the #RRGGBB variables of one theme block."""
    start = THEME_CSS.index(THEME_SELECTORS[theme])
    block = THEME_CSS[start : THEME_CSS.index("}", start)]
    return dict(re.findall(r"--([\w-]+):\s*(#[0-9A-Fa-f]{6})\s*;", block))


@pytest.mark.parametrize("theme", ["dark", "light"])
@pytest.mark.parametrize(("foreground", "background", "minimum"), PAIRS)
def test_pair_passes_aa(theme: str, foreground: str, background: str, minimum: float) -> None:
    colors = theme_colors(theme)
    ratio = contrast_ratio(colors[foreground], colors[background])
    assert ratio >= minimum, f"{theme}: --{foreground} on --{background} is {ratio:.2f}:1"


def test_both_themes_define_the_same_colors() -> None:
    """A color missing in one theme would silently fall back to the other theme's value."""
    assert theme_colors("dark").keys() == theme_colors("light").keys()


def test_dark_theme_is_ink_and_warm_white() -> None:
    """Ink, not pure black; warm off-white, not pure white (CLAUDE.md, visual identity)."""
    colors = theme_colors("dark")
    assert colors["bg"] == "#12141C"
    assert colors["text"] == "#E8E4DC"
    assert colors["bg"] != "#000000" and colors["text"] != "#FFFFFF"


def test_components_have_no_raw_colors() -> None:
    """Every color in components.css must come from a theme variable."""
    assert re.findall(r"#[0-9A-Fa-f]{3,8}\b", COMPONENTS_CSS) == []


def test_base_text_is_at_least_16px() -> None:
    """--text-base is 1rem (16px) and --font-scale starts at 1."""
    assert "--text-base: 1rem;" in THEME_CSS
    assert "--font-scale: 1;" in THEME_CSS


def test_motion_is_between_150_and_250_ms() -> None:
    speeds = [int(ms) for ms in re.findall(r"--motion-\w+:\s*(\d+)ms", THEME_CSS)]
    normal = [ms for ms in speeds if ms != 0]  # 0 is the reduced-motion override
    assert normal and all(150 <= ms <= 250 for ms in normal)


def test_reduced_motion_is_respected() -> None:
    assert "@media (prefers-reduced-motion: reduce)" in THEME_CSS


def test_no_second_copy_of_the_theme_in_local_storage() -> None:
    """Task 4.6: "masar-theme" in localStorage said "light" while the account said dark.
    It was left by code removed long ago; the theme now comes only from the server
    (<html data-theme>, before the first paint), and app.js clears the old copy."""
    app_js = (STATIC_DIR / "js" / "app.js").read_text(encoding="utf-8")
    init_js = (STATIC_DIR / "js" / "theme-init.js").read_text(encoding="utf-8")
    assert 'localStorage.removeItem("masar-theme")' in app_js
    assert "localStorage" not in init_js
