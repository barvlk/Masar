"""Tests for the web accounts: sign up, log in, log out, private pages, CSRF, cookies, limits."""

import base64
import json
import re

import pytest
from fastapi.testclient import TestClient
from httpx import Response
from support.cli_session import PASSWORD
from support.users import email_of, mark_verified
from support.web_client import (
    TEST_SECRET,
    csrf_from,
    log_in,
    make_client,
    plain,
    use_appearance,
)

from tracker import config
from tracker.auth import accounts, rules
from tracker.core import profile
from tracker.services.mailer import MemoryMailer
from tracker.storage import database as db
from tracker.ui.web import csrf, labels
from tracker.ui.web.app import SESSION_COOKIE, create_app
from tracker.ui.web.appearance import Appearance
from tracker.ui.web.routes import auth as auth_routes

NEW_PASSWORD = "BrandNew456"


def signup(
    client: TestClient,
    username: str = "sara",
    password: str = NEW_PASSWORD,
    follow_redirects: bool = True,
    **extra: str,
):
    """Post the sign-up form. Profile values are filled in unless `extra` replaces them."""
    data = {
        "display_name": "سارة",
        "age": "22",
        "gender": "female",
        "username": username,
        "email": email_of(username),
        "password": password,
        "password_confirm": password,
        **extra,
    }
    return client.post("/signup", data=data, follow_redirects=follow_redirects)


# ---------------- private pages ----------------


@pytest.mark.parametrize("path", ["/today", "/settings", "/categories"])
def test_private_pages_send_visitors_to_login(path: str) -> None:
    response = make_client().get(path, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].split("?")[0] == "/login"


def test_htmx_request_without_session_moves_the_whole_window() -> None:
    """HTMX would put the login page inside a card; HX-Redirect reloads the page instead."""
    response = make_client().get("/today/log?category=Study", headers={"HX-Request": "true"})
    assert response.headers["HX-Redirect"] == "/login"


def test_front_door_depends_on_the_session(client: TestClient) -> None:
    assert make_client().get("/", follow_redirects=False).headers["location"] == "/login"
    assert client.get("/", follow_redirects=False).headers["location"] == "/today"


# ---------------- sign up ----------------


def test_signup_logs_in_and_lands_on_the_email_gate(anon: TestClient) -> None:
    response = signup(anon, follow_redirects=False)
    assert response.headers["location"] == "/verify-email"
    page = anon.get("/verify-email")
    assert page.status_code == 200
    assert "sara@example.com" in page.text


def test_signup_emails_the_confirmation_link(anon: TestClient, outbox: MemoryMailer) -> None:
    signup(anon)
    [message] = outbox.sent
    assert message["To"] == "sara@example.com"
    assert "https://masar.test/verify?token=" in message.get_content()


def test_signup_asks_for_the_email(anon: TestClient) -> None:
    html = anon.get("/signup").text
    assert 'type="email" name="email"' in html
    assert 'autocomplete="email"' in html


@pytest.mark.parametrize("email", ["", "not-an-email", "a@b"])
def test_signup_needs_a_valid_email(anon: TestClient, email: str) -> None:
    response = signup(anon, email=email)
    assert response.status_code == 422
    assert labels.account_message(rules.EMAIL_ERROR, "ar") in response.text
    assert "sara" not in str(accounts_list())


def test_taken_email_is_refused_clearly(anon: TestClient, ali: str) -> None:
    """The user chose a clear message here (unlike login, which stays generic)."""
    response = signup(anon, email=" ALI@example.com ")
    assert response.status_code == 422
    assert labels.account_message(accounts.EMAIL_TAKEN_MESSAGE, "ar") in response.text


def test_typed_email_is_kept_after_a_mistake(anon: TestClient) -> None:
    response = signup(anon, password_confirm="Other1234")
    assert 'value="sara@example.com"' in response.text


