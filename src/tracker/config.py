"""Project-wide settings: file paths and constants.

Every other module imports its settings from here, so a rule (like the
minimum password length) is defined once and changed in one place.
"""

from pathlib import Path
from typing import Final

# ---------------- Paths ----------------

# config.py lives in <project>/src/tracker/, so going up 3 levels gives the project root.
# Building paths from __file__ (not the current folder) means the app finds its data
# no matter which folder you run it from.
PROJECT_ROOT: Final[Path] = Path(__file__).resolve().parents[2]

# All user data lives here. This folder is in .gitignore and never uploaded.
DATA_DIR: Final[Path] = PROJECT_ROOT / "data"

# Each user gets their own folder inside this one: data/users/<username>/
USERS_DIR: Final[Path] = DATA_DIR / "users"

# The database (Phase 3). A SQLite file inside data/ (git-ignored, like all user data)
# while developing; on the server, the MASAR_DATABASE_URL environment variable points
# to Postgres instead (see storage/database.py).
DATABASE_FILE: Final[Path] = DATA_DIR / "masar.db"

# ---------------- Account rules ----------------

USERNAME_MIN_LENGTH: Final[int] = 3
USERNAME_MAX_LENGTH: Final[int] = 20
# Only English letters, digits and underscore. This blocks characters like "/" or ".."
# that could be used to reach other users' folders (path traversal).
USERNAME_PATTERN: Final[str] = r"^[a-z0-9_]+$"

PASSWORD_MIN_LENGTH: Final[int] = 8
# bcrypt ignores everything after 72 bytes, so we cap the length well below that.
PASSWORD_MAX_LENGTH: Final[int] = 64
# A character can take more than 1 byte (Arabic = 2, emoji = 4), so 64 characters
# can still exceed 72 bytes. We check the byte size too, so no part of a password is ignored.
PASSWORD_MAX_BYTES: Final[int] = 72
# bcrypt work factor: each +1 doubles the time to hash. 12 takes about 0.25 s, slow enough
# to stop mass guessing but unnoticeable at login. Tests lower it to stay fast (tests/conftest.py).
BCRYPT_ROUNDS: int = 12

# After this many wrong passwords in a row, the account is locked for a while.
MAX_LOGIN_ATTEMPTS: Final[int] = 5
LOCKOUT_MINUTES: Final[int] = 15

# ---------------- Web (Phase 3) ----------------
# A web session ends after this many days without any request (idle timeout).
# Long on purpose: the user asked not to log in every time. Logging out ends it at once,
# and every page shows whose account is open (so a shared device is noticed).
SESSION_IDLE_DAYS: Final[int] = 30
# ...and after this many days in total, even if used every day, so a stolen
# session can't live forever. Then the user logs in once more.
SESSION_MAX_DAYS: Final[int] = 90
# Rate limits per IP address: (max requests, window in seconds). These sit ON TOP of the
# per-account lockout: the lockout protects one account, these slow down one attacker
# who tries many accounts (or locks other people out on purpose).
LOGIN_RATE_LIMIT: Final[tuple[int, int]] = (10, 5 * 60)
SIGNUP_RATE_LIMIT: Final[tuple[int, int]] = (5, 60 * 60)
# Friend requests, per ACCOUNT: nobody can flood someone's page or try long lists of names.
FRIEND_RATE_LIMIT: Final[tuple[int, int]] = (10, 60 * 60)

# Emails sent by Masar ("forgot password" and "resend the link") are limited twice:
# per IP address, and per email address. The second one matters: an attacker who
# keeps changing IP still can't flood one person's inbox.
EMAIL_IP_RATE_LIMIT: Final[tuple[int, int]] = (10, 60 * 60)
EMAIL_ADDRESS_RATE_LIMIT: Final[tuple[int, int]] = (3, 60 * 60)

# ---------------- Email ----------------

# The longest address the email standards allow (RFC 5321).
EMAIL_MAX_LENGTH: Final[int] = 254
# How long a link in an email works. Reset links are short on purpose: whoever opens
# one can take over the account, so a forgotten email in an inbox shouldn't stay useful.
EMAIL_VERIFY_HOURS: Final[int] = 24
PASSWORD_RESET_MINUTES: Final[int] = 30
# The site's address while developing, used in email links when MASAR_DEV=1 and
# MASAR_BASE_URL isn't set. On the server MASAR_BASE_URL is required.
DEV_BASE_URL: Final[str] = "http://127.0.0.1:8000"

# ---------------- Data ----------------

# Used to decide what "today" means for streaks and daily entries.
DEFAULT_TIMEZONE: Final[str] = "Asia/Riyadh"

# First day of the week for weekly stats and reports, using Python's numbering
# (date.weekday(): Monday = 0 ... Sunday = 6). Sunday is the first day of the week in Saudi Arabia.
WEEK_START: Final[int] = 6

