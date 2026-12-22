"""The Today page (/today): today's quote, your week, and your paths with a quick log.

Everything here is the logged-in user's REAL data: their categories ("paths"), their
entries, their time zone. All the rules live in core/ and algorithms/; this file only
gathers what the page shows and turns the quick-log form into an entries.add_entry call.

The quick log, in two taps: "+" on a card opens a small window (GET /today/log); pick a
value, press save (POST /today/log). The answer replaces that one card, refreshes the
week drawing (out of band), shows a toast, and closes the window. No page reload.
"""

import hashlib
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from tracker import config
from tracker.algorithms import streaks
from tracker.core import categories, entries, goals, quick_log, quotes, resources, units, validation
from tracker.core.categories import CategoryError
from tracker.core.entries import Entry, EntryError
from tracker.core.resources import ResourceError
from tracker.core.templates import Category, Field
from tracker.core.validation import FieldValue, ValidationError, parse_value
from tracker.ui.web import auth, goal_view, labels, week_view
from tracker.ui.web.formatting import (
    count_phrase,
    format_amount,
    format_goal_pair,
    format_number,
    format_total,
    format_value,
    isolate,
)
from tracker.ui.web.templating import FORM_ERROR_STATUS, is_htmx, lang_for, templates

router = APIRouter(prefix="/today")

CurrentUser = Depends(auth.current_user)
OTHER = "other"  # the value of the "other number" button
CATEGORY_FIELD = "_category"  # hidden field; can't clash: field keys start with a letter
RESOURCE_FIELD = "_resource"  # the library resource this entry used ("" = none)


@router.get("", response_class=HTMLResponse)
def today_page(request: Request, username: str = CurrentUser) -> HTMLResponse:
    """The full page."""
    lang = lang_for(request)
    day = entries.today(username)
    all_entries = entries.list_entries(username)
    paths = categories.list_categories(username)
    text, offset = quotes.quote_for(day, lang)
    return templates.TemplateResponse(
        request,
        "today.html",
        {
            "active_nav": "today",
            "welcome": auth.take_welcome(request),  # True once, right after sign-up
            "quote": text,
            "next_n": offset + 1,
            **week_view.build_week(_logged_days(all_entries, paths), day, lang),
            "cards": [_card(path, all_entries, day, lang) for path in paths],
        },
    )


@router.get("/quote", response_class=HTMLResponse)
def next_quote(request: Request, n: int = 0, username: str = CurrentUser) -> HTMLResponse:
    """Only the quote, for quote number `n` after today's (tap = next)."""
    text, offset = quotes.quote_for(entries.today(username), lang_for(request), n)
    context = {"quote": text, "next_n": offset + 1}
    return templates.TemplateResponse(request, "partials/quote.html", context)


@router.get("/log", response_class=HTMLResponse)
def log_form(request: Request, category: str = "", username: str = CurrentUser) -> HTMLResponse:
    """The quick-log window for one of the user's paths."""
    path = _users_path(username, category)
    return _form(request, username, path, {})


