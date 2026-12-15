"""Sending email. The ONLY module that knows how an email leaves the app.

Three ways to send, chosen by the setup, never by the code that sends:
- ConsoleMailer: development (MASAR_DEV=1). Prints the email, so links can be
  tried without any email account.
- SmtpMailer: the real server. Settings come from the environment (.env), never the code.
- MemoryMailer: tests. Keeps the emails in a list so a test can read the link.

Changing the email provider later (SendGrid, Mailgun...) means one new class here
and nothing anywhere else. Named mailer.py, not email.py: a module named "email"
would be confused with Python's own `email` package, which we use below.
"""

import os
import smtplib
import ssl
from email.message import EmailMessage
from typing import Protocol

# How long to wait for the email server before giving up, in seconds. Without a
# timeout, a stuck server would keep the request waiting forever.
SMTP_TIMEOUT = 10


class Mailer(Protocol):
    """Anything with a send(message) method can deliver Masar's emails."""

    def send(self, message: EmailMessage) -> None:
        """Deliver one email, or raise an error if it can't."""


class ConsoleMailer:
    """Development: print the email instead of sending it."""

    def send(self, message: EmailMessage) -> None:
        """Show the email in the terminal where the server runs."""
        print(  # noqa: T201 - printing IS the job here
            f"\n----- email (not sent, development) -----\n"
            f"To: {message['To']}\nSubject: {message['Subject']}\n\n"
            f"{message.get_content()}\n----------------------------------------\n",
            flush=True,
        )


class MemoryMailer:
    """Tests: keep every email in `sent`, newest last."""

    def __init__(self) -> None:
        """Start with an empty outbox."""
        self.sent: list[EmailMessage] = []

    def send(self, message: EmailMessage) -> None:
        """Remember the email instead of sending it."""
        self.sent.append(message)


class SmtpMailer:
    """The real server: send through an SMTP server, encrypted with STARTTLS."""

    def __init__(self, host: str, port: int, user: str, password: str) -> None:
        """Keep the server settings (read from the environment by current_mailer)."""
        self.host, self.port, self.user, self.password = host, port, user, password

    def send(self, message: EmailMessage) -> None:
        """Connect, switch to encryption, log in, send, and disconnect."""
        # create_default_context() checks the server's certificate, so the password
        # can't be handed to a fake server pretending to be the real one.
        context = ssl.create_default_context()
        with smtplib.SMTP(self.host, self.port, timeout=SMTP_TIMEOUT) as server:
            server.starttls(context=context)  # encrypt BEFORE sending the password
            server.login(self.user, self.password)
            server.send_message(message)


# Set by tests (use_mailer); None means "decide from the environment".
_chosen: Mailer | None = None


def use_mailer(mailer: Mailer | None) -> None:
    """Make every email go through `mailer` (tests). None goes back to the environment's choice."""
    global _chosen  # noqa: PLW0603 - one switch for the whole app, on purpose
    _chosen = mailer


def current_mailer() -> Mailer:
    """The mailer for this setup: the test's, the console in development, else SMTP.

    Raises RuntimeError on the server if the SMTP settings are missing: failing loudly
    is better than users waiting for emails that were silently never sent.
    """
    if _chosen is not None:
        return _chosen
    if os.environ.get("MASAR_DEV") == "1":
        return ConsoleMailer()
    names = ("MASAR_SMTP_HOST", "MASAR_SMTP_PORT", "MASAR_SMTP_USER", "MASAR_SMTP_PASSWORD")
    missing = [name for name in (*names, "MASAR_MAIL_FROM") if not os.environ.get(name)]
    if missing:
        raise RuntimeError(f"Email is not set up. Missing: {', '.join(missing)}. See .env.example.")
    host, port, user, password = (os.environ[name] for name in names)
    return SmtpMailer(host, int(port), user, password)


def send_email(to: str, subject: str, body: str) -> None:
    """Send a plain-text email to one address.

    EmailMessage refuses new lines in headers, so an address or subject can never
    smuggle in extra headers like "Bcc: everyone@..." (header injection).
    """
    message = EmailMessage()
    message["From"] = os.environ.get("MASAR_MAIL_FROM", "Masar <no-reply@localhost>")
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)
    current_mailer().send(message)
