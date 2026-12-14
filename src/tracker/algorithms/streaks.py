"""Streaks: how many days in a row a category was logged.

Pure functions: they take dates and return numbers. They never read files,
so they work the same with CSV today and a database in Phase 3.

A day "counts" when it has at least one entry in the category, whatever the
values are: a streak measures the habit of logging, not reaching a goal.
"""

from collections.abc import Iterable
from datetime import date, timedelta
from itertools import pairwise

ONE_DAY = timedelta(days=1)


def current_streak(dates: Iterable[date], today: date) -> int:
    """Return how many days in a row were logged, ending today.

    If today has no entry yet but yesterday does, the streak is still alive
    and is counted up to yesterday: the day is not over yet.
    Dates after `today` are ignored.
    """
    # A set removes duplicate days and makes `day in logged` fast.
    logged = {day for day in dates if day <= today}

    if today in logged:
        day = today
    elif today - ONE_DAY in logged:
        day = today - ONE_DAY  # grace: you can still log today
    else:
        return 0

    count = 0
    # Walk back one day at a time until a day is missing.
    while day in logged:
        count += 1
        day -= ONE_DAY
    return count


def longest_streak(dates: Iterable[date], today: date) -> int:
    """Return the longest run of consecutive logged days up to `today`.

    Dates after `today` are ignored, exactly like in current_streak, so the
    best streak can never count a day that hasn't happened yet.
    """
    # Same filter as current_streak. A "future" day can exist after a time zone
    # change: an entry made today in Tokyo is still tomorrow in Los Angeles.
    # sorted(set(...)): oldest first, each day once.
    days = sorted({day for day in dates if day <= today})
    if not days:
        return 0

    longest = 1
    run = 1
    # pairwise([a, b, c]) gives (a, b), (b, c): each day with the one before it.
    for previous, day in pairwise(days):
        if day - previous == ONE_DAY:
            run += 1  # the day right after: the run goes on
        else:
            run = 1  # a gap: a new run starts with this day
        longest = max(longest, run)
    return longest
