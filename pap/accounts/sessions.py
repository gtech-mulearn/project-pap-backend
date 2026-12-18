"""Sessions and tokens (djangorestframework-simplejwt).

A sign-in opens one user_session row. The tokens carry only the account (`user_id`) and the
session (`sid`):
- access token: 10 minutes (PAP_ACCESS_TOKEN_MINUTES), sent as `Authorization: Bearer`;
- refresh token: lives until the session ends (12 hours from sign-in, PAP_SESSION_HOURS;
  refreshing never extends it), kept in an httpOnly cookie, and replaced on every refresh.
  The session remembers which refresh token may be used next; an older one coming back means
  it was copied, so the whole session is closed (refresh_reused).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from django.conf import settings
from django.utils import timezone
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

from pap.accounts import db
from pap.accounts.constants import REVOKE_REUSED
from pap.util.response import ApiError

SESSION_ENDED = "Your session has ended. Sign in again."


@dataclass(frozen=True)
class Tokens:
    access: str
    access_expires_at: datetime
    refresh: str
    session_id: UUID
    session_expires_at: datetime

    def describe(self) -> dict[str, Any]:
        """What the client may see (the refresh token goes only in the cookie)."""
        return {
            "access": self.access,
            "token_type": "Bearer",
            "access_expires_at": self.access_expires_at.isoformat(),
            "session_expires_at": self.session_expires_at.isoformat(),
        }


def _epoch(moment: datetime) -> int:
    return int(moment.timestamp())


def _pair(user_id: UUID, session_id: UUID, session_expires: datetime) -> tuple[RefreshToken, Any]:
    refresh = RefreshToken()
    refresh["user_id"] = str(user_id)
    refresh["sid"] = str(session_id)
    refresh["exp"] = _epoch(session_expires)  # never outlives the session
    access = refresh.access_token
    access_expires = min(
        timezone.now() + timedelta(minutes=settings.ACCESS_TOKEN_MINUTES), session_expires
    )
    access["exp"] = _epoch(access_expires)
    return refresh, access


def _tokens(refresh: RefreshToken, access: Any, session_id: UUID, expires: datetime) -> Tokens:
    return Tokens(
        access=str(access),
        access_expires_at=datetime.fromtimestamp(int(access["exp"]), tz=expires.tzinfo),
        refresh=str(refresh),
        session_id=session_id,
        session_expires_at=expires,
    )


def open_session(cur: Any, user_id: UUID, *, mfa_passed: bool) -> Tokens:
    """A new session for a person who has just proved who they are."""
    expires = timezone.now() + timedelta(hours=settings.SESSION_HOURS)
    cur.execute(
        "INSERT INTO user_session (user_id, refresh_jti, mfa_passed, expires_at) "
        "VALUES (%s, %s, %s, %s) RETURNING id",
        (str(user_id), "pending", mfa_passed, expires),
    )
    session_id = UUID(str(cur.fetchone()[0]))
    refresh, access = _pair(user_id, session_id, expires)
    cur.execute(
        "UPDATE user_session SET refresh_jti = %s WHERE id = %s",
        (str(refresh["jti"]), str(session_id)),
    )
    return _tokens(refresh, access, session_id, expires)


def _decode_refresh(raw: str) -> tuple[UUID, UUID, str]:
    try:
        token = RefreshToken(raw)  # type: ignore[arg-type]
        return UUID(str(token["user_id"])), UUID(str(token["sid"])), str(token["jti"])
    except (TokenError, KeyError, ValueError) as exc:
        raise ApiError(401, "session_ended", SESSION_ENDED) from exc


def rotate(raw: str) -> tuple[UUID, Tokens]:
    """Swap a refresh token for a new pair. A replayed (already swapped) token closes the
    session. Returns the account and the new tokens."""
    user_id, session_id, jti = _decode_refresh(raw)
    outcome: str | None = None
    tokens: Tokens | None = None
    with db.cursor(acting=user_id) as cur:
        cur.execute(
            "SELECT s.refresh_jti, s.expires_at, s.revoked_at IS NULL AND s.expires_at > now() "
            'AND u.is_active FROM user_session s JOIN "user" u ON u.id = s.user_id '
            "WHERE s.id = %s AND s.user_id = %s FOR UPDATE OF s",
            (str(session_id), str(user_id)),
        )
        row = cur.fetchone()
        if row is None or not row[2]:
            outcome = "ended"
        elif row[0] != jti:
            revoke(cur, session_id, REVOKE_REUSED)
            db.event(cur, "refresh_reused", user_id, details={"session": str(session_id)})
            outcome = "reused"
        else:
            expires = row[1]
            refresh, access = _pair(user_id, session_id, expires)
            cur.execute(
                "UPDATE user_session SET refresh_jti = %s, last_refreshed_at = now() WHERE id = %s",
                (str(refresh["jti"]), str(session_id)),
            )
            tokens = _tokens(refresh, access, session_id, expires)
    if tokens is None:
        # Committed above: a reused token's session stays closed.
        raise ApiError(401, "session_ended", SESSION_ENDED, {"reason": outcome})
    return user_id, tokens


def session_of(raw: str) -> tuple[UUID, UUID] | None:
    """(account, session) named by a refresh token, or None (signing out never fails)."""
    try:
        user_id, session_id, _ = _decode_refresh(raw)
    except ApiError:
        return None
    return user_id, session_id


def revoke(cur: Any, session_id: UUID, reason: str) -> bool:
    cur.execute(
        "UPDATE user_session SET revoked_at = now(), revoke_reason = %s "
        "WHERE id = %s AND revoked_at IS NULL",
        (reason, str(session_id)),
    )
    return bool(cur.rowcount)


def revoke_all(cur: Any, user_id: UUID, reason: str, keep: UUID | None = None) -> int:
    """Close every open session of the account (except `keep`)."""
    cur.execute(
        "UPDATE user_session SET revoked_at = now(), revoke_reason = %s "
        "WHERE user_id = %s AND revoked_at IS NULL AND (%s::uuid IS NULL OR id <> %s::uuid)",
        (reason, str(user_id), str(keep) if keep else None, str(keep) if keep else None),
    )
    return int(cur.rowcount)


def validated_access(raw: str) -> AccessToken:
    """A signed, unexpired access token for this service, or 401."""
    try:
        return AccessToken(raw)  # type: ignore[arg-type]
    except TokenError as exc:
        raise ApiError(
            401, "token_invalid", "Your sign-in has expired or is not valid. Refresh or sign in."
        ) from exc