@router.post("/log", response_class=HTMLResponse)
async def log_save(request: Request, username: str = CurrentUser) -> Response:
    """Check and save the quick log, then answer with the new card, week and a toast.

    On a mistake, the same window comes back with a message and what was typed
    (HX-Retarget / HX-Reswap put it in the window instead of on the card).
    """
    lang = lang_for(request)
    form = await request.form()
    raw = {name: str(value) for name, value in form.items()}
    path = _users_path(username, raw.pop(CATEGORY_FIELD, ""))
    resource_id = raw.get(RESOURCE_FIELD, "")
    try:
        values = _read_values(path, raw, lang)
        # Checked BEFORE the entry is saved: a bad resource never leaves half a save.
        resources.check_link(username, path.name, resource_id)
        saved = entries.add_entry(username, path.name, values)
        if resource_id:
            resources.set_entry_resource(username, saved.entry_id, resource_id)
    except (ValidationError, EntryError, ResourceError) as error:
        if not is_htmx(request):
            return _back_to_today()  # no window to show the message in without HTMX
        response = _form(request, username, path, raw, error=_entry_message(error, lang))
        response.status_code = FORM_ERROR_STATUS  # nothing saved: the form comes back
        response.headers["HX-Retarget"] = "#log-dialog-body"
        response.headers["HX-Reswap"] = "innerHTML"
        return response

    if not is_htmx(request):
        return _back_to_today()
    day = entries.today(username)
    all_entries = entries.list_entries(username)
    paths = categories.list_categories(username)
    context = {
        "card": _card(path, all_entries, day, lang),
        "message": labels.t("saved", lang),
        "with_toast": True,
        # The toast offers "undo" for a few seconds: it deletes the entry just saved.
        "undo_url": f"/today/entries/{saved.entry_id}/undo",
        "undo_target": f"#{card_id(path.name)}",
        "week_oob": True,  # the week drawing is redrawn too: today may now be "done"
        **week_view.build_week(_logged_days(all_entries, paths), day, lang),
    }
    response = templates.TemplateResponse(request, "partials/today_card.html", context)
    response.headers["HX-Trigger"] = "log-saved"
    return response


@router.post("/entries/{entry_id}/undo", response_class=HTMLResponse)
def undo(request: Request, entry_id: str, username: str = CurrentUser) -> HTMLResponse:
    """The toast's "undo": delete the entry that was just saved, redraw card + week.

    Same safety as delete: only this user's own entry, in an active path, with CSRF.
    Unlike delete (which answers into the entries window), this answers onto the card.
    """
    entry, path = _users_entry(username, entry_id)
    entries.delete_entry(username, entry.entry_id)
    lang = lang_for(request)
    day = entries.today(username)
    all_entries = entries.list_entries(username)
    paths = categories.list_categories(username)
    context = {
        "card": _card(path, all_entries, day, lang),
        "message": labels.t("entries.undone", lang),
        "with_toast": True,
        "week_oob": True,
        **week_view.build_week(_logged_days(all_entries, paths), day, lang),
    }
    return templates.TemplateResponse(request, "partials/today_card.html", context)


# ---------------- daily goal, set from the card ----------------


@router.get("/goal", response_class=HTMLResponse)
def goal_form(request: Request, category: str = "", username: str = CurrentUser) -> HTMLResponse:
    """A small window to set, change or remove a path's daily goal, from its card."""
    return _goal_form(request, _users_path(username, category))


@router.post("/goal", response_class=HTMLResponse)
async def goal_save(request: Request, username: str = CurrentUser) -> Response:
    """Save the goal (empty = remove), then redraw the card with its new goal bar.

    The rules (a number above 0, only for a number main field, only the user's own
    active path) live in categories.set_daily_goal; a mistake comes back into the window.
    """
    lang = lang_for(request)
    form = await request.form()
    path = _users_path(username, str(form.get(CATEGORY_FIELD, "")))
    typed = str(form.get("goal", ""))
    period = str(form.get("period", categories.DAILY))
    field_key = str(form.get("field", ""))
    try:
        path = categories.set_goal(username, path.name, typed, period, field_key)
    except CategoryError as error:
        if not is_htmx(request):
            return _back_to_today()
        message = (
            labels.goal_message(error, lang)
            if isinstance(error, categories.GoalValueError)
            else labels.category_message(str(error), lang)
        )
        response = _goal_form(request, path, typed, message, period, field_key)
        response.status_code = FORM_ERROR_STATUS  # nothing saved: the form comes back
        response.headers["HX-Retarget"] = "#log-dialog-body"
        response.headers["HX-Reswap"] = "innerHTML"
        return response
    if not is_htmx(request):
        return _back_to_today()
    day = entries.today(username)
    key = "goal.saved" if path.goal is not None else "goal.removed"
    context = {
        "card": _card(path, entries.list_entries(username), day, lang),
        "message": labels.t(key, lang),
        "with_toast": True,
    }
    response = templates.TemplateResponse(request, "partials/today_card.html", context)
    response.headers["HX-Trigger"] = "close-dialog"
    return response


