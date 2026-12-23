"""The map in the console: shapes wait for an admin, going back, and the settings.

Made-up places and square shapes only (pap/api/works/tests/seed.py).
"""

from __future__ import annotations

import json
from typing import Any
from uuid import UUID

import pytest
from django.core.cache import cache
from django.test import Client, override_settings

from pap.accounts.tests.staff import make_user, signed_in
from pap.api.works.tests.seed import KERALA, STATE, Seed
from pap.ingest.ledger import verify_chain
from pap.staff import maps
from pap.staff.edits import EditError
from pap.staff.tests.test_edits import ON, REASON, send, url
from pap.staff.tests.test_files import BOW_TIE, one, upload
from pap.staff.tests.test_new_places import SOURCE
from pap.staff.tests.test_permissions import _state

pytestmark = [pytest.mark.db, pytest.mark.django_db]

UPLOADS = "/staff/v1/map-uploads"
SETTINGS = "/staff/v1/settings/map"
LINK_ONLY = {**SOURCE, "url": "https://example.org/restricted", "link_only": True}


@pytest.fixture(autouse=True)
def _on(settings: Any) -> None:
    cache.clear()
    for key, value in ON.items():
        setattr(settings, key, value)


@pytest.fixture
def seed() -> Seed:
    made = Seed()
    made.cursor.execute(
        "INSERT INTO external_id (state_code, entity_id, system_code, external_key) "
        "VALUES (%s, %s, 'sec_local_body', 'G07001')",
        (STATE, made.places["body"].id),
    )
    return made


@pytest.fixture
def editor() -> Client:
    return signed_in(make_user("map.editor", (("editor", STATE),)))


@pytest.fixture
def admin() -> Client:
    return signed_in(make_user("map.admin"))


def ring(x: float, y: float = 9.98, size: float = 0.01) -> list[list[float]]:
    return [[x, y], [x + size, y], [x + size, y + size], [x, y + size], [x, y]]


W1, W2 = ring(76.28), ring(76.29)


def shape(rings: Any, **properties: Any) -> dict[str, Any]:
    geometry = {"type": "Polygon", "coordinates": [rings]}
    return {"type": "Feature", "properties": properties, "geometry": geometry}


def ward(number: int, rings: Any, **extra: Any) -> dict[str, Any]:
    return shape(rings, sec_code="G07001", ward_number=number, **extra)


def file(*features: dict[str, Any]) -> bytes:
    return json.dumps({"type": "FeatureCollection", "features": list(features)}).encode()


def add(client: Client, *features: dict[str, Any], **fields: Any) -> Any:
    form = {
        "level": "ward",
        "delimitation_year": "2025",
        "version_key": "2025",
        "is_provisional": "true",
        "source": SOURCE,
        **fields,
    }
    return upload(client, UPLOADS, "wards.geojson", file(*features), **form)


def added(client: Client, *features: dict[str, Any], **fields: Any) -> dict[str, Any]:
    response = add(client, *features, **fields)
    assert response.status_code == 201, response.json()
    return dict(response.json()["data"])


def act(client: Client, upload_id: str, action: str, *accept: str, **query: str) -> Any:
    body: dict[str, Any] = {"reason": REASON}
    if accept:
        body["accept_warnings"] = list(accept)
    return send(client, "post", f"{UPLOADS}/{upload_id}/{action}", body, **query)


def code(response: Any) -> str:
    return str(response.json()["error"]["code"])


def shown(seed: Seed, place: str) -> str | None:
    found = one(
        "SELECT b.version_key FROM place_current p LEFT JOIN boundary b ON b.id = p.boundary_id "
        "WHERE p.entity_id = %s",
        seed.places[place].id,
    )
    return None if found is None else found[0]


def problems(data: dict[str, Any]) -> dict[int | None, str]:
    return {p["row"]: p["code"] for p in data["problems"]}


# ---------------------------------------------------------------- publish and go back


