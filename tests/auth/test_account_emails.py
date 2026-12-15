"""Tests for the email part of auth/accounts.py: confirming the address, fixing a
mistyped one, and resetting a forgotten password."""

from datetime import UTC, datetime, timedelta

import pytest
from support.users import PASSWORD, email_of, new_account

from tracker import config
from tracker.auth import accounts, sessions

START = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
NEW_PASSWORD = "Recovered789"


@pytest.fixture
def ali() -> str:
    """A NEW account 'ali', email not confirmed yet."""
    return new_account("ali", verified=False)


def is_verified(name: str) -> bool:
    return accounts.account_summary(name)["email_verified"]


# ---------------- confirming the email ----------------


def test_the_link_confirms_the_email(ali: str) -> None:
    token, address = accounts.verification_link_token("ali", now=START)
    assert address == email_of("ali")
    assert accounts.verify_email(token, now=START) == "ali"
    assert is_verified("ali")


def test_a_confirmation_link_works_once(ali: str) -> None:
    token, _ = accounts.verification_link_token("ali", now=START)
    accounts.verify_email(token, now=START)
    assert accounts.verify_email(token, now=START) is None


def test_an_expired_confirmation_link_is_refused(ali: str) -> None:
    token, _ = accounts.verification_link_token("ali", now=START)
    too_late = START + timedelta(hours=config.EMAIL_VERIFY_HOURS)
    assert accounts.verify_email(token, now=too_late) is None
    assert not is_verified("ali")


def test_sending_again_cancels_the_first_link(ali: str) -> None:
    first, _ = accounts.verification_link_token("ali", now=START)
    second, _ = accounts.verification_link_token("ali", now=START)
    assert accounts.verify_email(first, now=START) is None
    assert accounts.verify_email(second, now=START) == "ali"


def test_nothing_to_send_once_confirmed_or_for_nobody(ali: str) -> None:
    token, _ = accounts.verification_link_token("ali", now=START)
    accounts.verify_email(token, now=START)
    assert accounts.verification_link_token("ali", now=START) is None
    assert accounts.verification_link_token("nobody", now=START) is None


# ---------------- fixing a mistyped address ----------------


def test_a_mistyped_email_can_be_fixed_before_confirming(ali: str) -> None:
    old_token, _ = accounts.verification_link_token("ali", now=START)
    new_token, address = accounts.change_unverified_email("ali", " Right@Example.com ", now=START)
    assert address == "right@example.com"
    assert accounts.verify_email(old_token, now=START) is None  # sent to the wrong inbox
    assert accounts.verify_email(new_token, now=START) == "ali"
    assert accounts.account_summary("ali")["email"] == "right@example.com"


def test_a_confirmed_email_cannot_be_changed_this_way() -> None:
    new_account("ali")  # confirmed
    with pytest.raises(accounts.AccountError) as error:
        accounts.change_unverified_email("ali", "other@example.com", now=START)
    assert error.value.messages == [accounts.ALREADY_VERIFIED_MESSAGE]


def test_cannot_change_to_someone_elses_email(ali: str) -> None:
    new_account("sara")
    with pytest.raises(accounts.AccountError) as error:
        accounts.change_unverified_email("ali", "SARA@example.com", now=START)
    assert error.value.messages == [accounts.EMAIL_TAKEN_MESSAGE]
    assert accounts.account_summary("ali")["email"] == email_of("ali")


def test_cannot_change_to_a_malformed_email(ali: str) -> None:
    with pytest.raises(accounts.AccountError) as error:
        accounts.change_unverified_email("ali", "not-an-email", now=START)
    assert error.value.messages == [accounts.rules.EMAIL_ERROR]


# ---------------- forgot password ----------------


def test_reset_sets_the_new_password(ali: str) -> None:
    token, address = accounts.password_reset_token(" ALI@example.com ", now=START)
    assert address == email_of("ali")
    assert accounts.reset_password(token, NEW_PASSWORD, now=START) == ("ali", email_of("ali"))
    assert accounts.login("ali", NEW_PASSWORD) == "ali"
    with pytest.raises(accounts.LoginError):
        accounts.login("ali", PASSWORD)


def test_unregistered_email_gets_no_token(ali: str) -> None:
    """None, and the PAGE answers the same as for a real address (tested in the web tests)."""
    assert accounts.password_reset_token("nobody@example.com", now=START) is None
    assert accounts.password_reset_token("not-an-email", now=START) is None


def test_a_used_reset_link_is_refused(ali: str) -> None:
    token, _ = accounts.password_reset_token(email_of("ali"), now=START)
    accounts.reset_password(token, NEW_PASSWORD, now=START)
    with pytest.raises(accounts.AccountError) as error:
        accounts.reset_password(token, "Another123", now=START)
    assert error.value.messages == [accounts.RESET_LINK_INVALID_MESSAGE]
    assert accounts.login("ali", NEW_PASSWORD) == "ali"  # unchanged by the second try


def test_an_expired_reset_link_is_refused(ali: str) -> None:
    token, _ = accounts.password_reset_token(email_of("ali"), now=START)
    too_late = START + timedelta(minutes=config.PASSWORD_RESET_MINUTES)
    assert not accounts.reset_link_is_valid(token, now=too_late)
    with pytest.raises(accounts.AccountError) as error:
        accounts.reset_password(token, NEW_PASSWORD, now=too_late)
    assert error.value.messages == [accounts.RESET_LINK_INVALID_MESSAGE]
    assert accounts.login("ali", PASSWORD) == "ali"


def test_a_new_reset_request_cancels_the_old_link(ali: str) -> None:
    old, _ = accounts.password_reset_token(email_of("ali"), now=START)
    new, _ = accounts.password_reset_token(email_of("ali"), now=START)
    assert not accounts.reset_link_is_valid(old, now=START)
    assert accounts.reset_link_is_valid(new, now=START)


def test_a_weak_password_does_not_spend_the_link(ali: str) -> None:
    token, _ = accounts.password_reset_token(email_of("ali"), now=START)
    with pytest.raises(accounts.AccountError, match="Password must"):
        accounts.reset_password(token, "weak", now=START)
    assert accounts.reset_link_is_valid(token, now=START)


def test_reset_logs_out_everywhere_and_clears_the_lock(ali: str) -> None:
    session = sessions.start_session("ali", now=START)
    for _ in range(config.MAX_LOGIN_ATTEMPTS):
        with pytest.raises(accounts.LoginError):
            accounts.login("ali", "Wrong12345", now=START)
    token, _ = accounts.password_reset_token(email_of("ali"), now=START)
    accounts.reset_password(token, NEW_PASSWORD, now=START)
    assert sessions.session_username(session, now=START) is None
    assert accounts.login("ali", NEW_PASSWORD, now=START) == "ali"  # not locked any more


def test_opening_a_reset_link_also_confirms_the_email(ali: str) -> None:
    """Only the inbox's owner could open it, so it proves the address too."""
    token, _ = accounts.password_reset_token(email_of("ali"), now=START)
    accounts.reset_password(token, NEW_PASSWORD, now=START)
    assert is_verified("ali")


def test_reset_touches_only_its_own_account(ali: str) -> None:
    new_account("sara", "HerSecret123")
    sara_session = sessions.start_session("sara", now=START)
    token, _ = accounts.password_reset_token(email_of("ali"), now=START)
    accounts.reset_password(token, NEW_PASSWORD, now=START)
    assert accounts.login("sara", "HerSecret123") == "sara"
    assert sessions.session_username(sara_session, now=START) == "sara"
