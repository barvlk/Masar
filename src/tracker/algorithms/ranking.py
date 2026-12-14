"""Ranking: order library resources from best rated to least.

This module never imports the real Resource class (core/resources.py).
It works with ANY object that has a `title` and a `rating`: that is what
the Rated protocol below describes ("duck typing": if it has the right
attributes, it fits). So algorithms/ still does not depend on core/.
"""

from collections.abc import Iterable
from typing import Protocol, TypeVar


class Rated(Protocol):
    """Anything with a title and a rating from 1 to 5 (None = not rated yet)."""

    # Read-only properties: a frozen dataclass (which can't be changed) still fits.
    @property
    def title(self) -> str: ...

    @property
    def rating(self) -> int | None: ...


# T is "some type that fits Rated". rank returns the same type it was given,
# so a list of Resource goes in and a list of Resource comes out.
T = TypeVar("T", bound=Rated)


def rank(resources: Iterable[T]) -> list[T]:
    """Return a new list: highest rating first, then by title; unrated ones last.

    The input is not changed.
    """
    # sorted (not list.sort) builds a new list, so the caller's list stays as it was.
    return sorted(resources, key=_sort_key)


def _sort_key(resource: Rated) -> tuple[bool, int, str]:
    """Build the value Python compares when sorting.

    Tuples are compared item by item; the next item only matters on a tie:
    1. unrated? False sorts before True, so rated resources come first;
    2. -rating: 5 becomes -5, which sorts before -4, so the highest comes first;
    3. title.casefold(): ties go A to Z, ignoring upper/lower case.
    We don't use reverse=True: it would flip the titles to Z-A too.
    """
    unrated = resource.rating is None
    # Unrated items all tie on item 2 (0); item 1 already puts them last.
    rating = 0 if resource.rating is None else resource.rating
    return (unrated, -rating, resource.title.casefold())
