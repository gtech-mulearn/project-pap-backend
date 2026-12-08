"""End-to-end: load synthetic workbooks, read them through the public API.

Needs the test database built from database/ (alters, objects, bootstrap.sql).
Each test's writes are rolled back.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from django.core.cache import cache
from django.core.management import call_command
from django.db import connection
from django.test import Client

from pap.ingest.tests import factories

pytestmark = [pytest.mark.db, pytest.mark.django_db]

AC77 = "ocd-division/country:in/state:kl/delimitation:2008/ac:77"
BODY = "ocd-division/country:in/state:kl/mty:252224"
WARD1 = f"{BODY}/delimitation:2025/ward:1"


def _count(table: str) -> int:
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT count(*) FROM {table}")  # noqa: S608 (fixed names)
        return int(cursor.fetchone()[0])


@pytest.fixture
def loaded(tmp_path: Path) -> None:
    officials = factories.write(tmp_path / "officials.xlsx", factories.officials_rows())
    field = factories.write(tmp_path / "field.xlsx", factories.field_rows())
    call_command("load_workbook", str(officials), str(field))


def get(client: Client, path: str, **params: Any) -> dict[str, Any]:
    response = client.get(f"/api/v1/{path}", params)
    assert response.status_code == 200, response.content
    body: dict[str, Any] = response.json()
    assert body["schema_version"] == "1.0.0"
    assert body["has_error"] is False and body["error"] is None
    assert body["status"] == 200
    assert set(body) == {
        "schema_version",
        "as_of",
        "status",
        "has_error",
        "data",
        "error",
        "meta",
        "links",
    }
    return body


def test_reload_adds_nothing(loaded: None, tmp_path: Path) -> None:
    before = (_count("claim"), _count("entity"))
    officials = factories.write(tmp_path / "again.xlsx", factories.officials_rows())
    field = factories.write(tmp_path / "again_f.xlsx", factories.field_rows())
    call_command("load_workbook", str(officials), str(field))
    assert (_count("claim"), _count("entity")) == before


def test_bad_file_writes_nothing(tmp_path: Path) -> None:
    sheets = factories.officials_rows()
    sheets["elections"][3][13] = "35 lakh"
    before = _count("claim")
    with pytest.raises(Exception, match="rejected"):
        call_command("load_workbook", str(factories.write(tmp_path / "bad.xlsx", sheets)))
    assert _count("claim") == before


def test_contest_result(client: Client, loaded: None) -> None:
    body = get(client, "contests", place=AC77, year=2026)
    contest = body["data"][0]
    assert contest["electors"]["value"] == 1500
    assert contest["turnout_pct"] == 74.33
    assert contest["margin_votes"] == 200
    first, _second, third = contest["candidates"]
    assert first["votes"]["value"] == 600 and first["declared_winner"]["value"] is True
    assert first["vote_share_pct"] == 54.05  # 600 / (1100 + 10 NOTA)
    assert first["votes"]["verified"] is False  # one extraction: shows "?"
    assert first["votes"]["source_url"].startswith("http")  # the real link of the source
    assert first["votes"]["source"] and first["votes"]["claim_id"]
    assert third["party"]["value"] == {"id": None, "independent": True}


def test_ward_page_and_representatives(client: Client, loaded: None) -> None:
    data = get(client, f"places/{WARD1}")["data"]
    assert data["type"] == "ward" and data["number"] == 1
    assert data["local_body"]["id"] == BODY
    assert data["assembly_seats"][0]["id"] == AC77
    levels = [(r["level"], r["role"]) for r in data["representatives"]]
    assert levels == [
        ("mla", "mla"),
        ("local_body_head", "chairperson"),
        ("ward_member", "councillor"),
    ]


def test_local_body_wards_and_composition(client: Client, loaded: None) -> None:
    wards = get(client, f"places/{BODY}/wards")["data"]
    assert [w["number"] for w in wards] == [1, 2]
    assert wards[1]["party"] == {"id": None, "independent": True}
    composition = get(client, f"places/{BODY}/composition")["data"]
    assert composition["seat_total"] == 2 and composition["majority_needed"] == 2
    assert composition["parties"][-1]["party"]["independent"] is True


def test_person_and_record(client: Client, loaded: None) -> None:
    mla = get(client, "people", level="mla")["data"][0]
    person = get(client, f"people/{mla['person']['id']}")["data"]
    assert person["name"]["en"]["value"] == "Test Person One"
    assert person["name"]["ml"]["value"] == "ടെസ്റ്റ് ഒന്ന്"
    assert person["elections"][0]["declared_winner"] is True
    source = person["elections"][0]["votes"]["source"]
    record = get(client, f"records/{source}")["data"]
    assert record["title"]["en"].startswith("Form 20")
    assert record["is_archived"] is False and record["used_by"]


def test_person_portrait_link(client: Client, tmp_path: Path, settings: Any) -> None:
    officials = factories.write(tmp_path / "officials.xlsx", factories.officials_rows())
    field = factories.write(tmp_path / "field.xlsx", factories.field_rows())
    photos = tmp_path / "photos"
    photos.mkdir()
    (photos / "Test Person One.jpg").write_bytes(b"fake jpeg bytes for the test")
    media = tmp_path / "media"
    call_command("load_workbook", str(officials), str(field), photos=photos, media_dir=media)
    stored = [p.name for p in media.iterdir()]
    assert len(stored) == 1 and stored[0].endswith(".jpg")
    assert _count("entity_image") == 1
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT publishable, licence_code FROM source_record WHERE record_type_code = 'photo'"
        )
        assert cursor.fetchone() == (False, "unknown")
    settings.MEDIA_BASE_URL = "https://media.example.test"
    mla = get(client, "people", level="mla")["data"][0]
    expected = f"https://media.example.test/{stored[0]}"
    assert mla["person"]["photo"] == expected
    assert get(client, f"people/{mla['person']['id']}")["data"]["photo"] == expected
    settings.MEDIA_BASE_URL = ""
    cache.clear()
    assert get(client, f"people/{mla['person']['id']}")["data"]["photo"] is None


def test_works_and_promises_empty_states(client: Client, loaded: None) -> None:
    assert get(client, "works", place=AC77)["meta"]["total"] == 0
    assert get(client, "promises", place=AC77)["meta"]["total"] == 0
    funds = get(client, "funds", place=BODY)["data"]
    assert funds["coverage"]["funds"] == "not_added_yet"


def test_etag_and_errors(client: Client, loaded: None) -> None:
    first = client.get(f"/api/v1/places/{AC77}")
    again = client.get(f"/api/v1/places/{AC77}", HTTP_IF_NONE_MATCH=first["ETag"])
    assert again.status_code == 304
    cases: list[tuple[str, dict[str, Any], int, str]] = [
        ("places/ocd-division/x", {}, 404, "not_found"),
        ("places", {"limit": 500}, 400, "bad_request"),
        ("places", {"on": "2020-01-01"}, 501, "not_implemented"),
        ("places", {"lang": "fr"}, 400, "bad_request"),
        ("no-such-endpoint", {}, 404, "not_found"),
    ]
    for path, params, status, code in cases:
        response = client.get(f"/api/v1/{path}", params)
        body = response.json()
        assert response.status_code == status, path
        assert body["has_error"] is True and body["data"] is None
        assert body["status"] == status
        assert body["error"]["code"] == code
    assert client.post("/api/v1/places").json()["error"]["code"] == "method_not_allowed"
    assert client.get("/api/v1/reports").status_code == 405


def test_report_intake(client: Client, loaded: None) -> None:
    cache.clear()
    payload = {
        "issue_kind": "number_wrong",
        "description": "Votes look wrong",
        "page_path": "/en/kl/ac/2008/77?tab=1",
        "target_id": AC77,
        "submission_key": "0f0e7d6c-5b4a-4398-8877-665544332211",
    }
    first = client.post("/api/v1/reports", payload, content_type="application/json")
    assert first.status_code == 201
    reference = first.json()["data"]["reference"]
    assert reference.startswith("RPT-")
    retry = client.post("/api/v1/reports", payload, content_type="application/json")
    assert retry.status_code == 200 and retry.json()["data"]["reference"] == reference
    phone = client.post(
        "/api/v1/reports",
        {"issue_kind": "other", "description": "call 9847012345"},
        content_type="application/json",
    )
    assert phone.status_code == 400
    email = client.post(
        "/api/v1/reports",
        {"issue_kind": "other", "description": "x", "email": "a@b.c"},
        content_type="application/json",
    )
    assert email.status_code == 400  # no email field (decision E10 open)
