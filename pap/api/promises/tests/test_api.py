"""Promise endpoints and the place-page helpers, against synthetic promises."""

from __future__ import annotations

from typing import Any

import pytest
from django.test import Client

from pap.api.promises.helpers import promises_by_topic_status, scope_promise_summary
from pap.api.works.tests.seed import Seed

pytestmark = [pytest.mark.db, pytest.mark.django_db]


@pytest.fixture
def seed() -> Seed:
    return Seed()


def get(client: Client, path: str, **params: Any) -> Any:
    response = client.get(f"/api/v1/{path}", params)
    assert response.status_code == 200, response.content
    return response.json()


def status_of(client: Client, promise_id: str) -> str:
    status: str = get(client, f"promises/{promise_id}")["data"]["status"]
    return status


def test_empty_state(client: Client, seed: Seed) -> None:
    body = get(client, "promises")
    assert body["data"] == []
    assert body["meta"]["total"] == 0
    assert body["meta"]["status_counts"] == {}


def test_promise_without_evidence_says_no_official_record_yet(client: Client, seed: Seed) -> None:
    seed.topic("health", "Health")
    manifesto = seed.manifesto()
    promise = seed.promise(manifesto, 1, topic="health", quantity=500, unit="homes")
    data = get(client, f"promises/{promise.public_id}")["data"]
    assert data["status"] == "no_record"
    assert data["evidence_count"] == 0
    assert data["evidence"] == []
    assert data["number"] == 1
    assert data["manifesto_id"] == manifesto.public_id
    assert data["issuer"] == {"id": "pap-party:in/aaa", "name": {"en": "AAA"}}
    assert data["topic"] == {"code": "health", "label": {"en": "Health"}}
    assert data["target_quantity"] == 500
    assert data["target_unit"] == "homes"
    assert data["text"]["value"] == {"en": "Promise 1"}
    assert data["text"]["verified"] is False


def test_each_status_comes_from_the_linked_evidence(client: Client, seed: Seed) -> None:
    manifesto = seed.manifesto()

    def work_with(slug: str, *kinds: str) -> Any:
        work = seed.work(slug)
        for n, kind in enumerate(kinds):
            seed.event(work, f"e{n}", kind, seed.ago(50 - n), 10)
        return work

    cases: dict[str, list[tuple[Any, str | None]]] = {
        "in_progress": [(work_with("w-ip", "administrative_sanction"), None)],
        "completed": [(work_with("w-c", "completion_certificate"), None)],
        "modified": [(work_with("w-m", "revised_order"), None)],
        "stalled": [(work_with("w-s", "stop_order"), None)],
        "dropped": [(None, "cancellation")],
    }
    for number, (expected, links) in enumerate(cases.items(), start=1):
        promise = seed.promise(manifesto, number)
        for n, (work, kind) in enumerate(links):
            seed.evidence(promise, f"l{n}", work, kind)
        assert status_of(client, promise.public_id) == expected
    report = seed.promise(manifesto, 10)
    seed.evidence(report, "r", None, "completion_report")
    assert status_of(client, report.public_id) == "completed"
    assert status_of(client, seed.promise(manifesto, 11).public_id) == "no_record"


def test_completed_only_when_every_linked_work_is_completed(client: Client, seed: Seed) -> None:
    manifesto = seed.manifesto()
    done = seed.work("done")
    seed.event(done, "c", "completion_certificate", seed.ago(10))
    going = seed.work("going")
    seed.event(going, "s", "administrative_sanction", seed.ago(10), 5)
    promise = seed.promise(manifesto, 1)
    seed.evidence(promise, "a", done)
    assert status_of(client, promise.public_id) == "completed"
    seed.evidence(promise, "b", going)
    data = get(client, f"promises/{promise.public_id}")["data"]
    assert data["status"] == "in_progress"
    assert data["evidence_count"] == 2
    assert {e["status_code"] for e in data["evidence"]} == {"completed", "in_progress"}
    assert {e["work_id"] for e in data["evidence"]} == {done.public_id, going.public_id}


def test_list_filters_counts_and_order(client: Client, seed: Seed) -> None:
    seed.topic("health", "Health")
    seed.topic("roads", "Roads")
    manifesto = seed.manifesto()
    first = seed.promise(manifesto, 1, topic="health")
    second = seed.promise(manifesto, 2, topic="roads", places=("ward2",))
    third = seed.promise(manifesto, 3, topic="health")
    seed.evidence(third, "r", None, "completion_report")
    body = get(client, "promises")
    assert [p["id"] for p in body["data"]] == [first.public_id, second.public_id, third.public_id]
    assert [p["number"] for p in body["data"]] == [1, 2, 3]
    assert body["meta"]["status_counts"] == {"no_record": 2, "completed": 1}
    by_status = get(client, "promises", status="completed")
    assert [p["id"] for p in by_status["data"]] == [third.public_id]
    assert by_status["meta"]["total"] == 1
    assert by_status["meta"]["status_counts"] == {"no_record": 2, "completed": 1}
    health = get(client, "promises", topic="health")
    assert health["meta"]["total"] == 2
    assert get(client, "promises", manifesto=manifesto.public_id)["meta"]["total"] == 3
    assert get(client, "promises", manifesto="pap-manifesto:none")["data"] == []
    limited = get(client, "promises", limit=1, offset=1)
    assert [p["id"] for p in limited["data"]] == [second.public_id]
    assert limited["meta"]["total"] == 3