def _goal_form(
    request: Request,
    path: Category,
    typed: str | None = None,
    error: str | None = None,
    period: str | None = None,
    field_key: str | None = None,
) -> HTMLResponse:
    """The goal window: the amount, daily or weekly, and (if several) which number field.

    After a mistake, what was typed and chosen comes back as it was.
    """
    lang = lang_for(request)
    # A plain number ("1500", no thousands comma): the box is type="number" now.
    current = goal_view.plain_number(path.goal) if path.goal is not None else ""
    chosen_field = field_key if field_key is not None else goals.goal_field(path).name
    context = {
        "category_name": path.name,
        "card_id": card_id(path.name),
        "title": labels.category_name(path.name, lang),
        "icon_name": labels.CATEGORY_ICONS.get(path.name, labels.DEFAULT_CATEGORY_ICON),
        **goal_view.goal_choices(path, chosen_field, period or path.goal_period, lang),
        "value": current if typed is None else typed,
        "has_goal": path.goal is not None,
        "error": error,
    }
    return templates.TemplateResponse(request, "partials/goal_form.html", context)


# ---------------- today's entries: list, edit, delete ----------------


@router.get("/entries", response_class=HTMLResponse)
def day_entries(request: Request, category: str = "", username: str = CurrentUser) -> HTMLResponse:
    """The list of today's entries for one path, each with "edit" and "delete"."""
    return _entries_list(request, username, _users_path(username, category))


@router.get("/entries/{entry_id}/edit", response_class=HTMLResponse)
def edit_form(request: Request, entry_id: str, username: str = CurrentUser) -> HTMLResponse:
    """The quick-log window, filled with one entry's current values."""
    entry, path = _users_entry(username, entry_id)
    history = entries.list_entries(username, path.name)
    raw = _raw_from_entry(path, entry, history)
    raw[RESOURCE_FIELD] = resources.entry_resource(username, entry.entry_id)
    return _form(request, username, path, raw, entry_id=entry.entry_id)


@router.post("/entries/{entry_id}/edit", response_class=HTMLResponse)
async def edit_save(request: Request, entry_id: str, username: str = CurrentUser) -> Response:
    """Save the edited values. What the form sends IS the entry: an emptied field is removed.

    On success, the window shows the updated list, and the card and week are redrawn.
    """
    entry, path = _users_entry(username, entry_id)
    lang = lang_for(request)
    form = await request.form()
    raw = {name: str(value) for name, value in form.items() if name != CATEGORY_FIELD}
    resource_id = raw.get(RESOURCE_FIELD, "")
    try:
        values = _read_values(path, raw, lang)
        # The resource it already used may be archived by now: it may stay (current=).
        current = resources.entry_resource(username, entry.entry_id)
        resources.check_link(username, path.name, resource_id, current=current)
        entries.update_entry(username, entry.entry_id, values, replace=True)
        # What the form sends IS the entry: an emptied choice removes the link.
        resources.set_entry_resource(username, entry.entry_id, resource_id)
    except (ValidationError, EntryError, ResourceError) as error:
        if not is_htmx(request):
            return _back_to_today()
        message = _entry_message(error, lang)
        response = _form(request, username, path, raw, error=message, entry_id=entry.entry_id)
        response.status_code = FORM_ERROR_STATUS  # nothing changed: the form comes back
        return response
    if not is_htmx(request):
        return _back_to_today()
    return _entries_list(request, username, path, message=labels.t("entries.updated", lang))


def _back_to_today() -> RedirectResponse:
    """The answer to a plain form post (HTMX didn't load): show the Today page again.

    303 makes the browser load it with GET, so a refresh doesn't send the form twice.
    """
    return RedirectResponse("/today", status_code=303)


