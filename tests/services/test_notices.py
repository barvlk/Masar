"""Tests for services/notices.py and services/links.py: what the emails say, and
where their links point."""

import logging

import pytest

from tracker import config
from tracker.services import links, mailer, notices


def test_links_use_the_configured_address_never_the_request() -> None:
    """MASAR_BASE_URL is https://masar.test in every test (tests/conftest.py)."""
    assert links.token_link("/reset", "abc") == "https://masar.test/reset?token=abc"


def test_the_token_is_escaped_in_the_link() -> None:
    """Characters like & or # can't change what the link means."""
    assert links.token_link("/reset", "a&b#c") == "https://masar.test/reset?token=a%26b%23c"


def test_a_trailing_slash_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MASAR_BASE_URL", "https://masar.test/")
    assert links.base_url() == "https://masar.test"


def test_development_falls_back_to_the_local_address(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MASAR_BASE_URL")
    monkeypatch.setenv("MASAR_DEV", "1")
    assert links.base_url() == config.DEV_BASE_URL


def test_the_server_must_set_its_address(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MASAR_BASE_URL")
    monkeypatch.delenv("MASAR_DEV", raising=False)
    with pytest.raises(RuntimeError, match="MASAR_BASE_URL"):
        links.base_url()


@pytest.mark.parametrize("lang", ["ar", "en"])
def test_the_verification_email_carries_its_link(lang: str) -> None:
    to, subject, body = notices.verification_message("tok", "ali@example.com", lang)
    assert to == "ali@example.com"
    assert subject
    assert "https://masar.test/verify?token=tok" in body
    assert str(config.EMAIL_VERIFY_HOURS) in body


@pytest.mark.parametrize("lang", ["ar", "en"])
def test_the_reset_email_carries_its_link_and_lifetime(lang: str) -> None:
    _to, _subject, body = notices.reset_message("tok", "ali@example.com", lang)
    assert "https://masar.test/reset?token=tok" in body
    assert str(config.PASSWORD_RESET_MINUTES) in body


def test_the_warning_names_the_account_and_has_no_link() -> None:
    """A warning email with a link would look like phishing: it only says what happened."""
    _to, _subject, body = notices.password_changed_message("ali", "ali@example.com", "en")
    assert "ali" in body
    assert "http" not in body


def test_arabic_and_english_differ() -> None:
    arabic = notices.reset_message("tok", "a@example.com", "ar")
    english = notices.reset_message("tok", "a@example.com", "en")
    assert arabic[1] != english[1]


def test_send_quietly_builds_and_sends(outbox: mailer.MemoryMailer) -> None:
    notices.send_quietly(notices.reset_message, "tok", "ali@example.com", "en")
    [message] = outbox.sent
    assert message["To"] == "ali@example.com"


def test_a_failing_server_is_logged_not_raised(caplog: pytest.LogCaptureFixture) -> None:
    """After the page is sent, a broken mail server must not crash anything."""

    class BrokenMailer:
        def send(self, message: object) -> None:
            raise OSError("mail server is down")

    mailer.use_mailer(BrokenMailer())
    with caplog.at_level(logging.ERROR):
        notices.send_quietly(notices.reset_message, "tok", "ali@example.com", "en")
    assert "Could not send an email" in caplog.text


def test_a_missing_site_address_is_logged_not_raised(
    monkeypatch: pytest.MonkeyPatch, outbox: mailer.MemoryMailer, caplog: pytest.LogCaptureFixture
) -> None:
    """Building the link fails INSIDE send_quietly, so it can't crash only for real accounts."""
    monkeypatch.delenv("MASAR_BASE_URL")
    monkeypatch.delenv("MASAR_DEV", raising=False)
    with caplog.at_level(logging.ERROR):
        notices.send_quietly(notices.reset_message, "tok", "ali@example.com", "en")
    assert outbox.sent == []
    assert "Could not send an email" in caplog.text
