"""Tests for auth/rules.py: username and password validation."""

import pytest

from tracker.auth import rules

# ---------------- normalize_username ----------------


def test_normalize_lowercases_and_strips_spaces() -> None:
    """ " Ali " and "ali" must end up as the same account."""
    assert rules.normalize_username("  Ali_99 ") == "ali_99"


# ---------------- validate_username ----------------


@pytest.mark.parametrize("username", ["ali", "abdulmajeed_2025", "a_1", "x" * 20])
def test_valid_usernames_have_no_errors(username: str) -> None:
    """Letters, digits and underscore within 3-20 characters are accepted."""
    assert rules.validate_username(username) == []


@pytest.mark.parametrize("username", ["", "ab", "x" * 21])
def test_username_with_wrong_length_is_rejected(username: str) -> None:
    """Too short or too long usernames get the length error."""
    assert rules.USERNAME_LENGTH_ERROR in rules.validate_username(username)


@pytest.mark.parametrize(
    "username",
    [
        "../admin",  # path traversal: climbing out of the users folder
        "ali/bob",  # path separator
        "ali\\bob",  # Windows path separator
        "ali bob",  # space
        "ali.bob",  # dot
        "علي_123",  # Arabic letters (not allowed in folder names we create)
        "Ali",  # uppercase: must be normalized first
        "ali\n",  # trailing newline: "$" alone would let this pass
    ],
)
def test_username_with_bad_characters_is_rejected(username: str) -> None:
    """Anything outside a-z, 0-9 and _ gets the characters error."""
    assert rules.USERNAME_CHARS_ERROR in rules.validate_username(username)


def test_username_reports_all_problems_at_once() -> None:
    """A short username with a bad character gets both errors together."""
    errors = rules.validate_username("a/")
    assert rules.USERNAME_LENGTH_ERROR in errors
    assert rules.USERNAME_CHARS_ERROR in errors


# ---------------- validate_password ----------------


@pytest.mark.parametrize(
    "password",
    [
        "abcdefg1",  # exactly 8 characters
        "a1" * 32,  # exactly 64 characters
        "كلمةسرقوية123",  # Arabic letters are letters too
        "ب" * 35 + "12",  # exactly 72 bytes: the most bcrypt reads
    ],
)
def test_strong_passwords_have_no_errors(password: str) -> None:
    """Passwords that follow every rule return an empty list."""
    assert rules.validate_password(password) == []


@pytest.mark.parametrize("password", ["abc123", "abcdef1", "a1" * 32 + "x"])
def test_password_with_wrong_length_is_rejected(password: str) -> None:
    """Shorter than 8 or longer than 64 characters gets the length error."""
    assert rules.PASSWORD_LENGTH_ERROR in rules.validate_password(password)


def test_password_over_72_bytes_is_rejected() -> None:
    """41 Arabic characters pass the length check but are 81 bytes, over bcrypt's limit."""
    password = "ب" * 40 + "1"
    assert len(password) <= 64
    assert rules.validate_password(password) == [rules.PASSWORD_BYTES_ERROR]


def test_password_without_digit_is_rejected() -> None:
    """Letters only is not enough."""
    assert rules.validate_password("onlyletters") == [rules.PASSWORD_DIGIT_ERROR]


def test_password_without_letter_is_rejected() -> None:
    """Digits only is not enough."""
    assert rules.validate_password("12345678") == [rules.PASSWORD_LETTER_ERROR]


def test_password_reports_all_problems_at_once() -> None:
    """A short password with no digit gets both errors, so the user fixes them together."""
    errors = rules.validate_password("abc")
    assert rules.PASSWORD_LENGTH_ERROR in errors
    assert rules.PASSWORD_DIGIT_ERROR in errors