@router.post("/entries/{entry_id}/delete", response_class=HTMLResponse)
def delete(request: Request, entry_id: str, username: str = CurrentUser) -> HTMLResponse:
    """Delete one entry (the page asks to confirm first), then redraw list, card and week."""
    entry, path = _users_entry(username, entry_id)
    entries.delete_entry(username, entry.entry_id)
    return _entries_list(
        request, username, path, message=labels.t("entries.deleted", lang_for(request))
    )


# ---------------- helpers ----------------


def _users_entry(username: str, entry_id: str) -> tuple[Entry, Category]:
    """One of THIS user's entries, with its path, or a 404.

    Security: entries.get_entry asks the database for this id AND this user together,
    so an id taken from someone else's data is simply "not found": 404, never 403
    (403 would confirm the entry exists). The entry's path must also be one of the
    user's ACTIVE paths (archived ones are read-only here).
    """
    try:
        entry = entries.get_entry(username, entry_id)
    except EntryError:
        raise HTTPException(status_code=404) from None
    return entry, _users_path(username, entry.category)


def _entries_list(
    request: Request, username: str, path: Category, message: str | None = None
) -> HTMLResponse:
    """Today's entries of one path. With `message` (after an edit or delete), the answer
    also carries the redrawn card, week and a toast, swapped "out of band"."""
    lang = lang_for(request)
    day = entries.today(username)
    all_entries = entries.list_entries(username)
    todays = [e for e in all_entries if e.category == path.name and e.date == day]
    context: dict[str, object] = {
        "category_name": path.name,
        "title": labels.category_name(path.name, lang),
        "icon_name": labels.CATEGORY_ICONS.get(path.name, labels.DEFAULT_CATEGORY_ICON),
        "rows": [{"id": e.entry_id, "summary": _entry_summary(path, e, lang)} for e in todays],
        "refresh": message is not None,
    }
    if message is not None:
        paths = categories.list_categories(username)
        context |= {
            "card": _card(path, all_entries, day, lang),
            "card_oob": True,
            "message": message,
            "with_toast": True,
            "week_oob": True,
            **week_view.build_week(_logged_days(all_entries, paths), day, lang),
        }
    return templates.TemplateResponse(request, "partials/day_entries.html", context)


def _entry_summary(path: Category, entry: Entry, lang: str) -> str:
    """One entry in one line: "المدة: 45 دقيقة · المادة: رياضيات", in the path's field order.

    Each name and value is isolated (formatting.isolate): a subject typed in English,
    like "TEST_123 <b>test</b>", stays in one piece instead of flipping its edges.
    """
    parts = [
        f"{isolate(labels.field_title(field, lang))}: "
        f"{isolate(_after_label(entry.values[field.name], field, lang))}"
        for field in path.fields
        if field.name in entry.values
    ]
    return " · ".join(parts)


def _raw_from_entry(path: Category, entry: Entry, history: list[Entry]) -> dict[str, str]:
    """An entry's values the way the form sends them, so the edit window starts filled.

    The main number shows as its preset button when it is one (45), else as "other"
    with the number typed in (37).
    """
    main = quick_log.main_field(path)
    # The same buttons the window will show (from the user's history), so a value
    # that has a button shows as that button, not as "other".
    presets = {_form_value(value) for value in quick_log.personal_presets(main, history)}
    raw: dict[str, str] = {}
    for name, value in entry.values.items():
        text = entries.value_to_text(value)
        if name == main.name and main.type == "number" and text not in presets:
            raw[name] = OTHER
            raw[f"{name}__other"] = text
        else:
            raw[name] = text
    return raw


def _users_path(username: str, name: str) -> Category:
    """One of THIS user's active paths, or a 404. Others' paths can never be reached:
    the lookup only reads this user's own file."""
    try:
        return categories.get_category(username, name)
    except CategoryError:
        raise HTTPException(status_code=404) from None


