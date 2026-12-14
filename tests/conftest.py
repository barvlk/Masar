"""Shared pytest setup. pytest loads this file automatically before any test runs."""

from pathlib import Path

import pytest

from tracker import config


@pytest.fixture(autouse=True)
def fast_bcrypt(monkeypatch: pytest.MonkeyPatch) -> None:
    """Use bcrypt's lowest work factor (4) in tests so they run in seconds, not minutes.

    autouse=True applies it to every test. monkeypatch puts the real value (12) back
    after each test, and the real app is never affected.
    """
    monkeypatch.setattr(config, "BCRYPT_ROUNDS", 4)


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point every data path at a temporary folder, for every test.

    A safety net: even if a test forgets to pass a path, it can never read
    or overwrite the real data/ folder.
    """
    data_dir = tmp_path / "data"
    monkeypatch.setattr(config, "DATA_DIR", data_dir)
    monkeypatch.setattr(config, "USERS_DIR", data_dir / "users")
    monkeypatch.setattr(config, "USERS_FILE", data_dir / "users.json")
    return data_dir
