"""Tests for core/export.py: exporting a user's data to a ZIP file.

conftest.py points every data path at a temporary folder for each test.
"""

import csv
import io
import json
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import pytest
from support.users import new_account

from tracker import config
from tracker.auth import accounts
from tracker.core import categories, entries, export, profile, resources

NOW = datetime(2026, 12, 14, 12, 30, 5, tzinfo=UTC)


@pytest.fixture
def ali() -> str:
    """User 'ali' with Study + Gym (Gym archived) and two entries, one with a formula."""
    new_account("ali", "MySecret123")
    categories.add_template("ali", "Study")
    categories.add_template("ali", "Gym")
    entries.add_entry("ali", "Study", {"subject": "=1+2", "duration": "45"}, now=NOW)
    entries.add_entry("ali", "Gym", {"workout": "رجل", "duration": "60"}, now=NOW)
    categories.archive_category("ali", "Gym")
    return "ali"


def read_zip(path: Path) -> dict[str, str]:
    """Return {name: text} for every file inside the ZIP."""
    with zipfile.ZipFile(path) as archive:
        return {name: archive.read(name).decode("utf-8") for name in archive.namelist()}


def csv_rows(text: str) -> list[list[str]]:
    """Parse CSV text (after the BOM) into rows of cells."""
    return list(csv.reader(io.StringIO(text.removeprefix("\ufeff"))))


# ---------------- neutralize_cell ----------------


@pytest.mark.parametrize("cell", ["=1+2", "+1", "-1", "@SUM(A1)", "\tx", "\rx", '=HYPERLINK("x")'])
def test_formula_like_cells_get_a_leading_quote(cell: str) -> None:
    """Cells Excel would run as formulas become plain text."""
    assert export.neutralize_cell(cell) == "'" + cell


@pytest.mark.parametrize("cell", ["Calculus", "45", "2026-12-14", "", "a=b", "رجل", "'already"])
def test_normal_cells_are_unchanged(cell: str) -> None:
    """Only the first character matters; everything else passes through."""
    assert export.neutralize_cell(cell) == cell


# ---------------- export_user_data ----------------


def test_export_creates_a_named_zip_with_six_files(ali: str, tmp_path: Path) -> None:
    """One ZIP named after the user and time, holding the six expected files."""
    path = export.export_user_data(ali, tmp_path / "exports", now=NOW)
    assert path == tmp_path / "exports" / "masar-export-ali-20261214-123005.zip"
    assert set(read_zip(path)) == {
        "entries.csv",
        "resources.csv",
        "settings.json",
        "account.json",
        "profile.json",
        "README.txt",
    }


def test_export_includes_the_profile(ali: str, tmp_path: Path) -> None:
    """ "Export ALL my data" includes the name, birth year and gender."""
    profile.save_profile(ali, profile.Profile("مجيد", 2004, "male"))
    saved = json.loads(read_zip(export.export_user_data(ali, tmp_path, now=NOW))["profile.json"])
    assert saved == {"display_name": "مجيد", "birth_year": 2004, "gender": "male"}


def test_account_without_a_profile_exports_an_empty_one(ali: str, tmp_path: Path) -> None:
    assert read_zip(export.export_user_data(ali, tmp_path, now=NOW))["profile.json"] == "{}"


def test_entries_csv_is_excel_ready_and_safe(ali: str, tmp_path: Path) -> None:
    """Starts with a BOM, keeps Arabic, has every row, and neutralizes formulas."""
    text = read_zip(export.export_user_data(ali, tmp_path, now=NOW))["entries.csv"]
    assert text.startswith("\ufeff")

    rows = csv_rows(text)
    assert rows[0] == list(config.ENTRY_COLUMNS)
    values = {(r[2], r[3]): r[4] for r in rows[1:]}
    assert values[("Study", "subject")] == "'=1+2"  # neutralized in the export...
    assert values[("Gym", "workout")] == "رجل"
    assert len(rows) == 1 + 4  # header + 2 fields x 2 entries


