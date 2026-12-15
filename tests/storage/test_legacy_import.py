"""Tests for storage/legacy_import.py: moving the old Phase 1-2 files into the database.

Every test writes its own old-style files into the temp data folder (tests/conftest.py),
so the real data/ folder is never touched.
"""

import json
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import func, select
from support.users import new_account

from tracker import config
from tracker.core import categories, entries, profile
from tracker.storage import database as db
from tracker.storage import legacy_import
from tracker.storage.legacy_import import LegacyImportError

NOW = datetime(2026, 12, 15, 20, 0, tzinfo=UTC)
HEADER = "entry_id,date,category,field,value\r\n"


@pytest.fixture(autouse=True)
def ali() -> str:
    """'ali' exists in the database with the Study and Sleep paths, like barvlk."""
    new_account("ali")
    categories.add_template("ali", "Study")
    categories.add_template("ali", "Sleep")
    return "ali"


def old_file(name: str, text: str, user: str = "ali") -> None:
    """Write one old-style file into data/users/<user>/, as Phase 1-2 left it."""
    folder = config.USERS_DIR / user
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / name).open("w", encoding="utf-8", newline="") as file:
        file.write(text)


def old_entries(*lines: str, user: str = "ali") -> None:
    old_file("entries.csv", HEADER + "".join(line + "\r\n" for line in lines), user)


def entry_count() -> int:
    with db.get_engine().connect() as conn:
        return conn.execute(select(func.count()).select_from(db.entries)).scalar_one()


TWO_ENTRIES = (
    "e1,2026-12-14,Study,subject,Calculus",
    "e1,2026-12-14,Study,duration,45",
    "e1,2026-12-14,Study,focus,4",
    "e2,2026-12-14,Sleep,hours,7.5",
)


# ---------------- moving ----------------


def test_entries_move_with_their_ids_types_and_order() -> None:
    old_entries(*TWO_ENTRIES)
    report = legacy_import.import_user("ali", now=NOW)
    assert (report.entries_moved, report.values_moved) == (2, 4)

    sleep, study = entries.list_entries("ali")  # same day: the one added last comes first
    assert (sleep.entry_id, sleep.values) == ("e2", {"hours": 7.5})
    assert study.entry_id == "e1"
    assert study.date == date(2026, 12, 14)
    assert study.values == {"subject": "Calculus", "duration": 45.0, "focus": 4}


def test_yes_no_comes_back_as_true_and_false() -> None:
    categories.add_custom_category(
        "ali", "Habit", categories.fields_from_labels([("done", "yes/no", None)])
    )
    old_entries("y1,2026-12-14,Habit,done,yes", "n1,2026-12-13,Habit,done,no")
    legacy_import.import_user("ali", now=NOW)
    assert [e.values for e in entries.list_entries("ali")] == [{"done": True}, {"done": False}]


def test_path_names_match_ignoring_case() -> None:
    old_entries("e1,2026-12-14,study,duration,45")
    legacy_import.import_user("ali", now=NOW)
    assert entries.list_entries("ali")[0].category == "Study"


def test_the_old_profile_moves_when_the_account_has_none() -> None:
    old_file(
        "profile.json", json.dumps({"display_name": "علي", "birth_year": 2004, "gender": "male"})
    )
    report = legacy_import.import_user("ali", now=NOW)
    assert report.profile_moved
    assert profile.display_name("ali") == "علي"


def test_a_newer_profile_is_never_overwritten() -> None:
    profile.save_profile("ali", profile.build_profile("Ali", "22", "male", date(2026, 12, 15)))
    old_file(
        "profile.json", json.dumps({"display_name": "Old", "birth_year": 2000, "gender": "male"})
    )
    report = legacy_import.import_user("ali", now=NOW)
    assert not report.profile_moved
    assert profile.display_name("ali") == "Ali"


def test_nothing_old_means_nothing_moves() -> None:
    report = legacy_import.import_user("ali", now=NOW)
    assert (report.entries_moved, report.profile_moved) == (0, False)


# ---------------- safety ----------------


