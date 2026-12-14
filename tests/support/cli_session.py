"""Shared helpers for the CLI tests: a fake user at the keyboard, and common scripts.

Not a test file itself (no test_ prefix), so pytest doesn't collect it.
Importable as `support.cli_session` because pyproject.toml adds tests/ to pythonpath.
"""

from tracker.ui import cli
from tracker.ui.console import Console

PASSWORD = "MySecret123"

# Main menu numbers, named so a new menu item only means changing them here.
MENU_LOG = "1"
MENU_RECENT = "2"
MENU_REPORTS = "3"
MENU_LIBRARY = "4"
MENU_CATEGORIES = "5"
MENU_ACCOUNT = "6"

LOGIN = ["2", "ali", PASSWORD]  # start menu -> Log in -> username -> password
LOGOUT_QUIT = ["0", "0"]  # main menu -> Log out, start menu -> Quit


class FakeConsole(Console):
    """A Console that answers from a script and remembers what was shown."""

    def __init__(self, answers: list[str]) -> None:
        """`answers` are given to prompts in order, normal and secret alike."""
        self.answers = list(answers)
        self.shown: list[str] = []
        self.prompts: list[str] = []
        self.secret_prompts: list[str] = []
        super().__init__(ask_fn=self._answer, secret_fn=self._secret, show_fn=self.shown.append)

    @property
    def screen(self) -> str:
        """Everything printed for the user, as one text."""
        return "\n".join(self.shown)

    def _answer(self, prompt: str) -> str:
        """Return the next scripted answer (fail clearly if the script ran out)."""
        self.prompts.append(prompt)
        if not self.answers:
            raise AssertionError(f"No scripted answer left for prompt: {prompt!r}")
        return self.answers.pop(0)

    def _secret(self, prompt: str) -> str:
        """Like _answer, but also records that a hidden prompt was used."""
        self.secret_prompts.append(prompt)
        return self._answer(prompt)


def run_session(answers: list[str]) -> FakeConsole:
    """Run the whole CLI with these answers and check every answer was used."""
    console = FakeConsole(answers)
    cli.run(console)
    assert console.answers == [], f"Unused answers: {console.answers}"
    return console
