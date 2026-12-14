"""Tests for storage/file_storage.py: safe JSON reading and writing.

Every test uses pytest's tmp_path fixture (a fresh empty folder),
so the real data/ folder is never touched.
"""

import json
import zipfile
from pathlib import Path

import pytest

from tracker import config
from tracker.storage import file_storage


def test_write_then_read_returns_same_data(tmp_path: Path) -> None:
    """What we save is exactly what we load back."""
    path = tmp_path / "users.json"
    data = {"users": {"ali": {"password_hash": "$2b$12$abc"}}, "count": 3, "locked": None}
    file_storage.write_json(path, data)
    assert file_storage.read_json(path) == data


def test_missing_file_returns_empty_dict(tmp_path: Path) -> None:
    """The first run has no file yet; that is not an error."""
    assert file_storage.read_json(tmp_path / "nothing.json") == {}


def test_write_creates_missing_folders(tmp_path: Path) -> None:
    """Saving into data/users/ali/ works even if those folders don't exist yet."""
    path = tmp_path / "users" / "ali" / "config.json"
    file_storage.write_json(path, {"a": 1})
    assert path.is_file()


def test_arabic_text_is_kept_readable(tmp_path: Path) -> None:
    """Arabic is saved as real letters, not \\u escape codes, and loads back the same."""
    path = tmp_path / "config.json"
    file_storage.write_json(path, {"name": "مذاكرة"})
    assert "مذاكرة" in path.read_text(encoding="utf-8")
    assert file_storage.read_json(path) == {"name": "مذاكرة"}


def test_write_replaces_old_content(tmp_path: Path) -> None:
    """A second save overwrites the first one completely."""
    path = tmp_path / "users.json"
    file_storage.write_json(path, {"old": True})
    file_storage.write_json(path, {"new": True})
    assert file_storage.read_json(path) == {"new": True}


def test_no_temp_files_left_after_write(tmp_path: Path) -> None:
    """The temporary file is renamed into place, so only the real file remains."""
    file_storage.write_json(tmp_path / "users.json", {"a": 1})
    assert [p.name for p in tmp_path.iterdir()] == ["users.json"]


def test_failed_write_keeps_old_file_and_cleans_up(tmp_path: Path) -> None:
    """If saving fails halfway, the old data survives and no temp file is left behind."""
    path = tmp_path / "users.json"
    file_storage.write_json(path, {"safe": True})

    # A set can't be turned into JSON, so json.dump fails in the middle of writing.
    with pytest.raises(TypeError):
        file_storage.write_json(path, {"bad": {1, 2, 3}})

    assert file_storage.read_json(path) == {"safe": True}
    assert [p.name for p in tmp_path.iterdir()] == ["users.json"]


