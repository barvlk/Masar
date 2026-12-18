"""Tests for the library's later rules in core/resources.py (migration 0008 and after):
kinds, subjects, the archive (archive -> restore / delete), search, and entries that
used a resource (links and usage). The first rules are in test_resources.py.
"""

from datetime import date

import pytest
from support.users import make_accounts

from tracker import config
from tracker.core import categories, entries, resources
from tracker.core.resources import Resource, ResourceError


@pytest.fixture(autouse=True)
def paths() -> None:
    """ali has Study (with a "subject" field) and Gym (without); sara has Study."""
    make_accounts("ali", "sara")
    categories.add_template("ali", "Study")
    categories.add_template("ali", "Gym")
    categories.add_template("sara", "Study")


def add(title: str = "Calculus", path: str = "Study", **fields: str) -> Resource:
    """Add one of ali's resources."""
    return resources.add_resource("ali", path, title, **fields)


def log(path: str = "Study", day: date | None = None, **values: str) -> entries.Entry:
    """Save one of ali's entries (30 minutes by default)."""
    return entries.add_entry("ali", path, {"duration": "30", **values}, entry_date=day)


# ---------------- kinds ----------------


def test_a_kind_is_saved_and_optional() -> None:
    assert add(kind="book").kind == "book"
    assert add("No kind").kind is None
    assert {item.kind for item in resources.list_resources("ali")} == {"book", None}


@pytest.mark.parametrize("bad", ["video", "BOOK", "book; drop table", "شرح"])
def test_an_unknown_kind_is_refused(bad: str) -> None:
    with pytest.raises(ResourceError, match=resources.KIND_ERROR):
        add(kind=bad)
    assert resources.list_resources("ali") == []


def test_every_kind_in_config_is_accepted() -> None:
    for kind in config.RESOURCE_KINDS:
        assert add(kind, kind=kind).kind == kind


# ---------------- subjects ----------------


def test_a_subject_is_saved_for_a_path_with_a_subject_field() -> None:
    assert add(subject="  رياضيات   عامة ").subject == "رياضيات عامة"  # spaces tidied


def test_a_subject_is_refused_for_a_path_without_one() -> None:
    """Gym has no "subject" field: the box isn't even shown there."""
    with pytest.raises(ResourceError, match=resources.SUBJECT_NOT_ALLOWED_ERROR):
        add("Squats", path="Gym", subject="رياضيات")


def test_a_too_long_subject_is_refused() -> None:
    with pytest.raises(ResourceError, match="subject"):
        add(subject="x" * (config.SUBJECT_MAX_LENGTH + 1))


def test_best_per_subject_picks_the_best_rated_one() -> None:
    add("Okay math", subject="رياضيات", rating="3")
    add("Great math", subject="رياضيات ", rating="5")  # the same subject
    add("Untried physics", subject="فيزياء")  # not rated: doesn't count
    add("Good physics", subject="فيزياء", rating="4")
    add("No subject", rating="5")
    best = resources.best_per_subject(resources.list_resources("ali"))
    assert [(subject, item.title) for subject, item in best] == [
        ("رياضيات", "Great math"),
        ("فيزياء", "Good physics"),
    ]


def test_known_subjects_come_from_entries_and_resources_once_each() -> None:
    log(subject="رياضيات")
    log(subject="رياضيات ")  # the same subject, written with a space
    add(subject="كيمياء")
    entries.add_entry("sara", "Study", {"subject": "سر سارة", "duration": "10"})
    assert resources.known_subjects("ali") == ["رياضيات", "كيمياء"]


# ---------------- archive, restore, delete ----------------


def test_archiving_hides_a_resource_until_asked() -> None:
    saved = add()
    archived = resources.archive_resource("ali", saved.resource_id)
    assert archived.archived and archived.hidden
    assert resources.list_resources("ali") == []
    assert resources.list_resources("ali", include_archived=True) == [archived]


def test_restoring_brings_it_back() -> None:
    saved = add()
    resources.archive_resource("ali", saved.resource_id)
    assert resources.restore_resource("ali", saved.resource_id) == saved
    assert resources.list_resources("ali") == [saved]


def test_an_archived_resource_can_be_deleted_for_good() -> None:
    saved = add()
    resources.archive_resource("ali", saved.resource_id)
    resources.delete_resource("ali", saved.resource_id)
    assert resources.list_resources("ali", include_archived=True) == []


def test_an_archived_resource_cannot_be_edited() -> None:
    """The archive is read-only: restore first."""
    saved = add()
    resources.archive_resource("ali", saved.resource_id)
    with pytest.raises(ResourceError, match=resources.ARCHIVED_RESOURCE_ERROR):
        resources.update_resource("ali", saved.resource_id, "Study", "New title")


def test_a_resource_of_an_archived_path_is_hidden_but_not_archived_itself() -> None:
    saved = add()
    categories.archive_category("ali", "Study")
    [found] = resources.list_resources("ali", include_archived=True)
    assert found.path_archived and found.hidden and not found.archived
    assert found.resource_id == saved.resource_id


def test_nobody_else_can_archive_restore_or_delete() -> None:
    saved = add()
    resources.archive_resource("ali", saved.resource_id)
    for action in (
        resources.archive_resource,
        resources.restore_resource,
        resources.delete_resource,
    ):
        with pytest.raises(ResourceError, match=resources.RESOURCE_NOT_FOUND_ERROR):
            action("sara", saved.resource_id)
    assert resources.list_resources("ali", include_archived=True)[0].archived


