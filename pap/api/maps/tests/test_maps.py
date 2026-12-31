"""The public map: settings, shapes and PIN codes, as readers get them (made-up places)."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote

import pytest
from django.core.cache import cache
from django.db import connection
from django.test import Client

from pap.accounts.tests.staff import make_user, signed_in
from pap.api.works.tests.seed import KERALA, STATE, Seed
from pap.ingest import ids
from pap.staff.tests.test_edits import ON, REASON, send
from pap.staff.tests.test_maps import act, added, change, ring, shape

pytestmark = [pytest.mark.db, pytest.mark.django_db]

AC77, AC78 = f"{KERALA}/delimitation:2008/ac:77", f"{KERALA}/delimitation:2008/ac:78"
PC, BODY = f"{KERALA}/delimitation:2008/pc:12", f"{KERALA}/gp:G1"
WARD = BODY + "/delimitation:2025/ward:"
ACCEPT = ("shape_missing", "neighbours_overlap", "rows_left_out")


@pytest.fixture(autouse=True)
def _on(settings: Any) -> None:
    cache.clear()
    for key, value in ON.items():
        setattr(settings, key, value)


@pytest.fixture
def seed() -> Seed:
    """Ward 1 is in both seats; ward 2 follows its local body into AC 77."""
    made = Seed()
    made.overlap("ward1", "ac")
    made.overlap("ward1", "other_ac")
    return made


@pytest.fixture
def admin() -> Client:
    return signed_in(make_user("map.admin"))


@pytest.fixture
def reader() -> Client:
    return Client()


def put(admin: Client, level: str, *features: dict[str, Any], **fields: Any) -> str:
    years = {"ward": "2025", "ac": "2008", "pc": "2008"}
    sent = {"level": level, "delimitation_year": years.get(level, ""), **fields}
    data = added(admin, *features, **sent)
    done = act(admin, data["id"], "publish", *ACCEPT)
    assert done.status_code == 200, done.json()
    return str(data["id"])


@pytest.fixture
def mapped(seed: Seed, admin: Client) -> Seed:
    put(admin, "ac", shape(ring(76.28, 9.98, 0.02), place_id=AC77), version_key="2008")
    put(admin, "local_body", shape(ring(76.28, 9.98, 0.02), place_id=BODY))
    put(admin, "ward", shape(ring(76.28), place_id=WARD + "1"))
    assert change(admin, enabled=True).status_code == 200
    return seed


def get(client: Client, path: str, status: int = 200, **params: Any) -> Any:
    response = client.get(f"/api/v1/map/{path}", params)
    assert response.status_code == status, response.content
    body = response.json()
    return body["data"] if status == 200 else body["error"]["code"]


def names(data: dict[str, Any]) -> list[str]:
    return [f["id"].rsplit("/", 1)[-1] for f in data["features"]]


def test_the_map_is_off_until_an_admin_turns_it_on(seed: Seed, reader: Client) -> None:
    assert get(reader, "config") == {"enabled": False, "state": STATE, "pin_search": False}
    assert get(reader, "shapes", 404, level="ac") == "map_off"
    assert get(reader, "pins/682011", 404) == "pin_search_off"


def test_pin_search_opens_without_the_map(seed: Seed, admin: Client, reader: Client) -> None:
    assert change(admin, pin_search=True).status_code == 409  # no PIN codes yet
    link_pin(seed, "682011", "ward1")
    link_pin(seed, "682012", "ward1")
    assert change(admin, pin_search=True).status_code == 200
    assert get(reader, "config") == {"enabled": False, "state": STATE, "pin_search": True}
    data = get(reader, "pins/682011")
    assert [w["id"] for w in data["wards"]] == [WARD + "1"] and data["message"] is None
    assert get(reader, "shapes", 404, level="ac") == "map_off"
    settings = admin.get("/staff/v1/settings/map").json()["data"]
    assert settings["pin_coverage"] == {"pin_codes": 2, "wards_with_a_pin": 1, "wards": 2}
    unknown = get(reader, "pins/682099")
    assert unknown["wards"] == [] and unknown["message"]["en"] and unknown["message"]["ml"]
    assert get(reader, "pins/682011", 404, state="tn") == "pin_search_off"


def test_the_map_can_be_on_with_pin_search_off(mapped: Seed, reader: Client) -> None:
    link_pin(mapped, "682011", "ward1")
    assert get(reader, "config")["enabled"] is True
    assert get(reader, "pins/682011", 404) == "pin_search_off"


def test_config_says_what_to_show(mapped: Seed, admin: Client, reader: Client) -> None:
    data = get(reader, "config")
    assert data["enabled"] is True
    assert data["levels"] == ["ac", "local_body", "ward"]
    assert data["background"] is None and data["start"] is None
    assert data["bounds"] == [76.28, 9.98, 76.3, 10.0]
    assert data["notice"]["en"] and data["notice"]["ml"]
    assert change(admin, background="osm", start_place=AC77).status_code == 200
    after = get(reader, "config")
    assert after["background"]["credit"] == "© OpenStreetMap contributors"
    assert after["start"]["id"] == AC77
    assert after["map_version"] != data["map_version"]
    # The answer never says who changed a setting or why.
    assert "Map Admin" not in json.dumps(after) and REASON not in json.dumps(after)


def test_a_start_place_that_lost_its_shape_opens_the_whole_area(
    mapped: Seed, admin: Client, reader: Client
) -> None:
    assert change(admin, start_place=AC77).status_code == 200
    uploads = admin.get("/staff/v1/map-uploads").json()["data"]["uploads"]
    seat = next(u["id"] for u in uploads if u["level"] == "ac")
    assert act(admin, seat, "take-back", "no_shape_left").status_code == 200
    data = get(reader, "config")
    assert data["enabled"] is True and data["start"] is None and data["bounds"]


def test_shapes_carry_their_name_source_and_credit(mapped: Seed, reader: Client) -> None:
    data = get(reader, "shapes", level="ward", within=BODY)
    assert names(data) == ["ward:1"]
    (feature,) = data["features"]
    about = feature["properties"]
    assert feature["geometry"]["type"] == "MultiPolygon"
    assert feature["bbox"] == [76.28, 9.98, 76.29, 9.99]
    assert about["number"] == 1 and about["slug"] == "ward-1"
    assert about["provisional"] is True
    assert about["boundary"]["source"] == data["sources"][0]["source"]
    assert [s["id"] for s in about["assembly_seats"]] == [AC77, AC78]
    assert [m["id"] for m in data["missing"]] == [WARD + "2"]
    # The licence is not known, so the shapes are not offered as a download.
    assert data["open_download"] is False


def test_a_split_ward_is_whole_and_once_in_each_seat(mapped: Seed, reader: Client) -> None:
    in_77 = get(reader, "shapes", level="ward", within=AC77)
    in_78 = get(reader, "shapes", level="ward", within=AC78)
    assert names(in_77) == names(in_78) == ["ward:1"]
    assert in_77["features"][0]["geometry"] == in_78["features"][0]["geometry"]
    assert [m["id"] for m in in_78["missing"]] == []


def test_one_place_and_seats_of_a_bigger_area(mapped: Seed, reader: Client) -> None:
    assert names(get(reader, "shapes", level="self", within=WARD + "1")) == ["ward:1"]
    alone = get(reader, "shapes", level="self", within=PC)
    assert alone["features"] == [] and alone["missing"][0]["id"] == PC
    assert alone["open_download"] is False
    places: list[dict[str, Any]] = [{}, {"within": PC}]
    for params in places:
        seats = get(reader, "shapes", level="ac", **params)
        assert names(seats) == ["ac:77"] and seats["missing"][0]["id"] == AC78
    assert names(get(reader, "shapes", level="local_body", within=PC)) == ["gp:G1"]


@pytest.mark.parametrize(
    ("params", "status"),
    [
        ({}, 400),
        ({"level": "street"}, 400),
        ({"level": "self"}, 400),
        ({"level": "ward"}, 400),
        ({"level": "ward", "within": PC}, 400),
        ({"level": "local_body"}, 400),
        ({"level": "ac", "state": "KL!"}, 400),
        ({"level": "ac", "within": f"{KERALA}/delimitation:2008/ac:999"}, 404),
    ],
)
def test_a_wrong_question_is_refused(
    mapped: Seed, reader: Client, params: dict[str, Any], status: int
) -> None:
    get(reader, "shapes", status, **params)


def test_a_level_that_is_off_is_refused_here_too(
    mapped: Seed, admin: Client, reader: Client
) -> None:
    assert change(admin, levels=["ac"]).status_code == 200
    assert get(reader, "shapes", 404, level="ward", within=BODY) == "level_off"
    assert get(reader, "shapes", 404, level="self", within=WARD + "1") == "level_off"
    assert names(get(reader, "shapes", level="ac")) == ["ac:77"]


def test_waiting_and_hidden_shapes_never_reach_a_reader(
    mapped: Seed, admin: Client, reader: Client
) -> None:
    before = get(reader, "config")["map_version"]
    added(admin, shape(ring(76.29), place_id=WARD + "2"))
    assert names(get(reader, "shapes", level="ward", within=BODY)) == ["ward:1"]
    assert get(reader, "config")["map_version"] == before
    # The source of ward 1's shape becomes link-only.
    source = get(reader, "shapes", level="ward", within=BODY)["sources"][0]["source"]
    path = f"/staff/v1/records/{quote(_source_id(source), safe='')}"
    body = {"values": {"publishable": False}, "reason": REASON}
    done = send(admin, "patch", path, body)
    assert done.status_code == 200, done.json()
    assert get(reader, "config") == {"enabled": False, "state": STATE, "pin_search": False}
    hidden = get(reader, "shapes", level="ward", within=BODY)
    assert hidden["features"] == [] and hidden["sources"] == []
    counts = admin.get("/staff/v1/settings/map").json()["data"]
    assert counts["places_with_hidden_shapes"] == 3


def _source_id(hash12: str) -> str:
    with connection.cursor() as cursor:
        cursor.execute("SELECT public_id FROM source_current WHERE hash12 = %s", (hash12,))
        return str(cursor.fetchone()[0])


def test_answers_for_the_current_version_are_kept_longer(mapped: Seed, reader: Client) -> None:
    version = get(reader, "config")["map_version"]
    path = "/api/v1/map/shapes"
    current = reader.get(path, {"level": "ac", "v": version})
    assert "max-age=3600" in current["Cache-Control"]
    assert "max-age=3600" not in reader.get(path, {"level": "ac", "v": "old"})["Cache-Control"]
    again = reader.get(
        path, {"level": "ac", "v": version}, headers={"If-None-Match": current["ETag"]}
    )
    assert again.status_code == 304 and "max-age=3600" in again["Cache-Control"]


def link_pin(seed: Seed, pin: str, place: str) -> None:
    ward = seed.places[place]
    item = seed.entity(ids.pin_ward(ward.public_id, pin), "pin_code_ward")
    seed.ledger.identity(
        "pin_code_ward", item.id, {"state_code": STATE, "pin_code": pin, "ward_id": ward.id}
    )


def test_a_pin_lists_every_ward_it_reaches(mapped: Seed, admin: Client, reader: Client) -> None:
    assert get(reader, "pins/682011", 404) == "pin_search_off"
    link_pin(mapped, "682011", "ward1")
    link_pin(mapped, "682011", "ward2")
    assert change(admin, pin_search=True).status_code == 200
    data = get(reader, "pins/682011")
    assert [w["id"] for w in data["wards"]] == [WARD + "1", WARD + "2"]
    assert [w["has_shape"] for w in data["wards"]] == [True, False]
    assert data["wards"][0]["local_body"]["id"] == BODY
    # Everything the website needs to link the ward, its body and its seat (issue #129).
    assert "slug" in data["wards"][0] and "slug" in data["wards"][0]["local_body"]
    assert all("slug" in seat for w in data["wards"] for seat in w["assembly_seats"])
    assert get(reader, "pins/682099")["wards"] == []
    for wrong in ("68201", "082011", "68201a"):
        get(reader, f"pins/{wrong}", 400)


def test_the_public_login_can_read_the_map_and_nothing_private(
    mapped: Seed, admin: Client, reader: Client
) -> None:
    link_pin(mapped, "682011", "ward1")
    assert change(admin, pin_search=True).status_code == 200
    with connection.cursor() as cursor:
        cursor.execute("SET LOCAL ROLE pap_read")
        for table in ("map_upload", "map_upload_item", "map_upload_event", "map_setting"):
            cursor.execute(
                "SELECT has_table_privilege('pap_read', %s, 'SELECT'), "
                "has_table_privilege('pap_read', %s, 'INSERT')",
                (table, table),
            )
            assert cursor.fetchone() == (False, False), table
    assert get(reader, "config")["enabled"] is True
    assert names(get(reader, "shapes", level="ward", within=BODY)) == ["ward:1"]
    assert len(get(reader, "pins/682011")["wards"]) == 1
    with connection.cursor() as cursor:
        cursor.execute("RESET ROLE")
