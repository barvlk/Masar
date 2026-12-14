"""Tests for core/categories.py: each user's own categories.

conftest.py points config.USERS_DIR at a temporary folder for every test,
so these tests never touch the real data/ folder.
"""

import re
from dataclasses import asdict

import pytest

from tracker import config
from tracker.core import categories
from tracker.core.categories import CategoryError
from tracker.core.templates import Field
from tracker.storage import file_storage

PAGES = Field("pages", "number", "pages")


def error_text(template: str, **values: str) -> str:
    """Build the exact message regex for pytest.raises(match=...)."""
    return re.escape(template.format(**values))


# ---------------- data isolation ----------------


def test_new_user_has_no_categories() -> None:
    """Before adding anything, the list is empty (and no file is needed)."""
    assert categories.list_categories("ali") == []


def test_users_cannot_see_each_others_categories() -> None:
    """ali's categories live only in ali's file; sara sees nothing of them."""
    categories.add_template("ali", "Study")
    assert [c.name for c in categories.list_categories("ali")] == ["Study"]
    assert categories.list_categories("sara") == []


def test_categories_are_saved_in_the_users_own_folder() -> None:
    """The file is data/users/<username>/config.json, inside the users folder."""
    categories.add_template("ali", "Gym")
    expected = config.USERS_DIR / "ali" / categories.CONFIG_FILENAME
    assert expected.is_file()


@pytest.mark.parametrize("username", ["../ali", "ali/../sara", "..", "Ali"])
def test_path_traversal_usernames_are_refused(username: str) -> None:
    """A crafted username can't reach another folder, for reading or writing."""
    with pytest.raises(ValueError, match="Invalid username"):
        categories.list_categories(username)
    with pytest.raises(ValueError, match="Invalid username"):
        categories.add_template(username, "Study")


# ---------------- templates ----------------


def test_added_template_survives_reloading() -> None:
    """After saving, reading the file again gives back the same Category object."""
    added = categories.add_template("ali", "sleep")
    assert added.name == "Sleep"
    assert categories.list_categories("ali") == [added]


@pytest.mark.parametrize("again", ["Study", "study", " STUDY "])
def test_same_template_twice_is_refused(again: str) -> None:
    """Two categories with the same name would mix their entries together."""
    categories.add_template("ali", "Study")
    with pytest.raises(CategoryError, match="already have a category"):
        categories.add_template("ali", again)


def test_unknown_template_is_refused() -> None:
    """The template error reaches the UI as a CategoryError."""
    with pytest.raises(CategoryError, match="Unknown template"):
        categories.add_template("ali", "Cooking")


def test_get_category_ignores_case() -> None:
    """Users can type the name in any case."""
    categories.add_template("ali", "Gym")
    assert categories.get_category("ali", " gym ").name == "Gym"


def test_get_missing_category_raises() -> None:
    """Asking for a category the user doesn't have names it in the error."""
    with pytest.raises(
        CategoryError, match=error_text(categories.CATEGORY_NOT_FOUND_ERROR, name="Gym")
    ):
        categories.get_category("ali", "Gym")


# ---------------- custom categories ----------------


def test_custom_category_is_saved_with_arabic_name() -> None:
    """Category names can be Arabic: they live inside the file, never in a path."""
    reading = categories.add_custom_category("ali", "  قراءة ", [PAGES])
    assert reading.name == "قراءة"
    assert categories.get_category("ali", "قراءة") == reading


def test_field_names_are_normalized() -> None:
    """ "Pages Read" and "Mood - Morning" become clean snake_case keys."""
    category = categories.add_custom_category(
        "ali",
        "Reading",
        [Field("Pages Read", "number", " pages "), Field("Mood - Morning", "scale")],
    )
    assert [f.name for f in category.fields] == ["pages_read", "mood_morning"]
    assert category.fields[0].unit == "pages"


def test_blank_unit_becomes_none() -> None:
    """A unit of only spaces means "no unit"."""
    category = categories.add_custom_category("ali", "Reading", [Field("pages", "number", "  ")])
    assert category.fields[0].unit is None


@pytest.mark.parametrize("name", ["", "   ", "x" * (config.CATEGORY_NAME_MAX_LENGTH + 1)])
def test_bad_category_name_is_refused(name: str) -> None:
    """Empty names and names over the limit are refused."""
    with pytest.raises(CategoryError, match=re.escape(categories.CATEGORY_NAME_ERROR)):
        categories.add_custom_category("ali", name, [PAGES])


