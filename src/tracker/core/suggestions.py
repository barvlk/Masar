"""Which templates to offer: searching by any name the user types, and suggestions by profile.

Pure functions, no files: text and a profile in, template names out. Nothing is sent
anywhere; the "understanding" is a keyword table, which is enough for the templates
we have (the AI version is an idea for Phase 4, in IDEAS.md).

Arabic is written in many ways ("قراءه" / "قراءة", "إختبار" / "اختبار", with or without
tashkeel), so both the typed text and the keywords are normalized the same way first.
"""

import re
from collections.abc import Iterable
from datetime import date

from tracker.core import templates
from tracker.core.profile import Profile, age

# Words that point to each template, in Arabic (Gulf and standard) and English.
# Nouns AND the verbs people actually type ("نايم", "اذاكر", "قريت", "تمرنت"): stems
# (see _stem) handle endings like "خطواتي" or "نومه", but not a different verb form.
KEYWORDS: dict[str, tuple[str, ...]] = {
    "Study": (
        *("مذاكرة", "ذاكر", "اذاكر", "يذاكر", "ذاكرت", "مذاكرتي", "دراسة", "ادرس", "درست"),
        *("مراجعة", "اراجع", "اختبار", "اختبارات", "امتحان", "امتحانات", "واجب", "واجبات"),
        *("جامعة", "مدرسة", "حصة", "study", "exam"),
    ),
    "Gym": (
        *("جيم", "نادي", "رياضة", "تمرين", "تمارين", "تمرن", "اتمرن", "تمرنت", "حديد"),
        *("لياقة", "كارديو", "عضلات", "gym", "workout", "fitness"),
    ),
    "Sleep": (
        *("نوم", "نام", "انام", "ينام", "نمت", "نايم", "نايمه", "نومة", "قيلولة", "سهر"),
        *("سهرت", "صحيت", "sleep"),
    ),
    "Courses": (
        *("دورات", "كورس", "كورسات", "تعلم", "اتعلم", "تعلمت", "تعليم", "درس", "دروس"),
        *("شهادة", "course", "courses"),
    ),
    "Gaming": (
        *("لعب", "العب", "يلعب", "لعبت", "العاب", "لعبة", "قيمز", "قيم", "بلايستيشن"),
        *("بلاستيشن", "سوني", "اكسبوكس", "game", "gaming"),
    ),
    "Outings": (
        *("طلعة", "طلعات", "اطلع", "طلعت", "مشوار", "مشاوير", "كشتة", "كشته", "سفر"),
        *("سفرة", "رحلة", "outing", "trip"),
    ),
    "Reading": (
        *("قراءة", "اقرا", "اقرأ", "قريت", "قرات", "يقرا", "كتاب", "كتب", "رواية"),
        *("روايات", "مطالعة", "reading", "book", "books"),
    ),
    "Water": (
        *("ماء", "مويه", "موية", "مياه", "شرب", "اشرب", "شربت", "يشرب", "كاسات", "كاس"),
        *("water", "drink"),
    ),
    "Walking": (
        *("مشي", "امشي", "مشيت", "يمشي", "ماشي", "خطوة", "خطوات", "هرولة", "اهرول"),
        *("walk", "walking", "steps"),
    ),
    "Period": (
        *("الدورة الشهرية", "دورة شهرية", "دورتي", "دورتي الشهرية", "الحيض", "حيض"),
        *("العادة الشهرية", "period"),
    ),
}
# "دورة" alone could be a course or a period: it matches both, and the user picks.
SHARED_KEYWORDS: dict[str, tuple[str, ...]] = {
    "دورة": ("Courses", "Period"),
    "دوره": ("Courses", "Period"),
}

# Templates only SUGGESTED to some people. Anyone can still find them by searching.
FOR_GENDER: dict[str, str] = {"Period": "female"}

# Suggestion order by age: students first see study, older users see courses and reading.
_YOUNG_FIRST = (
    "Study",
    "Sleep",
    "Gym",
    "Reading",
    "Water",
    "Walking",
    "Courses",
    "Gaming",
    "Outings",
)
_ADULT_FIRST = (
    "Sleep",
    "Gym",
    "Reading",
    "Courses",
    "Water",
    "Walking",
    "Study",
    "Outings",
    "Gaming",
)
YOUNG_UNTIL = 24  # up to this age, studying is usually the main thing

_TASHKEEL = re.compile(r"[ً-ْٰـ]")  # short vowels, shadda, sukun, tatweel
_SAME_LETTERS = str.maketrans(
    {"أ": "ا", "إ": "ا", "آ": "ا", "ة": "ه", "ى": "ي", "ؤ": "و", "ئ": "ي"}
)


def normalize(text: str) -> str:
    """Make two ways of writing the same word equal: "قراءة" and "قراءه", "أ" and "ا".

    Lowercase (for English), drop tashkeel and tatweel, unify letters that people
    swap, squeeze spaces.
    """
    text = _TASHKEEL.sub("", text.casefold())
    text = text.translate(_SAME_LETTERS)
    return re.sub(r"\s+", " ", text).strip()


