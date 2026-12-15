"""Appearance settings: theme, text size and language, and their allowed values.

They are saved in the account (core/user_settings.py) AND in one browser cookie (for the
login pages, before there is an account to read them from).
A cookie is input from the browser, so it is never trusted: every value is checked
against an allowlist or a range, and anything wrong quietly becomes the default.
That matters because some values are written into the page (a CSS variable, an
HTML attribute); a checked number can never carry HTML or CSS of its own.
"""

from collections.abc import Mapping
from dataclasses import dataclass, replace

from starlette.responses import Response

from tracker.ui.web import labels

COOKIE_NAME = "masar-appearance"
COOKIE_MAX_AGE = 60 * 60 * 24 * 365  # one year, in seconds

THEMES = ("system", "dark", "light")  # "system" follows the device's own setting
FONT_SCALES = (0.875, 1.0, 1.125)  # small, medium, large


@dataclass(frozen=True)
class Appearance:
    """One user's look. The defaults are what a new visitor sees."""

    theme: str = "system"
    font_scale: float = 1.0
    language: str = labels.DEFAULT_LANGUAGE


DEFAULT = Appearance()


def from_mapping(values: Mapping[str, str]) -> Appearance:
    """Build an Appearance from text values (a submitted form or a parsed cookie).

    Each value is checked on its own: one bad value falls back to its default
    without throwing away the others.
    """
    return Appearance(
        theme=_choice(values.get("theme"), THEMES, DEFAULT.theme),
        font_scale=_float_choice(values.get("font_scale"), FONT_SCALES, DEFAULT.font_scale),
        language=labels.clean_language(values.get("language")),
    )


def with_theme(current: Appearance, theme: str) -> Appearance:
    """Return `current` with only the theme changed (checked). Used by the sun/moon buttons."""
    return replace(current, theme=_choice(theme, THEMES, DEFAULT.theme))


def with_language(current: Appearance, language: str) -> Appearance:
    """Return `current` with only the language changed (checked). Used on the login pages."""
    return replace(current, language=labels.clean_language(language))


def set_cookie(response: Response, chosen: Appearance) -> None:
    """Save `chosen` in the browser, for a year.

    HttpOnly: page scripts never need to read it. SameSite=Lax: not sent along with
    forms posted from other sites. No Secure flag needed: it holds no secret, only
    how pages look.
    """
    response.set_cookie(
        COOKIE_NAME,
        to_cookie(chosen),
        max_age=COOKIE_MAX_AGE,
        httponly=True,
        samesite="lax",
    )


def to_cookie(appearance: Appearance) -> str:
    """Pack the settings into one cookie value: "theme:dark|font_scale:1.0|...".

    ":" and "|" are allowed in cookies as they are, while "=" or "," would make
    the browser library wrap the value in quotes.
    """
    pairs = {
        "theme": appearance.theme,
        "font_scale": appearance.font_scale,
        "language": appearance.language,
    }
    return "|".join(f"{key}:{value}" for key, value in pairs.items())


def from_cookie(cookie: str | None) -> Appearance:
    """Unpack a cookie made by to_cookie(). Missing or damaged parts become defaults."""
    if not cookie:
        return DEFAULT
    values = {}
    for part in cookie.split("|"):
        key, _, value = part.partition(":")  # partition never fails, unlike split + unpack
        values[key] = value
    return from_mapping(values)


def _choice(value: str | None, allowed: tuple[str, ...], default: str) -> str:
    """Return `value` if it is one of `allowed`, else `default`."""
    return value if value in allowed else default


def _float_choice(value: str | None, allowed: tuple[float, ...], default: float) -> float:
    """Return `value` as a float if it is exactly one of `allowed`, else `default`."""
    number = _to_float(value)
    return number if number in allowed else default


def _to_float(value: str | None) -> float | None:
    """Read a plain number, or None. "nan" and "inf" are refused: they aren't sizes."""
    if value is None:
        return None
    try:
        number = float(value)
    except ValueError:
        return None
    # nan is not equal to itself, and inf - inf is nan: this one check rejects both.
    return number if number - number == 0 else None
