"""Arabic display text for the web interface, all in one place (like ui/texts.py for the CLI).

Field and category names are saved as stable English keys ("duration", "Study").
Only what the user SEES is translated here, so the data never changes with the language.
A custom category or field the user named themselves is shown exactly as they typed it.
"""

CATEGORY_NAMES = {
    "Study": "مذاكرة",
    "Gym": "جيم",
    "Sleep": "نوم",
    "Courses": "دورات",
    "Gaming": "لعب",
    "Outings": "طلعات",
}

CATEGORY_ICONS = {
    "Study": "book-open",
    "Gym": "flame",
    "Sleep": "moon",
}
DEFAULT_CATEGORY_ICON = "layout-grid"

FIELD_LABELS = {
    "duration": "المدة",
    "subject": "المادة",
    "focus": "التركيز",
    "goal_met": "حققت الهدف؟",
    "workout": "التمرين",
    "intensity": "الشدة",
    "hours": "الساعات",
    "quality": "جودة النوم",
    "course": "الدورة",
    "lessons": "الدروس",
    "game": "اللعبة",
    "place": "المكان",
    "enjoyment": "الاستمتاع",
}

UNIT_LABELS = {
    "minutes": "دقيقة",
    "hours": "ساعة",
    "lessons": "درس",
}

YES = "نعم"
NO = "لا"
OTHER_NUMBER = "رقم آخر"
MORE_DETAILS = "تفاصيل أكثر"
SAVE = "حفظ"
SAVED = "انحفظ"
CLOSE = "إغلاق"
NOTHING_TODAY = "ما سجّلت اليوم"
TODAY_PREFIX = "اليوم:"
LOGGED_TIMES = "سجّلت {count} مرة"
NEED_A_VALUE = "اختر قيمة أو عبّ حقل واحد على الأقل."
BAD_VALUE = "قيمة غير صحيحة في: {field}"


def category_name(key: str) -> str:
    """Arabic name of a template category, or the user's own name unchanged."""
    return CATEGORY_NAMES.get(key, key)


def field_label(name: str) -> str:
    """Arabic label of a template field, or the field key with "_" shown as spaces."""
    return FIELD_LABELS.get(name, name.replace("_", " "))


def unit_label(unit: str | None) -> str:
    """Arabic unit, or the unit as typed, or "" when there is none."""
    if unit is None:
        return ""
    return UNIT_LABELS.get(unit, unit)