def search_templates(query: str) -> list[str]:
    """Return the templates that match what the user typed, in display order.

    Three levels, the first that finds something wins:
    1. a keyword appears as a whole word ("ابي اتابع دورتي" finds "دورتي"),
    2. a typed word and a keyword have the same stem ("خطواتي" and "خطوات" -> "خطو"),
    3. the user is still typing the start of a keyword ("قرا" -> "قراءة").
    Precise levels win so close stems don't mix things up: "دورتي" (a period) and
    "دورات" (courses) share the stem "دور", but "دورتي" is a keyword, so level 1 decides.
    """
    text = normalize(query)
    if len(text) < 2:  # one letter matches too much to be useful
        return []
    whole = {name for name, words in KEYWORDS.items() if _has_word(text, words)}
    for word, names in SHARED_KEYWORDS.items():
        # The vague word only counts when nothing more precise matched: in
        # "الدورة الشهرية", "الشهرية" already said it's a period, not a course.
        if _has_word(text, (word,)) and not whole.intersection(names):
            whole.update(names)
    found = (
        whole
        or {name for name, words in KEYWORDS.items() if _shares_a_stem(text, words)}
        or {name for name, words in KEYWORDS.items() if _starts_a_word(text, words)}
    )
    return [name for name in templates.list_templates() if name in found]


def suggested_templates(profile: Profile | None, taken: Iterable[str], today: date) -> list[str]:
    """Return the templates to suggest, best first, leaving out those already taken.

    Without a profile (accounts made in the CLI) the normal order is used, and
    gender-specific templates are not suggested (they can still be searched).
    """
    taken_names = {name.casefold() for name in taken}
    young = profile is not None and age(profile, today) <= YOUNG_UNTIL
    order = _YOUNG_FIRST if young else _ADULT_FIRST
    suggestions = [name for name in order if name.casefold() not in taken_names]
    for name, gender in FOR_GENDER.items():
        # Gender-specific templates go first for the people they're made for.
        if profile is not None and profile.gender == gender and name.casefold() not in taken_names:
            suggestions.insert(0, name)
    return suggestions


def _has_word(text: str, words: Iterable[str]) -> bool:
    """True if any keyword appears in the text as a whole word.

    Whole words, so "لعب" doesn't match inside "ملعب". The Arabic article and a few
    letters that attach to the front of a word are allowed ("اللعب", "بالجيم", "والنوم").
    """
    attached = r"(?:و|ب|ف|ل|ال|وال|بال|فال|لل)?"
    return any(
        re.search(rf"(?:^|\s){attached}{re.escape(normalize(word))}(?:$|\s)", text)
        for word in words
    )


def _starts_a_word(text: str, words: Iterable[str]) -> bool:
    """True if the text is the start of a keyword: live search, "قرا" while typing "قراءة"."""
    return any(normalize(word).startswith(text) for word in words)


# Letters stuck to the front or the end of Arabic words. Kept short on purpose:
# stripping too much turns words into other words.
_PREFIXES = ("وال", "بال", "فال", "كال", "لل", "ال", "و", "ف", "ب", "ل")
_SUFFIXES = (
    "هما",
    "كما",
    "ات",
    "ون",
    "ين",
    "ها",
    "هم",
    "كم",
    "نا",
    "ني",
    "تي",
    "ته",
    "ه",
    "ي",
    "ك",
)
MIN_STEM = 3  # a 2-letter stem would match far too many words


def _stems(word: str) -> set[str]:
    """Every rough stem of an Arabic word: without one attached prefix and up to two endings.

    "خطواتي" -> {"خطواتي", "خطوات", "خطوا", "خطو"}: the possessive "ي", then the
    plural "ات". Two words match when their stem sets share a member. It is not real
    morphology (that needs a dictionary), just enough to match common endings.
    A strip that would leave fewer than MIN_STEM letters is skipped.
    """
    bases = {word}
    for prefix in _PREFIXES:
        if word.startswith(prefix) and len(word) - len(prefix) >= MIN_STEM:
            bases.add(word[len(prefix) :])
    stems = set(bases)
    current = bases
    for _ in range(2):  # at most two endings: plural + possessive
        current = {
            form[: -len(suffix)]
            for form in current
            for suffix in _SUFFIXES
            if form.endswith(suffix) and len(form) - len(suffix) >= MIN_STEM
        }
        stems |= current
    return stems


def _shares_a_stem(text: str, words: Iterable[str]) -> bool:
    """True if a typed word and a one-word keyword have a stem in common."""
    typed: set[str] = set()
    for word in text.split():
        typed |= _stems(word)
    return any(" " not in normalize(word) and _stems(normalize(word)) & typed for word in words)
