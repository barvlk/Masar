"""The design demo page (/design): every component in one place, to check the look.

It is a workbench, not a real page: it has no login and touches no user data.
The "logged" values live in memory and disappear when the server restarts.
It shows the HTMX ideas we use everywhere:
- GET  /design/quote      returns only the quote card, swapped into the page.
- GET  /design/log/{key}  returns the quick-log window's content.
- POST /design/log/{key}  saves, then returns the updated category card + a toast.
⚠️ The real POST (step D6) needs the CSRF token from step B2. This demo has no
session yet, which is one more reason /design must never run in production (IDEAS.md).
"""

from datetime import date
from itertools import pairwise

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

from tracker.core import quick_log
from tracker.core import templates as category_templates
from tracker.core.entries import Entry
from tracker.core.templates import Category, Field
from tracker.core.validation import FieldValue, ValidationError, parse_value
from tracker.ui.web import auth, labels
from tracker.ui.web.formatting import format_number, format_value
from tracker.ui.web.templating import lang_for, templates

router = APIRouter(prefix="/design")

# Sample quotes for the demo only. The real ones come from data/quotes.json (step D6).
# Text only: the user asked not to show a source line under them. One list per language.
SAMPLE_QUOTES: dict[str, tuple[str, ...]] = {
    "ar": (
        "من جدّ وجد، ومن زرع حصد.",
        "العلم في الصغر كالنقش على الحجر.",
        "ما لا يُدرك كله لا يُترك جلّه.",
    ),
    "en": (
        "Small steps every day add up to big results.",
        "You don't have to be great to start, but you have to start to be great.",
        "Progress, not perfection.",
    ),
}

# A sample week for the week path: was something logged that day? Sunday first.
# Thursday (index 4) plays "today", so Friday and Saturday haven't come yet.
WEEKDAY_NAMES = {
    "ar": ("أحد", "إثنين", "ثلاثاء", "أربعاء", "خميس", "جمعة", "سبت"),
    "en": ("Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"),
}
SAMPLE_WEEK_LOGGED = (True, True, False, True, True, False, False)
SAMPLE_TODAY = 4

# Drawing grid: the SVG is 700 wide, one 100-wide column per day.
DAY_WIDTH = 100
CHART_WIDTH = DAY_WIDTH * len(SAMPLE_WEEK_LOGGED)

# The demo's categories (real ones come from the user's config.json in step D6).
DEMO_CATEGORIES: dict[str, Category] = {
    key.lower(): category_templates.get_template(key) for key in ("Study", "Gym", "Sleep")
}
# In-memory "database" for the demo: entries saved since the server started.
# One earlier Study entry is there so "remember the last subject" can be seen.
_demo_entries: list[Entry] = [
    Entry("demo0", date(2026, 12, 13), "Study", {"subject": "رياضيات", "duration": 60.0})
]
_DEMO_TODAY = date(2026, 12, 14)
OTHER = "other"  # the value of the "other number" button


@router.get("", response_class=HTMLResponse)
def design_page(request: Request) -> HTMLResponse:
    """Render the full demo page."""
    return templates.TemplateResponse(
        request,
        "design.html",
        {
            **_quote_context(0, lang_for(request)),
            **_sample_week_context(lang_for(request)),
            "cards": [_card_context(key, lang_for(request)) for key in DEMO_CATEGORIES],
            "active_nav": "today",
            "welcome": auth.take_welcome(request),  # True once, right after sign-up
        },
    )


@router.get("/quote", response_class=HTMLResponse)
def next_quote(request: Request, n: int = 0) -> HTMLResponse:
    """Return only the quote card for quote number `n` (an HTMX partial)."""
    return templates.TemplateResponse(
        request, "partials/quote.html", _quote_context(n, lang_for(request))
    )


@router.get("/toast", response_class=HTMLResponse)
def toast(request: Request) -> HTMLResponse:
    """Return one toast message (an HTMX partial)."""
    message = labels.t("saved", lang_for(request))
    return templates.TemplateResponse(request, "partials/toast.html", {"message": message})


