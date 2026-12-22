"""Tests for the settings page: appearance options, saving, and applying them to every page."""

import re

import pytest
from fastapi.testclient import TestClient
from support.users import PASSWORD, email_of, new_account
from support.web_client import log_in, make_client, plain, use_appearance

from tracker.auth import accounts
from tracker.core import profile, user_settings
from tracker.services.mailer import MemoryMailer
from tracker.ui.web import accents, appearance, csrf, labels
from tracker.ui.web.app import MAX_REQUEST_BYTES
from tracker.ui.web.appearance import Appearance

CHOICES = {"theme": "light", "font_scale": "1.125", "language": "ar"}


def test_settings_page_has_every_look_option(client: TestClient) -> None:
    html = client.get("/settings").text
    for name in ("theme", "font_scale", "language"):
        assert f'name="{name}"' in html


def test_overlay_and_blur_are_gone(client: TestClient) -> None:
    """Removed at the user's request: they didn't help."""
    html = client.get("/settings").text
    assert 'name="overlay"' not in html
    assert 'name="blur"' not in html


def test_font_sizes_are_small_medium_large(client: TestClient) -> None:
    html = client.get("/settings").text
    for label in ("صغير", "وسط", "كبير"):
        assert f">{label}</label>" in html


def test_account_section_shows_the_login_name_and_profile(client: TestClient) -> None:
    """The login name is shown here, and only here."""
    profile.save_profile("ali", profile.Profile("علي", 2004, "male"))
    html = plain(client.get("/settings").text)
    assert '<dd dir="ltr">ali</dd>' in html
    assert "<dd>علي</dd>" in html
    assert "<dd>ذكر</dd>" in html


def test_settings_is_the_current_nav_item(client: TestClient) -> None:
    html = client.get("/settings").text
    assert 'href="/settings" aria-current="page"' in html


def test_saved_choices_come_back_selected(client: TestClient) -> None:
    html = use_appearance(client, Appearance(theme="dark", font_scale=1.125)).get("/settings").text
    # \s+ = any spaces or new lines between the attributes.
    assert re.search(r'value="dark"\s+checked', html)
    assert re.search(r'value="1.125"\s+checked', html)
    assert not re.search(r'value="light"\s+checked', html)


def test_save_bar_is_there_but_hidden_until_a_change(client: TestClient) -> None:
    """The bar starts without "is-visible"; app.js adds it only when something changes."""
    html = client.get("/settings").text
    assert 'class="save-bar" data-save-bar' in html
    assert "is-visible" not in html


def test_appearance_options_left_the_design_page(client: TestClient) -> None:
    assert 'name="font_scale"' not in client.get("/design").text


# ---------------- saving ----------------


def test_save_sets_the_cookie_and_answers_with_a_toast(client: TestClient) -> None:
    response = client.post("/settings/appearance", data=CHOICES)
    assert response.status_code == 200
    assert response.headers["HX-Trigger"] == "settings-saved"
    assert 'class="toast"' in response.text
    saved = appearance.from_cookie(response.cookies[appearance.COOKIE_NAME])
    assert saved == Appearance("light", 1.125, "ar")


def test_cookie_is_http_only_and_same_site_lax(client: TestClient) -> None:
    header = client.post("/settings/appearance", data=CHOICES).headers["set-cookie"]
    assert "HttpOnly" in header
    assert "SameSite=lax" in header


def test_tampered_form_can_only_save_allowed_values(client: TestClient) -> None:
    data = {"theme": "<b>", "font_scale": "9", "language": "x"}
    response = client.post("/settings/appearance", data=data)
    assert appearance.from_cookie(response.cookies[appearance.COOKIE_NAME]) == appearance.DEFAULT


def test_changing_language_reloads_the_page(client: TestClient) -> None:
    """Every word is drawn by the server, so a new language needs a fresh page."""
    response = client.post("/settings/appearance", data={**CHOICES, "language": "en"})
    assert response.headers["HX-Refresh"] == "true"