def test_check_saves_nothing_but_reports_the_same() -> None:
    old_entries(*TWO_ENTRIES)
    report = legacy_import.import_user("ali", check=True, now=NOW)
    assert report.entries_moved == 2
    assert entry_count() == 0


def test_running_twice_moves_nothing_twice() -> None:
    old_entries(*TWO_ENTRIES)
    legacy_import.import_user("ali", now=NOW)
    again = legacy_import.import_user("ali", now=NOW)
    assert (again.entries_moved, again.entries_already_there) == (0, 2)
    assert entry_count() == 2


@pytest.mark.parametrize(
    ("bad_line", "message"),
    [
        ("e3,2026-12-14,Gym,duration,30", "no path named 'Gym'"),
        ("e3,2026-12-14,Study,pages,30", "has no field 'pages'"),
        ("e3,2026-12-14,Study,duration,abc", "duration"),
        ("e3,2026-12-14,Study,focus,9", "focus"),
        ("e3,14/12/2026,Study,duration,30", "not a date"),
    ],
)
def test_one_bad_entry_stops_everything(bad_line: str, message: str) -> None:
    """All or nothing: the good entries before it are not saved either."""
    old_entries(*TWO_ENTRIES, bad_line)
    with pytest.raises(LegacyImportError, match=message):
        legacy_import.import_user("ali", now=NOW)
    assert entry_count() == 0


def test_a_field_twice_in_one_entry_stops() -> None:
    old_entries("e1,2026-12-14,Study,duration,45", "e1,2026-12-14,Study,duration,50")
    with pytest.raises(LegacyImportError, match="appears twice"):
        legacy_import.import_user("ali", now=NOW)


def test_only_existing_accounts() -> None:
    """Old accounts from users.json are not moved: each account now needs its own email."""
    old_entries(*TWO_ENTRIES, user="mjeed")
    with pytest.raises(LegacyImportError, match="No account named 'mjeed'"):
        legacy_import.import_user("mjeed", now=NOW)


@pytest.mark.parametrize("username", ["../ali", "ali/../sara", ""])
def test_a_malformed_username_is_refused(username: str) -> None:
    with pytest.raises(LegacyImportError, match="Not a valid username"):
        legacy_import.import_user(username, now=NOW)


def test_data_goes_only_to_its_own_account() -> None:
    """sara's old file is moved into sara, never into ali."""
    new_account("sara")
    categories.add_template("sara", "Sleep")
    old_entries("s1,2026-12-14,Sleep,hours,8", user="sara")
    legacy_import.import_user("sara", now=NOW)
    assert entries.list_entries("ali") == []
    assert [e.entry_id for e in entries.list_entries("sara")] == ["s1"]


def test_paths_only_in_the_old_config_stop_the_move() -> None:
    """A path we'd have to invent is refused, instead of guessing its fields."""
    old_file("config.json", json.dumps({"categories": [{"name": "Reading", "fields": []}]}))
    with pytest.raises(LegacyImportError, match="Reading"):
        legacy_import.import_user("ali", now=NOW)


def test_old_resources_are_not_silently_dropped() -> None:
    old_file(
        "resources.csv",
        "resource_id,category,title,url,rating,note\r\nr1,Study,Notes,,5,\r\n",
    )
    with pytest.raises(LegacyImportError, match="resources"):
        legacy_import.import_user("ali", now=NOW)


def test_the_old_files_are_left_in_place() -> None:
    old_entries(*TWO_ENTRIES)
    legacy_import.import_user("ali", now=NOW)
    assert (config.USERS_DIR / "ali" / "entries.csv").is_file()


# ---------------- command line ----------------


def test_command_line_check(capsys: pytest.CaptureFixture[str]) -> None:
    old_entries(*TWO_ENTRIES)
    assert legacy_import.main(["ali", "--check"]) == 0
    out = capsys.readouterr().out
    assert "ali: would move 2 entries" in out
    assert "nothing was saved" in out
    assert entry_count() == 0


def test_command_line_stops_with_a_clear_message(capsys: pytest.CaptureFixture[str]) -> None:
    assert legacy_import.main(["nobody"]) == 1
    assert "STOPPED, nothing saved" in capsys.readouterr().out
