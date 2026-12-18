"""Who may call a staff address: a signed-in person holding one of the view's roles.

A view names its roles per kind of request:
    read_roles   GET (default: every staff role)
    write_roles  POST, PUT, PATCH, DELETE (default: none but admin)
Admin passes everywhere. CORS preflights (OPTIONS) pass without a token: browsers never
send one with them. A person who still owes a password change or 2FA setup gets 403 with
that as the code, except on the addresses that let them do it (`allow_pending = True`).
Addresses about oneself (me, own password, own 2FA) set `any_role = True`: open to anyone
signed in, even with no role left.
Record-level state scope is checked where the record is known (pap/staff/edits.py).
"""

from __future__ import annotations

from typing import Any

from rest_framework.permissions import SAFE_METHODS, BasePermission

from pap.accounts.constants import PENDING_MESSAGES
from pap.accounts.principal import StaffPrincipal
from pap.shared.constants import STAFF_ROLES
from pap.util.response import ApiError


def roles_for(view: Any, method: str) -> tuple[str, ...]:
    if method in SAFE_METHODS:
        return tuple(getattr(view, "read_roles", STAFF_ROLES))
    return tuple(getattr(view, "write_roles", ()))


class StaffOnly(BasePermission):  # type: ignore[misc]
    def has_permission(self, request: Any, view: Any) -> bool:
        if request.method == "OPTIONS":
            return True
        user = request.user
        if not isinstance(user, StaffPrincipal):
            return False  # 401 with WWW-Authenticate (no or bad token)
        pending = user.pending
        if pending and not getattr(view, "allow_pending", False):
            raise ApiError(403, pending[0], PENDING_MESSAGES[pending[0]])
        if getattr(view, "any_role", False):
            return True  # about oneself: open to anyone signed in, with or without roles
        roles = roles_for(view, request.method)
        if not user.has_role(roles):
            needed = ", ".join(roles) if roles else "admin"
            raise ApiError(
                403,
                "role_required",
                f"This needs one of these roles: {needed}.",
                {"roles": list(roles) or ["admin"]},
            )
        return True