def test_place_scope_and_place_page_helpers(client: Client, seed: Seed) -> None:
    seed.topic("health", "Health")
    seed.topic("roads", "Roads")
    manifesto = seed.manifesto()
    seed.promise(manifesto, 1, topic="health", places=("ward1",))
    moving = seed.promise(manifesto, 2, topic="health", places=("ward2",))
    seed.evidence(moving, "r", None, "completion_report")
    seed.promise(manifesto, 3, topic="roads", places=("other_ac",))
    seed.promise(manifesto, 4, topic=None, places=("ward1", "ward2"))
    p = seed.places
    assert get(client, "promises", place=p["body"].public_id)["meta"]["total"] == 3
    assert get(client, "promises", place=p["ac"].public_id)["meta"]["total"] == 3
    assert get(client, "promises", place=p["other_ac"].public_id)["meta"]["total"] == 1
    assert get(client, "promises", place=p["ward1"].public_id)["meta"]["total"] == 2
    scope = {p["ac"].id, p["body"].id, p["ward1"].id, p["ward2"].id}
    assert scope_promise_summary(scope) == {"promise_count": 3, "moving_promise_count": 1}
    assert promises_by_topic_status(scope) == [
        {"topic_code": "health", "status_code": "completed", "n": 1},
        {"topic_code": "health", "status_code": "no_record", "n": 1},
        {"topic_code": None, "status_code": "no_record", "n": 1},
    ]
    summary = get(client, f"places/{p['body'].public_id}")["data"]["summary"]
    assert summary["promise_count"] == 3
    assert summary["moving_promise_count"] == 1


def test_a_source_that_is_not_publishable_never_appears(client: Client, seed: Seed) -> None:
    manifesto = seed.manifesto()
    work = seed.work("w")
    seed.event(work, "c", "completion_certificate", seed.ago(5), None, source=seed.hidden_source)
    promise = seed.promise(manifesto, 1)
    link = seed.evidence(promise, "a", work)
    seed.claims(link, {"evidence_kind_code": "cancellation"}, source=seed.hidden_source)
    data = get(client, f"promises/{promise.public_id}")["data"]
    # The hidden certificate and the hidden cancellation count for nothing. The link itself
    # is public but proves nothing, so the promise still has no official record yet.
    assert data["evidence_count"] == 1
    assert data["status"] == "no_record"
    assert [e["status_code"] for e in data["evidence"]] == ["no_record"]


def test_a_link_with_no_official_progress_does_not_move_a_promise(
    client: Client, seed: Seed
) -> None:
    manifesto = seed.manifesto()
    promise = seed.promise(manifesto, 1)
    work = seed.work("w")  # linked work has no money event: "No official record yet"
    seed.evidence(promise, "a", work, kind=None)
    assert get(client, f"promises/{promise.public_id}")["data"]["status"] == "no_record"
    seed.evidence(promise, "b", work, kind="sanction_order")
    assert get(client, f"promises/{promise.public_id}")["data"]["status"] == "in_progress"


def test_errors(client: Client, seed: Seed) -> None:
    for params in ({"status": "done"}, {"limit": "0"}, {"offset": "x"}):
        response = client.get("/api/v1/promises", params)
        assert response.status_code == 400, params
    assert client.get("/api/v1/promises", {"place": "ocd-division/nope"}).status_code == 404
    assert client.get("/api/v1/promises/pap-promise:nope").status_code == 404
    assert client.get("/api/v1/promises", {"on": "2026-01-01"}).status_code == 501
    assert client.post("/api/v1/promises").status_code == 405
    # The old detail view never looked at ?on=.
    promise = seed.promise(seed.manifesto(), 1)
    response = client.get(f"/api/v1/promises/{promise.public_id}", {"on": "2026-01-01"})
    assert response.status_code == 200


def test_promises_of_a_hidden_manifesto_are_hidden_too(client: Client, seed: Seed) -> None:
    """/promises and /manifestos follow one rule, even when only the manifesto is link-only."""
    shown = seed.promise(seed.manifesto("m1"), 1)
    hidden = seed.manifesto("m2", source=seed.hidden_source)
    lost = seed.promise(hidden, 1)
    listed = client.get("/api/v1/promises").json()["data"]
    assert [p["id"] for p in listed] == [shown.public_id]
    manifestos = client.get("/api/v1/manifestos").json()["data"]
    assert {p["manifesto_id"] for p in listed} == {m["id"] for m in manifestos}
    assert client.get("/api/v1/promises", {"manifesto": hidden.public_id}).json()["data"] == []
    for path in (f"promises/{lost.public_id}", f"manifestos/{hidden.public_id}"):
        assert client.get(f"/api/v1/{path}").status_code == 404
    place = client.get(f"/api/v1/places/{seed.places['ward1'].public_id}").json()["data"]
    assert place["summary"]["promise_count"] == 1
