"""Tests for storage/file_storage.py: safe JSON reading and writing.

Every test uses pytest's tmp_path fixture (a fresh empty folder),
so the real data/ folder is never touched.
"""

import json
from pathlib import Path

import pytest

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
