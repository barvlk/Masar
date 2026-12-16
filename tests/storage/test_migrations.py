"""Tests for the migrations (Alembic): they must build exactly the tables in database.py.

Every other test builds its database with create_tables (fast). These tests run the
real migrations, the way the app does, so the two ways can never drift apart: if
someone changes a table in database.py and forgets the migration, a test here fails.
"""

from argparse import Namespace
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import Engine, inspect, text

from tracker.storage import database as db


@pytest.fixture
def engine(tmp_path: Path) -> Engine:
    """A brand-new, EMPTY SQLite database (no tables at all)."""
    new_engine = db.make_engine(f"sqlite:///{tmp_path / 'migrated.db'}")
    yield new_engine
    new_engine.dispose()


def alembic_config(engine: Engine) -> tuple[Config, object]:
    """Alembic settings pointing at our migrations, plus an open connection for them."""
    settings = Config()
    settings.set_main_option("script_location", str(db.MIGRATIONS_DIR))
    connection = engine.connect()
    settings.attributes["connection"] = connection
    return settings, connection


def run(engine: Engine, action: str, target: str) -> None:
    """Run `alembic upgrade|downgrade <target>` on `engine`."""
    settings, connection = alembic_config(engine)
    with connection:
        getattr(command, action)(settings, target)
        connection.commit()


def test_migrations_build_exactly_the_tables_in_database_py(engine: Engine) -> None:
    """The heart of it: after every migration, nothing differs from database.py."""
    db.upgrade_to_latest(engine)
    with engine.connect() as connection:
        differences = compare_metadata(MigrationContext.configure(connection), db.metadata)
    assert differences == []


def test_the_app_prepares_a_fresh_database_by_itself(engine: Engine) -> None:
    """A fresh clone needs no extra command: the tables appear on first use."""
    db.upgrade_to_latest(engine)
    tables = set(inspect(engine).get_table_names())
    assert set(db.metadata.tables) <= tables
    assert "alembic_version" in tables  # where Alembic remembers what's applied


def test_upgrading_twice_changes_nothing(engine: Engine) -> None:
    """Every start of the app runs this; the second time there is nothing to do."""
    db.upgrade_to_latest(engine)
    db.upgrade_to_latest(engine)
    with engine.connect() as connection:
        version = connection.execute(text("SELECT version_num FROM alembic_version")).scalar()
    assert version == MigrationContext.configure(engine.connect()).get_current_revision()


def test_every_migration_can_be_undone_and_redone(engine: Engine) -> None:
    """downgrade() really reverses upgrade(): all the way down, then up again."""
    db.upgrade_to_latest(engine)
    run(engine, "downgrade", "base")
    assert set(inspect(engine).get_table_names()) == {"alembic_version"}
    run(engine, "upgrade", "head")
    assert set(db.metadata.tables) <= set(inspect(engine).get_table_names())


def test_foreign_keys_are_back_on_after_migrating(engine: Engine) -> None:
    """Migrations switch SQLite's foreign keys OFF while they run; new connections
    must still have them ON, or CASCADE and "no orphan rows" would silently stop."""
    db.upgrade_to_latest(engine)
    with engine.connect() as connection:
        assert connection.execute(text("PRAGMA foreign_keys")).scalar() == 1


# ---------------- 0002: every account gets an email ----------------

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)


def run_with_emails(engine: Engine, target: str, emails: dict[str, str]) -> None:
    """`alembic -x email.<name>=<address> ... upgrade <target>`, as typed on the command line."""
    settings, connection = alembic_config(engine)
    settings.cmd_opts = Namespace(x=[f"email.{name}={address}" for name, address in emails.items()])
    with connection:
        command.upgrade(settings, target)
        connection.commit()


@pytest.fixture
def old_database(engine: Engine) -> Engine:
    """A database from before emails (0001), with 'ali' and his path."""
    run(engine, "upgrade", "0001")
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO users (id, username, password_hash, created_at, timezone) "
                "VALUES (1, 'ali', '$2b$x', :now, 'Asia/Riyadh')"
            ),
            {"now": NOW},
        )
        conn.execute(
            text(
                "INSERT INTO categories (user_id, name, name_key, archived, position) "
                "VALUES (1, 'Study', 'study', 0, 0)"
            )
        )
    return engine


def version(engine: Engine) -> str | None:
    with engine.connect() as connection:
        return MigrationContext.configure(connection).get_current_revision()


def test_old_accounts_get_the_email_given_on_the_command_line(old_database: Engine) -> None:
    run_with_emails(old_database, "head", {"ali": " Ali@Example.com "})
    with old_database.connect() as conn:
        row = conn.execute(text("SELECT email, email_verified_at FROM users")).one()
        paths = conn.execute(text("SELECT count(*) FROM categories")).scalar()
    assert row.email == "ali@example.com"
    assert row.email_verified_at is None  # the owner still confirms it
    assert paths == 1  # rebuilding the users table did not delete his data (CASCADE)


def test_without_an_email_the_migration_changes_nothing(old_database: Engine) -> None:
    with pytest.raises(RuntimeError, match="email.ali="):
        run_with_emails(old_database, "head", {})
    assert version(old_database) == "0001"
    columns = {column["name"] for column in inspect(old_database).get_columns("users")}
    assert "email" not in columns
    # And it can simply be run again, the right way:
    run_with_emails(old_database, "head", {"ali": "ali@example.com"})
    assert version(old_database) is not None


def test_a_malformed_email_is_refused_too(old_database: Engine) -> None:
    with pytest.raises(RuntimeError, match="ali"):
        run_with_emails(old_database, "head", {"ali": "not-an-email"})


# ---------------- 0003: the page background ----------------


def test_saved_looks_keep_their_values_and_get_no_background(old_database: Engine) -> None:
    """A settings row from before 0003 gets "none": nobody's page changes by itself."""
    run_with_emails(old_database, "0002", {"ali": "ali@example.com"})
    with old_database.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO user_settings (user_id, theme, font_scale, language) "
                "VALUES (1, 'dark', 1.125, 'en')"
            )
        )
    run(old_database, "upgrade", "head")
    with old_database.connect() as conn:
        row = conn.execute(text("SELECT * FROM user_settings")).mappings().one()
    assert (row["theme"], row["font_scale"], row["language"]) == ("dark", 1.125, "en")
    assert (row["background_kind"], row["background_value"]) == ("none", None)


def test_saved_settings_keep_the_theme_accent(old_database: Engine) -> None:
    """A settings row from before 0004 gets "theme": nobody's colors change by themselves."""
    run_with_emails(old_database, "0002", {"ali": "ali@example.com"})
    with old_database.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO user_settings (user_id, theme, font_scale, language) "
                "VALUES (1, 'dark', 1.0, 'ar')"
            )
        )
    run(old_database, "upgrade", "head")
    with old_database.connect() as conn:
        row = conn.execute(text("SELECT * FROM user_settings")).mappings().one()
    assert (row["accent_mode"], row["accent_color"]) == ("theme", None)
