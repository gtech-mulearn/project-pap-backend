"""Who an edit is recorded as: the signed-in staff member (pap/accounts/).

Every /staff/v1/ address needs a signed-in person (Authorization: Bearer <access token>),
so `actor(request)` is that person. Their user id goes into pap.user_id, so every claim,
event and row the request writes names them as created_by.

`staff_console` is the service account that recorded edits before sign-in existed (16 to 18
Dec 2026); it stays for that history and is no longer written as.
"""

from __future__ import annotations

from typing import Any

from pap.accounts.principal import StaffPrincipal
from pap.util.response import ApiError

STAFF_CONSOLE = "staff_console"


def actor(request: Any) -> StaffPrincipal:
    """The signed-in person (the permission check has already required one)."""
    user = getattr(request, "user", None)
    if not isinstance(user, StaffPrincipal):
        raise ApiError(401, "unauthorised", "Sign in first.")
    return user
