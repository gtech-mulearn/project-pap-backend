"""Staff email hashes: how "Verified by" in the collection sheet finds a checker's account.

The platform never stores an email (privacy rules). A staff account holds only
`user.email_sha256`, the lower-case hex SHA-256 of the trimmed, lower-cased address. The
loader hashes the email typed in the sheet the same way and compares hashes, so the address
itself never reaches the database.
"""

from __future__ import annotations

import hashlib
import re

# One address, nothing else in the cell (the sheet's own check is "is a valid email").
_EMAIL = re.compile(r"[A-Za-z0-9._%+'-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")


def normalise(email: str) -> str:
    """The form that is hashed: surrounding spaces dropped, lower case."""
    return email.strip().lower()


def is_email(value: str) -> bool:
    return _EMAIL.fullmatch(value.strip()) is not None


def email_sha256(email: str) -> str:
    """Lower-case hex SHA-256 of the normalised address (what `user.email_sha256` holds)."""
    return hashlib.sha256(normalise(email).encode("utf-8")).hexdigest()
