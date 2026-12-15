"""Make test accounts. Paths, settings and (soon) entries belong to a real account
in the database, so a test that gives "ali" a path must create "ali" first.

Not a test file itself (no test_ prefix), so pytest doesn't collect it.
"""

from tracker.auth import accounts

PASSWORD = "MySecret123"


def make_accounts(*names: str) -> None:
    """Create an account for each name (all with PASSWORD), skipping names that exist."""
    for name in names:
        try:
            accounts.account_summary(name)
        except accounts.AccountError:  # no such account yet
            accounts.create_account(name, PASSWORD)
