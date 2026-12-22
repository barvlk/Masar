"""Tests for storage/database.py: the tables exist, and their rules are enforced BY the
database itself (keys, uniqueness, checks, cascades), so a bug in Python can't break them."""

from datetime import UTC, date, datetime

import pytest
from sqlalchemy import Engine, func, insert, inspect, select
from sqlalchemy.exc import IntegrityError

from tracker import config
from tracker.storage import database as db

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
TABLES = {
    *("users", "email_tokens", "login_attempts", "sessions", "user_settings"),
    *("categories", "fields", "entries", "entry_values", "goals"),
    *("resources", "entry_resources", "friendships", "shared_lists"),
    "friend_streaks",
}


@pytest.fixture
def engine(tmp_path) -> Engine:  # noqa: ANN001
    """A fresh SQLite database file for each test, with every table."""
    new_engine = db.make_engine(f"sqlite:///{tmp_path / 'test.db'}")
    db.create_tables(new_engine)
    return new_engine


def add_user(engine: Engine, name: str = "ali", email: str | None = None) -> int:
    with engine.begin() as conn:
        address = email or f"{name}@example.com"
        row = {"username": name, "password_hash": "$2b$x", "email": address, "created_at": NOW}
        return conn.execute(insert(db.users).values(**row)).inserted_primary_key[0]


def add_path(engine: Engine, user_id: int, name: str = "Study") -> int:
    with engine.begin() as conn:
        row = {"user_id": user_id, "name": name, "name_key": name.casefold(), "position": 0}
        return conn.execute(insert(db.categories).values(**row)).inserted_primary_key[0]


def add_field(engine: Engine, path_id: int, key: str = "duration", kind: str = "number") -> int:
    with engine.begin() as conn:
        row = {"category_id": path_id, "key": key, "type": kind, "position": 0}
        return conn.execute(insert(db.fields).values(**row)).inserted_primary_key[0]


def add_entry(engine: Engine, user_id: int, path_id: int, entry_id: str = "e1") -> str:
    with engine.begin() as conn:
        row = {"id": entry_id, "user_id": user_id, "category_id": path_id}
        conn.execute(insert(db.entries).values(**row, date=date(2026, 12, 15), created_at=NOW))
    return entry_id


def count(engine: Engine, table) -> int:  # noqa: ANN001
    with engine.connect() as conn:
        return conn.execute(select(func.count()).select_from(table)).scalar_one()


def test_all_fourteen_tables_are_created(engine: Engine) -> None:
    assert set(inspect(engine).get_table_names()) == TABLES


def test_preparing_again_keeps_the_data(tmp_path) -> None:  # noqa: ANN001
    """Migrations only add what's missing: restarting the app never wipes anything."""
    url = f"sqlite:///{tmp_path / 'test.db'}"
    first = db.make_engine(url)
    db.upgrade_to_latest(first)
    add_user(first)
    first.dispose()
    second = db.make_engine(url)
    db.upgrade_to_latest(second)  # what every restart of the app does
    assert count(second, db.users) == 1
    second.dispose()


