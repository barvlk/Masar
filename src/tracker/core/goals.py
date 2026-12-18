"""Goals: how far a path's entries are from its goal, for today or for this week.

Pure functions: entries in, progress out. Nothing is asked: "did you reach your goal?"
is answered by adding up what was logged in the goal's field, over the day (a daily
goal) or over the week so far (a weekly goal).
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta

from tracker import config
from tracker.core.entries import Entry
from tracker.core.quick_log import main_field
from tracker.core.templates import Category, Field

DAYS_IN_WEEK = 7


@dataclass(frozen=True)
class GoalProgress:
    """The total so far against the goal. `ratio` is capped at 1 (for a progress bar)."""

    done: float
    goal: float
    period: str = "day"  # "day" or "week": which total `done` is

    @property
    def reached(self) -> bool:
        """True once the total is at least the goal."""
        return self.done >= self.goal

    @property
    def ratio(self) -> float:
        """How full the bar is, from 0 to 1 (going over the goal still shows full)."""
        return min(self.done / self.goal, 1.0)


def week_start(day: date) -> date:
    """The first day of the week that contains `day` (a Sunday, with WEEK_START = 6)."""
    # weekday() - WEEK_START, wrapped into 0..6, is how many days we are past the start.
    return day - timedelta(days=(day.weekday() - config.WEEK_START) % DAYS_IN_WEEK)


def goal_field(path: Category) -> Field:
    """The field the goal counts: the one the user chose, else the main field, else the
    first number field (a custom path may start with a text field)."""
    for field in path.fields:
        if field.name == path.goal_field:
            return field
    main = main_field(path)
    if main.type == "number":
        return main
    return next((field for field in path.fields if field.type == "number"), main)


def goal_progress(path: Category, entries: Iterable[Entry], day: date) -> GoalProgress | None:
    """Progress toward `path`'s goal on `day`, or None if it has no goal.

    Daily goal: every entry of `day` counts (three study sessions of 40 minutes reach
    a 120-minute goal). Weekly goal: every entry from the week's first day up to `day`.
    """
    if path.goal is None:
        return None
    field = goal_field(path)
    first = week_start(day) if path.goal_period == "week" else day
    done = sum(
        float(entry.values[field.name])
        for entry in entries
        if entry.category == path.name and first <= entry.date <= day and field.name in entry.values
    )
    return GoalProgress(done=done, goal=path.goal, period=path.goal_period)


# The old name, kept for callers written before weekly goals.
daily_progress = goal_progress
