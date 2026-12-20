"""Staff accounts and role grants, managed by admins (and the first admin by create_admin).

Accounts are never deleted: they are deactivated (and can be reactivated), so every claim
they wrote keeps a real author. Grants are revoked, never deleted (user_link_role keeps the
history). The email is taken only to store its one-way hash (alter 0018): it is never
stored, logged or returned. Passwords set here are temporary: the person must choose their
own at the next sign-in.

Guards: nobody deactivates themselves or takes away their own admin role, and the last
active admin can never be deactivated or lose the role (one lock serialises these changes).
"""

from __future__ import annotations

import json
import re
from typing import Any
from uuid import UUID

from pap.accounts import db, passwords, sessions
from pap.accounts.constants import (
    REVOKE_DEACTIVATED,
    REVOKE_MFA_RESET,
    REVOKE_PASSWORD_RESET,
)
from pap.accounts.principal import StaffPrincipal
from pap.shared.constants import STAFF_ADMIN, STAFF_ROLES
from pap.util.emails import email_sha256, is_email
from pap.util.response import ApiError, bad_request, not_found

USERNAME = re.compile(r"[a-z][a-z0-9._-]{2,31}")
MAX_DISPLAY_NAME = 120
MAX_REASON = 500
ADMIN_LOCK = "pap.accounts.admins"

_USER_COLUMNS = (
    "u.id, u.username, u.display_name, u.is_active, u.created_at, u.last_sign_in_at, "
    "u.deactivated_at, u.email_sha256 IS NOT NULL, c.totp_confirmed_at IS NOT NULL, "
    "c.must_change_password, c.locked_until IS NOT NULL AND c.locked_until > now()"
)


# ---------------------------------------------------------------- checking what was sent


def _text(value: Any, what: str, limit: int, *, required: bool = True) -> str | None:
    if value is None and not required:
        return None
    if not isinstance(value, str) or not value.strip():
        raise bad_request(f"Give `{what}`.")
    tidy = " ".join(value.split())
    if len(tidy) > limit:
        raise bad_request(f"`{what}` is longer than {limit} characters.")
    return tidy


def _username(value: Any) -> str:
    if not isinstance(value, str) or not USERNAME.fullmatch(value.strip().lower()):
        raise bad_request(
            "`username` is 3 to 32 of a-z, 0-9, dot, underscore or hyphen, starting with a letter."
        )
    return value.strip().lower()


def _email_hash(value: Any) -> str:
    if not isinstance(value, str) or not is_email(value):
        raise bad_request("Give one valid `email` (it is stored only as a one-way hash).")
    return email_sha256(value)


def _password(value: Any, username: str, display_name: str) -> str:
    problems = passwords.problems(value, username, display_name)
    if problems or not isinstance(value, str):
        raise bad_request("The password is not accepted.", {"password": problems})
    return value


def _reason(value: Any) -> dict[str, str] | None:
    text = _text(value, "reason", MAX_REASON, required=False)
    return {"en": text} if text else None


def _uuid(value: Any, what: str) -> UUID:
    try:
        return UUID(str(value))
    except ValueError as exc:
        raise not_found(what) from exc


# ---------------------------------------------------------------- reading


def _describe(cur: Any, row: tuple[Any, ...]) -> dict[str, Any]:
    user_id = row[0]
    cur.execute(
        "SELECT l.id, r.code, l.state_code, l.district_id, l.starts_at, l.expires_at, "
        "l.revoked_at, l.grant_reason FROM user_link_role l JOIN roles r ON r.id = l.role_id "
        "WHERE l.user_id = %s AND NOT r.is_service_role ORDER BY l.created_at",
        (str(user_id),),
    )
    grants = [
        {
            "id": str(g[0]),
            "role": g[1],
            "state": g[2],
            "district_id": str(g[3]) if g[3] else None,
            "starts_at": g[4].isoformat(),
            "expires_at": g[5].isoformat() if g[5] else None,
            "revoked_at": g[6].isoformat() if g[6] else None,
            "reason": json.loads(g[7]) if isinstance(g[7], str) else g[7],
        }
        for g in cur.fetchall()
    ]
    return {
        "id": str(user_id),
        "username": row[1],
        "display_name": row[2],
        "is_active": row[3],
        "created_at": row[4].isoformat(),
        "last_sign_in_at": row[5].isoformat() if row[5] else None,
        "deactivated_at": row[6].isoformat() if row[6] else None,
        "email_set": row[7],
        "mfa_enrolled": bool(row[8]),
        "must_change_password": bool(row[9]),
        "locked": bool(row[10]),
        "roles": [g for g in grants if g["revoked_at"] is None],
        "revoked_roles": [g for g in grants if g["revoked_at"] is not None],
    }


