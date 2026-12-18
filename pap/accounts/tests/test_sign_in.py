"""Signing in: password, lock, what a new account owes, and the 2FA step."""

from __future__ import annotations

import time
from typing import Any

import pyotp
import pytest
from django.core.cache import cache
from django.test import Client

from pap.accounts.constants import MAX_FAILED_ATTEMPTS
from pap.accounts.tests.staff import PASSWORD, make_user, one
from pap.util.emails import email_sha256

pytestmark = [pytest.mark.db, pytest.mark.django_db]

LOGIN = "/staff/v1/auth/login"
MFA = "/staff/v1/auth/login/mfa"
ME = "/staff/v1/auth/me"


def post(client: Client, path: str, body: dict[str, Any], **headers: Any) -> Any:
    return client.post(path, body, content_type="application/json", **headers)


def code_of(response: Any) -> str:
    return str(response.json()["error"]["code"])


def events(user_id: Any) -> list[str]:
    from django.db import connection

    with connection.cursor() as cur:
        cur.execute(
            "SELECT event_code FROM auth_event WHERE user_id = %s ORDER BY created_at, id",
            (str(user_id),),
        )
        return [r[0] for r in cur.fetchall()]


# ---------------------------------------------------------------- password step


def test_sign_in_by_username_or_email(client: Client) -> None:
    user = make_user("asha.k", (("checker", "kl"),), email="Asha.K@Example.org")
    for login in ("asha.k", "  ASHA.K ", "asha.k@example.org", "ASHA.K@EXAMPLE.ORG"):
        response = post(client, LOGIN, {"login": login, "password": PASSWORD})
        assert response.status_code == 200, (login, response.json())
        data = response.json()["data"]
        assert data["signed_in"] is True and data["token_type"] == "Bearer"
        assert "refresh" not in data  # only ever in the cookie
        assert data["user"]["username"] == "asha.k"
        assert data["user"]["roles"] == [{"role": "checker", "state": "kl", "district_id": None}]
        assert data["user"]["pending"] == []
        assert response["Cache-Control"] == "no-store"
    me = client.get(ME, HTTP_AUTHORIZATION=f"Bearer {data['access']}")
    assert me.status_code == 200 and me.json()["data"]["id"] == str(user)
    assert one('SELECT last_sign_in_at IS NOT NULL FROM "user" WHERE id = %s', (str(user),))[0]


def test_the_refresh_cookie_is_locked_down(client: Client) -> None:
    make_user("cookie.k", (("checker", "kl"),))
    response = post(client, LOGIN, {"login": "cookie.k", "password": PASSWORD})
    cookie = response.cookies["pap_refresh"]
    assert cookie["httponly"] is True
    assert cookie["path"] == "/staff/v1/auth/"
    assert cookie["samesite"] == "Strict"
    assert cookie["secure"] is True
    assert cookie["expires"]


def test_failures_say_the_same_thing(client: Client) -> None:
    """A wrong password, an unknown name, an inactive account: one answer, no hint."""
    user = make_user("bina.k", (("checker", "kl"),))
    gone = make_user("gone.k", (("checker", "kl"),))
    one('UPDATE "user" SET is_active = false WHERE id = %s RETURNING id', (str(gone),))
    answers = [
        post(client, LOGIN, {"login": "bina.k", "password": "wrong wrong wrong"}),
        post(client, LOGIN, {"login": "nobody.here", "password": PASSWORD}),
        post(client, LOGIN, {"login": "gone.k", "password": PASSWORD}),
        post(client, LOGIN, {"login": "nobody@example.org", "password": PASSWORD}),
    ]
    bodies = {(a.status_code, code_of(a), a.json()["error"]["message"]) for a in answers}
    assert len(bodies) == 1
    assert next(iter(bodies))[:2] == (401, "sign_in_failed")
    assert events(user) == ["sign_in_failed"]
    assert events(gone) == ["sign_in_failed"]
    assert one("SELECT count(*) FROM auth_event WHERE user_id IS NULL")[0] >= 2


