"""Admins manage staff accounts and roles; the database manager makes the first admin."""

from __future__ import annotations

import io
from typing import Any
from uuid import UUID

import pytest
from django.core.management import CommandError, call_command
from django.db import connection
from django.test import Client

from pap.accounts import principal, users
from pap.accounts.tests.staff import PASSWORD, bearer, make_user, one, signed_in, token_for
from pap.util.emails import email_sha256
from pap.util.response import ApiError

pytestmark = [pytest.mark.db, pytest.mark.django_db]

USERS = "/staff/v1/users"
NEW: dict[str, Any] = {
    "username": "new.editor",
    "display_name": "New Editor",
    "email": "New.Editor@Example.org",
    "password": "A starting pass 2031!",
    "roles": [{"role": "editor", "state": "kl", "reason": "Joins the Ernakulam desk."}],
}


def send(client: Client, method: str, path: str, body: Any = None) -> Any:
    return getattr(client, method)(path, body or {}, content_type="application/json")


@pytest.fixture
def admin() -> UUID:
    return make_user("main.admin")


@pytest.fixture
def as_admin(admin: UUID) -> Client:
    return signed_in(admin)


def test_only_admins_reach_user_admin(client: Client) -> None:
    assert client.get(USERS).status_code == 401
    for role in ("editor", "checker", "extractor"):
        person = make_user(f"just.{role}", ((role, "kl"),))
        answer = signed_in(person).get(USERS)
        assert answer.status_code == 403, role
        assert answer.json()["error"]["code"] == "role_required"


def test_create_an_account(as_admin: Client, admin: UUID) -> None:
    created = send(as_admin, "post", USERS, NEW)
    assert created.status_code == 201, created.json()
    data = created.json()["data"]
    assert data["username"] == "new.editor" and data["email_set"] is True
    assert data["must_change_password"] is True and data["mfa_enrolled"] is False
    assert [(g["role"], g["state"]) for g in data["roles"]] == [("editor", "kl")]
    assert "email" not in data and "password" not in data
    assert NEW["password"] not in str(data)
    # Never the email itself, anywhere it is written.
    row = one('SELECT row_to_json(u)::text FROM "user" u WHERE id = %s', (data["id"],))[0]
    assert "example.org" not in row.lower() and email_sha256(NEW["email"]) in row
    with connection.cursor() as cur:
        cur.execute("SELECT coalesce(details::text, '') FROM auth_event")
        assert not any("example.org" in r[0].lower() for r in cur.fetchall())
    assert one('SELECT created_by FROM "user" WHERE id = %s', (data["id"],))[0] == admin
    # The new person signs in with the temporary password and must change it.
    signed = Client().post(
        "/staff/v1/auth/login",
        {"login": "new.editor@example.org", "password": NEW["password"]},
        content_type="application/json",
    )
    assert signed.json()["data"]["user"]["pending"][0] == "password_change_required"


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"username": "x"}, "username"),
        ({"username": "Has Space"}, "username"),
        ({"username": "9starts.with.digit"}, "username"),
        ({"email": "not-an-email"}, "email"),
        ({"email": None}, "email"),
        ({"password": "short"}, "password"),
        ({"password": NEW["username"] + "2031"}, "password"),  # too like the username
        ({"display_name": ""}, "display_name"),
        ({"roles": [{"role": "editor"}]}, "state"),
        ({"roles": [{"role": "superuser", "state": "kl"}]}, "role"),
        ({"roles": [{"role": "importer", "state": "kl"}]}, "role"),
        ({"roles": [{"role": "editor", "state": "zz"}]}, "state"),
        ({"roles": "editor"}, "roles"),
        ({"phone": "9876543210"}, "Unknown"),
    ],
)
def test_refused_new_accounts(as_admin: Client, change: dict[str, Any], field: str) -> None:
    answer = send(as_admin, "post", USERS, {**NEW, **change})
    assert answer.status_code == 400, answer.json()
    error = answer.json()["error"]
    assert field in error["message"] or field in (error["details"] or {}), error
    assert one('SELECT count(*) FROM "user" WHERE username = %s', ("new.editor",))[0] == 0


def test_no_two_accounts_share_a_name_or_email(as_admin: Client) -> None:
    assert send(as_admin, "post", USERS, NEW).status_code == 201
    for clash in (
        {**NEW, "email": "other@example.org"},
        {**NEW, "username": "other.name", "email": "NEW.EDITOR@example.org"},
    ):
        answer = send(as_admin, "post", USERS, clash)
        assert answer.status_code == 409 and answer.json()["error"]["code"] == "account_exists"


