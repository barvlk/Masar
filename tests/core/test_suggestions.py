"""Tests for core/suggestions.py: searching templates by any name, suggestions by profile."""

from datetime import date

import pytest

from tracker.core.profile import Profile
from tracker.core.suggestions import normalize, search_templates, suggested_templates

TODAY = date(2026, 12, 15)
YOUNG_MAN = Profile("مجيد", 2004, "male")  # 22
WOMAN = Profile("سارة", 1995, "female")  # 31


# ---------------- normalize ----------------


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ("قراءة", "قراءه"),
        ("إختبار", "اختبار"),
        ("مُذَاكَرَة", "مذاكرة"),
        ("STUDY", "study"),
        ("مذاكـــرة", "مذاكرة"),
    ],
)
def test_ways_of_writing_the_same_word_become_equal(one: str, other: str) -> None:
    assert normalize(one) == normalize(other)


# ---------------- search_templates ----------------


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("مذاكرة", ["Study"]),
        ("ابي اتابع دورتي الشهرية", ["Period"]),
        ("الدورة الشهريه", ["Period"]),
        ("قراءه", ["Reading"]),
        ("كتب", ["Reading"]),
        ("بالجيم", ["Gym"]),
        ("شرب الماء", ["Water"]),
        ("Steps", ["Walking"]),
        ("دورة", ["Courses", "Period"]),  # could be either: the user picks
    ],
)
def test_search_understands_many_ways_of_saying_it(query: str, expected: list[str]) -> None:
    assert search_templates(query) == expected


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        # Endings: possessive, plural, or both ("خطوات" + "ي").
        ("نومه", "Sleep"),
        ("خطواتي", "Walking"),
        ("كتابي", "Reading"),
        ("رواياتي", "Reading"),
        ("تماريني", "Gym"),
        ("امتحاناتي", "Study"),
        ("واجباتي", "Study"),
        ("العابي", "Gaming"),
        ("سفرتي", "Outings"),
        ("مذاكرتي", "Study"),
        # Verbs, the way people actually type them.
        ("نايم", "Sleep"),
        ("اذاكر", "Study"),
        ("قريت", "Reading"),
        ("تمرنت", "Gym"),
        ("العب", "Gaming"),
        ("مشيت", "Walking"),
        ("طلعتي", "Outings"),
        # Gulf words and longer sentences.
        ("شرب المويه", "Water"),
        ("كاسات مويه", "Water"),
    ],
)
def test_search_understands_endings_and_verbs(query: str, expected: str) -> None:
    """Reported by the user: "نومه", "نايم", "خطواتي"... found nothing before."""
    assert search_templates(query) == [expected]


@pytest.mark.parametrize("query", ["طبخ", "سيارة", "قهوة"])
def test_unrelated_words_still_find_nothing(query: str) -> None:
    """Stemming must not make everything match something."""
    assert search_templates(query) == []


def test_a_precise_keyword_beats_a_shared_stem() -> None:
    """ "دورتي" (a period) and "دورات" (courses) share the stem "دور": the keyword decides."""
    assert search_templates("دورتي") == ["Period"]
    assert search_templates("دورات") == ["Courses"]


def test_search_while_still_typing() -> None:
    """ "قرا" is the start of "قراءة": live search shows Reading before the word is done."""
    assert search_templates("قرا") == ["Reading"]


def test_a_keyword_inside_another_word_does_not_match() -> None:
    """ "لعب" is inside "ملعب" (a stadium): not a gaming match."""
    assert "Gaming" not in search_templates("ملعب كورة")


@pytest.mark.parametrize("query", ["", " ", "م", "xyz123", "طبخ"])
def test_nothing_found(query: str) -> None:
    assert search_templates(query) == []


# ---------------- suggested_templates ----------------


def test_young_users_see_study_first() -> None:
    assert suggested_templates(YOUNG_MAN, [], TODAY)[0] == "Study"


def test_adults_see_sleep_and_gym_before_study() -> None:
    order = suggested_templates(Profile("خالد", 1980, "male"), [], TODAY)
    assert order.index("Study") > order.index("Sleep")


def test_period_is_suggested_first_to_women_only() -> None:
    assert suggested_templates(WOMAN, [], TODAY)[0] == "Period"
    assert "Period" not in suggested_templates(YOUNG_MAN, [], TODAY)


def test_period_can_still_be_found_by_anyone_through_search() -> None:
    assert search_templates("الدورة الشهرية") == ["Period"]


def test_taken_templates_are_left_out_ignoring_case() -> None:
    order = suggested_templates(WOMAN, ["study", "PERIOD"], TODAY)
    assert "Study" not in order
    assert "Period" not in order


def test_no_profile_uses_the_normal_order_without_gender_templates() -> None:
    order = suggested_templates(None, [], TODAY)
    assert "Period" not in order
    assert len(order) == 9
