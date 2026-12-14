"""Start the Masar command-line app.

Run it with `masar` (after `pip install -e .`) or `python -m tracker.main`.
"""

from tracker.ui import cli, texts
from tracker.ui.console import Console


def main() -> None:
    """Run the CLI, and exit quietly if the user presses Ctrl+C or closes the input."""
    try:
        cli.run(Console())
    except (KeyboardInterrupt, EOFError):
        # Ctrl+C (KeyboardInterrupt) or Ctrl+Z/Ctrl+D (EOFError) means "I'm leaving":
        # say goodbye instead of printing a scary error trace.
        print(f"\n{texts.BYE}")


# Runs only when this file is started directly, not when it is imported (e.g. by tests).
if __name__ == "__main__":
    main()
