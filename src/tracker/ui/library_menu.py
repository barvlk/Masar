"""CLI screens for the library: browse, add, rate and delete resources.

The rules (http(s) links only, title and note length, rating 1-5) live in
core/resources.py; this module asks, re-asks a wrong answer at once, and shows.
"""

from collections.abc import Callable

from tracker.core import categories, resources
from tracker.core.resources import Resource, ResourceError
from tracker.ui import texts
from tracker.ui.console import Console
from tracker.ui.prompts import ask_yes_no, choose


def library_menu(console: Console, username: str) -> None:
    """Show the library menu until the user goes back."""
    options = [texts.BROWSE, texts.ADD_RESOURCE, texts.RATE_RESOURCE, texts.DELETE_RESOURCE]
    actions = [browse, add_resource, rate_resource, delete_resource]
    while True:
        choice = choose(console, texts.LIBRARY_TITLE, options)
        if choice is None:
            return
        actions[choice](console, username)


def browse(console: Console, username: str) -> None:
    """Pick all categories or one, then show its resources, best rated first."""
    names = [c.name for c in categories.list_categories(username)]
    choice = choose(console, texts.WHICH_LIBRARY, [texts.ALL_CATEGORIES, *names])
    if choice is None:
        return
    category = None if choice == 0 else names[choice - 1]
    found = resources.list_resources(username, category)
    if not found:
        console.show(texts.NO_RESOURCES)
        return
    for number, resource in enumerate(found, start=1):
        for line in describe_resource(resource, number):
            console.show(line)


def add_resource(console: Console, username: str) -> None:
    """Pick a category, then ask each detail; a wrong answer is asked again at once."""
    active = categories.list_categories(username)
    if not active:
        console.show(texts.NO_CATEGORIES)
        return
    choice = choose(console, texts.WHICH_CATEGORY, [c.name for c in active])
    if choice is None:
        return

    title = _ask_until_valid(console, texts.RESOURCE_TITLE, resources.clean_title)
    url = _ask_until_valid(console, texts.RESOURCE_URL, resources.validate_url)
    rating = _ask_until_valid(console, texts.RESOURCE_RATING, resources.parse_rating)
    note = _ask_until_valid(console, texts.RESOURCE_NOTE, resources.clean_note)
    # add_resource checks everything again: the UI check is for comfort, not safety.
    resources.add_resource(username, active[choice].name, title, url, rating, note)
    console.show(texts.SAVED)


def rate_resource(console: Console, username: str) -> None:
    """Pick a resource and give it a new rating (Enter removes the rating)."""
    resource = _choose_resource(console, username)
    if resource is None:
        return
    rating = _ask_until_valid(console, texts.NEW_RATING, resources.parse_rating)
    resources.rate_resource(username, resource.resource_id, rating)
    console.show(texts.SAVED)


def delete_resource(console: Console, username: str) -> None:
    """Pick a resource and delete it after a yes."""
    resource = _choose_resource(console, username)
    if resource is None:
        return
    if ask_yes_no(console, texts.CONFIRM_DELETE_RESOURCE.format(title=resource.title)):
        # core deletes only archived resources (the web archives first, deletes second).
        # Here the "yes" above IS that second step, so archive, then delete.
        resources.archive_resource(username, resource.resource_id)
        resources.delete_resource(username, resource.resource_id)
        console.show(texts.DELETED)


def describe_resource(resource: Resource, number: int) -> list[str]:
    """The lines for one resource: number, rating, title and category, then link and note."""
    lines = [
        texts.RESOURCE_LINE.format(
            number=number,
            rating=_rating_text(resource.rating),
            title=resource.title,
            category=resource.category,
        )
    ]
    # Only show the link and note lines when there is something in them.
    lines += [
        texts.RESOURCE_DETAIL.format(text=text) for text in (resource.url, resource.note) if text
    ]
    return lines


# ---------------- helpers ----------------


def _choose_resource(console: Console, username: str) -> Resource | None:
    """Show every active resource as one line and return the picked one (None = back)."""
    found = resources.list_resources(username)
    if not found:
        console.show(texts.NO_RESOURCES)
        return None
    options = [
        texts.RESOURCE_OPTION.format(
            rating=_rating_text(r.rating), title=r.title, category=r.category
        )
        for r in found
    ]
    choice = choose(console, texts.WHICH_RESOURCE, options)
    return None if choice is None else found[choice]


def _ask_until_valid(console: Console, prompt: str, check: Callable[[str], object]) -> str:
    """Ask until `check` accepts the answer (it raises ResourceError otherwise).

    Return what was typed: the core function cleans it again when saving.
    """
    while True:
        raw = console.ask(prompt)
        try:
            check(raw)
        except ResourceError as error:
            console.show(str(error))
            continue
        return raw


def _rating_text(rating: int | None) -> str:
    """ "4/5", or "not rated" """
    return texts.NOT_RATED if rating is None else texts.RATING_OF_5.format(rating=rating)
