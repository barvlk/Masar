"""Shared pytest setup. pytest loads this file automatically before any test runs."""

from collections.abc import Iterator
from pathlib import Path

import pytest

from tracker import config
from tracker.services import mailer
from tracker.storage import database


@pytest.fixture(autouse=True)
def fast_bcrypt(monkeypatch: pytest.MonkeyPatch) -> None:
    """Use bcrypt's lowest work factor (4) in tests so they run in seconds, not minutes.

    autouse=True applies it to every test. monkeypatch puts the real value (12) back
    after each test, and the real app is never affected.
    """
    monkeypatch.setattr(config, "BCRYPT_ROUNDS", 4)


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Point every data path at a temporary folder, for every test.

    A safety net: even if a test forgets to pass a path, it can never read
    or overwrite the real data/ folder. The database is a new SQLite file in there too.
    """
    data_dir = tmp_path / "data"
    monkeypatch.setattr(config, "DATA_DIR", data_dir)
    monkeypatch.setattr(config, "USERS_DIR", data_dir / "users")
    monkeypatch.setattr(config, "USERS_FILE", data_dir / "users.json")
    monkeypatch.setattr(config, "DATABASE_FILE", data_dir / "masar.db")
    # A real database URL in the environment would point tests at real data: ignore it.
    monkeypatch.delenv("MASAR_DATABASE_URL", raising=False)
    # Build each test's empty database straight from the table definitions: much faster
    # than running every migration 1600 times (test_migrations.py checks they match).
    monkeypatch.setattr(database, "prepare_schema", database.create_tables)
    yield data_dir
    # Close this test's database connections, so the temp folder can be deleted (Windows
    # refuses to delete an open file) and the next test gets a fresh, empty database.
    database.dispose_engines()


@pytest.fixture(autouse=True)
def outbox(monkeypatch: pytest.MonkeyPatch) -> Iterator[mailer.MemoryMailer]:
    """Catch every email in memory instead of sending it, for every test.

    Tests that care about emails take `outbox` as an argument and read outbox.sent.
    The links inside point at a fixed test address, never the real site.
    """
    monkeypatch.setenv("MASAR_BASE_URL", "https://masar.test")
    caught = mailer.MemoryMailer()
    mailer.use_mailer(caught)
    yield caught
    mailer.use_mailer(None)  # the next test (or the real app) decides again