# ---------------- search ----------------


@pytest.mark.parametrize(
    ("query", "found"),
    [
        ("", True),
        ("calc", True),  # case doesn't matter
        ("CALCULUS", True),
        ("مذاكره", True),  # ة/ه don't matter: the note says "مذاكرة"
        ("  الثالث  ", True),  # outer spaces don't matter
        ("physics", False),
    ],
)
def test_search_looks_in_the_title_and_the_note(query: str, found: bool) -> None:
    item = add("Calculus", note="أفضل شرح للمذاكرة، الدرس الثالث")
    assert resources.matches(item, query) is found


# ---------------- entries that used a resource ----------------


def test_an_entry_can_use_a_resource_and_usage_counts_it() -> None:
    item = add()
    first = log(day=date(2026, 12, 1))
    second = log(day=date(2026, 12, 5))
    resources.set_entry_resource("ali", first.entry_id, item.resource_id)
    resources.set_entry_resource("ali", second.entry_id, item.resource_id)
    assert resources.entry_resource("ali", first.entry_id) == item.resource_id
    assert resources.usage("ali") == {item.resource_id: resources.Usage(2, date(2026, 12, 5))}


def test_a_new_link_replaces_the_old_one_and_empty_removes_it() -> None:
    first, second = add("First"), add("Second")
    entry = log()
    resources.set_entry_resource("ali", entry.entry_id, first.resource_id)
    resources.set_entry_resource("ali", entry.entry_id, second.resource_id)
    assert resources.entry_resource("ali", entry.entry_id) == second.resource_id
    resources.set_entry_resource("ali", entry.entry_id, "")
    assert resources.entry_resource("ali", entry.entry_id) == ""
    assert resources.usage("ali") == {}


def test_deleting_the_entry_removes_its_link() -> None:
    item, entry = add(), log()
    resources.set_entry_resource("ali", entry.entry_id, item.resource_id)
    entries.delete_entry("ali", entry.entry_id)
    assert resources.usage("ali") == {}


def test_check_link_wants_the_same_path_and_an_active_resource() -> None:
    study, gym = add(), add("Squats", path="Gym")
    resources.check_link("ali", "Study", study.resource_id)  # fine
    resources.check_link("ali", "Study", "")  # no resource: fine
    with pytest.raises(ResourceError, match=resources.OTHER_PATH_ERROR):
        resources.check_link("ali", "Study", gym.resource_id)
    resources.archive_resource("ali", study.resource_id)
    with pytest.raises(ResourceError, match=resources.ARCHIVED_RESOURCE_ERROR):
        resources.check_link("ali", "Study", study.resource_id)
    # ...but an entry that already used it keeps it when edited.
    resources.check_link("ali", "Study", study.resource_id, current=study.resource_id)


def test_nobody_can_link_someone_elses_entry_or_resource() -> None:
    mine = add()
    hers = resources.add_resource("sara", "Study", "Sara's notes")
    entry = log()
    sara_entry = entries.add_entry("sara", "Study", {"duration": "10"})
    with pytest.raises(ResourceError):
        resources.check_link("ali", "Study", hers.resource_id)
    with pytest.raises(ResourceError):
        resources.set_entry_resource("ali", entry.entry_id, hers.resource_id)
    with pytest.raises(ResourceError):
        resources.set_entry_resource("ali", sara_entry.entry_id, mine.resource_id)
    assert resources.entry_resource("ali", sara_entry.entry_id) == ""
    assert resources.usage("ali") == {} and resources.usage("sara") == {}


def test_export_has_the_new_columns() -> None:
    item = add(kind="book", subject="رياضيات")
    resources.archive_resource("ali", item.resource_id)
    [row] = resources.export_rows("ali")
    assert (row["kind"], row["subject"], row["archived"]) == ("book", "رياضيات", "yes")
    assert list(row) == list(config.RESOURCE_EXPORT_COLUMNS)


# ---------------- search includes the subject ----------------


def test_search_finds_the_subject_too() -> None:
    item = add("Lesson 3", subject="رياضيات")
    assert resources.matches(item, "رياضيات")
    assert resources.matches(item, "  رياضيات  ")  # outer spaces don't matter
    assert resources.matches(item, "رياض")  # part of it is enough
    assert not resources.matches(item, "فيزياء")


@pytest.mark.parametrize("query", ["%", "_", "%_%"])
def test_percent_and_underscore_are_plain_characters(query: str) -> None:
    """Not SQL LIKE: "%" doesn't mean "anything", it finds only a real "%"."""
    plain = add("Calculus", note="no symbols here")
    marked = add("100% sure_thing", note="")
    assert not resources.matches(plain, query)
    assert resources.matches(marked, query) is (query in "100% sure_thing")


# ---------------- same title ----------------


def test_same_title_finds_another_resource_of_the_path() -> None:
    first = add("Calculus")
    assert resources.same_title("ali", "Study", "  calculus ") == first  # name_key
    assert resources.same_title("ali", "Gym", "Calculus") is None  # another path
    assert resources.same_title("ali", "Study", "Physics") is None
    assert resources.same_title("ali", "Study", "Calculus", exclude_id=first.resource_id) is None


def test_same_title_counts_the_archive_and_never_another_user() -> None:
    first = add("Calculus")
    resources.archive_resource("ali", first.resource_id)
    assert resources.same_title("ali", "Study", "Calculus").resource_id == first.resource_id
    assert resources.same_title("sara", "Study", "Calculus") is None
