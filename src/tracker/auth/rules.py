"""Rules for usernames and passwords.

This module only checks input. It does not save, hash or look anything up,
so both the CLI and the web app can reuse the same rules.

Each validate_* function returns a list of error messages:
an empty list means the input is valid.
"""

import re

from tracker import config

# All user-facing messages live here, so they are easy to find and translate later.
USERNAME_LENGTH_ERROR = (
    f"Username must be {config.USERNAME_MIN_LENGTH}-{config.USERNAME_MAX_LENGTH} characters long."
)
USERNAME_CHARS_ERROR = "Username may only contain English letters, digits and underscore (_)."
PASSWORD_LENGTH_ERROR = (
    f"Password must be {config.PASSWORD_MIN_LENGTH}-{config.PASSWORD_MAX_LENGTH} characters long."
)
PASSWORD_BYTES_ERROR = "Password is too long. Use fewer non-English characters or emoji."
PASSWORD_LETTER_ERROR = "Password must contain at least one letter."
PASSWORD_DIGIT_ERROR = "Password must contain at least one digit."

# Compile once when the module loads, instead of on every call.
_USERNAME_REGEX = re.compile(config.USERNAME_PATTERN)


def normalize_username(raw: str) -> str:
    """Return the username in its standard form: no outer spaces, all lowercase.

    Call this before validating or saving, so "Ali" and " ali " become the
    same account instead of two different ones.
    """
    return raw.strip().lower()


def validate_username(username: str) -> list[str]:
    """Check a username that was already normalized. Return a list of problems.

    Only English letters, digits and "_" are allowed. This blocks "/", "\\" and ".."
    so a username can never point to another user's folder (path traversal).
    """
    errors: list[str] = []

    if not config.USERNAME_MIN_LENGTH <= len(username) <= config.USERNAME_MAX_LENGTH:
        errors.append(USERNAME_LENGTH_ERROR)

    # fullmatch, not match: "$" in a regex also accepts a trailing "\n",
    # so match() would let "ali\n" through. fullmatch requires the WHOLE text to fit.
    if _USERNAME_REGEX.fullmatch(username) is None:
        errors.append(USERNAME_CHARS_ERROR)

    return errors


def validate_password(password: str) -> list[str]:
    """Check password strength. Return a list of problems (empty list = strong enough).

    Rules: 8-64 characters, at most 72 bytes, at least one letter and one digit.
    """
    errors: list[str] = []

    if not config.PASSWORD_MIN_LENGTH <= len(password) <= config.PASSWORD_MAX_LENGTH:
        errors.append(PASSWORD_LENGTH_ERROR)
    # len() counts characters, but bcrypt counts bytes. Arabic letters take 2 bytes each,
    # so a password can pass the length check and still be cut off silently by bcrypt.
    elif len(password.encode("utf-8")) > config.PASSWORD_MAX_BYTES:
        errors.append(PASSWORD_BYTES_ERROR)

    if not any(char.isalpha() for char in password):
        errors.append(PASSWORD_LETTER_ERROR)

    if not any(char.isdigit() for char in password):
        errors.append(PASSWORD_DIGIT_ERROR)

    return errors
