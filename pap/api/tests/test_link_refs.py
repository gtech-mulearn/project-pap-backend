"""Everything a site needs to link a place or a person comes with the reference (issue #129).

A ward's slug is only `ward-3`, so a ward names its local body too. A slug two people have is
marked, so the site links them by ID. Neither may cost a query per row.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext

from pap.api.tests import pages
from pap.api.works.tests.seed import Seed
from pap.api.works.tests.test_proposed_by import merge, person
from pap.db.models import PersonCurrent, PlaceCurrent

pytestmark = [pytest.mark.db, pytest.mark.django_db]


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pages.load(tmp_path)
    pages.read_after_load(monkeypatch)


def slug_of(place_id: str) -> str | None:
    return PlaceCurrent.objects.get(public_id=place_id).slug


def check_place(ref: dict[str, Any]) -> None:
    assert ref["slug"] == slug_of(ref["id"]) is not None
    if "/ward:" in ref["id"]:
        body = ref["local_body"]
        assert ref["id"].startswith(body["id"]) and body["slug"] == slug_of(body["id"])
    else:
        assert "local_body" not in ref


def test_every_place_reference_can_be_linked(client: Client, loaded: None) -> None:
    people = pages.get(client, "people")["data"]
    places = [row["place"] for row in people]
    assert any("/ward:" in p["id"] for p in places)
    places += [row["local_body"] for row in people if row["local_body"]]
    for row in people:
        page = pages.get(client, f"people/{row['person']['id']}")["data"]
        places += [o["place"] for o in page["offices"]]
        places += [e["seat"] for e in page["elections"]]
    reps = pages.get(client, f"places/{pages.WARD3}/representatives", level="all")["data"]
    places += [r["for_place"] for r in reps]
    places += [c["seat"] for c in pages.get(client, "contests")["data"]]
    ward = pages.get(client, f"places/{pages.WARD3}")["data"]
    places += [ward["local_body"], *ward["assembly_seats"], *ward["districts"]]
    for work in pages.get(client, "works")["data"]:
        places += pages.get(client, f"works/{work['id']}")["data"]["places"]
    for ref in places:
        check_place(ref)


def test_search_says_which_local_body_a_ward_is_in(client: Client, loaded: None) -> None:
    ward = PlaceCurrent.objects.get(public_id=pages.WARD3)
    name = (ward.name or {})["en"]
    found = pages.get(client, "search", q=name, type="place")["data"]
    hit = next(r for r in found if r["id"] == pages.WARD3)
    assert hit["local_body"]["id"] == pages.BODY
    assert hit["local_body"]["slug"] == slug_of(pages.BODY)
    assert hit["slug_is_shared"] is None
    for hit in pages.get(client, "search", q="Test", type="person")["data"]:
        assert hit["local_body"] is None
        for role in hit["roles"]:
            check_place(role["place"])


def test_a_shared_slug_is_marked_wherever_the_person_is_listed(
    client: Client, loaded: None
) -> None:
    listed = [r["person"] for r in pages.get(client, "people")["data"]]
    one, two = list(dict.fromkeys(p["id"] for p in listed))[:2]
    slug = PersonCurrent.objects.get(public_id=one).slug
    PersonCurrent.objects.filter(public_id=two).update(slug=slug)
    slugs = dict(PersonCurrent.objects.values_list("public_id", "slug"))
    times = Counter(slugs.values())

    seen: dict[str, set[bool]] = {}

    def look(value: Any) -> None:
        if isinstance(value, dict):
            if value.get("slug_is_shared") is not None:
                seen.setdefault(value["id"], set()).add(value["slug_is_shared"])
            value = list(value.values())
        if isinstance(value, list):
            for item in value:
                look(item)

    calls: list[tuple[str, dict[str, Any]]] = [
        ("people", {}),
        ("places", {}),
        ("contests", {}),
        ("search", {"q": "Test", "type": "person"}),
        (f"people/{one}", {}),
        (f"places/{pages.WARD3}/representatives", {"level": "all"}),
        (f"places/{pages.AC77}/terms", {}),
    ]
    for path, params in calls:
        seen.clear()
        look(pages.get(client, path, **params))
        assert seen, path
        for person_id, marks in seen.items():
            assert marks == {times[slugs[person_id]] > 1}, (path, person_id)


def test_a_merged_duplicate_does_not_make_a_slug_shared(client: Client) -> None:
    seed = Seed()
    kept, retired = person(seed, "kept"), person(seed, "retired")
    PersonCurrent.objects.filter(entity_id__in=[kept.id, retired.id]).update(slug="one-slug")
    path = f"people/{kept.public_id}"
    assert pages.get(client, path)["data"]["slug_is_shared"] is True
    merge(seed, retired, kept)
    assert pages.get(client, path)["data"]["slug_is_shared"] is False


@pytest.mark.parametrize(
    ("path", "params"),
    [("people", {}), ("search", {"q": "Test", "type": "person"}), ("contests", {})],
)
def test_a_longer_list_asks_no_more_queries(
    client: Client, loaded: None, path: str, params: dict[str, Any]
) -> None:
    def queries(limit: int) -> tuple[int, int]:
        with CaptureQueriesContext(connection) as seen:
            rows = pages.get(client, path, limit=limit, **params)["data"]
        return len(seen), len(rows)

    (few, _), (many, rows) = queries(1), queries(100)
    assert rows > 1 or path == "contests"
    assert many == few


def test_promises_by_issuer_and_election(client: Client, loaded: None) -> None:
    card = pages.get(client, "manifestos")["data"][0]
    issuer = card["issuer"]["id"]
    # The list row says what the manifesto is about, as its own page does.
    page = pages.get(client, f"manifestos/{quote(card['id'], safe='')}")["data"]
    assert card["topics"] == page["topics"]
    assert [t["code"] for t in card["topics"]] == ["environment", "housing"]
    assert all(t["label"]["en"] and t["count"] == 1 for t in card["topics"])

    every = pages.get(client, "promises", issuer=issuer, election=pages.ELECTION)
    assert every["meta"]["total"] == 2
    one = pages.get(client, "promises", issuer=issuer, topic="housing")
    assert one["meta"]["total"] == 1 and sum(one["meta"]["status_counts"].values()) == 1
    status = one["data"][0]["status"]
    asked = {"issuer": issuer, "topic": "housing", "status": status}
    assert client.get("/api/v1/promises", asked).json()["meta"]["total"] == 1
    unknown: list[dict[str, Any]] = [{"issuer": "pap-party:none"}, {"election": "pap-none"}]
    for other in unknown:
        empty = pages.get(client, "promises", **other)["meta"]
        assert empty["total"] == 0 and empty["status_counts"] == {}
