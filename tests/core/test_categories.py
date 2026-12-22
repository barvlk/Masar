"""Tests for core/categories.py: each user's own categories (paths).

conftest.py gives every test its own empty database in a temporary folder,
so these tests never touch the real data/ folder.
"""

import re

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from support.users import PASSWORD, make_accounts

from tracker import config
from tracker.auth import accounts
from tracker.core import categories, entries, resources
from tracker.core.categories import CategoryError
from tracker.core.templates import Field
from tracker.storage import database as db

PAGES = Field("pages", "number", "pages")


@pytest.fixture(autouse=True)
def two_accounts() -> None:
    """Paths belong to accounts, so 'ali' and 'sara' exist in every test."""
    make_accounts("ali", "sara")


def rows(table: db.Table) -> int:
    """How many rows `table` has, for every user together."""
    with db.get_engine().connect() as conn:
        return conn.execute(select(func.count()).select_from(table)).scalar_one()


def error_text(template: str, **values: str) -> str:
    """Build the exact message regex for pytest.raises(match=...)."""
    return re.escape(template.format(**values))


# ---------------- data isolation ----------------


def test_new_user_has_no_categories() -> None:
    """Before adding anything, the list is empty."""
    assert categories.list_categories("ali") == []


def test_users_cannot_see_each_others_categories() -> None:
    """ali's paths are rows with ali's id; sara sees nothing of them."""
    categories.add_template("ali", "Study")
    assert [c.name for c in categories.list_categories("ali")] == ["Study"]
    assert categories.list_categories("sara") == []


def test_categories_are_saved_in_the_database_not_a_file() -> None:
    """One row in categories, one per field in fields, and no config.json any more."""
    categories.add_template("ali", "Gym")
    assert rows(db.categories) == 1
    assert rows(db.fields) == len(categories.get_category("ali", "Gym").fields)
    assert not (config.USERS_DIR / "ali" / "config.json").exists()


def test_no_paths_for_an_account_that_does_not_exist() -> None:
    """A name with no account has nothing, and nothing can be added for it."""
    assert categories.list_categories("ghost") == []
    with pytest.raises(LookupError):
        categories.add_template("ghost", "Study")
    assert rows(db.categories) == 0


@pytest.mark.parametrize("username", ["../ali", "ali/../sara", ".."])
def test_crafted_usernames_are_refused(username: str) -> None:
    """A malformed name is refused loudly: it can only come from a bug or an attack."""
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
    """A failed add leaves nothing behind: no path row, no field rows."""
    categories.add_template("ali", "Gym")
    fields_before = rows(db.fields)
    with pytest.raises(CategoryError):
        categories.add_custom_category("ali", "Bad", [])
    assert [c.name for c in categories.list_categories("ali")] == ["Gym"]
    assert rows(db.fields) == fields_before


# ---------------- archive / restore ----------------


def test_archived_category_is_hidden_but_kept() -> None:
    """Archiving hides it from daily use, but its row stays, with archived = true."""
    categories.add_template("ali", "Study")
    categories.add_template("ali", "Gym")
    archived = categories.archive_category("ali", "gym")

    assert archived.archived is True
    assert [c.name for c in categories.list_categories("ali")] == ["Study"]
    assert [c.name for c in categories.list_archived_categories("ali")] == ["Gym"]
    with db.get_engine().connect() as conn:
        gym = conn.execute(
            select(db.categories.c.name, db.categories.c.archived).where(
                db.categories.c.name_key == "gym"
            )
        ).one()
    assert tuple(gym) == ("Gym", True)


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


# ---------------- delete for good (archived only) ----------------


def fill_gym(username: str = "ali") -> None:
    """A Gym path with one entry, one goal and one library resource linked to the entry."""
    categories.add_template(username, "Gym")
    categories.set_goal(username, "Gym", "30", period=categories.DAILY)
    resource = resources.add_resource(username, "Gym", "Squats video", url="https://e.com/v")
    entry = entries.add_entry(username, "Gym", {"duration": "45"})
    resources.set_entry_resource(username, entry.entry_id, resource.resource_id)


def test_deleting_an_archived_path_removes_everything_under_it() -> None:
    """One DELETE: the database cascade takes its fields, goal, entries with their
    values and resource links, and its library resources, nothing left behind."""
    fill_gym()
    categories.archive_category("ali", "Gym")
    categories.delete_category("ali", "gym")

    assert categories.list_categories("ali", include_archived=True) == []
    for table in (
        db.categories,
        db.fields,
        db.goals,
        db.entries,
        db.entry_values,
        db.resources,
        db.entry_resources,
    ):
        assert rows(table) == 0, table.name


def test_an_active_path_cannot_be_deleted() -> None:
    """Archiving comes first: one tap can never lose months of entries."""
    fill_gym()
    with pytest.raises(CategoryError, match="not in your archive"):
        categories.delete_category("ali", "Gym")
    assert rows(db.entries) == 1


def test_deleting_a_missing_path_is_a_clear_error() -> None:
    with pytest.raises(CategoryError, match="no category named Nope"):
        categories.delete_category("ali", "Nope")


