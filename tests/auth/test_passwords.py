"""Tests for auth/passwords.py: bcrypt hashing and checking."""

import pytest

from tracker.auth import passwords

PASSWORD = "MySecret123"


@pytest.fixture(scope="module")
def stored_hash() -> str:
    """Hash PASSWORD once for the whole file, because bcrypt is slow on purpose."""
    return passwords.hash_password(PASSWORD)


def test_hash_never_contains_the_password(stored_hash: str) -> None:
    """The saved value must not include the plain password (CLAUDE.md security rule)."""
    assert PASSWORD not in stored_hash
    assert PASSWORD.lower() not in stored_hash.lower()


def test_hash_is_a_bcrypt_string(stored_hash: str) -> None:
    """A bcrypt hash is a str (JSON-friendly) that starts with $2b$ and is 60 characters."""
    assert isinstance(stored_hash, str)
    assert stored_hash.startswith("$2b$")
    assert len(stored_hash) == 60


def test_same_password_gives_different_hashes(stored_hash: str) -> None:
    """A new random salt each time means two users with the same password get different hashes."""
    assert passwords.hash_password(PASSWORD) != stored_hash


def test_correct_password_is_accepted(stored_hash: str) -> None:
    """The exact password matches its hash."""
    assert passwords.verify_password(PASSWORD, stored_hash) is True


@pytest.mark.parametrize("wrong", ["MySecret124", "mysecret123", "MySecret123 ", ""])
def test_wrong_password_is_rejected(stored_hash: str, wrong: str) -> None:
    """One different character, a case change, an extra space, or nothing at all: all rejected."""
    assert passwords.verify_password(wrong, stored_hash) is False


@pytest.mark.parametrize("bad_hash", ["", "not-a-hash", "MySecret123"])
def test_damaged_hash_returns_false_instead_of_crashing(bad_hash: str) -> None:
    """A broken users.json must not crash login; it just fails the check."""
    assert passwords.verify_password(PASSWORD, bad_hash) is False


def test_arabic_password_works() -> None:
    """Passwords are encoded as UTF-8, so Arabic letters hash and verify correctly."""
    arabic = "كلمةسرقوية123"
    hashed = passwords.hash_password(arabic)
    assert passwords.verify_password(arabic, hashed) is True
    assert passwords.verify_password("كلمةسرقوية124", hashed) is False
