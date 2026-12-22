"""Places through the staff edit API: seats, local bodies, wards and districts. Names,
reservations, parent seats and dates can be corrected; the keys inside a place's ID never
change; a place in use cannot be withdrawn; the place row is rebuilt from the claims and keeps
what no claim backs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from django.core.cache import cache
from django.db import connection
from django.test import Client, override_settings

from pap.api.tests import pages
from pap.ingest.ledger import Ledger, verify_chain
from pap.ingest.projector import PLACE_COLUMNS, Projector
from pap.ingest.workbooks import SourceDef
from pap.staff.tests.test_edits import ON, REASON, send, url

pytestmark = [pytest.mark.db, pytest.mark.django_db]

AC77, PC12, BODY, WARD3, DISTRICT = pages.AC77, pages.PC12, pages.BODY, pages.WARD3, pages.DISTRICT
COLUMNS = "entity_id, public_id, " + ", ".join(PLACE_COLUMNS) + ", fact_refs"
COUNCILLOR = f"pap-term:{WARD3}#councillor@2025"
SOURCE = {
    "url": "https://example.org/lgd/districts",
    "title": "Districts of the test state",
    "publisher": "Test Local Government Directory",
    "record_type": "member_list",
}


@pytest.fixture(autouse=True)
def _fresh_throttle() -> None:
    cache.clear()


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pages.add_district()
    pages.load(tmp_path)
    pages.read_after_load(monkeypatch)


def edit(client: Client, public_id: str, values: dict[str, Any], **extra: Any) -> Any:
    return send(client, "patch", url(public_id), {"values": values, "reason": REASON, **extra})


def withdraw(client: Client, public_id: str, **extra: Any) -> Any:
    return send(client, "delete", url(public_id), {"reason": REASON, **extra})


def restore(client: Client, public_id: str) -> Any:
    return send(client, "post", url(public_id) + "/restore", {"reason": REASON})


def problems(response: Any) -> dict[str, str]:
    fields: dict[str, str] = response.json()["error"]["details"]["fields"]
    return fields


def rows(where: str = "", params: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    with connection.cursor() as cursor:
        cursor.execute(
            f"SELECT {COLUMNS} FROM place_current {where} ORDER BY entity_id",  # noqa: S608
            params,
        )
        return [tuple(r) for r in cursor.fetchall()]


def place(public_id: str) -> dict[str, Any] | None:
    found = rows("WHERE public_id = %s", (public_id,))
    if not found:
        return None
    names = [c.strip() for c in COLUMNS.split(",")]
    out = dict(zip(names, found[0], strict=True))
    for key in ("name", "fact_refs"):
        if isinstance(out[key], str):
            out[key] = json.loads(out[key])
    return out


def _refs(raw: Any) -> dict[str, Any]:
    refs = json.loads(raw) if isinstance(raw, str) else raw
    return {k: v for k, v in (refs or {}).items() if v is not None}


def rebuild(entity_id: Any) -> None:
    with connection.cursor() as cursor:
        ledger = Ledger(cursor, connection.connection)
        ledger.act_as("importer")
        Projector(ledger).rebuild(entity_id)


# ---------------------------------------------------------------- the place row


def test_rebuilding_places_gives_what_the_loader_wrote(tmp_path: Path) -> None:
    pages.add_district()
    pages.load(tmp_path)
    loaded = rows()
    for item in loaded:
        rebuild(item[0])
    rebuilt = rows()
    assert len(loaded) == len(rebuilt) >= 5
    for before, after in zip(loaded, rebuilt, strict=True):
        assert before[:-1] == after[:-1], before[1]
        old, new = _refs(before[-1]), _refs(after[-1])
        assert {k: new.get(k) for k in old} == old, before[1]


def workbook_places() -> tuple[str, Any, str, Any]:
    """A panchayat and a ward written as the MP and MLA workbook writes them: the slug without
    " Grama Panchayat", and a ward with a number but no name (and nothing hanging on it)."""
    with connection.cursor() as cursor:
        ledger = Ledger(cursor, connection.connection)
        ledger.act_as("importer")
        source = ledger.source(
            SourceDef("w", "Ward list", "Test office", "https://example.org/w", "other"), "kl"
        )
        body = "ocd-division/country:in/state:kl/gp:999777"
        body_id = ledger.entity(body, "local_body", "kl")
        ledger.identity(
            "local_body", body_id, {"state_code": "kl", "type_code": "gp", "lgd_code": "999777"}
        )
        ledger.claim(
            body_id, "kl", "name.en", "Testvillage Grama Panchayat", pages.READ_ON, source, {}
        )
        ledger.upsert_current(
            "place_current",
            body_id,
            body,
            "kl",
            {
                "place_type_code": "local_body",
                "name": {"en": "Testvillage Grama Panchayat"},
                "slug": "testvillage",
                "lgd_code": "999777",
                "local_body_type_code": "gp",
            },
            {},
        )
        ward = f"{body}/delimitation:2025/ward:4"
        ward_id = ledger.entity(ward, "ward", "kl")
        ledger.identity(
            "ward",
            ward_id,
            {
                "state_code": "kl",
                "local_body_id": body_id,
                "delimitation_year": 2025,
                "ward_number": 4,
            },
        )
        ledger.claim(ward_id, "kl", "ward_number", 4, pages.READ_ON, source, {})
        ledger.upsert_current(
            "place_current",
            ward_id,
            ward,
            "kl",
            {
                "place_type_code": "ward",
                "ward_number": 4,
                "delimitation_year": 2025,
                "local_body_id": body_id,
                "local_body_type_code": "gp",
                "slug": "ward-4",
            },
            {},
        )
    return body, body_id, ward, ward_id


def test_workbook_places_keep_what_no_claim_backs() -> None:
    """A rebuild keeps the workbook's slug and the ward's unclaimed columns."""
    body, body_id, ward, ward_id = workbook_places()
    before = {pid: place(pid) for pid in (body, ward)}
    for entity_id in (body_id, ward_id):
        rebuild(entity_id)
    for pid, row in before.items():
        after = place(pid)
        assert row is not None and after is not None
        assert {k: v for k, v in after.items() if k != "fact_refs"} == {
            k: v for k, v in row.items() if k != "fact_refs"
        }, pid


# ---------------------------------------------------------------- correcting


@override_settings(**ON)
def test_correct_a_seat(client: Client, loaded: None) -> None:
    before = place(AC77)
    assert before is not None and before["slug"] == "testac"
    response = edit(client, AC77, {"name.en": "Testac North", "reservation_code": "sc"})
    assert response.status_code == 200, response.content
    after = place(AC77)
    assert after is not None
    assert after["name"]["en"] == "Testac North" and after["slug"] == "testac-north"
    assert after["reservation_code"] == "sc"
    assert {k: after[k] for k in ("eci_number", "parent_pc_id", "delimitation_year")} == {
        k: before[k] for k in ("eci_number", "parent_pc_id", "delimitation_year")
    }
    page = pages.get(client, f"places/{AC77}")["data"]
    assert "Testac North" in json.dumps(page, ensure_ascii=False)
    assert verify_chain(connection.cursor()) == []


@override_settings(**ON)
def test_a_seat_lies_in_a_lok_sabha_seat(client: Client, loaded: None) -> None:
    itself = edit(client, AC77, {"parent_pc_id": AC77})
    assert itself.status_code == 400 and "Lok Sabha" in problems(itself)["parent_pc_id"]
    ward = edit(client, AC77, {"parent_pc_id": WARD3})
    assert ward.status_code == 400 and "parent_pc_id" in problems(ward)
    upward = edit(client, PC12, {"parent_pc_id": PC12})
    assert upward.status_code == 422 and "parent_pc_id" in problems(upward)
    same = edit(client, AC77, {"parent_pc_id": PC12})
    assert same.status_code == 200, same.content


@override_settings(**ON)
def test_correct_a_ward(client: Client, loaded: None) -> None:
    response = edit(
        client,
        WARD3,
        {"reservation_code": "SC women", "effective_from": "2025-12-01", "name.ml": "പുതിയ വാർഡ്"},
    )
    assert response.status_code == 200, response.content
    after = place(WARD3)
    assert after is not None
    assert after["reservation_code"] == "sc_women" and after["slug"] == "ward-3"
    assert after["name"]["ml"] == "പുതിയ വാർഡ്"
    backwards = edit(client, WARD3, {"effective_to": "2025-01-01"})
    assert backwards.status_code == 422 and "effective_to" in problems(backwards)
    latin = edit(client, WARD3, {"name.ml": "New Ward"})
    assert latin.status_code == 400 and "name.ml" in problems(latin)
    seat_list = edit(client, WARD3, {"reservation_code": "general seat"})
    assert seat_list.status_code == 400


@override_settings(**ON)
def test_the_keys_inside_a_place_id_cannot_be_edited(client: Client, loaded: None) -> None:
    for public_id, field in (
        (WARD3, "ward_number"),
        (BODY, "lgd_code"),
        (AC77, "eci_number"),
        (AC77, "delimitation_year"),
    ):
        response = edit(client, public_id, {field: 5})
        assert response.status_code == 422, (field, response.content)
        assert response.json()["error"]["code"] == "part_of_id"


@override_settings(**ON)
def test_a_block_panchayat_must_be_one(client: Client, loaded: None) -> None:
    response = edit(client, BODY, {"block_panchayat_id": BODY})
    assert response.status_code == 400
    assert "block panchayat" in problems(response)["block_panchayat_id"]


@override_settings(**ON)
def test_rename_a_district(client: Client, loaded: None) -> None:
    # The test district has no claims yet, so a correction names its source.
    unsourced = edit(client, DISTRICT, {"name.en": "Test District North"})
    assert unsourced.status_code == 400
    response = edit(client, DISTRICT, {"name.en": "Test District North"}, source=SOURCE)
    assert response.status_code == 200, response.content
    after = place(DISTRICT)
    assert after is not None and after["name"]["en"] == "Test District North"
    assert after["slug"] == "test-district-north"


# ---------------------------------------------------------------- withdraw and restore


@override_settings(**ON)
def test_a_place_in_use_cannot_be_withdrawn(client: Client, loaded: None) -> None:
    seat = withdraw(client, AC77, cascade=True)
    assert seat.status_code == 409 and seat.json()["error"]["code"] == "still_used"
    body = withdraw(client, BODY, cascade=True)
    assert body.status_code == 409
    district = withdraw(client, DISTRICT)
    assert district.status_code == 409
    assert {u["kind"] for u in district.json()["error"]["details"]["used_by"]} == {
        "local_body_district"
    }


@override_settings(**ON)
def test_withdraw_and_restore_a_ward(client: Client, loaded: None) -> None:
    held = withdraw(client, WARD3, cascade=True)
    assert held.status_code == 409
    used = {u["kind"] for u in held.json()["error"]["details"]["used_by"]}
    assert {"office_term", "field_observation"} <= used
    _body, _body_id, ward, _ward_id = workbook_places()
    before = place(ward)
    gone = withdraw(client, ward)
    assert gone.status_code == 200, gone.content
    assert place(ward) is None
    assert client.get(f"/api/v1/places/{ward}").status_code == 404
    back = restore(client, ward)
    assert back.status_code == 200, back.content
    after = place(ward)
    assert after is not None and before is not None
    assert {k: v for k, v in after.items() if k != "fact_refs"} == {
        k: v for k, v in before.items() if k != "fact_refs"
    }
    assert verify_chain(connection.cursor()) == []


@override_settings(**ON)
def test_a_ward_comes_back_only_after_its_body(client: Client, loaded: None) -> None:
    body, _body_id, ward, _ward_id = workbook_places()
    alone = withdraw(client, body)
    assert alone.status_code == 409 and alone.json()["error"]["code"] == "has_children"
    assert alone.json()["error"]["details"]["children"] == [ward]
    gone = withdraw(client, body, cascade=True)
    assert gone.status_code == 200, gone.content
    assert place(body) is None and place(ward) is None
    early = restore(client, ward)
    assert early.status_code == 409
    assert early.json()["error"]["details"]["withdrawn_parents"] == [body]
    assert edit(client, ward, {"name.en": "Test Ward Four"}).status_code == 409  # withdrawn
    assert restore(client, body).status_code == 200
    assert restore(client, ward).status_code == 200
    assert place(ward) is not None


@override_settings(**ON)
def test_a_block_panchayat_cannot_name_itself(client: Client, loaded: None) -> None:
    with connection.cursor() as cursor:
        ledger = Ledger(cursor, connection.connection)
        ledger.act_as("importer")
        block = "ocd-division/country:in/state:kl/bp:999888"
        block_id = ledger.entity(block, "local_body", "kl")
        ledger.identity(
            "local_body", block_id, {"state_code": "kl", "type_code": "bp", "lgd_code": "999888"}
        )
        ledger.upsert_current(
            "place_current",
            block_id,
            block,
            "kl",
            {
                "place_type_code": "local_body",
                "name": {"en": "Test Block Panchayat"},
                "slug": "test-block-panchayat",
                "lgd_code": "999888",
                "local_body_type_code": "bp",
            },
            {},
        )
    itself = edit(client, block, {"block_panchayat_id": block}, source=SOURCE)
    assert itself.status_code == 422 and "block_panchayat_id" in problems(itself)
    ok = edit(client, BODY, {"block_panchayat_id": block})
    assert ok.status_code == 200, ok.content


@override_settings(**ON)
def test_find_places(client: Client, loaded: None) -> None:
    def found(kind: str, q: str) -> list[str]:
        response = client.get(f"/staff/v1/kinds/{kind}/records", {"q": q})
        assert response.status_code == 200, response.content
        return [r["id"] for r in response.json()["data"]["records"]]

    assert found("constituency", "testac") == [AC77]
    assert found("local_body", "testtown") == [BODY]
    assert found("ward", "test ward") == [WARD3]
    assert found("ward", "ward:3") == [WARD3]
    assert found("district", "testdistrict") == [DISTRICT]


@override_settings(**ON)
def test_an_editor_gives_the_state_name_a_source(client: Client, loaded: None) -> None:
    """Issue #62: the loader writes the state's name without a claim; a sourced name replaces
    it, and a state is never added or withdrawn."""
    state = "ocd-division/country:in/state:kl"
    with connection.cursor() as cursor:
        ledger = Ledger(cursor, connection.connection)
        ledger.act_as("importer")
        row = ledger.fetch_required("SELECT id FROM entity WHERE public_id = %s", (state,))
        ledger.upsert_current(
            "place_current",
            row[0],
            state,
            "kl",
            {"place_type_code": "state", "name": {"en": "Kerala"}, "slug": "kerala"},
            {},
        )
    names = {"name.en": "Kerala", "name.ml": "കേരളം"}
    saved = edit(client, state, names, source=SOURCE)
    assert saved.status_code == 200, saved.content
    name = client.get(f"/api/v1/places/{state}").json()["data"]["name"]
    assert name["value"] == {"en": "Kerala", "ml": "കേരളം"}
    assert name["claim_id"] and name["source"]
    held = withdraw(client, state)
    assert held.status_code == 409 and held.json()["error"]["code"] == "has_children"
