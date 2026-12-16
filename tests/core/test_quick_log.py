"""Tests for core/quick_log.py: main field, preset buttons, remembered text."""

from datetime import date

import pytest

from tracker.core.entries import Entry
from tracker.core.quick_log import (
    last_text_values,
    main_field,
    other_fields,
    personal_presets,
    preset_values,
)
from tracker.core.templates import Category, Field, get_template

STUDY = get_template("Study")


def entry(day: int, category: str = "Study", **values: object) -> Entry:
    """A saved entry on 2026-12-<day> with the given values."""
    return Entry(f"id{day}", date(2026, 12, day), category, dict(values))


# ---------------- main_field ----------------


@pytest.mark.parametrize(
    ("template", "expected"),
    [("Study", "duration"), ("Gym", "duration"), ("Sleep", "hours"), ("Courses", "lessons")],
)
def test_templates_pick_their_first_number_field(template: str, expected: str) -> None:
    assert main_field(get_template(template)).name == expected


def test_custom_category_uses_the_first_number_in_its_own_order() -> None:
    reading = Category("Reading", (Field("title", "text"), Field("pages", "number")))
    assert main_field(reading).name == "pages"


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ((Field("note", "text"), Field("mood", "scale")), "mood"),  # no number: scale
        ((Field("note", "text"), Field("prayed", "yes/no")), "prayed"),  # then yes/no
        ((Field("note", "text"),), "note"),  # only text: text
    ],
)
def test_without_a_number_the_next_best_type_wins(fields: tuple[Field, ...], expected: str) -> None:
    assert main_field(Category("Custom", fields)).name == expected


def test_a_category_without_fields_is_an_error() -> None:
    with pytest.raises(ValueError, match="no fields"):
        main_field(Category("Empty", ()))


def test_other_fields_keep_their_order_without_the_main_one() -> None:
    assert [field.name for field in other_fields(STUDY)] == ["subject", "focus"]


# ---------------- preset_values ----------------


def test_minutes_get_session_lengths() -> None:
    assert preset_values(Field("duration", "number", "minutes")) == (15, 30, 45, 60, 90)


def test_hours_get_night_lengths() -> None:
    assert preset_values(Field("hours", "number", "hours")) == (5, 6, 7, 8, 9)


@pytest.mark.parametrize("unit", ["lessons", "pages", None])
def test_other_numbers_get_small_counts(unit: str | None) -> None:
    assert preset_values(Field("count", "number", unit)) == (1, 2, 3, 5, 10)


def test_scale_and_yes_no_list_every_answer() -> None:
    assert preset_values(Field("focus", "scale")) == (1, 2, 3, 4, 5)
    assert preset_values(Field("done", "yes/no")) == (True, False)


def test_text_has_no_presets() -> None:
    assert preset_values(Field("subject", "text")) == ()


# ---------------- last_text_values ----------------


def test_no_entries_means_nothing_to_fill() -> None:
    assert last_text_values([], STUDY) == {}


def test_newest_date_wins() -> None:
    entries = [entry(3, subject="Physics"), entry(1, subject="Math")]
    assert last_text_values(entries, STUDY) == {"subject": "Physics"}


def test_same_day_the_one_saved_last_wins() -> None:
    entries = [entry(5, subject="Math"), entry(5, subject="Chemistry")]
    assert last_text_values(entries, STUDY) == {"subject": "Chemistry"}


def test_a_newer_entry_without_the_field_does_not_erase_it() -> None:
    """Today's entry skipped the subject: we still remember yesterday's."""
    entries = [entry(1, subject="Math", duration=30.0), entry(2, duration=45.0)]
    assert last_text_values(entries, STUDY) == {"subject": "Math"}


def test_numbers_and_scores_are_not_remembered() -> None:
    """A duration or a score is a new answer each time, so it is never pre-filled."""
    entries = [entry(1, subject="Math", duration=30.0, focus=4, goal_met=True)]
    assert last_text_values(entries, STUDY) == {"subject": "Math"}


def test_other_categories_are_ignored() -> None:
    entries = [entry(1, subject="Math"), entry(2, category="Gym", workout="Legs")]
    assert last_text_values(entries, STUDY) == {"subject": "Math"}


# ---------------- personal_presets: buttons from the user's own entries ----------------

DURATION = Field("duration", "number", "minutes")


def sessions(*minutes: float) -> list[Entry]:
    """Study entries with these durations (dates don't matter here)."""
    return [entry(1, duration=float(m)) for m in minutes]


def test_short_history_keeps_the_usual_buttons() -> None:
    assert personal_presets(DURATION, sessions(40, 40, 40, 40)) == (15, 30, 45, 60, 90)


def test_the_values_i_log_most_become_buttons() -> None:
    history = sessions(40, 40, 40, 25, 25, 50, 120, 120, 120, 120, 75)
    assert personal_presets(DURATION, history) == (25, 40, 50, 75, 120)


def test_few_different_values_are_filled_from_the_usual_buttons() -> None:
    """Always 40 minutes: 40 is a button, and four usual ones fill the rest."""
    presets = personal_presets(DURATION, sessions(40, 40, 40, 40, 40))
    assert presets == (15, 30, 40, 45, 60)


def test_fractions_stay_fractions() -> None:
    hours = Field("hours", "number", "hours")
    history = [entry(1, hours=h) for h in (7.5, 7.5, 7.5, 8.0, 6.5)]
    assert personal_presets(hours, history) == (5, 6, 6.5, 7.5, 8)


def test_other_field_types_keep_their_buttons() -> None:
    focus = Field("focus", "scale")
    assert personal_presets(focus, [entry(1, focus=4)] * 10) == (1, 2, 3, 4, 5)


def test_entries_without_the_field_are_ignored() -> None:
    history = [entry(1, subject="رياضيات")] * 10
    assert personal_presets(DURATION, history) == (15, 30, 45, 60, 90)


def test_old_values_the_rules_refuse_never_become_buttons() -> None:
    """Old 0-minute (or 2000-minute) entries from before the limits: no button for them."""
    history = sessions(0, 0, 0, 0, 0, 2000, 2000, 40, 40, 40, 40, 40)
    presets = personal_presets(DURATION, history)
    assert 0 not in presets
    assert 2000 not in presets
    assert 40 in presets
