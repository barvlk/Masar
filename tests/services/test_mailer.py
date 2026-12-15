"""Tests for services/mailer.py: choosing how to send, and never crashing a page."""

import pytest

from tracker.services import mailer

SMTP_SETTINGS = {
    "MASAR_SMTP_HOST": "smtp.example.com",
    "MASAR_SMTP_PORT": "587",
    "MASAR_SMTP_USER": "masar",
    "MASAR_SMTP_PASSWORD": "not-a-real-password",
    "MASAR_MAIL_FROM": "Masar <no-reply@example.com>",
}


@pytest.fixture
def no_test_mailer() -> None:
    """Undo the test outbox, so current_mailer() decides from the environment."""
    mailer.use_mailer(None)


def test_send_email_builds_a_plain_message(outbox: mailer.MemoryMailer) -> None:
    mailer.send_email("ali@example.com", "Hello", "Body text")
    [message] = outbox.sent
    assert message["To"] == "ali@example.com"
    assert message["Subject"] == "Hello"
    assert message.get_content().strip() == "Body text"


def test_a_line_break_cannot_add_headers(outbox: mailer.MemoryMailer) -> None:
    """Header injection: "\\nBcc: ..." in a subject must never become a real header."""
    with pytest.raises(ValueError):
        mailer.send_email("ali@example.com", "Hi\nBcc: everyone@example.com", "Body")
    assert outbox.sent == []


def test_development_prints_instead_of_sending(
    no_test_mailer: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("MASAR_DEV", "1")
    assert isinstance(mailer.current_mailer(), mailer.ConsoleMailer)
    mailer.send_email("ali@example.com", "Hello", "the link is here")
    printed = capsys.readouterr().out
    assert "ali@example.com" in printed
    assert "the link is here" in printed


def test_the_server_refuses_to_guess_missing_settings(
    no_test_mailer: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("MASAR_DEV", raising=False)
    for name in SMTP_SETTINGS:
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(RuntimeError, match="MASAR_SMTP_HOST"):
        mailer.current_mailer()


def test_smtp_settings_come_from_the_environment(
    no_test_mailer: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("MASAR_DEV", raising=False)
    for name, value in SMTP_SETTINGS.items():
        monkeypatch.setenv(name, value)
    chosen = mailer.current_mailer()
    assert isinstance(chosen, mailer.SmtpMailer)
    assert (chosen.host, chosen.port, chosen.user) == ("smtp.example.com", 587, "masar")