def _read_values(path: Category, raw: dict[str, str], lang: str) -> dict[str, str]:
    """Turn the form into the typed text of each field, checked first for a clear message.

    The main field's buttons send its value under the field's own name, or "other",
    in which case the typed number comes in "<name>__other". entries.add_entry checks
    everything again: this first check only exists to name the field in the message.
    """
    main = quick_log.main_field(path)
    if raw.get(main.name) == OTHER:
        raw = {**raw, main.name: raw.get(f"{main.name}__other", "")}
    values: dict[str, str] = {}
    for field in path.fields:
        text = raw.get(field.name, "").strip()
        if not text:
            continue
        try:
            parse_value(field.type, text, units.field_unit(field))
        except ValidationError:
            raise ValidationError(_range_message(field, lang)) from None
        values[field.name] = text
    if not values:
        raise ValidationError(labels.t("quicklog.need_value", lang))
    return values


def _range_message(field: Field, lang: str) -> str:
    """What this field accepts, named: "Hours: enter a number from 0 to 24 h".

    Saying the allowed range helps more than "invalid value": the user knows what to type.
    """
    title = labels.field_title(field, lang)
    if field.type == "number":
        maximum = validation.format_limit(units.max_for(units.field_unit(field)))
        unit = labels.unit_label(units.field_unit(field), lang)
        key = (
            "quicklog.number_range"
            if units.allows_zero(units.field_unit(field))
            else "quicklog.number_range_positive"
        )
        return labels.tidy(labels.t(key, lang, field=title, maximum=maximum, unit=unit))
    if field.type == "scale":
        low, high = config.SCALE_MIN, config.SCALE_MAX
        return labels.t("quicklog.scale_range", lang, field=title, low=low, high=high)
    if field.type == "text":
        maximum = config.TEXT_MAX_LENGTH
        return labels.t("quicklog.text_too_long", lang, field=title, maximum=maximum)
    return labels.t("quicklog.bad_value", lang, field=title)


def _entry_message(error: Exception, lang: str) -> str:
    """The message for a refused entry, in `lang`.

    ValidationError messages were already written in `lang` by _read_values. A day's
    total that is too big is worded here, with the field's own name and unit.
    """
    if isinstance(error, entries.DailyTotalError):
        text = labels.t(
            "quicklog.daily_total",
            lang,
            field=labels.field_title(error.field, lang),
            unit=labels.unit_label(units.field_unit(error.field), lang),
            total=validation.format_limit(error.total),
            maximum=validation.format_limit(error.maximum),
            already=validation.format_limit(error.already),
        )
        return labels.tidy(text)
    if isinstance(error, ResourceError):  # the chosen library resource (core's message)
        return labels.resource_message(str(error), lang)
    return str(error)


def _form(
    request: Request,
    username: str,
    path: Category,
    raw: dict[str, str],
    error: str | None = None,
    entry_id: str | None = None,
) -> HTMLResponse:
    """The quick-log window, already decided and labeled (see core/quick_log.py).

    With `entry_id` it edits that entry: it posts to the edit route, answers into the
    window (the updated list), and fills nothing from memory (the entry's own values only).
    """
    lang = lang_for(request)
    main = quick_log.main_field(path)
    editing = entry_id is not None
    history = entries.list_entries(username, path.name)
    remembered = {} if editing else quick_log.last_text_values(history, path)
    chosen = raw.get(main.name, "")
    context = {
        "editing": editing,
        "action": f"/today/entries/{entry_id}/edit" if editing else "/today/log",
        "target": "#log-dialog-body" if editing else f"#{card_id(path.name)}",
        "swap": "innerHTML" if editing else "outerHTML",
        "category_name": path.name,  # sent back in a hidden field
        "card_id": card_id(path.name),
        "title": labels.category_name(path.name, lang),
        "icon_name": labels.CATEGORY_ICONS.get(path.name, labels.DEFAULT_CATEGORY_ICON),
        # An entry has a date, not a time: a night's sleep counts on the day it is logged.
        # The rule "log it on the day you woke up" keeps every night on one day only.
        "hint": labels.t("quicklog.sleep_hint", lang) if path.name == "Sleep" else None,
        "main": _field_context(main, chosen, remembered, lang),
        "presets": [
            {"value": _form_value(value), "label": _after_label(value, main, lang)}
            # The buttons the user logs most often (once there is enough history).
            for value in quick_log.personal_presets(main, history)
        ],
        "allow_other": main.type == "number",
        "other_chosen": chosen == OTHER,
        "other_text": raw.get(f"{main.name}__other", ""),
        "more": [
            _field_context(field, raw.get(field.name, ""), remembered, lang)
            for field in quick_log.other_fields(path)
            if not _replaced_by_goal(field, path)
        ],
        "resources": _resource_choices(username, path, raw.get(RESOURCE_FIELD, "")),
        "chosen_resource": raw.get(RESOURCE_FIELD, ""),
        "error": error,
    }
    return templates.TemplateResponse(request, "partials/quick_log.html", context)


