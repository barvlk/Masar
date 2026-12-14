"""CLI screens for categories: add templates or custom ones, archive and restore."""

from tracker import config
from tracker.core import categories, templates
from tracker.core.categories import CategoryError
from tracker.core.templates import Field
from tracker.ui import texts
from tracker.ui.console import Console
from tracker.ui.prompts import ask_yes_no, choose


def manage_categories(console: Console, username: str) -> None:
    """List the user's categories and let them add, archive or restore some."""
    options = [texts.ADD_TEMPLATE, texts.ADD_CUSTOM, texts.ARCHIVE, texts.RESTORE]
    actions = [add_templates, add_custom_category, archive_category, restore_category]
    while True:
        _show_category_lists(console, username)
        choice = choose(console, "", options)
        if choice is None:
            return
        actions[choice](console, username)


def add_templates(console: Console, username: str) -> None:
    """Let the user add ready-made categories, one after another, until Back."""
    while True:
        # casefold, like core's own check: to core "study" and "Study" are the same name,
        # so a template whose name is taken in any case must not be offered.
        all_categories = categories.list_categories(username, include_archived=True)
        taken = {c.name.casefold() for c in all_categories}
        available = [name for name in templates.list_templates() if name.casefold() not in taken]
        if not available:
            console.show(texts.ALL_TEMPLATES_ADDED)
            return
        choice = choose(console, texts.WHICH_TEMPLATE, available)
        if choice is None:
            return
        try:
            added = categories.add_template(username, available[choice])
        except CategoryError as error:
            # Safety net, like the other menus: core may refuse for a reason the list
            # didn't foresee; show its message instead of crashing the whole program.
            console.show(str(error))
            continue
        console.show(texts.ADDED.format(name=added.name))


def add_custom_category(console: Console, username: str) -> None:
    """Ask for a name and fields, then create the user's own category."""
    name = console.ask(texts.CATEGORY_NAME)
    fields: list[Field] = []
    while len(fields) < config.MAX_FIELDS_PER_CATEGORY:
        field_name = console.ask(texts.FIELD_NAME.format(number=len(fields) + 1)).strip()
        if not field_name:
            break
        type_choice = choose(
            console, texts.FIELD_TYPE.format(name=field_name), list(config.FIELD_TYPES)
        )
        if type_choice is None:
            continue
        field_type = config.FIELD_TYPES[type_choice]
        unit = console.ask(texts.FIELD_UNIT) if field_type == "number" else None
        fields.append(Field(field_name, field_type, unit))

    if not fields:
        console.show(texts.NEED_ONE_FIELD)
        return
    try:
        added = categories.add_custom_category(username, name, fields)
    except CategoryError as error:
        console.show(str(error))
        return
    console.show(texts.ADDED.format(name=added.name))


def archive_category(console: Console, username: str) -> None:
    """Pick an active category and archive it (after confirming)."""
    active = categories.list_categories(username)
    if not active:
        console.show(texts.NO_CATEGORIES)
        return
    choice = choose(console, texts.WHICH_ARCHIVE, [c.name for c in active])
    if choice is None:
        return
    console.show(texts.ARCHIVE_NOTE)
    if ask_yes_no(console, f"{texts.ARCHIVE} '{active[choice].name}'?"):
        archived = categories.archive_category(username, active[choice].name)
        console.show(texts.ARCHIVED.format(name=archived.name))


def restore_category(console: Console, username: str) -> None:
    """Pick an archived category and bring it back."""
    archived = categories.list_archived_categories(username)
    if not archived:
        console.show(texts.NOTHING_ARCHIVED)
        return
    choice = choose(console, texts.WHICH_RESTORE, [c.name for c in archived])
    if choice is None:
        return
    restored = categories.restore_category(username, archived[choice].name)
    console.show(texts.RESTORED.format(name=restored.name))


def _show_category_lists(console: Console, username: str) -> None:
    """Print the user's active and archived category names."""
    active = [c.name for c in categories.list_categories(username)]
    archived = [c.name for c in categories.list_archived_categories(username)]
    console.show(texts.CATEGORIES_TITLE)
    console.show(texts.ACTIVE_LIST.format(names=", ".join(active) or texts.NONE))
    console.show(texts.ARCHIVED_LIST.format(names=", ".join(archived) or texts.NONE))
