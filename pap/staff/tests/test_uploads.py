"""POST /staff/v1/collection-uploads: the checked v2 upload behind a token."""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

import openpyxl  # type: ignore[import-untyped]
import pytest
from django.test import Client, override_settings

from pap.api.tests import pages
from pap.ingest.tests import collection_factory as factory

pytestmark = [pytest.mark.db, pytest.mark.django_db]

URL = "/staff/v1/collection-uploads"
TOKEN = "t" * 40
READY = {"UPLOAD_DATABASE": "default", "UPLOAD_TOKEN": TOKEN}


def _post(client: Client, path: Path, token: str = TOKEN, **fields: Any) -> Any:
    with path.open("rb") as handle:
        return client.post(URL, {"file": handle, **fields}, HTTP_AUTHORIZATION=f"Bearer {token}")


@pytest.fixture
def workbook(tmp_path: Path) -> Path:
    return factory.write(tmp_path / "PAP xl sheet template v2.xlsx", pages.rows())


def test_off_until_set_up(client: Client, workbook: Path) -> None:
    response = _post(client, workbook)
    assert response.status_code == 503
    with override_settings(UPLOAD_DATABASE="default", UPLOAD_TOKEN="short"):
        assert _post(client, workbook, token="short").status_code == 503


@override_settings(**READY)
def test_a_token_is_required(client: Client, workbook: Path) -> None:
    assert _post(client, workbook, token="wrong").status_code == 401
    with workbook.open("rb") as handle:
        assert client.post(URL, {"file": handle}).status_code == 401
    assert client.get(URL).status_code == 405


@override_settings(**READY)
def test_check_writes_nothing(client: Client, workbook: Path) -> None:
    response = _post(client, workbook, check="true")
    assert response.status_code == 200
    body = response.json()["data"]
    assert body["outcome"] == "checked_only"
    assert body["added"]  # what would have been added
    assert not [i for i in body["issues"] if i["level"] in ("reject", "skip")]
    pages.get(client, f"places/{pages.BODY}", status=404)


@override_settings(**READY)
def test_load_then_reload_adds_nothing(client: Client, workbook: Path) -> None:
    first = _post(client, workbook)
    assert first.status_code == 201
    assert first.json()["data"]["outcome"] == "loaded"
    assert first["Cache-Control"] == "no-store"
    pages.get(client, f"places/{pages.BODY}")
    again = _post(client, workbook).json()["data"]
    assert again["added"] == {}
    assert again["second_pass_added"] == {}


@override_settings(**READY)
def test_bad_files_are_refused(client: Client, tmp_path: Path) -> None:
    text = tmp_path / "notes.csv"
    text.write_text("a,b\n")
    assert _post(client, text).status_code == 400

    fake = tmp_path / "fake.xlsx"
    fake.write_text("not a workbook")
    assert _post(client, fake).status_code == 400

    macro = tmp_path / "macro.xlsx"
    with zipfile.ZipFile(macro, "w") as package:
        package.writestr("[Content_Types].xml", "<Types/>")
        package.writestr("xl/vbaProject.bin", b"\x00")
    assert _post(client, macro).status_code == 400

    empty = tmp_path / "empty.xlsx"
    openpyxl.Workbook().save(empty)
    response = _post(client, empty)
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "rejected"
    assert error["details"]["outcome"] == "rejected"

    assert client.post(URL, {}, HTTP_AUTHORIZATION=f"Bearer {TOKEN}").status_code == 400
