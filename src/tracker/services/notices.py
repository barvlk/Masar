"""The words of every email Masar sends, in Arabic and English side by side.

Shared by the web and the CLI, so they live here and not in ui/web/labels.py. Each
function returns (subject, body), plain text only: no HTML means nothing in an email
can run, and nothing the user typed is ever put in one (only the link we built).
"""

import logging
from collections.abc import Callable

from tracker import config
from tracker.services import links, mailer

logger = logging.getLogger(__name__)

# The pages the links open (ui/web/routes/auth.py).
VERIFY_PATH = "/verify"
RESET_PATH = "/reset"

# (to, subject, body): ready for mailer.send_email(*message) or send_quietly(*message).
Message = tuple[str, str, str]

# key -> (Arabic, English). Same shape as ui/web/labels.py.
_TEXTS: dict[str, tuple[str, str]] = {
    "verify.subject": ("أكّد إيميلك في مسار", "Confirm your email for Masar"),
    "verify.body": (
        "أهلًا!\n\nعشان نبدأ، أكّد إن هذا إيميلك بالضغط على الرابط:\n{link}\n\n"
        "الرابط يشتغل {hours} ساعة ومرة وحدة بس.\n"
        "إذا ما سويت حساب في مسار، تجاهل هذي الرسالة.",
        "Hi!\n\nTo get started, confirm this is your email by opening this link:\n{link}\n\n"
        "The link works for {hours} hours, once.\n"
        "If you didn't create a Masar account, ignore this email.",
    ),
    "reset.subject": ("رابط تغيير كلمة المرور في مسار", "Reset your Masar password"),
    "reset.body": (
        "وصلنا طلب تغيير كلمة المرور لحسابك.\n\nغيّرها من هنا:\n{link}\n\n"
        "الرابط يشتغل {minutes} دقيقة ومرة وحدة بس.\n"
        "إذا ما طلبت هذا، تجاهل الرسالة: كلمة مرورك ما تغيّرت.",
        "Someone asked to reset your password.\n\nChoose a new one here:\n{link}\n\n"
        "The link works for {minutes} minutes, once.\n"
        "If it wasn't you, ignore this email: your password hasn't changed.",
    ),
    "changed.subject": ("تغيّرت كلمة مرورك في مسار", "Your Masar password was changed"),
    "changed.body": (
        "كلمة مرور حسابك ({username}) تغيّرت للتو، وطلّعناك من كل الأجهزة.\n\n"
        "إذا أنت اللي غيّرتها، ما عليك شي.\n"
        "إذا مو أنت: اطلب رابط تغيير كلمة المرور من صفحة الدخول فورًا.",
        "The password of your account ({username}) was just changed, and every device "
        "was logged out.\n\nIf it was you, there is nothing to do.\n"
        "If it wasn't: ask for a password reset link from the login page right away.",
    ),
}


def verification_email(link: str, lang: str) -> tuple[str, str]:
    """The "confirm your email" email."""
    return _text("verify.subject", lang), _text(
        "verify.body", lang, link=link, hours=config.EMAIL_VERIFY_HOURS
    )


def reset_email(link: str, lang: str) -> tuple[str, str]:
    """The "reset your password" email."""
    return _text("reset.subject", lang), _text(
        "reset.body", lang, link=link, minutes=config.PASSWORD_RESET_MINUTES
    )


def password_changed_email(username: str, lang: str) -> tuple[str, str]:
    """The warning sent after a password reset, so a stranger's reset doesn't go unnoticed."""
    return _text("changed.subject", lang), _text("changed.body", lang, username=username)


def verification_message(token: str, address: str, lang: str) -> Message:
    """The whole "confirm your email" message for `address`, with its link."""
    return (address, *verification_email(links.token_link(VERIFY_PATH, token), lang))


def reset_message(token: str, address: str, lang: str) -> Message:
    """The whole "reset your password" message for `address`, with its link."""
    return (address, *reset_email(links.token_link(RESET_PATH, token), lang))


def password_changed_message(username: str, address: str, lang: str) -> Message:
    """The whole "your password was changed" warning for `address`."""
    return (address, *password_changed_email(username, lang))


def send_quietly(build: Callable[..., Message], *args: str) -> None:
    """Build a message with `build(*args)` and send it. Any failure is logged, never raised.

    Building is inside the try on purpose: a missing MASAR_BASE_URL fails while
    building the link. If that crashed the page, it would crash ONLY for addresses
    that have an account, and so reveal who is registered. Called after the reply
    was sent (web) or after the same message is shown either way (CLI).
    """
    try:
        mailer.send_email(*build(*args))
    except Exception:  # noqa: BLE001 - any problem: log it, the visitor's answer is the same
        logger.exception("Could not send an email (%s)", build.__name__)


def _text(key: str, lang: str, **values: object) -> str:
    """The text for `key` in `lang` ("en", or Arabic for anything else), filled in."""
    arabic, english = _TEXTS[key]
    return (english if lang == "en" else arabic).format(**values)
