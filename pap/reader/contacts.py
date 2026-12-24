"""Email addresses and phone numbers: checked, hashed with a key, and never logged.

PAP_READER_KEY (a Fernet key) encrypts emails. The key of the hashes is derived from it, so a
copy of the database alone cannot be used to test which phone numbers have an account.
Changing the key loses every account: readers then start again.
"""

from __future__ import annotations

import hashlib
import hmac
import re

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings

from pap.reader.constants import CHANNEL_EMAIL
from pap.util.emails import is_email
from pap.util.response import bad_field, unavailable

MAX_EMAIL = 254
_INDIAN_MOBILE = re.compile(r"(?:\+?91|0)?([6-9][0-9]{9})")
_GMAIL = ("gmail.com", "googlemail.com")


def _key() -> bytes:
    key = str(settings.READER_KEY)
    if not key:
        raise unavailable("Sending is not set up on this server (PAP_READER_KEY).")
    return key.encode("ascii")


def _fernet() -> Fernet:
    try:
        return Fernet(_key())
    except (ValueError, TypeError) as exc:
        raise unavailable("Sending is not set up correctly on this server.") from exc


def keyed_hash(purpose: str, value: str) -> str:
    """HMAC-SHA-256 hex; `purpose` keeps hashes of different things from ever matching."""
    return hmac.new(_key(), f"{purpose}:{value}".encode(), hashlib.sha256).hexdigest()


def clean(channel: str, value: object) -> str:
    """The address to send to: an email in lower case, or +91 and ten digits."""
    if channel == CHANNEL_EMAIL:
        text = value.strip().lower() if isinstance(value, str) else ""
        if not text or len(text) > MAX_EMAIL or not is_email(text) or ".." in text:
            raise bad_field("contact", "Enter a valid email address, like name@example.com.")
        return text
    digits = re.sub(r"[\s()-]", "", value) if isinstance(value, str) else ""
    match = _INDIAN_MOBILE.fullmatch(digits)
    if match is None or not digits.isascii():
        raise bad_field("contact", "Enter a 10-digit Indian mobile number.")
    return f"+91{match[1]}"


def contact_hash(channel: str, contact: str) -> str:
    """Finds the account again. Gmail ignores dots and "+tags", so those spellings are one."""
    if channel == CHANNEL_EMAIL:
        name, domain = contact.rsplit("@", 1)
        if domain in _GMAIL:
            contact = f"{name.split('+', 1)[0].replace('.', '')}@gmail.com"
    return keyed_hash(channel, contact)


def encrypt(email: str) -> str:
    return _fernet().encrypt(email.encode("utf-8")).decode("ascii")


def decrypt(token: str | None) -> str | None:
    """The address, or None when there is none or it was encrypted with another key."""
    if not token:
        return None
    try:
        return _fernet().decrypt(token.encode("ascii")).decode("utf-8")
    except InvalidToken:
        return None


def mask(email: str | None) -> str | None:
    """a***@gmail.com: enough to recognise, not enough to write to."""
    if not email:
        return None
    name, domain = email.rsplit("@", 1)
    return f"{name[0]}***@{domain}"