@pytest.mark.parametrize(
    "body",
    [{}, {"login": "x"}, {"password": "x"}, {"login": 5, "password": "x"}, {"login": "x" * 400}],
)
def test_incomplete_requests(client: Client, body: dict[str, Any]) -> None:
    assert post(client, LOGIN, body).status_code == 400


def test_lock_after_repeated_failures(client: Client) -> None:
    user = make_user("chitra.k", (("checker", "kl"),))
    for _ in range(MAX_FAILED_ATTEMPTS):
        assert (
            post(client, LOGIN, {"login": "chitra.k", "password": "not it at all"}).status_code
            == 401
        )
    # Locked: even the right password fails now, with the same answer.
    locked = post(client, LOGIN, {"login": "chitra.k", "password": PASSWORD})
    assert locked.status_code == 401 and code_of(locked) == "sign_in_failed"
    assert "locked" in events(user)
    # The lock runs out.
    one(
        "UPDATE user_credential SET locked_until = now() - interval '1 second' "
        "WHERE user_id = %s RETURNING user_id",
        (str(user),),
    )
    assert post(client, LOGIN, {"login": "chitra.k", "password": PASSWORD}).status_code == 200
    assert one(
        "SELECT failed_attempts, locked_until FROM user_credential WHERE user_id = %s",
        (str(user),),
    ) == (0, None)


def test_a_success_resets_the_count(client: Client) -> None:
    user = make_user("devi.k", (("checker", "kl"),))
    for _ in range(MAX_FAILED_ATTEMPTS - 1):
        post(client, LOGIN, {"login": "devi.k", "password": "not it at all"})
    assert post(client, LOGIN, {"login": "devi.k", "password": PASSWORD}).status_code == 200
    post(client, LOGIN, {"login": "devi.k", "password": "not it at all"})
    assert post(client, LOGIN, {"login": "devi.k", "password": PASSWORD}).status_code == 200
    assert one("SELECT failed_attempts FROM user_credential WHERE user_id = %s", (str(user),)) == (
        0,
    )


def test_the_password_is_never_stored_plain(client: Client) -> None:
    user = make_user("esha.k", (("checker", "kl"),))
    stored = one("SELECT password_hash FROM user_credential WHERE user_id = %s", (str(user),))[0]
    assert stored.startswith("argon2$argon2id$") and PASSWORD not in stored


def test_an_older_hash_is_upgraded_at_sign_in(client: Client) -> None:
    from django.contrib.auth.hashers import make_password

    user = make_user("fida.k", (("checker", "kl"),))
    one(
        "UPDATE user_credential SET password_hash = %s WHERE user_id = %s RETURNING user_id",
        (make_password(PASSWORD, hasher="pbkdf2_sha256"), str(user)),
    )
    assert post(client, LOGIN, {"login": "fida.k", "password": PASSWORD}).status_code == 200
    stored = one("SELECT password_hash FROM user_credential WHERE user_id = %s", (str(user),))[0]
    assert stored.startswith("argon2$")


# ---------------------------------------------------------------- what a new account owes


def test_a_temporary_password_must_be_changed_first(client: Client) -> None:
    make_user("gita.k", (("checker", "kl"),), must_change=True)
    data = post(client, LOGIN, {"login": "gita.k", "password": PASSWORD}).json()["data"]
    assert data["user"]["pending"] == ["password_change_required"]
    auth = {"Authorization": f"Bearer {data['access']}"}
    blocked = client.get("/staff/v1/users", headers=auth)
    assert blocked.status_code == 403 and code_of(blocked) == "password_change_required"
    assert client.get(ME, headers=auth).status_code == 200
    same = post(
        client,
        "/staff/v1/auth/me/password",
        {"current_password": PASSWORD, "new_password": PASSWORD},
        headers=auth,
    )
    assert same.status_code == 400
    weak = post(
        client,
        "/staff/v1/auth/me/password",
        {"current_password": PASSWORD, "new_password": "password"},
        headers=auth,
    )
    assert weak.status_code == 400 and weak.json()["error"]["details"]["new_password"]
    wrong = post(
        client,
        "/staff/v1/auth/me/password",
        {"current_password": "not the one", "new_password": "A fresh pass for Gita 31"},
        headers=auth,
    )
    assert wrong.status_code == 403 and code_of(wrong) == "wrong_password"
    done = post(
        client,
        "/staff/v1/auth/me/password",
        {"current_password": PASSWORD, "new_password": "A fresh pass for Gita 31"},
        headers=auth,
    )
    assert done.status_code == 200, done.json()
    assert client.get(ME, headers=auth).json()["data"]["pending"] == []
    again = post(client, LOGIN, {"login": "gita.k", "password": "A fresh pass for Gita 31"})
    assert again.status_code == 200


