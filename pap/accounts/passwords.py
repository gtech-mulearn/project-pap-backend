"""Password hashing and rules (Argon2id through Django's hashers; never stored in plain)."""

from __future__ import annotations

from functools import lru_cache
from types import SimpleNamespace

from django.contrib.auth.hashers import check_password, identify_hasher, make_password
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError

from pap.accounts.constants import MAX_PASSWORD_LENGTH


def hash_password(raw: str) -> str:
    return str(make_password(raw))


class _Person:
    """What Django's similarity check reads from a user: the names and a `_meta` that labels
    them (it expects a model, and staff accounts are not Django models)."""

    class _Meta:
        @staticmethod
        def get_field(name: str) -> SimpleNamespace:
            return SimpleNamespace(verbose_name=name.replace("_", " "))

    _meta = _Meta()

    def __init__(self, username: str, display_name: str) -> None:
        self.username = username
        self.display_name = display_name


@lru_cache(maxsize=1)
def _dummy_hash() -> str:
    """A real hash of nothing anyone knows, so an unknown name costs as much as a wrong
    password (no timing difference tells which names exist)."""
    return hash_password("not-a-password-for-timing-only")


def check(raw: str, encoded: str | None) -> bool:
    """True when `raw` matches; always spends one full hash, even with no account."""
    if not isinstance(raw, str) or len(raw) > MAX_PASSWORD_LENGTH:
        check_password("x", _dummy_hash())
        return False
    if encoded is None:
        check_password(raw, _dummy_hash())
        return False
    return bool(check_password(raw, encoded))


def needs_rehash(encoded: str) -> bool:
    """True when the stored hash uses an older hasher or weaker settings."""
    try:
        hasher = identify_hasher(encoded)
    except ValueError:
        return True
    return bool(hasher.algorithm != "argon2" or hasher.must_update(encoded))


def problems(raw: object, username: str, display_name: str) -> list[str]:
    """Why a new password is refused (empty when it is fine)."""
    if not isinstance(raw, str) or not raw:
        return ["give a password"]
    if len(raw) > MAX_PASSWORD_LENGTH:
        return [f"the password is longer than {MAX_PASSWORD_LENGTH} characters"]
    if raw != raw.strip():
        return ["the password starts or ends with a space"]
    try:
        validate_password(raw, user=_Person(username, display_name))  # type: ignore[arg-type]
    except ValidationError as exc:
        return [str(m) for m in exc.messages]
    return []
