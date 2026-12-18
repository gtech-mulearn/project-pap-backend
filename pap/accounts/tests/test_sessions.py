"""Tokens and sessions: refresh rotation, replay, signing out, and changes that apply at once."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import jwt
import pytest
from django.conf import settings
from django.test import Client
from django.utils import timezone

from pap.accounts.tests.staff import PASSWORD, bearer, make_user, one, token_for

pytestmark = [pytest.mark.db, pytest.mark.django_db]

LOGIN = "/staff/v1/auth/login"
REFRESH = "/staff/v1/auth/refresh"
LOGOUT = "/staff/v1/auth/logout"
ME = "/staff/v1/auth/me"


def sign_in(client: Client, login: str) -> dict[str, Any]:
    response = client.post(
        LOGIN, {"login": login, "password": PASSWORD}, content_type="application/json"
    )
    assert response.status_code == 200, response.json()
    data: dict[str, Any] = response.json()["data"]
    return data


def auth(data: dict[str, Any]) -> dict[str, str]:
    return {"Authorization": f"Bearer {data['access']}"}


def test_refresh_rotates_and_a_replay_closes_the_session(client: Client) -> None:
    make_user("ravi.k", (("checker", "kl"),))
    first = sign_in(client, "ravi.k")
    old_cookie = client.cookies["pap_refresh"].value
    renewed = client.post(REFRESH)
    assert renewed.status_code == 200, renewed.json()
    new_cookie = renewed.cookies["pap_refresh"].value
    assert new_cookie != old_cookie
    assert renewed.json()["data"]["session_expires_at"] == first["session_expires_at"]
    assert client.get(ME, headers=auth(renewed.json()["data"])).status_code == 200

    # Someone replays the copied (already used) refresh token: the session closes for all.
    client.cookies["pap_refresh"] = old_cookie
    replay = client.post(REFRESH)
    assert replay.status_code == 401
    assert replay.json()["error"]["details"] == {"reason": "reused"}
    assert client.get(ME, headers=auth(renewed.json()["data"])).status_code == 401
    client.cookies["pap_refresh"] = new_cookie
    assert client.post(REFRESH).status_code == 401


def test_refresh_without_or_with_a_bad_cookie(client: Client) -> None:
    assert client.post(REFRESH).status_code == 401
    client.cookies["pap_refresh"] = "not-a-token"
    response = client.post(REFRESH)
    assert response.status_code == 401
    assert response.cookies["pap_refresh"].value == ""  # the dead cookie is cleared


def test_an_access_token_is_not_a_refresh_token(client: Client) -> None:
    make_user("sita.k", (("checker", "kl"),))
    data = sign_in(client, "sita.k")
    refresh = client.cookies["pap_refresh"].value
    assert client.get(ME, HTTP_AUTHORIZATION=f"Bearer {refresh}").status_code == 401
    client.cookies["pap_refresh"] = data["access"]
    assert client.post(REFRESH).status_code == 401


def test_sign_out_and_sign_out_everywhere(client: Client) -> None:
    user = make_user("tara.k", (("checker", "kl"),))
    other = token_for(user)
    data = sign_in(client, "tara.k")
    out = client.post(LOGOUT, headers=auth(data))
    assert out.status_code == 200 and out.json()["data"]["sessions_closed"] == 1
    assert out.cookies["pap_refresh"].value == ""
    assert client.get(ME, headers=auth(data)).status_code == 401
    assert client.get(ME, headers=bearer(other)).status_code == 200  # another device stays

    data = sign_in(client, "tara.k")
    everywhere = client.post(LOGOUT + "?everywhere=1", headers=auth(data))
    assert everywhere.json()["data"]["sessions_closed"] == 2
    assert client.get(ME, headers=bearer(other)).status_code == 401
    assert client.post(LOGOUT).status_code == 200  # nothing left: still fine


def test_sign_out_with_only_the_cookie(client: Client) -> None:
    make_user("uma.k", (("checker", "kl"),))
    data = sign_in(client, "uma.k")
    out = client.post(LOGOUT, HTTP_AUTHORIZATION="Bearer expired.or.broken")
    assert out.status_code == 200 and out.json()["data"]["sessions_closed"] == 1
    assert client.get(ME, headers=auth(data)).status_code == 401


def test_a_password_change_closes_the_other_sessions(client: Client) -> None:
    user = make_user("vani.k", (("checker", "kl"),))
    other = token_for(user)
    data = sign_in(client, "vani.k")
    changed = client.post(
        "/staff/v1/auth/me/password",
        {"current_password": PASSWORD, "new_password": "Another good pass for Vani"},
        content_type="application/json",
        headers=auth(data),
    )
    assert changed.json()["data"]["other_sessions_closed"] == 1
    assert client.get(ME, headers=auth(data)).status_code == 200
    assert client.get(ME, headers=bearer(other)).status_code == 401


def test_deactivation_and_role_changes_apply_at_once(client: Client) -> None:
    user = make_user("wafa.k", (("checker", "kl"),))
    tokens = token_for(user)
    assert client.get("/staff/v1/auth/me", headers=bearer(tokens)).json()["data"]["roles"]
    one(
        "UPDATE user_link_role SET revoked_at = now(), revoked_by = user_id "
        "WHERE user_id = %s RETURNING id",
        (str(user),),
    )
    assert client.get(ME, headers=bearer(tokens)).json()["data"]["roles"] == []
    one('UPDATE "user" SET is_active = false WHERE id = %s RETURNING id', (str(user),))
    answer = client.get(ME, headers=bearer(tokens))
    assert answer.status_code == 401 and answer.json()["error"]["code"] == "session_ended"


def _forge(payload: dict[str, Any], key: str | None = None) -> str:
    return jwt.encode(payload, key or settings.JWT_SIGNING_KEY, algorithm="HS256")


def test_forged_and_expired_access_tokens(client: Client) -> None:
    user = make_user("xena.k", (("checker", "kl"),))
    tokens = token_for(user)
    good = jwt.decode(tokens.access, options={"verify_signature": False})
    now = timezone.now()
    cases = {
        "other key": _forge(good, "some-other-key-that-is-long-enough-to-use-123"),
        "expired": _forge({**good, "exp": int((now - timedelta(seconds=1)).timestamp())}),
        "no session": _forge({k: v for k, v in good.items() if k != "sid"}),
        "other audience": _forge({**good, "aud": "someone-else"}),
        "unknown session": _forge({**good, "sid": "01a00000-0000-7000-8000-000000000000"}),
        "alg none": jwt.encode(good, None, algorithm="none"),  # type: ignore[arg-type]
    }
    for name, raw in cases.items():
        answer = client.get(ME, HTTP_AUTHORIZATION=f"Bearer {raw}")
        assert answer.status_code == 401, name
    assert client.get(ME, HTTP_AUTHORIZATION="Basic abc").status_code == 401
    assert client.get(ME, HTTP_AUTHORIZATION="Bearer").status_code == 401
    assert client.get(ME, headers=bearer(tokens)).status_code == 200


def test_a_revoked_session_ends(client: Client) -> None:
    user = make_user("yamuna.k", (("checker", "kl"),))
    tokens = token_for(user)
    one(
        "UPDATE user_session SET revoked_at = now(), revoke_reason = 'signed_out' "
        "WHERE id = %s RETURNING id",
        (str(tokens.session_id),),
    )
    assert client.get(ME, headers=bearer(tokens)).status_code == 401


def test_a_closed_session_never_reopens() -> None:
    from django.db import DatabaseError, transaction

    user = make_user("zara.k", (("checker", "kl"),))
    tokens = token_for(user)
    one(
        "UPDATE user_session SET revoked_at = now(), revoke_reason = 'signed_out' "
        "WHERE id = %s RETURNING id",
        (str(tokens.session_id),),
    )
    with pytest.raises(DatabaseError), transaction.atomic():
        one(
            "UPDATE user_session SET revoked_at = NULL, revoke_reason = NULL WHERE id = %s "
            "RETURNING id",
            (str(tokens.session_id),),
        )


def test_browsers_only_from_listed_origins(client: Client) -> None:
    make_user("abhi.k", (("checker", "kl"),))
    body = {"login": "abhi.k", "password": PASSWORD}
    listed = settings.AUTH_ALLOWED_ORIGINS[0]
    ok = client.post(LOGIN, body, content_type="application/json", HTTP_ORIGIN=listed)
    assert ok.status_code == 200
    assert ok["Access-Control-Allow-Origin"] == listed
    assert ok["Access-Control-Allow-Credentials"] == "true"
    evil = client.post(
        LOGIN, body, content_type="application/json", HTTP_ORIGIN="https://evil.example"
    )
    assert evil.status_code == 403 and "Access-Control-Allow-Origin" not in evil
    assert client.post(REFRESH, HTTP_ORIGIN="https://evil.example").status_code == 403
    preflight = client.options(LOGIN, HTTP_ORIGIN=listed)
    assert preflight.status_code == 204
    assert "Authorization" in preflight["Access-Control-Allow-Headers"]


def test_a_star_never_allows_credentials(client: Client, settings: Any) -> None:
    settings.AUTH_ALLOWED_ORIGINS = ["*"]
    make_user("bala.k", (("checker", "kl"),))
    answer = client.post(
        LOGIN,
        {"login": "bala.k", "password": PASSWORD},
        content_type="application/json",
        HTTP_ORIGIN="https://anyone.example",
    )
    assert answer.status_code == 403
