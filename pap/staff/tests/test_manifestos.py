"""Manifestos, promises, the places a promise applies to, evidence links and government
statements through the staff edit API. A promise's status is never a field (rule 6): adding or
withdrawing evidence moves it, and a withdrawn link, place or promise leaves every page."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest
from django.core.cache import cache
from django.db import connection
from django.test import Client, override_settings

from pap.api.tests import pages
from pap.ingest import ids
from pap.ingest.collection.spec import load_spec
from pap.ingest.ledger import Ledger, verify_chain
from pap.ingest.projector import Projector
from pap.staff import registry as r
from pap.staff.tests.test_edits import ON, REASON, send, url

pytestmark = [pytest.mark.db, pytest.mark.django_db]

TPA = "pap-party:in/tpa"
MANIFESTO = ids.manifesto(pages.ELECTION, TPA, "en")
HOMES = ids.promise(MANIFESTO, 1)
RIVER = ids.promise(MANIFESTO, 2)
HOMES_IN_AC77 = ids.promise_place(HOMES, pages.AC77)
STATEMENT_SOURCE = {
    "url": "https://example.org/housing/statement-2031-09",
    "title": "Housing progress, September 2031",
    "publisher": "Test Housing Department",
    "record_type": "press_release",
}
REPORT = {
    "url": "https://example.org/housing/completion-2031",
    "title": "Completion report, river cleaning",
    "publisher": "Test Irrigation Department",
    "record_type": "portal_report",
}
COLUMNS = (
    "entity_id, public_id, manifesto_id, promise_text, topic_code, department_id, "
    "target_quantity, target_unit_code, due_on, fact_refs"
)


@pytest.fixture(autouse=True)
def _fresh_throttle() -> None:
    cache.clear()


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pages.load(tmp_path)
    pages.read_after_load(monkeypatch)


def edit(client: Client, public_id: str, values: dict[str, Any], **extra: Any) -> Any:
    return send(client, "patch", url(public_id), {"values": values, "reason": REASON, **extra})


def add(client: Client, kind: str, values: dict[str, Any], source: Any = None, **extra: Any) -> Any:
    return send(
        client,
        "post",
        f"/staff/v1/kinds/{kind}/records",
        {"values": values, "reason": REASON, "source": source or REPORT, **extra},
    )


def withdraw(client: Client, public_id: str, **extra: Any) -> Any:
    return send(client, "delete", url(public_id), {"reason": REASON, **extra})


def restore(client: Client, public_id: str) -> Any:
    return send(client, "post", url(public_id) + "/restore", {"reason": REASON})


def problems(response: Any) -> dict[str, str]:
    fields: dict[str, str] = response.json()["error"]["details"]["fields"]
    return fields


def rows() -> list[tuple[Any, ...]]:
    with connection.cursor() as cursor:
        cursor.execute(
            f"SELECT {COLUMNS} FROM promise_current ORDER BY public_id"  # noqa: S608
        )
        return list(cursor.fetchall())


def promise_row(public_id: str) -> dict[str, Any] | None:
    found = [x for x in rows() if x[1] == public_id]
    if not found:
        return None
    out = dict(zip([c.strip() for c in COLUMNS.split(",")], found[0], strict=True))
    for key in ("promise_text", "fact_refs"):
        if isinstance(out[key], str):
            out[key] = json.loads(out[key])
    return out


def page(client: Client, public_id: str, status: int = 200) -> Any:
    return pages.get(client, f"promises/{quote(public_id, safe='')}", status=status)


def listed(client: Client, **params: Any) -> list[str]:
    return [x["id"] for x in pages.get(client, "promises", **params)["data"]]


def evidence_ids(public_id: str) -> list[str]:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT e.public_id FROM evidence_link x JOIN entity e ON e.id = x.id "
            "JOIN entity p ON p.id = x.promise_id WHERE p.public_id = %s ORDER BY 1",
            (public_id,),
        )
        return [x[0] for x in cursor.fetchall()]


# ---------------------------------------------------------------- the registry and the row


def test_every_code_field_names_a_list_the_sheet_knows() -> None:
    """A wrong list name would refuse every value without saying why."""
    lists = load_spec().lists
    wrong = [
        (kind.code, f.key, f.list_name)
        for kind in r.KINDS.values()
        for f in kind.fields
        if f.list_name and f.list_name not in lists
    ]
    assert wrong == []


def test_a_promise_has_no_status_field() -> None:
    keys = {f.key for f in r.KINDS["promise"].fields}
    assert not any("status" in k for k in keys)


def test_rebuilding_promises_gives_what_the_loader_wrote(tmp_path: Path) -> None:
    pages.load(tmp_path)
    loaded = rows()
    with connection.cursor() as cursor:
        ledger = Ledger(cursor, connection.connection)
        ledger.act_as("importer")
        for item in loaded:
            Projector(ledger).rebuild(item[0])
    rebuilt = rows()
    assert len(loaded) == len(rebuilt) == 2
    for before, after in zip(loaded, rebuilt, strict=True):
        assert before[:-1] == after[:-1], before[1]
        old = before[-1] if isinstance(before[-1], dict) else json.loads(before[-1])
        new = after[-1] if isinstance(after[-1], dict) else json.loads(after[-1])
        assert {k: new.get(k) for k in old} == old, before[1]


# ---------------------------------------------------------------- promises


@override_settings(**ON)
def test_correct_a_promise(client: Client, loaded: None) -> None:
    response = edit(
        client,
        HOMES,
        {"promise_text.ml": "500 വീടുകൾ നിർമ്മിക്കും", "topic_code": "social welfare"},
    )
    assert response.status_code == 200, response.content
    found = promise_row(HOMES)
    assert found is not None
    assert found["promise_text"] == {"en": "Build 500 homes", "ml": "500 വീടുകൾ നിർമ്മിക്കും"}
    assert found["topic_code"] == "social_welfare"
    data = page(client, HOMES)["data"]
    assert data["text"]["value"] == {"en": "Build 500 homes", "ml": "500 വീടുകൾ നിർമ്മിക്കും"}
    assert data["status"] == "in_progress"  # unchanged: status is computed, never typed
    assert verify_chain(connection.cursor()) == []


@override_settings(**ON)
def test_a_target_needs_a_number_and_a_unit(client: Client, loaded: None) -> None:
    alone = edit(client, RIVER, {"target_quantity": 12})
    assert alone.status_code == 422 and "target_unit_code" in problems(alone)
    both = edit(client, RIVER, {"target_quantity": 12, "target_unit_code": "km"})
    assert both.status_code == 200, both.content
    cleared = edit(client, RIVER, {"target_unit_code": None})
    assert cleared.status_code == 422 and "target_unit_code" in problems(cleared)
    # A new target for the homes promise: 120 of 200 documented, still in progress.
    assert edit(client, HOMES, {"target_quantity": 200}).status_code == 200
    progress = page(client, HOMES)["data"]["progress"]
    assert progress["target_quantity"] == 200 and progress["share"] == 0.6
    bad_unit = edit(client, HOMES, {"target_unit_code": "lakh homes"})
    assert bad_unit.status_code == 400


@override_settings(**ON)
def test_planted_errors_in_a_promise_are_refused(client: Client, loaded: None) -> None:
    for values in (
        {"promise_text.ml": "Build 500 homes"},  # Latin text in a Malayalam field
        {"promise_text.en": "Call 9876543210 for a home"},  # a phone number
        {"target_quantity": "35 lakh"},
        {"target_quantity": -5},
        {"due_on": "31/12/2031"},
        {"topic_code": "space travel"},
    ):
        response = edit(client, HOMES, values)
        assert response.status_code == 400, (values, response.content)


@override_settings(**ON)
def test_status_and_ids_cannot_be_typed(client: Client, loaded: None) -> None:
    for field in ("status", "status_code"):
        response = edit(client, HOMES, {field: "completed"})
        assert response.status_code == 400, field
        assert response.json()["error"]["code"] == "unknown_field"
    # The manifesto and number are set when a promise is added, and fixed after.
    for field, value in (("sequence_no", 5), ("manifesto_id", HOMES)):
        response = edit(client, HOMES, {field: value})
        assert response.status_code == 422, field
        assert response.json()["error"]["code"] == "part_of_id"


@override_settings(**ON)
def test_the_text_in_the_manifestos_language_stays(client: Client, loaded: None) -> None:
    refused = edit(client, HOMES, {"promise_text.en": None})
    assert refused.status_code == 422 and "promise_text.en" in problems(refused)
    # A translation can be cleared.
    assert edit(client, HOMES, {"promise_text.ml": "500 വീടുകൾ"}).status_code == 200
    cleared = send(client, "delete", url(HOMES, "/fields/promise_text.ml"), {"reason": REASON})
    assert cleared.status_code == 200, cleared.content
    found = promise_row(HOMES)
    assert found is not None and found["promise_text"] == {"en": "Build 500 homes"}


@override_settings(**ON)
def test_a_department_is_a_record_or_a_name(client: Client, loaded: None) -> None:
    named = edit(client, HOMES, {"department_name.en": "Housing Department"})
    assert named.status_code == 200, named.content
    unknown = edit(client, HOMES, {"department_id": "pap-org:kl/none"})
    assert unknown.status_code == 400  # a department must be on record


# ---------------------------------------------------------------- manifestos


@override_settings(**ON)
def test_correct_a_manifesto(client: Client, loaded: None) -> None:
    response = edit(
        client,
        MANIFESTO,
        {
            "title.en": "Test Party Alpha manifesto, 2031",
            "page_count": 12,
            "how_obtained_code": "rti",
        },
    )
    assert response.status_code == 200, response.content
    data = pages.get(client, f"manifestos/{quote(MANIFESTO, safe='')}")["data"]
    assert data["title"]["value"]["en"] == "Test Party Alpha manifesto, 2031"
    assert page(client, HOMES)["data"]["manifesto"]["title"] == {
        "en": "Test Party Alpha manifesto, 2031"
    }
    assert edit(client, MANIFESTO, {"how_obtained_code": "stolen"}).status_code == 400
    assert edit(client, MANIFESTO, {"page_count": 0.5}).status_code == 400


@override_settings(**ON)
def test_withdraw_a_manifesto_with_its_promises(client: Client, loaded: None) -> None:
    party = withdraw(client, TPA, cascade=True)
    assert party.status_code == 409 and party.json()["error"]["code"] == "still_used"
    alone = withdraw(client, MANIFESTO)
    assert alone.status_code == 409 and alone.json()["error"]["code"] == "has_children"
    children = alone.json()["error"]["details"]["children"]
    assert {HOMES, RIVER, HOMES_IN_AC77, *evidence_ids(HOMES)} <= set(children)

    gone = withdraw(client, MANIFESTO, cascade=True)
    assert gone.status_code == 200, gone.content
    assert promise_row(HOMES) is None and promise_row(RIVER) is None
    assert pages.get(client, "manifestos")["meta"]["total"] == 0
    assert listed(client) == []
    page(client, HOMES, status=404)
    pages.get(client, f"manifestos/{quote(MANIFESTO, safe='')}", status=404)

    early = restore(client, HOMES)
    assert early.status_code == 409
    assert early.json()["error"]["details"]["withdrawn_parents"] == [MANIFESTO]
    assert restore(client, MANIFESTO).status_code == 200
    assert restore(client, HOMES).status_code == 200
    assert listed(client) == [HOMES]
    # Restore brings back one record: its evidence comes back on its own.
    assert page(client, HOMES)["data"]["status"] == "no_record"
    for link in evidence_ids(HOMES):
        assert restore(client, link).status_code == 200
    assert page(client, HOMES)["data"]["status"] == "in_progress"
    assert verify_chain(connection.cursor()) == []


# ---------------------------------------------------------------- places a promise applies to


@override_settings(**ON)
def test_add_and_withdraw_a_place_for_a_promise(client: Client, loaded: None) -> None:
    assert listed(client, place=pages.AC77) == [HOMES]
    again = add(client, "promise_place", {"promise_id": HOMES, "place_id": pages.AC77})
    assert again.status_code == 409 and again.json()["error"]["code"] == "exists"

    added = add(client, "promise_place", {"promise_id": RIVER, "place_id": pages.AC77})
    assert added.status_code == 201, added.content
    assert added.json()["data"]["id"] == ids.promise_place(RIVER, pages.AC77)
    assert set(listed(client, place=pages.AC77)) == {HOMES, RIVER}
    assert [p["id"] for p in page(client, RIVER)["data"]["places"]] == [pages.AC77]

    moved = edit(client, HOMES_IN_AC77, {"place_id": pages.BODY})
    assert moved.status_code == 422  # part of the ID: withdraw it and add the right one
    assert withdraw(client, HOMES_IN_AC77).status_code == 200
    assert listed(client, place=pages.AC77) == [RIVER]
    assert page(client, HOMES)["data"]["places"] == []
    assert pages.get(client, "manifestos", place=pages.AC77)["meta"]["total"] == 1  # the river

    # The place cannot go while a live link names it; the withdrawn one does not count.
    seat = withdraw(client, pages.AC77, cascade=True)
    assert seat.status_code == 409


@override_settings(**ON)
def test_a_promise_place_must_be_a_place(client: Client, loaded: None) -> None:
    response = add(client, "promise_place", {"promise_id": HOMES, "place_id": TPA})
    assert response.status_code == 400
    missing = add(client, "promise_place", {"promise_id": HOMES})
    assert missing.status_code == 400


# ---------------------------------------------------------------- evidence


@override_settings(**ON)
def test_evidence_moves_the_status_and_withdrawing_it_moves_it_back(
    client: Client, loaded: None
) -> None:
    assert page(client, RIVER)["data"]["status"] == "no_record"
    values = {
        "promise_id": RIVER,
        "event_type_code": "completion report",
        "event_on": "2031-10-01",
    }
    unsourced = send(
        client,
        "post",
        "/staff/v1/kinds/evidence_link/records",
        {"values": values, "reason": REASON},
    )
    assert unsourced.status_code == 400
    added = add(client, "evidence_link", values)
    assert added.status_code == 201, added.content
    link = added.json()["data"]["id"]
    assert link.startswith(ids.evidence(RIVER, "completion_report@2031-10-01#"))
    assert added.json()["data"]["valid_from"] == "2031-10-01"  # as the loader: the event date

    data = page(client, RIVER)["data"]
    assert data["status"] == "completed"
    [item] = data["timeline"]
    assert item["kind"] == "completion_report"
    assert item["source"]["title"] == {"en": REPORT["title"]}

    twice = add(client, "evidence_link", values)
    assert twice.status_code == 409 and twice.json()["error"]["code"] == "exists"

    assert withdraw(client, link).status_code == 200
    data = page(client, RIVER)["data"]
    assert data["status"] == "no_record" and data["timeline"] == []

    # Added again (say with a quantity): a fresh ID beside the withdrawn one.
    again = add(client, "evidence_link", {**values, "documented_quantity": 3})
    assert again.status_code == 201, again.content
    assert again.json()["data"]["id"] == link + "~2"
    assert page(client, RIVER)["data"]["status"] == "completed"
    assert evidence_ids(RIVER) == [link, link + "~2"]
    # The withdrawn one cannot come back while the new one holds the same document.
    twin = restore(client, link)
    assert twin.status_code == 409 and twin.json()["error"]["details"]["twins"] == [link + "~2"]
    assert withdraw(client, link + "~2").status_code == 200
    assert restore(client, link).status_code == 200
    assert page(client, RIVER)["data"]["status"] == "completed"
    assert verify_chain(connection.cursor()) == []


@override_settings(**ON)
def test_correct_the_quantity_in_a_document(client: Client, loaded: None) -> None:
    [link] = evidence_ids(HOMES)
    response = edit(client, link, {"documented_quantity": 500})
    assert response.status_code == 200, response.content
    data = page(client, HOMES)["data"]
    assert data["progress"]["documented_quantity"] == 500
    for field, value in (("event_type_code", "cancellation"), ("event_on", "2031-07-01")):
        fixed = edit(client, link, {field: value})
        assert fixed.status_code == 422, field  # part of the link: withdraw and add again
    assert edit(client, link, {"documented_quantity": "120 homes"}).status_code == 400


@override_settings(**ON)
def test_a_promise_with_evidence_goes_with_it(client: Client, loaded: None) -> None:
    alone = withdraw(client, HOMES)
    assert alone.status_code == 409 and alone.json()["error"]["code"] == "has_children"
    children = alone.json()["error"]["details"]["children"]
    assert HOMES_IN_AC77 in children and evidence_ids(HOMES)[0] in children
    gone = withdraw(client, HOMES, cascade=True)
    assert gone.status_code == 200, gone.content
    assert listed(client) == [RIVER]
    assert listed(client, place=pages.AC77) == []
    # The work page no longer lists the withdrawn promise.
    works = pages.get(client, "works")["data"]
    for work in works:
        detail = pages.get(client, f"works/{quote(work['id'], safe='')}")["data"]
        assert HOMES not in [p["id"] for p in detail.get("promises", [])]


# ---------------------------------------------------------------- government statements


def statement_id() -> str:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT e.public_id FROM government_claim x JOIN entity e ON e.id = x.id "
            "ORDER BY 1 LIMIT 1"
        )
        return str(cursor.fetchone()[0])


@override_settings(**ON)
def test_correct_a_government_statement(client: Client, loaded: None) -> None:
    statement = statement_id()
    response = edit(
        client,
        statement,
        {"stated_figure": 320, "period_from": "2031-04-01", "period_to": "2031-06-30"},
        source=STATEMENT_SOURCE,
    )
    assert response.status_code == 200, response.content
    [said] = page(client, HOMES)["data"]["government_statements"]
    assert said["stated_figure"]["value"] == 320
    assert page(client, HOMES)["data"]["status"] == "in_progress"  # never moves the status
    backwards = edit(client, statement, {"period_to": "2031-03-01"})
    assert backwards.status_code == 422 and "period_to" in problems(backwards)
    assert edit(client, statement, {"stated_figure": "97%"}).status_code == 400
    gone = withdraw(client, statement)
    assert gone.status_code == 200, gone.content
    assert page(client, HOMES)["data"]["government_statements"] == []
    assert restore(client, statement).status_code == 200
    assert len(page(client, HOMES)["data"]["government_statements"]) == 1


@override_settings(**ON)
def test_find_each_kind(client: Client, loaded: None) -> None:
    def found(kind: str, q: str) -> list[str]:
        response = client.get(f"/staff/v1/kinds/{kind}/records", {"q": q})
        assert response.status_code == 200, response.content
        return [x["id"] for x in response.json()["data"]["records"]]

    assert found("manifesto", "tpa") == [MANIFESTO]
    assert found("promise", "river") == [RIVER]
    assert found("promise_place", "testac") == [HOMES_IN_AC77]
    assert found("evidence_link", "progress_report") == evidence_ids(HOMES)
    assert found("government_claim", "homes handed") == [statement_id()]
    # Withdrawn records are still found, so they can be restored.
    assert withdraw(client, RIVER).status_code == 200
    assert found("promise", "river") == [RIVER]
    record = client.get(url(RIVER)).json()["data"]
    assert record["withdrawn"] is True