def test_other_changes_do_not_reload(client: TestClient) -> None:
    assert "HX-Refresh" not in client.post("/settings/appearance", data=CHOICES).headers


def test_saved_look_is_kept_in_the_account(client: TestClient) -> None:
    client.post("/settings/appearance", data=CHOICES)
    assert user_settings.get_appearance("ali") == {
        "theme": "light",
        "font_scale": "1.125",
        "language": "ar",
    }


def test_saved_look_follows_the_user_to_another_device(client: TestClient) -> None:
    """A second browser, with no appearance cookie at all, gets ali's look after login."""
    client.post("/settings/appearance", data={**CHOICES, "theme": "dark"})
    phone = make_client()
    log_in(phone, "ali")
    assert 'data-theme="dark"' in phone.get("/today").text


def test_the_account_wins_over_an_old_cookie(client: TestClient) -> None:
    """The cookie is only for before login: once logged in, the account decides."""
    user_settings.save_appearance("ali", "dark", 1.0, "ar")
    html = use_appearance(client, Appearance(theme="light")).get("/today").text
    assert 'data-theme="dark"' in html


def test_the_sun_moon_button_saves_to_the_account_too(client: TestClient) -> None:
    client.post("/appearance/theme", data={"theme": "dark"})
    assert user_settings.get_appearance("ali")["theme"] == "dark"


def test_logged_out_visitors_use_only_the_cookie(anon: TestClient) -> None:
    """No account, nothing saved anywhere but the cookie (and no error)."""
    response = anon.post("/appearance/theme", data={"theme": "dark"})
    assert response.status_code == 204
    assert appearance.from_cookie(response.cookies[appearance.COOKIE_NAME]).theme == "dark"


# ---------------- applied on every page ----------------


@pytest.mark.parametrize("page", ["/design", "/settings"])
def test_saved_look_is_applied_before_the_first_paint(page: str, client: TestClient) -> None:
    html = use_appearance(client, Appearance("light", 1.125, "ar")).get(page).text
    assert 'data-theme="light"' in html
    assert "--font-scale: 1.125;" in html


def test_system_theme_leaves_the_choice_to_the_device(client: TestClient) -> None:
    """No data-theme from the server: theme-init.js reads the device setting."""
    assert "data-theme=" not in client.get("/design").text


def test_tampered_cookie_never_reaches_the_css(client: TestClient) -> None:
    """Values written into <style> are checked numbers, so CSS or HTML can't sneak in."""
    evil = "font_scale:1;}body{display:none|blur:1px;color:red|theme:</style><script>"
    client.cookies.set(appearance.COOKIE_NAME, evil)
    html = client.get("/design").text
    assert "display:none" not in html
    assert "<script>" not in html.split("</style>")[0]
    assert "--font-scale: 1.0;" in html


# ---------------- sun / moon (before login) ----------------


def test_theme_can_be_saved_before_login(anon: TestClient) -> None:
    response = anon.post("/appearance/theme", data={"theme": "light"})
    assert response.status_code == 204
    assert appearance.from_cookie(response.cookies[appearance.COOKIE_NAME]).theme == "light"


def test_theme_button_keeps_the_other_choices(client: TestClient) -> None:
    use_appearance(client, Appearance("dark", 1.125, "en"))
    response = client.post("/appearance/theme", data={"theme": "light"})
    saved = appearance.from_cookie(response.cookies[appearance.COOKIE_NAME])
    assert saved == Appearance("light", 1.125, "en")


def test_theme_button_needs_the_csrf_token(anon: TestClient) -> None:
    del anon.headers["X-CSRF-Token"]
    assert anon.post("/appearance/theme", data={"theme": "light"}).status_code == 403


