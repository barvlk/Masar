"""How numbers and values look on screen: the ONE place that formats them for the web.

Numbers always use Western digits (1 2 3), in both languages: the user chose a
language setting instead of a digit setting. Input still accepts Arabic digits too
(core/validation.py reads "٤٥"), so nobody has to switch keyboards.

Text the user typed (a subject, a note) is never changed.
"""

from tracker.core.templates import Field
from tracker.core.validation import FieldValue
from tracker.ui.web import labels

MAX_DECIMALS = 2  # 7.333333 shows as 7.33: more is noise on a screen

# Unicode's "first strong isolate" and "pop directional isolate": an invisible pair that
# does in plain text what <bdi> does in HTML (see isolate).
_FIRST_STRONG_ISOLATE = "\u2068"
_POP_ISOLATE = "\u2069"


def isolate(text: str) -> str:
    """Wrap text the user typed so its direction can't mix with the sentence around it.

    The page is right-to-left; a name like 'TEST_123 <b>test</b>' is left-to-right.
    Inside an Arabic sentence, the browser decides the direction of the signs at the
    name's edges (">", ")", ".") from the Arabic around them, so they jump to the other
    end and even turn around: '<TEST_123 <b>test</b'. Between the two marks, the text
    takes the direction of its own first letter and is laid out as one block.

    Used where user text goes INTO a sentence or a select option, where HTML's <bdi>
    can't go. Text alone in the page uses <bdi> or dir="auto" in the template.
    Invisible on screen and ignored by screen readers.
    """
    return f"{_FIRST_STRONG_ISOLATE}{text}{_POP_ISOLATE}"


def format_number(value: float) -> str:
    """Return a number for display: 45.0 -> "45", 7.5 -> "7.5", 1234 -> "1,234".

    Whole numbers lose their ".0", others keep at most two decimals, and big ones
    get a thousands separator.
    """
    rounded = round(float(value), MAX_DECIMALS)
    if rounded.is_integer():
        return f"{int(rounded):,}"  # ":," adds the thousands separator
    # "g" would switch to 1e+06 for big numbers, so we format with 2 decimals
    # and then strip the zeros we don't need: "7.50" -> "7.5".
    return f"{rounded:,.{MAX_DECIMALS}f}".rstrip("0").rstrip(".")


def count_phrase(count: float, unit: str, lang: str) -> str | None:
    """Say a number with its counted noun, the way each language says it.

    Arabic (the rules of the number and the counted noun):
        1 -> "يوم واحد" / "دقيقة واحدة"   (the noun, then "one" in its gender)
        2 -> "يومين" / "دقيقتين"           (the dual form alone)
        3 to 10 -> "3 أيام" / "5 دقائق"     (the plural)
        0, 11 and more, fractions -> "11 يوم" / "7.5 ساعة"   (the singular)
    English: "1 day", "2 days", "45 min".
    Returns None for a unit we don't know (one the user typed): we can't guess its
    plural, so the caller shows it a safe way instead ("الصفحات: 20").
    """
    forms = labels.COUNT_FORMS.get(unit)
    if forms is None:
        return None
    number = format_number(count)
    whole = float(count).is_integer()
    if lang == "en":
        one, many = forms["en"]
        return f"{number} {one if count == 1 else many}"
    one, two, few, many, feminine = forms["ar"]
    if whole and count == 1:
        return f"{one} {'واحدة' if feminine else 'واحد'}"
    if whole and count == 2:
        return two
    if whole and 3 <= count <= 10:
        return f"{number} {few}"
    return f"{number} {many}"


def format_total(total: float, field: Field, lang: str) -> str:
    """A total (like a week's) in the friendliest unit: 240 minutes reads "4 ساعات".

    Minutes of an hour or more become hours (one decimal at most: "2.5 ساعة");
    anything else is counted like format_amount.
    """
    if field.unit == "minutes" and total >= 60:
        hours = round(total / 60, 1)
        return count_phrase(hours, "hours", lang) or format_number(hours)
    return format_amount(total, field, lang)


def format_amount(value: float, field: Field, lang: str) -> str:
    """A number of a field, where the field's NAME is already on screen next to it.

    A known unit is counted properly ("45 دقيقة", "كوبين"); a unit the user typed
    shows the number alone, since the field name (and unit) are already shown.
    """
    if field.unit is not None:
        phrase = count_phrase(value, field.unit, lang)
        if phrase is not None:
            return phrase
    return format_number(value)


def format_value(value: FieldValue, field: Field, lang: str) -> str:
    """Return a saved value the way the user should read it, in `lang`.

    number: "45 دقيقة" / "45 min" (counted properly, see count_phrase), or
    "الصفحات: 20" for a unit the user typed; scale: "4"; yes/no: "نعم" / "Yes";
    text: as typed.
    """
    if isinstance(value, bool):  # bool first: True is also an int in Python
        return labels.t("yes" if value else "no", lang)
    if isinstance(value, str):
        return value  # the user's own text, never changed
    if field.unit is not None and count_phrase(value, field.unit, lang) is None:
        # A unit the user typed: we don't know its plural, so name the field instead
        # of risking "2 كوب"-style mistakes: "الصفحات: 20".
        return f"{labels.field_title(field, lang)}: {format_number(value)}"
    return format_amount(value, field, lang)


def format_goal_pair(done: float, goal: float, field: Field, lang: str) -> tuple[str, str]:
    """The progress numbers of a goal, both in the SAME unit: ("0", "ساعتين").

    A goal of 60 minutes or more is said in hours ("ساعتين", not "120 دقيقة"), like
    the card's week line above it. The done part then carries its own unit, so
    "45 دقيقة من ساعتين" can't be misread as 45 hours; nothing done yet is just "0".
    """
    if field.unit == "minutes" and goal >= 60:
        done_text = format_total(done, field, lang) if done else format_number(0)
        return done_text, format_total(goal, field, lang)
    return format_number(done), format_amount(goal, field, lang)
