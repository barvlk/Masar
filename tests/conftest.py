"""Shared pytest setup. pytest loads this file automatically before any test runs."""

import pytest

from tracker import config


@pytest.fixture(autouse=True)
def fast_bcrypt(monkeypatch: pytest.MonkeyPatch) -> None:
    """Use bcrypt's lowest work factor (4) in tests so they run in seconds, not minutes.

    autouse=True applies it to every test. monkeypatch puts the real value (12) back
    after each test, and the real app is never affected.
    """
    monkeypatch.setattr(config, "BCRYPT_ROUNDS", 4)