# A correlation needs at least this many days where both fields were logged.
# With fewer, chance alone easily gives a big number (with 5 days, even r = 0.8 can be luck).
CORRELATION_MIN_DAYS: Final[int] = 14

# The field types a category can have.
FIELD_TYPES: Final[tuple[str, ...]] = ("number", "text", "yes/no", "scale")
SCALE_MIN: Final[int] = 1
SCALE_MAX: Final[int] = 5
# Largest value a number field accepts. Far above any real daily value (minutes, pages,
# steps), but small enough that adding up years of entries can never overflow to inf.
NUMBER_MAX: Final[int] = 1_000_000

# The largest sensible value for ONE entry, per unit (goals have GOAL_MAX, below). A field
# whose unit isn't here (a unit the user typed, like "km") gets NUMBER_MAX.
# core/units.py reads these; nothing else should repeat the numbers.
UNIT_MAX: Final[dict[str, int]] = {
    "minutes": 24 * 60,  # a whole day
    "hours": 24,
    "lessons": 100,
    "pages": 2_000,
    "cups": 50,
    "steps": 150_000,  # about a 100 km walk: more is not a day, it's a typo
}
# The largest GOAL per unit, as (a day, a week). Smaller than UNIT_MAX on purpose:
# one long day can happen (14 hours of study before an exam) and may be logged, but as
# a goal for EVERY day it can't be met, so it only discourages. A week allows 7 days of
# the daily goal. Units not here (typed by the user, or none) get GOAL_MAX_OTHER.
# core/units.goal_max reads these; nothing else should repeat the numbers.
GOAL_MAX: Final[dict[str, tuple[int, int]]] = {
    "minutes": (12 * 60, 84 * 60),  # 12 hours a day, 84 a week
    "hours": (12, 84),
    "lessons": (10, 50),
    "pages": (300, 1_500),
    "cups": (15, 100),
    "steps": (40_000, 200_000),
}
GOAL_MAX_OTHER: Final[tuple[int, int]] = (10_000, 70_000)

# Units of TIME: a day has only 24 hours, so for these the TOTAL of one field over
# one day is checked too (20 hours of sleep + another 10 the same day is refused).
# Every unit in UNIT_MAX must also be ABOVE 0: "0 minutes of study" isn't studying,
# yet it would count the day in the streak and in "your week" (core/units.allows_zero).
TIME_UNITS: Final[frozenset[str]] = frozenset({"minutes", "hours"})
# Profile (set at sign-up): the name we call the user by, their age and gender.
# Age and gender let later steps suggest categories; they are never shown to anyone else.
DISPLAY_NAME_MAX_LENGTH: Final[int] = 30
AGE_MIN: Final[int] = 10
AGE_MAX: Final[int] = 100
GENDERS: Final[tuple[str, ...]] = ("male", "female")
# Longest value a text field accepts. Enough for a note, but stops someone pasting a whole book.
TEXT_MAX_LENGTH: Final[int] = 200

# Category limits. Names live inside JSON/CSV (never in a file path), so Arabic is fine.
CATEGORY_NAME_MAX_LENGTH: Final[int] = 30
FIELD_NAME_MAX_LENGTH: Final[int] = 30
MAX_FIELDS_PER_CATEGORY: Final[int] = 10

# Long-format columns: one row per (entry, field), so any category fits the same file.
ENTRY_COLUMNS: Final[tuple[str, ...]] = ("entry_id", "date", "category", "field", "value")

# ---------------- Library (resources) ----------------

# One row per resource in data/users/<username>/resources.csv.
RESOURCE_COLUMNS: Final[tuple[str, ...]] = (
    "resource_id",
    "category",
    "title",
    "url",
    "rating",
    "note",
)
RESOURCE_TITLE_MAX_LENGTH: Final[int] = 100
# Long enough for real links (with tracking parts), short enough to stop junk.
URL_MAX_LENGTH: Final[int] = 500
# The only link types we accept. "javascript:" or "data:" links can run code when clicked.
ALLOWED_URL_SCHEMES: Final[tuple[str, ...]] = ("http", "https")
# What a resource is (optional). Saved by key; each language names them (ui/web/labels.py).
RESOURCE_KINDS: Final[tuple[str, ...]] = ("explainer", "exercise", "person", "book")
# The export adds the columns that came after resources.csv (kind, subject, archived)
# at the END, so the old columns keep their places for anything that reads them.
RESOURCE_EXPORT_COLUMNS: Final[tuple[str, ...]] = (*RESOURCE_COLUMNS, "kind", "subject", "archived")
# A resource can name the subject it explains ("رياضيات"), for paths with a "subject" field.
SUBJECT_FIELD_KEY: Final[str] = "subject"
SUBJECT_MAX_LENGTH: Final[int] = 100
