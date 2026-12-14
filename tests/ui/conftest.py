"""Fixtures shared by the CLI tests in this folder."""

import pytest
from support.cli_session import PASSWORD

from tracker.auth import accounts
from tracker.core import categories


@pytest.fixture
def ali() -> str:
    """An existing account 'ali' with the Study template."""
    accounts.create_account("ali", PASSWORD)
    categories.add_template("ali", "Study")
    return "ali"
