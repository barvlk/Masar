"""Rules for usernames, passwords and email addresses.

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

EMAIL_ERROR = "Enter a valid email address, like name@example.com."

# Compile once when the module loads, instead of on every call.
_USERNAME_REGEX = re.compile(config.USERNAME_PATTERN)
# Something before "@", then a domain with at least one dot ("gmail.com"), no spaces.
# Deliberately simple: the real proof that an address works is the verification link.
_EMAIL_REGEX = re.compile(r"[^@\s]+@[^@\s.]+(\.[^@\s.]+)+")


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


def normalize_email(raw: str) -> str:
    """Return the email in its standard form: no outer spaces, all lowercase.

    Done before saving AND before every comparison, so "Ali@Gmail.com " and
    "ali@gmail.com" are the same address and can't make two accounts.
    """
    return raw.strip().lower()


def validate_email(email: str) -> list[str]:
    """Check an email that was already normalized. Return a list of problems.

    The web form checks too (type="email"), but anyone can skip the browser and post
    anything, so THIS is the check that counts.
    """
    too_long = len(email) > config.EMAIL_MAX_LENGTH
    # Control characters (new lines...) could break an email header: never allowed.
    hidden = any(ord(char) < 32 or ord(char) == 127 for char in email)
    if too_long or hidden or _EMAIL_REGEX.fullmatch(email) is None:
        return [EMAIL_ERROR]
    return []
