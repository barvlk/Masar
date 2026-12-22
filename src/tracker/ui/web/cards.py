"""A friend's resource, ready to draw (templates/partials/shared_card.html).

Used by a friend's page (/friends/<username>) and by "from your friends" in the library.
"""

from tracker.core.sharing import SharedResource
from tracker.ui.web import labels
from tracker.ui.web.links import host, safe_link


def shared_card(
    item: SharedResource, lang: str, source: str | None = None, copy_href: str | None = None
) -> dict:
    """What the card shows. Read only: nothing on it changes the friend's resource.

    `source` is the line saying whose it is ("From Sara"), and `copy_href` the address of
    the copy window. Both are None on the friend's own page, which already says who.
    """
    return {
        "title": item.title,
        "url": safe_link(item.url),
        "host": host(item.url),
        "rating": item.rating,
        "kind_title": labels.kind_name(item.kind, lang) if item.kind else None,
        "kind_icon": labels.RESOURCE_KIND_ICONS.get(item.kind or ""),
        "subject": item.subject,
        "source": source,
        "copy_href": copy_href,
    }
