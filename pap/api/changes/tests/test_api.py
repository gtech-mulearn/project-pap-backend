"""The public change log."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from django.db import connection
from django.test import Client

from pap.api.changes.constants import RECORD_KINDS
from pap.api.works.tests.seed import Item, Seed
from pap.db.models import Entity

pytestmark = [pytest.mark.db, pytest.mark.django_db]


@pytest.fixture
def seed() -> Seed:
    return Seed()


def call(client: Client, **params: Any) -> Any:
    return client.get("/api/v1/changes", params)


def rows_of(client: Client, work_id: str) -> list[dict[str, Any]]:
    data: list[dict[str, Any]] = call(client).json()["data"]
    return [r for r in data if r["id"] == work_id]


def test_empty_state(client: Client, seed: Seed) -> None:
    body = call(client).json()
    assert body["data"] == [] and body["meta"]["limit"] == 50 and body["meta"]["total"] == 0


def test_a_new_claim_is_listed_with_its_source(client: Client, seed: Seed) -> None:
    work = seed.work("w1")
    rows = rows_of(client, work.public_id)
    assert len(rows) == 1
    row = rows[0]
    assert row["type"] == "work" and row["field"] == "title.en"
    assert row["new_value"] == "Work w1" and row["old_value"] is None
    assert row["source"] == seed.source.hash12
    assert row["source_url"] == "https://example.test/order.pdf"  # the real link
    assert row["reason"] is None
    assert row["claim_id"] and row["changed_at"] and row["valid_from"] == "2020-01-01"


def test_a_correction_shows_the_value_it_replaced(client: Client, seed: Seed) -> None:
    work = seed.work("w1")
    seed.claims(work, {"title.en": "Work w1, revised"}, valid_from=date(2025, 1, 1))
    rows = rows_of(client, work.public_id)
    assert [(r["old_value"], r["new_value"]) for r in rows] == [
        (None, "Work w1"),
        ("Work w1", "Work w1, revised"),
    ]
    assert rows[1]["reason"] == {"en": "A newer source record gives a new value."}


def test_a_public_correction_never_reveals_the_private_value_it_replaced(
    client: Client, seed: Seed
) -> None:
    work = seed.work("w1")
    seed.claims(
        work, {"title.en": "private value"}, source=seed.hidden_source, valid_from=date(2024, 1, 1)
    )
    seed.claims(work, {"title.en": "public value"}, valid_from=date(2025, 1, 1))
    response = call(client)
    assert "private value" not in response.content.decode()
    rows = rows_of(client, work.public_id)
    assert [(r["old_value"], r["new_value"]) for r in rows] == [
        (None, "Work w1"),
        (None, "public value"),
    ]


def test_oldest_first_and_limit(client: Client, seed: Seed) -> None:
    seed.work("a")
    seed.work("b")
    stamps = [r["changed_at"] for r in call(client).json()["data"]]
    assert len(stamps) >= 2 and stamps == sorted(stamps)
    assert len(call(client, limit=1).json()["data"]) == 1


def test_since(client: Client, seed: Seed) -> None:
    seed.work("a")
    # ?since= is a UTC day: the local date is a day ahead from midnight to 05:30 in India.
    today = datetime.now(UTC).date()
    assert call(client, since=today.isoformat()).json()["data"]
    assert call(client, since=f"{today.isoformat()}T10:00:00Z").json()["data"]
    assert call(client, since=(today + timedelta(days=2)).isoformat()).json()["data"] == []


def test_bad_parameters(client: Client, seed: Seed) -> None:
    assert call(client, since="yesterday").status_code == 400
    assert call(client, since="2026-13-45").status_code == 400
    assert call(client, limit=0).status_code == 400
    assert call(client, limit=101).status_code == 400
    assert call(client, lang="fr").status_code == 400


def test_the_next_link_walks_the_whole_log_once(client: Client, seed: Seed) -> None:
    """Claims of one load share one time, so paging goes by claim, not by time."""
    for number in range(5):
        seed.work(f"w{number}")
    total = call(client).json()["meta"]["total"]
    assert total == 5
    seen: list[str] = []
    link: str | None = f"/api/v1/changes?limit=2&since={datetime.now(UTC).date().isoformat()}"
    while link:
        body = client.get(link).json()
        assert body["meta"]["total"] == total and body["meta"]["limit"] == 2
        seen += [r["claim_id"] for r in body["data"]]
        link = body["links"].get("next")
    assert len(seen) == len(set(seen)) == total


def test_after_must_name_a_public_change(client: Client, seed: Seed) -> None:
    refs = seed.claims(seed.work("w1"), {"title.ml": "x"}, source=seed.hidden_source)
    for wrong in ("nonsense", "00000000-0000-0000-0000-000000000000", refs["title.ml"]["claim"]):
        assert call(client, after=wrong).status_code == 400


# ---------------------------------------------------------------- one record, one kind


def fields(response: Any) -> list[Any]:
    assert response.status_code == 200, response.content
    return [r["new_value"] for r in response.json()["data"]]


def merge(seed: Seed, retired: Item, kept: Item) -> None:
    seed.cursor.execute(
        "INSERT INTO merge_log (action_code, from_person_id, into_person_id, reason) "
        "VALUES ('merge', %s, %s, '{\"en\": \"Same person.\"}') RETURNING id",
        (retired.id, kept.id),
    )
    seed.cursor.execute(
        "INSERT INTO person_redirect (retired_person_id, target_person_id, merge_log_id) "
        "VALUES (%s, %s, %s)",
        (retired.id, kept.id, seed.cursor.fetchone()[0]),
    )


def test_one_record_newest_first_and_only_corrections(client: Client, seed: Seed) -> None:
    work = seed.work("w1")
    seed.work("w2")
    seed.claims(work, {"title.en": "Work w1, revised"}, valid_from=date(2025, 1, 1))
    own = call(client, id=work.public_id)
    assert fields(own) == ["Work w1", "Work w1, revised"] and own.json()["meta"]["total"] == 2
    newest = call(client, id=work.public_id, order="newest")
    assert fields(newest) == ["Work w1, revised", "Work w1"]
    corrected = call(client, corrections="true")
    assert fields(corrected) == ["Work w1, revised"] and corrected.json()["meta"]["total"] == 1
    assert corrected.json()["data"][0]["old_value"] == "Work w1"
    assert len(fields(call(client, corrections="false"))) == 3


def test_the_same_value_again_and_a_hidden_value_are_not_corrections(
    client: Client, seed: Seed
) -> None:
    work = seed.work("w1")  # "Work w1"
    seed.claims(work, {"title.en": "Work w1"}, valid_from=date(2025, 1, 1))  # said again
    seed.claims(work, {"unit": "km"}, source=seed.hidden_source)
    seed.claims(work, {"unit": "km"}, valid_from=date(2025, 1, 1))  # cleared: now public
    assert fields(call(client, corrections="true")) == []
    counts = client.get("/api/v1/contributions").json()["meta"]["counts"]
    assert counts["corrected"] == 0 and counts["collected"] == call(client).json()["meta"]["total"]
    seed.claims(work, {"unit": "m"}, valid_from=date(2025, 2, 1))
    assert fields(call(client, corrections="true")) == ["m"]


def test_one_kind(client: Client, seed: Seed) -> None:
    work = seed.work("w1")
    seed.event(work, "e1", "sanction", seed.ago(5), 100)
    for kind in ("work", "money_event"):
        assert {r["type"] for r in call(client, type=kind).json()["data"]} == {kind}
    assert call(client, type="nonsense").status_code == 400


def test_a_kind_with_no_records_yet_is_an_empty_list(client: Client, seed: Seed) -> None:
    seed.work("w1")
    assert not Entity.objects.filter(entity_type_code="loan").exists()
    answer = call(client, type="loan")
    assert answer.status_code == 200
    assert answer.json()["data"] == [] and answer.json()["meta"]["total"] == 0


def test_the_kinds_are_those_of_the_database() -> None:
    with connection.cursor() as cur:
        cur.execute(
            "SELECT p.proname, encode(t.tgargs, 'escape') FROM pg_trigger t"
            " JOIN pg_proc p ON p.oid = t.tgfoid"
            " WHERE p.proname IN ('pap_check_own_entity', 'pap_check_boundary')"
        )
        rows = cur.fetchall()
    # Arguments end in a zero byte each; the first one is the kind. Boundary has its own check.
    kinds = {
        "boundary" if name == "pap_check_boundary" else args.split("\\000")[0]
        for name, args in rows
    }
    assert kinds == RECORD_KINDS


@pytest.mark.parametrize("order", ["oldest", "newest"])
def test_paging_keeps_the_filters(client: Client, seed: Seed, order: str) -> None:
    work = seed.work("w1")
    seed.work("w2")
    for year in range(2021, 2025):
        seed.claims(work, {"title.en": f"In {year}"}, valid_from=date(year, 1, 1))
    whole = fields(call(client, id=work.public_id, order=order))
    assert len(whole) == 5
    seen: list[Any] = []
    response = call(client, id=work.public_id, order=order, limit=2)
    while True:
        seen += fields(response)
        assert response.json()["meta"]["total"] == 5
        link = response.json()["links"].get("next")
        if not link:
            break
        response = client.get(link)
    assert seen == whole


def test_a_filter_never_reveals_a_private_value(client: Client, seed: Seed) -> None:
    work = seed.work("w1")
    seed.claims(
        work, {"title.en": "private value"}, source=seed.hidden_source, valid_from=date(2024, 1, 1)
    )
    seed.claims(work, {"title.en": "public value"}, valid_from=date(2025, 1, 1))
    for params in ({"id": work.public_id}, {"corrections": "true"}, {"order": "newest"}):
        assert "private value" not in call(client, **params).content.decode()
    hidden = seed.entity("pap-work:test/hidden", "work")
    seed.ledger.identity("work", hidden.id, {"state_code": "kl"})
    seed.claims(hidden, {"title.en": "private"}, source=seed.hidden_source)
    # The same answer as a record that does not exist.
    for unknown in (hidden.public_id, "pap-work:test/none"):
        assert call(client, id=unknown).status_code == 404


def test_a_merged_person_has_one_history(client: Client, seed: Seed) -> None:
    kept, retired = (seed.entity(f"pap-person:test-{n}", "person") for n in ("kept", "retired"))
    for item, name in ((kept, "Kept Name"), (retired, "Retired Name")):
        seed.ledger.identity("person", item.id, {"state_code": "kl"})
        seed.claims(item, {"name.en": name})
    assert fields(call(client, id=kept.public_id)) == ["Kept Name"]
    merge(seed, retired, kept)
    for either in (kept.public_id, retired.public_id):
        assert set(fields(call(client, id=either))) == {"Kept Name", "Retired Name"}


def test_wrong_filter_values(client: Client, seed: Seed) -> None:
    assert call(client, corrections="yes").status_code == 400
    assert call(client, order="random").status_code == 400