def _resource_choices(username: str, path: Category, current: str) -> list[dict]:
    """The library resources this entry can name: the path's active ones, best first.

    The one an edited entry already uses stays in the list even if it was archived
    since, so editing the entry doesn't silently drop it.
    """
    found = resources.list_resources(username, path.name, include_archived=bool(current))
    return [
        {"id": item.resource_id, "title": item.title}
        for item in found
        if not item.hidden or item.resource_id == current
    ]


def _field_context(field: Field, typed: str, remembered: dict[str, str], lang: str) -> dict:
    """Label, type, choices and current value of one field."""
    return {
        "name": field.name,
        "type": field.type,
        "label": labels.field_title(field, lang),
        "unit": labels.unit_label(units.field_unit(field), lang),
        # "0 – 24" in the empty box: the limit is shown before a mistake, not only after.
        # Only a hint: the server checks the value again (core/units.py).
        "range": _range_hint(field, lang),
        # What to show in the box: what was just typed, else the remembered text.
        "value": typed or remembered.get(field.name, ""),
        "choices": [
            {"value": _form_value(value), "label": format_value(value, field, lang)}
            for value in quick_log.preset_values(field)
            if field.type in ("scale", "yes/no")
        ],
    }


def _range_hint(field: Field, lang: str) -> str:
    """ "0 – 50" or "أكبر من 0 وحتى 24" for a number field; "" for others."""
    if field.type != "number":
        return ""
    maximum = validation.format_limit(units.max_for(units.field_unit(field)))
    key = (
        "quicklog.range_hint"
        if units.allows_zero(units.field_unit(field))
        else "quicklog.range_hint_positive"
    )
    return labels.t(key, lang, maximum=maximum)


def _card(path: Category, all_entries: list[Entry], day: date, lang: str) -> dict:
    """One path's card: name, icon, what was logged today, and the current streak."""
    own = [entry for entry in all_entries if entry.category == path.name]
    today_entries = [entry for entry in own if entry.date == day]
    main = quick_log.main_field(path)
    amounts = [entry.values[main.name] for entry in today_entries if main.name in entry.values]
    if not today_entries:
        summary = labels.t("quicklog.nothing_today", lang)
    elif main.type == "number" and amounts:
        total = sum(float(amount) for amount in amounts)
        if main.unit is not None and count_phrase(total, main.unit, lang) is None:
            # A unit the user typed: name the field ("اليوم، الصفحات: 20"), see count_phrase.
            label = isolate(labels.field_title(main, lang))  # the user's own words
            summary = labels.t(
                "quicklog.today_labeled", lang, label=label, amount=format_number(total)
            )
        else:
            summary = labels.t("quicklog.today", lang, value=format_amount(total, main, lang))
    else:
        times = count_phrase(len(today_entries), "time", lang)
        summary = labels.t("quicklog.times", lang, times=times)
    streak = streaks.current_streak((entry.date for entry in own), day)
    # All the path's entries: a weekly goal adds up the whole week so far.
    progress = goals.goal_progress(path, own, day)
    week = [entry for entry in own if goals.week_start(day) <= entry.date <= day]
    return {
        "id": card_id(path.name),
        "name": path.name,
        "title": labels.category_name(path.name, lang),
        "icon_name": labels.CATEGORY_ICONS.get(path.name, labels.DEFAULT_CATEGORY_ICON),
        "summary": summary,
        "logged_today": bool(today_entries),
        "today_count": len(today_entries),
        "week_text": _week_summary(main, week, lang),
        "streak": streak,
        "streak_text": count_phrase(streak, "day", lang),
        # A daily goal only makes sense for a number main field ("120 minutes a day").
        # Any number field can carry the goal (the user picks which one).
        "can_have_goal": any(field.type == "number" for field in path.fields),
        "goal": _goal_context(progress, goals.goal_field(path), lang),
    }