def test_grant_and_revoke_roles(as_admin: Client, admin: UUID) -> None:
    person = make_user("role.person", (("checker", "kl"),))
    tokens = token_for(person, mfa_passed=False)  # a checker signs in without 2FA
    grant = send(as_admin, "post", f"{USERS}/{person}/roles", {"role": "editor", "state": "kl"})
    assert grant.status_code == 201
    again = send(as_admin, "post", f"{USERS}/{person}/roles", {"role": "editor", "state": "kl"})
    assert again.status_code == 409
    editor = next(g for g in grant.json()["data"]["roles"] if g["role"] == "editor")
    # The new editor role needs 2FA: the open session owes it now.
    me = Client().get("/staff/v1/auth/me", headers=bearer(tokens)).json()["data"]
    assert me["pending"] == ["mfa_enrolment_required"]
    gone = send(as_admin, "delete", f"{USERS}/{person}/roles/{editor['id']}", {"reason": "Moved"})
    assert gone.status_code == 200
    data = gone.json()["data"]
    assert [g["role"] for g in data["roles"]] == ["checker"]
    assert [g["role"] for g in data["revoked_roles"]] == ["editor"]
    assert send(as_admin, "delete", f"{USERS}/{person}/roles/{editor['id']}").status_code == 404
    # Granted again later: the history keeps both.
    assert (
        send(
            as_admin, "post", f"{USERS}/{person}/roles", {"role": "editor", "state": "kl"}
        ).status_code
        == 201
    )


def test_admins_cannot_lock_themselves_out(as_admin: Client, admin: UUID) -> None:
    mine = one(
        "SELECT l.id FROM user_link_role l JOIN roles r ON r.id = l.role_id "
        "WHERE l.user_id = %s AND r.code = 'admin'",
        (str(admin),),
    )[0]
    revoke = send(as_admin, "delete", f"{USERS}/{admin}/roles/{mine}")
    assert revoke.status_code == 409 and revoke.json()["error"]["code"] == "not_on_yourself"
    off = send(as_admin, "post", f"{USERS}/{admin}/deactivate")
    assert off.status_code == 409 and off.json()["error"]["code"] == "not_on_yourself"


def test_the_last_admin_stays(admin: UUID) -> None:
    """Two admins remove each other at the same moment: the second one is refused."""
    second = make_user("second.admin")
    with connection.cursor() as cur:
        first_view = principal.load(cur, admin, token_for(admin).session_id)
        second_view = principal.load(cur, second, token_for(second).session_id)
    assert first_view and second_view
    users.set_active(first_view, second, False, {"reason": "Left the team"})
    # The second admin's request was already past its checks when the first one landed.
    with pytest.raises(ApiError) as refused:
        users.set_active(second_view, admin, False, {})
    assert refused.value.code == "last_admin"


def test_deactivate_and_reactivate(as_admin: Client) -> None:
    person = make_user("leaving.k", (("checker", "kl"),))
    tokens = token_for(person)
    off = send(as_admin, "post", f"{USERS}/{person}/deactivate", {"reason": "Left"})
    assert off.status_code == 200 and off.json()["data"]["is_active"] is False
    assert Client().get("/staff/v1/auth/me", headers=bearer(tokens)).status_code == 401
    login = Client().post(
        "/staff/v1/auth/login",
        {"login": "leaving.k", "password": PASSWORD},
        content_type="application/json",
    )
    assert login.status_code == 401
    grant = send(as_admin, "post", f"{USERS}/{person}/roles", {"role": "editor", "state": "kl"})
    assert grant.status_code == 409
    on = send(as_admin, "post", f"{USERS}/{person}/reactivate")
    assert on.json()["data"]["is_active"] is True


def test_reset_password_unlock_and_2fa(as_admin: Client) -> None:
    person = make_user("forgetful.k", (("editor", "kl"),), totp_secret="JBSWY3DPEHPK3PXP")
    tokens = token_for(person)
    weak = send(as_admin, "post", f"{USERS}/{person}/password", {"password": "short"})
    assert weak.status_code == 400
    reset = send(
        as_admin, "post", f"{USERS}/{person}/password", {"password": "Temporary pass 2031 x"}
    )
    assert reset.json()["data"]["must_change_password"] is True
    assert Client().get("/staff/v1/auth/me", headers=bearer(tokens)).status_code == 401
    one(
        "UPDATE user_credential SET locked_until = now() + interval '1 hour' "
        "WHERE user_id = %s RETURNING 1",
        (str(person),),
    )
    assert send(as_admin, "get", f"{USERS}/{person}").json()["data"]["locked"] is True
    assert send(as_admin, "post", f"{USERS}/{person}/unlock").json()["data"]["locked"] is False
    mfa = send(as_admin, "post", f"{USERS}/{person}/mfa/reset")
    assert mfa.json()["data"]["mfa_enrolled"] is False
    assert one(
        "SELECT totp_secret_enc, recovery_code_hashes FROM user_credential WHERE user_id = %s",
        (str(person),),
    ) == (None, [])


def test_edit_display_name_and_email(as_admin: Client) -> None:
    person = make_user("renamed.k", (("checker", "kl"),), email="old@example.org")
    make_user("taken.k", (("checker", "kl"),), email="taken@example.org")
    changed = send(
        as_admin,
        "patch",
        f"{USERS}/{person}",
        {"display_name": "  Renamed   Person ", "email": "new@example.org"},
    )
    assert changed.json()["data"]["display_name"] == "Renamed Person"
    assert one('SELECT email_sha256 FROM "user" WHERE id = %s', (str(person),))[0] == email_sha256(
        "new@example.org"
    )
    clash = send(as_admin, "patch", f"{USERS}/{person}", {"email": "taken@example.org"})
    assert clash.status_code == 409
    rename = send(as_admin, "patch", f"{USERS}/{person}", {"username": "other"})
    assert rename.status_code == 400
    assert send(as_admin, "get", f"{USERS}/01a00000-0000-7000-8000-000000000000").status_code == 404


