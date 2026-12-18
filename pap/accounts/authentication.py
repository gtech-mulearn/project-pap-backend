"""`Authorization: Bearer <access token>` on staff addresses (djangorestframework-simplejwt).

The token's signature, issuer, audience and expiry are checked by simplejwt; then the
account and session are read from the database (pap/accounts/principal.py), so a closed
session, a deactivated account or a revoked role stops working at once.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from django.db import connections
from rest_framework_simplejwt.authentication import JWTAuthentication

from pap.accounts import db, principal, sessions
from pap.accounts.principal import StaffPrincipal
from pap.util.response import ApiError


class StaffJWTAuthentication(JWTAuthentication):
    www_authenticate_realm = "pap-staff"

    def authenticate(self, request: Any) -> tuple[StaffPrincipal, Any] | None:  # type: ignore[override]
        header = self.get_header(request)
        if header is None:
            return None
        raw = self.get_raw_token(header)
        if raw is None:
            raise ApiError(401, "token_invalid", "Send `Authorization: Bearer <access token>`.")
        alias = db.alias()  # 503 when sign-in is not set up here
        token = sessions.validated_access(raw.decode("ascii", "replace"))
        try:
            user_id = UUID(str(token["user_id"]))
            session_id = UUID(str(token["sid"]))
        except (KeyError, ValueError) as exc:
            raise ApiError(401, "token_invalid", "This token was not made for staff.") from exc
        with connections[alias].cursor() as cur:
            found = principal.load(cur, user_id, session_id)
        if found is None:
            raise ApiError(401, "session_ended", sessions.SESSION_ENDED)
        return found, token
