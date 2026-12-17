"""Adding places and posts through the staff edit API.

Seats, local bodies, wards and districts get the ID the loaders would mint, an identity row
and a first page row; the keys inside the ID are fixed once added and are cited like any
other value. A ward is its body, delimitation and number, so the same number in another
delimitation is another ward. A post's role must fit its place, and a place's posts are
withdrawn with it.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from django.core.cache import cache
from django.db import connection
from django.test import Client, override_settings

from pap.api.tests import pages
from pap.staff.tests.test_edits import ON, REASON, send, url

pytestmark = [pytest.mark.db, pytest.mark.django_db]

SOURCE = {
    "url": "https://example.org/lgd/2025",
    "title": "Local Government Directory extract",
    "publisher": "Test Local Government Directory",
    "record_type": "gazette",
}
STATE = "ocd-division/country:in/state:kl"
NEW_DISTRICT = f"{STATE}/district:997"
NEW_BODY = f"{STATE}/gp:999777"
NEW_WARD = f"{NEW_BODY}/delimitation:2025/ward:4"
NEW_AC = f"{STATE}/delimitation:2008/ac:90"


@pytest.fixture(autouse=True)
def _fresh_throttle() -> None:
    cache.clear()


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pages.add_district()
    pages.load(tmp_path)
    pages.read_after_load(monkeypatch)


def add(client: Client, kind: str, values: dict[str, Any], **extra: Any) -> Any:
    query = {k: v for k, v in extra.items() if k == "check"}
    body = {k: v for k, v in extra.items() if k != "check"}
    return send(
        client,
        "post",
        f"/staff/v1/kinds/{kind}/records",
        {"values": values, "reason": REASON, "source": SOURCE, **body},
        **query,
    )


def row(public_id: str) -> dict[str, Any] | None:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT place_type_code, name, slug, lgd_code, eci_number, seat_type_code, "
            "local_body_type_code, ward_number, delimitation_year, parent_pc_id, "
            "local_body_id FROM place_current WHERE public_id = %s",
            (public_id,),
        )
        found = cursor.fetchone()
    if found is None:
        return None
    keys = (
        "type",
        "name",
        "slug",
        "lgd",
        "eci",
        "seat_type",
        "body_type",
        "ward",
        "year",
        "parent",
        "body",
    )
    out = dict(zip(keys, found, strict=True))
    if isinstance(out["name"], str):
        out["name"] = json.loads(out["name"])
    return out


def claims(public_id: str) -> set[str]:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT DISTINCT c.field_key FROM claim c JOIN entity e ON e.id = c.entity_id "
            "WHERE e.public_id = %s",
            (public_id,),
        )
        return {str(r[0]) for r in cursor.fetchall()}


def new_body(client: Client) -> Any:
    return add(
        client,
        "local_body",
        {
            "type_code": "gp",
            "lgd_code": "999777",
            "name.en": "Newtown Grama Panchayat",
            "name.ml": "ന്യൂടൗൺ ഗ്രാമപഞ്ചായത്ത്",
        },
    )


def new_ward(client: Client, **values: Any) -> Any:
    return add(
        client,
        "ward",
        {"local_body_id": NEW_BODY, "delimitation_year": 2025, "ward_number": 4, **values},
    )


# ---------------------------------------------------------------- places


@override_settings(**ON)
def test_add_a_district_then_its_duplicates(client: Client, loaded: None) -> None:
    added = add(client, "district", {"lgd_code": "997", "name.en": "Newdistrict"})
    assert added.status_code == 201, added.json()
    assert added.json()["data"]["id"] == NEW_DISTRICT
    assert row(NEW_DISTRICT) == {
        "type": "district",
        "name": {"en": "Newdistrict"},
        "slug": "newdistrict",
        "lgd": None,
        "eci": None,
        "seat_type": None,
        "body_type": None,
        "ward": None,
        "year": None,
        "parent": None,
        "body": None,
    }
    assert {"lgd_code", "name.en"} <= claims(NEW_DISTRICT)
    same_id = add(client, "district", {"lgd_code": "997", "name.en": "Another"})
    assert same_id.status_code == 409 and same_id.json()["error"]["code"] == "exists"
    same_name = add(client, "district", {"lgd_code": "996", "name.en": "testdistrict"})
    assert same_name.status_code == 409
    assert same_name.json()["error"]["code"] == "possible_duplicate"
    forced = add(client, "district", {"lgd_code": "996", "name.en": "testdistrict"}, force_new=True)
    assert forced.status_code == 201, forced.json()
    bad_lgd = add(client, "district", {"lgd_code": "99-6", "name.en": "Dashdistrict"})
    assert bad_lgd.status_code == 422 and "lgd_code" in json.dumps(bad_lgd.json())


@override_settings(**ON)
def test_add_a_body_and_a_ward(client: Client, loaded: None) -> None:
    body = new_body(client)
    assert body.status_code == 201, body.json()
    assert row(NEW_BODY)["body_type"] == "gp"  # type: ignore[index]
    assert row(NEW_BODY)["lgd"] == "999777"  # type: ignore[index]
    ward = new_ward(client, **{"name.en": "Fish Market", "reservation_code": "women"})
    assert ward.status_code == 201, ward.json()
    assert ward.json()["data"]["id"] == NEW_WARD
    shown = row(NEW_WARD)
    assert shown is not None
    assert (shown["type"], shown["ward"], shown["year"], shown["slug"]) == (
        "ward",
        4,
        2025,
        "ward-4",
    )
    assert shown["body_type"] == "gp" and shown["name"] == {"en": "Fish Market"}
    # The same number in another delimitation is another ward, never the same one.
    older = add(
        client, "ward", {"local_body_id": NEW_BODY, "delimitation_year": 2015, "ward_number": 4}
    )
    assert older.status_code == 201, older.json()
    assert older.json()["data"]["id"] == f"{NEW_BODY}/delimitation:2015/ward:4"
    again = new_ward(client)
    assert again.status_code == 409 and again.json()["error"]["code"] == "exists"
    zero = add(
        client, "ward", {"local_body_id": NEW_BODY, "delimitation_year": 2025, "ward_number": 0}
    )
    assert zero.status_code == 422


@override_settings(**ON)
def test_the_keys_of_a_new_place_are_fixed(client: Client, loaded: None) -> None:
    new_body(client)
    new_ward(client)
    for public_id, field, value in (
        (NEW_WARD, "ward_number", 5),
        (NEW_WARD, "delimitation_year", 2015),
        (NEW_BODY, "lgd_code", "1"),
        (NEW_BODY, "type_code", "mty"),
    ):
        moved = send(client, "patch", url(public_id), {"values": {field: value}, "reason": REASON})
        assert moved.status_code == 422, (field, moved.content)
        assert moved.json()["error"]["code"] == "part_of_id"
    renamed = send(
        client, "patch", url(NEW_WARD), {"values": {"name.en": "Harbour"}, "reason": REASON}
    )
    assert renamed.status_code == 200, renamed.json()
    assert row(NEW_WARD)["name"] == {"en": "Harbour"}  # type: ignore[index]


@override_settings(**ON)
def test_no_ward_under_a_withdrawn_body(client: Client, loaded: None) -> None:
    new_body(client)
    gone = send(client, "delete", url(NEW_BODY), {"reason": REASON})
    assert gone.status_code == 200, gone.json()
    refused = new_ward(client)
    assert refused.status_code == 400
    assert "withdrawn" in json.dumps(refused.json())


@override_settings(**ON)
def test_add_an_assembly_seat_in_a_lok_sabha_seat(client: Client, loaded: None) -> None:
    seat = {
        "seat_type_code": "ac",
        "eci_number": 90,
        "delimitation_year": 2008,
        "name.en": "Newseat",
        "reservation_code": "general",
        "parent_pc_id": pages.PC12,
    }
    added = add(client, "constituency", seat)
    assert added.status_code == 201, added.json()
    shown = row(NEW_AC)
    assert shown is not None
    assert (shown["type"], shown["seat_type"], shown["eci"], shown["year"]) == (
        "assembly_constituency",
        "ac",
        90,
        2008,
    )
    assert shown["parent"] is not None
    # A Lok Sabha seat lies in no other seat; a seat's number is 1 or more.
    pc = add(
        client,
        "constituency",
        {
            "seat_type_code": "pc",
            "eci_number": 30,
            "delimitation_year": 2008,
            "name.en": "Newpc",
            "parent_pc_id": pages.PC12,
        },
    )
    assert pc.status_code == 422 and "parent_pc_id" in json.dumps(pc.json())
    zero = add(client, "constituency", {**seat, "eci_number": 0, "name.en": "Zeroseat"})
    assert zero.status_code == 422
    parent_ac = add(
        client, "constituency", {**seat, "eci_number": 91, "name.en": "X", "parent_pc_id": NEW_AC}
    )
    assert parent_ac.status_code == 400  # the parent must be a Lok Sabha seat
    twin = add(client, "constituency", {**seat, "eci_number": 92})
    assert twin.status_code == 409 and twin.json()["error"]["code"] == "possible_duplicate"


@override_settings(**ON)
def test_a_check_adds_nothing(client: Client, loaded: None) -> None:
    preview = add(
        client,
        "local_body",
        {"type_code": "gp", "lgd_code": "999777", "name.en": "Newtown Grama Panchayat"},
        check="1",
    )
    assert preview.status_code == 200 and preview.json()["data"]["saved"] is False
    assert row(NEW_BODY) is None
    with connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM entity WHERE public_id = %s", (NEW_BODY,))
        assert cursor.fetchone()[0] == 0


# ---------------------------------------------------------------- posts


@override_settings(**ON)
def test_a_post_must_fit_its_place(client: Client, loaded: None) -> None:
    new_body(client)
    new_ward(client)
    member = add(client, "post", {"place_id": NEW_WARD, "role_code": "ward_member"})
    assert member.status_code == 201, member.json()
    assert member.json()["data"]["id"] == f"pap-post:{NEW_WARD}#ward_member"
    assert claims(f"pap-post:{NEW_WARD}#ward_member") == {"role_code"}
    for place, role, where in (
        (NEW_WARD, "mla", "an Assembly seat"),
        (pages.PC12, "mla", "an Assembly seat"),
        (pages.AC77, "mp", "a Lok Sabha seat"),
        (NEW_BODY, "ward_member", "a ward"),
        (NEW_WARD, "minister", "a state"),
    ):
        wrong = add(client, "post", {"place_id": place, "role_code": role})
        assert wrong.status_code == 422, (role, wrong.content)
        assert where in json.dumps(wrong.json()), (role, wrong.json())
    again = add(client, "post", {"place_id": NEW_WARD, "role_code": "ward_member"})
    assert again.status_code == 409 and again.json()["error"]["code"] == "exists"


@override_settings(**ON)
def test_minister_and_committee_posts_are_keyed(client: Client, loaded: None) -> None:
    minister = add(
        client,
        "post",
        {"place_id": STATE, "role_code": "minister", "post_key": "Fisheries and Ports"},
    )
    assert minister.status_code == 201, minister.json()
    assert minister.json()["data"]["id"] == f"pap-post:{STATE}#minister:fisheries-and-ports"
    unnamed = add(
        client,
        "post",
        {"place_id": pages.BODY, "role_code": "standing_committee_member"},
    )
    assert unnamed.status_code == 422 and "committee" in json.dumps(unnamed.json())
    named = add(
        client,
        "post",
        {"place_id": pages.BODY, "role_code": "standing_committee_member", "post_key": "welfare"},
    )
    assert named.status_code == 201, named.json()


@override_settings(**ON)
def test_a_held_post_stays_and_posts_go_with_their_place(client: Client, loaded: None) -> None:
    held = f"pap-post:{pages.WARD3}#councillor"
    refused = send(client, "delete", url(held), {"reason": REASON})
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "still_used"

    new_body(client)
    new_ward(client)
    member = f"pap-post:{NEW_WARD}#ward_member"
    add(client, "post", {"place_id": NEW_WARD, "role_code": "ward_member"})
    alone = send(client, "delete", url(NEW_BODY), {"reason": REASON})
    assert alone.status_code == 409 and alone.json()["error"]["code"] == "has_children"
    assert member in alone.json()["error"]["details"]["children"]
    gone = send(client, "delete", url(NEW_BODY), {"reason": REASON, "cascade": True})
    assert gone.status_code == 200, gone.json()
    assert member in gone.json()["data"]["also"] and NEW_WARD in gone.json()["data"]["also"]
    assert row(NEW_WARD) is None and row(NEW_BODY) is None


@override_settings(**ON)
def test_find_posts(client: Client, loaded: None) -> None:
    found = client.get("/staff/v1/kinds/post/records?q=councillor").json()["data"]["records"]
    assert f"pap-post:{pages.WARD3}#councillor" in [r["id"] for r in found]