def test_an_editor_must_set_up_2fa(client: Client) -> None:
    user = make_user("hari.k", (("editor", "kl"),))
    data = post(client, LOGIN, {"login": "hari.k", "password": PASSWORD}).json()["data"]
    assert data["user"]["pending"] == ["mfa_enrolment_required"]
    auth = {"Authorization": f"Bearer {data['access']}"}
    assert code_of(client.get("/staff/v1/users", headers=auth)) == "mfa_enrolment_required"
    confirm_first = post(client, "/staff/v1/auth/me/mfa/confirm", {"code": "123456"}, headers=auth)
    assert confirm_first.status_code == 409
    setup = post(client, "/staff/v1/auth/me/mfa/enrol", {}, headers=auth).json()["data"]
    assert setup["otpauth_uri"].startswith("otpauth://totp/")
    stored = one("SELECT totp_secret_enc FROM user_credential WHERE user_id = %s", (str(user),))[0]
    assert setup["secret"] not in stored  # encrypted at rest
    assert (
        post(client, "/staff/v1/auth/me/mfa/confirm", {"code": "000000"}, headers=auth).status_code
        == 400
    )
    totp = pyotp.TOTP(setup["secret"])
    done = post(client, "/staff/v1/auth/me/mfa/confirm", {"code": totp.now()}, headers=auth)
    assert done.status_code == 200, done.json()
    codes = done.json()["data"]["recovery_codes"]
    assert len(codes) == 10 and len(set(codes)) == 10
    hashes = one(
        "SELECT recovery_code_hashes FROM user_credential WHERE user_id = %s", (str(user),)
    )
    assert not set(codes) & set(hashes[0])
    assert client.get(ME, headers=auth).json()["data"]["pending"] == []
    assert post(client, "/staff/v1/auth/me/mfa/enrol", {}, headers=auth).status_code == 409


# ---------------------------------------------------------------- the 2FA step


def _password_step(client: Client, login: str) -> str:
    data = post(client, LOGIN, {"login": login, "password": PASSWORD}).json()["data"]
    assert data["signed_in"] is False and data["mfa_required"] is True
    assert "access" not in data
    return str(data["mfa_token"])


def test_2fa_code_after_the_password(client: Client) -> None:
    secret = pyotp.random_base32()
    make_user("indu.k", (("editor", "kl"),), totp_secret=secret)
    token = _password_step(client, "indu.k")
    bad = post(client, MFA, {"mfa_token": token, "code": "000000"})
    assert bad.status_code == 401 and code_of(bad) == "mfa_failed"
    good_code = pyotp.TOTP(secret).now()
    good = post(client, MFA, {"mfa_token": token, "code": good_code})
    assert good.status_code == 200, good.json()
    assert good.json()["data"]["user"]["pending"] == []
    assert client.get("/staff/v1/auth/me", headers=bearer_of(good)).status_code == 200
    # The same code is never accepted twice.
    replay = post(client, MFA, {"mfa_token": _password_step(client, "indu.k"), "code": good_code})
    assert replay.status_code == 401


def bearer_of(response: Any) -> dict[str, str]:
    return {"Authorization": f"Bearer {response.json()['data']['access']}"}


