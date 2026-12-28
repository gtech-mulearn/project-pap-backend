"""Source records and images through the staff edit API. A source's file, hash and link never
change; an editor corrects what we wrote about it, a licence only tightens, and a source cited
by a live record stays. A person's page shows their newest live portrait."""

from __future__ import annotations

import io
import json
from datetime import date
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from django.core.cache import cache
from django.core.management import call_command
from django.db import connection
from django.test import Client, override_settings

from pap.api.tests import pages
from pap.ingest.ledger import Ledger, verify_chain
from pap.ingest.photos import PhotoFile
from pap.ingest.tests import collection_factory as factory
from pap.ingest.workbooks import SourceDef
from pap.staff.tests.test_edits import ON, REASON, send, url

pytestmark = [pytest.mark.db, pytest.mark.django_db]

ORDER_TITLE = "Sanction order TST-1"


@pytest.fixture(autouse=True)
def _fresh_throttle() -> None:
    cache.clear()


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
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


def source(title: str = ORDER_TITLE) -> tuple[str, str]:
    """(public ID, hash12) of the source with this title."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT e.public_id, c.hash12 FROM source_record r JOIN entity e ON e.id = r.id "
            "LEFT JOIN source_current c ON c.entity_id = r.id WHERE r.title ->> 'en' = %s",
            (title,),
        )
        found = cursor.fetchone()
        return str(found[0]), str(found[1])


def record_page(client: Client, hash12: str) -> Any:
    return client.get(f"/api/v1/records/{hash12}")


def uncited() -> tuple[str, str]:
    """A source nothing cites yet (one recorded by mistake)."""
    with connection.cursor() as cursor:
        ledger = Ledger(cursor, connection.connection)
        ledger.act_as("importer")
        row = ledger.source(
            SourceDef(
                key="test",
                title="Duplicate upload",
                publisher="Test Office",
                url="https://example.org/duplicate.pdf",
                record_type_code="government_order",
                document_on=date(2031, 1, 1),
            ),
            "kl",
        )
    return source("Duplicate upload")[0], row.hash12


# ---------------------------------------------------------------- sources


@override_settings(**ON)
def test_correct_what_we_wrote_about_a_source(client: Client, loaded: None) -> None:
    public_id, hash12 = source()
    response = edit(
        client,
        public_id,
        {
            "title.en": "Administrative sanction order TST-1",
            "official_reference": "G.O.(Rt) 12/2025/LSGD",
            "page_count": 3,
        },
    )
    assert response.status_code == 200, response.content  # cites the source itself
    data = record_page(client, hash12).json()["data"]
    assert data["title"] == {"en": "Administrative sanction order TST-1"}
    assert data["page_count"] == 3
    assert data["hash12"] == hash12  # the file and its hash never change
    [work] = pages.get(client, "works", place=pages.AC77)["data"]
    sources = pages.get(client, f"works/{work['id'].replace('#', '%23')}")["data"]["sources"]
    assert {"en": "Administrative sanction order TST-1"} in [s["title"] for s in sources]
    for field in ("hash12", "sha256_hex", "original_url", "size_bytes"):
        refused = edit(client, public_id, {field: "x"})
        assert refused.status_code == 400 and refused.json()["error"]["code"] == "unknown_field"
    assert edit(client, public_id, {"page_count": 0}).status_code == 422
    assert edit(client, public_id, {"record_type_code": "rumour"}).status_code == 400
    assert verify_chain(connection.cursor()) == []


@override_settings(**ON)
def test_a_reload_keeps_the_correction(
    client: Client, loaded: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    public_id, hash12 = source()
    assert edit(client, public_id, {"title.en": "Sanction order TST-1 (LSGD)"}).status_code == 200
    (tmp_path / "again").mkdir()
    pages.load(tmp_path / "again")  # the same workbook names the source by its first title
    assert record_page(client, hash12).json()["data"]["title"] == {
        "en": "Sanction order TST-1 (LSGD)"
    }


@override_settings(**ON)
def test_a_licence_only_tightens(client: Client, loaded: None) -> None:
    public_id, hash12 = source()
    closed = edit(client, public_id, {"publishable": False})
    assert closed.status_code == 200, closed.content
    assert record_page(client, hash12).status_code == 404  # link-only: never shown
    reopened = edit(client, public_id, {"publishable": True})
    assert reopened.status_code == 422 and "publishable" in problems(reopened)


@override_settings(**ON)
def test_a_cited_source_stays(client: Client, loaded: None) -> None:
    public_id, _hash12 = source()
    held = withdraw(client, public_id)
    assert held.status_code == 409 and held.json()["error"]["code"] == "still_used"
    assert held.json()["error"]["details"]["used_by"]


@override_settings(**ON)
def test_withdraw_and_restore_an_uncited_source(client: Client, loaded: None) -> None:
    public_id, hash12 = uncited()
    assert record_page(client, hash12).status_code == 200
    gone = withdraw(client, public_id)
    assert gone.status_code == 200, gone.content
    assert record_page(client, hash12).status_code == 404
    found = client.get("/staff/v1/kinds/source_record/records", {"q": "duplicate"})
    assert [r["id"] for r in found.json()["data"]["records"]] == [public_id]
    assert restore(client, public_id).status_code == 200
    assert record_page(client, hash12).status_code == 200
    assert verify_chain(connection.cursor()) == []


# ---------------------------------------------------------------- images


def load_with_portrait(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    photos = tmp_path / "photos"
    photos.mkdir()
    (photos / "test candidate one.png").write_bytes(b"\x89PNG\r\n\x1a\n fake")
    data = pages.rows()
    data["Photos"] = [
        {
            "row_ref": "PHOTO-0001",
            "subject_type": "Person",
            "subject": "REP-0001",
            "file_name": "Test Candidate One",
            "image_role": "Portrait",
            "credit": "Test Office",
            "licence": "CC0",
            "alt_en": "Portrait of Test Candidate One",
            "source_ref": "SRC-0002",
        }
    ]
    path = factory.write(tmp_path / "photos.xlsx", data)
    call_command(
        "load_collection",
        str(path),
        "--photos",
        str(photos),
        "--media-dir",
        str(tmp_path / "media"),
        stdout=io.StringIO(),
    )
    pages.read_after_load(monkeypatch)


def portrait() -> tuple[str, str, UUID]:
    """(image ID, person ID, person entity) of the loaded portrait."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT e.public_id, p.public_id, p.id FROM entity_image i "
            "JOIN entity e ON e.id = i.id JOIN entity p ON p.id = i.subject_id "
            "WHERE i.image_role_code = 'portrait'"
        )
        found = cursor.fetchone()
        return str(found[0]), str(found[1]), UUID(str(found[2]))