def test_custom_name_clashing_with_existing_category_is_refused() -> None:
    """A custom "study" can't sit next to the Study template."""
    categories.add_template("ali", "Study")
    with pytest.raises(CategoryError, match="already have a category"):
        categories.add_custom_category("ali", "study", [PAGES])


@pytest.mark.parametrize("count", [0, config.MAX_FIELDS_PER_CATEGORY + 1])
def test_wrong_number_of_fields_is_refused(count: int) -> None:
    """A category needs at least 1 field and at most MAX_FIELDS_PER_CATEGORY."""
    fields = [Field(f"field_{i}", "number") for i in range(count)]
    with pytest.raises(CategoryError, match=re.escape(categories.FIELD_COUNT_ERROR)):
        categories.add_custom_category("ali", "Too", fields)


@pytest.mark.parametrize("bad_name", ["عدد", "1pages", "pages!", "_x", "x" * 31, ""])
def test_bad_field_names_are_refused(bad_name: str) -> None:
    """Field keys must be English snake_case starting with a letter."""
    with pytest.raises(CategoryError, match="must start with an English letter"):
        categories.add_custom_category("ali", "Reading", [Field(bad_name, "number")])


def test_duplicate_field_names_are_refused() -> None:
    """ "Pages" and "pages" become the same key, so they clash."""
    fields = [Field("Pages", "number"), Field("pages", "text")]
    with pytest.raises(CategoryError, match="can't share the name"):
        categories.add_custom_category("ali", "Reading", fields)


def test_unknown_field_type_is_refused() -> None:
    """Only the four types in config.FIELD_TYPES are allowed."""
    with pytest.raises(CategoryError, match=re.escape(categories.FIELD_TYPE_ERROR)):
        categories.add_custom_category("ali", "Reading", [Field("pages", "numbr")])


def test_unit_on_a_text_field_is_refused() -> None:
    """Units only make sense for numbers."""
    with pytest.raises(CategoryError, match=re.escape(categories.FIELD_UNIT_ERROR)):
        categories.add_custom_category("ali", "Reading", [Field("book", "text", "pages")])


def test_refused_category_is_not_saved() -> None:
    """A failed add leaves the user's file unchanged."""
    categories.add_template("ali", "Gym")
    with pytest.raises(CategoryError):
        categories.add_custom_category("ali", "Bad", [])
    saved = file_storage.read_json(file_storage.user_file("ali", categories.CONFIG_FILENAME))
    assert [c["name"] for c in saved["categories"]] == ["Gym"]


# ---------------- archive / restore ----------------


def test_archived_category_is_hidden_but_kept() -> None:
    """Archiving hides it from daily use, but it stays in the file with archived: true."""
    categories.add_template("ali", "Study")
    categories.add_template("ali", "Gym")
    archived = categories.archive_category("ali", "gym")

    assert archived.archived is True
    assert [c.name for c in categories.list_categories("ali")] == ["Study"]
    assert [c.name for c in categories.list_archived_categories("ali")] == ["Gym"]
    saved = file_storage.read_json(file_storage.user_file("ali", categories.CONFIG_FILENAME))
    gym = saved["categories"][1]
    assert (gym["name"], gym["archived"]) == ("Gym", True)


def test_restore_brings_it_back_in_the_same_position() -> None:
    """A restored category is active again and keeps its old place in the list."""
    for name in ("Study", "Gym", "Sleep"):
        categories.add_template("ali", name)
    categories.archive_category("ali", "Gym")
    restored = categories.restore_category("ali", "GYM")

    assert restored.archived is False
    assert [c.name for c in categories.list_categories("ali")] == ["Study", "Gym", "Sleep"]
    assert categories.list_archived_categories("ali") == []


def test_get_archived_category_needs_permission() -> None:
    """By default an archived category is refused, with a hint to restore it."""
    categories.add_template("ali", "Gym")
    categories.archive_category("ali", "Gym")
    with pytest.raises(CategoryError, match="in your archive. Restore it first"):
        categories.get_category("ali", "Gym")
    assert categories.get_category("ali", "Gym", include_archived=True).archived is True


@pytest.mark.parametrize("add_again", ["template", "custom"])
def test_cannot_add_a_name_that_is_in_the_archive(add_again: str) -> None:
    """A second "Gym" would mix with the archived one's entries, so we point to restore."""
    categories.add_template("ali", "Gym")
    categories.archive_category("ali", "Gym")
    with pytest.raises(CategoryError, match="Restore it instead"):
        if add_again == "template":
            categories.add_template("ali", "gym")
        else:
            categories.add_custom_category("ali", "GYM", [PAGES])


