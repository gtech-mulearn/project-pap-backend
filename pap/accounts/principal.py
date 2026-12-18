"""Who is signed in: the account, its open session and its roles, read on every request.

Nothing about the person's rights is trusted from the token: the token only names the
account and the session. Deactivating someone, revoking a role, closing a session or
changing a password therefore takes effect on the very next request.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from pap.accounts.constants import PENDING_MFA_ENROL, PENDING_MFA_SIGN_IN, PENDING_PASSWORD
from pap.shared.constants import NATIONAL_STATE, STAFF_ADMIN


@dataclass(frozen=True)
class Grant:
    """One live role grant: national (state None), one state, or one district of a state."""

    role: str
    state: str | None
    district: UUID | None
    grant_id: UUID

    @property
    def national(self) -> bool:
        return self.state is None


@dataclass(frozen=True)
class StaffPrincipal:
    """The signed-in staff member (request.user on staff addresses)."""

    id: UUID
    username: str
    display_name: str
    session_id: UUID
    mfa_passed: bool
    mfa_enrolled: bool
    must_change_password: bool
    grants: tuple[Grant, ...] = ()
    mfa_roles: frozenset[str] = field(default_factory=frozenset)

    # Django REST framework and Django read these.
    is_authenticated = True
    is_anonymous = False
    is_active = True

    @property
    def pk(self) -> UUID:
        return self.id

    @property
    def roles(self) -> frozenset[str]:
        return frozenset(g.role for g in self.grants)

    @property
    def is_admin(self) -> bool:
        return STAFF_ADMIN in self.roles

    @property
    def pending(self) -> tuple[str, ...]:
        """What must be done before anything else (empty when nothing)."""
        owed: list[str] = []
        if self.must_change_password:
            owed.append(PENDING_PASSWORD)
        if (self.mfa_roles or self.mfa_enrolled) and not self.mfa_passed:
            owed.append(PENDING_MFA_SIGN_IN if self.mfa_enrolled else PENDING_MFA_ENROL)
        return tuple(owed)

    def has_role(self, roles: tuple[str, ...]) -> bool:
        """Holds one of `roles` anywhere. Admin holds every role."""
        return self.is_admin or bool(self.roles & set(roles))

    def covers(self, state: str, roles: tuple[str, ...]) -> bool:
        """May act, through one of `roles`, on a record of `state`.

        Admin may act everywhere, a national grant covers every state, and a state grant
        covers that state. National records (state "in": parties, fronts) are open to every
        holder of the role, because only admin grants can be national. A district-only grant
        does not cover a whole state's records (district scopes are not enforced per record
        yet, so the user admin API grants states only)."""
        if self.is_admin:
            return True
        for g in self.grants:
            if g.role not in roles:
                continue
            if g.national or state == NATIONAL_STATE:
                return True
            if g.state == state and g.district is None:
                return True
        return False

    def describe(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "username": self.username,
            "display_name": self.display_name,
            "roles": [
                {"role": g.role, "state": g.state, "district_id": str(g.district or "") or None}
                for g in sorted(self.grants, key=lambda g: (g.role, g.state or ""))
            ],
            "mfa_enrolled": self.mfa_enrolled,
            "mfa_required": bool(self.mfa_roles),
            "pending": list(self.pending),
        }


# One query per request for the account and session, one for the roles.
_SESSION = (
    "SELECT u.id, u.username, u.display_name, s.id, s.mfa_passed, "
    "c.totp_confirmed_at IS NOT NULL, c.must_change_password "
    'FROM user_session s JOIN "user" u ON u.id = s.user_id '
    "JOIN user_credential c ON c.user_id = u.id "
    "WHERE s.id = %s AND s.user_id = %s AND s.revoked_at IS NULL AND s.expires_at > now() "
    "AND u.is_active AND u.account_kind_code = 'human'"
)
_GRANTS = (
    "SELECT r.code, l.state_code, l.district_id, r.requires_mfa, l.id "
    "FROM user_link_role l JOIN roles r ON r.id = l.role_id "
    "WHERE l.user_id = %s AND l.revoked_at IS NULL AND l.starts_at <= now() "
    "AND (l.expires_at IS NULL OR l.expires_at > now()) AND NOT r.is_service_role"
)


def grants(cur: Any, user_id: UUID) -> tuple[tuple[Grant, ...], frozenset[str]]:
    """The account's live grants and the roles among them that need 2FA."""
    cur.execute(_GRANTS, (str(user_id),))
    found: list[Grant] = []
    mfa: set[str] = set()
    for code, state, district, requires_mfa, grant_id in cur.fetchall():
        found.append(
            Grant(
                code,
                state,
                UUID(str(district)) if district else None,
                UUID(str(grant_id)),
            )
        )
        if requires_mfa:
            mfa.add(code)
    return tuple(found), frozenset(mfa)


def load(cur: Any, user_id: UUID, session_id: UUID) -> StaffPrincipal | None:
    """The signed-in person, or None when the session or the account is no longer valid."""
    cur.execute(_SESSION, (str(session_id), str(user_id)))
    row = cur.fetchone()
    if row is None:
        return None
    found, mfa_roles = grants(cur, user_id)
    return StaffPrincipal(
        id=UUID(str(row[0])),
        username=str(row[1] or ""),
        display_name=str(row[2]),
        session_id=UUID(str(row[3])),
        mfa_passed=bool(row[4]),
        mfa_enrolled=bool(row[5]),
        must_change_password=bool(row[6]),
        grants=found,
        mfa_roles=mfa_roles,
    )
