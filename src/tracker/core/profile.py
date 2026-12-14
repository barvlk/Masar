"""The user's profile: the name we call them by, their age and their gender.

Separate from auth/ on purpose: auth/ only knows what is needed to log in (username
and password hash). This is personal data about the user, kept in their own folder
(data/users/<username>/profile.json), included in the export, and removed with the
account. The username stays the login key; the display name is what the app shows.

Age is asked, but the BIRTH YEAR is saved: an age is out of date a year later,
a birth year isn't. The age shown is then always computed from today.
"""

import re
import unicodedata
from dataclasses import asdict, dataclass
from datetime import date

from tracker import config
from tracker.storage import file_storage

PROFILE_FILENAME = "profile.json"

# English messages, like the rest of core/ (the web translates them in labels.py).
DISPLAY_NAME_ERROR = f"Name must be 1-{config.DISPLAY_NAME_MAX_LENGTH} characters."
DISPLAY_NAME_CHARS_ERROR = "Name can't contain control characters."
AGE_ERROR = f"Age must be a whole number from {config.AGE_MIN} to {config.AGE_MAX}."
GENDER_ERROR = "Choose a gender."


class ProfileError(Exception):
    """Raised when profile values are invalid. `messages` holds every problem."""

    def __init__(self, messages: list[str]) -> None:
        """Keep the full list so the form can show each problem on its own line."""
        super().__init__(" ".join(messages))
        self.messages = messages


@dataclass(frozen=True)
class Profile:
    """What the app knows about the person behind an account."""

    display_name: str
    birth_year: int
    gender: str  # one of config.GENDERS


def build_profile(display_name: str, age: str, gender: str, today: date) -> Profile:
    """Check the typed values and return a Profile. Raises ProfileError listing every problem.

    `age` is the text from the form, so Arabic digits ("٢٥") work too.
    """
    errors: list[str] = []
    name = clean_display_name(display_name)
    if not 1 <= len(name) <= config.DISPLAY_NAME_MAX_LENGTH:
        errors.append(DISPLAY_NAME_ERROR)
    elif any(unicodedata.category(char).startswith("C") for char in name):
        # "C" = control and invisible format characters (new lines, direction marks...):
        # they can make a name look like something else, or break the layout.
        errors.append(DISPLAY_NAME_CHARS_ERROR)
    years = _parse_age(age)
    if years is None:
        errors.append(AGE_ERROR)
    if gender not in config.GENDERS:
        errors.append(GENDER_ERROR)
    # "years is None" is already in errors; repeating it tells the reader (and type
    # checkers) that below this line years is a real number.
    if errors or years is None:
        raise ProfileError(errors)
    return Profile(display_name=name, birth_year=today.year - years, gender=gender)


def clean_display_name(display_name: str) -> str:
    """Trim the name and squeeze runs of spaces: "  مجيد   الأحمد " -> "مجيد الأحمد"."""
    return re.sub(r"\s+", " ", display_name).strip()


def age(profile: Profile, today: date) -> int:
    """The user's age this year.

    It may be one too high before their birthday: only the year is kept, on purpose.
    """
    return today.year - profile.birth_year


def save_profile(username: str, profile: Profile) -> None:
    """Write the profile to the user's own folder (user_file guards against other folders)."""
    file_storage.write_json(file_storage.user_file(username, PROFILE_FILENAME), asdict(profile))


def get_profile(username: str) -> Profile | None:
    """Return the saved profile, or None (accounts made in the CLI have none)."""
    data = file_storage.read_json(file_storage.user_file(username, PROFILE_FILENAME))
    if not data:
        return None
    return Profile(
        display_name=str(data["display_name"]),
        birth_year=int(data["birth_year"]),
        gender=str(data["gender"]),
    )


def display_name(username: str) -> str:
    """The name to greet the user with: their chosen name, or the username if none."""
    profile = get_profile(username)
    return profile.display_name if profile else username


def _parse_age(text: str) -> int | None:
    """Return the age as an int if it is a whole number in range, else None."""
    text = text.strip()
    # isdecimal() is True for Arabic digits too, and int("٢٥") == 25.
    # It refuses "2.5", "-3", "1e2" and "" (int() would accept " +25 ").
    if not text.isdecimal():
        return None
    years = int(text)
    return years if config.AGE_MIN <= years <= config.AGE_MAX else None