def test_an_upload_waits_for_an_admin_and_can_be_taken_back(
    seed: Seed, editor: Client, admin: Client
) -> None:
    first = added(editor, ward(1, W1), ward(2, W2))
    assert first["status"] == "waiting"
    assert first["counts"] == {"read": 2, "ready": 2, "same": 0, "refused": 0}
    assert shown(seed, "ward1") is None  # nothing is public yet
    assert one("SELECT count(*) FROM boundary") == (0,)

    refused = act(editor, first["id"], "publish")
    assert (refused.status_code, code(refused)) == (403, "role_required")
    assert act(admin, first["id"], "publish", check="1").status_code == 200
    assert shown(seed, "ward1") is None  # a check saves nothing
    done = act(admin, first["id"], "publish")
    assert done.status_code == 200, done.json()
    assert done.json()["data"]["published"] == 2
    assert (shown(seed, "ward1"), shown(seed, "ward2")) == ("2025", "2025")
    again = act(admin, first["id"], "publish")
    assert (again.status_code, code(again)) == (409, "already_published")

    # The same file again adds nothing.
    same = add(editor, ward(1, W1), ward(2, W2))
    assert same.status_code == 200
    assert same.json()["data"]["status"] == "unchanged"

    # A newer version is shown, going back shows the earlier one, and it can be shown again.
    second = added(editor, ward(1, ring(76.28, size=0.0099)), version_key="2025-b")
    assert act(admin, second["id"], "publish").status_code == 200
    assert (shown(seed, "ward1"), shown(seed, "ward2")) == ("2025-b", "2025")
    # Taking back the older upload: ward 1 keeps the newer shape, ward 2 is left with none.
    held = act(admin, first["id"], "take-back")
    assert (held.status_code, code(held)) == (409, "warnings_not_accepted")
    assert shown(seed, "ward2") == "2025"
    back = act(admin, second["id"], "take-back")
    assert back.status_code == 200, back.json()
    assert back.json()["data"]["effect"] == {
        "earlier_shape_shown": 1,
        "no_shape": 0,
        "unchanged": 0,
    }
    assert shown(seed, "ward1") == "2025"
    assert act(admin, second["id"], "publish").status_code == 200
    assert shown(seed, "ward1") == "2025-b"
    assert one("SELECT count(*) FROM boundary") == (3,)

    twice = act(admin, second["id"], "take-back")
    assert twice.status_code == 200
    twice = act(admin, second["id"], "take-back")
    assert (twice.status_code, code(twice)) == (409, "not_published")
    assert verify_chain(seed.ledger.cursor) == []


def test_taking_back_the_first_set_leaves_no_shape_and_an_older_one_changes_nothing(
    seed: Seed, editor: Client, admin: Client
) -> None:
    first = added(editor, ward(1, W1))
    assert act(admin, first["id"], "publish", "shape_missing").status_code == 200
    second = added(editor, ward(1, ring(76.28, size=0.0099)), version_key="b")
    assert act(admin, second["id"], "publish", "shape_missing").status_code == 200
    older = act(admin, first["id"], "take-back")
    assert older.status_code == 200, older.json()
    assert [w["code"] for w in older.json()["data"]["warnings"]] == ["nothing_public_changes"]
    assert shown(seed, "ward1") == "b"
    last = act(admin, second["id"], "take-back")
    assert (last.status_code, code(last)) == (409, "warnings_not_accepted")
    assert shown(seed, "ward1") == "b"
    assert act(admin, second["id"], "take-back", "no_shape_left").status_code == 200
    assert shown(seed, "ward1") is None


def test_publish_checks_again_what_changed_since_the_upload(
    seed: Seed, editor: Client, admin: Client
) -> None:
    one_, two = (
        added(editor, ward(1, W1), ward(2, W2)),
        added(editor, ward(1, ring(76.28, size=0.0098)), version_key="b"),
    )
    assert act(admin, one_["id"], "publish").status_code == 200
    stale = act(admin, two["id"], "publish", "shape_missing")
    assert (stale.status_code, code(stale)) == (409, "out_of_date")
    # A place withdrawn after the check: nothing of the upload is published.
    three = added(
        editor,
        ward(1, ring(76.28, size=0.0097)),
        ward(2, ring(76.29, size=0.0097)),
        version_key="c",
    )
    gone = send(
        editor,
        "delete",
        url(seed.places["ward2"].public_id),
        {"reason": REASON, "source": SOURCE, "cascade": True},
    )
    assert gone.status_code == 200, gone.json()
    late = act(admin, three["id"], "publish")
    assert (late.status_code, code(late)) == (409, "out_of_date")
    assert shown(seed, "ward1") == "2025"


