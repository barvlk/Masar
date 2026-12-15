"""Tests for auth/email_tokens.py: one-time links that expire, are stored hashed,
work once, and are replaced by newer ones."""

import hashlib
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, update
from support.users import email_of, new_account

from tracker import config
from tracker.auth import email_tokens
from tracker.storage import database as db

START = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
RESET_LIFETIME = timedelta(minutes=config.PASSWORD_RESET_MINUTES)


@pytest.fixture
def ali_id() -> int:
    """The database id of the account 'ali'."""
    new_account("ali")
    with db.get_engine().connect() as conn:
        return conn.execute(select(db.users.c.id).where(db.users.c.username == "ali")).scalar_one()


def make(user_id: int, purpose: str = email_tokens.RESET, now: datetime = START) -> str:
    """A new token for the user, sent to their current address."""
    with db.get_engine().begin() as conn:
        return email_tokens.create_token(conn, user_id, purpose, email_of("ali"), now)


def use(token: object, purpose: str = email_tokens.RESET, now: datetime = START) -> object:
    """Spend the token; return the UsedToken or None."""
    with db.get_engine().begin() as conn:
        return email_tokens.use_token(conn, token, purpose, now)


def usable(token: object, purpose: str = email_tokens.RESET, now: datetime = START) -> bool:
    """Would this token work now? (Spends nothing.)"""
    with db.get_engine().connect() as conn:
        return email_tokens.is_usable(conn, token, purpose, now)


def stored_ids() -> list[str]:
    """Every saved token id."""
    with db.get_engine().connect() as conn:
        return list(conn.execute(select(db.email_tokens.c.id)).scalars())


def test_a_token_works_once(ali_id: int) -> None:
    token = make(ali_id)
    assert use(token) == email_tokens.UsedToken(ali_id, email_of("ali"))
    assert use(token) is None  # used: gone


def test_only_the_fingerprint_is_stored(ali_id: int) -> None:
    """A copy of the database holds no working link."""
    token = make(ali_id)
    assert stored_ids() == [hashlib.sha256(token.encode()).hexdigest()]
    assert token not in stored_ids()


def test_tokens_are_long_and_different(ali_id: int) -> None:
    first, second = make(ali_id), make(ali_id)
    assert first != second
    assert len(first) >= 40  # 32 random bytes, written in URL-safe text


def test_an_expired_token_is_refused(ali_id: int) -> None:
    token = make(ali_id)
    assert usable(token, now=START + RESET_LIFETIME - timedelta(seconds=1))
    assert not usable(token, now=START + RESET_LIFETIME)
    assert use(token, now=START + RESET_LIFETIME) is None


def test_a_verify_link_lives_longer_than_a_reset_link(ali_id: int) -> None:
    token = make(ali_id, email_tokens.VERIFY)
    an_hour_later = START + timedelta(hours=1)
    assert use(token, email_tokens.VERIFY, now=an_hour_later) is not None


def test_a_new_link_cancels_the_old_one(ali_id: int) -> None:
    old = make(ali_id)
    new = make(ali_id)
    assert use(old) is None
    assert use(new) is not None


def test_the_two_kinds_do_not_cancel_or_replace_each_other(ali_id: int) -> None:
    """A reset link can't be used to confirm an email, and asking for one keeps the other."""
    verify = make(ali_id, email_tokens.VERIFY)
    reset = make(ali_id, email_tokens.RESET)
    assert use(verify, email_tokens.RESET) is None
    assert use(reset, email_tokens.VERIFY) is None
    assert use(verify, email_tokens.VERIFY) is not None
    assert use(reset, email_tokens.RESET) is not None


def test_a_link_dies_when_the_address_changes(ali_id: int) -> None:
    """Sent to the old address: whoever reads that inbox can't use it any more."""
    token = make(ali_id)
    with db.get_engine().begin() as conn:
        conn.execute(
            update(db.users).where(db.users.c.id == ali_id).values(email="new@example.com")
        )
    assert not usable(token)
    assert use(token) is None


def test_expired_tokens_are_cleaned_up(ali_id: int) -> None:
    """Making any new token removes everyone's expired ones, so the table stays small."""
    make(ali_id, email_tokens.VERIFY)
    new_account("sara")
    with db.get_engine().connect() as conn:
        sara_id = conn.execute(
            select(db.users.c.id).where(db.users.c.username == "sara")
        ).scalar_one()
    much_later = START + timedelta(days=2)
    with db.get_engine().begin() as conn:
        email_tokens.create_token(conn, sara_id, email_tokens.RESET, email_of("sara"), much_later)
        count = conn.execute(select(func.count()).select_from(db.email_tokens)).scalar_one()
    assert count == 1  # only sara's new one


@pytest.mark.parametrize("junk", [None, "", 42, "made-up-token", ["list"]])
def test_junk_tokens_are_refused(ali_id: int, junk: object) -> None:
    make(ali_id)
    assert use(junk) is None
    assert not usable(junk)
    assert len(stored_ids()) == 1  # the real token is untouched


def test_checking_a_token_spends_nothing(ali_id: int) -> None:
    token = make(ali_id)
    assert usable(token)
    assert usable(token)
    assert use(token) is not None


def test_deleting_the_account_deletes_its_tokens(ali_id: int) -> None:
    make(ali_id)
    with db.get_engine().begin() as conn:
        conn.execute(db.users.delete().where(db.users.c.id == ali_id))
    assert stored_ids() == []
