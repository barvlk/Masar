"""Tests for algorithms/ranking.py: order by rating, then title, unrated last."""

from dataclasses import dataclass

from tracker.algorithms.ranking import rank


@dataclass(frozen=True)
class Item:
    """A stand-in for a library resource: only what ranking needs."""

    title: str
    rating: int | None


def titles(items: list[Item]) -> list[str]:
    """Return just the titles, so expected orders are easy to read."""
    return [item.title for item in items]


def test_empty_list() -> None:
    assert rank([]) == []


def test_one_item() -> None:
    assert rank([Item("Notes", 3)]) == [Item("Notes", 3)]


def test_highest_rating_first() -> None:
    items = [Item("B", 3), Item("A", 5), Item("C", 1), Item("D", 4)]
    assert titles(rank(items)) == ["A", "D", "B", "C"]


def test_same_rating_goes_by_title() -> None:
    items = [Item("Zoology", 4), Item("Algebra", 4), Item("Math", 5)]
    assert titles(rank(items)) == ["Math", "Algebra", "Zoology"]


def test_title_order_ignores_upper_and_lower_case() -> None:
    # Plain string order puts every capital letter before every small one ("B" < "a").
    items = [Item("biology", 4), Item("Chemistry", 4), Item("algebra", 4)]
    assert titles(rank(items)) == ["algebra", "biology", "Chemistry"]


def test_unrated_come_last_sorted_by_title() -> None:
    items = [Item("New B", None), Item("Low", 1), Item("New A", None), Item("Top", 5)]
    assert titles(rank(items)) == ["Top", "Low", "New A", "New B"]


def test_all_unrated() -> None:
    items = [Item("b", None), Item("a", None)]
    assert titles(rank(items)) == ["a", "b"]


def test_arabic_titles_sort_too() -> None:
    items = [Item("رياضيات", 4), Item("أحياء", 4)]
    assert titles(rank(items)) == ["أحياء", "رياضيات"]


def test_input_list_is_not_changed() -> None:
    items = [Item("B", 1), Item("A", 5)]
    rank(items)
    assert titles(items) == ["B", "A"]


def test_returns_a_new_list() -> None:
    items = [Item("A", 5)]
    assert rank(items) is not items


def test_accepts_any_iterable() -> None:
    items = (item for item in [Item("B", 2), Item("A", 4)])
    assert titles(rank(items)) == ["A", "B"]


def test_works_with_any_object_with_title_and_rating() -> None:
    # Not a dataclass and not related to Item: only the two attributes matter.
    class Video:
        def __init__(self, title: str, rating: int | None) -> None:
            self.title = title
            self.rating = rating

    ranked = rank([Video("Intro", 2), Video("Deep dive", 5)])
    assert [video.title for video in ranked] == ["Deep dive", "Intro"]
