"""Fixtures shared by the CLI tests in this folder."""

import pytest
from support.cli_session import PASSWORD
from support.users import new_account

from tracker.core import categories


@pytest.fixture
def ali() -> str:
    """An existing account 'ali' with the Study template."""
    new_account("ali", PASSWORD)
    categories.add_template("ali", "Study")
    return "ali"
