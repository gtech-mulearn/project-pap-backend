"""Upload of the v2 template from the website: check, confirm, upload (extractor or admin)."""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

import openpyxl  # type: ignore[import-untyped]
import pytest
from django.core.cache import cache
from django.test import Client, override_settings

from pap.api.tests import pages
from pap.ingest.tests import collection_factory as factory
from pap.staff.uploads import confirm_token

pytestmark = [pytest.mark.db, pytest.mark.django_db]

CHECK = "/staff/v1/collection-uploads/check"
UPLOAD = "/staff/v1/collection-uploads"
READY = {"UPLOAD_DATABASE": "default"}


@pytest.fixture(autouse=True)
def _fresh_throttle() -> None:
    cache.clear()


def _post(client: Client, url: str, path: Path, **fields: Any) -> Any:
    with path.open("rb") as handle:
        return client.post(url, {"file": handle, **fields})


@pytest.fixture
def workbook(tmp_path: Path) -> Path:
    return factory.write(tmp_path / "PAP xl sheet template v2.xlsx", pages.rows())


def test_off_until_set_up(client: Client, workbook: Path) -> None:
    with override_settings(UPLOAD_DATABASE="no-such-alias"):
        assert _post(client, CHECK, workbook).status_code == 503
        assert _post(client, UPLOAD, workbook).status_code == 503


@override_settings(**READY)
def test_sign_in_needed_and_post_only(client: Client, workbook: Path) -> None:
    assert _post(Client(), CHECK, workbook).status_code == 401
    assert _post(client, CHECK, workbook).status_code == 200
    assert client.get(CHECK).status_code == 405
    assert client.get(UPLOAD).status_code == 405


@override_settings(**READY)
def test_check_explains_and_writes_nothing(client: Client, workbook: Path) -> None:
    response = _post(client, CHECK, workbook)
    assert response.status_code == 200
    assert response["Cache-Control"] == "no-store"
    body = response.json()["data"]
    assert body["outcome"] == "ready"
    assert body["can_upload"] is True
    assert body["confirm_token"]
    assert body["headline"].startswith("Ready to upload")
    assert body["will_add"]  # what would have been added
    assert body["totals"]["rows_to_save"] > 0
    assert body["totals"]["blocking"] == 0
    assert {t["tab"] for t in body["tabs"]} >= {"Sources", "Representatives"}
    for item in body["issues"]:
        assert set(item) >= {"severity", "kind", "heading", "where", "problem", "effect", "fix"}
    pages.get(client, f"places/{pages.BODY}", status=404)


@override_settings(**READY)
def test_upload_needs_the_check_token(client: Client, workbook: Path, tmp_path: Path) -> None:
    no_token = _post(client, UPLOAD, workbook)
    assert no_token.status_code == 400
    assert no_token.json()["error"]["code"] == "confirmation_required"
    assert _post(client, UPLOAD, workbook, confirm_token="forged").status_code == 400
    # a token for another file
    other = factory.write(tmp_path / "other.xlsx", factory.rows())
    token = _post(client, CHECK, other).json()["data"]["confirm_token"]
    assert _post(client, UPLOAD, workbook, confirm_token=token).status_code == 400
    pages.get(client, f"places/{pages.BODY}", status=404)


@override_settings(**READY)
def test_check_then_upload_then_reload_adds_nothing(client: Client, workbook: Path) -> None:
    token = _post(client, CHECK, workbook).json()["data"]["confirm_token"]
    first = _post(client, UPLOAD, workbook, confirm_token=token)
    assert first.status_code == 201
    body = first.json()["data"]
    assert body["outcome"] == "loaded"
    assert body["headline"].startswith("Uploaded.")
    pages.get(client, f"places/{pages.BODY}")

    again = _post(client, CHECK, workbook).json()["data"]
    assert again["will_add"] == {}
    assert again["headline"].startswith("Nothing new to save")
    assert any(i["kind"] == "already_loaded" for i in again["issues"])
    second = _post(client, UPLOAD, workbook, confirm_token=again["confirm_token"])
    assert second.json()["data"]["will_add"] == {}


@override_settings(**READY)
def test_problems_are_explained_with_cells(client: Client, tmp_path: Path) -> None:
    data = pages.rows()
    data["Representatives"][0]["name_en"] = None  # says what the row is: left out
    data["Representatives"][1]["start_on"] = "sometime"  # wrong form: left out
    path = factory.write(tmp_path / "with problems.xlsx", data)
    body = _post(client, CHECK, path).json()["data"]
    assert body["can_upload"] is True  # the other rows still load
    left_out = [i for i in body["issues"] if i["severity"] == "left_out"]
    missing = next(i for i in left_out if i["column"] == "name_en")
    assert missing["kind"] == "missing_value"
    assert missing["tab"] == "Representatives"
    assert missing["row"] == 4
    assert missing["cell"] and missing["cell"].endswith("4")
    assert "row 4" in missing["where"] and missing["cell"] in missing["where"]
    assert missing["effect"].startswith("This row will not be saved")
    wrong = next(i for i in left_out if i["column"] == "start_on")
    assert wrong["kind"] == "wrong_value"
    reps = next(t for t in body["tabs"] if t["tab"] == "Representatives")
    assert reps["rows_left_out"] >= 2
    assert body["issues"][0]["severity"] in ("blocking", "left_out")  # worst first


@override_settings(**READY)
def test_bad_files_are_refused(client: Client, tmp_path: Path) -> None:
    text = tmp_path / "notes.csv"
    text.write_text("a,b\n")
    assert _post(client, CHECK, text).status_code == 400

    fake = tmp_path / "fake.xlsx"
    fake.write_text("not a workbook")
    assert _post(client, CHECK, fake).status_code == 400

    macro = tmp_path / "macro.xlsx"
    with zipfile.ZipFile(macro, "w") as package:
        package.writestr("[Content_Types].xml", "<Types/>")
        package.writestr("xl/vbaProject.bin", b"\x00")
    assert _post(client, CHECK, macro).status_code == 400

    # not the template: the check explains it, and no token is given
    empty = tmp_path / "empty.xlsx"
    openpyxl.Workbook().save(empty)
    checked = _post(client, CHECK, empty)
    assert checked.status_code == 200
    body = checked.json()["data"]
    assert body["outcome"] == "rejected"
    assert body["can_upload"] is False
    assert body["confirm_token"] is None
    assert body["issues"][0]["severity"] == "blocking"
    assert body["issues"][0]["kind"] == "file"

    # even with a valid token, a refused file answers 422 with the explained report
    refused = _post(client, UPLOAD, empty, confirm_token=confirm_token(body["sha256"]))
    assert refused.status_code == 422
    error = refused.json()["error"]
    assert error["code"] == "rejected"
    assert error["details"]["outcome"] == "rejected"

    assert client.post(CHECK, {}).status_code == 400


@override_settings(**READY, UPLOAD_ALLOWED_ORIGINS=["https://pap.example"])
def test_browsers_on_allowed_origins(client: Client, workbook: Path) -> None:
    allowed = client.options(CHECK, HTTP_ORIGIN="https://pap.example")
    assert allowed.status_code == 204
    assert allowed["Access-Control-Allow-Origin"] == "https://pap.example"
    assert "POST" in allowed["Access-Control-Allow-Methods"]
    with workbook.open("rb") as handle:
        posted = client.post(CHECK, {"file": handle}, HTTP_ORIGIN="https://pap.example")
    assert posted["Access-Control-Allow-Origin"] == "https://pap.example"
    other = client.options(CHECK, HTTP_ORIGIN="https://elsewhere.example")
    assert "Access-Control-Allow-Origin" not in other
