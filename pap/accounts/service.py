"""Sign-in steps: password, 2FA code, own password change, 2FA setup, signing out.

Every failure that must be remembered (a wrong password, a wrong code, a lock) is committed
before the error is raised, so rolling back the request never undoes the count.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any
from uuid import UUID

from django.core import signing
from django.utils import timezone

from pap.accounts import db, mfa, passwords, principal, sessions
from pap.accounts.constants import (
    LOCK_MINUTES,
    MAX_FAILED_ATTEMPTS,
    MFA_FAILED,
    MFA_STEP_SALT,
    MFA_STEP_SECONDS,
    REVOKE_EVERYWHERE,
    REVOKE_PASSWORD,
    REVOKE_SIGNED_OUT,
    SIGN_IN_FAILED,
)
from pap.accounts.principal import StaffPrincipal
from pap.util.emails import email_sha256, is_email
from pap.util.response import ApiError, bad_request


@dataclass
class SignIn:
    """The answer to a sign-in step: tokens, or a note to send with the 2FA code."""

    tokens: sessions.Tokens | None = None
    mfa_token: str | None = None
    user: dict[str, Any] = field(default_factory=dict)


def _failed() -> ApiError:
    return ApiError(401, "sign_in_failed", SIGN_IN_FAILED)


# The columns every step reads, locked for the rest of the transaction.
_ACCOUNT = (
    "SELECT u.id, u.is_active, c.password_hash, c.failed_attempts, "
    "c.locked_until IS NOT NULL AND c.locked_until > now(), c.totp_confirmed_at IS NOT NULL, "
    "c.totp_secret_enc, c.totp_last_step, c.recovery_code_hashes, c.password_changed_at "
    'FROM "user" u JOIN user_credential c ON c.user_id = u.id '
    "WHERE u.account_kind_code = 'human' AND "
)


@dataclass
class _Account:
    id: UUID
    active: bool
    password_hash: str
    failed: int
    locked: bool
    mfa_enrolled: bool
    secret_enc: str | None
    last_step: int | None
    recovery: list[str]
    password_changed: str


def _account(cur: Any, where: str, value: str) -> _Account | None:
    cur.execute(_ACCOUNT + where + " FOR UPDATE OF c", (value,))
    row = cur.fetchone()
    if row is None:
        return None
    return _Account(
        UUID(str(row[0])),
        bool(row[1]),
        str(row[2]),
        int(row[3]),
        bool(row[4]),
        bool(row[5]),
        row[6],
        row[7],
        list(row[8] or []),
        row[9].isoformat() if row[9] else "",
    )


def _find(cur: Any, login: str) -> _Account | None:
    """By username, or by email (compared as its hash; the address is never stored)."""
    if "@" in login:
        if not is_email(login):
            return None
        return _account(cur, "u.email_sha256 = %s", email_sha256(login))
    return _account(cur, "u.username = %s", login.strip().lower())


def _count_failure(cur: Any, account: _Account, code: str) -> None:
    """One more failure; the fifth in a row locks the account and starts the count again."""
    failed = account.failed + 1
    if failed >= MAX_FAILED_ATTEMPTS:
        cur.execute(
            "UPDATE user_credential SET failed_attempts = 0, locked_until = %s WHERE user_id = %s",
            (timezone.now() + timedelta(minutes=LOCK_MINUTES), str(account.id)),
        )
        db.event(cur, code, account.id)
        db.event(cur, "locked", account.id, details={"minutes": LOCK_MINUTES})
    else:
        cur.execute(
            "UPDATE user_credential SET failed_attempts = %s WHERE user_id = %s",
            (failed, str(account.id)),
        )
        db.event(cur, code, account.id)


def _signed_in(cur: Any, account: _Account, *, mfa_passed: bool) -> SignIn:
    cur.execute(
        "UPDATE user_credential SET failed_attempts = 0, locked_until = NULL WHERE user_id = %s",
        (str(account.id),),
    )
    cur.execute('UPDATE "user" SET last_sign_in_at = now() WHERE id = %s', (str(account.id),))
    tokens = sessions.open_session(cur, account.id, mfa_passed=mfa_passed)
    db.event(cur, "sign_in_ok", account.id, details={"mfa": mfa_passed})
    found = principal.load(cur, account.id, tokens.session_id)
    return SignIn(tokens=tokens, user=found.describe() if found else {})


def sign_in(login: object, password: object) -> SignIn:
    """Step 1. A good password gives tokens, or (2FA set up) a note for step 2."""
    if not isinstance(login, str) or not login.strip() or len(login) > 320:
        raise bad_request("Give your username or email in `login`.")
    if not isinstance(password, str) or not password:
        raise bad_request("Give your `password`.")
    result: SignIn | None = None
    with db.cursor() as cur:
        account = _find(cur, login)
        if account is None:
            passwords.check(password, None)  # same cost as a real check
            db.event(cur, "sign_in_failed", None, details={"reason": "unknown"})
        elif not account.active or account.locked:
            passwords.check(password, None)  # a locked account never tests a password
            db.event(
                cur,
                "sign_in_failed",
                account.id,
                details={"reason": "locked" if account.locked else "inactive"},
            )
        else:
            db.act_as(cur, account.id)
            if not passwords.check(password, account.password_hash):
                _count_failure(cur, account, "sign_in_failed")
            else:
                if passwords.needs_rehash(account.password_hash):
                    cur.execute(
                        "UPDATE user_credential SET password_hash = %s WHERE user_id = %s",
                        (passwords.hash_password(password), str(account.id)),
                    )
                if account.mfa_enrolled:
                    # The failure count is NOT reset here: wrong codes keep counting.
                    # Tied to this password: a change or an admin reset in the next
                    # five minutes voids the step.
                    note = {
                        "u": str(account.id),
                        "p": account.password_changed,
                        "n": secrets.token_hex(8),
                    }
                    result = SignIn(mfa_token=signing.dumps(note, salt=MFA_STEP_SALT))
                else:
                    result = _signed_in(cur, account, mfa_passed=False)
    if result is None:
        raise _failed()
    return result


def sign_in_mfa(mfa_token: object, code: object) -> SignIn:
    """Step 2: the authenticator code (or a recovery code) after a good password."""
    if not isinstance(mfa_token, str) or not mfa_token:
        raise bad_request("Send the `mfa_token` the password step gave.")
    try:
        note = signing.loads(mfa_token, salt=MFA_STEP_SALT, max_age=MFA_STEP_SECONDS)
        user_id = UUID(str(note["u"]))
        password_seen = str(note["p"])
    except (signing.BadSignature, KeyError, TypeError, ValueError) as exc:
        raise ApiError(
            401, "mfa_step_expired", "This step has expired. Sign in with your password again."
        ) from exc
    result: SignIn | None = None
    error = _failed()
    with db.cursor(acting=user_id) as cur:
        account = _account(cur, "u.id = %s", str(user_id))
        if (
            account is None
            or not account.active
            or account.locked
            or not account.mfa_enrolled
            or account.password_changed != password_seen
        ):
            db.event(cur, "mfa_failed", user_id, details={"reason": "not_allowed"})
        else:
            secret = mfa.decrypt(account.secret_enc) if account.secret_enc else None
            step = mfa.accept(secret, code, account.last_step) if secret else None
            if step is not None:
                cur.execute(
                    "UPDATE user_credential SET totp_last_step = %s WHERE user_id = %s",
                    (step, str(account.id)),
                )
                result = _signed_in(cur, account, mfa_passed=True)
            elif (
                not mfa.is_totp_shaped(code)
                and (left := mfa.use_recovery_code(code, account.recovery)) is not None
            ):
                cur.execute(
                    "UPDATE user_credential SET recovery_code_hashes = %s WHERE user_id = %s",
                    (left, str(account.id)),
                )
                db.event(cur, "recovery_code_used", account.id, details={"left": len(left)})
                result = _signed_in(cur, account, mfa_passed=True)
            else:
                _count_failure(cur, account, "mfa_failed")
                error = ApiError(401, "mfa_failed", MFA_FAILED)
    if result is None:
        raise error
    return result


def refresh(raw: str | None) -> SignIn:
    if not raw:
        raise ApiError(401, "session_ended", sessions.SESSION_ENDED)
    user_id, tokens = sessions.rotate(raw)
    with db.cursor() as cur:
        found = principal.load(cur, user_id, tokens.session_id)
    return SignIn(tokens=tokens, user=found.describe() if found else {})


def sign_out(user: StaffPrincipal | None, raw_refresh: str | None, everywhere: bool) -> int:
    """Close this session (named by the access token or the refresh cookie), or all of them."""
    target: tuple[UUID, UUID] | None = None
    if user is not None:
        target = (user.id, user.session_id)
    elif raw_refresh:
        target = sessions.session_of(raw_refresh)
    if target is None:
        return 0
    user_id, session_id = target
    with db.cursor(acting=user_id) as cur:
        if everywhere:
            closed = sessions.revoke_all(cur, user_id, REVOKE_EVERYWHERE)
        else:
            closed = int(sessions.revoke(cur, session_id, REVOKE_SIGNED_OUT))
        if closed:
            db.event(cur, "signed_out", user_id, user_id, {"everywhere": everywhere})
    return closed


def change_password(user: StaffPrincipal, current: object, new: object) -> dict[str, Any]:
    """Own password: the current one, then the new one. Other sessions are closed."""
    if not isinstance(current, str) or not current:
        raise bad_request("Give your `current_password`.")
    problems = passwords.problems(new, user.username, user.display_name)
    if problems:
        raise bad_request("The new password is not accepted.", {"new_password": problems})
    if not isinstance(new, str) or new == current:
        raise bad_request("The new password must differ from the current one.")
    error: ApiError | None = None
    closed = 0
    with db.cursor(acting=user.id) as cur:
        account = _account(cur, "u.id = %s", str(user.id))
        if account is None or account.locked:
            error = ApiError(403, "account_locked", "The account is locked; try again later.")
        elif not passwords.check(current, account.password_hash):
            _count_failure(cur, account, "sign_in_failed")
            error = ApiError(403, "wrong_password", "The current password is not right.")
        else:
            cur.execute(
                "UPDATE user_credential SET password_hash = %s, password_changed_at = now(), "
                "must_change_password = false, failed_attempts = 0 WHERE user_id = %s",
                (passwords.hash_password(new), str(user.id)),
            )
            closed = sessions.revoke_all(cur, user.id, REVOKE_PASSWORD, keep=user.session_id)
            db.event(cur, "password_changed", user.id, user.id)
    if error is not None:
        raise error
    return {"changed": True, "other_sessions_closed": closed}


def mfa_enrol(user: StaffPrincipal) -> dict[str, Any]:
    """Start 2FA setup: a new secret for the authenticator app (not on until confirmed)."""
    secret = mfa.new_secret()
    encrypted = mfa.encrypt(secret)
    with db.cursor(acting=user.id) as cur:
        cur.execute(
            "UPDATE user_credential SET totp_secret_enc = %s, totp_last_step = NULL "
            "WHERE user_id = %s AND totp_confirmed_at IS NULL",
            (encrypted, str(user.id)),
        )
        if not cur.rowcount:
            raise ApiError(
                409,
                "mfa_already_enrolled",
                "Two-step sign-in is already set up. An admin can reset it if the phone is lost.",
            )
    return {
        "secret": secret,
        "otpauth_uri": mfa.setup_uri(secret, user.username),
        "next": "Add it to your authenticator app, then POST a current code to "
        "/staff/v1/auth/me/mfa/confirm.",
    }


def mfa_confirm(user: StaffPrincipal, code: object) -> dict[str, Any]:
    """Finish 2FA setup with a current code. The recovery codes are shown this once."""
    error: ApiError | None = None
    codes: list[str] = []
    with db.cursor(acting=user.id) as cur:
        cur.execute(
            "SELECT totp_secret_enc, totp_confirmed_at IS NOT NULL FROM user_credential "
            "WHERE user_id = %s FOR UPDATE",
            (str(user.id),),
        )
        row = cur.fetchone()
        secret = mfa.decrypt(row[0]) if row and row[0] else None
        if row is not None and row[1]:
            error = ApiError(409, "mfa_already_enrolled", "Two-step sign-in is already set up.")
        elif secret is None:
            error = ApiError(409, "mfa_not_started", "Start with POST /staff/v1/auth/me/mfa/enrol.")
        elif (step := mfa.accept(secret, code, None)) is None:
            error = ApiError(400, "mfa_failed", MFA_FAILED)
        else:
            codes, hashes = mfa.new_recovery_codes()
            cur.execute(
                "UPDATE user_credential SET totp_confirmed_at = now(), totp_last_step = %s, "
                "recovery_code_hashes = %s WHERE user_id = %s",
                (step, hashes, str(user.id)),
            )
            # This session has now proved the second step.
            cur.execute(
                "UPDATE user_session SET mfa_passed = true WHERE id = %s", (str(user.session_id),)
            )
            db.event(cur, "mfa_enrolled", user.id, user.id)
    if error is not None:
        raise error
    return {
        "enrolled": True,
        "recovery_codes": codes,
        "note": "Keep these codes somewhere safe. Each works once if the phone is lost; "
        "they are not shown again.",
    }
