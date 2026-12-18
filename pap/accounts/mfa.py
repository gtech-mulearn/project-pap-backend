"""Two-step sign-in with an authenticator app (TOTP, RFC 6238) and one-time recovery codes.

The secret is encrypted (Fernet, key PAP_MFA_KEY) before it reaches the database, which
never sees the key. A code is accepted once only: the last accepted 30-second step is kept
and a code for that step or an earlier one is refused. Recovery codes are kept as SHA-256
hashes and each works once.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time

import pyotp
from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings

from pap.accounts.constants import (
    RECOVERY_CODE_COUNT,
    RECOVERY_CODE_LENGTH,
    TOTP_INTERVAL,
    TOTP_ISSUER,
    TOTP_WINDOW,
)
from pap.util.response import unavailable

_BASE32 = "abcdefghijklmnopqrstuvwxyz234567"


def _fernet() -> Fernet:
    key = str(settings.MFA_KEY)
    if not key:
        raise unavailable("Two-step sign-in is not set up on this server (PAP_MFA_KEY).")
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, TypeError) as exc:
        raise unavailable("Two-step sign-in is not set up correctly on this server.") from exc


def new_secret() -> str:
    return pyotp.random_base32()


def encrypt(secret: str) -> str:
    return _fernet().encrypt(secret.encode("ascii")).decode("ascii")


def decrypt(token: str) -> str | None:
    """The secret, or None when it was encrypted with another key (2FA must be reset)."""
    try:
        return _fernet().decrypt(token.encode("ascii")).decode("ascii")
    except InvalidToken:
        return None


def setup_uri(secret: str, username: str) -> str:
    """otpauth:// link for the authenticator app (shown as a QR code by the console)."""
    return pyotp.TOTP(secret, interval=TOTP_INTERVAL).provisioning_uri(
        name=username, issuer_name=TOTP_ISSUER
    )


def _digits(code: object) -> str | None:
    if not isinstance(code, str):
        return None
    cleaned = code.replace(" ", "").replace("-", "")
    return cleaned if len(cleaned) == 6 and cleaned.isdigit() else None


def is_totp_shaped(code: object) -> bool:
    return _digits(code) is not None


def accept(
    secret: str, code: object, last_step: int | None, now: float | None = None
) -> int | None:
    """The step of a valid, unused code (to store as the new last step), or None."""
    digits = _digits(code)
    if digits is None:
        return None
    totp = pyotp.TOTP(secret, interval=TOTP_INTERVAL)
    current = int((time.time() if now is None else now) // TOTP_INTERVAL)
    for step in range(current - TOTP_WINDOW, current + TOTP_WINDOW + 1):
        if last_step is not None and step <= last_step:
            continue
        if hmac.compare_digest(totp.at(step * TOTP_INTERVAL), digits):
            return step
    return None


# ---------------------------------------------------------------- recovery codes


def _normalise(code: str) -> str:
    return code.replace("-", "").replace(" ", "").strip().lower()


def _hash(code: str) -> str:
    return hashlib.sha256(_normalise(code).encode("ascii", "ignore")).hexdigest()


def new_recovery_codes() -> tuple[list[str], list[str]]:
    """(codes to show once, hashes to store)."""
    codes = []
    for _ in range(RECOVERY_CODE_COUNT):
        raw = "".join(secrets.choice(_BASE32) for _ in range(RECOVERY_CODE_LENGTH))
        half = RECOVERY_CODE_LENGTH // 2
        codes.append(f"{raw[:half]}-{raw[half:]}")
    return codes, [_hash(c) for c in codes]


def use_recovery_code(code: object, hashes: list[str]) -> list[str] | None:
    """The hashes left after using `code`, or None when it is not one of them."""
    if not isinstance(code, str) or len(_normalise(code)) != RECOVERY_CODE_LENGTH:
        return None
    given = _hash(code)
    matched = [h for h in hashes if hmac.compare_digest(h, given)]
    if not matched:
        return None
    return [h for h in hashes if h != matched[0]]