def test_login_page_has_the_sun_and_moon(anon: TestClient) -> None:
    html = anon.get("/login").text
    assert 'data-set-theme="light"' in html
    assert 'data-set-theme="dark"' in html


# ---------------- language ----------------


def test_settings_offer_both_languages(client: TestClient) -> None:
    html = client.get("/settings").text
    assert '<label for="language-ar" lang="ar">العربية</label>' in html
    assert '<label for="language-en" lang="en">English</label>' in html


def test_settings_page_in_english(client: TestClient) -> None:
    html = use_appearance(client, Appearance(language="en")).get("/settings").text
    for text in ("Settings", "Appearance", "Text size", "Language", "Log out"):
        assert text in html


def test_language_switch_before_login(anon: TestClient) -> None:
    response = anon.post("/appearance/language", data={"language": "en"})
    assert response.status_code == 204
    assert response.headers["HX-Refresh"] == "true"
    assert appearance.from_cookie(response.cookies[appearance.COOKIE_NAME]).language == "en"


def test_login_page_offers_the_other_language(anon: TestClient) -> None:
    assert ">English</button>" in anon.get("/login").text
    use_appearance(anon, Appearance(language="en"))
    html = anon.get("/login").text
    assert ">العربية</button>" in html
    assert "Welcome back" in html


def test_english_error_messages(anon: TestClient) -> None:
    use_appearance(anon, Appearance(language="en"))
    response = anon.post("/login", data={"username": "ghost", "password": "Wrong1234"})
    assert "Wrong username or password." in response.text


# ---------------- bug 4: the save bar never covers a setting ----------------


def test_save_bar_keeps_its_place_so_the_page_never_jumps() -> None:
    """It used to float over the language choice (sticky), then to vanish with
    display: none, which made the page jump each time it came or went. Now it is hidden
    with visibility, so its space stays the same."""
    from tracker.ui.web.templating import STATIC_DIR

    css = (STATIC_DIR / "css" / "components.css").read_text(encoding="utf-8")
    block = css[css.index(".save-bar {") : css.index("}", css.index(".save-bar {"))]
    assert "visibility: hidden" in block
    assert "display: none" not in block
    assert "sticky" not in block and "fixed" not in block
    shown = css[css.index(".save-bar.is-visible {") :]
    assert "display" not in shown[: shown.index("}")]  # only visibility/opacity change


def test_leaving_with_changes_has_its_own_window(client: TestClient) -> None:
    """Our window with three clear choices, instead of a click that seemed to do nothing."""
    html = client.get("/settings").text
    assert 'id="unsaved-dialog"' in html
    for marker in ("data-unsaved-save", "data-unsaved-discard", "data-close-dialog"):
        assert marker in html[html.index('id="unsaved-dialog"') :]
    assert "احفظ وكمّل" in html and "تجاهل وكمّل" in html


def test_the_title_is_only_the_page_name(client: TestClient) -> None:
    """Bug 1.1: the window was inside {% block title %}, so the tab's title was its HTML
    and the window didn't exist in the page (menu links then stopped silently)."""
    html = client.get("/settings").text
    title = html[html.index("<title>") + len("<title>") : html.index("</title>")]
    assert title == "الإعدادات · مسار"


def test_the_unsaved_window_is_in_the_page_body(client: TestClient) -> None:
    html = client.get("/settings").text
    body = html[html.index("<body") :]
    assert 'id="unsaved-dialog"' in body
    assert html.count('id="unsaved-dialog"') == 1


def test_toasts_stay_over_the_content_and_wait_under_the_pointer() -> None:
    from tracker.ui.web.templating import STATIC_DIR

    css = (STATIC_DIR / "css" / "components.css").read_text(encoding="utf-8")
    toasts = css[css.index(".toasts {") : css.index("}", css.index(".toasts {"))]
    assert "inset-inline-start: var(--sidebar-width)" in toasts
    action = css[css.index(".toast--action {") : css.index("}", css.index(".toast--action {"))]
    assert "8s forwards" in action
    assert ".toast--action:hover" in css and "animation-play-state: paused" in css