def photo_file(person: UUID) -> Any:
    with connection.cursor() as cursor:
        cursor.execute("SELECT photo_file FROM person_current WHERE entity_id = %s", (person,))
        found = cursor.fetchone()
        return found[0] if found else "no row"


@override_settings(**ON)
def test_withdraw_a_portrait_and_the_person_page_drops_it(
    client: Client, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    load_with_portrait(tmp_path, monkeypatch)
    image, _person, person_id = portrait()
    shown = photo_file(person_id)
    assert shown and shown.endswith(".png")
    described = edit(client, image, {"alt.en": "Test Candidate One in 2031", "licence_code": "cc0"})
    assert described.status_code == 200, described.content
    assert edit(client, image, {"licence_code": "all rights"}).status_code == 400
    assert withdraw(client, image).status_code == 200
    assert photo_file(person_id) is None
    assert restore(client, image).status_code == 200
    assert photo_file(person_id) == shown
    assert verify_chain(connection.cursor()) == []


@override_settings(**ON)
def test_a_restored_person_gets_their_portrait_back(client: Client, loaded: None) -> None:
    created = send(
        client,
        "post",
        "/staff/v1/kinds/person/records",
        {
            "values": {"name.en": "Test Newcomer", "name.ml": "ടെസ്റ്റ് പുതുമുഖം"},
            "reason": REASON,
            "source": {
                "url": "https://example.org/members/newcomer",
                "title": "Member profile, Test Newcomer",
                "publisher": "Test Assembly",
                "record_type": "member_profile",
            },
        },
    )
    assert created.status_code == 201, created.content
    person = created.json()["data"]["id"]
    photo = PhotoFile(Path("newcomer.jpg"), "ab" * 32, "image/jpeg", 10)
    with connection.cursor() as cursor:
        ledger = Ledger(cursor, connection.connection)
        ledger.act_as("importer")
        person_id = UUID(
            str(ledger.fetch_required("SELECT id FROM entity WHERE public_id = %s", (person,))[0])
        )
        source_id = ledger.photo_source(photo, "Portrait of Test Newcomer", "kl")
        ledger.entity_image(person_id, person, source_id, "kl", "portrait")
        ledger.set_person_photo(person_id, "kl", photo.archive_key)
        image = ledger.fetch_required(
            "SELECT e.public_id FROM entity_image i JOIN entity e ON e.id = i.id "
            "WHERE i.subject_id = %s",
            (person_id,),
        )[0]
    assert photo_file(person_id) == photo.archive_key

    alone = withdraw(client, person)
    assert alone.status_code == 409 and alone.json()["error"]["details"]["children"] == [image]
    assert (
        withdraw(client, person, cascade=True, accept_warnings=["hides_public_page"]).status_code
        == 200
    )
    assert photo_file(person_id) == "no row"
    assert restore(client, image).status_code == 409  # its person first
    assert restore(client, person).status_code == 200
    assert photo_file(person_id) is None  # the portrait went with the person
    assert restore(client, image).status_code == 200
    assert photo_file(person_id) == photo.archive_key
    assert verify_chain(connection.cursor()) == []


# ---------------------------------------------------------------- the Source box (N46)


@override_settings(**ON)
def test_the_source_box_keeps_the_malayalam_title_number_and_pages(
    client: Client, loaded: None
) -> None:
    from pap.staff.tests.test_edits import person_id

    pid = person_id("Test Candidate One")
    box = {
        "url": "https://example.org/pap-test/gazette.pdf",
        "title": "Gazette of members",
        "title_ml": "അംഗങ്ങളുടെ ഗസറ്റ്",
        "official_reference": "G.O.(Rt) No. 1234/2031/GAD",
        "page_count": "12",
        "publisher": "Test Office",
        "record_type": "government_order",
    }
    response = edit(client, pid, {"honorific": "Dr."}, source=box)
    assert response.status_code == 200, response.content
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT r.title, r.official_reference, r.page_count, c.title, c.page_count "
            "FROM source_record r JOIN source_current c ON c.entity_id = r.id "
            "WHERE r.original_url = %s",
            (box["url"],),
        )
        title, number, pages_, shown_title, shown_pages = cursor.fetchone()
    title = json.loads(title) if isinstance(title, str) else title
    assert title == {"en": "Gazette of members", "ml": "അംഗങ്ങളുടെ ഗസറ്റ്"}
    assert (json.loads(shown_title) if isinstance(shown_title, str) else shown_title) == title
    assert number == "G.O.(Rt) No. 1234/2031/GAD"
    assert pages_ == shown_pages == 12


