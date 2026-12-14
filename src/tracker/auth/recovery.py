"""Recovery codes: one-time codes that let a user reset a forgotten password.

There is no email, so these codes are the only way back into an account.
They are shown to the user once, and only their bcrypt hashes are saved,
exactly like passwords. This module only makes and checks codes; saving
them is done by accounts.py.
"""

import re
import secrets

from tracker import config
from tracker.auth import passwords

# No 0/O, 1/I/L: they look alike, and users copy these codes by hand.
_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def generate_codes() -> list[str]:
    """Return RECOVERY_CODE_COUNT new random codes, formatted like "K7QX-M2PA"."""
    return [_new_code() for _ in range(config.RECOVERY_CODE_COUNT)]


def hash_codes(codes: list[str]) -> list[str]:
    """Return the bcrypt hash of each code, ready to save (the codes themselves never are)."""
    return [passwords.hash_password(normalize_code(code)) for code in codes]


def normalize_code(code: str) -> str:
    """Turn what the user typed into the stored form: "k7qx m2pa" -> "K7QXM2PA"."""
    return re.sub(r"[\s\-]", "", code).upper()


def find_matching_code(code: str, code_hashes: list[str], dummy_hash: str) -> int | None:
    """Return the position of the hash that matches `code`, or None if none does.

    Always runs exactly RECOVERY_CODE_COUNT bcrypt checks (padding with `dummy_hash`)
    and never stops early, so the time taken doesn't reveal whether the user exists,
    how many codes they have left, or which code matched.
    """
    typed = normalize_code(code)
    padding = [dummy_hash] * max(0, config.RECOVERY_CODE_COUNT - len(code_hashes))

    match: int | None = None
    for index, stored_hash in enumerate(code_hashes + padding):
        # Check every hash, even after a match, to keep the timing the same.
        if passwords.verify_password(typed, stored_hash) and match is None:
            match = index
    # A match inside the padding would mean the dummy hash matched: never accept that.
    return match if match is not None and match < len(code_hashes) else None


def _new_code() -> str:
    """Make one random code. secrets (not random) is unpredictable, as security needs."""
    chars = "".join(secrets.choice(_ALPHABET) for _ in range(config.RECOVERY_CODE_LENGTH))
    half = config.RECOVERY_CODE_LENGTH // 2
    return f"{chars[:half]}-{chars[half:]}"
