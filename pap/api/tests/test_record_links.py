"""Links between records that the pages follow (22 Dec 2026).

A person page lists the manifestos the person stood on: their party's for each election
contested, or the manifesto of a front the party was in on counting day. A party page lists
its fronts and manifestos; a front page lists its parties and counts their seats. A Lok Sabha
seat lists its Assembly seats. One rule for every party (rule 9).
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest
from django.test import Client

from pap.api.tests import pages

pytestmark = [pytest.mark.db, pytest.mark.django_db]

TPA = "pap-party:in/tpa"
TF = "pap-front:in/tf"


def _candidate_one(client: Client) -> Any:
    mla = pages.get(client, "people", level="mla")["data"][0]
    return pages.get(client, f"people/{mla['person']['id']}")["data"]


def _load(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **manifesto: Any) -> None:
    data = pages.rows()
    data["Manifestos"][0].update(manifesto)
    pages.load(tmp_path, data)
    pages.read_after_load(monkeypatch)


def test_person_lists_the_manifesto_of_their_party(
    client: Client, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _load(tmp_path, monkeypatch)
    person = _candidate_one(client)
    assert [m["via"] for m in person["manifestos"]] == ["party"]
    card = person["manifestos"][0]
    assert card["issuer"]["id"] == TPA
    assert card["through_party"]["id"] == TPA
    assert card["through_front"] is None
    assert card["election"]["id"] == pages.ELECTION
    assert card["promise_count"] == 2
    assert len(card["contests"]) == 1
    assert person["coverage"]["promises"] == "available"


def test_person_lists_the_manifesto_of_their_partys_front(
    client: Client, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _load(tmp_path, monkeypatch, issuer_type="Front", issuer="TF")
    person = _candidate_one(client)
    assert [m["via"] for m in person["manifestos"]] == ["front"]
    card = person["manifestos"][0]
    assert card["issuer"]["id"] == TF
    assert card["through_party"]["id"] == TPA
    assert card["through_front"]["id"] == TF
    # The same manifesto and its promises, filtered by person.
    found = pages.get(client, "manifestos", person=person["id"])
    assert [m["id"] for m in found["data"]] == [card["id"]]
    assert pages.get(client, "promises", person=person["id"])["meta"]["total"] == 2
    pages.get(client, "manifestos", status=404, person="pap-person:nobody")


def test_front_membership_must_hold_on_counting_day(
    client: Client, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A party that joined the front after the count did not stand on its manifesto."""
    data = pages.rows()
    data["Manifestos"][0].update(issuer_type="Front", issuer="TF")
    data["Alliance members"][0]["from_on"] = date(2031, 6, 1)  # count was 4 May 2031
    pages.load(tmp_path, data)
    pages.read_after_load(monkeypatch)
    person = _candidate_one(client)
    assert person["manifestos"] == []
    assert person["coverage"]["promises"] == "not_added_yet"


def test_independent_has_no_party_manifesto(
    client: Client, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _load(tmp_path, monkeypatch)
    people = pages.get(client, "search", q="Test Candidate Two")["data"]
    two = next(p for p in people if p["type"] == "person")
    assert pages.get(client, f"people/{two['id']}")["data"]["manifestos"] == []


def test_party_and_front_pages_link_each_other(
    client: Client, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _load(tmp_path, monkeypatch)
    party = pages.get(client, f"parties/{TPA}")["data"]
    assert party["kind"] == "party"
    assert party["members"] is None
    assert [f["front"]["id"] for f in party["fronts"]] == [TF]
    assert party["fronts"][0]["from_on"]["value"] == "2030-01-01"
    assert party["fronts"][0]["is_current"] is True
    assert [m["issuer"]["id"] for m in party["manifestos"]] == [TPA]

    front = pages.get(client, f"parties/{TF}")["data"]
    assert front["kind"] == "front"
    assert front["fronts"] is None
    assert [m["party"]["id"] for m in front["members"]] == [TPA]
    # A front counts the seats and holders of its parties.
    assert front["seats"] == party["seats"]
    assert [r["person"]["id"] for r in front["representatives"]] == [
        r["person"]["id"] for r in party["representatives"]
    ]
    kinds = {p["id"]: p.get("kind") for p in pages.get(client, "parties")["data"]}
    assert kinds[TPA] == "party" and kinds[TF] == "front"


def test_lok_sabha_seat_lists_its_assembly_seats(
    client: Client, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _load(tmp_path, monkeypatch)
    seat = pages.get(client, f"places/{pages.PC12}")["data"]
    assert pages.AC77 in [s["id"] for s in seat["assembly_seats"]]


def test_a_person_page_answers_to_a_unique_slug(
    client: Client, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _load(tmp_path, monkeypatch)
    person = _candidate_one(client)
    by_slug = pages.get(client, f"people/{person['slug']}")["data"]
    assert by_slug["id"] == person["id"]
    pages.get(client, "people/no-such-slug", status=404)


def test_a_shared_slug_answers_409_with_each_persons_id(
    client: Client, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pap.db.models import PersonCurrent

    _load(tmp_path, monkeypatch)
    first, second = PersonCurrent.objects.order_by("public_id")[:2]
    PersonCurrent.objects.filter(entity_id=second.entity_id).update(slug=first.slug)
    body = pages.get(client, f"people/{first.slug}", status=409)
    assert body["error"]["code"] == "shared_slug"
    assert sorted(p["id"] for p in body["error"]["details"]["people"]) == sorted(
        [first.public_id, second.public_id]
    )


def test_places_filter_by_exact_slug(
    client: Client, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _load(tmp_path, monkeypatch)
    ac = pages.get(client, f"places/{pages.AC77}")["data"]
    rows = pages.get(client, "places", slug=ac["slug"])["data"]
    assert [r["id"] for r in rows] == [pages.AC77]
    assert pages.get(client, "places", slug="no-such-place")["data"] == []
