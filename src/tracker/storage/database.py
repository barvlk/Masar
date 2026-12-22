"""The database: every table, its rules (keys, uniqueness, checks), and the connection.

Written with SQLAlchemy Core: the tables are described in Python, and SQLAlchemy
writes the SQL for whichever database we use: SQLite while developing, Postgres
once deployed. The same code works on both.

Every value from a user travels as a "bound parameter", separate from the SQL text,
so a name like "'; DROP TABLE users; --" is stored as plain text, never run
(SQL injection is impossible as long as we never build SQL by gluing strings).

The rules live IN the database, not only in Python: a duplicate username, an entry
for a user who doesn't exist, or two values in one cell are refused by the database
itself. And deleting a user deletes everything that belongs to them (ON DELETE
CASCADE), which is how "delete my account and all my data" stays true.

core/ and auth/ move onto these tables one module at a time; auth/accounts.py is first.
"""

import os
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Engine,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    create_engine,
    event,
    false,
)

from tracker import config

metadata = MetaData()

# The numbered migration scripts (Alembic), next to this file.
MIGRATIONS_DIR = Path(__file__).parent / "migrations"

# One engine per database URL, shared by the whole app (see get_engine).
_engines: dict[str, Engine] = {}
_engines_lock = threading.Lock()

# Shorthand for "this row belongs to a user, and goes away with them".
CASCADE = "CASCADE"


def _user_fk() -> Column:
    """A user_id column pointing at users.id, deleted together with its user."""
    return Column("user_id", Integer, ForeignKey("users.id", ondelete=CASCADE), nullable=False)


# ---------------- ① accounts and security ----------------

