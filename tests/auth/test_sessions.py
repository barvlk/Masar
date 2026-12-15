"""Tests for auth/sessions.py: server-side sessions, their timeouts, and logging out."""

import hashlib
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select
from support.users import new_account

from tracker import config
from tracker.auth import accounts, sessions
from tracker.storage import database as db

PASSWORD = "MySecret123"
START = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)


@pytest.fixture
def ali() -> str:
    """The confirmed account 'ali'."""
    return new_account("ali", PASSWORD)


@pytest.fixture
def token(ali: str) -> str:
    """A live session token for 'ali', started at START."""
    return sessions.start_session("ali", now=START)


def session_count() -> int:
    """How many session rows are saved, for everyone."""
    with db.get_engine().connect() as conn:
        return conn.execute(select(func.count()).select_from(db.sessions)).scalar_one()


def last_seen(token: str) -> datetime:
    """The saved last_seen time of the token's session."""
    session_id = hashlib.sha256(token.encode()).hexdigest()
    with db.get_engine().connect() as conn:
        value = conn.execute(
            select(db.sessions.c.last_seen).where(db.sessions.c.id == session_id)
        ).scalar_one()
    return db.as_utc(value)


# ---------------- start and look up ----------------


def test_a_new_session_belongs_to_its_user(token: str) -> None:
    assert sessions.session_username(token, now=START) == "ali"


def test_the_name_is_normalized(ali: str) -> None:
    """ " ALI " is the same account as "ali", like everywhere else."""
    token = sessions.start_session(" ALI ", now=START)
    assert sessions.session_username(token, now=START) == "ali"


def test_each_login_gets_a_different_long_token(ali: str) -> None:
    first = sessions.start_session("ali", now=START)
    second = sessions.start_session("ali", now=START)
    assert first != second
    assert len(first) >= 40  # 32 random bytes as text: impossible to guess


def test_only_the_fingerprint_is_saved(token: str) -> None:
    """A leaked database holds no usable tokens: only their sha256."""
    assert token.encode() not in config.DATABASE_FILE.read_bytes()
    with db.get_engine().connect() as conn:
        saved_id = conn.execute(select(db.sessions.c.id)).scalar_one()
    assert saved_id == hashlib.sha256(token.encode()).hexdigest()


def test_no_session_for_an_account_that_does_not_exist() -> None:
    with pytest.raises(LookupError):
        sessions.start_session("ghost", now=START)
    assert session_count() == 0


@pytest.mark.parametrize("junk", [None, "", "made-up-token", 42, ["list"]])
def test_junk_tokens_belong_to_nobody(token: str, junk: object) -> None:
    """Whatever is in the cookie, only a real live token gets a user."""
    assert sessions.session_username(junk, now=START) is None


def test_two_users_never_mix(token: str) -> None:
    new_account("sara", "HerSecret123")
    sara_token = sessions.start_session("sara", now=START)
    assert sessions.session_username(token, now=START) == "ali"
    assert sessions.session_username(sara_token, now=START) == "sara"


# ---------------- timeouts ----------------


def test_idle_timeout_ends_the_session(token: str) -> None:
    almost = START + timedelta(days=config.SESSION_IDLE_DAYS) - timedelta(minutes=1)
    assert sessions.session_username(token, now=almost) == "ali"
    idle = almost + timedelta(days=config.SESSION_IDLE_DAYS)
    assert sessions.session_username(token, now=idle) is None
    assert session_count() == 0  # the expired row was deleted when found


def test_using_the_session_keeps_it_alive(token: str) -> None:
    """A request every 20 days never hits the 30-day idle limit."""
    now = START
    for _ in range(3):
        now += timedelta(days=20)
        assert sessions.session_username(token, now=now) == "ali"


def test_even_a_busy_session_ends_after_the_total_limit(token: str) -> None:
    """Used every day or not, a session dies after SESSION_MAX_DAYS (stolen ones too)."""
    now = START
    while now < START + timedelta(days=config.SESSION_MAX_DAYS - 1):
        now += timedelta(days=1)
        assert sessions.session_username(token, now=now) == "ali"
    assert (
        sessions.session_username(token, now=START + timedelta(days=config.SESSION_MAX_DAYS))
        is None
    )


def test_last_seen_is_saved_only_every_few_minutes(token: str) -> None:
    """Not a database write on every page: once per TOUCH_EVERY is enough."""
    soon = START + sessions.TOUCH_EVERY - timedelta(seconds=1)
    sessions.session_username(token, now=soon)
    assert last_seen(token) == START
    later = START + sessions.TOUCH_EVERY
    sessions.session_username(token, now=later)
    assert last_seen(token) == later


def test_expired_sessions_of_everyone_are_cleaned_on_login(token: str) -> None:
    """Old rows don't pile up: every new login removes the expired ones in one query."""
    much_later = START + timedelta(days=config.SESSION_IDLE_DAYS)
    sessions.start_session("ali", now=much_later)
    assert session_count() == 1


# ---------------- ending sessions ----------------


def test_logout_ends_only_that_session(token: str) -> None:
    """Logging out on the laptop keeps the phone logged in."""
    phone = sessions.start_session("ali", now=START)
    sessions.end_session(token)
    assert sessions.session_username(token, now=START) is None
    assert sessions.session_username(phone, now=START) == "ali"


@pytest.mark.parametrize("junk", [None, "", "made-up-token"])
def test_ending_a_junk_session_is_harmless(token: str, junk: object) -> None:
    sessions.end_session(junk)
    assert sessions.session_username(token, now=START) == "ali"


def test_changing_the_password_logs_out_everywhere(token: str) -> None:
    """Whoever got in with the old password is out as soon as it changes."""
    accounts.change_password("ali", PASSWORD, "BrandNew456")
    assert sessions.session_username(token, now=START) is None


def test_a_password_reset_logs_out_everywhere(token: str) -> None:
    """Someone who stole the old password is out the moment the owner resets it by email."""
    reset_token, _address = accounts.password_reset_token("ali@example.com", now=START)
    accounts.reset_password(reset_token, "Recovered789", now=START)
    assert sessions.session_username(token, now=START) is None


def test_the_session_says_if_the_email_is_confirmed(ali: str) -> None:
    """The web gate needs both facts, read in the same single query."""
    new_account("sara", "HerSecret123", verified=False)
    sara = sessions.session_account(sessions.start_session("sara", now=START), now=START)
    ali_account = sessions.session_account(sessions.start_session("ali", now=START), now=START)
    assert sara == sessions.SessionAccount("sara", email_verified=False)
    assert ali_account == sessions.SessionAccount("ali", email_verified=True)


def test_other_users_stay_logged_in_after_a_password_change(token: str) -> None:
    new_account("sara", "HerSecret123")
    sara_token = sessions.start_session("sara", now=START)
    accounts.change_password("ali", PASSWORD, "BrandNew456")
    assert sessions.session_username(sara_token, now=START) == "sara"


def test_deleting_the_account_deletes_its_sessions(token: str) -> None:
    accounts.delete_account("ali", PASSWORD, "ali")
    assert session_count() == 0
