"""Jinja2 setup for the web interface: one shared `templates` object for every route.

Two things live here so no route can get them wrong:
1. autoescape is ALWAYS on: any value put in a template ({{ name }}) has its
   <, >, &, " and ' turned into harmless text. That is our main XSS defense.
2. the `icon("name")` helper, which puts a Lucide SVG inline in the page.
"""

import re
from functools import cache
from pathlib import Path

from fastapi.templating import Jinja2Templates
from jinja2 import Environment, FileSystemLoader, StrictUndefined
from markupsafe import Markup

from tracker.ui.web import labels

WEB_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = WEB_DIR / "templates"
STATIC_DIR = WEB_DIR / "static"
ICONS_DIR = STATIC_DIR / "icons"

# Icon names are lowercase words joined by "-", like "book-open". Anything else
# (a "/" or "..") is refused, so a template can never read a file outside icons/.
_ICON_NAME = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
# Lucide files start with a license comment and have a fixed class; we drop both.
_SVG_COMMENT = re.compile(r"<!--.*?-->\s*", re.DOTALL)
_SVG_CLASS = re.compile(r'\s*class="[^"]*"')


@cache
def icon(name: str) -> Markup:
    """Return the Lucide icon `name` as inline SVG, ready to put in a template.

    Inline (not <img>) because only inline SVG can take the text color
    (currentColor) and the stroke width from CSS. aria-hidden: the icon is
    decoration, the text next to it is what a screen reader should say.
    Cached: each file is read once per run.
    """
    if not _ICON_NAME.fullmatch(name):
        raise ValueError(f"Bad icon name: {name!r}")
    svg = (ICONS_DIR / f"{name}.svg").read_text(encoding="utf-8")
    svg = _SVG_COMMENT.sub("", svg)
    svg = _SVG_CLASS.sub("", svg, count=1)
    svg = svg.replace("<svg", '<svg class="icon" aria-hidden="true" focusable="false"', 1)
    # Markup = "this is trusted HTML, don't escape it". Safe here ONLY because the
    # SVG is our own file from static/icons, never text typed by a user.
    return Markup(svg.strip())


def _build_environment() -> Environment:
    """Create the Jinja2 environment with our safety settings."""
    environment = Environment(
        loader=FileSystemLoader(TEMPLATES_DIR),
        autoescape=True,  # escape every {{ value }}, in every template, always
        undefined=StrictUndefined,  # a typo like {{ usrname }} raises instead of printing nothing
        trim_blocks=True,
        lstrip_blocks=True,
    )
    environment.globals["icon"] = icon
    # {{ labels.SAVE }} in any template: the Arabic text lives in labels.py, not in the HTML.
    environment.globals["labels"] = labels
    return environment


templates = Jinja2Templates(env=_build_environment())