def test_default_url_is_the_sqlite_file_in_data(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MASAR_DATABASE_URL", raising=False)
    assert db.database_url().endswith("masar.db")
    monkeypatch.setenv("MASAR_DATABASE_URL", "postgresql://host/masar")
    assert db.database_url() == "postgresql://host/masar"


# ---------------- uniqueness ----------------


def test_two_accounts_cannot_share_a_username(engine: Engine) -> None:
    add_user(engine, "ali")
    with pytest.raises(IntegrityError):
        add_user(engine, "ali")


def test_two_accounts_cannot_share_an_email(engine: Engine) -> None:
    """The rule is in the database itself, so no code path can break it."""
    add_user(engine, "ali", "same@example.com")
    with pytest.raises(IntegrityError):
        add_user(engine, "sara", "same@example.com")


def test_every_account_has_an_email(engine: Engine) -> None:
    with pytest.raises(IntegrityError), engine.begin() as conn:
        conn.execute(insert(db.users).values(username="ali", password_hash="$2b$x", created_at=NOW))


def test_a_link_has_a_known_purpose(engine: Engine) -> None:
    ali = add_user(engine)
    with pytest.raises(IntegrityError), engine.begin() as conn:
        conn.execute(
            insert(db.email_tokens).values(
                id="a" * 64, user_id=ali, purpose="admin", email="ali@example.com", expires_at=NOW
            )
        )


def test_path_names_are_unique_per_user_ignoring_case(engine: Engine) -> None:
    ali, sara = add_user(engine, "ali"), add_user(engine, "sara")
    add_path(engine, ali, "Study")
    add_path(engine, sara, "Study")  # another user may use the same name
    with pytest.raises(IntegrityError):
        add_path(engine, ali, "STUDY")  # same name_key ("study") for the same user


def test_one_goal_per_period(engine: Engine) -> None:
    path = add_path(engine, add_user(engine))
    with engine.begin() as conn:
        conn.execute(insert(db.goals).values(category_id=path, period="day", target=120))
    with pytest.raises(IntegrityError), engine.begin() as conn:
        conn.execute(insert(db.goals).values(category_id=path, period="day", target=60))


# ---------------- checks ----------------


@pytest.mark.parametrize(
    "values",
    [{"value_number": 45.0, "value_text": "x"}, {"value_number": None, "value_text": None}],
)
def test_an_entry_value_is_exactly_one_kind(engine: Engine, values: dict) -> None:
    user = add_user(engine)
    path = add_path(engine, user)
    field = add_field(engine, path)
    entry = add_entry(engine, user, path)
    with pytest.raises(IntegrityError), engine.begin() as conn:
        conn.execute(insert(db.entry_values).values(entry_id=entry, field_id=field, **values))


@pytest.mark.parametrize(
    ("table", "row"),
    [
        ("goals", {"period": "month", "target": 5}),
        ("goals", {"period": "day", "target": 0}),
        ("fields", {"key": "x", "type": "colour", "position": 0}),
        ("fields", {"key": "x", "type": "text", "unit": "kg", "position": 0}),
    ],
)
def test_bad_values_are_refused_by_the_database(engine: Engine, table: str, row: dict) -> None:
    path = add_path(engine, add_user(engine))
    with pytest.raises(IntegrityError), engine.begin() as conn:
        conn.execute(insert(db.metadata.tables[table]).values(category_id=path, **row))


def test_a_friendship_is_stored_once_smaller_id_first(engine: Engine) -> None:
    ali, sara = add_user(engine, "ali"), add_user(engine, "sara")
    low, high = sorted((ali, sara))
    with engine.begin() as conn:
        conn.execute(insert(db.friendships).values(user_low=low, user_high=high, requested_by=ali))
    with pytest.raises(IntegrityError), engine.begin() as conn:  # the reverse order
        conn.execute(insert(db.friendships).values(user_low=high, user_high=low, requested_by=ali))


# ---------------- foreign keys and cascades ----------------


def test_foreign_keys_are_on_in_sqlite(engine: Engine) -> None:
    """SQLite ignores foreign keys unless switched on: an entry for a missing user is refused."""
    with pytest.raises(IntegrityError):
        add_entry(engine, user_id=999, path_id=999)


def test_deleting_a_user_deletes_everything_of_theirs(engine: Engine) -> None:
    """ "Delete my account and all my data": one delete, the database does the rest."""
    ali, sara = add_user(engine, "ali"), add_user(engine, "sara")
    path = add_path(engine, ali)
    field = add_field(engine, path)
    entry = add_entry(engine, ali, path)
    with engine.begin() as conn:
        conn.execute(
            insert(db.entry_values).values(entry_id=entry, field_id=field, value_number=45)
        )
        conn.execute(
            insert(db.email_tokens).values(
                id="b" * 64, user_id=ali, purpose="reset", email="ali@example.com", expires_at=NOW
            )
        )
        conn.execute(insert(db.user_settings).values(user_id=ali))
    add_path(engine, sara)  # someone else's data must stay

    with engine.begin() as conn:
        conn.execute(db.users.delete().where(db.users.c.id == ali))

    for table in (db.entries, db.entry_values, db.fields, db.email_tokens, db.user_settings):
        assert count(engine, table) == 0, table.name
    assert count(engine, db.categories) == 1  # only sara's path is left


# ---------------- SQL injection ----------------


def test_user_text_is_stored_as_text_never_run(engine: Engine) -> None:
    """Values are bound parameters, separate from the SQL: an "attack" is just a name."""
    attack = "x'); DROP TABLE users; --"
    add_path(engine, add_user(engine), attack)
    with engine.connect() as conn:
        assert conn.execute(select(db.categories.c.name)).scalar_one() == attack
    assert "users" in inspect(engine).get_table_names()


def test_get_engine_is_made_once_and_reused() -> None:
    """The whole app shares one engine (one pool of connections) per database."""
    assert db.get_engine() is db.get_engine()


def test_get_engine_follows_the_configured_file() -> None:
    """Tests point DATABASE_FILE at a temp folder (conftest), and get_engine uses it."""
    db.get_engine()
    assert config.DATABASE_FILE.exists()


def test_as_utc_marks_naive_times_as_utc() -> None:
    """SQLite gives back times without a zone; we always saved UTC, so they ARE UTC."""
    naive = datetime(2026, 12, 15, 9, 30)
    assert db.as_utc(naive) == datetime(2026, 12, 15, 9, 30, tzinfo=UTC)
    aware = datetime(2026, 12, 15, 9, 30, tzinfo=UTC)
    assert db.as_utc(aware) is aware
    assert db.as_utc(None) is None