def test_sending_the_signup_form_again_is_refused_clearly(anon: TestClient) -> None:
    """Refresh or back + send again after sign-up: the form carries the token from before
    the login, so it's refused, with a clear page. No second account, still logged in."""
    old_token = anon.headers[csrf.HEADER]
    signup(anon)
    anon.headers[csrf.HEADER] = old_token  # what the old page would send
    again = signup(anon, follow_redirects=False)
    assert again.status_code == 403
    assert "هذي الصفحة قديمة" in again.text
    assert anon.get("/verify-email").status_code == 200  # still logged in


def test_htmx_with_an_old_token_reloads_the_page(client: TestClient) -> None:
    client.headers[csrf.HEADER] = "old-token"
    response = client.post("/settings/appearance", data={}, headers={"HX-Request": "true"})
    assert response.status_code == 403
    assert response.headers["HX-Refresh"] == "true"


@pytest.mark.parametrize("page", ["/signup", "/login"])
def test_slow_forms_can_only_be_sent_once(anon: TestClient, page: str) -> None:
    """The button is locked on the first click (app.js reads data-submit-once)."""
    html = anon.get(page).text
    assert "data-submit-once" in html
    assert "data-busy-label=" in html


def test_weak_password_lists_every_problem_in_arabic(anon: TestClient) -> None:
    response = signup(anon, password="short")
    assert response.status_code == 422
    assert "كلمة المرور لازم تكون من 8" in response.text
    assert "كلمة المرور لازم فيها رقم" in response.text


def test_passwords_must_match(anon: TestClient) -> None:
    response = signup(anon, password_confirm="Different123")
    assert labels.t("signup.passwords_differ", "ar") in response.text


def test_taken_username_is_refused(anon: TestClient, ali: str) -> None:
    assert "اسم المستخدم هذا مأخوذ" in signup(anon, username="ALI").text


def test_typed_password_is_never_sent_back(anon: TestClient) -> None:
    """After a refused sign-up, the username is kept in the form; the password never is."""
    response = signup(anon, password=NEW_PASSWORD, password_confirm="Other1234")
    assert 'value="sara"' in response.text
    assert NEW_PASSWORD not in response.text


def test_signup_saves_the_profile(anon: TestClient) -> None:
    signup(anon, username="sara", display_name="سارة", age="22", gender="female")
    saved = profile.get_profile("sara")
    assert (saved.display_name, saved.gender) == ("سارة", "female")


def test_bad_profile_creates_nothing_and_lists_every_problem(anon: TestClient) -> None:
    """Everything is checked BEFORE the account is created."""
    response = signup(anon, display_name="", age="5", gender="", password="short")
    assert response.status_code == 422
    for message in ("الاسم لازم", "العمر رقم صحيح", "اختر الجنس", "كلمة المرور لازم تكون"):
        assert message in response.text
    with pytest.raises(accounts.AccountError):
        accounts.account_summary("sara")


def test_typed_profile_is_kept_after_a_mistake(anon: TestClient) -> None:
    response = signup(anon, display_name="سارة", age="22", password_confirm="Other1234")
    assert 'value="سارة"' in response.text
    assert 'value="22"' in response.text
    assert re.search(r'value="female"\s+checked', response.text)


def test_welcome_appears_once_after_signup(anon: TestClient) -> None:
    signup(anon, display_name="سارة")
    mark_verified("sara")  # the welcome waits behind the email gate
    first = anon.get("/today").text
    assert "أهلًا سارة!" in first
    assert "أهلًا سارة!" not in anon.get("/today").text  # only once


def test_no_welcome_after_a_normal_login(client: TestClient) -> None:
    assert 'class="welcome"' not in client.get("/today").text


def test_sidebar_shows_the_display_name_not_the_login_name(anon: TestClient) -> None:
    signup(anon, username="sara_99", display_name="سارة")
    mark_verified("sara_99")
    html = plain(anon.get("/today").text)
    assert '<span class="muted">سارة</span>' in html
    assert "sara_99" not in html


def test_login_page_invites_new_people(anon: TestClient) -> None:
    html = anon.get("/login").text
    assert "أهلًا فيك من جديد" in html
    assert "أول مرة هنا؟" in html
    assert 'href="/signup"' in html


# ---------------- log in / log out ----------------