def _flag(params: Any, name: str) -> bool | None:
    raw = str(params.get(name) or "").strip().lower()
    if not raw:
        return None
    if raw in ("true", "1", "yes"):
        return True
    if raw in ("false", "0", "no"):
        return False
    raise bad_request(f"`{name}` is true or false")


def list_users(params: Any = None) -> dict[str, Any]:
    """Every staff account, active first; filters for the Staff accounts page (note A27):
    `q` (username or name), `role`, `state`, `active`, `locked`, `mfa`, paged."""
    params = params or {}
    with db.cursor() as cur:
        cur.execute(
            f'SELECT {_USER_COLUMNS} FROM "user" u '  # noqa: S608 - fixed columns
            "LEFT JOIN user_credential c ON c.user_id = u.id "
            "WHERE u.account_kind_code = 'human' ORDER BY u.is_active DESC, u.username, u.id"
        )
        rows = cur.fetchall()
        found = [_describe(cur, row) for row in rows]
    q = str(params.get("q") or "").strip().lower()
    if q:
        found = [u for u in found if q in f"{u['username']} {u['display_name'] or ''}".lower()]
    if role := params.get("role"):
        found = [u for u in found if any(g["role"] == role for g in u["roles"])]
    if state := params.get("state"):
        found = [u for u in found if any(g["state"] in (state, None) for g in u["roles"])]
    for name, key in (("active", "is_active"), ("locked", "locked"), ("mfa", "mfa_enrolled")):
        wanted = _flag(params, name)
        if wanted is not None:
            found = [u for u in found if bool(u[key]) == wanted]
    try:
        page = int(params.get("page") or 1)
        size = int(params.get("page_size") or 50)
    except (TypeError, ValueError) as exc:
        raise bad_request("`page` and `page_size` are whole numbers") from exc
    if page < 1 or not 1 <= size <= 200:
        raise bad_request("`page` is from 1 and `page_size` from 1 to 200")
    total = len(found)
    return {
        "total": total,
        "page": page,
        "page_size": size,
        "pages": max(1, -(-total // size)),
        "users": found[(page - 1) * size : page * size],
    }


def role_catalogue() -> dict[str, Any]:
    """The roles an admin can grant, with what each allows, and the states a grant can cover
    (by name), for the Add account form (note N41)."""
    from pap.staff.labels import STATE_NAMES

    with db.cursor() as cur:
        cur.execute(
            "SELECT code, label, description, requires_mfa FROM roles "
            "WHERE NOT is_service_role ORDER BY array_position("
            "ARRAY['extractor','checker','editor','admin'], code), code"
        )
        roles = [
            {
                "code": code,
                "label": _map(label).get("en") or code.title(),
                "description": _map(description).get("en"),
                "requires_mfa": bool(mfa),
                "national": code == STAFF_ADMIN,  # only an admin grant may cover the nation
            }
            for code, label, description, mfa in cur.fetchall()
        ]
        cur.execute("SELECT state_code FROM state ORDER BY state_code")
        states = [
            {"code": code, "label": "National" if code == "in" else STATE_NAMES.get(code, code)}
            for (code,) in cur.fetchall()
        ]
    return {"roles": roles, "states": states}


def _map(value: Any) -> dict[str, str]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return {"en": value}
    return value if isinstance(value, dict) else {}


def account_history(user_id: Any, params: Any = None) -> dict[str, Any]:
    """What happened to one account and who did it (note N41): sign-in events about it and
    every admin change, newest first. No address, browser or email is ever kept."""
    uid = _uuid(user_id, "staff account")
    params = params or {}
    with db.cursor() as cur:
        _row(cur, uid)
        cur.execute(
            "SELECT e.created_at, e.event_code, a.username, a.account_kind_code, e.details "
            'FROM auth_event e LEFT JOIN "user" a ON a.id = e.actor_id '
            "WHERE e.user_id = %s ORDER BY e.created_at DESC, e.id DESC LIMIT 500",
            (str(uid),),
        )
        events = [
            {
                "at": at.isoformat(),
                "event": code,
                "label": code.replace("_", " ").capitalize(),
                "by": None if who is None else (who if kind == "human" else "system"),
                "details": details if isinstance(details, dict) else _map(details),
            }
            for at, code, who, kind, details in cur.fetchall()
        ]
    try:
        page = int(params.get("page") or 1)
        size = int(params.get("page_size") or 50)
    except (TypeError, ValueError) as exc:
        raise bad_request("`page` and `page_size` are whole numbers") from exc
    if page < 1 or not 1 <= size <= 200:
        raise bad_request("`page` is from 1 and `page_size` from 1 to 200")
    return {
        "id": str(uid),
        "total": len(events),
        "page": page,
        "page_size": size,
        "events": events[(page - 1) * size : page * size],
    }


def _row(cur: Any, user_id: UUID, *, lock: bool = False) -> tuple[Any, ...]:
    cur.execute(
        f'SELECT {_USER_COLUMNS} FROM "user" u '  # noqa: S608 - fixed columns
        "LEFT JOIN user_credential c ON c.user_id = u.id "
        "WHERE u.id = %s AND u.account_kind_code = 'human'" + (" FOR UPDATE OF u" if lock else ""),
        (str(user_id),),
    )
    row = cur.fetchone()
    if row is None:
        raise not_found("staff account")
    return tuple(row)


def get_user(user_id: Any) -> dict[str, Any]:
    uid = _uuid(user_id, "staff account")
    with db.cursor() as cur:
        return _describe(cur, _row(cur, uid))


# ---------------------------------------------------------------- admins


def _lock_admins(cur: Any) -> None:
    cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (ADMIN_LOCK,))


def _is_admin(cur: Any, user_id: UUID) -> bool:
    cur.execute(
        "SELECT 1 FROM user_link_role l JOIN roles r ON r.id = l.role_id "
        "WHERE l.user_id = %s AND r.code = %s AND l.revoked_at IS NULL "
        "AND l.starts_at <= now() AND (l.expires_at IS NULL OR l.expires_at > now())",
        (str(user_id), STAFF_ADMIN),
    )
    return cur.fetchone() is not None


def _other_active_admins(cur: Any, user_id: UUID) -> int:
    cur.execute(
        "SELECT count(DISTINCT u.id) FROM user_link_role l JOIN roles r ON r.id = l.role_id "
        'JOIN "user" u ON u.id = l.user_id '
        "WHERE r.code = %s AND l.revoked_at IS NULL AND l.starts_at <= now() "
        "AND (l.expires_at IS NULL OR l.expires_at > now()) AND u.is_active AND u.id <> %s",
        (STAFF_ADMIN, str(user_id)),
    )
    return int(cur.fetchone()[0])


def _guard_admin_loss(cur: Any, actor: StaffPrincipal, user_id: UUID, what: str) -> None:
    """Refuse to leave the platform without an active admin, or an admin without themselves."""
    _lock_admins(cur)
    if user_id == actor.id:
        raise ApiError(409, "not_on_yourself", f"You cannot {what} yourself; ask another admin.")
    if _is_admin(cur, user_id) and _other_active_admins(cur, user_id) == 0:
        raise ApiError(409, "last_admin", f"This is the last active admin: cannot {what}.")


# ---------------------------------------------------------------- grants


def _grant(
    cur: Any, actor_id: UUID, user_id: UUID, role: Any, state: Any, reason: Any
) -> dict[str, Any]:
    if role not in STAFF_ROLES:
        raise bad_request(f"`role` is one of: {', '.join(STAFF_ROLES)}.")
    if state is not None:
        if not isinstance(state, str):
            raise bad_request("`state` is a state code such as 'kl'.")
        cur.execute("SELECT 1 FROM state WHERE state_code = %s", (state,))
        if cur.fetchone() is None:
            raise bad_request(f"`state` {state!r} is not a known state code.")
    elif role != STAFF_ADMIN:
        raise bad_request("Give the `state` this role covers (only admin is national).")
    cur.execute("SELECT id FROM roles WHERE code = %s AND NOT is_service_role", (role,))
    found = cur.fetchone()
    if found is None:
        raise ApiError(503, "unavailable", "Roles are missing: run database/seeds/bootstrap.sql.")
    cur.execute(
        "SELECT 1 FROM user_link_role WHERE user_id = %s AND role_id = %s "
        "AND state_code IS NOT DISTINCT FROM %s AND district_id IS NULL AND revoked_at IS NULL",
        (str(user_id), str(found[0]), state),
    )
    if cur.fetchone() is not None:
        raise ApiError(409, "already_granted", "This person already holds this role there.")
    reason_map = _reason(reason)
    cur.execute(
        "INSERT INTO user_link_role (user_id, role_id, state_code, grant_reason) "
        "VALUES (%s, %s, %s, %s) RETURNING id",
        (str(user_id), str(found[0]), state, json.dumps(reason_map) if reason_map else None),
    )
    grant_id = str(cur.fetchone()[0])
    db.event(
        cur, "role_granted", user_id, actor_id, {"role": role, "state": state, "grant": grant_id}
    )
    return {"id": grant_id, "role": role, "state": state}


def _grants_from(value: Any) -> list[dict[str, Any]]:
    if value is None:
        return []
    if not isinstance(value, list) or any(not isinstance(g, dict) for g in value):
        raise bad_request("`roles` is a list of {role, state}.")
    return value


# ---------------------------------------------------------------- creating


def _insert_account(
    cur: Any,
    actor_id: UUID,
    username: str,
    display_name: str,
    email_hash: str,
    password: str,
) -> UUID:
    cur.execute(
        'SELECT 1 FROM "user" WHERE username = %s OR email_sha256 = %s', (username, email_hash)
    )
    if cur.fetchone() is not None:
        raise ApiError(
            409, "account_exists", "An account with this username or email already exists."
        )
    cur.execute("SELECT pap_uuidv7()")
    user_id = UUID(str(cur.fetchone()[0]))
    cur.execute(
        'INSERT INTO "user" (id, account_kind_code, auth_issuer, auth_subject, display_name, '
        "username, email_sha256) VALUES (%s, 'human', 'pap', %s, %s, %s, %s)",
        (str(user_id), str(user_id), display_name, username, email_hash),
    )
    cur.execute(
        "INSERT INTO user_credential (user_id, password_hash, must_change_password) "
        "VALUES (%s, %s, true)",
        (str(user_id), passwords.hash_password(password)),
    )
    db.event(cur, "user_created", user_id, actor_id)
    return user_id


def create_user(actor: StaffPrincipal, body: Any) -> dict[str, Any]:
    """POST /staff/v1/users {username, display_name, email, password, roles: [{role, state}]}"""
    if not isinstance(body, dict):
        raise bad_request("Send a JSON object.")
    unknown = sorted(set(body) - {"username", "display_name", "email", "password", "roles"})
    if unknown:
        raise bad_request(f"Unknown keys: {', '.join(unknown)}.")
    username = _username(body.get("username"))
    display_name = str(_text(body.get("display_name"), "display_name", MAX_DISPLAY_NAME))
    email_hash = _email_hash(body.get("email"))
    password = _password(body.get("password"), username, display_name)
    grants = _grants_from(body.get("roles"))
    with db.cursor(acting=actor.id) as cur:
        user_id = _insert_account(cur, actor.id, username, display_name, email_hash, password)
        for g in grants:
            _grant(cur, actor.id, user_id, g.get("role"), g.get("state"), g.get("reason"))
        return _describe(cur, _row(cur, user_id))


def create_first_admin(
    cur: Any, username: str, display_name: str, email: str, password: str
) -> UUID:
    """The database manager's admin (manage.py create_admin), recorded as the system account."""
    system = db.service_account(cur, "system")
    db.act_as(cur, system)
    username = _username(username)
    display_name = str(_text(display_name, "display_name", MAX_DISPLAY_NAME))
    user_id = _insert_account(
        cur,
        system,
        username,
        display_name,
        _email_hash(email),
        _password(password, username, display_name),
    )
    _grant(cur, system, user_id, STAFF_ADMIN, None, "First admin, created by the database manager.")
    return user_id


# ---------------------------------------------------------------- changing


def update_user(actor: StaffPrincipal, user_id: Any, body: Any) -> dict[str, Any]:
    """PATCH: `display_name` and/or `email` (a new email replaces the stored hash)."""
    uid = _uuid(user_id, "staff account")
    if not isinstance(body, dict) or not body:
        raise bad_request("Send `display_name` and/or `email`.")
    unknown = sorted(set(body) - {"display_name", "email"})
    if unknown:
        raise bad_request(f"Unknown keys: {', '.join(unknown)} (username cannot change).")
    with db.cursor(acting=actor.id) as cur:
        _row(cur, uid, lock=True)
        changed = []
        if "display_name" in body:
            name = _text(body["display_name"], "display_name", MAX_DISPLAY_NAME)
            cur.execute('UPDATE "user" SET display_name = %s WHERE id = %s', (name, str(uid)))
            changed.append("display_name")
        if "email" in body:
            email_hash = _email_hash(body["email"])
            cur.execute(
                'SELECT 1 FROM "user" WHERE email_sha256 = %s AND id <> %s', (email_hash, str(uid))
            )
            if cur.fetchone() is not None:
                raise ApiError(409, "account_exists", "Another account has this email.")
            cur.execute('UPDATE "user" SET email_sha256 = %s WHERE id = %s', (email_hash, str(uid)))
            changed.append("email")
        db.event(cur, "user_updated", uid, actor.id, {"fields": changed})
        return _describe(cur, _row(cur, uid))


def set_active(actor: StaffPrincipal, user_id: Any, active: bool, body: Any) -> dict[str, Any]:
    """Deactivate (every session closes at once) or reactivate an account."""
    uid = _uuid(user_id, "staff account")
    reason = _reason(body.get("reason") if isinstance(body, dict) else None)
    with db.cursor(acting=actor.id) as cur:
        row = _row(cur, uid, lock=True)
        if not active:
            _guard_admin_loss(cur, actor, uid, "deactivate")
        if bool(row[3]) != active:
            cur.execute(
                'UPDATE "user" SET is_active = %s, deactivated_at = CASE WHEN %s THEN NULL '
                "ELSE now() END WHERE id = %s",
                (active, active, str(uid)),
            )
            closed = 0 if active else sessions.revoke_all(cur, uid, REVOKE_DEACTIVATED)
            db.event(
                cur,
                "user_reactivated" if active else "user_deactivated",
                uid,
                actor.id,
                {"reason": reason, "sessions_closed": closed},
            )
        return _describe(cur, _row(cur, uid))


def reset_password(actor: StaffPrincipal, user_id: Any, body: Any) -> dict[str, Any]:
    """A new temporary password (to be changed at the next sign-in); unlocks the account and
    closes every session."""
    uid = _uuid(user_id, "staff account")
    if not isinstance(body, dict):
        raise bad_request("Send {password}.")
    with db.cursor(acting=actor.id) as cur:
        row = _row(cur, uid, lock=True)
        password = _password(body.get("password"), str(row[1] or ""), str(row[2]))
        cur.execute(
            "UPDATE user_credential SET password_hash = %s, password_changed_at = now(), "
            "must_change_password = true, failed_attempts = 0, locked_until = NULL "
            "WHERE user_id = %s",
            (passwords.hash_password(password), str(uid)),
        )
        if not cur.rowcount:
            cur.execute(
                "INSERT INTO user_credential (user_id, password_hash, must_change_password) "
                "VALUES (%s, %s, true)",
                (str(uid), passwords.hash_password(password)),
            )
        closed = sessions.revoke_all(cur, uid, REVOKE_PASSWORD_RESET)
        db.event(cur, "password_reset_by_admin", uid, actor.id, {"sessions_closed": closed})
        return _describe(cur, _row(cur, uid))


def unlock(actor: StaffPrincipal, user_id: Any) -> dict[str, Any]:
    uid = _uuid(user_id, "staff account")
    with db.cursor(acting=actor.id) as cur:
        _row(cur, uid, lock=True)
        cur.execute(
            "UPDATE user_credential SET failed_attempts = 0, locked_until = NULL "
            "WHERE user_id = %s",
            (str(uid),),
        )
        db.event(cur, "user_updated", uid, actor.id, {"fields": ["unlocked"]})
        return _describe(cur, _row(cur, uid))


def reset_mfa(actor: StaffPrincipal, user_id: Any) -> dict[str, Any]:
    """Turn 2FA off (lost phone). The person sets it up again at the next sign-in."""
    uid = _uuid(user_id, "staff account")
    with db.cursor(acting=actor.id) as cur:
        _row(cur, uid, lock=True)
        cur.execute(
            "UPDATE user_credential SET totp_secret_enc = NULL, totp_confirmed_at = NULL, "
            "totp_last_step = NULL, recovery_code_hashes = '{}' WHERE user_id = %s",
            (str(uid),),
        )
        closed = sessions.revoke_all(cur, uid, REVOKE_MFA_RESET)
        db.event(cur, "mfa_reset_by_admin", uid, actor.id, {"sessions_closed": closed})
        return _describe(cur, _row(cur, uid))


def grant_role(actor: StaffPrincipal, user_id: Any, body: Any) -> dict[str, Any]:
    """POST users/{id}/roles {role, state, reason}"""
    uid = _uuid(user_id, "staff account")
    if not isinstance(body, dict):
        raise bad_request("Send {role, state, reason}.")
    with db.cursor(acting=actor.id) as cur:
        row = _row(cur, uid, lock=True)
        if not row[3]:
            raise ApiError(409, "inactive", "Reactivate the account before granting roles.")
        _grant(cur, actor.id, uid, body.get("role"), body.get("state"), body.get("reason"))
        return _describe(cur, _row(cur, uid))


def revoke_role(actor: StaffPrincipal, user_id: Any, grant_id: Any, body: Any) -> dict[str, Any]:
    """DELETE users/{id}/roles/{grant id}: the grant is closed (kept in the history)."""
    uid = _uuid(user_id, "staff account")
    gid = _uuid(grant_id, "role grant")
    reason = _reason(body.get("reason") if isinstance(body, dict) else None)
    with db.cursor(acting=actor.id) as cur:
        _row(cur, uid, lock=True)
        cur.execute(
            "SELECT r.code, l.state_code FROM user_link_role l JOIN roles r ON r.id = l.role_id "
            "WHERE l.id = %s AND l.user_id = %s AND l.revoked_at IS NULL AND NOT r.is_service_role "
            "FOR UPDATE OF l",
            (str(gid), str(uid)),
        )
        found = cur.fetchone()
        if found is None:
            raise not_found("open role grant")
        if found[0] == STAFF_ADMIN:
            _guard_admin_loss(cur, actor, uid, "take away the admin role from")
        cur.execute(
            "UPDATE user_link_role SET revoked_at = now(), revoked_by = %s WHERE id = %s",
            (str(actor.id), str(gid)),
        )
        db.event(
            cur,
            "role_revoked",
            uid,
            actor.id,
            {"role": found[0], "state": found[1], "grant": str(gid), "reason": reason},
        )
        return _describe(cur, _row(cur, uid))
