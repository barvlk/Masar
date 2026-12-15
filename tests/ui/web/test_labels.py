"""Tests for ui/web/labels.py: every word in both languages, and the translations work."""

import pytest

from tracker.core import categories
from tracker.core.templates import Field
from tracker.ui.web import labels


@pytest.mark.parametrize("key", sorted(labels.TEXTS))
def test_every_text_has_both_languages(key: str) -> None:
    """A text with an empty half would show a blank button in one language."""
    arabic, english = labels.TEXTS[key]
    assert arabic.strip()
    assert english.strip()


@pytest.mark.parametrize("key", sorted(labels.TEXTS))
def test_placeholders_match_in_both_languages(key: str) -> None:
    """If Arabic says {name} and English says {nme}, one language would crash."""
    arabic, english = labels.TEXTS[key]
    assert sorted(_placeholders(arabic)) == sorted(_placeholders(english))


@pytest.mark.parametrize(
    "table",
    [labels.CATEGORY_NAMES, labels.TEMPLATE_BLURBS, labels.FIELD_LABELS, labels.UNIT_LABELS],
)
def test_name_tables_have_both_languages(table: dict[str, tuple[str, str]]) -> None:
    for arabic, english in table.values():
        assert arabic.strip() and english.strip()


def test_every_template_has_a_name_a_blurb_and_an_icon() -> None:
    from tracker.core import templates

    for name in templates.list_templates():
        assert name in labels.CATEGORY_NAMES
        assert name in labels.TEMPLATE_BLURBS
        assert name in labels.CATEGORY_ICONS


def test_t_fills_placeholders_in_each_language() -> None:
    assert labels.t("welcome.title", "ar", name="مجيد") == "أهلًا مجيد!"
    assert labels.t("welcome.title", "en", name="Sam") == "Welcome, Sam!"


def test_unknown_key_fails_loudly() -> None:
    with pytest.raises(KeyError):
        labels.t("no.such.key", "ar")


def test_unknown_language_means_arabic() -> None:
    assert labels.clean_language("fr") == "ar"
    assert labels.clean_language(None) == "ar"


def test_names_of_saved_things() -> None:
    assert labels.category_name("Study", "ar") == "مذاكرة"
    assert labels.category_name("Study", "en") == "Study"
    assert labels.category_name("تعلّم لغة", "en") == "تعلّم لغة"  # the user's own name


def test_user_labels_are_never_translated() -> None:
    assert labels.field_title(Field("field_1", "scale", None, "الألم"), "en") == "الألم"
    assert labels.field_title(Field("duration", "number", "minutes"), "en") == "Duration"


def test_core_messages_in_both_languages() -> None:
    message = categories.CATEGORY_EXISTS_ERROR.format(name="Study")
    assert labels.category_message(message, "ar") == "عندك مسار اسمه مذاكرة."
    assert labels.category_message(message, "en") == "You already have a path named Study."


def _placeholders(text: str) -> list[str]:
    """The {names} inside a text."""
    import string

    return [name for _, name, _, _ in string.Formatter().parse(text) if name]


def test_gym_is_called_the_club_in_arabic() -> None:
    """The user's wording: "النادي", not "جيم"."""
    assert labels.category_name("Gym", "ar") == "النادي"
