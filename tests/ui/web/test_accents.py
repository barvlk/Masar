"""Tests for ui/web/accents.py: amber or one of 8 calm colors, fitted to both themes."""

import colorsys
import re

import pytest

from tracker.algorithms.contrast import (
    AA_LARGE_TEXT,
    AA_NORMAL_TEXT,
    contrast_ratio,
    parse_hex,
    to_hex,
)
from tracker.storage import database
from tracker.ui.web import accents
from tracker.ui.web.accents import THEME_COLORS, ThemeAccent, accents_from
from tracker.ui.web.templating import STATIC_DIR

THEME_CSS = (STATIC_DIR / "css" / "theme.css").read_text(encoding="utf-8")
THEME_SELECTORS = {
    "dark": ':root,\n:root[data-theme="dark"] {',
    "light": ':root[data-theme="light"] {',
}


def css_colors(theme: str) -> dict[str, str]:
    """The #RRGGBB variables of one theme block in the real theme.css."""
    start = THEME_CSS.index(THEME_SELECTORS[theme])
    block = THEME_CSS[start : THEME_CSS.index("}", start)]
    return {
        name: value.upper() for name, value in re.findall(r"--([\w-]+):\s*(#[0-9A-Fa-f]{6})", block)
    }


def wheel() -> list[str]:
    """Base colors all around the color wheel: 24 hues x dark/mid/light x calm/strong."""
    colors = []
    for step in range(24):
        for lightness in (0.2, 0.5, 0.8):
            for saturation in (0.3, 1.0):
                red, green, blue = colorsys.hls_to_rgb(step / 24, lightness, saturation)
                colors.append(to_hex((round(red * 255), round(green * 255), round(blue * 255))))
    return colors


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_theme_colors_are_the_same_as_in_theme_css(theme: str) -> None:
    """If someone changes theme.css, this file must follow, or the contrast checks lie."""
    in_css = css_colors(theme)
    for name, value in THEME_COLORS[theme].items():
        assert in_css[name] == value, f"{theme}: --{name}"


def assert_passes_every_pair(made: accents.Accents) -> None:
    """The same pairs tests/ui/web/test_theme.py checks for theme.css itself."""
    for theme, accent in (("dark", made.dark), ("light", made.light)):
        colors = THEME_COLORS[theme]
        for page in ("bg", "surface", "surface-2"):
            assert contrast_ratio(accent.accent_text, colors[page]) >= AA_NORMAL_TEXT
        assert contrast_ratio(colors["on-accent"], accent.accent) >= AA_NORMAL_TEXT
        assert contrast_ratio(colors["text"], accent.accent_soft) >= AA_NORMAL_TEXT
        assert contrast_ratio(accent.accent_text, accent.accent_soft) >= AA_LARGE_TEXT


@pytest.mark.parametrize("base", wheel())
def test_every_color_passes_every_theme_pair(base: str) -> None:
    """Not only our 8: ANY base color works, so changing a choice later is safe."""
    made = accents_from(base)
    assert made is not None
    assert_passes_every_pair(made)


# ---------------- the 9 choices ----------------


def test_the_names_are_the_ones_the_database_accepts() -> None:
    """accents.py and the CHECK in database.py must list the same names."""
    assert accents.NAMES == database.ACCENT_NAMES
    assert accents.NAMES[0] == accents.DEFAULT == "amber"
    assert len(accents.CHOICES) == 8


@pytest.mark.parametrize("name", list(accents.CHOICES))
def test_each_choice_passes_every_pair(name: str) -> None:
    made = accents.accents_for_choice(name)
    assert made is not None
    assert_passes_every_pair(made)


def test_the_choices_look_different_from_each_other() -> None:
    """8 different colors on screen, not two that look the same."""
    fills = [accents.accents_for_choice(name).dark.accent for name in accents.CHOICES]  # type: ignore[union-attr]
    assert len(set(fills)) == len(fills)


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_amber_is_the_theme_s_own_colors(theme: str) -> None:
    """The amber swatch shows exactly what theme.css draws when nothing is replaced."""
    own = getattr(accents.THEME_OWN, theme)
    in_css = css_colors(theme)
    assert (own.accent, own.accent_text, own.accent_soft) == (
        in_css["accent"],
        in_css["accent-text"],
        in_css["accent-soft"],
    )


@pytest.mark.parametrize("name", ["amber", "", "gold", "#FF0000", "BLUE"])
def test_amber_or_an_unknown_name_replaces_nothing(name: str) -> None:
    assert accents.accents_for_choice(name) is None


def _hue(color: str) -> float:
    red, green, blue = (channel / 255 for channel in parse_hex(color))
    return colorsys.rgb_to_hls(red, green, blue)[0] * 360


@pytest.mark.parametrize("base", ["#5283AF", "#728648", "#B04A4A"])
def test_the_kind_of_color_stays(base: str) -> None:
    """Blue stays blue in every version: only lightness changes."""
    made = accents_from(base)
    assert made is not None
    for accent in (made.dark, made.light):
        for color in (accent.accent, accent.accent_text):
            assert _hue(color) == pytest.approx(_hue(base), abs=4)


def test_the_theme_s_own_amber_comes_back_unchanged_on_dark() -> None:
    made = accents_from("#E7B98D")
    assert made is not None
    assert made.dark.accent == "#E7B98D"


def test_light_theme_text_is_darker_than_its_button_fill() -> None:
    made = accents_from("#5283AF")
    assert made is not None
    assert sum(parse_hex(made.light.accent_text)) < sum(parse_hex(made.light.accent))


def test_every_value_is_a_hex_color() -> None:
    """The values go straight into <style>: they must be #RRGGBB and nothing else."""
    made = accents_from("#5283AF")
    assert made is not None
    for accent in (made.dark, made.light):
        for value in (accent.accent, accent.accent_text, accent.accent_soft):
            assert re.fullmatch(r"#[0-9A-F]{6}", value)


def test_same_base_same_colors() -> None:
    assert accents_from("#5283AF") == accents_from("#5283AF")
    assert isinstance(accents_from("#5283AF").dark, ThemeAccent)  # type: ignore[union-attr]


def test_a_bad_base_is_refused() -> None:
    with pytest.raises(ValueError, match="RRGGBB"):
        accents_from("red")
