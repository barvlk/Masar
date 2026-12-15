"""A "Study" path with the fields the template had before goals were computed.

Many older tests use its yes/no field (goal_met) as THE example of a yes/no field:
how yes/no is saved, averaged, charted and reported. The template lost that field
(the daily goal is computed now), so those tests build this custom copy instead and
keep testing exactly the same behavior.
"""

from tracker.core import categories
from tracker.core.templates import Field

OLD_STUDY_FIELDS = [
    Field("subject", "text"),
    Field("duration", "number", "minutes"),
    Field("focus", "scale"),
    Field("goal_met", "yes/no"),
]


def add_study_with_yes_no(username: str) -> None:
    """Give `username` a "Study" path that still has the yes/no field goal_met."""
    categories.add_custom_category(username, "Study", OLD_STUDY_FIELDS)
