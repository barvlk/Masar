"""Tests for storage/file_storage.py: reading old files, safe writing, the user folder guard.

Every test uses pytest's tmp_path fixture (a fresh empty folder),
so the real data/ folder is never touched.
"""

import json
import zipfile
from pathlib import Path

import pytest

from tracker import config
from tracker.storage import file_storage

# ---------------- reading old JSON files (for C5) ----------------


def test_read_json_returns_the_data(tmp_path: Path) -> None:
    path = tmp_path / "users.json"
    data = {"users": {"ali": {"password_hash": "$2b$12$abc"}}, "count": 3, "locked": None}
    path.write_text(json.dumps(data), encoding="utf-8")
    assert file_storage.read_json(path) == data


def test_missing_file_returns_empty_dict(tmp_path: Path) -> None:
    """No file means no data there; that is not an error."""
    assert file_storage.read_json(tmp_path / "nothing.json") == {}


def test_arabic_text_is_read_back(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    path.write_text('{"name": "مذاكرة"}', encoding="utf-8")
    assert file_storage.read_json(path) == {"name": "مذاكرة"}


def test_damaged_file_raises_instead_of_returning_empty(tmp_path: Path) -> None:
    """Returning {} for a broken file would move "nothing" and lose the real data."""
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


# ---------------- reading old CSV files (for C5) ----------------

COLUMNS = ("entry_id", "date", "category", "field", "value")
HEADER = ",".join(COLUMNS)


def make_row(value: str = "45", field: str = "duration") -> dict[str, str]:
    """One Long Format row with every column filled in."""
    return {
        "entry_id": "e1",
        "date": "2026-12-14",
        "category": "Study",
        "field": field,
        "value": value,
    }


def write_text(path: Path, text: str, encoding: str = "utf-8") -> None:
    """Make an old-style CSV file for the test, exactly as written (newline="" keeps it so)."""
    with path.open("w", encoding=encoding, newline="") as file:
        file.write(text)


def test_read_csv_returns_the_rows_in_order(tmp_path: Path) -> None:
    path = tmp_path / "entries.csv"
    write_text(
        path, f"{HEADER}\r\ne1,2026-12-14,Study,duration,45\r\ne1,2026-12-14,Study,focus,4\r\n"
    )
    assert file_storage.read_csv(path, COLUMNS) == [make_row("45"), make_row("4", field="focus")]


def test_missing_csv_returns_empty_list(tmp_path: Path) -> None:
    assert file_storage.read_csv(tmp_path / "entries.csv", COLUMNS) == []


def test_csv_keeps_tricky_text_intact(tmp_path: Path) -> None:
    """Commas and quotes inside a cell, a new line inside quotes, and Arabic all survive."""
    path = tmp_path / "entries.csv"
    write_text(
        path,
        f"{HEADER}\r\n"
        'e1,2026-12-14,Study,subject,"Calculus, chapter ""2"""\r\n'
        'e1,2026-12-14,Study,note,"line one\nline two"\r\n'
        "e1,2026-12-14,Study,title,تفاضل\r\n",
    )
    values = [row["value"] for row in file_storage.read_csv(path, COLUMNS)]
    assert values == ['Calculus, chapter "2"', "line one\nline two", "تفاضل"]


def test_header_only_means_no_rows(tmp_path: Path) -> None:
    path = tmp_path / "entries.csv"
    write_text(path, HEADER + "\r\n")
    assert file_storage.read_csv(path, COLUMNS) == []


def test_csv_with_wrong_header_raises(tmp_path: Path) -> None:
    """A file from somewhere else (or edited by hand) is refused, not misread."""
    path = tmp_path / "entries.csv"
    write_text(path, "id,day,value\n1,2026-12-14,45\n")
    with pytest.raises(ValueError, match="unexpected columns"):
        file_storage.read_csv(path, COLUMNS)


@pytest.mark.parametrize("bad_line", ["e1,2026-12-14,Study,duration", "e1,2026-12-14,Study,a,b,c"])
def test_csv_row_with_wrong_cell_count_raises(tmp_path: Path, bad_line: str) -> None:
    """A row with a missing or extra cell means the file is damaged."""
    path = tmp_path / "entries.csv"
    write_text(path, HEADER + "\n" + bad_line + "\n")
    with pytest.raises(ValueError, match="line 2 has the wrong number of cells"):
        file_storage.read_csv(path, COLUMNS)


def test_csv_saved_by_excel_with_bom_is_read(tmp_path: Path) -> None:
    """Excel adds a hidden BOM at the start; utf-8-sig reads past it."""
    path = tmp_path / "entries.csv"
    write_text(path, HEADER + "\ne1,2026-12-14,Study,duration,45\n", encoding="utf-8-sig")
    assert file_storage.read_csv(path, COLUMNS) == [make_row()]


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
    with pytest.raises(TypeError):
        file_storage.write_zip(tmp_path / "export.zip", {"a.txt": None})  # type: ignore[dict-item]
    assert list(tmp_path.iterdir()) == []


def test_zip_keeps_bytes_exactly(tmp_path: Path) -> None:
    """Bytes (a picture) go in as they are; text is saved as UTF-8."""
    path = tmp_path / "export.zip"
    file_storage.write_zip(path, {"picture.webp": b"\x00\xffRIFF", "a.txt": "مسار"})
    with zipfile.ZipFile(path) as archive:
        assert archive.read("picture.webp") == b"\x00\xffRIFF"
        assert archive.read("a.txt").decode("utf-8") == "مسار"


def test_delete_file_removes_it_and_a_missing_file_is_fine(tmp_path: Path) -> None:
    path = tmp_path / "old.webp"
    path.write_bytes(b"x")
    file_storage.delete_file(path)
    assert not path.exists()
    file_storage.delete_file(path)  # already gone: no error


def test_read_bytes(tmp_path: Path) -> None:
    path = tmp_path / "picture.webp"
    path.write_bytes(b"\x01\x02")
    assert file_storage.read_bytes(path) == b"\x01\x02"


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


def test_failed_write_keeps_old_file_and_cleans_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If saving crashes halfway, the old file survives and no temp file is left."""
    path = tmp_path / "chart.png"
    file_storage.write_bytes(path, b"old")

    def crash(*args: object, **kwargs: object) -> None:
        raise OSError("disk full")

    # Make the swap step fail, after the temp file was fully written.
    monkeypatch.setattr(file_storage.os, "replace", crash)
    with pytest.raises(OSError, match="disk full"):
        file_storage.write_bytes(path, b"new")

    assert path.read_bytes() == b"old"
    assert [p.name for p in tmp_path.iterdir()] == ["chart.png"]


# ---------------- delete_user_folder ----------------


def test_delete_user_folder_removes_only_that_folder() -> None:
    """ali's folder and its files go; sara's folder stays."""
    file_storage.write_bytes(file_storage.user_file("ali", "config.json"), b"a")
    file_storage.write_bytes(file_storage.user_file("sara", "config.json"), b"b")

    file_storage.delete_user_folder("ali")
    assert not (config.USERS_DIR / "ali").exists()
    assert (config.USERS_DIR / "sara" / "config.json").is_file()


def test_delete_missing_user_folder_is_fine() -> None:
    """Nothing to delete is not an error."""
    file_storage.delete_user_folder("ghost")


@pytest.mark.parametrize("username", ["..", "../users", "", ".", "ali/..", "Ali"])
def test_delete_user_folder_refuses_anything_but_one_user(username: str) -> None:
    """It can never be pointed at the users folder itself, or outside it."""
    file_storage.write_bytes(file_storage.user_file("sara", "config.json"), b"b")
    with pytest.raises(ValueError):
        file_storage.delete_user_folder(username)
    assert (config.USERS_DIR / "sara" / "config.json").is_file()
