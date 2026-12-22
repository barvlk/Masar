"""Links the user saved (or a friend shared), made safe and short to show.

Used by the library and by a friend's page.
"""

from urllib.parse import urlsplit

from tracker import config


def safe_link(url: str) -> str | None:
    """The link to put in href, or None if it shouldn't be a link at all.

    core/resources.validate_url already allows only http(s) when saving. Checking again
    here is defense in depth: an href is where "javascript:" would RUN, so whatever
    reached the database by another road (an old import, a future bug) is shown as
    plain text instead of becoming a clickable link.
    """
    if not url:
        return None
    try:
        scheme = urlsplit(url).scheme.lower()
    except ValueError:
        return None
    return url if scheme in config.ALLOWED_URL_SCHEMES else None


def host(url: str) -> str:
    """The site's name to show under the title ("youtube.com"), shorter than the link."""
    try:
        name = urlsplit(url).hostname or ""
    except ValueError:
        return ""
    return name.removeprefix("www.")
