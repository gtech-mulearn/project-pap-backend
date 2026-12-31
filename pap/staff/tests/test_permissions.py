"""Who may do what on /staff/v1/: every route against the table, roles, and state scope.

A route added without an entry in MATRIX fails test_every_route_is_in_the_matrix, so the
table in pap/staff/permissions.py and the code cannot drift apart.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from django.db import connection
from django.test import Client, override_settings
from django.urls import URLPattern, URLResolver, reverse

from pap.accounts import db
from pap.accounts import urls as accounts_urls
from pap.accounts.permissions import StaffOnly, roles_for
from pap.accounts.principal import Grant, StaffPrincipal
from pap.accounts.tests.staff import make_user, one, signed_in
from pap.api.tests import pages
from pap.ingest.tests import collection_factory as factory
from pap.staff import permissions as allowed
from pap.staff import urls as staff_urls
from pap.staff.tests.test_edits import ON, REASON, person_id, send, url

pytestmark = [pytest.mark.db, pytest.mark.django_db]

R, E, V, U, A = allowed.READ, allowed.EDIT, allowed.VERIFY, allowed.UPLOAD, allowed.ADMIN_ONLY
SIGN_IN_STEPS = {"auth-login", "auth-login-mfa", "auth-refresh", "auth-logout"}
# The signed-in person's own routes (/auth/me...), read from pap/accounts/urls.py.
SELF = {str(p.name) for p in accounts_urls.urlpatterns if str(p.name).startswith("auth-me")}

# route name -> {method: roles}. Admin passes everywhere and is not listed.
MATRIX: dict[str, dict[str, tuple[str, ...]]] = {
    "collection-check": {"POST": U},
    "collection-upload": {"POST": U},
    "staff-live-sheets": {"GET": A},
    "staff-live-load": {"POST": A},
    "staff-live-imports": {"GET": A},
    "staff-live-import": {"GET": A},
    "staff-live-records": {"GET": A},
    "staff-live-report": {"GET": A},
    "staff-live-approve": {"POST": A},
    "staff-live-confirm": {"POST": A},
    "staff-kind-import-template": {"GET": R},
    "staff-kinds": {"GET": R},
    "staff-topics": {"GET": R, "POST": E},
    "staff-topic": {"PATCH": E},
    "staff-topic-organisations": {"POST": E},
    "staff-topic-organisation": {"DELETE": E},
    "staff-local-body-types": {"GET": R},
    "staff-local-body-type": {"PATCH": E},
    "staff-coverage": {"GET": R, "PUT": E},
    "staff-coverage-grid": {"GET": R},
    "staff-record-add": {"POST": E},
    "staff-record-contests-all-seats": {"POST": E},
    "staff-record-wards": {"POST": E},
    "staff-reports": {"GET": R},
    "staff-report": {"GET": R},
    "staff-report-action": {"POST": E},
    "staff-report-reply-send": {"POST": E},
    "staff-reader-action": {"POST": A},
    "staff-features": {"GET": R, "PATCH": A},
    "staff-map-settings": {"GET": R, "PATCH": A},
    "staff-map-uploads": {"GET": R, "POST": E},
    "staff-map-upload": {"GET": R},
    "staff-map-upload-shapes": {"GET": R},
    "staff-map-upload-action": {"POST": A},
    "staff-documents": {"POST": E},
    "staff-document-file": {"GET": R},
    "staff-options": {"GET": R},
    "staff-lists": {"GET": R},
    "staff-record-sections": {"GET": R},
    "staff-people": {"GET": R},
    "staff-person": {"GET": R},
    "staff-activity": {"GET": A},
    "staff-record-history": {"GET": R},
    "staff-record-cited-by": {"GET": R},
    "staff-overview": {"GET": R},
    "staff-search": {"GET": R},
    "staff-unverified": {"GET": R},
    "staff-merge-queue": {"GET": R},
    "staff-merge-queue-resolve": {"POST": E},
    "staff-merges": {"GET": R, "POST": E},
    "staff-merge-reverse": {"POST": E},
    "staff-rti-requests": {"GET": R, "POST": E},
    "staff-rti-request": {"PATCH": E},
    "staff-rti-replies": {"POST": E},
    "staff-rti-close": {"POST": E},
    "staff-kind-records": {"GET": R, "POST": E},
    "staff-kind-export": {"GET": R},
    "staff-kind-import": {"POST": E},
    **{
        f"staff-{n}": {"GET": R}
        for n in ("posts", "house-terms", "office-terms", "elections", "sources")
    },
    "staff-record-restore": {"POST": E},
    "staff-record-verify": {"POST": V},
    "staff-verify": {"POST": V},
    "staff-record-images": {"POST": E},
    "staff-record-boundaries": {"GET": R, "POST": E},
    "staff-record-external-ids": {"GET": R, "POST": E},
    "staff-record-observation-sources": {"GET": R, "POST": E},
    "staff-external-id-retire": {"POST": E},
    "staff-record-field": {"DELETE": E},
    "staff-record": {"GET": R, "PATCH": E, "PUT": E, "DELETE": E},
    "staff-users": {"GET": A, "POST": A},
    "staff-user": {"GET": A, "PATCH": A},
    "staff-user-action": {"POST": A},
    "staff-user-roles": {"POST": A},
    "staff-user-role": {"DELETE": A},
    "staff-user-role-catalogue": {"GET": A},
    "staff-user-history": {"GET": A},
    **{name: {"GET": R, "POST": R} for name in SELF},
}


def _routes(patterns: list[Any]) -> list[URLPattern]:
    found: list[URLPattern] = []
    for p in patterns:
        if isinstance(p, URLResolver):
            found.extend(_routes(p.url_patterns))
        else:
            found.append(p)
    return found


def test_every_route_is_in_the_matrix() -> None:
    seen = set()
    for route in _routes(staff_urls.urlpatterns):
        view = route.callback.view_class  # type: ignore[attr-defined]
        name = route.name
        seen.add(name)
        if name in SIGN_IN_STEPS:
            continue  # the sign-in steps themselves (no token yet)
        assert StaffOnly in view.permission_classes, f"{name} is not behind sign-in"
        assert name in MATRIX, f"{name}: add it to MATRIX and pap/staff/permissions.py"
        methods = [m.upper() for m in ("get", "post", "put", "patch", "delete") if hasattr(view, m)]
        for method in methods:
            expected = MATRIX[name].get(method)
            assert expected is not None, f"{name} {method} is not in MATRIX"
            assert roles_for(view, method) == expected, f"{name} {method}"
        assert getattr(view, "allow_pending", False) == (name in SELF), name
        assert getattr(view, "any_role", False) == (name in SELF), name
    assert set(MATRIX) <= seen


# ---------------------------------------------------------------- roles, end to end


def _state(code: str) -> None:
    """Another state (no partitions needed: nothing is written in it)."""
    with connection.cursor() as cur:
        db.act_as(cur, db.service_account(cur, "system"))
        cur.execute(
            "INSERT INTO entity (public_id, entity_type_code, state_code) "
            "VALUES (%s, 'state', %s) RETURNING id",
            (f"ocd-division/country:in/state:{code}", code),
        )
        cur.execute("INSERT INTO state (id, state_code) VALUES (%s, %s)", (cur.fetchone()[0], code))


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pages.load(tmp_path)
    pages.read_after_load(monkeypatch)


def person(role: str, state: str = "kl") -> tuple[UUID, Client]:
    user = make_user(f"{role}.{state}.k", ((role, state),))
    return user, signed_in(user)


def _rename(client: Client, pid: str, name: str) -> Any:
    return send(client, "patch", url(pid), {"values": {"name.en": name}, "reason": REASON})


@override_settings(**ON)
def test_without_sign_in_nothing_opens() -> None:
    anonymous = Client()
    for path in ("/staff/v1/kinds", "/staff/v1/unverified", "/staff/v1/users"):
        answer = anonymous.get(path)
        assert answer.status_code == 401, path
        assert answer.json()["error"]["code"] == "unauthorised"


@override_settings(**ON)
def test_an_editor_edits_in_their_state(loaded: None) -> None:
    editor_id, editor = person("editor")
    pid = person_id("Test Candidate One")
    answer = _rename(editor, pid, "Test Candidate Won")
    assert answer.status_code == 200, answer.json()
    author = one(
        "SELECT c.created_by FROM claim c JOIN entity e ON e.id = c.entity_id "
        "WHERE e.public_id = %s AND c.field_key = 'name.en' ORDER BY c.chain_seq DESC LIMIT 1",
        (pid,),
    )[0]
    assert author == editor_id  # recorded as the person, not a shared account


@override_settings(**ON)
def test_an_editor_of_another_state_cannot(loaded: None) -> None:
    _state("tn")
    _, outsider = person("editor", "tn")
    pid = person_id("Test Candidate One")
    answer = _rename(outsider, pid, "Test Candidate Won")
    assert answer.status_code == 403
    assert answer.json()["error"]["code"] == "out_of_scope"
    assert outsider.get(url(pid)).status_code == 200  # reading is not limited


@override_settings(**ON)
def test_checkers_verify_and_nobody_else_writes_what_they_may_not(loaded: None) -> None:
    pid = person_id("Test Candidate Two")
    checker_id, checker = person("checker")
    _, editor = person("editor")
    _, extractor = person("extractor")
    for client in (checker, extractor):
        refused = _rename(client, pid, "Someone Else")
        assert refused.status_code == 403
        assert refused.json()["error"]["code"] == "role_required"
    for client in (editor, extractor):
        assert send(client, "post", url(pid, "/verify"), {}).status_code == 403
    verified = send(checker, "post", url(pid, "/verify"), {"fields": ["name.en"]})
    assert verified.status_code == 200, verified.json()
    assert (
        one(
            "SELECT v.created_by FROM claim_event v JOIN claim c ON c.id = v.claim_id "
            "JOIN entity e ON e.id = c.entity_id WHERE e.public_id = %s "
            "AND v.event_type_code = 'verified'",
            (pid,),
        )[0]
        == checker_id
    )
    for client in (checker, editor, extractor):
        assert client.get("/staff/v1/unverified").status_code == 200
        assert client.get("/staff/v1/users").status_code == 403


@override_settings(UPLOAD_DATABASE="default")
def test_uploads_need_an_extractor_for_the_files_state(tmp_path: Path) -> None:
    workbook = factory.write(tmp_path / "PAP xl sheet template v2.xlsx", pages.rows())
    _state("tn")
    _, extractor = person("extractor")
    _, outsider = person("extractor", "tn")
    _, editor = person("editor")

    def check(client: Client) -> Any:
        with workbook.open("rb") as handle:
            return client.post("/staff/v1/collection-uploads/check", {"file": handle})

    assert check(editor).status_code == 403
    refused = check(outsider)
    assert refused.status_code == 403 and refused.json()["error"]["code"] == "out_of_scope"
    assert check(extractor).status_code == 200


@override_settings(**ON)
def test_pending_sign_in_steps_block_the_staff_api() -> None:
    user = make_user("pending.k", (("checker", "kl"),), must_change=True)
    answer = signed_in(user).get("/staff/v1/kinds")
    assert answer.status_code == 403
    assert answer.json()["error"]["code"] == "password_change_required"
    editor = make_user("nomfa.k", (("editor", "kl"),))
    answer = signed_in(editor, mfa_passed=False).get("/staff/v1/kinds")
    assert answer.json()["error"]["code"] == "mfa_enrolment_required"


@override_settings(**ON)
@override_settings(STAFF_ALLOWED_ORIGINS=["https://console.example.org"])
def test_preflight_needs_no_token() -> None:
    answer = Client().options("/staff/v1/kinds", HTTP_ORIGIN="https://console.example.org")
    assert answer.status_code == 204
    assert "Authorization" in answer["Access-Control-Allow-Headers"]


# ---------------------------------------------------------------- scope rules


def _who(*grants: tuple[str, str | None]) -> StaffPrincipal:
    return StaffPrincipal(
        id=UUID(int=1),
        username="x",
        display_name="X",
        session_id=UUID(int=2),
        mfa_passed=True,
        mfa_enrolled=True,
        must_change_password=False,
        grants=tuple(Grant(r, s, None, UUID(int=i)) for i, (r, s) in enumerate(grants)),
    )


def test_scope_rules() -> None:
    kl_editor = _who(("editor", "kl"))
    assert kl_editor.covers("kl", E)
    assert not kl_editor.covers("tn", E)
    assert kl_editor.covers("in", E)  # national records (parties) stay open to the role
    assert not kl_editor.covers("kl", V)  # an editor is not a checker
    assert _who(("admin", None)).covers("tn", V)
    assert _who(("admin", "kl")).covers("tn", V)  # admin may do everything
    district = replace(kl_editor, grants=(Grant("editor", "kl", UUID(int=9), UUID(int=3)),))
    assert not district.covers("kl", E)  # district scopes are not enforced per record yet


# ---------------------------------------------------------------- one process, two APIs
# The public and staff APIs run in one container (owner decision, 22 Dec 2026), so sign-in is
# what separates them. These two tests hold that line.

SAMPLES = {
    "code": "x",
    "ref": "x",
    "kind": "person",
    "reference": "x",
    "action": "close",
    "field_key": "name.en",
    "pk": UUID(int=1),
    "grant": UUID(int=1),
}


@override_settings(**ON, UPLOAD_DATABASE="default")
def test_every_staff_address_refuses_a_caller_who_is_not_signed_in() -> None:
    called = 0
    for route in _routes(staff_urls.urlpatterns):
        if route.name in SIGN_IN_STEPS:
            continue
        keys = {*route.pattern.converters, *route.pattern.regex.groupindex}
        values = {k: SAMPLES[k] for k in keys}
        if route.name == "staff-user-action":
            values["action"] = "deactivate"
        path = reverse(str(route.name), kwargs=values)
        for method in MATRIX[str(route.name)]:
            for headers in ({}, {"Authorization": "Bearer not-a-token"}):
                answer = Client().generic(method, path, "{}", "application/json", headers=headers)
                assert answer.status_code == 401, (method, path, answer.status_code)
                called += 1
    assert called >= 2 * len(MATRIX)


def test_public_code_never_names_the_write_login() -> None:
    """/api/v1/ reads as the read-only login (the default alias) and never picks another."""
    root = Path(staff_urls.__file__).parents[1]
    words = ('"importer"', "STAFF_EDIT_DATABASE", "UPLOAD_DATABASE", "AUTH_DATABASE")
    found = [
        (str(path.relative_to(root)), word)
        for path in sorted((root / "api").rglob("*.py"))
        if "tests" not in path.parts
        for word in words
        if word in path.read_text(encoding="utf-8")
    ]
    assert found == []
