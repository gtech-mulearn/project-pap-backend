"""The proposer filter of the works list (issue #113)."""

from __future__ import annotations

from typing import Any

import pytest
from django.test import Client

from pap.api.tests.pages import get
from pap.api.works.tests.seed import Item, Seed

pytestmark = [pytest.mark.db, pytest.mark.django_db]


def person(seed: Seed, key: str) -> Item:
    item = seed.entity(f"pap-person:{key}", "person", "in")
    seed.ledger.identity("person", item.id, {"state_code": "in"})
    seed.ledger.upsert_current(
        "person_current",
        item.id,
        item.public_id,
        "in",
        {"name": {"en": f"Person {key}", "ml": "വ്യക്തി"}, "slug": f"person-{key}"},
        {},
    )
    return item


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


def test_a_persons_works_are_listed_with_or_without_a_place(client: Client) -> None:
    seed = Seed()
    member, other = person(seed, "a"), person(seed, "b")
    placed = seed.work("placed", proposed_by_person_id=member.id)
    bare = seed.work("bare", places=(), year=2024, proposed_by_person_id=member.id)
    theirs = seed.work("theirs", proposed_by_person_id=other.id)
    unnamed = seed.work("unnamed")
    for work, amount in ((placed, 100), (bare, 20), (theirs, 3), (unnamed, 4)):
        seed.event(work, "s", "administrative_sanction", seed.ago(30), amount)

    answer = get(client, "works", proposed_by=member.public_id)
    assert {w["id"] for w in answer["data"]} == {placed.public_id, bare.public_id}
    assert {w["proposed_by"]["id"] for w in answer["data"]} == {member.public_id}
    assert answer["meta"]["total"] == 2
    assert answer["meta"]["totals"] == {"sanctioned_paise": 120, "works_left_out": 0}

    page = get(client, "works", proposed_by=member.public_id, limit=1)
    assert len(page["data"]) == 1 and page["meta"]["total"] == 2
    assert page["meta"]["totals"]["sanctioned_paise"] == 120
    assert "proposed_by=" in page["links"]["next"]

    def also(**params: str) -> Any:
        """The member's works, with one more filter."""
        asked = {"proposed_by": member.public_id, **params}
        return client.get("/api/v1/works", asked).json()

    ward = seed.places["ward1"].public_id
    assert [w["id"] for w in also(place="none")["data"]] == [bare.public_id]
    assert [w["id"] for w in also(place=ward)["data"]] == [placed.public_id]
    assert [w["id"] for w in also(fy="2024")["data"]] == [bare.public_id]
    assert also(status="in_progress")["meta"]["total"] == 2
    assert also(status="in_progress")["meta"]["totals"]["sanctioned_paise"] == 120
    assert also(status="completed")["meta"]["total"] == 0


def test_departments_count_only_the_persons_works(client: Client) -> None:
    seed = Seed()
    member = person(seed, "a")
    office = {"en": "Water Authority"}
    seed.work("w1", implementing_office_name=office, proposed_by_person_id=member.id)
    seed.work("w2", implementing_office_name=office)
    [found] = get(client, "works/departments", proposed_by=member.public_id)["data"]
    assert found["works"] == 1


def test_a_merged_persons_works_belong_to_the_kept_person(client: Client) -> None:
    seed = Seed()
    kept, retired = person(seed, "kept"), person(seed, "retired")
    seed.work("new", proposed_by_person_id=kept.id)
    seed.work("old", proposed_by_person_id=retired.id)
    merge(seed, retired, kept)
    seed.cursor.execute("DELETE FROM person_current WHERE entity_id = %s", (retired.id,))
    for asked in (kept, retired):
        answer = get(client, "works", proposed_by=asked.public_id)
        assert answer["meta"]["total"] == 2
        assert {w["proposed_by"]["id"] for w in answer["data"]} == {kept.public_id}


def test_an_unknown_person_is_not_found(client: Client) -> None:
    seed = Seed()
    seed.work("w1")
    idle = person(seed, "idle")
    assert get(client, "works", proposed_by=idle.public_id)["data"] == []
    assert get(client, "works", 404, proposed_by="pap-person:nobody")["error"]["code"]
