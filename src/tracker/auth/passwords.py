"""Password hashing and checking with bcrypt.

We never store a password itself, only its bcrypt hash. A hash cannot be turned
back into the password; to check a login we hash what the user typed and compare.

All bcrypt code lives here, so if we ever change the hashing library,
this is the only file that changes.
"""

import bcrypt

from tracker import config


def hash_password(password: str) -> str:
    """Return a bcrypt hash of the password, ready to save in a JSON file.

    Each call uses a new random salt, so the same password gives a different
    hash every time. The salt is stored inside the hash, so we don't save it separately.
    The password must already pass rules.validate_password (at most 72 bytes).
    """
    # bcrypt works on bytes, not text, so we encode the str to UTF-8 bytes first.
    salt = bcrypt.gensalt(rounds=config.BCRYPT_ROUNDS)
    hashed = bcrypt.hashpw(password.encode("utf-8"), salt)
    # JSON can't store bytes, so we decode the hash back to a normal str.
    return hashed.decode("utf-8")


def verify_password(password: str, stored_hash: str) -> bool:
    """Return True if the password matches the stored hash, otherwise False.

    Uses bcrypt.checkpw, which reads the salt from the stored hash and compares
    in constant time (the check takes the same time no matter how close a guess is).
    """
    try:
        return bcrypt.checkpw(password.encode("utf-8"), stored_hash.encode("utf-8"))
    except ValueError:
        # A damaged or non-bcrypt hash (or a password over 72 bytes) raises ValueError.
        # We treat it as "wrong password" so a bad file can't crash the login screen.
        return False
