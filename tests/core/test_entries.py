"""Tests for core/entries.py: logging, listing, editing and deleting entries.

conftest.py points the data folder at a temporary folder for every test.
"""

import re
from datetime import UTC, date, datetime, timedelta

import pytest
from support.old_study import add_study_with_yes_no

from tracker.auth import accounts
from tracker.core import categories, entries
from tracker.core.categories import CategoryError
from tracker.core.entries import EntryError
from tracker.storage import file_storage

# 21:30 in London (UTC) on Dec 14 is already 00:30 on Dec 15 in Riyadh (UTC+3).
NOW = datetime(2026, 12, 14, 21, 30, tzinfo=UTC)
RIYADH_TODAY = date(2026, 12, 15)


@pytest.fixture(autouse=True)
def ali_categories() -> None:
    """Every test starts with user 'ali' having the Study and Sleep templates."""
    add_study_with_yes_no("ali")  # Study with its yes/no field, see tests/support
    categories.add_template("ali", "Sleep")


def add_study(minutes: str = "45", **extra: str) -> entries.Entry:
    """Log a Study entry for ali with a duration and any other fields given."""
    return entries.add_entry("ali", "Study", {"duration": minutes, **extra}, now=NOW)


# ---------------- time zone and today ----------------


def test_default_time_zone_is_riyadh() -> None:
    """With nothing set, the user's time zone is Asia/Riyadh."""
    assert entries.get_timezone("ali") == "Asia/Riyadh"


def test_today_depends_on_the_users_time_zone() -> None:
    """The same moment is Dec 15 in Riyadh but still Dec 14 in London."""
    assert entries.today("ali", now=NOW) == RIYADH_TODAY
    accounts.create_account("ali", "MySecret123")  # the zone is saved on the account
    entries.set_timezone("ali", "Europe/London")
    assert entries.today("ali", now=NOW) == date(2026, 12, 14)


def test_set_timezone_keeps_the_categories() -> None:
    """Changing the time zone must not touch the user's paths."""
    accounts.create_account("ali", "MySecret123")
    entries.set_timezone("ali", "Europe/London")
    assert entries.get_timezone("ali") == "Europe/London"
    assert [c.name for c in categories.list_categories("ali")] == ["Study", "Sleep"]


def test_time_zones_are_kept_apart() -> None:
    """ali's zone is saved on ali's row only."""
    accounts.create_account("ali", "MySecret123")
    accounts.create_account("sara", "HerSecret123")
    entries.set_timezone("ali", "Europe/London")
    assert entries.get_timezone("sara") == "Asia/Riyadh"


def test_no_time_zone_for_a_missing_account() -> None:
    """Nothing is saved for a name with no account."""
    with pytest.raises(LookupError):
        entries.set_timezone("ghost", "Europe/London")


@pytest.mark.parametrize("bad", ["Mars/Base", "Riyadh", "../etc", ""])
def test_unknown_time_zone_is_refused(bad: str) -> None:
    """Only real time zone names are saved."""
    with pytest.raises(EntryError, match="Unknown time zone"):
        entries.set_timezone("ali", bad)


# ---------------- add ----------------


def test_added_entry_comes_back_with_the_right_types() -> None:
    """Saved as text in the CSV, read back as float / int / bool / str."""
    added = add_study("45", focus="4", goal_met="yes", subject=" Calculus ")
    [loaded] = entries.list_entries("ali")
    assert loaded == added
    assert loaded.values == {"subject": "Calculus", "duration": 45.0, "focus": 4, "goal_met": True}
    assert loaded.date == RIYADH_TODAY


def test_csv_stores_clean_text_in_long_format() -> None:
    """One row per filled field; 45.0 -> "45", True -> "yes"."""
    entry = add_study("45", goal_met="y")
    path = file_storage.user_file("ali", entries.ENTRIES_FILENAME)
    rows = file_storage.read_csv(path, ("entry_id", "date", "category", "field", "value"))
    assert [(r["field"], r["value"]) for r in rows] == [("duration", "45"), ("goal_met", "yes")]
    assert {r["entry_id"] for r in rows} == {entry.entry_id}


def test_skipped_fields_are_not_saved() -> None:
    """Empty answers are skipped; only filled fields get a row."""
    entry = add_study("30", focus="", subject="   ")
    assert entry.values == {"duration": 30.0}