@override_settings(**ON)
@pytest.mark.parametrize(
    ("extra", "field"),
    [
        ({"title_ml": "Gazette in English"}, "title_ml"),
        ({"page_count": 0}, "page_count"),
        ({"page_count": "twelve"}, "page_count"),
        ({"official_reference": "Call 9876543210"}, "official_reference"),
    ],
)
def test_the_source_box_refuses_wrong_details(
    client: Client, loaded: None, extra: dict[str, Any], field: str
) -> None:
    from pap.staff.tests.test_edits import person_id

    box = {
        "url": "https://example.org/pap-test/other.pdf",
        "title": "Other",
        "publisher": "Test Office",
        **extra,
    }
    response = edit(client, person_id("Test Candidate One"), {"honorific": "Dr."}, source=box)
    assert response.status_code == 400, response.content
    assert f"source.{field}" in response.json()["error"]["message"]


@override_settings(**ON)
def test_cited_by_lists_every_record_that_names_a_source(client: Client, loaded: None) -> None:
    public_id, hash12 = source()
    by_id = client.get(url(public_id, "/cited-by"))
    assert by_id.status_code == 200, by_id.content
    found = by_id.json()["data"]
    assert found["total"] >= 1 and found["rows"]
    row = found["rows"][0]
    assert row["label"] and not row["label"].startswith("pap-")
    assert row["fields"] and all(f["label"] for f in row["fields"])
    assert row["claims"] >= len(row["fields"])
    assert sum(k["records"] for k in found["by_kind"]) == found["total"]
    by_short = client.get(f"/staff/v1/records/{hash12}/cited-by").json()["data"]
    assert by_short["total"] == found["total"]
    one_kind = found["rows"][0]["kind"]
    only = client.get(url(public_id, "/cited-by"), {"kind": one_kind}).json()["data"]
    assert {r["kind"] for r in only["rows"]} == {one_kind}
    nothing = client.get(url(uncited()[0], "/cited-by")).json()["data"]
    assert nothing["total"] == 0 and nothing["rows"] == []
    from pap.staff.tests.test_edits import person_id

    assert client.get(url(person_id("Test Candidate One"), "/cited-by")).status_code == 400


# ---------------------------------------------------------------- Data collector (D34)

