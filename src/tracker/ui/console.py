"""The channel the CLI uses to talk to the user: ask, ask secretly, show.

cli.py never calls input(), getpass() or print() directly; it calls a Console.
The real Console uses those functions, and tests pass a fake one with scripted
answers. That way a whole session can be tested without anyone typing.
"""

import getpass
from collections.abc import Callable
from dataclasses import dataclass


@dataclass
class Console:
    """Talks to the user through three swappable functions."""

    ask_fn: Callable[[str], str] = input
    # getpass hides what is typed, so a password never shows on screen.
    secret_fn: Callable[[str], str] = getpass.getpass
    show_fn: Callable[[str], None] = print

    def ask(self, prompt: str) -> str:
        """Show a prompt and return what the user typed."""
        return self.ask_fn(prompt)

    def ask_secret(self, prompt: str) -> str:
        """Like ask, but the typed text is hidden (for passwords)."""
        return self.secret_fn(prompt)

    def show(self, text: str = "") -> None:
        """Print a line of text for the user."""
        self.show_fn(text)
