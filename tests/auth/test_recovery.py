"""Tests for auth/recovery.py: making and checking recovery codes."""

import re

import pytest

from tracker import config
from tracker.auth import passwords, recovery

CODE_SHAPE = re.compile(r"[A-Z2-9]{4}-[A-Z2-9]{4}")


def test_codes_have_the_right_count_shape_and_alphabet() -> None:
    """8 codes like "K7QX-M2PA", without look-alike characters (0, O, 1, I, L)."""
    codes = recovery.generate_codes()
    assert len(codes) == config.RECOVERY_CODE_COUNT
    for code in codes:
        assert CODE_SHAPE.fullmatch(code), code
        assert not set(code) & set("01OIL")


def test_codes_are_random_each_time() -> None:
    """Two batches share no codes: with ~850 billion options, a repeat is near impossible."""
    assert not set(recovery.generate_codes()) & set(recovery.generate_codes())


@pytest.mark.parametrize("typed", ["k7qx-m2pa", "K7QXM2PA", " k7qx m2pa ", "K7QX - M2PA"])
def test_normalize_code_accepts_common_typing(typed: str) -> None:
    """Case, spaces and dashes don't matter."""
    assert recovery.normalize_code(typed) == "K7QXM2PA"


def test_hashes_never_contain_the_code() -> None:
    """Codes are stored like passwords: only bcrypt hashes."""
    codes = recovery.generate_codes()
    for code, code_hash in zip(codes, recovery.hash_codes(codes), strict=True):
        assert code_hash.startswith("$2b$")
        assert recovery.normalize_code(code) not in code_hash


@pytest.fixture
def dummy() -> str:
    """A throwaway hash used for padding, like accounts._dummy_hash."""
    return passwords.hash_password("dummy-0")


def test_find_matching_code_returns_its_position(dummy: str) -> None:
    """The right code is found at its index, typed in any format."""
    codes = recovery.generate_codes()
    hashes = recovery.hash_codes(codes)
    assert recovery.find_matching_code(codes[5].lower(), hashes, dummy) == 5


def test_find_matching_code_returns_none_for_a_wrong_code(dummy: str) -> None:
    """A code that isn't in the list matches nothing."""
    hashes = recovery.hash_codes(recovery.generate_codes())
    assert recovery.find_matching_code("AAAA-AAAA", hashes, dummy) is None


def test_always_checks_the_same_number_of_hashes(
    dummy: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Timing protection: 1 code left or 8, found early or not, the work is the same."""
    codes = recovery.generate_codes()
    hashes = recovery.hash_codes(codes)
    calls: list[str] = []
    real_verify = passwords.verify_password

    def counting_verify(password: str, stored_hash: str) -> bool:
        calls.append(stored_hash)
        return real_verify(password, stored_hash)

    monkeypatch.setattr(recovery.passwords, "verify_password", counting_verify)
    for code_hashes, code in [(hashes, codes[0]), (hashes[:1], "AAAA-AAAA"), ([], codes[0])]:
        calls.clear()
        recovery.find_matching_code(code, code_hashes, dummy)
        assert len(calls) == config.RECOVERY_CODE_COUNT


def test_padding_can_never_match(dummy: str) -> None:
    """Even if someone types the dummy's secret, an empty list matches nothing."""
    assert recovery.find_matching_code("DUMMY0", [], passwords.hash_password("DUMMY0")) is None
