"""Place links through the staff edit API: a local body's district (dated, one at a time),
the Assembly segment a ward or body lies in (whole means no other), and a ward's PIN codes.
A withdrawn or ended link stops being used by the public pages."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from django.core.cache import cache
from django.db import connection
from django.test import Client, override_settings

from pap.api.places import helpers
from pap.api.tests import pages
from pap.db.models import PlaceCurrent
from pap.ingest import ids
from pap.ingest.ledger import Ledger
from pap.staff import coverage
from pap.staff.edits import Editor
from pap.staff.tests.test_edits import ON, REASON, send, url

pytestmark = [pytest.mark.db, pytest.mark.django_db]

SOURCE = {
    "url": "https://example.org/gov/delimitation-2025",
    "title": "Delimitation order 2025",
    "publisher": "Test Delimitation Commission",
    "record_type": "delimitation_order",
}
LINK = ids.body_district(pages.BODY, pages.DISTRICT)
OTHER_DISTRICT = "ocd-division/country:in/state:kl/district:998"
AC78 = "ocd-division/country:in/state:kl/delimitation:2008/ac:78"


@pytest.fixture(autouse=True)
def _fresh_throttle() -> None:
    cache.clear()


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pages.add_district()
    pages.load(tmp_path)
    pages.read_after_load(monkeypatch)


def _place(public_id: str, kind: str, identity: dict[str, Any], row: dict[str, Any]) -> None:
    ledger = Ledger(connection.cursor(), connection.connection)
    ledger.act_as("importer")
    entity_id = ledger.entity(public_id, kind, "kl")
    ledger.identity(kind, entity_id, {"state_code": "kl", **identity})
    ledger.upsert_current("place_current", entity_id, public_id, "kl", row, {})


def other_district() -> None:
    _place(
        OTHER_DISTRICT,
        "district",
        {"lgd_code": "998"},
        {"place_type_code": "district", "name": {"en": "Otherdistrict"}, "slug": "otherdistrict"},
    )


def second_seat() -> None:
    _place(
        AC78,
        "constituency",
        {"seat_type_code": "ac", "eci_number": 78, "delimitation_year": 2008},
        {
            "place_type_code": "assembly_constituency",
            "seat_type_code": "ac",
            "eci_number": 78,
            "delimitation_year": 2008,
            "name": {"en": "Secondac"},
            "slug": "secondac",
        },
    )


def add(client: Client, kind: str, values: dict[str, Any]) -> Any:
    return send(
        client,
        "post",
        f"/staff/v1/kinds/{kind}/records",
        {"values": values, "reason": REASON, "source": SOURCE},
    )


def districts_of_body() -> list[str]:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT e.public_id FROM place_current p, unnest(p.district_ids) d "
            "JOIN entity e ON e.id = d WHERE p.public_id = %s ORDER BY 1",
            (pages.BODY,),
        )
        return [str(r[0]) for r in cursor.fetchall()]


def body() -> PlaceCurrent:
    return PlaceCurrent.objects.get(public_id=pages.BODY)


# ---------------------------------------------------------------- districts


@override_settings(**ON)
def test_withdrawn_district_link_leaves_the_pages(client: Client, loaded: None) -> None:
    assert districts_of_body() == [pages.DISTRICT]
    assert helpers.district_of(body()).public_id == pages.DISTRICT  # type: ignore[union-attr]
    gone = send(client, "delete", url(LINK), {"reason": REASON, "source": SOURCE})
    assert gone.status_code == 200, gone.json()
    assert districts_of_body() == []
    assert helpers.district_of(body()) is None
    district = PlaceCurrent.objects.get(public_id=pages.DISTRICT)
    assert body().entity_id not in helpers.district_body_ids(district.entity_id)
    back = send(client, "post", url(LINK, "/restore"), {"reason": REASON})
    assert back.status_code == 200, back.json()
    assert districts_of_body() == [pages.DISTRICT]


@override_settings(**ON)
def test_one_district_at_a_time_then_moved(client: Client, loaded: None) -> None:
    other_district()
    second = {"local_body_id": pages.BODY, "district_id": OTHER_DISTRICT, "from_on": "2031-06-01"}
    clash = add(client, "local_body_district", second)
    assert clash.status_code == 422, clash.json()
    assert "one district at a time" in json.dumps(clash.json())
    # End the old link the day the new one starts, then add the new one.
    ended = send(
        client,
        "patch",
        url(LINK),
        {"values": {"to_on": "2031-06-01"}, "reason": REASON, "source": SOURCE},
    )
    assert ended.status_code == 200, ended.json()
    moved = add(client, "local_body_district", second)
    assert moved.status_code == 201, moved.json()
    # Today (2032) the body is in the other district only, on the row and in the API.
    assert districts_of_body() == [OTHER_DISTRICT]
    assert helpers.district_of(body()).public_id == OTHER_DISTRICT  # type: ignore[union-attr]
    # Restoring an overlapping link is refused too.
    new_link = moved.json()["data"]["id"]
    send(client, "delete", url(new_link), {"reason": REASON})
    reopen = send(client, "delete", url(LINK, "/fields/to_on"), {"reason": REASON})
    assert reopen.status_code == 200, reopen.json()
    refused = send(client, "post", url(new_link, "/restore"), {"reason": REASON})
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "would_clash"


@override_settings(**ON)
def test_a_move_dated_in_the_future_does_not_count_yet(client: Client, loaded: None) -> None:
    """A body that moves district next year is still in its old one today: the new link
    has not started and the old one has not ended, on the row and in the API alike."""
    other_district()
    ended = send(
        client,
        "patch",
        url(LINK),
        {"values": {"to_on": "2040-04-01"}, "reason": REASON, "source": SOURCE},
    )
    assert ended.status_code == 200, ended.json()
    future = add(
        client,
        "local_body_district",
        {"local_body_id": pages.BODY, "district_id": OTHER_DISTRICT, "from_on": "2040-04-01"},
    )
    assert future.status_code == 201, future.json()
    assert districts_of_body() == [pages.DISTRICT]
    assert helpers.district_of(body()).public_id == pages.DISTRICT  # type: ignore[union-attr]
    other = PlaceCurrent.objects.get(public_id=OTHER_DISTRICT)
    assert body().entity_id not in helpers.district_body_ids(other.entity_id)


@override_settings(**ON)
def test_link_to_the_same_district_twice_is_refused(client: Client, loaded: None) -> None:
    again = add(
        client, "local_body_district", {"local_body_id": pages.BODY, "district_id": pages.DISTRICT}
    )
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "exists"


@override_settings(**ON)
def test_district_with_bodies_cannot_be_withdrawn(client: Client, loaded: None) -> None:
    refused = send(client, "delete", url(pages.DISTRICT), {"reason": REASON, "source": SOURCE})
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "still_used"


# ---------------------------------------------------------------- segments


@override_settings(**ON)
def test_whole_means_no_other_segment(client: Client, loaded: None) -> None:
    second_seat()
    refused = add(client, "place_overlap", {"place_id": pages.BODY, "assembly_seat_id": AC78})
    assert refused.status_code == 422, refused.json()
    assert "wholly" in json.dumps(refused.json())
    overlap = ids.overlap(pages.BODY, pages.AC77)
    part = send(
        client,
        "patch",
        url(overlap),
        {"values": {"overlap_kind_code": "part"}, "reason": REASON},
    )
    assert part.status_code == 200, part.json()
    added = add(
        client,
        "place_overlap",
        {
            "place_id": pages.BODY,
            "assembly_seat_id": AC78,
            "overlap_kind_code": "part",
            "electors_in_part": 400,
        },
    )
    assert added.status_code == 201, added.json()
    seats = {s.public_id for s in helpers.assembly_seats_of(body())}
    assert seats == {pages.AC77, AC78}
    # Now neither may claim the whole body.
    whole = send(
        client,
        "patch",
        url(overlap),
        {"values": {"overlap_kind_code": "whole"}, "reason": REASON},
    )
    assert whole.status_code == 422


@override_settings(**ON)
def test_withdrawn_segment_leaves_the_pages(client: Client, loaded: None) -> None:
    overlap = ids.overlap(pages.BODY, pages.AC77)
    assert pages.AC77 in {s.public_id for s in helpers.assembly_seats_of(body())}
    gone = send(client, "delete", url(overlap), {"reason": REASON})
    assert gone.status_code == 200, gone.json()
    assert helpers.assembly_seats_of(body()) == []
    seat = PlaceCurrent.objects.get(public_id=pages.AC77)
    assert body().entity_id not in helpers.descendant_ids(seat)


@override_settings(**ON)
def test_segment_must_be_an_assembly_seat(client: Client, loaded: None) -> None:
    refused = add(
        client, "place_overlap", {"place_id": pages.WARD3, "assembly_seat_id": pages.PC12}
    )
    assert refused.status_code == 400
    assert "assembly_seat_id" in refused.json()["error"]["details"]["fields"]


# ---------------------------------------------------------------- PIN codes


@override_settings(**ON)
def test_pin_codes_of_a_ward(client: Client, loaded: None) -> None:
    added = add(client, "pin_code_ward", {"ward_id": pages.WARD3, "pin_code": "682001"})
    assert added.status_code == 201, added.json()
    assert added.json()["data"]["id"] == ids.pin_ward(pages.WARD3, "682001")
    assert (
        add(client, "pin_code_ward", {"ward_id": pages.WARD3, "pin_code": "682001"}).json()[
            "error"
        ]["code"]
        == "exists"
    )
    for bad in ("012345", "68200", "6820011"):
        refused = add(client, "pin_code_ward", {"ward_id": pages.WARD3, "pin_code": bad})
        assert refused.status_code == 422, bad
    fixed = send(
        client,
        "patch",
        url(added.json()["data"]["id"]),
        {"values": {"pin_code": "682002"}, "reason": REASON},
    )
    assert fixed.status_code == 422 and fixed.json()["error"]["code"] == "part_of_id"
    found = client.get("/staff/v1/kinds/pin_code_ward/records?q=6820").json()["data"]["records"]
    assert [r["id"] for r in found] == [ids.pin_ward(pages.WARD3, "682001")]


@override_settings(**ON)
def test_the_coverage_grid_follows_only_links_in_use(client: Client, loaded: None) -> None:
    def inside(place: str) -> set[str]:
        with connection.cursor() as cursor:
            editor = Editor(cursor, connection.connection)
            found = coverage._inside(editor, editor.find_any(place))
            chains = coverage._containers(editor, [body().entity_id])[body().entity_id]
            seen = {str(i) for i in found}
            assert (str(editor.find_any(place)[0]) in {str(c) for c in chains}) == bool(seen)
            return seen

    assert inside(pages.DISTRICT) and inside(pages.AC77)
    ended = {"values": {"to_on": "2031-06-01"}, "reason": REASON, "source": SOURCE}
    assert send(client, "patch", url(LINK), ended).status_code == 200
    overlap = ids.overlap(pages.BODY, pages.AC77)
    assert send(client, "delete", url(overlap), {"reason": REASON}).status_code == 200
    assert not inside(pages.DISTRICT)
    assert str(body().entity_id) not in inside(pages.AC77)
