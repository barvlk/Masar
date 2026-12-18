"""Tests for core/units.py: a unit's limit, whether it is time, and its goal example."""

import pytest

from tracker import config
from tracker.core import templates, units


@pytest.mark.parametrize(
    ("typed", "key"),
    [
        ("hours", "hours"),
        (" Hours ", "hours"),
        ("ساعات", "hours"),
        ("ساعة", "hours"),
        ("دقايق", "minutes"),
        ("MIN", "minutes"),
        ("صفحات", "pages"),
        ("km", None),
        ("", None),
        (None, None),
    ],
)
def test_unit_key(typed: str | None, key: str | None) -> None:
    assert units.unit_key(typed) == key


def test_limits_come_from_config() -> None:
    assert units.max_for("hours") == 24
    assert units.max_for("دقائق") == 1440
    assert units.max_for("km") == config.NUMBER_MAX  # unknown: the general ceiling
    assert units.max_for(None) == config.NUMBER_MAX


def test_only_hours_and_minutes_are_time() -> None:
    assert units.is_time("hours") and units.is_time("دقيقة")
    assert not units.is_time("cups")
    assert not units.is_time(None)


def test_goal_examples_fit_under_their_limit() -> None:
    for key in config.UNIT_MAX:
        example = units.goal_example(key)
        assert example is not None
        assert 0 < example <= units.max_for(key)
    assert units.goal_example("km") is None


def test_every_template_unit_is_known() -> None:
    """A template with a unit we forgot would silently get the 1,000,000 ceiling."""
    for name in templates.list_templates():
        for field in templates.get_template(name).fields:
            if field.unit is not None:
                assert units.unit_key(field.unit) is not None, field


@pytest.mark.parametrize(
    ("number", "unit", "ok"),
    [
        (0, "hours", False),
        (0.5, "hours", True),
        (24, "hours", True),
        (25, "hours", False),
        (0, "cups", False),
        (0, "سجارة", True),
        (0, None, True),
        (-1, "cups", False),
    ],
)
def test_in_range(number: float, unit: str | None, ok: bool) -> None:
    assert units.in_range(number, unit) is ok
