"""The checker's Verified action: one `verified` event per claim, on the value shown now.

The public pages drop the "?" for a verified value; an edit brings it back (the new value is
not verified); verifying again adds nothing; a changed value refuses the request.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from django.core.cache import cache
from django.db import connection
from django.test import Client, override_settings

from pap.api.tests import pages
from pap.staff.tests.conftest import ADMIN
from pap.staff.tests.test_edits import ON, REASON, bare_person, person_id, send, url

pytestmark = [pytest.mark.db, pytest.mark.django_db]


@pytest.fixture(autouse=True)
def _fresh_throttle() -> None:
    cache.clear()


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pages.load(tmp_path)
    pages.read_after_load(monkeypatch)


def events(public_id: str) -> list[tuple[str, str]]:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT c.field_key, u.username FROM claim_event v "
            "JOIN claim c ON c.id = v.claim_id JOIN entity e ON e.id = c.entity_id "
            'JOIN "user" u ON u.id = v.created_by '
            "WHERE e.public_id = %s AND v.event_type_code = 'verified' ORDER BY 1",
            (public_id,),
        )
        return [(row[0], row[1]) for row in cursor.fetchall()]


def public_name(client: Client, pid: str) -> dict[str, Any]:
    data: dict[str, Any] = client.get(f"/api/v1/people/{pid}").json()["data"]
    return data["name"]["en"]  # type: ignore[no-any-return]


def verify(client: Client, pid: str, body: dict[str, Any] | None = None, **query: str) -> Any:
    return send(client, "post", url(pid, "/verify"), body or {}, **query)


@override_settings(**ON)
def test_verified_drops_the_question_mark(client: Client, loaded: None) -> None:
    pid = person_id("Test Candidate Two")
    record = client.get(url(pid)).json()["data"]
    shown = {f["key"]: f["shown"] for f in record["fields"] if f["shown"]}
    assert shown["name.en"]["verified"] is False
    assert public_name(client, pid)["verified"] is False

    preview = verify(client, pid, {"fields": ["name.en"]}, check="1")
    assert preview.status_code == 200, preview.json()
    assert preview.json()["data"]["saved"] is False
    assert events(pid) == []

    response = verify(
        client, pid, {"fields": ["name.en"], "expected": {"name.en": shown["name.en"]["claim_id"]}}
    )
    assert response.status_code == 200, response.json()
    data = response.json()["data"]
    assert data["verified"] == ["name.en"] and data["already_verified"] == []
    assert events(pid) == [("name.en", ADMIN)]
    assert public_name(client, pid)["verified"] is True
    again = verify(client, pid, {"fields": ["name.en"]})
    assert again.json()["data"]["already_verified"] == ["name.en"]
    assert events(pid) == [("name.en", ADMIN)]

    # Every value shown, when no field is named; the reason defaults.
    everything = verify(client, pid)
    assert everything.status_code == 200, everything.json()
    assert set(everything.json()["data"]["verified"]) == set(shown) - {"name.en"}
    assert "withdrawn" not in everything.json()["data"]["claims"]

    # An edit shows a new value with its "?" back; the old event stays with the old claim.
    old_claim = shown["name.en"]["claim_id"]
    edit = {"values": {"name.en": "Test Candidate 2"}, "reason": REASON}
    fixed = send(client, "patch", url(pid), {**edit, "accept_warnings": ["changes_verified"]})
    assert fixed.status_code == 200, fixed.json()
    assert public_name(client, pid)["verified"] is False
    stale = verify(client, pid, {"fields": ["name.en"], "expected": {"name.en": old_claim}})
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "changed_meanwhile"
    assert verify(client, pid, {"fields": ["name.en"]}).json()["data"]["verified"] == ["name.en"]


@override_settings(**ON)
def test_what_cannot_be_verified(client: Client, loaded: None) -> None:
    pid = person_id("Test Candidate Two")
    unknown = verify(client, pid, {"fields": ["no_such_field"]})
    assert unknown.status_code == 400
    assert unknown.json()["error"]["details"]["not_shown"] == ["no_such_field"]
    assert verify(client, pid, {"fields": "name.en"}).status_code == 400
    assert verify(client, pid, {"colour": "blue"}).status_code == 400
    gone = bare_person("Test Gone Person")
    assert (
        send(
            client,
            "delete",
            url(gone),
            {"reason": REASON, "accept_warnings": ["hides_public_page"]},
        ).status_code
        == 200
    )
    withdrawn = verify(client, gone)
    assert withdrawn.status_code == 409
    assert withdrawn.json()["error"]["code"] == "withdrawn"
    assert verify(client, "pap-person:no-such").status_code in (400, 404)


@override_settings(**ON)
def test_the_unverified_list(client: Client, loaded: None) -> None:
    pid = person_id("Test Candidate Two")
    listed = client.get("/staff/v1/unverified?kind=person&limit=200").json()["data"]
    waiting = {r["id"]: r for r in listed["records"]}
    assert pid in waiting and waiting[pid]["unverified"] >= 1
    assert all(r["kind"] == "person" for r in listed["records"])
    assert verify(client, pid).status_code == 200
    after = client.get("/staff/v1/unverified?kind=person&limit=200").json()["data"]
    assert pid not in {r["id"] for r in after["records"]}
    one = client.get("/staff/v1/unverified?limit=1").json()["data"]
    assert len(one["records"]) == 1 and one["more"] is True
    assert client.get("/staff/v1/unverified?kind=nothing").status_code == 400
    assert client.get("/staff/v1/unverified?limit=0").status_code == 400
    assert client.get("/staff/v1/unverified?limit=x").status_code == 400


# ---------------------------------------------------------------- bulk verify (N42, A28)


def bulk(client: Client, body: dict[str, Any], **query: str) -> Any:
    return send(client, "post", "/staff/v1/verify", body, **query)


@override_settings(**ON)
def test_bulk_verify_ticks_many_records_and_skips_what_changed(
    client: Client, loaded: None
) -> None:
    one, two = person_id("Test Candidate One"), person_id("Test Candidate Two")
    record = client.get(url(two)).json()["data"]
    name = next(f for f in record["fields"] if f["key"] == "name.en")["shown"]
    preview = bulk(client, {"items": [{"id": one}]}, check="1")
    assert preview.status_code == 200, preview.content
    assert preview.json()["data"]["verified_values"] >= 1
    assert events(one) == []  # a preview saves nothing

    stale = {"id": two, "expected": {"name.en": "01000000-0000-7000-8000-000000000000"}}
    response = bulk(client, {"items": [{"id": one}, stale, {"id": "pap-person:nobody"}]})
    assert response.status_code == 200, response.content
    found = response.json()["data"]
    assert found["verified_records"] == 1
    assert {s["id"]: s["reason"] for s in found["skipped"]} == {
        two: "changed_meanwhile",
        "pap-person:nobody": "not_found",
    }
    assert events(one) and {user for _key, user in events(one)} == {ADMIN}
    assert events(two) == []

    fresh = {"id": two, "fields": ["name.en"], "expected": {"name.en": name["claim_id"]}}
    again = bulk(client, {"items": [fresh, {"id": one}]}).json()["data"]
    assert again["verified_values"] == 1
    assert again["already_verified_values"] >= 1  # one's values were verified already
    assert [key for key, _user in events(two)] == ["name.en"]


@override_settings(**ON)
def test_bulk_verify_all_waiting_of_a_kind(client: Client, loaded: None) -> None:
    waiting = client.get("/staff/v1/unverified", {"kind": "party"}).json()["data"]["records"]
    assert waiting
    answer = bulk(client, {"all": {"kind": "party"}})
    assert answer.status_code == 200, answer.content
    found = answer.json()["data"]
    assert found["verified_records"] == len(waiting)
    left = client.get("/staff/v1/unverified", {"kind": "party"}).json()["data"]["records"]
    assert left == []
    assert bulk(client, {"items": []}).status_code == 400
    assert bulk(client, {"items": [{"id": "x"}], "all": {}}).status_code == 400
    assert bulk(client, {"nope": 1}).status_code == 400


@override_settings(**ON)
def test_verify_all_moves_past_what_it_cannot_verify(
    client: Client, loaded: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Withdrawn records wait the longest and would fill every batch."""
    gone = bare_person("Test Withdrawn")
    accepted = {"reason": REASON, "accept_warnings": ["hides_public_page"]}
    withdrawn = send(client, "delete", url(gone), accepted)
    assert withdrawn.status_code == 200, withdrawn.json()
    monkeypatch.setattr("pap.staff.verify.MAX_BULK", 1)
    total = 0
    for _ in range(60):
        data = bulk(client, {"all": {"kind": "person"}}).json()["data"]
        assert data["skipped"] == []
        total += data["verified_records"]
        if not data["more"]:
            break
    assert total >= 2 and data["more"] is False
    listed = client.get("/staff/v1/unverified", {"kind": "person"}).json()["data"]["records"]
    assert listed == []