def test_deleting_touches_only_that_users_path() -> None:
    """sara's archived Gym (same name) stays, with her entry."""
    fill_gym("ali")
    fill_gym("sara")
    categories.archive_category("ali", "Gym")
    categories.archive_category("sara", "Gym")
    categories.delete_category("ali", "Gym")
    assert [c.name for c in categories.list_archived_categories("sara")] == ["Gym"]
    assert len(entries.list_entries("sara")) == 1


def test_a_deleted_name_can_be_used_again() -> None:
    fill_gym()
    categories.archive_category("ali", "Gym")
    categories.delete_category("ali", "Gym")
    assert categories.add_template("ali", "Gym").archived is False
    assert entries.list_entries("ali") == []  # the new Gym starts empty


def test_archiving_only_affects_that_user() -> None:
    """ali archiving his Study leaves sara's Study active."""
    categories.add_template("ali", "Study")
    categories.add_template("sara", "Study")
    categories.archive_category("ali", "Study")
    assert [c.name for c in categories.list_categories("sara")] == ["Study"]


def test_fields_keep_their_order() -> None:
    """The `position` column keeps the fields in the order the user built them."""
    fields = [Field("z_last", "number"), Field("a_first", "text"), Field("m_mid", "scale")]
    categories.add_custom_category("ali", "Order", fields)
    keys = [f.name for f in categories.get_category("ali", "Order").fields]
    assert keys == ["z_last", "a_first", "m_mid"]


def test_the_database_refuses_the_same_name_twice_even_if_python_misses_it() -> None:
    """The UNIQUE (user, name_key) rule is the last line: a direct insert is refused too."""
    categories.add_template("ali", "Study")
    with pytest.raises(IntegrityError), db.get_engine().begin() as conn:
        user_id = conn.execute(select(db.users.c.id).where(db.users.c.username == "ali")).scalar()
        conn.execute(
            db.categories.insert().values(
                user_id=user_id, name="STUDY", name_key="study", archived=False, position=9
            )
        )


def test_the_same_name_is_fine_for_two_users() -> None:
    categories.add_template("ali", "Study")
    categories.add_template("sara", "Study")
    assert rows(db.categories) == 2


def test_deleting_the_account_deletes_its_paths() -> None:
    """Paths, fields and goals go with the account (ON DELETE CASCADE)."""
    categories.add_template("ali", "Study")
    categories.set_daily_goal("ali", "Study", "60")
    accounts.delete_account("ali", PASSWORD, "ali")
    assert (rows(db.categories), rows(db.fields), rows(db.goals)) == (0, 0, 0)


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


def test_fields_without_labels_load_with_label_none() -> None:
    """English fields have no label (the key is the name): NULL comes back as None."""
    categories.add_custom_category("ali", "Old", [Field("x", "number")])
    assert categories.get_category("ali", "Old").fields[0].label is None


def test_new_lines_in_a_label_become_spaces() -> None:
    """Whitespace (new lines too) is squeezed BEFORE the check, so it isn't an error."""
    saved = categories.add_custom_category("ali", "صحة", [Field("field_1", "scale", None, "a\nb")])
    assert saved.fields[0].label == "a b"


# ---------------- one name per user, the way people write Arabic (item 1) ----------------


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("نوم", "  نوم  "),  # spaces around
        ("قراءة كتب", "قراءة   كتب"),  # spaces inside
        ("مذاكرة", "مذاكره"),  # ة / ه
        ("أكل", "اكل"),  # أ / ا
        ("إنجليزي", "انجليزي"),  # إ / ا
        ("مشى", "مشي"),  # ى / ي
        ("نَوم", "نوم"),  # a short-vowel mark
        ("نـــوم", "نوم"),  # the stretching "ـ"
        ("Gym Day", "gym day"),  # letter case
    ],
)
def test_names_written_two_ways_are_the_same_path(first: str, second: str) -> None:
    assert categories.name_key(first) == categories.name_key(second)
    categories.add_custom_category("ali", first, [PAGES])
    with pytest.raises(CategoryError, match="already have a category"):
        categories.add_custom_category("ali", second, [PAGES])


def test_the_name_itself_is_kept_as_typed() -> None:
    """Only the hidden comparison key is unified: the user sees what they wrote."""
    categories.add_custom_category("ali", "مذاكرة", [PAGES])
    assert categories.get_category("ali", "مذاكره").name == "مذاكرة"


def test_different_names_stay_different() -> None:
    assert categories.name_key("نوم") != categories.name_key("نور")


def test_the_database_refuses_a_duplicate_key_too() -> None:
    """Even if a bug skipped the check in Python, UNIQUE(user_id, name_key) stops it."""
    categories.add_custom_category("ali", "نوم", [PAGES])
    with pytest.raises(IntegrityError), db.get_engine().begin() as conn:
        user_id = conn.execute(select(db.users.c.id).where(db.users.c.username == "ali")).scalar()
        conn.execute(
            db.categories.insert().values(
                user_id=user_id, name="نَوم", name_key=categories.name_key("نَوم"), position=9
            )
        )


def test_another_user_may_use_the_same_name() -> None:
    categories.add_custom_category("ali", "نوم", [PAGES])
    categories.add_custom_category("sara", "نوم", [PAGES])
