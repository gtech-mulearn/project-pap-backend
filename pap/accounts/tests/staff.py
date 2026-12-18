"""Test helpers: make staff accounts and sign them in (synthetic names only)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from django.db import connection
from django.test import Client

from pap.accounts import db, mfa, sessions
from pap.accounts.passwords import hash_password

PASSWORD = "Long enough test pass 2031"


def make_user(
    username: str,
    roles: tuple[tuple[str, str | None], ...] = (("admin", None),),
    *,
    password: str = PASSWORD,
    must_change: bool = False,
    email: str | None = None,
    totp_secret: str | None = None,
) -> UUID:
    """A human account with a password, role grants and (optionally) 2FA turned on."""
    from pap.util.emails import email_sha256

    with connection.cursor() as cur:
        db.act_as(cur, db.service_account(cur, "system"))
        cur.execute("SELECT pap_uuidv7()")
        user_id = UUID(str(cur.fetchone()[0]))
        cur.execute(
            'INSERT INTO "user" (id, account_kind_code, auth_issuer, auth_subject, display_name, '
            "username, email_sha256) VALUES (%s, 'human', 'pap', %s, %s, %s, %s)",
            (
                str(user_id),
                str(user_id),
                username.replace(".", " ").title(),
                username,
                email_sha256(email) if email else None,
            ),
        )
        cur.execute(
            "INSERT INTO user_credential (user_id, password_hash, must_change_password, "
            "totp_secret_enc) VALUES (%s, %s, %s, %s)",
            (
                str(user_id),
                hash_password(password),
                must_change,
                mfa.encrypt(totp_secret) if totp_secret else None,
            ),
        )
        if totp_secret:
            cur.execute(
                "UPDATE user_credential SET totp_confirmed_at = now() WHERE user_id = %s",
                (str(user_id),),
            )
        for role, state in roles:
            cur.execute(
                "INSERT INTO user_link_role (user_id, role_id, state_code) "
                "SELECT %s, id, %s FROM roles WHERE code = %s",
                (str(user_id), state, role),
            )
    return user_id


def token_for(user_id: UUID, *, mfa_passed: bool = True) -> sessions.Tokens:
    """A fresh session's tokens, as if the person had just signed in (with 2FA)."""
    with connection.cursor() as cur:
        return sessions.open_session(cur, user_id, mfa_passed=mfa_passed)


def signed_in(user_id: UUID, *, mfa_passed: bool = True, **headers: Any) -> Client:
    tokens = token_for(user_id, mfa_passed=mfa_passed)
    return Client(HTTP_AUTHORIZATION=f"Bearer {tokens.access}", **headers)


def bearer(tokens: sessions.Tokens) -> dict[str, str]:
    return {"Authorization": f"Bearer {tokens.access}"}


def one(query: str, params: tuple[Any, ...] = ()) -> Any:
    with connection.cursor() as cur:
        cur.execute(query, params)
        return cur.fetchone()
