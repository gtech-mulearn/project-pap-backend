"""Files sent to the staff edit API: documents, images and place boundaries.

Each file is stored once under its SHA-256, only when the write commits; its type is read
from its bytes. A boundary is a valid MultiPolygon in EPSG:4326 whose digest cites a source.
"""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connection
from django.test import Client, override_settings

from pap.api.tests import pages
from pap.staff import files
from pap.staff.tests.test_edits import ON, REASON, person_id, send, url
from pap.staff.tests.test_new_places import SOURCE
from pap.util.tests.test_portraits import picture

pytestmark = [pytest.mark.db, pytest.mark.django_db]

PDF = b"%PDF-1.7\n% test document\n%%EOF\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
SQUARE = [[76.28, 9.98], [76.29, 9.98], [76.29, 9.99], [76.28, 9.99], [76.28, 9.98]]
BIGGER = [[76.27, 9.97], [76.30, 9.97], [76.30, 10.0], [76.27, 10.0], [76.27, 9.97]]
BOW_TIE = [[76.28, 9.98], [76.29, 9.99], [76.29, 9.98], [76.28, 9.99], [76.28, 9.98]]


@pytest.fixture(autouse=True)
def _fresh_throttle() -> None:
    cache.clear()


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pages.load(tmp_path)
    pages.read_after_load(monkeypatch)


@pytest.fixture
def folders(tmp_path: Path) -> dict[str, Path]:
    return {"media": tmp_path / "media", "archive": tmp_path / "archive"}


def one(sql: str, *params: Any) -> Any:
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        return cursor.fetchone()


def upload(client: Client, path: str, name: str, data: bytes, **fields: Any) -> Any:
    """A multipart write; `check=True` asks only for a check (?check=1)."""
    check = bool(fields.pop("check", False))
    form: dict[str, Any] = {"reason": REASON, **fields}
    if "source" in form and not isinstance(form["source"], str):
        form["source"] = json.dumps(form["source"])
    if data:
        form["file"] = SimpleUploadedFile(name, data)
    return client.post(path + ("?check=1" if check else ""), form)