def test_save_bar_comes_right_after_the_options(client: TestClient) -> None:
    html = client.get("/settings").text
    # Right under the appearance options, and before the account card.
    account = html.index('<h2 class="section-title">الحساب</h2>')
    assert html.index('name="language"') < html.index("data-save-bar") < account


# ---------------- improvement 5: spacing and the account lines ----------------


def test_account_details_are_styled_on_one_line() -> None:
    """The <dl> had no style: the value sat 40px away from its label."""
    from tracker.ui.web.templating import STATIC_DIR

    css = (STATIC_DIR / "css" / "components.css").read_text(encoding="utf-8")
    assert ".details > div {" in css
    assert "justify-content: space-between" in css[css.index(".details > div {") :]


def test_one_gap_between_the_big_blocks() -> None:
    """The space between cards comes from ONE variable, everywhere."""
    from tracker.ui.web.templating import STATIC_DIR

    theme = (STATIC_DIR / "css" / "theme.css").read_text(encoding="utf-8")
    css = (STATIC_DIR / "css" / "components.css").read_text(encoding="utf-8")
    assert "--section-gap:" in theme
    for selector in (".content {", ".categories {", ".settings {"):
        block = css[css.index(f"\n{selector}") : css.index("}", css.index(f"\n{selector}"))]
        assert "gap: var(--section-gap)" in block, selector


# ---------------- accent color: amber or one of 8 ----------------


def test_settings_show_the_9_swatches_with_amber_chosen(client: TestClient) -> None:
    html = client.get("/settings").text
    assert html.count('name="accent"') == len(accents.NAMES) == 9
    assert re.search(r'value="amber"\s+checked', html)
    for name in accents.NAMES:
        assert f'id="accent-{name}"' in html


def test_picking_a_color_saves_it_and_paints_every_page(client: TestClient) -> None:
    client.post("/settings/appearance", data={**CHOICES, "accent": "blue"})
    assert user_settings.get_accent("ali") == "blue"
    blue = accents.accents_for_choice("blue")
    assert blue is not None
    for page in ("/today", "/settings", "/categories"):
        html = client.get(page).text
        assert f"--accent: {blue.dark.accent}" in html
        assert f"--accent: {blue.light.accent}" in html
    assert re.search(r'value="blue"\s+checked', client.get("/settings").text)


def test_amber_replaces_nothing(client: TestClient) -> None:
    """The theme's own colors: no override in <style> at all."""
    client.post("/settings/appearance", data={**CHOICES, "accent": "amber"})
    assert "--accent:" not in client.get("/today").text


@pytest.mark.parametrize("tampered", ["gold", "#FF0000", "red; } body { display: none", ""])
def test_a_tampered_color_name_is_ignored(client: TestClient, tampered: str) -> None:
    client.post("/settings/appearance", data={**CHOICES, "accent": "green"})
    response = client.post("/settings/appearance", data={**CHOICES, "accent": tampered})
    assert response.status_code == 200  # the rest of the look is still saved
    assert user_settings.get_accent("ali") == "green"


def test_one_user_s_color_is_not_another_s(client: TestClient) -> None:
    client.post("/settings/appearance", data={**CHOICES, "accent": "pink"})
    new_account("sara", "HerSecret123")
    sara = make_client()
    log_in(sara, "sara", "HerSecret123")
    assert user_settings.get_accent("sara") == "amber"
    assert "--accent:" not in sara.get("/today").text


def test_saving_a_color_needs_the_csrf_token(client: TestClient) -> None:
    del client.headers[csrf.HEADER]
    response = client.post("/settings/appearance", data={**CHOICES, "accent": "blue"})
    assert response.status_code == 403
    assert user_settings.get_accent("ali") == "amber"


# ---------------- huge requests are refused before reading them ----------------