def card_id(name: str) -> str:
    """A safe HTML id for a path's card. Names can be Arabic or have spaces, so the id
    is a short fingerprint of the name: always valid, and the same for the same name."""
    return "card-" + hashlib.md5(name.encode("utf-8"), usedforsecurity=False).hexdigest()[:10]


def _logged_days(all_entries: list[Entry], paths: list[Category]) -> set[date]:
    """The days with at least one entry in an active path (archived ones don't count)."""
    active = {path.name for path in paths}
    return {entry.date for entry in all_entries if entry.category in active}


def _week_summary(main: Field, week: list[Entry], lang: str) -> str | None:
    """One line about this week (since Sunday): the main number's total, or the days.

    Number main field: "الأسبوع: 4 ساعات" (minutes become hours, see format_total).
    Other main fields: how many days were logged, "الأسبوع: 3 أيام".
    None when nothing was logged this week (the card stays quiet).
    """
    if not week:
        return None
    if main.type != "number":
        days = len({entry.date for entry in week})
        return labels.t("week.stat_days", lang, days=count_phrase(days, "day", lang))
    total = sum(float(e.values[main.name]) for e in week if main.name in e.values)
    if main.unit is None or count_phrase(total, main.unit, lang) is None:
        # No unit, or one the user typed: name the field ("الأسبوع، كتب: 2"), because
        # "الأسبوع: 2" alone didn't say 2 of what.
        label = isolate(labels.field_title(main, lang))  # the user's own words
        return labels.t("week.stat_labeled", lang, label=label, amount=format_number(total))
    return labels.t("week.stat", lang, value=format_total(total, main, lang))


def _goal_context(progress: goals.GoalProgress | None, field: Field, lang: str) -> dict | None:
    """The progress toward the goal, ready to draw, or None without a goal."""
    if progress is None:
        return None
    weekly = progress.period == "week"
    # Both numbers in the same unit, the unit once at the end: "0 من ساعتين" (not
    # "0 من 120 دقيقة" under a week line that says hours), see format_goal_pair.
    done, goal = format_goal_pair(progress.done, progress.goal, field, lang)
    return {
        "done": progress.done,
        "goal": progress.goal,
        "reached": progress.reached,
        "reached_text": labels.t("goal.reached_week" if weekly else "goal.reached", lang),
        "text": labels.t(
            "goal.progress_week" if weekly else "goal.progress", lang, done=done, goal=goal
        ),
    }


def _replaced_by_goal(field: Field, path: Category) -> bool:
    """The old manual "goal met?" question (goal_met) is hidden once the path has a
    daily goal: the goal is computed now, asking it too would only contradict it."""
    return field.name == "goal_met" and field.type == "yes/no" and path.goal is not None


def _after_label(value: FieldValue, field: Field, lang: str) -> str:
    """A value shown right after its field's name: numbers without repeating the name."""
    if isinstance(value, (int, float)) and not isinstance(value, bool) and field.type == "number":
        return format_amount(value, field, lang)
    return format_value(value, field, lang)


def _form_value(value: FieldValue) -> str:
    """How a preset travels in the form: the same text parse_value() reads back."""
    if isinstance(value, bool):  # bool first: True is also an int in Python
        return "yes" if value else "no"
    return str(value)
