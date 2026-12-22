"""Tests for the web email pages: the "confirm your email" gate, the link that confirms,
"forgot password", and the new-password page."""

import re

import pytest
from fastapi.testclient import TestClient
from support.users import PASSWORD, email_of, new_account
from support.web_client import csrf_from, make_client

from tracker import config
from tracker.auth import accounts
from tracker.services.mailer import MemoryMailer
from tracker.ui.web import auth, csrf, labels

NEW_PASSWORD = "Recovered789"


def link_token(outbox: MemoryMailer, path: str) -> str:
    """The token in the newest email's link to `path` (like clicking it)."""
    body = outbox.sent[-1].get_content()
    match = re.search(rf"https://masar\.test{path}\?token=([\w\-]+)", body)
    assert match, f"no {path} link in the email"
    return match.group(1)


def browser_with_token() -> TestClient:
    """A fresh, logged-out browser that already has a CSRF token (as after opening a page)."""
    browser = make_client()
    browser.headers[csrf.HEADER] = csrf_from(browser.get("/login").text)
    return browser


@pytest.fixture
def pending() -> TestClient:
    """A browser logged in as 'sara', whose email is NOT confirmed yet."""
    new_account("sara", verified=False)
    browser = browser_with_token()
    browser.post("/login", data={"username": "sara", "password": PASSWORD})
    browser.headers[csrf.HEADER] = csrf_from(browser.get("/verify-email").text)
    return browser


# ---------------- the gate ----------------