def test_damaged_file_raises_instead_of_returning_empty(tmp_path: Path) -> None:
    """Returning {} for a broken file would let the next save erase every account."""
    path = tmp_path / "users.json"
    path.write_text("{ this is not json", encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        file_storage.read_json(path)


# ---------------- user_file (path-traversal guard) ----------------


def test_user_file_points_inside_the_users_folder() -> None:
    """A normal username and filename give data/users/<username>/<filename>."""
    path = file_storage.user_file("ali", "config.json")
    assert path == (config.USERS_DIR / "ali" / "config.json").resolve()


@pytest.mark.parametrize(
    "username", ["../ali", "ali/../sara", "..", "", "Ali", "ali\\sara", "/etc", "ali\n"]
)
def test_user_file_rejects_bad_usernames(username: str) -> None:
    """Layer 1: anything that isn't a plain username is refused before building a path."""
    with pytest.raises(ValueError, match="Invalid username"):
        file_storage.user_file(username, "config.json")


@pytest.mark.parametrize("filename", ["../sara/config.json", "../../users.json", "", "."])
def test_user_file_rejects_filenames_that_escape(filename: str) -> None:
    """Layer 2: even with a valid username, the final path must stay in that user's folder."""
    with pytest.raises(ValueError, match="escapes the user folder"):
        file_storage.user_file("ali", filename)


# ---------------- CSV ----------------

COLUMNS = ("entry_id", "date", "category", "field", "value")


def make_row(value: str = "45", field: str = "duration") -> dict[str, str]:
    """One Long Format row with every column filled in."""
    return {
        "entry_id": "e1",
        "date": "2026-12-14",
        "category": "Study",
        "field": field,
        "value": value,
    }


def test_csv_write_then_read_returns_same_rows(tmp_path: Path) -> None:
    """What we save is exactly what we load back, in the same order."""
    path = tmp_path / "entries.csv"
    rows = [make_row("45"), make_row("4", field="focus")]
    file_storage.write_csv(path, COLUMNS, rows)
    assert file_storage.read_csv(path, COLUMNS) == rows


def test_missing_csv_returns_empty_list(tmp_path: Path) -> None:
    """No entries yet is normal, not an error."""
    assert file_storage.read_csv(tmp_path / "entries.csv", COLUMNS) == []


@pytest.mark.parametrize(
    "tricky",
    ['Calculus, chapter "2"', "line one\nline two", "تفاضل، الفصل الثاني", "=1+2", ""],
)
def test_csv_keeps_tricky_text_intact(tmp_path: Path, tricky: str) -> None:
    """Commas, quotes, new lines, Arabic and empty text all survive a save and load."""
    path = tmp_path / "entries.csv"
    file_storage.write_csv(path, COLUMNS, [make_row(tricky, field="subject")])
    assert file_storage.read_csv(path, COLUMNS)[0]["value"] == tricky


def test_csv_has_no_blank_lines_between_rows(tmp_path: Path) -> None:
    """newline="" works: header + 2 rows = exactly 3 lines, none empty."""
    path = tmp_path / "entries.csv"
    file_storage.write_csv(path, COLUMNS, [make_row(), make_row("4", field="focus")])
    lines = path.read_bytes().splitlines()
    assert len(lines) == 3
    assert b"" not in lines


def test_empty_rows_write_header_only(tmp_path: Path) -> None:
    """Saving zero rows keeps a valid file with just the header."""
    path = tmp_path / "entries.csv"
    file_storage.write_csv(path, COLUMNS, [])
    assert path.read_text(encoding="utf-8").strip() == ",".join(COLUMNS)
    assert file_storage.read_csv(path, COLUMNS) == []


def test_csv_with_wrong_header_raises(tmp_path: Path) -> None:
    """A file from somewhere else (or edited by hand) is refused, not misread."""
    path = tmp_path / "entries.csv"
    path.write_text("id,day,value\n1,2026-12-14,45\n", encoding="utf-8")
    with pytest.raises(ValueError, match="unexpected columns"):
        file_storage.read_csv(path, COLUMNS)


@pytest.mark.parametrize("bad_line", ["e1,2026-12-14,Study,duration", "e1,2026-12-14,Study,a,b,c"])
def test_csv_row_with_wrong_cell_count_raises(tmp_path: Path, bad_line: str) -> None:
    """A row with a missing or extra cell means the file is damaged."""
    path = tmp_path / "entries.csv"
    path.write_text(",".join(COLUMNS) + "\n" + bad_line + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="line 2 has the wrong number of cells"):
        file_storage.read_csv(path, COLUMNS)


def test_csv_saved_by_excel_with_bom_is_read(tmp_path: Path) -> None:
    """Excel adds a hidden BOM at the start; utf-8-sig reads past it."""
    path = tmp_path / "entries.csv"
    text = ",".join(COLUMNS) + "\ne1,2026-12-14,Study,duration,45\n"
    path.write_text(text, encoding="utf-8-sig")
    assert file_storage.read_csv(path, COLUMNS) == [make_row()]


@pytest.mark.parametrize(
    "bad_row",
    [
        {k: v for k, v in make_row().items() if k != "value"},  # missing column
        {**make_row(), "extra": "x"},  # extra column
    ],
)
def test_write_csv_refuses_rows_with_wrong_columns(tmp_path: Path, bad_row: dict[str, str]) -> None:
    """Rows must match the columns exactly, checked before anything is written."""
    path = tmp_path / "entries.csv"
    with pytest.raises(ValueError, match="exactly these columns"):
        file_storage.write_csv(path, COLUMNS, [bad_row])
    assert not path.exists()


def test_write_csv_refuses_non_text_values(tmp_path: Path) -> None:
    """Converting 45.0 or True to text is entries.py's job; storage only takes str."""
    row: dict = {**make_row(), "value": 45.0}
    with pytest.raises(TypeError, match="must be a str"):
        file_storage.write_csv(tmp_path / "entries.csv", COLUMNS, [row])


def test_failed_csv_write_keeps_old_file_and_cleans_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If writing crashes halfway, the old rows survive and no temp file is left."""
    path = tmp_path / "entries.csv"
    file_storage.write_csv(path, COLUMNS, [make_row()])

    def crash(*args: object, **kwargs: object) -> None:
        raise OSError("disk full")

    # Make the swap step fail, after the temp file was fully written.
    monkeypatch.setattr(file_storage.os, "replace", crash)
    with pytest.raises(OSError, match="disk full"):
        file_storage.write_csv(path, COLUMNS, [make_row("99")])

    assert file_storage.read_csv(path, COLUMNS) == [make_row()]
    assert [p.name for p in tmp_path.iterdir()] == ["entries.csv"]


# ---------------- ZIP ----------------


def test_write_zip_stores_every_file(tmp_path: Path) -> None:
    """Each name/text pair comes back out of the ZIP unchanged, Arabic included."""
    path = tmp_path / "export.zip"
    files = {"a.txt": "hello", "b.csv": "\ufeffx,y\n1,مذاكرة\n"}
    file_storage.write_zip(path, files)
    with zipfile.ZipFile(path) as archive:
        assert {n: archive.read(n).decode("utf-8") for n in archive.namelist()} == files


def test_failed_zip_write_leaves_nothing_behind(tmp_path: Path) -> None:
    """If building the ZIP fails, no half-written ZIP or temp file is left."""
    with pytest.raises(AttributeError):
        file_storage.write_zip(tmp_path / "export.zip", {"a.txt": None})  # type: ignore[dict-item]
    assert list(tmp_path.iterdir()) == []


# ---------------- write_bytes ----------------


def test_write_bytes_saves_exactly_the_bytes(tmp_path: Path) -> None:
    """The file holds the same bytes, and a missing folder is created."""
    path = tmp_path / "new folder" / "chart.png"
    data = b"\x89PNG\r\n\x1a\n" + bytes(range(256))
    file_storage.write_bytes(path, data)
    assert path.read_bytes() == data
    assert [p.name for p in path.parent.iterdir()] == ["chart.png"]  # no temp file left


def test_write_bytes_replaces_an_old_file(tmp_path: Path) -> None:
    path = tmp_path / "chart.png"
    file_storage.write_bytes(path, b"old")
    file_storage.write_bytes(path, b"new")
    assert path.read_bytes() == b"new"


# ---------------- delete_user_folder ----------------


def test_delete_user_folder_removes_only_that_folder() -> None:
    """ali's folder and its files go; sara's folder stays."""
    file_storage.write_json(file_storage.user_file("ali", "config.json"), {"a": 1})
    file_storage.write_json(file_storage.user_file("sara", "config.json"), {"b": 2})

    file_storage.delete_user_folder("ali")
    assert not (config.USERS_DIR / "ali").exists()
    assert (config.USERS_DIR / "sara" / "config.json").is_file()


def test_delete_missing_user_folder_is_fine() -> None:
    """Nothing to delete is not an error."""
    file_storage.delete_user_folder("ghost")


@pytest.mark.parametrize("username", ["..", "../users", "", ".", "ali/..", "Ali"])
def test_delete_user_folder_refuses_anything_but_one_user(username: str) -> None:
    """It can never be pointed at the users folder itself, or outside it."""
    file_storage.write_json(file_storage.user_file("sara", "config.json"), {"b": 2})
    with pytest.raises(ValueError):
        file_storage.delete_user_folder(username)
    assert (config.USERS_DIR / "sara" / "config.json").is_file()