def test_entry_with_nothing_filled_is_refused() -> None:
    """At least one field must have a value."""
    with pytest.raises(EntryError, match="at least one field"):
        entries.add_entry("ali", "Study", {"duration": "", "focus": " "}, now=NOW)


def test_wrong_value_names_the_field_and_saves_nothing() -> None:
    """A bad answer says which field it was, and nothing reaches the file."""
    with pytest.raises(EntryError, match="focus: Enter a whole number"):
        add_study("45", focus="9")
    assert entries.list_entries("ali") == []


def test_field_not_in_the_category_is_a_bug() -> None:
    """The UI builds field names from the category, so an unknown one is our bug."""
    with pytest.raises(ValueError, match="has no field"):
        entries.add_entry("ali", "Study", {"hours": "7"}, now=NOW)


def test_category_the_user_does_not_have_is_refused() -> None:
    """You can only log into your own categories."""
    with pytest.raises(CategoryError):
        entries.add_entry("ali", "Gym", {"duration": "60"}, now=NOW)


def test_past_date_is_allowed() -> None:
    """Forgot to log yesterday? That's fine."""
    yesterday = RIYADH_TODAY - timedelta(days=1)
    entry = entries.add_entry("ali", "Sleep", {"hours": "7"}, entry_date=yesterday, now=NOW)
    assert entry.date == yesterday


def test_future_date_is_refused() -> None:
    """Tomorrow (in the user's time zone) can't be logged yet."""
    tomorrow = RIYADH_TODAY + timedelta(days=1)
    with pytest.raises(EntryError, match="future date"):
        entries.add_entry("ali", "Sleep", {"hours": "7"}, entry_date=tomorrow, now=NOW)


def test_many_entries_per_category_per_day_are_allowed() -> None:
    """Studying in the morning and again at night gives two separate entries."""
    first = add_study("30")
    second = add_study("60")
    assert first.entry_id != second.entry_id
    assert len(entries.list_entries("ali", "Study")) == 2


# ---------------- list ----------------


def test_list_is_newest_first_and_can_filter_by_category() -> None:
    """Newest date first; within the same date, the most recently added first."""
    old = entries.add_entry(
        "ali", "Sleep", {"hours": "6"}, entry_date=RIYADH_TODAY - timedelta(days=2), now=NOW
    )
    morning = add_study("30")
    night = entries.add_entry("ali", "Sleep", {"hours": "8"}, now=NOW)

    assert [e.entry_id for e in entries.list_entries("ali")] == [
        night.entry_id,
        morning.entry_id,
        old.entry_id,
    ]
    assert [e.entry_id for e in entries.list_entries("ali", " sleep ")] == [
        night.entry_id,
        old.entry_id,
    ]


# ---------------- data isolation ----------------


def test_users_cannot_see_or_change_each_others_entries() -> None:
    """sara's file doesn't contain ali's entry, so she can't list, edit or delete it."""
    entry = add_study("45")
    assert entries.list_entries("sara") == []
    with pytest.raises(EntryError, match="No entry found"):
        entries.update_entry("sara", entry.entry_id, {"duration": "1"})
    with pytest.raises(EntryError, match="No entry found"):
        entries.delete_entry("sara", entry.entry_id)
    assert entries.list_entries("ali") == [entry]


# ---------------- update ----------------


def test_update_changes_only_the_given_values() -> None:
    """Typed fields change, empty ones keep their old value; date and category stay."""
    entry = add_study("45", focus="2")
    updated = entries.update_entry("ali", entry.entry_id, {"focus": "5", "duration": ""})
    assert updated.values == {"duration": 45.0, "focus": 5}
    assert (updated.entry_id, updated.date, updated.category) == (
        entry.entry_id,
        entry.date,
        entry.category,
    )
    assert entries.list_entries("ali") == [updated]


def test_update_can_fill_a_field_that_was_skipped() -> None:
    """A field left empty at first can be added later, in the category's field order."""
    entry = add_study("45")
    updated = entries.update_entry("ali", entry.entry_id, {"subject": "Physics"})
    assert list(updated.values) == ["subject", "duration"]


