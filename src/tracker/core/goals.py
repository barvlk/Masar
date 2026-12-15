"""Daily goals: how far today's entries are from a path's daily goal.

Pure functions: entries in, progress out. Nothing is asked: "did you reach your goal?"
is answered by adding up what was logged today in the path's main field.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from tracker.core.entries import Entry
from tracker.core.quick_log import main_field
from tracker.core.templates import Category


@dataclass(frozen=True)
class GoalProgress:
    """Today's total against the goal. `ratio` is capped at 1 (for a progress bar)."""

    done: float
    goal: float

    @property
    def reached(self) -> bool:
        """True once today's total is at least the goal."""
        return self.done >= self.goal

    @property
    def ratio(self) -> float:
        """How full the bar is, from 0 to 1 (going over the goal still shows full)."""
        return min(self.done / self.goal, 1.0)


def daily_progress(path: Category, entries: Iterable[Entry], day: date) -> GoalProgress | None:
    """Today's progress toward `path`'s daily goal, or None if it has no goal.

    Every entry of the path on `day` counts: three study sessions of 40 minutes
    reach a 120-minute goal.
    """
    if path.daily_goal is None:
        return None
    field = main_field(path)
    done = sum(
        float(entry.values[field.name])
        for entry in entries
        if entry.category == path.name and entry.date == day and field.name in entry.values
    )
    return GoalProgress(done=done, goal=path.daily_goal)