@router.get("/log/{key}", response_class=HTMLResponse)
def quick_log_form(request: Request, key: str) -> HTMLResponse:
    """Return the quick-log window for one category (an HTMX partial)."""
    return templates.TemplateResponse(
        request,
        "partials/quick_log.html",
        _form_context(_demo_category(key), key, lang_for(request)),
    )


@router.post("/log/{key}", response_class=HTMLResponse)
async def quick_log_save(request: Request, key: str) -> HTMLResponse:
    """Check and save the quick log, then return the new card and a toast.

    On a mistake, the same window comes back with a message. The headers
    HX-Retarget / HX-Reswap tell HTMX to put it in the window, not on the card.
    On success, HX-Trigger fires a "log-saved" event, and app.js closes the window.
    """
    category = _demo_category(key)
    form = await request.form()
    raw = {name: str(value) for name, value in form.items()}
    try:
        values = _read_values(category, raw, lang_for(request))
    except ValidationError as error:
        context = {**_form_context(category, key, lang_for(request), raw), "error": str(error)}
        response = templates.TemplateResponse(request, "partials/quick_log.html", context)
        response.headers["HX-Retarget"] = "#log-dialog-body"
        response.headers["HX-Reswap"] = "innerHTML"
        return response

    entry_id = f"demo{len(_demo_entries)}"
    _demo_entries.append(Entry(entry_id, _DEMO_TODAY, category.name, values))
    lang = lang_for(request)
    card = _card_context(key, lang)
    context = {"card": card, "message": labels.t("saved", lang), "with_toast": True}
    response = templates.TemplateResponse(request, "partials/category_card.html", context)
    response.headers["HX-Trigger"] = "log-saved"
    return response


# ---------------- helpers ----------------


def _demo_category(key: str) -> Category:
    """Return the demo category for a URL key, or a 404 for anything else."""
    category = DEMO_CATEGORIES.get(key)
    if category is None:
        raise HTTPException(status_code=404)
    return category


def _read_values(category: Category, raw: dict[str, str], lang: str) -> dict[str, FieldValue]:
    """Turn the submitted form into checked values. Raises ValidationError.

    The main field's buttons send its value under the field's own name, or
    "other", in which case the typed number comes in "<name>__other".
    Empty answers are skipped, but at least one field must be filled.
    """
    main = quick_log.main_field(category)
    if raw.get(main.name) == OTHER:
        raw = {**raw, main.name: raw.get(f"{main.name}__other", "")}
    values: dict[str, FieldValue] = {}
    for field in category.fields:
        text = raw.get(field.name, "").strip()
        if not text:
            continue
        try:
            values[field.name] = parse_value(field.type, text)
        except ValidationError:
            message = labels.t("quicklog.bad_value", lang, field=labels.field_title(field, lang))
            raise ValidationError(message) from None
    if not values:
        raise ValidationError(labels.t("quicklog.need_value", lang))
    return values


def _form_context(
    category: Category, key: str, lang: str, raw: dict[str, str] | None = None
) -> dict:
    """Everything the quick-log template needs, already decided and labeled.

    `raw` is the user's last submission, so a window sent back with an error
    keeps what they typed instead of starting over.
    """
    raw = raw or {}
    main = quick_log.main_field(category)
    remembered = quick_log.last_text_values(_demo_entries, category)
    chosen = raw.get(main.name, "")
    return {
        "key": key,
        "title": labels.category_name(category.name, lang),
        "icon_name": labels.CATEGORY_ICONS.get(category.name, labels.DEFAULT_CATEGORY_ICON),
        "main": _field_context(main, chosen, remembered, lang),
        "presets": [
            {"value": _form_value(value), "label": format_value(value, main, lang)}
            for value in quick_log.preset_values(main)
        ],
        "allow_other": main.type == "number",
        "other_chosen": chosen == OTHER,
        "other_text": raw.get(f"{main.name}__other", ""),
        "more": [
            _field_context(field, raw.get(field.name, ""), remembered, lang)
            for field in quick_log.other_fields(category)
        ],
        "error": None,
    }