def test_archive_and_restore_report_wrong_states() -> None:
    """Missing, already archived, and not archived are all clear errors."""
    categories.add_template("ali", "Gym")
    with pytest.raises(CategoryError, match="no category named Nope"):
        categories.archive_category("ali", "Nope")
    with pytest.raises(CategoryError, match="not in your archive"):
        categories.restore_category("ali", "Gym")
    categories.archive_category("ali", "Gym")
    with pytest.raises(CategoryError, match="already archived"):
        categories.archive_category("ali", "Gym")


def test_archiving_only_affects_that_user() -> None:
    """ali archiving his Study leaves sara's Study active."""
    categories.add_template("ali", "Study")
    categories.add_template("sara", "Study")
    categories.archive_category("ali", "Study")
    assert [c.name for c in categories.list_categories("sara")] == ["Study"]


def test_old_config_without_archived_key_still_loads() -> None:
    """Files saved before archiving existed have no "archived" key: they count as active."""
    path = file_storage.user_file("ali", categories.CONFIG_FILENAME)
    old_format = {"categories": [{"name": "Reading", "fields": [asdict(PAGES)]}]}
    file_storage.write_json(path, old_format)
    [reading] = categories.list_categories("ali")
    assert reading.name == "Reading"
    assert reading.archived is False


# ---------------- labels: fields named in any language ----------------


def test_arabic_labels_get_generated_keys() -> None:
    fields = categories.fields_from_labels([("الألم", "scale", None), ("ملاحظة", "text", None)])
    assert [(f.name, f.label) for f in fields] == [("field_1", "الألم"), ("field_2", "ملاحظة")]


def test_english_labels_keep_a_readable_key() -> None:
    (field,) = categories.fields_from_labels([("Pages Read", "number", "pages")])
    assert (field.name, field.label, field.unit) == ("pages_read", "Pages Read", "pages")


def test_generated_keys_never_collide() -> None:
    """ "field 2" typed as a label would clash with the key made for field 2."""
    fields = categories.fields_from_labels([("أ", "text", None), ("field 1", "text", None)])
    assert len({field.name for field in fields}) == 2


def test_custom_category_with_arabic_labels_is_saved_and_read_back() -> None:
    fields = categories.fields_from_labels([("الألم", "scale", None), ("المزاج", "scale", None)])
    categories.add_custom_category("ali", "دورتي الشهرية", fields)
    saved = categories.get_category("ali", "دورتي الشهرية")
    assert [field.label for field in saved.fields] == ["الألم", "المزاج"]


def test_label_spaces_are_squeezed() -> None:
    fields = categories.fields_from_labels([("  عدد   الصفحات ", "number", None)])
    saved = categories.add_custom_category("ali", "قراءة", fields)
    assert saved.fields[0].label == "عدد الصفحات"


def test_two_fields_with_the_same_label_are_refused() -> None:
    fields = categories.fields_from_labels([("الألم", "scale", None), ("الألم", "text", None)])
    with pytest.raises(CategoryError, match="الألم"):
        categories.add_custom_category("ali", "صحة", fields)


@pytest.mark.parametrize("label", ["م" * 31, "ألم\u200f", "a\x00b"])
def test_bad_labels_are_refused(label: str) -> None:
    fields = [Field("field_1", "scale", None, label)]
    with pytest.raises(CategoryError, match=re.escape(categories.FIELD_LABEL_ERROR)):
        categories.add_custom_category("ali", "صحة", fields)


@pytest.mark.parametrize("name", ["صحة\u202e", "a\x00b", "line\nbreak"])
def test_category_names_with_control_characters_are_refused(name: str) -> None:
    fields = categories.fields_from_labels([("الألم", "scale", None)])
    with pytest.raises(CategoryError, match=re.escape(categories.CATEGORY_NAME_CHARS_ERROR)):
        categories.add_custom_category("ali", name, fields)


def test_old_files_without_labels_still_load() -> None:
    """Fields saved before labels existed have no "label" key: they load with label None."""
    path = file_storage.user_file("ali", categories.CONFIG_FILENAME)
    old = {"name": "Old", "fields": [{"name": "x", "type": "number", "unit": None}]}
    file_storage.write_json(path, {"categories": [old]})
    assert categories.get_category("ali", "Old").fields[0].label is None


def test_new_lines_in_a_label_become_spaces() -> None:
    """Whitespace (new lines too) is squeezed BEFORE the check, so it isn't an error."""
    saved = categories.add_custom_category("ali", "صحة", [Field("field_1", "scale", None, "a\nb")])
    assert saved.fields[0].label == "a b"