def test_login_goes_home(anon: TestClient, ali: str) -> None:
    response = anon.post("/login", data={"username": "ali", "password": PASSWORD})
    assert response.url.path == "/today"


def test_login_failure_never_reveals_if_the_name_exists(anon: TestClient, ali: str) -> None:
    wrong_password = anon.post("/login", data={"username": "ali", "password": "Wrong1234"})
    unknown_name = anon.post("/login", data={"username": "ghost", "password": "Wrong1234"})
    assert wrong_password.status_code == unknown_name.status_code == 422
    assert labels.t("login.failed", "ar") in wrong_password.text
    assert labels.t("login.failed", "ar") in unknown_name.text


def test_fifth_wrong_password_locks(anon: TestClient, ali: str) -> None:
    for _ in range(config.MAX_LOGIN_ATTEMPTS - 1):
        anon.post("/login", data={"username": "ali", "password": "Wrong1234"})
    last = anon.post("/login", data={"username": "ali", "password": "Wrong1234"})
    assert labels.t("login.locked", "ar") in last.text


def test_typed_username_is_escaped(anon: TestClient) -> None:
    response = anon.post("/login", data={"username": "<script>x</script>", "password": "x"})
    assert "<script>x</script>" not in response.text
    assert "&lt;script&gt;" in response.text


@pytest.mark.parametrize("page", ["/login", "/signup"])
def test_logged_in_device_says_whose_account_is_open(client: TestClient, page: str) -> None:
    """On a shared device the next person must SEE it's someone else's account,
    and get a way out, instead of being dropped into it."""
    profile.save_profile("ali", profile.Profile("علي", 2004, "male"))
    html = plain(client.get(page).text)
    assert "أنت داخل باسم علي" in html
    assert "مو أنت؟ سجّل خروج" in html
    assert 'name="password"' not in html  # no login form on top of someone's session


def test_not_you_logout_then_the_form_is_back(client: TestClient) -> None:
    client.post("/logout")
    assert 'name="password"' in client.get("/login").text


def test_logout_ends_the_session(client: TestClient) -> None:
    response = client.post("/logout", follow_redirects=False)
    assert response.headers["location"] == "/login"
    del client.headers["HX-Request"]  # a page opened from the address bar, not by HTMX
    assert client.get("/settings", follow_redirects=False).status_code == 303


def test_a_copied_cookie_dies_with_logout(client: TestClient) -> None:
    """The reason for server-side sessions: someone copies the cookie, the owner logs
    out, and the copy stops working at once (it used to work for 30 more days)."""
    thief = make_client()
    thief.cookies.set(SESSION_COOKIE, client.cookies[SESSION_COOKIE])
    assert thief.get("/settings", follow_redirects=False).status_code == 200

    client.post("/logout")
    assert thief.get("/settings", follow_redirects=False).status_code == 303


def test_the_cookie_does_not_hold_the_username(client: TestClient) -> None:
    """Only a random token: the cookie says nothing about who is logged in."""
    payload = client.cookies[SESSION_COOKIE].split(".")[0]
    decoded = base64.b64decode(payload + "=" * (-len(payload) % 4)).decode()
    assert "ali" not in decoded
    assert '"sid"' in decoded


def test_logout_is_not_a_get_link(client: TestClient) -> None:
    """A GET could be fired by any page (<img src=/logout>), so only POST logs out."""
    assert client.get("/logout").status_code == 405


def test_deleted_account_ends_the_session(client: TestClient) -> None:
    accounts.delete_account("ali", PASSWORD, "ali")
    del client.headers["HX-Request"]  # a page opened from the address bar, not by HTMX
    assert client.get("/settings", follow_redirects=False).status_code == 303


def test_sidebar_has_a_logout_form(client: TestClient) -> None:
    assert 'action="/logout"' in client.get("/today").text


# ---------------- CSRF ----------------


