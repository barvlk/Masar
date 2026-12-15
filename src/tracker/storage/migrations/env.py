"""Alembic's entry point: connects the migration scripts to our database and tables.

Runs in two ways:
- From the app (database.upgrade_to_latest): the app hands over its own connection.
- From the terminal (`alembic upgrade head`): we open one from database_url(),
  so the same MASAR_DATABASE_URL / data/masar.db is used as by the app.
"""

from alembic import context
from sqlalchemy import Connection

from tracker.storage import database

# The table definitions in database.py: what `alembic revision --autogenerate` compares
# the real database with, to write the next migration's first draft.
target_metadata = database.metadata


def run_migrations(connection: Connection) -> None:
    """Apply the pending migrations on `connection`, with SQLite's foreign keys OFF.

    Why OFF: SQLite can't change a column in place. Alembic's "batch mode" rebuilds
    the table instead: create a new copy, move the rows, DROP the old table. With
    foreign keys ON, dropping `users` would CASCADE and delete every user's paths!
    The PRAGMA must be sent before the transaction starts (SQLite ignores it inside one).
    """
    is_sqlite = connection.dialect.name == "sqlite"
    if is_sqlite:
        connection.exec_driver_sql("PRAGMA foreign_keys = OFF")
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        render_as_batch=is_sqlite,  # SQLite needs the rebuild-the-table way to alter
        compare_type=True,  # notice changed column types too, not only new columns
    )
    with context.begin_transaction():
        context.run_migrations()
    if is_sqlite:
        # Commit FIRST: writing the new version number opened a transaction, and inside
        # one SQLite silently ignores this PRAGMA. The connection would then go back to
        # the pool with foreign keys OFF for every later request (a test caught this).
        connection.commit()
        connection.exec_driver_sql("PRAGMA foreign_keys = ON")


given = context.config.attributes.get("connection")
if given is not None:
    run_migrations(given)
else:
    engine = database.make_engine(database.database_url())
    with engine.connect() as connection:
        run_migrations(connection)
        connection.commit()
    engine.dispose()