def test_wrong_2fa_codes_lock_the_account(client: Client) -> None:
    """The password step does not reset the count, so guessing codes ends in the lock."""
    secret = pyotp.random_base32()
    user = make_user("jaya.k", (("editor", "kl"),), totp_secret=secret)
    for _ in range(MAX_FAILED_ATTEMPTS):
        token = _password_step(client, "jaya.k")
        post(client, MFA, {"mfa_token": token, "code": "000000"})
    assert "locked" in events(user)
    cache.clear()  # the per-connection limit (10 a minute) is not what is tested here
    assert post(client, LOGIN, {"login": "jaya.k", "password": PASSWORD}).status_code == 401


def test_a_recovery_code_works_once(client: Client) -> None:
    from pap.accounts import mfa

    secret = pyotp.random_base32()
    user = make_user("kala.k", (("editor", "kl"),), totp_secret=secret)
    codes, hashes = mfa.new_recovery_codes()
    one(
        "UPDATE user_credential SET recovery_code_hashes = %s WHERE user_id = %s RETURNING 1",
        (hashes, str(user)),
    )
    first = post(client, MFA, {"mfa_token": _password_step(client, "kala.k"), "code": codes[3]})
    assert first.status_code == 200
    assert "recovery_code_used" in events(user)
    again = post(client, MFA, {"mfa_token": _password_step(client, "kala.k"), "code": codes[3]})
    assert again.status_code == 401
    assert (
        len(
            one(
                "SELECT recovery_code_hashes FROM user_credential WHERE user_id = %s", (str(user),)
            )[0]
        )
        == 9
    )


@pytest.mark.parametrize("token", ["", "garbage", "eyJ.not.signed"])
def test_a_bad_2fa_step_note(client: Client, token: str) -> None:
    answer = post(client, MFA, {"mfa_token": token, "code": "123456"})
    assert answer.status_code in (400, 401)


def test_an_expired_2fa_step_note(client: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    secret = pyotp.random_base32()
    make_user("lata.k", (("editor", "kl"),), totp_secret=secret)
    token = _password_step(client, "lata.k")
    later = time.time() + 6 * 60
    monkeypatch.setattr("django.core.signing.time.time", lambda: later)
    answer = post(client, MFA, {"mfa_token": token, "code": pyotp.TOTP(secret).now()})
    assert answer.status_code == 401 and code_of(answer) == "mfa_step_expired"


def test_deactivated_between_the_steps(client: Client) -> None:
    secret = pyotp.random_base32()
    user = make_user("mala.k", (("editor", "kl"),), totp_secret=secret)
    token = _password_step(client, "mala.k")
    one('UPDATE "user" SET is_active = false WHERE id = %s RETURNING id', (str(user),))
    answer = post(client, MFA, {"mfa_token": token, "code": pyotp.TOTP(secret).now()})
    assert answer.status_code == 401


def test_password_changed_between_the_steps(client: Client) -> None:
    secret = pyotp.random_base32()
    user = make_user("mini.k", (("editor", "kl"),), totp_secret=secret)
    token = _password_step(client, "mini.k")
    # An admin reset (or the person's own change) in the next five minutes.
    one(
        "UPDATE user_credential "
        "SET password_changed_at = password_changed_at + interval '1 second' "
        "WHERE user_id = %s RETURNING user_id",
        (str(user),),
    )
    answer = post(client, MFA, {"mfa_token": token, "code": pyotp.TOTP(secret).now()})
    assert answer.status_code == 401
    assert one("SELECT count(*) FROM user_session WHERE user_id = %s", (str(user),))[0] == 0


def test_email_is_matched_by_hash_only(client: Client) -> None:
    user = make_user("nila.k", (("checker", "kl"),), email="nila@example.org")
    row = one('SELECT row_to_json(u)::text FROM "user" u WHERE id = %s', (str(user),))[0]
    assert "nila@example.org" not in row and email_sha256("nila@example.org") in row


def test_sign_in_is_off_without_a_key(client: Client, settings: Any) -> None:
    settings.JWT_SIGNING_KEY = ""
    make_user("omana.k", (("checker", "kl"),))
    assert post(client, LOGIN, {"login": "omana.k", "password": PASSWORD}).status_code == 503
