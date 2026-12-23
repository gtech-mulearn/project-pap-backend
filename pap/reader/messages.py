"""The emails and text messages readers get. Nothing here logs an address, number or code.

Emails go out through Django's mail backend (SMTP, PAP_EMAIL_*). Text messages need a
provider and DLT registration in India; until PAP_SMS_BACKEND names a function
`send(phone, code) -> None` that raises on failure, the phone switch cannot be turned on.

Messages are sent inside the request with a short timeout: the hosted Celery worker has no
database access, and a code is wanted at once.
"""

from __future__ import annotations

import logging

from django.conf import settings
from django.core.mail import EmailMessage
from django.utils.module_loading import import_string

from pap.reader.constants import CHANNEL_EMAIL, CODE_MINUTES

log = logging.getLogger(__name__)

_SMTP = "django.core.mail.backends.smtp.EmailBackend"

# Malayalam wording awaits a native speaker's check before launch.
_TEXT = {
    "en": {
        "code_subject": "Your Political Accountability Platform code",
        "code_body": (
            "Your code is {code}\n\n"
            "It works for {minutes} minutes. Never share it with anyone. If you did not ask "
            "for it, ignore this email.\n"
        ),
        "reply_subject": "Reply to your message {reference}",
        "reply_body": (
            "Our team has replied to your message {reference}:\n\n"
            "{body}\n\n"
            "--\nPlease do not reply to this email: nobody reads this address. To write back, "
            'open "My messages" on the site.\n'
        ),
    },
    "ml": {
        "code_subject": "നിങ്ങളുടെ പൊളിറ്റിക്കൽ അക്കൗണ്ടബിലിറ്റി പ്ലാറ്റ്ഫോം കോഡ്",
        "code_body": (
            "നിങ്ങളുടെ കോഡ്: {code}\n\n"
            "ഇത് {minutes} മിനിറ്റ് പ്രവർത്തിക്കും. ആരുമായും പങ്കുവയ്ക്കരുത്. നിങ്ങൾ "
            "ആവശ്യപ്പെട്ടതല്ലെങ്കിൽ ഈ ഇമെയിൽ അവഗണിക്കുക.\n"
        ),
        "reply_subject": "നിങ്ങളുടെ സന്ദേശത്തിനുള്ള മറുപടി {reference}",
        "reply_body": (
            "{reference} എന്ന നിങ്ങളുടെ സന്ദേശത്തിന് ഞങ്ങളുടെ ടീം മറുപടി നൽകി:\n\n"
            "{body}\n\n"
            "--\nഈ ഇമെയിലിന് മറുപടി അയയ്ക്കരുത്: ഈ വിലാസം ആരും വായിക്കുന്നില്ല. തിരികെ "
            'എഴുതാൻ സൈറ്റിലെ "എന്റെ സന്ദേശങ്ങൾ" തുറക്കുക.\n'
        ),
    },
}


class NotSent(Exception):
    """The provider refused the message or could not be reached."""


def is_set_up(channel: str) -> bool:
    if channel == CHANNEL_EMAIL:
        return bool(settings.EMAIL_HOST) or settings.EMAIL_BACKEND != _SMTP
    return bool(settings.SMS_BACKEND)


def _email(to: str, subject: str, body: str) -> None:
    message = EmailMessage(
        subject,
        body,
        settings.DEFAULT_FROM_EMAIL,
        [to],
        headers={"Auto-Submitted": "auto-generated"},  # no out-of-office answers
    )
    try:
        sent = message.send(fail_silently=False)
    except Exception as exc:  # SMTP, network or address errors: all mean "not sent"
        # The error's own text can quote the address, so only its type is logged.
        log.warning("email not sent", extra={"error": type(exc).__name__})
        raise NotSent from None
    if not sent:
        raise NotSent


def send_code(channel: str, contact: str, code: str, lang: str) -> None:
    if not is_set_up(channel):
        raise NotSent
    if channel == CHANNEL_EMAIL:
        text = _TEXT[lang]
        _email(
            contact,
            text["code_subject"],
            text["code_body"].format(code=code, minutes=CODE_MINUTES),
        )
        return
    try:
        import_string(settings.SMS_BACKEND)(contact, code)
    except Exception as exc:
        log.warning("text message not sent", extra={"error": type(exc).__name__})
        raise NotSent from None


def send_reply(to: str, reference: str, body: str, lang: str) -> None:
    if not is_set_up(CHANNEL_EMAIL):
        raise NotSent
    text = _TEXT[lang]
    _email(
        to,
        text["reply_subject"].format(reference=reference),
        text["reply_body"].format(reference=reference, body=body),
    )