@pytest.mark.parametrize(
    ("path", "data"),
    [
        ("/logout", {}),
        ("/settings/appearance", {"theme": "light"}),
        ("/today/log", {"_category": "Study", "duration": "45"}),
    ],
)
def test_changing_requests_without_the_token_are_refused(
    client: TestClient, path: str, data: dict[str, str]
) -> None:
    del client.headers[csrf.HEADER]
    assert client.post(path, data=data).status_code == 403


def test_wrong_token_is_refused(client: TestClient) -> None:
    client.headers[csrf.HEADER] = "made-up-token"
    assert client.post("/settings/appearance", data={"theme": "light"}).status_code == 403


def test_login_form_needs_the_token_too(ali: str) -> None:
    """Login CSRF: an evil site could log you in to ITS account and watch what you log."""
    browser = make_client()
    response = browser.post("/login", data={"username": "ali", "password": PASSWORD})
    assert response.status_code == 403


def test_token_in_the_form_field_works(ali: str) -> None:
    """Plain HTML forms (no HTMX) send the token as a hidden field."""
    browser = make_client()
    token = csrf_from(browser.get("/login").text)
    data = {"username": "ali", "password": PASSWORD, "csrf_token": token}
    assert browser.post("/login", data=data).url.path == "/today"


def test_login_gives_a_new_token(ali: str) -> None:
    browser = make_client()
    before = csrf_from(browser.get("/login").text)
    log_in(browser)
    assert browser.headers[csrf.HEADER] != before


# ---------------- session cookie ----------------


def test_session_cookie_is_http_only_and_same_site_lax(anon: TestClient, ali: str) -> None:
    response = anon.post(
        "/login", data={"username": "ali", "password": PASSWORD}, follow_redirects=False
    )
    cookie = response.headers["set-cookie"]
    assert cookie.startswith(f"{SESSION_COOKIE}=")
    assert "httponly" in cookie.lower()
    assert "samesite=lax" in cookie.lower()
    assert f"Max-Age={config.SESSION_IDLE_DAYS * 24 * 60 * 60}" in cookie


def test_session_cookie_is_secure_outside_dev() -> None:
    browser = TestClient(create_app(secret_key="k", dev=False), base_url="https://testserver")
    assert "secure" in browser.get("/login").headers["set-cookie"].lower()


def test_forged_session_cookie_is_ignored() -> None:
    """Without the secret key nobody can sign a session, so a made-up one is just ignored."""
    browser = make_client()
    browser.cookies.set(SESSION_COOKIE, "eyJ1c2VyIjogImFsaSJ9.fake.signature")
    assert browser.get("/settings", follow_redirects=False).status_code == 303


def test_server_refuses_to_start_without_a_secret_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MASAR_SECRET_KEY", raising=False)
    with pytest.raises(RuntimeError, match="MASAR_SECRET_KEY"):
        create_app(dev=False)


# ---------------- rate limits ----------------


def test_too_many_logins_from_one_address(anon: TestClient) -> None:
    limit, window = config.LOGIN_RATE_LIMIT
    for _ in range(limit):
        anon.post("/login", data={"username": "ghost", "password": "Wrong1234"})
    response = anon.post("/login", data={"username": "ghost", "password": "Wrong1234"})
    assert response.status_code == 429
    assert labels.t("rate_limited", "ar") in response.text
    assert 0 < int(response.headers["Retry-After"]) <= window


def test_the_address_limit_counts_every_name_together(anon: TestClient) -> None:
    """One device trying many names is stopped, though each name was tried only once."""
    limit, _window = config.LOGIN_RATE_LIMIT
    for number in range(limit):
        response = login_as(anon, f"ghost{number}")
        assert response.status_code == 422
    assert login_as(anon, "one_more").status_code == 429


