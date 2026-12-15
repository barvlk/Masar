"""Tests for core/profile.py: display name, age, gender, saved per user."""

from datetime import date

import pytest
from support.users import new_account

from tracker import config
from tracker.auth import accounts
from tracker.core import profile
from tracker.core.profile import Profile, ProfileError, build_profile

TODAY = date(2026, 12, 15)


def errors_of(display_name: str = "مجيد", age: str = "22", gender: str = "male") -> list[str]:
    """The messages build_profile() raises for these values ([] if they are valid)."""
    try:
        build_profile(display_name, age, gender, TODAY)
    except ProfileError as error:
        return error.messages
    return []


# ---------------- build_profile ----------------


def test_valid_profile_saves_the_birth_year_not_the_age() -> None:
    assert build_profile("مجيد", "22", "male", TODAY) == Profile("مجيد", 2004, "male")


def test_arabic_digits_work_for_age() -> None:
    assert build_profile("سارة", "٢٥", "female", TODAY).birth_year == 2001


def test_name_spaces_are_cleaned() -> None:
    assert build_profile("  مجيد   الأحمد ", "22", "male", TODAY).display_name == "مجيد الأحمد"


@pytest.mark.parametrize("name", ["", "   ", "م" * (config.DISPLAY_NAME_MAX_LENGTH + 1)])
def test_name_length_is_checked(name: str) -> None:
    assert errors_of(display_name=name) == [profile.DISPLAY_NAME_ERROR]


@pytest.mark.parametrize("name", ["مجيد\u200f", "a\x00b", "a\u202eb"])
def test_invisible_and_control_characters_are_refused(name: str) -> None:
    """A right-to-left mark or a NUL can make a name look like a different one."""
    assert errors_of(display_name=name) == [profile.DISPLAY_NAME_CHARS_ERROR]


@pytest.mark.parametrize("age", ["", "abc", "2.5", "-20", "+20", "1e2", "9", "101", "²"])
def test_bad_ages_are_refused(age: str) -> None:
    assert errors_of(age=age) == [profile.AGE_ERROR]


@pytest.mark.parametrize("age", [str(config.AGE_MIN), str(config.AGE_MAX), " 30 "])
def test_age_edges_are_allowed(age: str) -> None:
    assert errors_of(age=age) == []


@pytest.mark.parametrize("gender", ["", "other", "MALE", "<b>"])
def test_gender_must_be_one_of_the_choices(gender: str) -> None:
    assert errors_of(gender=gender) == [profile.GENDER_ERROR]


def test_every_problem_is_listed_at_once() -> None:
    assert len(errors_of(display_name="", age="x", gender="")) == 3


def test_age_is_computed_from_the_birth_year() -> None:
    assert profile.age(Profile("مجيد", 2004, "male"), TODAY) == 22


# ---------------- saving ----------------


@pytest.fixture
def two_accounts() -> None:
    """The profile lives on the account's row, so the accounts must exist first."""
    new_account("ali", "MySecret123")
    new_account("sara", "HerSecret123")


@pytest.mark.usefixtures("two_accounts")
def test_save_and_read_back() -> None:
    saved = Profile("مجيد", 2004, "male")
    profile.save_profile("ali", saved)
    assert profile.get_profile("ali") == saved


@pytest.mark.usefixtures("two_accounts")
def test_account_without_a_profile() -> None:
    """Accounts made in the CLI have no profile: the username is used as the name."""
    assert profile.get_profile("ali") is None
    assert profile.display_name("ali") == "ali"


@pytest.mark.usefixtures("two_accounts")
def test_display_name_uses_the_profile() -> None:
    profile.save_profile("ali", Profile("مجيد", 2004, "male"))
    assert profile.display_name("ali") == "مجيد"


@pytest.mark.usefixtures("two_accounts")
def test_profiles_are_kept_apart() -> None:
    """Each user's profile is on their own row: one can't read or change the other's."""
    profile.save_profile("ali", Profile("علي", 2000, "male"))
    profile.save_profile("sara", Profile("سارة", 2001, "female"))
    assert profile.get_profile("ali").display_name == "علي"
    assert profile.get_profile("sara").display_name == "سارة"


def test_no_profile_for_a_missing_account() -> None:
    """Saving for a name with no account fails, and reading gives nothing."""
    with pytest.raises(LookupError):
        profile.save_profile("ghost", Profile("شبح", 2000, "male"))
    assert profile.get_profile("ghost") is None
    assert profile.display_name("ghost") == "ghost"


@pytest.mark.usefixtures("two_accounts")
def test_profile_goes_with_the_account() -> None:
    """Deleting the account deletes the profile (it is on the same row)."""
    profile.save_profile("ali", Profile("علي", 2000, "male"))
    accounts.delete_account("ali", "MySecret123", "ali")
    assert profile.get_profile("ali") is None
