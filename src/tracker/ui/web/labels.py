"""Arabic display text for the web interface, all in one place (like ui/texts.py for the CLI).

Field and category names are saved as stable English keys ("duration", "Study").
Only what the user SEES is translated here, so the data never changes with the language.
A custom category or field the user named themselves is shown exactly as they typed it.
"""

from tracker import config
from tracker.auth import accounts, rules
from tracker.core import profile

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


# ---------------- Accounts (login, sign-up) ----------------

LOGIN_FAILED = "اسم المستخدم أو كلمة المرور غلط."
ACCOUNT_LOCKED = f"محاولات غلط كثيرة. جرّب بعد {config.LOCKOUT_MINUTES} دقيقة."
RATE_LIMITED = "طلبات كثيرة من جهازك. انتظر شوي وجرّب مرة ثانية."
PASSWORDS_DIFFER = "كلمتا المرور مو متطابقتين."

# The auth/ module speaks English (shared with the CLI). Its messages are translated
# here by looking them up; an unknown message is shown as it is rather than hidden.
_ACCOUNT_MESSAGES = {
    rules.USERNAME_LENGTH_ERROR: (
        f"اسم المستخدم لازم يكون من {config.USERNAME_MIN_LENGTH}"
        f" إلى {config.USERNAME_MAX_LENGTH} حرف."
    ),
    rules.USERNAME_CHARS_ERROR: "اسم المستخدم: حروف إنجليزية وأرقام و _ بس.",
    rules.PASSWORD_LENGTH_ERROR: (
        f"كلمة المرور لازم تكون من {config.PASSWORD_MIN_LENGTH}"
        f" إلى {config.PASSWORD_MAX_LENGTH} حرف."
    ),
    rules.PASSWORD_BYTES_ERROR: "كلمة المرور طويلة. قلّل الحروف العربية أو الإيموجي.",
    rules.PASSWORD_LETTER_ERROR: "كلمة المرور لازم فيها حرف واحد على الأقل.",
    rules.PASSWORD_DIGIT_ERROR: "كلمة المرور لازم فيها رقم واحد على الأقل.",
    accounts.USERNAME_TAKEN_MESSAGE: "اسم المستخدم هذا مأخوذ. جرّب اسم ثاني.",
    accounts.LOGIN_FAILED_MESSAGE: LOGIN_FAILED,
    accounts.ACCOUNT_LOCKED_MESSAGE: ACCOUNT_LOCKED,
    profile.DISPLAY_NAME_ERROR: f"الاسم لازم يكون من 1 إلى {config.DISPLAY_NAME_MAX_LENGTH} حرف.",
    profile.DISPLAY_NAME_CHARS_ERROR: "الاسم فيه رموز مخفية ما نقبلها.",
    profile.AGE_ERROR: f"العمر رقم صحيح من {config.AGE_MIN} إلى {config.AGE_MAX}.",
    profile.GENDER_ERROR: "اختر الجنس.",
}


def account_message(message: str) -> str:
    """Arabic version of a message from auth/, or the message itself if it isn't known."""
    return _ACCOUNT_MESSAGES.get(message, message)
