"""Tests for core/templates.py: the ready-made category templates."""

import dataclasses
import json
import re

import pytest

from tracker import config
from tracker.core import templates

EXPECTED_NAMES = [
    *["Study", "Gym", "Sleep", "Courses", "Gaming", "Outings"],  # the six from CLAUDE.md
    *["Reading", "Water", "Walking", "Period"],  # added with the categories page
]
ALL_TEMPLATES = [templates.get_template(name) for name in templates.list_templates()]


def test_all_templates_exist_in_order() -> None:
    """The six templates from CLAUDE.md, then the four added later, in display order."""
    assert templates.list_templates() == EXPECTED_NAMES


@pytest.mark.parametrize("template", ALL_TEMPLATES, ids=lambda t: t.name)
def test_every_field_has_an_allowed_type(template: templates.Category) -> None:
    """A typo like "numbr" would break validation later, so we catch it here."""
    for field in template.fields:
        assert field.type in config.FIELD_TYPES, f"{template.name}.{field.name}"


@pytest.mark.parametrize("template", ALL_TEMPLATES, ids=lambda t: t.name)
def test_field_names_are_unique_snake_case(template: templates.Category) -> None:
    """Field names are saved in entries.csv, so they must be clean, stable keys."""
    names = [field.name for field in template.fields]
    assert len(names) == len(set(names)), "duplicate field name"
    for name in names:
        assert re.fullmatch(r"[a-z][a-z0-9_]*", name), name


@pytest.mark.parametrize("template", ALL_TEMPLATES, ids=lambda t: t.name)
def test_only_number_fields_have_a_unit(template: templates.Category) -> None:
    """A unit like "minutes" only makes sense for numbers."""
    for field in template.fields:
        if field.type != "number":
            assert field.unit is None, f"{template.name}.{field.name}"


def test_every_duration_is_in_minutes() -> None:
    """Same name + same unit everywhere, so Phase 2 can compare time across categories."""
    durations = [f for t in ALL_TEMPLATES for f in t.fields if f.name == "duration"]
    assert len(durations) >= 5
    assert all(f.type == "number" and f.unit == "minutes" for f in durations)


@pytest.mark.parametrize("typed", ["Study", "study", "STUDY", "  study  "])
def test_get_template_ignores_case_and_spaces(typed: str) -> None:
    """Users shouldn't have to match the exact capitalization."""
    assert templates.get_template(typed).name == "Study"


def test_unknown_template_raises_clear_error() -> None:
    """Asking for a template that doesn't exist names it in the error."""
    with pytest.raises(ValueError, match="Unknown template: Cooking"):
        templates.get_template("Cooking")


def test_templates_cannot_be_changed() -> None:
    """frozen=True: shared templates can't be edited by accident."""
    study = templates.get_template("Study")
    with pytest.raises(dataclasses.FrozenInstanceError):
        study.name = "Hacked"  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        study.fields[0].type = "number"  # type: ignore[misc]


def test_template_converts_to_plain_dict() -> None:
    """categories.py will save templates as JSON, so asdict must give plain data."""
    sleep = dataclasses.asdict(templates.get_template("Sleep"))
    # asdict keeps tuples as tuples; json.dump writes them as lists, which is fine.
    assert sleep == {
        "name": "Sleep",
        "fields": (
            {"name": "hours", "type": "number", "unit": "hours", "label": None},
            {"name": "quality", "type": "scale", "unit": None, "label": None},
        ),
        "archived": False,
        "goal": None,
        "goal_period": "day",
        "goal_field": None,
    }
    assert json.loads(json.dumps(sleep))["fields"][0]["unit"] == "hours"


def test_templates_are_never_archived() -> None:
    """A template is a fresh category: it always starts active."""
    assert not any(t.archived for t in ALL_TEMPLATES)