def stored(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def document(client: Client, data: bytes = PDF, **fields: Any) -> Any:
    values = {"title": "Ward list 2025", "publisher": "Test Election Commission"}
    values.update(fields)
    return upload(client, "/staff/v1/documents", "list.pdf", data, **values)


@override_settings(**ON)
def test_uploads_are_off_until_a_folder_is_set(client: Client, loaded: None) -> None:
    with override_settings(MEDIA_DIR="", ARCHIVE_DIR=""):
        assert document(client).status_code == 503
        portrait = upload(
            client,
            url(person_id("Test Candidate One"), "/images"),
            "one.png",
            PNG,
            image_role="portrait",
            **{"alt.en": "Portrait"},
        )
        assert portrait.status_code == 503


@override_settings(**ON)
def test_a_document_is_kept_once_as_a_source(
    client: Client,
    loaded: None,
    folders: dict[str, Path],
    django_capture_on_commit_callbacks: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sha = hashlib.sha256(PDF).hexdigest()
    with override_settings(ARCHIVE_DIR=str(folders["archive"])):
        with django_capture_on_commit_callbacks(execute=True):
            preview = upload(
                client, "/staff/v1/documents", "list.pdf", PDF, check=True,
                title="Ward list 2025", publisher="Test Election Commission",
            )  # fmt: skip
        assert preview.status_code == 200, preview.json()
        assert preview.json()["data"]["saved"] is False
        assert stored(folders["archive"]) == []

        with django_capture_on_commit_callbacks(execute=True):
            response = document(client, record_type="gazette", document_on="2025-10-01")
        assert response.status_code == 201, response.json()
        data = response.json()["data"]
        assert data["id"] == f"pap-src:sha256:{sha}"
        assert data["hash12"] == sha[:12]
        assert stored(folders["archive"]) == [f"{sha}.pdf"]
        assert (folders["archive"] / f"{sha}.pdf").read_bytes() == PDF
        row = one(
            "SELECT r.archive_key, r.media_type, r.size_bytes, r.acquired_via_code, "
            "r.record_type_code, c.is_archived, c.title ->> 'en' FROM source_record r "
            "JOIN source_current c ON c.entity_id = r.id WHERE c.public_id = %s",
            data["id"],
        )
        assert row == (f"{sha}.pdf", "application/pdf", len(PDF), "staff_upload", "gazette",
                       True, "Ward list 2025")  # fmt: skip
        # The same bytes again: the record already kept.
        again = document(client, title="Another title")
        assert again.status_code == 200
        assert again.json()["data"] == {**again.json()["data"], "created": False, "id": data["id"]}
        # A correction can cite it.
        pid = person_id("Test Candidate One")
        fixed = send(
            client,
            "patch",
            url(pid),
            {"values": {"name.en": "Test Candidate Uno"}, "reason": REASON,
             "source": {"id": sha[:12]}},
        )  # fmt: skip
        assert fixed.status_code == 200, fixed.json()

        assert document(client, data=b"\x00\x01 not a known file").status_code == 415
        assert document(client, data=b"").status_code == 400
        missing = upload(client, "/staff/v1/documents", "x.pdf", PDF + b"1", title="Only title")
        assert missing.status_code == 400
        wrong_type = document(client, data=PDF + b"2", record_type="no_such_type")
        assert wrong_type.status_code == 400
        phone = document(client, data=PDF + b"3", title="Call 9847012345")
        assert phone.status_code == 400
        extra = document(client, data=PDF + b"4", colour="blue")
        assert extra.status_code == 400
        monkeypatch.setattr(files, "MAX_DOCUMENT_BYTES", len(PDF) + 4)
        big = document(client, data=PDF + b"0" * 10)
        assert big.status_code == 413


@override_settings(**ON)
def test_an_image_is_stored_and_a_portrait_shows_on_the_person(
    client: Client,
    loaded: None,
    folders: dict[str, Path],
    django_capture_on_commit_callbacks: Callable[..., Any],
) -> None:
    pid = person_id("Test Candidate One")
    sha = hashlib.sha256(PNG).hexdigest()
    path = url(pid, "/images")
    alt = {"alt.en": "Test Candidate One, portrait", "credit": "Test studio"}
    with override_settings(MEDIA_DIR=str(folders["media"])):
        wrong_role = upload(client, path, "a.png", PNG, image_role="party_symbol", **alt)
        assert wrong_role.status_code == 400
        no_alt = upload(client, path, "a.png", PNG, image_role="portrait")
        assert no_alt.status_code == 400
        not_image = upload(client, path, "a.png", PDF, image_role="portrait", **alt)
        assert not_image.status_code == 415

        with django_capture_on_commit_callbacks(execute=True):
            response = upload(client, path, "a.png", PNG, image_role="portrait", **alt)
        assert response.status_code == 201, response.json()
        data = response.json()["data"]
        assert data["id"] == f"pap-image:{pid}#portrait:{sha[:12]}"
        assert data["file"] == f"{sha}.png"
        assert stored(folders["media"]) == [f"{sha}.png"]
        assert one("SELECT photo_file FROM person_current WHERE public_id = %s", pid) == (
            f"{sha}.png",
        )
        source = one(
            "SELECT r.licence_code, r.publishable, r.acquired_via_code FROM source_record r "
            "JOIN entity e ON e.id = r.id WHERE e.public_id = %s",
            f"pap-src:sha256:{sha}",
        )
        assert source == ("unknown", False, "staff_upload")
        again = upload(client, path, "a.png", PNG, image_role="portrait", **alt)
        assert again.status_code == 409
        assert again.json()["error"]["code"] == "already_added"

        # Withdrawing the portrait takes it off the person's page.
        gone = send(client, "delete", url(data["id"]), {"reason": REASON})
        assert gone.status_code == 200, gone.json()
        assert one("SELECT photo_file FROM person_current WHERE public_id = %s", pid) == (None,)
        assert upload(client, url(pages.ELECTION, "/images"), "a.png", PNG,
                      image_role="card", **alt).status_code == 422  # fmt: skip


def polygon(*rings: list[list[float]]) -> bytes:
    feature = {"type": "Feature", "properties": {},
               "geometry": {"type": "Polygon", "coordinates": list(rings)}}  # fmt: skip
    return json.dumps({"type": "FeatureCollection", "features": [feature]}).encode()


def boundary(client: Client, shape: bytes, version: str = "2025", **fields: Any) -> Any:
    values: dict[str, Any] = {"version_key": version, "source": SOURCE, **fields}
    return upload(client, url(pages.WARD3, "/boundaries"), "ward.geojson", shape, **values)


def publish(client: Client, sent: Any) -> Any:
    """What an admin does with a shape that waits (the test client is an admin)."""
    path = f"/staff/v1/map-uploads/{sent.json()['data']['upload']}/publish"
    body = {"reason": REASON, "accept_warnings": ["area_changed"]}
    return send(client, "post", path, body)


def shown_boundary() -> Any:
    found = one("SELECT boundary_id FROM place_current WHERE public_id = %s", pages.WARD3)
    return None if found[0] is None else str(found[0])


@override_settings(**ON)
def test_a_boundary_is_a_valid_sourced_shape(client: Client, loaded: None) -> None:
    response = boundary(client, polygon(SQUARE))
    assert response.status_code == 201, response.json()
    data = response.json()["data"]
    assert data["id"] == f"pap-boundary:{pages.WARD3}@2025"
    assert data["points"] == 5
    assert data["bounds"] == [76.28, 9.98, 76.29, 9.99]
    assert data["status"] == "waiting"
    assert shown_boundary() is None  # not public until an admin publishes it
    assert publish(client, response).status_code == 200
    boundary_id = str(one("SELECT id FROM entity WHERE public_id = %s", data["id"])[0])
    assert shown_boundary() == boundary_id
    digest = one(
        "SELECT encode(geometry_sha256, 'hex'), ST_SRID(geometry), GeometryType(geometry) "
        "FROM boundary WHERE id = %s",
        boundary_id,
    )
    assert digest == (data["sha256"], 4326, "MULTIPOLYGON")
    claim = one(
        "SELECT value #>> '{}' FROM claim WHERE entity_id = %s AND field_key = 'geometry_sha256'",
        boundary_id,
    )
    assert claim == (data["sha256"],)

    same_shape = boundary(client, polygon(SQUARE), version="2025-copy")
    assert same_shape.status_code == 409
    assert same_shape.json()["error"]["code"] == "same_shape"
    taken = boundary(client, polygon(BIGGER))
    assert taken.status_code == 409
    assert taken.json()["error"]["code"] == "taken"
    invalid = boundary(client, polygon(BOW_TIE), version="2026")
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "invalid_shape"
    point = json.dumps({"type": "Point", "coordinates": [76.28, 9.98]}).encode()
    assert boundary(client, point, version="2026").status_code == 400
    two = json.dumps({"type": "FeatureCollection", "features": [{}, {}]}).encode()
    assert boundary(client, two, version="2026").status_code == 400
    swapped = polygon([[p[1], p[0] + 100] for p in SQUARE])
    assert boundary(client, swapped, version="2026").status_code == 400
    open_ring = polygon([*SQUARE[:-1], [76.28, 9.985]])
    assert boundary(client, open_ring, version="2026").status_code == 400
    assert boundary(client, b"not json", version="2026").status_code == 400
    assert boundary(client, polygon(BIGGER), version="Bad Key").status_code == 400
    no_source = upload(
        client, url(pages.WARD3, "/boundaries"), "w.geojson", polygon(BIGGER), version_key="2026"
    )
    assert no_source.status_code == 400
    assert boundary(client, polygon(BIGGER), version="2026", check=True).status_code == 200
    assert shown_boundary() == boundary_id

    # A newer version is shown; a link-only source is never shown; withdrawing goes back.
    newer = boundary(client, polygon(BIGGER), version="2026", version_on="2026-01-15")
    assert newer.status_code == 201, newer.json()
    assert publish(client, newer).status_code == 200
    newer_id = str(one("SELECT id FROM entity WHERE public_id = %s", newer.json()["data"]["id"])[0])
    assert shown_boundary() == newer_id
    held = boundary(
        client,
        polygon([[76.27, 9.96], [76.31, 9.96], [76.31, 10.01], [76.27, 10.01], [76.27, 9.96]]),
        version="2027",
        source={**SOURCE, "url": "https://example.org/restricted", "link_only": True},
    )
    assert held.status_code == 201, held.json()
    assert held.json()["data"]["publishable"] is False
    assert publish(client, held).status_code == 409
    assert shown_boundary() == newer_id
    gone = send(client, "delete", url(newer.json()["data"]["id"]), {"reason": REASON})
    assert gone.status_code == 200, gone.json()
    assert shown_boundary() == boundary_id
    listed = client.get(url(pages.WARD3, "/boundaries")).json()["data"]["boundaries"]
    assert [(b["version_key"], b["withdrawn"], b["shown"]) for b in listed] == [
        ("2026", True, False),
        ("2025", False, True),
    ]
    assert listed[-1]["area_km2"] > 1
    # Only places have boundaries.
    person = upload(
        client,
        url(person_id("Test Candidate One"), "/boundaries"),
        "w.geojson",
        polygon(BIGGER),
        version_key="2028",
        source=json.dumps(SOURCE),
    )
    assert person.status_code == 422


def office_file(parts: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in parts.items():
            archive.writestr(name, data)
    return buffer.getvalue()


DOCX = office_file({"[Content_Types].xml": b"<Types/>", "word/document.xml": b"<w:document/>"})


@override_settings(**ON)
def test_office_documents_are_kept_and_staff_can_open_them(
    client: Client,
    loaded: None,
    folders: dict[str, Path],
    django_capture_on_commit_callbacks: Callable[..., Any],
) -> None:
    with override_settings(ARCHIVE_DIR=str(folders["archive"])):
        with django_capture_on_commit_callbacks(execute=True):
            word = upload(
                client, "/staff/v1/documents", "order.docx", DOCX,
                title="Ward list 2025", title_ml="വാർഡ് പട്ടിക 2025",
                publisher="Test Election Commission", page_count="12",
            )  # fmt: skip
        assert word.status_code == 201, word.json()
        data = word.json()["data"]
        assert data["media_type"].endswith("wordprocessingml.document")
        row = one(
            "SELECT c.title ->> 'ml', c.page_count, r.page_count FROM source_current c "
            "JOIN source_record r ON r.id = c.entity_id WHERE c.public_id = %s",
            data["id"],
        )
        assert row == ("വാർഡ് പട്ടിക 2025", 12, 12)

        opened = client.get(f"/staff/v1/documents/{data['hash12']}/file")
        assert opened.status_code == 200
        assert opened.getvalue() == DOCX
        assert opened["Content-Disposition"].startswith("attachment")
        assert opened["X-Content-Type-Options"] == "nosniff"

        with django_capture_on_commit_callbacks(execute=True):
            pdf = document(client)
        pdf_id = pdf.json()["data"]["id"]
        shown = client.get(f"/staff/v1/documents/{pdf_id}/file")
        assert shown.status_code == 200
        assert shown["Content-Type"] == "application/pdf"
        assert shown["Content-Disposition"].startswith("inline")

        assert client.get("/staff/v1/documents/000000000000/file").status_code == 404
        assert client.get("/staff/v1/documents/not-an-id/file").status_code == 400

        macro = office_file({"[Content_Types].xml": b"<Types/>", "word/document.xml": b"<w/>",
                             "word/vbaProject.bin": b"macro"})  # fmt: skip
        assert document(client, data=macro).status_code == 415
        old_word = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64
        assert document(client, data=old_word).status_code == 415
        bad_ml = upload(client, "/staff/v1/documents", "x.pdf", PDF + b"5", title="List",
                        title_ml="Ward list", publisher="Test Election Commission")  # fmt: skip
        assert bad_ml.status_code == 400
        bad_pages = document(client, data=PDF + b"6", page_count="many")
        assert bad_pages.status_code == 400


@override_settings(**ON)
def test_a_web_link_source_has_no_file_to_open(client: Client, loaded: None) -> None:
    hash12 = one(
        "SELECT hash12 FROM source_current c JOIN source_record r ON r.id = c.entity_id "
        "WHERE r.archive_key IS NULL LIMIT 1"
    )
    if hash12 is None:
        pytest.skip("the test data has no web link source")
    with override_settings(ARCHIVE_DIR="/nonexistent"):
        response = client.get(f"/staff/v1/documents/{hash12[0]}/file")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "no_file"


@override_settings(**ON, MEDIA_BASE_URL="https://media.test")
def test_a_large_portrait_is_kept_and_shown_small(
    client: Client,
    loaded: None,
    folders: dict[str, Path],
    django_capture_on_commit_callbacks: Callable[..., Any],
) -> None:
    """Issue #129: the original stays as the source, the page links its small copy."""
    pid = person_id("Test Candidate One")
    form = {"image_role": "portrait", "alt.en": "Test Candidate One, portrait"}
    data = picture()
    sha = hashlib.sha256(data).hexdigest()
    media = folders["media"]
    with override_settings(MEDIA_DIR=str(media)):
        broken = upload(client, url(pid, "/images"), "a.jpg", data[:60_000], **form)
        assert broken.status_code == 415
        with django_capture_on_commit_callbacks(execute=True):
            assert upload(client, url(pid, "/images"), "a.jpg", data, check=True, **form).json()
        assert stored(media) == []
        with django_capture_on_commit_callbacks(execute=True):
            sent = upload(client, url(pid, "/images"), "a.jpg", data, **form)
        assert sent.json()["data"]["file"] == f"{sha}.jpg"
        small = f"{sha}.small.webp"
        assert stored(media) == [f"{sha}.jpg", small]
        assert (media / f"{sha}.jpg").read_bytes() == data

        def photo() -> str:
            shown: str = client.get(f"/api/v1/people/{pid}").json()["data"]["photo"]
            return shown

        assert photo() == f"https://media.test/{small}"

        # A portrait stored before small copies existed: shown as it is, until the command runs.
        (media / small).unlink()
        cache.clear()
        assert photo() == f"https://media.test/{sha}.jpg"
        call_command("shrink_portraits", check=True)
        assert stored(media) == [f"{sha}.jpg"]
        call_command("shrink_portraits")
        assert stored(media) == [f"{sha}.jpg", small]
        cache.clear()
        assert photo() == f"https://media.test/{small}"