COLLECTOR = {
    "collector": {
        "team": "PAP research team Ernakulam",
        "collected_on": "2031-06-01",
        "method": "office_visit",
        "note": "Seen on the municipal register",
    }
}


@override_settings(**ON)
def test_collected_data_cites_a_data_collector_source(client: Client, loaded: None) -> None:
    from pap.staff.tests.test_edits import person_id

    one, two = person_id("Test Candidate One"), person_id("Test Candidate Two")
    assert edit(client, one, {"honorific": "Dr."}, source=COLLECTOR).status_code == 200
    assert edit(client, two, {"honorific": "Dr."}, source=COLLECTOR).status_code == 200
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT count(*), min(r.title ->> 'en'), min(r.acquired_via_code), "
            "min(r.original_url) FROM source_record r WHERE r.acquired_via_code = 'data_collector'"
        )
        count, title, via, link = cursor.fetchone()
    assert count == 1  # one source per team, date and method
    assert title == "Collected by PAP research team Ernakulam on 01-06-2031 (visit to the office)"
    assert via == "data_collector" and link.startswith("urn:pap:collector:office_visit:")
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT c.hash12, c.original_url FROM source_current c JOIN source_record r "
            "ON r.id = c.entity_id WHERE r.acquired_via_code = 'data_collector'"
        )
        hash12, shown_link = cursor.fetchone()
    assert shown_link is None  # no link to open on the public pages
    page = record_page(client, hash12).json()["data"]
    assert page["source_url"] is None and page["title"]["en"].startswith("Collected by")
    lists = client.get("/staff/v1/lists").json()["data"]["lists"]
    assert {"code": "phone_call_to_office", "label": "Phone call to the office"} in lists[
        "collection_method"
    ]


@override_settings(**ON)
def test_collected_data_cannot_carry_money_cases_or_results(client: Client, loaded: None) -> None:
    rows = client.get("/staff/v1/kinds/money_event/records").json()["data"]["rows"]
    event = rows[0]["id"]
    refused = edit(client, event, {"amount_paise": 123}, source=COLLECTOR)
    assert refused.status_code == 422, refused.content
    assert refused.json()["error"]["code"] == "needs_official_document"
    candidacy = client.get("/staff/v1/kinds/candidacy/records").json()["data"]["rows"][0]["id"]
    votes = edit(client, candidacy, {"votes_total": 1}, source=COLLECTOR)
    assert votes.status_code == 422
    fine = edit(client, candidacy, {"symbol.en": "Lamp"}, source=COLLECTOR)
    assert fine.status_code == 200, fine.content


@override_settings(**ON)
@pytest.mark.parametrize(
    "box",
    [
        {"collector": {"team": "Team", "collected_on": "2031-06-01", "method": "guess"}},
        {"collector": {"team": "Team", "collected_on": "2099-01-01", "method": "other"}},
        {"collector": {"team": "Call 9876543210", "collected_on": "2031-06-01", "method": "other"}},
        {"collector": {"collected_on": "2031-06-01", "method": "other"}},
        {"collector": {"team": "T", "collected_on": "2031-06-01", "method": "other"}, "url": "x"},
    ],
)
def test_the_collector_box_is_checked(client: Client, loaded: None, box: dict[str, Any]) -> None:
    from pap.staff.tests.test_edits import person_id

    response = edit(client, person_id("Test Candidate One"), {"honorific": "Dr."}, source=box)
    assert response.status_code == 400, response.content


@override_settings(**ON)
def test_an_edit_without_a_source_does_not_lean_on_collected_data(
    client: Client, loaded: None
) -> None:
    """An edit that names no document cites the one of the value it corrects: for money that
    is refused when it is collected data, as when the edit names it."""
    rows = client.get("/staff/v1/kinds/money_event/records").json()["data"]["rows"]
    event = rows[0]["id"]
    assert edit(client, event, {"amount_paise": 123}).status_code == 200
    with connection.cursor() as cursor:
        cursor.execute("ALTER TABLE source_record DISABLE TRIGGER USER")
        cursor.execute(
            "UPDATE source_record SET acquired_via_code = 'data_collector' WHERE id IN "
            "(SELECT c.source_record_id FROM claim c JOIN entity e ON e.id = c.entity_id "
            "WHERE e.public_id = %s)",
            (event,),
        )
        cursor.execute("ALTER TABLE source_record ENABLE TRIGGER USER")
    refused = edit(client, event, {"amount_paise": 456})
    assert refused.status_code == 422, refused.content
    assert refused.json()["error"]["code"] == "needs_official_document"
