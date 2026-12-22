"""Jinja2 setup for the web interface: one shared `templates` object for every route.

Three things live here so no route can get them wrong:
1. autoescape is ALWAYS on: any value put in a template ({{ name }}) has its
   <, >, &, " and ' turned into harmless text. That is our main XSS defense.
2. the `icon("name")` helper, which puts a Lucide SVG inline in the page.
3. `t("key")` (the text in the page's language), the `num` filter ({{ 1234 | num }}),
   and the `bidi` filter for user text inside our sentences.
"""

import hashlib
import re
from functools import cache
from pathlib import Path
from typing import Any

from fastapi import Request
from fastapi.templating import Jinja2Templates
from jinja2 import Environment, FileSystemLoader, StrictUndefined, pass_context
from jinja2.runtime import Context
from markupsafe import Markup

from tracker import config
from tracker.core import entries, profile, user_settings
from tracker.ui.web import accents, appearance, auth, csrf, formatting, labels

WEB_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = WEB_DIR / "templates"
STATIC_DIR = WEB_DIR / "static"
ICONS_DIR = STATIC_DIR / "icons"

# A form sent back with mistakes to fix (nothing was saved): 422 "Unprocessable Content".
# ONE status for every form (sign-up, login, quick log, library, settings...), so a
# test or a tool can tell "the form came back" from "it worked" (200) by the status
# alone. HTMX doesn't swap 4xx answers by default; skeleton.html (htmx-config,
# responseHandling) tells it to swap THIS one, and still not 404, 403, 500...
FORM_ERROR_STATUS = 422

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


def static_url(path: str) -> str:
    """The link to a static file, with a fingerprint of its content.

    Example: "/static/css/theme.css?v=9dcbbf02c0".

    Browsers keep copies of CSS and JS. Without the fingerprint, a changed theme.css
    keeps the same link, and the browser may show its old copy. With it, any change
    to the file changes the link, so every browser fetches the new one.
    """
    file = (STATIC_DIR / path).resolve()
    # The path is written by us in templates, but checked anyway: never outside static/.
    if not file.is_relative_to(STATIC_DIR):
        raise ValueError(f"Not a static file: {path!r}")
    return f"/static/{path}?v={_fingerprint(file, file.stat().st_mtime_ns)}"


@cache
def _fingerprint(file: Path, _modified: int) -> str:
    """The first 10 hex characters of the file's MD5 (a label, not security).

    Cached by (file, modification time): read once, and again only when the file changes.
    """
    return hashlib.md5(file.read_bytes(), usedforsecurity=False).hexdigest()[:10]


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
    environment.globals["static"] = static_url
    # {{ t("nav.today") }} in any template: the words live in labels.py, in both languages.
    environment.globals["t"] = _translate
    environment.filters["num"] = formatting.format_number
    # {{ t("entries.title", name=title | bidi) }}: user text inside one of our sentences
    # keeps its own direction (formatting.isolate). Text alone uses <bdi> instead.
    environment.filters["bidi"] = formatting.isolate
    return environment


@pass_context
def _translate(context: Context, key: str, **params: object) -> str:
    """{{ t("key", name=...) }}: the text for `key` in the language of the page being drawn.

    pass_context gives the function the template's variables, so it reads `lang`
    (added to every page by _appearance_processor) without each template passing it.
    """
    return labels.t(key, context["lang"], **params)


def appearance_for(request: Request) -> appearance.Appearance:
    """Return this visitor's appearance settings, always checked.

    Logged in with saved choices: the account's (so they follow the user to any device).
    Otherwise: the browser cookie. Kept on `request.state`, because one page asks
    several times (the route, the language, the template) and once is enough.
    """
    if not hasattr(request.state, "appearance"):
        user = auth.session_user(request)
        saved = user_settings.get_appearance(user) if user else None
        if saved is not None:
            request.state.appearance = appearance.from_mapping(saved)
        else:
            request.state.appearance = appearance.from_cookie(
                request.cookies.get(appearance.COOKIE_NAME)
            )
    return request.state.appearance


def accents_for(request: Request) -> accents.Accents | None:
    """Return the logged-in user's accent colors, or None for the theme's own (amber).

    Every value is "#RRGGBB" made by our code (accents.py), so it is safe inside <style>.
    """
    if not hasattr(request.state, "accents"):
        user = auth.session_user(request)
        name = user_settings.get_accent(user) if user else accents.DEFAULT
        request.state.accents = accents.accents_for_choice(name)
    return request.state.accents


def lang_for(request: Request) -> str:
    """Return this visitor's language ("ar" or "en"), part of the appearance settings."""
    return appearance_for(request).language


def is_htmx(request: Request) -> bool:
    """True when HTMX sent the request (it adds the HX-Request header).

    Without HTMX (it didn't load, or scripts are off) a form is a normal POST, and the
    route answers with a redirect to the full page instead of a piece of HTML.
    """
    return request.headers.get("HX-Request") == "true"


def _appearance_processor(request: Request) -> dict[str, Any]:
    """Add the shared values to EVERY template, full pages and HTMX partials alike.

    A "context processor" runs before each render, so no route can forget it.
    skeleton.html uses them to set the language, direction, theme and text size
    before the first paint.
    """
    chosen = appearance_for(request)
    user = auth.session_user(request)  # only for showing who is logged in, never for access
    return {
        "appearance": chosen,
        "lang": chosen.language,
        "dir": labels.DIRECTIONS[chosen.language],  # "rtl" for Arabic, "ltr" for English
        # The sidebar clock shows the user's own time zone (Riyadh until they change it).
        "timezone": entries.get_timezone(user) if user else config.DEFAULT_TIMEZONE,
        "csrf_token": csrf.csrf_token(request),  # every form and HTMX request needs it
        "user": user,
        # The name we greet the user with (their chosen name, or the username).
        "display_name": profile.display_name(user) if user else None,
        # The accent color the user picked (None: the theme's own amber).
        "accents": accents_for(request),
    }


templates = Jinja2Templates(env=_build_environment(), context_processors=[_appearance_processor])