def test_listing_shows_no_email(as_admin: Client) -> None:
    make_user("listed.k", (("checker", "kl"),), email="listed@example.org")
    listed = send(as_admin, "get", USERS).json()["data"]["users"]
    assert "listed.k" in [u["username"] for u in listed]
    assert "listed@example.org" not in str(listed)


# ---------------------------------------------------------------- manage.py create_admin


def test_create_admin_command(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO("The first admin pass 2031\n"))
    out = io.StringIO()
    call_command(
        "create_admin",
        username="First.Admin",
        display_name="First Admin",
        email="first@example.org",
        password_stdin=True,
        database="default",
        stdout=out,
    )
    assert "first.admin" in out.getvalue()
    row = one(
        "SELECT u.created_by = (SELECT id FROM \"user\" WHERE service_key = 'system'), "
        'l.state_code, c.must_change_password FROM "user" u '
        "JOIN user_credential c ON c.user_id = u.id "
        "JOIN user_link_role l ON l.user_id = u.id JOIN roles r ON r.id = l.role_id "
        "WHERE u.username = 'first.admin' AND r.code = 'admin'"
    )
    assert row == (True, None, True)
    monkeypatch.setattr("sys.stdin", io.StringIO("The first admin pass 2031\n"))
    with pytest.raises(CommandError, match="already exists"):
        call_command(
            "create_admin",
            username="first.admin",
            display_name="Again",
            email="other@example.org",
            password_stdin=True,
            database="default",
        )
    monkeypatch.setattr("sys.stdin", io.StringIO("weak\n"))
    with pytest.raises(CommandError, match="not accepted"):
        call_command(
            "create_admin",
            username="weak.admin",
            display_name="Weak",
            email="weak@example.org",
            password_stdin=True,
            database="default",
        )


# ---------------------------------------------------------------- the Staff accounts page (A27)


def test_the_account_list_filters_and_pages(as_admin: Client, admin: UUID) -> None:
    send(as_admin, "post", USERS, NEW)
    make_user("plain.checker", (("checker", "kl"),))
    everyone = as_admin.get(USERS).json()["data"]
    assert everyone["total"] == len(everyone["users"]) >= 3
    found = as_admin.get(USERS, {"q": "new.ed"}).json()["data"]
    assert [u["username"] for u in found["users"]] == ["new.editor"]
    checkers = as_admin.get(USERS, {"role": "checker"}).json()["data"]["users"]
    assert [u["username"] for u in checkers] == ["plain.checker"]
    paged = as_admin.get(USERS, {"page_size": "1"}).json()["data"]
    assert len(paged["users"]) == 1 and paged["pages"] == paged["total"]
    no_mfa = as_admin.get(USERS, {"mfa": "false"}).json()["data"]["users"]
    assert all(not u["mfa_enrolled"] for u in no_mfa)
    assert as_admin.get(USERS, {"active": "maybe"}).status_code == 400


def test_the_role_catalogue_names_roles_and_states(as_admin: Client) -> None:
    data = as_admin.get(f"{USERS}/roles").json()["data"]
    assert [r["code"] for r in data["roles"]] == ["extractor", "checker", "editor", "admin"]
    editor = next(r for r in data["roles"] if r["code"] == "editor")
    assert editor["description"] and editor["requires_mfa"] is True and editor["national"] is False
    assert {"code": "kl", "label": "Keralam"} in data["states"]
    assert {"code": "in", "label": "National"} in data["states"]


def test_previews_change_nothing_and_history_shows_who(as_admin: Client, admin: UUID) -> None:
    preview = as_admin.post(f"{USERS}?check=1", NEW, content_type="application/json")
    assert preview.status_code == 200, preview.json()
    assert preview.json()["data"]["saved"] is False
    assert as_admin.get(USERS, {"q": "new.editor"}).json()["data"]["users"] == []

    made = send(as_admin, "post", USERS, NEW).json()["data"]
    path = f"{USERS}/{made['id']}"
    off = as_admin.post(
        f"{path}/deactivate?check=1", {"reason": "Left"}, content_type="application/json"
    )
    assert off.status_code == 200 and off.json()["data"]["saved"] is False
    assert as_admin.get(path).json()["data"]["is_active"] is True
    last = as_admin.post(f"{USERS}/{admin}/deactivate?check=1", {"reason": "x"},
                         content_type="application/json")  # fmt: skip
    assert last.status_code == 409  # the guards answer in a preview too
    send(as_admin, "post", f"{path}/deactivate", {"reason": "Left the team."})
    history = as_admin.get(f"{path}/history").json()["data"]
    assert history["events"][0]["by"] == "main.admin"
    assert history["total"] >= 2