def _field_context(field: Field, typed: str, remembered: dict[str, str], lang: str) -> dict:
    """Label, type, choices and current value of one field."""
    return {
        "name": field.name,
        "type": field.type,
        "label": labels.field_title(field, lang),
        "unit": labels.unit_label(field.unit, lang),
        # What to show in the box: what was just typed, else the remembered text.
        "value": typed or remembered.get(field.name, ""),
        "choices": [
            {"value": _form_value(value), "label": format_value(value, field, lang)}
            for value in quick_log.preset_values(field)
            if field.type in ("scale", "yes/no")
        ],
    }


def _card_context(key: str, lang: str) -> dict:
    """The category card: name, icon, and a one-line summary of today."""
    category = DEMO_CATEGORIES[key]
    main = quick_log.main_field(category)
    today = [
        entry
        for entry in _demo_entries
        if entry.category == category.name and entry.date == _DEMO_TODAY
    ]
    amounts = [entry.values[main.name] for entry in today if main.name in entry.values]
    if not today:
        summary = labels.t("quicklog.nothing_today", lang)
    elif main.type == "number" and amounts:
        total = sum(float(amount) for amount in amounts)
        summary = labels.t("quicklog.today", lang, value=format_value(total, main, lang))
    else:
        summary = labels.t("quicklog.times", lang, count=format_number(len(today)))
    return {
        "key": key,
        "title": labels.category_name(category.name, lang),
        "icon_name": labels.CATEGORY_ICONS.get(category.name, labels.DEFAULT_CATEGORY_ICON),
        "summary": summary,
        "logged_today": bool(today),
    }


def _form_value(value: FieldValue) -> str:
    """How a preset travels in the form: the same text parse_value() reads back."""
    if isinstance(value, bool):  # bool first: True is also an int in Python
        return "yes" if value else "no"
    return str(value)


def _sample_week_context(lang: str) -> dict[str, object]:
    """Turn the sample week into ready-to-draw numbers, so the template only places things.

    The week starts where the reader starts. In Arabic (right-to-left) Sunday is drawn
    on the RIGHT: day i is centered at x = width - (i + 0.5) * column width. In English
    it is on the LEFT: x = (i + 0.5) * column width. The HTML labels under the drawing
    use a 7-column grid, which follows the page direction by itself, so each label
    always sits under its own day.
    """
    days = []
    names = WEEKDAY_NAMES[lang]
    for index, (name, logged) in enumerate(zip(names, SAMPLE_WEEK_LOGGED, strict=True)):
        if index > SAMPLE_TODAY:
            state = "future"
        elif logged:
            state = "done"
        else:
            state = "missed"
        days.append(
            {
                "name": name,
                "state": state,
                "is_today": index == SAMPLE_TODAY,
                "x": _day_x(index, lang),
            }
        )
    # A line segment joins day i to day i+1. It is "done" only when both days were logged.
    segments = [
        {"x1": left["x"], "x2": right["x"], "done": left["state"] == right["state"] == "done"}
        for left, right in pairwise(days)  # (Sun, Mon), (Mon, Tue), ...
    ]
    return {
        "week_days": days,
        "week_segments": segments,
        "week_logged_days": sum(day["state"] == "done" for day in days),
        "chart_width": CHART_WIDTH,
    }


def _day_x(index: int, lang: str) -> float:
    """Where day `index` is centered in the drawing (see _sample_week_context)."""
    from_start = (index + 0.5) * DAY_WIDTH
    return CHART_WIDTH - from_start if labels.DIRECTIONS[lang] == "rtl" else from_start


def _quote_context(n: int, lang: str) -> dict[str, object]:
    """Pick quote `n`, wrapping around, so any number (even a negative one) is valid."""
    quotes = SAMPLE_QUOTES[lang]
    index = n % len(quotes)  # % keeps the index inside the list
    return {"quote": quotes[index], "next_n": index + 1}