def test_a_body_over_the_limit_is_refused(client: TestClient) -> None:
    big = "x" * (MAX_REQUEST_BYTES + 1)
    response = client.post("/settings/appearance", data={**CHOICES, "padding": big})
    assert response.status_code == 413


def test_a_body_without_a_size_is_refused(client: TestClient) -> None:
    def pieces():  # a generator: httpx sends it in chunks, with no Content-Length
        yield b"theme=dark"

    response = client.post("/settings/appearance", content=pieces())
    assert response.status_code == 411


# ---------------- the look form works without HTMX (item 3) ----------------


def test_settings_form_posts_with_the_token_even_without_htmx(client: TestClient) -> None:
    html = client.get("/settings").text
    start = html.index('<form class="settings"')
    form = html[start : html.index(">", start)]
    assert 'method="post"' in form and 'action="/settings/appearance"' in form
    assert 'name="csrf_token"' in html[start : start + 600]


def test_a_plain_post_saves_and_comes_back_to_settings(client: TestClient) -> None:
    del client.headers["HX-Request"]
    response = client.post(
        "/settings/appearance",
        data={"theme": "light", "font_scale": "1", "language": "ar", "accent": "blue"},
        follow_redirects=False,
    )
    assert response.status_code == 303 and response.headers["location"] == "/settings"
    assert appearance.COOKIE_NAME in response.cookies
    assert user_settings.get_accent("ali") == "blue"


# ---------------- accessible names (item 10) ----------------


def test_each_color_has_an_arabic_name_for_screen_readers(client: TestClient) -> None:
    html = client.get("/settings").text
    assert re.search(r'value="blue"\s+aria-label="أزرق"', html)


# ---------------- change password (item 11) ----------------

NEW_PASSWORD = "Changed456"


def change(client: TestClient, old: str, new: str, again: str | None = None):
    data = {
        "old_password": old,
        "new_password": new,
        "new_password_confirm": new if again is None else again,
    }
    return client.post("/settings/password", data=data, follow_redirects=False)


def test_settings_offer_to_change_the_password(client: TestClient) -> None:
    html = client.get("/settings").text
    assert 'action="/settings/password"' in html
    assert 'name="old_password"' in html and 'autocomplete="current-password"' in html


def test_changing_the_password_logs_out_and_warns_the_owner(
    client: TestClient, outbox: MemoryMailer
) -> None:
    response = change(client, PASSWORD, NEW_PASSWORD)
    # HTMX: the whole window goes to the login page, and the browser forgets this site's
    # stored pages (Clear-Site-Data), like a logout.
    assert response.status_code == 200 and response.headers["HX-Redirect"] == "/login"
    assert response.headers["Clear-Site-Data"] == '"cache", "storage"'
    assert accounts.login("ali", NEW_PASSWORD) == "ali"
    assert outbox.sent[-1]["To"] == email_of("ali")
    # This browser's session is gone too: an inside page sends it to the login page.
    del client.headers["HX-Request"]
    assert client.get("/today", follow_redirects=False).headers["location"] == "/login"


def error_under(html: str, box_id: str) -> str:
    """The message in the error span with this id (the one under its box)."""
    match = re.search(rf'id="{box_id}" role="alert">([^<]*)<', html)
    assert match, f"no message under {box_id}"
    return match.group(1)


def test_a_wrong_current_password_changes_nothing(client: TestClient) -> None:
    response = change(client, "Wrong12345", NEW_PASSWORD)
    assert response.status_code == 422
    assert error_under(response.text, "error-old-password") == "كلمة المرور الحالية غلط."
    assert accounts.login("ali", PASSWORD) == "ali"