users = Table(
    "users",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("username", String(config.USERNAME_MAX_LENGTH), nullable=False, unique=True),
    # Required and unique IN THE DATABASE, not only in Python: two sign-ups with the same
    # address at the same moment both pass the Python check, but only one gets in.
    # Always saved normalized (rules.normalize_email), so case can't make a duplicate.
    Column("email", String(config.EMAIL_MAX_LENGTH), nullable=False),
    # When the user opened the verification link. NULL = not verified yet.
    Column("email_verified_at", DateTime(timezone=True)),
    Column("password_hash", String(100), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    # The profile (one per user, so it lives on the same row). Empty for CLI accounts.
    Column("display_name", String(config.DISPLAY_NAME_MAX_LENGTH)),
    Column("birth_year", Integer),
    Column("gender", String(10)),
    Column("timezone", String(64), nullable=False, default=config.DEFAULT_TIMEZONE),
    CheckConstraint("gender IS NULL OR gender IN ('male', 'female')", name="gender_known"),
    UniqueConstraint("email", name="one_account_per_email"),
)

# One-time links sent by email: "verify" (confirm the address) and "reset" (new
# password). Like sessions, only the sha256 of the token is stored, so a leaked
# database holds no working links. A used link is DELETED, so it can't work twice.
email_tokens = Table(
    "email_tokens",
    metadata,
    Column("id", String(64), primary_key=True),  # sha256 hex of the random token
    _user_fk(),
    Column("purpose", String(10), nullable=False),
    # The address the link was sent to: if the user changes email afterwards, an old
    # "verify" link can't confirm the NEW address.
    Column("email", String(config.EMAIL_MAX_LENGTH), nullable=False),
    Column("expires_at", DateTime(timezone=True), nullable=False),
    CheckConstraint("purpose IN ('verify', 'reset')", name="purpose_known"),
)

# NO foreign key on purpose: failed logins are counted for ANY well-formed name, even
# one that doesn't exist, so the "locked" answer never reveals which accounts exist.
login_attempts = Table(
    "login_attempts",
    metadata,
    Column("username", String(config.USERNAME_MAX_LENGTH), primary_key=True),
    Column("failed", Integer, nullable=False, default=0),
    Column("locked_until", DateTime(timezone=True)),
    Column("last_failed", DateTime(timezone=True)),
)

# Server-side sessions: the cookie only carries a random id, and only its hash is
# stored here. Logging out deletes the row, so a copied cookie stops working at once.
sessions = Table(
    "sessions",
    metadata,
    Column("id", String(64), primary_key=True),  # sha256 hex of the random session token
    _user_fk(),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("last_seen", DateTime(timezone=True), nullable=False),
)

# The accent colors a user can pick (ui/web/accents.NAMES; a test keeps them equal).
ACCENT_NAMES = ("amber", "red", "orange", "yellow", "green", "teal", "blue", "purple", "pink")

user_settings = Table(
    "user_settings",
    metadata,
    Column("user_id", Integer, ForeignKey("users.id", ondelete=CASCADE), primary_key=True),
    Column("theme", String(10), nullable=False, default="system"),
    Column("font_scale", Float, nullable=False, default=1.0),
    Column("language", String(5), nullable=False, default="ar"),
    # The accent color the user picked: "amber" is the theme's own, or one of 8 calm
    # colors. Only the name is stored; ui/web/accents.py turns it into the colors.
    Column("accent", String(10), nullable=False, default="amber", server_default="amber"),
    CheckConstraint("theme IN ('system', 'dark', 'light')", name="theme_known"),
    CheckConstraint("language IN ('ar', 'en')", name="language_known"),
    # The same names as accents.NAMES (a test checks they match).
    CheckConstraint(
        f"accent IN ({', '.join(repr(name) for name in ACCENT_NAMES)})", name="accent_known"
    ),
)

# ---------------- ② paths and entries ----------------

categories = Table(
    "categories",
    metadata,
    Column("id", Integer, primary_key=True),
    _user_fk(),
    Column("name", String(config.CATEGORY_NAME_MAX_LENGTH), nullable=False),
    # The name after casefold(): "Study" and "study" are the same path for one user.
    Column("name_key", String(config.CATEGORY_NAME_MAX_LENGTH), nullable=False),
    Column("archived", Boolean, nullable=False, default=False),
    Column("position", Integer, nullable=False),  # the user's own order
    UniqueConstraint("user_id", "name_key", name="one_name_per_user"),
)

fields = Table(
    "fields",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("category_id", Integer, ForeignKey("categories.id", ondelete=CASCADE), nullable=False),
    Column("key", String(config.FIELD_NAME_MAX_LENGTH), nullable=False),  # "duration", "field_1"
    Column("label", String(config.FIELD_NAME_MAX_LENGTH)),  # the user's own name ("الألم")
    Column("type", String(10), nullable=False),
    Column("unit", String(config.FIELD_NAME_MAX_LENGTH)),
    Column("position", Integer, nullable=False),  # the main field = the first number
    UniqueConstraint("category_id", "key", name="one_key_per_path"),
    CheckConstraint(
        "type IN (" + ", ".join(f"'{kind}'" for kind in config.FIELD_TYPES) + ")",
        name="type_known",
    ),
    CheckConstraint("unit IS NULL OR type = 'number'", name="unit_only_for_numbers"),
)

entries = Table(
    "entries",
    metadata,
    Column("id", String(32), primary_key=True),  # uuid4 hex, as in entries.csv today
    _user_fk(),
    Column("category_id", Integer, ForeignKey("categories.id", ondelete=CASCADE), nullable=False),
    Column("date", Date, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    # The Today page and "your week" ask "this user's entries between two dates".
    Index("entries_by_user_and_date", "user_id", "date"),
)

# One row per filled field of an entry. Numbers, scores and yes/no (1 or 0) go in
# value_number, so the database itself can add them up; text goes in value_text.
# Exactly ONE of the two is filled: the check below makes "both" or "neither" impossible.
entry_values = Table(
    "entry_values",
    metadata,
    Column("entry_id", String(32), ForeignKey("entries.id", ondelete=CASCADE), primary_key=True),
    Column("field_id", Integer, ForeignKey("fields.id", ondelete=CASCADE), primary_key=True),
    Column("value_number", Float),
    Column("value_text", Text),
    CheckConstraint("(value_number IS NULL) <> (value_text IS NULL)", name="exactly_one_value"),
)

goals = Table(
    "goals",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("category_id", Integer, ForeignKey("categories.id", ondelete=CASCADE), nullable=False),
    Column("period", String(4), nullable=False),  # "day" or "week" (one goal per path)
    Column("target", Float, nullable=False),
    # The number field the goal counts. NULL = the path's main field (the first number).
    # SET NULL: if a field were ever deleted, the goal falls back to the main field.
    Column(
        "field_id",
        Integer,
        ForeignKey("fields.id", ondelete="SET NULL", name="fk_goals_field_id_fields"),
        nullable=True,
    ),
    UniqueConstraint("category_id", "period", name="one_goal_per_period"),
    CheckConstraint("period IN ('day', 'week')", name="period_known"),
    CheckConstraint("target > 0", name="target_positive"),
)

# ---------------- ③ library and sharing ----------------

resources = Table(
    "resources",
    metadata,
    Column("id", String(32), primary_key=True),  # uuid4 hex, as in resources.csv today
    _user_fk(),
    Column("category_id", Integer, ForeignKey("categories.id", ondelete=CASCADE), nullable=False),
    Column("title", String(200), nullable=False),
    Column("url", String(500)),
    Column("rating", Integer),
    Column("note", Text),
    # Added in migration 0008. NULL kind = "no kind chosen" (every older resource).
    Column("kind", String(20)),
    # The subject it explains ("رياضيات"), only for paths with a "subject" field. Plain
    # text compared with name_key, like the subject typed in entries (no extra table).
    Column("subject", String(config.SUBJECT_MAX_LENGTH)),
    # An archived resource leaves the library, and only then can it be deleted for good.
    Column("archived", Boolean, nullable=False, default=False, server_default=false()),
    CheckConstraint("rating IS NULL OR rating BETWEEN 1 AND 5", name="rating_1_to_5"),
    CheckConstraint(
        "kind IS NULL OR kind IN ("
        + ", ".join(f"'{kind}'" for kind in config.RESOURCE_KINDS)
        + ")",
        name="kind_known",
    ),
)

# Many-to-many: one entry can use several resources, one resource many entries (E9).
entry_resources = Table(
    "entry_resources",
    metadata,
    Column("entry_id", String(32), ForeignKey("entries.id", ondelete=CASCADE), primary_key=True),
    Column(
        "resource_id", String(32), ForeignKey("resources.id", ondelete=CASCADE), primary_key=True
    ),
)

# A friendship is stored once: the smaller user id first. So "A and B" and "B and A"
# are the same row, and the unique pair makes a duplicate impossible.
friendships = Table(
    "friendships",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("user_low", Integer, ForeignKey("users.id", ondelete=CASCADE), nullable=False),
    Column("user_high", Integer, ForeignKey("users.id", ondelete=CASCADE), nullable=False),
    Column("requested_by", Integer, ForeignKey("users.id", ondelete=CASCADE), nullable=False),
    Column("status", String(10), nullable=False, default="pending"),
    UniqueConstraint("user_low", "user_high", name="one_friendship_per_pair"),
    CheckConstraint("user_low < user_high", name="smaller_id_first"),
    CheckConstraint("status IN ('pending', 'accepted')", name="friend_status_known"),
    CheckConstraint("requested_by IN (user_low, user_high)", name="requester_is_one_of_them"),
)

# Sharing a path's resource list: it only works once the OWNER accepts (status).
shared_lists = Table(
    "shared_lists",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("owner_id", Integer, ForeignKey("users.id", ondelete=CASCADE), nullable=False),
    Column("category_id", Integer, ForeignKey("categories.id", ondelete=CASCADE), nullable=False),
    Column("shared_with_id", Integer, ForeignKey("users.id", ondelete=CASCADE), nullable=False),
    Column("status", String(10), nullable=False, default="pending"),
    UniqueConstraint("category_id", "shared_with_id", name="one_share_per_person"),
    CheckConstraint("owner_id <> shared_with_id", name="not_with_yourself"),
    CheckConstraint("status IN ('pending', 'accepted')", name="share_status_known"),
)

# A streak two friends keep together, each on a path of their own (core/friend_streaks.py).
# No status column: "accepted" simply means friend_path_id is filled, so the two can't
# disagree. Every foreign key cascades: when the friendship or either path is deleted,
# the streak goes with it.
friend_streaks = Table(
    "friend_streaks",
    metadata,
    Column("id", Integer, primary_key=True),
    Column(
        "friendship_id", Integer, ForeignKey("friendships.id", ondelete=CASCADE), nullable=False
    ),
    Column("inviter_id", Integer, ForeignKey("users.id", ondelete=CASCADE), nullable=False),
    Column(
        "inviter_path_id", Integer, ForeignKey("categories.id", ondelete=CASCADE), nullable=False
    ),
    # Both NULL while the invitation waits; both filled when the friend accepts.
    Column("friend_path_id", Integer, ForeignKey("categories.id", ondelete=CASCADE)),
    Column("started_on", Date),
    UniqueConstraint("friendship_id", "inviter_path_id", name="one_streak_per_inviter_path"),
    UniqueConstraint("friendship_id", "friend_path_id", name="one_streak_per_friend_path"),
    CheckConstraint(
        "(friend_path_id IS NULL) = (started_on IS NULL)", name="accepted_has_path_and_start"
    ),
    CheckConstraint("friend_path_id <> inviter_path_id", name="two_different_paths"),
)


# ---------------- connection ----------------


def database_url() -> str:
    """Where the database is: MASAR_DATABASE_URL if set (Postgres on the server),
    otherwise the SQLite file in data/ (development)."""
    return os.environ.get("MASAR_DATABASE_URL") or f"sqlite:///{config.DATABASE_FILE}"


def get_engine() -> Engine:
    """Return the app's engine for the current database_url(), creating it on first use.

    An engine keeps a pool of open connections, so we make ONE per database and reuse
    it everywhere. The lock stops two web requests that arrive together at startup
    from both creating the tables at the same moment.
    """
    url = database_url()
    with _engines_lock:
        if url not in _engines:
            engine = make_engine(url)
            # Looked up at call time (not imported once), so tests can swap it for
            # create_tables, which is much faster for 1600 brand-new databases.
            prepare_schema(engine)
            _engines[url] = engine
        return _engines[url]


def dispose_engines() -> None:
    """Close every open engine and forget them (tests do this after each test)."""
    with _engines_lock:
        for engine in _engines.values():
            engine.dispose()
        _engines.clear()


def as_utc(value: datetime | None) -> datetime | None:
    """Return a time read from the database as a UTC-aware datetime.

    SQLite has no time-zone type, so it gives back "naive" times (no zone). We always
    save UTC, so a naive time IS UTC. Postgres already returns aware times; those pass
    through unchanged. Without this, comparing with datetime.now(UTC) raises TypeError.
    """
    if value is None or value.tzinfo is not None:
        return value
    return value.replace(tzinfo=UTC)


def make_engine(url: str | None = None) -> Engine:
    """Create the engine (SQLAlchemy's door to the database). It creates no tables:
    that is prepare_schema's job (migrations) or create_tables' (tests)."""
    engine = create_engine(url or database_url())
    if engine.dialect.name == "sqlite":
        _turn_on_sqlite_foreign_keys(engine)
        # A file database needs its folder (data/ doesn't exist on a fresh clone).
        if engine.url.database and engine.url.database != ":memory:":
            Path(engine.url.database).parent.mkdir(parents=True, exist_ok=True)
    return engine


def upgrade_to_latest(engine: Engine) -> None:
    """Apply every migration the database doesn't have yet (Alembic "upgrade head").

    The app does this itself when it first opens the database, so a fresh clone gets
    all the tables, and an older database is brought up to date, with no extra command.
    Imported here, not at the top: only the real app needs Alembic, not every import.
    """
    from alembic import command
    from alembic.config import Config

    settings = Config()
    settings.set_main_option("script_location", str(MIGRATIONS_DIR))
    # connect(), not begin(): env.py must switch SQLite's foreign keys off BEFORE the
    # migration's transaction starts, then the migration commits its own work.
    with engine.connect() as connection:
        # env.py uses THIS connection (and its engine's settings) instead of making its own.
        settings.attributes["connection"] = connection
        command.upgrade(settings, "head")
        connection.commit()


def create_tables(engine: Engine) -> None:
    """Create every table straight from the definitions above, without migrations.

    Only for tests: each test gets a new empty database, and this is much faster than
    running every migration each time. tests/storage/test_migrations.py checks that the
    migrations build exactly these same tables, so the two can't drift apart.
    """
    metadata.create_all(engine)


# How get_engine prepares a database. Tests replace it with create_tables (conftest.py).
prepare_schema = upgrade_to_latest


def _turn_on_sqlite_foreign_keys(engine: Engine) -> None:
    """SQLite IGNORES foreign keys unless told otherwise, on every new connection.

    Without this, ON DELETE CASCADE and "no entry for a missing user" would silently
    do nothing on SQLite (Postgres always enforces them).
    """

    @event.listens_for(engine, "connect")
    def _on_connect(dbapi_connection: Any, _record: Any) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys = ON")
        cursor.close()