def test_resources_csv_has_the_library_and_is_safe(ali: str, tmp_path: Path) -> None:
    """The library is part of the user's data: exported with every column, formulas neutralized."""
    resources.add_resource(ali, "Study", "=cmd|calc", "https://example.com", "5", "@note")
    resources.add_resource(ali, "Study", "Not tried yet")
    text = read_zip(export.export_user_data(ali, tmp_path, now=NOW))["resources.csv"]
    assert text.startswith("\ufeff")

    rows = csv_rows(text)
    assert rows[0] == list(config.RESOURCE_EXPORT_COLUMNS)
    cells = {(r[2], r[3], r[4], r[5]) for r in rows[1:]}
    assert cells == {
        ("'=cmd|calc", "https://example.com", "5", "'@note"),
        ("Not tried yet", "", "", ""),
    }


def test_stored_data_is_not_changed_by_export(ali: str, tmp_path: Path) -> None:
    """...but the saved entry still holds exactly what the user typed."""
    export.export_user_data(ali, tmp_path, now=NOW)
    [study] = entries.list_entries(ali, "Study")
    assert study.values["subject"] == "=1+2"


def test_settings_include_archived_categories_and_time_zone(ali: str, tmp_path: Path) -> None:
    """Archived categories are part of the user's data, so they are exported too."""
    entries.set_timezone(ali, "Europe/London")
    settings = json.loads(
        read_zip(export.export_user_data(ali, tmp_path, now=NOW))["settings.json"]
    )
    assert settings["timezone"] == "Europe/London"
    assert [(c["name"], c["archived"]) for c in settings["categories"]] == [
        ("Study", False),
        ("Gym", True),
    ]


def test_no_hashes_or_secrets_are_exported(ali: str, tmp_path: Path) -> None:
    """The password hash stays home: no "$2b$" anywhere in the ZIP. The email is the user's own."""
    files = read_zip(export.export_user_data(ali, tmp_path, now=NOW))
    assert all("$2b$" not in text for text in files.values())
    assert all("MySecret123" not in text for text in files.values())

    account = json.loads(files["account.json"])
    assert account == {
        "username": "ali",
        "created_at": account["created_at"],
        "email": "ali@example.com",
        "email_verified": True,
        "exported_at": NOW.isoformat(),
    }


def test_export_contains_only_this_users_data(ali: str, tmp_path: Path) -> None:
    """sara's entries never appear in ali's export, and her own export holds only hers."""
    new_account("sara", "HerSecret123")
    categories.add_template("sara", "Sleep")
    entries.add_entry("sara", "Sleep", {"hours": "8"}, now=NOW)

    ali_csv = read_zip(export.export_user_data(ali, tmp_path / "a", now=NOW))["entries.csv"]
    sara_csv = read_zip(export.export_user_data("sara", tmp_path / "s", now=NOW))["entries.csv"]
    assert "Sleep" not in ali_csv
    assert [r[2] for r in csv_rows(sara_csv)[1:]] == ["Sleep"]


def test_user_with_no_entries_gets_header_only(tmp_path: Path) -> None:
    """A brand-new account still exports a valid, empty entries.csv."""
    new_account("newbie", "Fresh12345")
    files = read_zip(export.export_user_data("newbie", tmp_path, now=NOW))
    assert csv_rows(files["entries.csv"]) == [list(config.ENTRY_COLUMNS)]
    assert csv_rows(files["resources.csv"]) == [list(config.RESOURCE_EXPORT_COLUMNS)]
    assert json.loads(files["settings.json"]) == {"timezone": "Asia/Riyadh", "categories": []}


def test_unknown_account_cannot_be_exported(tmp_path: Path) -> None:
    """No account, no export (and no file created)."""
    with pytest.raises(accounts.AccountError):
        export.export_user_data("ghost", tmp_path, now=NOW)
    assert list(tmp_path.glob("*.zip")) == []