def test_a_mistake_redraws_only_the_form(client: TestClient) -> None:
    """Bug 1.2: the whole page used to reload at /settings/password, with the message at
    the top, out of sight. Now HTMX swaps only the form, and the address stays /settings."""
    html = change(client, "Wrong12345", NEW_PASSWORD).text
    assert html.lstrip().startswith('<form class="password-change__form" id="password-form"')
    assert "<html" not in html and "<nav" not in html
    assert 'hx-target="this" hx-swap="outerHTML"' in html


def test_passwords_never_come_back_into_the_page(client: TestClient) -> None:
    html = change(client, "Wrong12345", NEW_PASSWORD).text
    assert "Wrong12345" not in html and NEW_PASSWORD not in html


def test_the_two_new_passwords_must_match(client: TestClient) -> None:
    response = change(client, PASSWORD, NEW_PASSWORD, again="Other4567")
    assert response.status_code == 422
    message = error_under(response.text, "error-password-confirm")
    assert message == labels.t("signup.passwords_differ", "ar")


def test_a_weak_new_password_is_refused(client: TestClient) -> None:
    response = change(client, PASSWORD, "short")
    assert response.status_code == 422
    assert "8" in error_under(response.text, "error-new-password")  # "at least 8 characters"
    assert accounts.login("ali", PASSWORD) == "ali"


def test_every_new_password_problem_shows_at_once(client: TestClient) -> None:
    response = change(client, PASSWORD, "short", again="other")
    assert error_under(response.text, "error-new-password")
    assert error_under(response.text, "error-password-confirm")


def test_an_empty_current_password_is_asked_for_and_not_counted(client: TestClient) -> None:
    """No bcrypt and no failed try for an empty box: six of them don't lock the account."""
    for _ in range(6):
        response = change(client, "", NEW_PASSWORD)
        assert error_under(response.text, "error-old-password") == "اكتب كلمة المرور الحالية."
    assert accounts.login("ali", PASSWORD) == "ali"


def test_a_typo_in_the_new_password_doesnt_count_toward_the_lockout(client: TestClient) -> None:
    for _ in range(6):
        change(client, "Wrong12345", NEW_PASSWORD, again="Typo45678")
    assert accounts.login("ali", PASSWORD) == "ali"


def test_without_htmx_the_page_comes_back_with_the_form_open(client: TestClient) -> None:
    del client.headers["HX-Request"]
    response = change(client, "Wrong12345", NEW_PASSWORD)
    assert response.status_code == 422
    assert '<details class="password-change" open>' in response.text
    assert error_under(response.text, "error-old-password") == "كلمة المرور الحالية غلط."


def test_guessing_the_current_password_locks_the_account(client: TestClient) -> None:
    """Without the lockout, someone at an unlocked computer could guess forever."""
    for _ in range(5):
        change(client, "Wrong12345", NEW_PASSWORD)
    response = change(client, PASSWORD, NEW_PASSWORD)
    assert response.status_code == 422
    assert "15" in error_under(response.text, "error-old-password")  # "try in 15 minutes"
    with pytest.raises(accounts.LoginError):
        accounts.login("ali", NEW_PASSWORD)


def test_changing_the_password_needs_the_csrf_token(client: TestClient) -> None:
    del client.headers[csrf.HEADER]
    assert change(client, PASSWORD, NEW_PASSWORD).status_code == 403
    assert accounts.login("ali", PASSWORD) == "ali"


def test_the_colors_never_leave_one_alone_on_a_line(client: TestClient) -> None:
    """Task 3.4: with big text, pink wrapped onto a line by itself. Now a grid of
    9, or 5 + 4, or 3 + 3 + 3, chosen by the width of the box the colors are in."""
    from tracker.ui.web.templating import STATIC_DIR

    css = (STATIC_DIR / "css" / "components.css").read_text(encoding="utf-8")
    assert ".accent-field {\n  container-type: inline-size;" in css
    for columns in (9, 5, 3):
        assert f"grid-template-columns: repeat({columns}, 2.25rem);" in css
    assert 'class="field accent-field"' in client.get("/settings").text