@pytest.mark.parametrize("path", ["/today", "/settings", "/categories"])
def test_an_unconfirmed_account_can_open_nothing_else(pending: TestClient, path: str) -> None:
    response = pending.get(path, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == auth.VERIFY_PENDING_PATH


def test_htmx_requests_are_sent_to_the_gate_too(pending: TestClient) -> None:
    response = pending.get("/today/log?category=Study", headers={"HX-Request": "true"})
    assert response.headers["HX-Redirect"] == auth.VERIFY_PENDING_PATH


def test_the_gate_shows_the_address_and_a_way_out(pending: TestClient) -> None:
    html = pending.get("/verify-email").text
    assert email_of("sara") in html
    assert 'action="/verify-email/resend"' in html
    assert 'action="/verify-email/change"' in html
    assert 'action="/logout"' in html


def test_the_gate_needs_a_login() -> None:
    response = make_client().get("/verify-email", follow_redirects=False)
    assert response.headers["location"].split("?")[0] == "/login"


def test_a_confirmed_account_skips_the_gate(client: TestClient) -> None:
    response = client.get("/verify-email", follow_redirects=False)
    assert response.headers["location"] == "/today"


def test_resend_sends_a_new_link_and_says_so(pending: TestClient, outbox: MemoryMailer) -> None:
    page = pending.post("/verify-email/resend")
    assert labels.t("pending.sent", "ar") in page.text
    assert outbox.sent[-1]["To"] == email_of("sara")


def test_fixing_a_mistyped_email(pending: TestClient, outbox: MemoryMailer) -> None:
    page = pending.post("/verify-email/change", data={"email": "Right@Example.com"})
    assert labels.t("pending.changed", "ar") in page.text
    assert "right@example.com" in page.text
    assert outbox.sent[-1]["To"] == "right@example.com"


def test_cannot_switch_to_a_taken_email(pending: TestClient) -> None:
    new_account("ali")
    page = pending.post("/verify-email/change", data={"email": email_of("ali")})
    assert page.status_code == 422
    assert labels.account_message(accounts.EMAIL_TAKEN_MESSAGE, "ar") in page.text


def test_resending_is_rate_limited(pending: TestClient, outbox: MemoryMailer) -> None:
    max_hits, _window = config.EMAIL_ADDRESS_RATE_LIMIT
    for _ in range(max_hits):
        pending.post("/verify-email/resend")
    refused = pending.post("/verify-email/resend")
    assert refused.status_code == 429
    assert len(outbox.sent) == max_hits


# ---------------- the confirmation link ----------------


def test_opening_the_link_changes_nothing_until_the_button(
    pending: TestClient, outbox: MemoryMailer
) -> None:
    """Mail scanners open links: only the POST confirms."""
    pending.post("/verify-email/resend")
    token = link_token(outbox, "/verify")
    page = pending.get(f"/verify?token={token}")
    assert 'action="/verify"' in page.text
    assert accounts.account_summary("sara")["email_verified"] is False


def test_confirming_in_the_same_browser_opens_the_app(
    pending: TestClient, outbox: MemoryMailer
) -> None:
    pending.post("/verify-email/resend")
    response = pending.post(
        "/verify", data={"token": link_token(outbox, "/verify")}, follow_redirects=False
    )
    assert response.headers["location"] == "/today"
    assert pending.get("/today").status_code == 200


def test_confirming_from_another_device_works(pending: TestClient, outbox: MemoryMailer) -> None:
    """The phone that opens the email isn't logged in: it confirms anyway."""
    pending.post("/verify-email/resend")
    phone = browser_with_token()
    page = phone.post("/verify", data={"token": link_token(outbox, "/verify")})
    assert labels.t("confirm.done_title", "ar") in page.text
    assert pending.get("/today").status_code == 200  # the laptop's gate is open now


def test_a_bad_confirmation_link_says_so_when_logged_out() -> None:
    page = browser_with_token().post("/verify", data={"token": "made-up"})
    assert page.status_code == 400
    assert labels.t("confirm.invalid_title", "ar") in page.text


def test_an_old_link_while_logged_in_goes_back_to_the_gate_with_a_reason(
    pending: TestClient, outbox: MemoryMailer
) -> None:
    """The case that confused the user: "send again" replaced the link they then opened."""
    pending.post("/verify-email/resend")
    old_token = link_token(outbox, "/verify")
    pending.post("/verify-email/resend")  # a newer link: the old one is dead now
    response = pending.post("/verify", data={"token": old_token}, follow_redirects=False)
    assert response.headers["location"] == auth.VERIFY_PENDING_PATH
    gate = pending.get(auth.VERIFY_PENDING_PATH).text
    assert labels.t("pending.link_invalid", "ar") in gate
    assert labels.t("pending.link_invalid", "ar") not in pending.get("/verify-email").text  # once
    # The newest link still works.
    pending.post("/verify", data={"token": link_token(outbox, "/verify")})
    assert pending.get("/today").status_code == 200


def test_an_old_link_after_confirming_just_opens_the_app(client: TestClient) -> None:
    response = client.post("/verify", data={"token": "old-token"}, follow_redirects=False)
    assert response.headers["location"] == "/today"


# ---------------- forgot password ----------------


def test_login_page_links_to_forgot_password(anon: TestClient) -> None:
    assert 'href="/forgot"' in anon.get("/login").text


@pytest.mark.parametrize("email", ["ALI@example.com", "nobody@example.com"])
def test_forgot_answers_the_same_for_any_email(
    anon: TestClient, ali: str, email: str, outbox: MemoryMailer
) -> None:
    """Registered or not: same status, same words. Only the inbox can tell."""
    page = anon.post("/forgot", data={"email": email})
    assert page.status_code == 200
    expected = labels.t("forgot.sent", "ar", minutes=config.PASSWORD_RESET_MINUTES)
    assert expected in page.text
    assert len(outbox.sent) == (1 if email.startswith("ALI") else 0)


def test_forgot_refuses_a_malformed_email(anon: TestClient, outbox: MemoryMailer) -> None:
    page = anon.post("/forgot", data={"email": "not-an-email"})
    assert page.status_code == 422
    assert outbox.sent == []


def test_forgot_is_rate_limited_per_address(
    anon: TestClient, ali: str, outbox: MemoryMailer
) -> None:
    max_hits, _window = config.EMAIL_ADDRESS_RATE_LIMIT
    for _ in range(max_hits):
        anon.post("/forgot", data={"email": email_of("ali")})
    refused = anon.post("/forgot", data={"email": email_of("ali")})
    assert refused.status_code == 429
    assert len(outbox.sent) == max_hits


def test_forgot_is_rate_limited_per_address_even_for_unknown_ones(anon: TestClient) -> None:
    """The limit counts addresses, not accounts, so it can't reveal which ones exist."""
    max_hits, _window = config.EMAIL_ADDRESS_RATE_LIMIT
    for _ in range(max_hits):
        anon.post("/forgot", data={"email": "nobody@example.com"})
    assert anon.post("/forgot", data={"email": "nobody@example.com"}).status_code == 429


def test_forgot_is_rate_limited_per_ip(anon: TestClient) -> None:
    max_hits, _window = config.EMAIL_IP_RATE_LIMIT
    for number in range(max_hits):
        anon.post("/forgot", data={"email": f"person{number}@example.com"})
    assert anon.post("/forgot", data={"email": "last@example.com"}).status_code == 429


# ---------------- the new-password page ----------------


@pytest.fixture
def reset_token(anon: TestClient, ali: str, outbox: MemoryMailer) -> str:
    """A fresh reset link for 'ali', taken from the email."""
    anon.post("/forgot", data={"email": email_of("ali")})
    return link_token(outbox, "/reset")


def test_the_reset_link_opens_the_form(anon: TestClient, reset_token: str) -> None:
    html = anon.get(f"/reset?token={reset_token}").text
    assert 'name="password"' in html
    assert f'value="{reset_token}"' in html


def test_reset_changes_the_password_and_warns_the_owner(
    anon: TestClient, reset_token: str, outbox: MemoryMailer
) -> None:
    data = {"token": reset_token, "password": NEW_PASSWORD, "password_confirm": NEW_PASSWORD}
    page = anon.post("/reset", data=data)
    assert labels.t("login.password_changed", "ar") in page.text  # back on the login page
    assert accounts.login("ali", NEW_PASSWORD) == "ali"
    warning = outbox.sent[-1]
    assert warning["To"] == email_of("ali")
    assert "ali" in warning.get_content()


def test_reset_logs_out_every_device(client: TestClient, anon: TestClient, outbox) -> None:  # noqa: ANN001
    """'client' is ali logged in elsewhere (maybe a thief): out as soon as the owner resets."""
    anon.post("/forgot", data={"email": email_of("ali")})
    token = link_token(outbox, "/reset")
    anon.post(
        "/reset", data={"token": token, "password": NEW_PASSWORD, "password_confirm": NEW_PASSWORD}
    )
    del client.headers["HX-Request"]  # a page opened from the address bar, not by HTMX
    assert client.get("/today", follow_redirects=False).headers["location"] == "/login"


def test_a_used_reset_link_shows_the_invalid_page(anon: TestClient, reset_token: str) -> None:
    data = {"token": reset_token, "password": NEW_PASSWORD, "password_confirm": NEW_PASSWORD}
    anon.post("/reset", data=data)
    again = anon.get(f"/reset?token={reset_token}")
    assert again.status_code == 400
    assert labels.t("reset.invalid_title", "ar") in again.text
    assert 'href="/forgot"' in again.text


def test_mismatched_passwords_keep_the_link(anon: TestClient, reset_token: str) -> None:
    data = {"token": reset_token, "password": NEW_PASSWORD, "password_confirm": "Other1234"}
    page = anon.post("/reset", data=data)
    assert page.status_code == 422
    assert labels.t("signup.passwords_differ", "ar") in page.text
    assert accounts.reset_link_is_valid(reset_token)


def test_a_weak_password_keeps_the_link(anon: TestClient, reset_token: str) -> None:
    data = {"token": reset_token, "password": "weak", "password_confirm": "weak"}
    assert anon.post("/reset", data=data).status_code == 422
    assert accounts.reset_link_is_valid(reset_token)


def test_the_typed_password_is_never_sent_back(anon: TestClient, reset_token: str) -> None:
    data = {"token": reset_token, "password": NEW_PASSWORD, "password_confirm": "Other1234"}
    assert NEW_PASSWORD not in anon.post("/reset", data=data).text


def test_email_pages_need_the_csrf_token(ali: str) -> None:
    """Like every form: a page on another site can't send these for you."""
    browser = make_client()
    browser.get("/login")
    assert browser.post("/forgot", data={"email": email_of("ali")}).status_code == 403
    assert browser.post("/reset", data={"token": "x", "password": "y"}).status_code == 403