def test_a_publish_that_fails_halfway_saves_nothing(
    seed: Seed, editor: Client, admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    waiting = added(editor, ward(1, W1), ward(2, W2))
    real, calls = maps._insert, []

    def failing(*args: Any) -> UUID:
        calls.append(1)
        if len(calls) == 2:
            raise EditError(500, "broken", "stop here")
        return real(*args)

    monkeypatch.setattr(maps, "_insert", failing)
    assert act(admin, waiting["id"], "publish").status_code == 500
    assert one("SELECT count(*) FROM boundary") == (0,)
    monkeypatch.undo()
    assert act(admin, waiting["id"], "publish").status_code == 200


def test_a_link_only_source_cannot_be_published(seed: Seed, editor: Client, admin: Client) -> None:
    waiting = added(editor, ward(1, W1), ward(2, W2), source=LINK_ONLY)
    answer = act(admin, waiting["id"], "publish")
    assert (answer.status_code, code(answer)) == (409, "source_link_only")


def test_an_editor_works_only_in_their_state(seed: Seed, admin: Client) -> None:
    _state("tn")
    other = signed_in(make_user("tn.editor", (("editor", "tn"),)))
    answer = add(other, ward(1, W1))
    assert (answer.status_code, code(answer)) == (403, "out_of_scope")


# ---------------------------------------------------------------- the check


def test_the_report_names_every_shape_it_cannot_use(seed: Seed, editor: Client) -> None:
    ward2 = seed.places["ward2"].public_id
    data = added(
        editor,
        ward(1, W1),
        ward(9, W2),  # no such ward
        shape(W2, ward_name="Kaloor"),  # a name is never enough
        shape(W2, ward_number=2),  # nor is a ward number alone
        shape(BOW_TIE, place_id=ward2),
        shape([[p[1], p[0]] for p in W2], place_id=ward2),
        shape(ring(72.0), place_id=ward2),
        ward(2, W2, is_partial=True),
        {"type": "Feature", "properties": {"place_id": ward2}, "geometry": None},
        shape(W2, place_id=seed.places["body"].public_id),
    )
    assert data["counts"] == {"read": 10, "ready": 1, "same": 0, "refused": 9}
    found = problems(data)
    assert found[2] == "unknown_place"
    assert found[3] == found[4] == "no_identifier"
    # The rows naming ward 2 twice are refused as doubles before their shapes are read.
    assert found[5] == found[6] == found[7] == found[9] == "twice"
    assert found[8] == "partial"
    assert found[10] == "unknown_place"
    assert found[None] == "shape_missing"
    assert {w["code"] for w in data["warnings"]} == {"rows_left_out", "shape_missing"}


@pytest.mark.parametrize(
    ("rings", "expected"),
    [
        (BOW_TIE, "invalid_shape"),
        ([[p[1], p[0]] for p in W2], "swapped"),
        (ring(72.0), "outside_state"),
        ([], "bad_shape"),
        (W2[:-1], "bad_shape"),
    ],
)
def test_a_bad_shape_is_refused_with_its_reason(
    seed: Seed, editor: Client, rings: Any, expected: str
) -> None:
    bad = {
        "type": "Feature",
        "properties": {"place_id": seed.places["ward2"].public_id},
        "geometry": {"type": "Polygon", "coordinates": [rings]},
    }
    assert problems(added(editor, ward(1, W1), bad))[2] == expected
    alone = add(editor, bad)
    assert (alone.status_code, code(alone)) == (422, "nothing_usable")


def test_islands_and_holes_are_drawn_as_they_are(seed: Seed, editor: Client, admin: Client) -> None:
    hole = ring(76.283, 9.983, 0.002)[::-1]
    islands = {
        "type": "Feature",
        "properties": {"sec_code": "g07001", "ward_number": 1.0},
        "geometry": {"type": "MultiPolygon", "coordinates": [[W1, hole], [ring(76.31)]]},
    }
    data = added(editor, islands, ward(2, W2))
    assert data["problems"] == []
    assert act(admin, data["id"], "publish").status_code == 200
    assert one(
        "SELECT ST_NumGeometries(geometry), ST_NRings(geometry) FROM boundary b "
        "JOIN place_current p ON p.boundary_id = b.id WHERE p.entity_id = %s",
        seed.places["ward1"].id,
    ) == (2, 3)


def test_wards_of_another_delimitation_are_refused(seed: Seed, editor: Client) -> None:
    by_id = add(
        editor, shape(W1, place_id=seed.places["ward1"].public_id), delimitation_year="2020"
    )
    assert by_id.status_code == 422
    assert by_id.json()["error"]["details"]["problems"][0]["code"] == "wrong_year"
    by_number = add(editor, ward(1, W1), delimitation_year="2020")
    assert by_number.json()["error"]["details"]["problems"][0]["code"] == "unknown_place"
    assert add(editor, ward(1, W1), delimitation_year="").status_code == 400


def test_likely_mistakes_are_warnings_an_admin_accepts(
    seed: Seed, editor: Client, admin: Client
) -> None:
    seed.cursor.execute(
        'UPDATE place_current SET name = \'{"en": "Kaloor South"}\' WHERE entity_id = %s',
        (seed.places["ward1"].id,),
    )
    first = added(editor, ward(1, W1, name="Kaloor"), ward(2, ring(76.285)))
    assert {w["code"] for w in first["warnings"]} == {"name_differs", "neighbours_overlap"}
    held = act(admin, first["id"], "publish", "name_differs")
    assert (held.status_code, code(held)) == (409, "warnings_not_accepted")
    done = act(admin, first["id"], "publish", "name_differs", "neighbours_overlap")
    assert done.status_code == 200, done.json()
    bigger = added(editor, ward(1, ring(76.27, 9.97, 0.02), name="kaloor  SOUTH"), version_key="b")
    assert "area_changed" in {w["code"] for w in bigger["warnings"]}
    assert "name_differs" not in {w["code"] for w in bigger["warnings"]}


def test_a_version_name_means_one_shape(seed: Seed, editor: Client, admin: Client) -> None:
    first = added(editor, ward(1, W1), ward(2, W2))
    assert act(admin, first["id"], "publish").status_code == 200
    other = add(editor, ward(1, ring(76.28, size=0.009)))
    assert other.json()["error"]["details"]["problems"][0]["code"] == "version_taken"
    # After going back, a new upload of the same shapes and name brings them back.
    assert act(admin, first["id"], "take-back", "no_shape_left").status_code == 200
    again = added(editor, ward(1, W1), ward(2, W2))
    assert act(admin, again["id"], "publish").status_code == 200
    assert shown(seed, "ward1") == "2025"
    assert one("SELECT count(*) FROM boundary") == (2,)


def test_other_levels_match_by_their_own_codes(seed: Seed, editor: Client, admin: Client) -> None:
    bodies = added(editor, shape(W1, lgd_code="G1"), level="local_body", delimitation_year="")
    assert act(admin, bodies["id"], "publish").status_code == 200
    assert shown(seed, "body") == "2025"
    seats = added(
        editor,
        shape(W1, place_id=f"{KERALA}/delimitation:2008/ac:77"),
        level="ac",
        delimitation_year="2008",
    )
    assert problems(seats) == {None: "shape_missing"}  # AC 78


@pytest.mark.parametrize(
    "fields",
    [
        {"level": "village"},
        {"version_key": "Bad Key"},
        {"source": ""},
        {"colour": "red"},
        {"state": "zz"},
        {"level": "local_body"},  # a year makes no sense there
    ],
)
def test_a_wrong_form_is_refused(seed: Seed, editor: Client, fields: dict[str, Any]) -> None:
    assert add(editor, ward(1, W1), **fields).status_code == 400


def test_a_wrong_file_is_refused(seed: Seed, editor: Client) -> None:
    form = {"level": "ward", "delimitation_year": "2025", "version_key": "x", "source": SOURCE}
    for data in (b"not json", b"[]", b'{"type": "FeatureCollection", "features": []}',
                 b'{"type": "FeatureCollection", "features": [{}]}'):  # fmt: skip
        assert upload(editor, UPLOADS, "x.geojson", data, **form).status_code == 400


def test_uploads_are_listed_and_previewed(seed: Seed, editor: Client, admin: Client) -> None:
    data = added(editor, ward(1, W1), ward(2, W2))
    listed = editor.get(UPLOADS).json()["data"]
    assert [(u["id"], u["status"]) for u in listed["uploads"]] == [(data["id"], "waiting")]
    assert listed["uploads"][0]["uploaded_by"] == "Map Editor"
    preview = editor.get(f"{UPLOADS}/{data['id']}/shapes", {"limit": 1}).json()["data"]
    assert len(preview["new"]["features"]) == 1 and preview["next_offset"] == 1
    assert preview["shown_now"]["features"] == []
    missing = editor.get(f"{UPLOADS}/01890000-0000-7000-8000-000000000000")
    assert missing.status_code == 404


# ---------------------------------------------------------------- one shape of a place


def test_a_single_shape_also_waits_and_only_an_admin_takes_it_off(
    seed: Seed, editor: Client, admin: Client
) -> None:
    path = url(seed.places["ward1"].public_id, "/boundaries")
    sent = upload(editor, path, "w.geojson", file(shape(W1)), version_key="2025", source=SOURCE)
    assert sent.status_code == 201, sent.json()
    data = sent.json()["data"]
    assert data["status"] == "waiting" and shown(seed, "ward1") is None
    assert act(admin, data["upload"], "publish").status_code == 200
    assert shown(seed, "ward1") == "2025"
    for method, tail in (("delete", ""), ("post", "/restore")):
        refused = send(editor, method, url(data["id"], tail), {"reason": REASON})
        assert (refused.status_code, code(refused)) == (403, "role_required")
    assert send(admin, "delete", url(data["id"]), {"reason": REASON}).status_code == 200
    assert shown(seed, "ward1") is None


# ---------------------------------------------------------------- settings


def change(client: Client, version: str | None = None, **values: Any) -> Any:
    if version is None:
        version = client.get(SETTINGS).json()["data"]["version"]
    return send(
        client, "patch", SETTINGS, {"version": version, "reason": REASON, "settings": values}
    )


def test_an_admin_changes_the_settings(seed: Seed, editor: Client, admin: Client) -> None:
    refused = change(editor, enabled=False)
    assert (refused.status_code, code(refused)) == (403, "role_required")
    empty = change(admin, enabled=True)
    assert (empty.status_code, code(empty)) == (409, "no_shapes")
    data = added(editor, ward(1, W1), ward(2, W2))
    assert act(admin, data["id"], "publish").status_code == 200
    done = change(admin, enabled=True, levels=["ward", "ac"], background="osm")
    assert done.status_code == 200, done.json()
    now = {s["code"]: s for s in done.json()["data"]["settings"]}
    assert now["enabled"]["value"] is True and now["enabled"]["changed_by"] == "Map Admin"
    assert now["levels"]["value"] == ["ac", "ward"]
    assert now["enabled"]["reason"] == {"en": REASON}
    assert now["use_location"]["changed_at"] is None  # a default nobody changed
    stale = change(admin, version="", use_location=False)
    assert (stale.status_code, code(stale)) == (409, "changed_meanwhile")
    count = one("SELECT count(*) FROM map_setting")
    assert change(admin, enabled=True).status_code == 200  # no change, no row
    assert one("SELECT count(*) FROM map_setting") == count


@pytest.mark.parametrize(
    ("values", "status"),
    [
        ({"levels": []}, 400),
        ({"levels": ["street"]}, 400),
        ({"background": "https://evil.example/{z}"}, 400),
        ({"background": "own_streets"}, 409),
        ({"pin_search": True}, 409),
        ({"notice": {"en": "Provisional", "ml": " "}}, 400),
        ({"notice": {"en": "Provisional"}}, 400),
        ({"notice": {"en": "Provisional", "ml": "Latin only"}}, 400),
        ({"start_place": "ward1"}, 400),
        ({"start_place": f"{KERALA}/delimitation:2008/ac:77"}, 409),
        ({"use_location": "yes"}, 400),
        ({"colour": "red"}, 400),
        ({}, 400),
    ],
)
def test_a_wrong_setting_is_refused(
    seed: Seed, admin: Client, values: dict[str, Any], status: int
) -> None:
    assert change(admin, **values).status_code == status
    assert one("SELECT count(*) FROM map_setting") == (0,)


@override_settings(MAP_TILES_URL="https://media.example/kerala.pmtiles")
def test_our_own_streets_can_be_chosen_once_set_up(seed: Seed, admin: Client) -> None:
    assert change(admin, background="own_streets").status_code == 200
