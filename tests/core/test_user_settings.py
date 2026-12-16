"""Tests for core/user_settings.py: the look saved with the account."""

import pytest
from sqlalchemy.exc import IntegrityError
from support.users import new_account

from tracker.auth import accounts
from tracker.core import user_settings


@pytest.fixture(autouse=True)
def two_accounts() -> None:
    """Settings belong to an account, so the accounts must exist first."""
    new_account("ali", "MySecret123")
    new_account("sara", "HerSecret123")


def test_nothing_saved_yet() -> None:
    """A new account has no saved look: the web then uses the browser cookie."""
    assert user_settings.get_appearance("ali") is None


def test_save_and_read_back_as_text() -> None:
    """Read back as text, ready for appearance.from_mapping to check."""
    user_settings.save_appearance("ali", "dark", 1.125, "en")
    assert user_settings.get_appearance("ali") == {
        "theme": "dark",
        "font_scale": "1.125",
        "language": "en",
    }


def test_saving_again_replaces_the_old_choice() -> None:
    """One row per user: the second save updates it."""
    user_settings.save_appearance("ali", "dark", 1.0, "ar")
    user_settings.save_appearance(" ALI ", "light", 0.875, "en")
    assert user_settings.get_appearance("ali") == {
        "theme": "light",
        "font_scale": "0.875",
        "language": "en",
    }


def test_users_are_kept_apart() -> None:
    user_settings.save_appearance("ali", "dark", 1.0, "en")
    assert user_settings.get_appearance("sara") is None


def test_no_settings_for_a_missing_account() -> None:
    with pytest.raises(LookupError):
        user_settings.save_appearance("ghost", "dark", 1.0, "ar")
    assert user_settings.get_appearance("ghost") is None


def test_the_database_refuses_unknown_themes() -> None:
    """The last line of defense: even if a caller forgot to check, "pink" can't be saved."""
    with pytest.raises(IntegrityError):
        user_settings.save_appearance("ali", "pink", 1.0, "ar")


def test_settings_go_with_the_account() -> None:
    user_settings.save_appearance("ali", "dark", 1.0, "ar")
    accounts.delete_account("ali", "MySecret123", "ali")
    assert user_settings.get_appearance("ali") is None


# ---------------- accent ----------------


def test_accent_is_amber_until_chosen() -> None:
    assert user_settings.get_accent("ali") == "amber"


def test_save_and_read_back_the_accent() -> None:
    user_settings.save_accent("ali", "blue")
    assert user_settings.get_accent("ali") == "blue"
    assert user_settings.get_accent("sara") == "amber"  # another user is untouched


def test_the_accent_does_not_touch_the_rest_of_the_look() -> None:
    user_settings.save_appearance("ali", "dark", 1.125, "en")
    user_settings.save_accent("ali", "green")
    assert user_settings.get_appearance("ali") == {
        "theme": "dark",
        "font_scale": "1.125",
        "language": "en",
    }


def test_the_database_refuses_unknown_accents() -> None:
    """Even if a caller forgot to check, only the 9 names can be saved."""
    with pytest.raises(IntegrityError):
        user_settings.save_accent("ali", "#FF0000")
