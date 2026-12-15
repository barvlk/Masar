"""Sanity checks for config.py: paths point where we expect and rules are consistent."""

from tracker import config


def test_project_root_contains_claude_md() -> None:
    """PROJECT_ROOT must be the real project folder, not src/ or tracker/."""
    assert (config.PROJECT_ROOT / "CLAUDE.md").is_file()


def test_data_paths_live_inside_data_dir() -> None:
    """All user data must stay inside data/, which is git-ignored."""
    assert config.DATABASE_FILE.parent == config.DATA_DIR
    assert config.USERS_DIR.parent == config.DATA_DIR


def test_password_max_fits_bcrypt_limit() -> None:
    """Even if every character took 1 byte, the max must stay under bcrypt's 72-byte limit."""
    assert config.PASSWORD_MIN_LENGTH < config.PASSWORD_MAX_LENGTH < config.PASSWORD_MAX_BYTES
    assert config.PASSWORD_MAX_BYTES == 72


def test_username_limits_are_ordered() -> None:
    """The minimum username length must be smaller than the maximum."""
    assert config.USERNAME_MIN_LENGTH < config.USERNAME_MAX_LENGTH


def test_scale_range_is_one_to_five() -> None:
    """Scale fields go from 1 to 5, as described in CLAUDE.md."""
    assert (config.SCALE_MIN, config.SCALE_MAX) == (1, 5)


def test_number_max_is_positive() -> None:
    """Number fields need room for real values (minutes, pages, steps)."""
    assert config.NUMBER_MAX >= 100_000


def test_week_start_is_a_valid_weekday() -> None:
    """WEEK_START uses date.weekday() numbers, so it must be 0 (Monday) to 6 (Sunday)."""
    assert 0 <= config.WEEK_START <= 6


def test_correlation_needs_at_least_two_weeks() -> None:
    """Fewer days than this and chance alone gives big correlations."""
    assert config.CORRELATION_MIN_DAYS >= 14