def test_the_name_limit_counts_every_address_together(
    ali: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Many devices trying one name are stopped, though each device tried only once."""
    app = create_app(secret_key=TEST_SECRET, dev=True)
    answers = []
    for number in range(config.MAX_LOGIN_ATTEMPTS + 1):
        # Every test browser has the same address, so pretend each one has its own.
        address = f"10.0.0.{number}"
        monkeypatch.setattr(auth_routes, "client_ip", lambda _request, ip=address: ip)
        device = TestClient(app)
        device.headers[csrf.HEADER] = csrf_from(device.get("/login").text)
        answers.append(login_as(device, "ali"))
    assert [a.status_code for a in answers[:-2]] == [422] * (config.MAX_LOGIN_ATTEMPTS - 1)
    for locked in answers[-2:]:  # the try that locks the name, and the one after it
        assert locked.status_code == 429
        assert labels.t("login.locked", "ar") in locked.text
        lock_seconds = config.LOCKOUT_MINUTES * 60
        assert lock_seconds - 60 < int(locked.headers["Retry-After"]) <= lock_seconds


def login_as(browser: TestClient, name: str) -> Response:
    """Try to log in as `name` with a wrong password."""
    return browser.post("/login", data={"username": name, "password": "Wrong1234"})


def test_too_many_signups_from_one_address(anon: TestClient) -> None:
    limit, _window = config.SIGNUP_RATE_LIMIT
    for number in range(limit):
        signup(anon, username=f"user{number}", password_confirm="mismatch")
    assert signup(anon, username="last_one").status_code == 429


# ---------------- security headers ----------------


@pytest.mark.parametrize("path", ["/login", "/static/css/theme.css"])
def test_security_headers_on_every_response(path: str) -> None:
    headers = make_client().get(path).headers
    assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]
    assert "script-src 'self'" in headers["Content-Security-Policy"]
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["X-Frame-Options"] == "DENY"


def test_pages_are_not_stored_by_the_browser(client: TestClient) -> None:
    """After logout, the back button must not show a cached private page."""
    assert client.get("/settings").headers["Cache-Control"] == "no-store"


def test_every_dynamic_answer_is_no_store(client: TestClient, anon: TestClient) -> None:
    """2.2: not only HTML pages: redirects, empty HTMX answers and errors too."""
    assert anon.get("/today", follow_redirects=False).headers["Cache-Control"] == "no-store"
    empty = client.post("/appearance/theme", data={"theme": "dark"})
    assert empty.status_code == 204 and empty.headers["Cache-Control"] == "no-store"
    assert client.get("/no-such-page").headers["Cache-Control"] == "no-store"


def test_htmx_keeps_no_copies_of_pages_in_local_storage(client: TestClient) -> None:
    """2.1: HTMX's history cache (localStorage) is off for every page, from one place."""
    html = client.get("/library").text
    match = re.search(r"<meta name=\"htmx-config\" content='([^']+)'>", html)
    assert match, "no htmx-config"
    config_json = json.loads(match.group(1))
    assert config_json["historyCacheSize"] == 0
    assert config_json["refreshOnHistoryMiss"] is True


# ---------------- logout (2.1, 2.3) ----------------


def test_logout_ends_the_session_everywhere_and_clears_the_browser(client: TestClient) -> None:
    old_cookie = client.cookies.get(SESSION_COOKIE)
    response = client.post("/logout", follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"] == "/login"
    # The browser deletes what it stored for this site, but NOT its cookies.
    assert response.headers["Clear-Site-Data"] == '"cache", "storage"'
    assert "cookies" not in response.headers["Clear-Site-Data"]
    # The cookie is sent back expired (deleted)...
    cookie = response.headers["set-cookie"]
    assert cookie.startswith(f"{SESSION_COOKIE}=null") and "1970" in cookie
    # ...and the server session is gone: a copy of the old cookie opens nothing.
    copy = make_client()
    copy.cookies.set(SESSION_COOKIE, old_cookie)
    assert copy.get("/today", follow_redirects=False).headers["location"] == "/login"


def test_the_look_survives_logout(client: TestClient) -> None:
    """Cookies are not cleared, so the appearance cookie keeps the theme on the login page."""
    use_appearance(client, Appearance(theme="light"))
    client.post("/logout")
    assert 'data-theme="light"' in client.get("/login").text


def accounts_list() -> list[str]:
    """Every saved username."""
    with db.get_engine().connect() as conn:
        return list(
            conn.execute(db.users.select().with_only_columns(db.users.c.username)).scalars()
        )