def test_update_keeps_other_entries_and_their_order() -> None:
    """Editing one entry doesn't move or change the others."""
    first = add_study("10")
    second = add_study("20")
    third = add_study("30")
    entries.update_entry("ali", second.entry_id, {"duration": "25"})
    assert [e.values["duration"] for e in entries.list_entries("ali")] == [30.0, 25.0, 10.0]
    assert entries.list_entries("ali")[0] == third
    assert entries.list_entries("ali")[2] == first


def test_update_with_bad_value_changes_nothing() -> None:
    """A wrong new value is refused and the old one stays."""
    entry = add_study("45")
    with pytest.raises(EntryError, match="duration"):
        entries.update_entry("ali", entry.entry_id, {"duration": "-3"})
    assert entries.list_entries("ali") == [entry]


def test_update_unknown_entry_raises() -> None:
    """An id that doesn't exist is reported, not ignored."""
    with pytest.raises(EntryError, match="No entry found"):
        entries.update_entry("ali", "does-not-exist", {"duration": "5"})


# ---------------- delete ----------------


def test_delete_removes_all_rows_of_one_entry_only() -> None:
    """Every field row of that entry goes; other entries remain."""
    keep = add_study("10", focus="3")
    remove = add_study("20", focus="4", goal_met="no")
    entries.delete_entry("ali", remove.entry_id)
    assert entries.list_entries("ali") == [keep]


def test_delete_unknown_entry_raises() -> None:
    """Deleting an id that isn't there is reported."""
    with pytest.raises(EntryError, match="No entry found"):
        entries.delete_entry("ali", "does-not-exist")


# ---------------- archived categories ----------------


def test_cannot_log_into_an_archived_category() -> None:
    """New entries need an active category."""
    categories.archive_category("ali", "Sleep")
    with pytest.raises(CategoryError, match="Restore it first"):
        entries.add_entry("ali", "Sleep", {"hours": "7"}, now=NOW)


def test_old_entries_of_archived_category_keep_their_types() -> None:
    """The key reason for soft delete: 7.5 must come back as a number, not the text "7.5"."""
    old = entries.add_entry("ali", "Sleep", {"hours": "7.5", "quality": "4"}, now=NOW)
    categories.archive_category("ali", "Sleep")
    [loaded] = entries.list_entries("ali", "Sleep")
    assert loaded == old
    assert loaded.values == {"hours": 7.5, "quality": 4}


def test_old_entries_of_archived_category_can_be_fixed_or_deleted() -> None:
    """Correcting history is still allowed after archiving."""
    old = entries.add_entry("ali", "Sleep", {"hours": "7"}, now=NOW)
    categories.archive_category("ali", "Sleep")
    fixed = entries.update_entry("ali", old.entry_id, {"hours": "8"})
    assert fixed.values["hours"] == 8.0
    entries.delete_entry("ali", old.entry_id)
    assert entries.list_entries("ali") == []


# ---------------- get_entry / update_entry(replace=True) (web edit) ----------------


def test_get_entry_returns_my_entry() -> None:
    entry = add_study("45", subject="Math")
    assert entries.get_entry("ali", entry.entry_id) == entry


def test_get_entry_of_another_user_is_not_found() -> None:
    """An id from someone else's file is simply unknown in mine."""
    entry = add_study("45")
    with pytest.raises(EntryError):
        entries.get_entry("sara", entry.entry_id)


def test_replace_clears_fields_left_empty() -> None:
    entry = add_study("45", subject="Math")
    updated = entries.update_entry("ali", entry.entry_id, {"duration": "30"}, replace=True)
    assert updated.values == {"duration": 30.0}
    assert entries.get_entry("ali", entry.entry_id).values == {"duration": 30.0}


def test_replace_needs_at_least_one_value() -> None:
    entry = add_study("45")
    with pytest.raises(EntryError, match=re.escape(entries.EMPTY_ENTRY_ERROR)):
        entries.update_entry("ali", entry.entry_id, {}, replace=True)


def test_without_replace_empty_still_keeps_the_old_value() -> None:
    """The CLI's "press Enter to keep" is unchanged."""
    entry = add_study("45", subject="Math")
    updated = entries.update_entry("ali", entry.entry_id, {"duration": "30"})
    assert updated.values == {"subject": "Math", "duration": 30.0}
