"""Correlation: do two fields go up and down together?

Uses Pearson's r, a number from -1 to +1:
- +1: they rise and fall together perfectly;
-  0: no straight-line link;
- -1: when one rises, the other falls.

A correlation is NOT a cause. Sleep and study can move together because of a
third thing (a holiday gives time for both), the cause can run the other way,
or it can be luck. So we only ever say "linked", never "because of".

Input is the wide daily table from stats.daily_table. Only days where BOTH
fields have a value are used; that is why missing days are NaN there, not 0.
"""

import math
from dataclasses import dataclass

import pandas as pd

from tracker import config
from tracker.algorithms.stats import Column

SAME_FIELD_ERROR = "Pick two different fields to compare."

# Common rule of thumb for |r|: the first level the size reaches, from the top.
STRENGTH_LEVELS: tuple[tuple[float, str], ...] = (
    (0.5, "strong"),
    (0.3, "moderate"),
    (0.1, "weak"),
)
NO_LINK = "none"


@dataclass(frozen=True)
class Correlation:
    """The result of comparing two fields.

    r is None when there is not enough data, or when a field never changes
    (always 8 hours of sleep: nothing to compare, and the math divides by 0).
    """

    r: float | None
    days: int

    @property
    def enough_days(self) -> bool:
        """True when there are enough shared days for r to mean something."""
        return self.days >= config.CORRELATION_MIN_DAYS

    @property
    def strength(self) -> str | None:
        """How strong the link is ("none" to "strong"), or None without an r."""
        return None if self.r is None else strength(self.r)

    @property
    def is_clear(self) -> bool:
        """True when r is big enough, for this many days, to be unlikely to be luck."""
        return self.r is not None and abs(self.r) >= min_clear_r(self.days)


def correlate(table: pd.DataFrame, first: Column, second: Column) -> Correlation:
    """Compare two fields of the daily table, e.g. ("Sleep", "hours") and ("Study", "focus").

    Any two different fields can be compared, even from the same category.
    A field with no data at all simply gives 0 shared days.
    """
    if first == second:
        raise ValueError(SAME_FIELD_ERROR)
    if first not in table.columns or second not in table.columns:
        return Correlation(r=None, days=0)

    # dropna: keep only the days where both fields were logged.
    pairs = table[[first, second]].dropna()
    days = len(pairs)
    if days < config.CORRELATION_MIN_DAYS:
        return Correlation(r=None, days=days)

    x, y = pairs[first], pairs[second]
    # nunique: how many different values. One value means the field never changed.
    if x.nunique() < 2 or y.nunique() < 2:
        return Correlation(r=None, days=days)

    # Series.corr uses Pearson's r by default.
    r = float(x.corr(y))
    # Floating point can give 1.0000000000000002; keep r inside its real range.
    return Correlation(r=max(-1.0, min(1.0, r)), days=days)


def strength(r: float) -> str:
    """Describe |r| in words: "none", "weak", "moderate" or "strong"."""
    size = abs(r)  # the sign is the direction, not the strength
    for threshold, label in STRENGTH_LEVELS:
        if size >= threshold:
            return label
    return NO_LINK


def min_clear_r(days: int) -> float:
    """Return the smallest |r| that is unlikely to be luck for this many days.

    Rule of thumb 2 / sqrt(days + 2), close to the usual 95% test:
    14 days -> 0.50, 30 days -> 0.35. More days, smaller r is enough.
    """
    return 2 / math.sqrt(days + 2)
