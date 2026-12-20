"""CSV export and import for every section (note N43, A29)."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, override_settings

from pap.api.tests import pages
from pap.staff import registry as r
from pap.staff.tests.test_edits import ON, REASON, person_id

pytestmark = [pytest.mark.db, pytest.mark.django_db]

SOURCE = json.dumps(
    {"url": "https://example.org/pap-test/list.pdf", "title": "Test list", "publisher": "Test"}
)


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pages.load(tmp_path)
    pages.read_after_load(monkeypatch)


def export(client: Client, kind: str, **params: str) -> list[dict[str, str]]:
    response = client.get(f"/staff/v1/kinds/{kind}/export", params)
    assert response.status_code == 200, response.content
    assert response["Content-Type"].startswith("text/csv")
    assert "attachment" in response["Content-Disposition"]
    text = response.content.decode("utf-8")
    assert text.startswith("\ufeff")  # Excel shows Malayalam with the byte order mark
    return list(csv.DictReader(io.StringIO(text.lstrip("\ufeff"))))


def to_csv(rows: list[dict[str, Any]]) -> bytes:
    out = io.StringIO()
    columns = list(dict.fromkeys(key for row in rows for key in row))
    writer = csv.DictWriter(out, fieldnames=columns, restval="")
    writer.writeheader()
    writer.writerows(rows)
    return ("\ufeff" + out.getvalue()).encode("utf-8")


def upload(client: Client, kind: str, data: bytes, check: bool = False, **form: str) -> Any:
    path = f"/staff/v1/kinds/{kind}/import" + ("?check=1" if check else "")
    body = {"file": SimpleUploadedFile("x.csv", data, "text/csv"), "reason": REASON, **form}
    return client.post(path, body)


@override_settings(**ON)
def test_every_kind_exports_readable_columns(client: Client, loaded: None) -> None:
    for kind in r.KINDS:
        rows = export(client, kind)
        for row in rows:
            assert row["ID"] and row["Name shown"]
    people = export(client, "person")
    one = next(row for row in people if row["Name shown"] == "Test Candidate One")
    assert one["Name (English)"] == "Test Candidate One"
    terms = export(client, "office_term")
    assert terms[0]["Person (ID)"].startswith("pap-person:")
    assert terms[0]["Person"] and not terms[0]["Person"].startswith("pap-")
    only = export(client, "person", q="candidate one")
    assert [row["Name shown"] for row in only] == ["Test Candidate One"]


@override_settings(**ON)
def test_import_adds_changes_and_is_safe_to_repeat(client: Client, loaded: None) -> None:
    one = person_id("Test Candidate One")
    rows = [
        {"ID": one, "Name (English)": "Test Candidate One", "Title": "Dr."},
        {"ID": "", "Name (English)": "Test Csv Person", "Name (Malayalam)": "ടെസ്റ്റ് വ്യക്തി",
         "Gender": "Female"},
    ]  # fmt: skip
    data = to_csv(rows)
    preview = upload(client, "person", data, check=True, source=SOURCE)
    assert preview.status_code == 200, preview.content
    found = preview.json()["data"]
    assert found["saved"] is False
    assert [a["row"] for a in found["added"]] == [3]
    assert found["changed"][0]["fields"] == ["honorific"]
    assert export(client, "person", q="csv person") == []  # nothing saved

    saved = upload(client, "person", data, source=SOURCE)
    assert saved.status_code == 200, saved.content
    added = saved.json()["data"]["added"][0]["id"]
    person = next(row for row in export(client, "person") if row["ID"] == added)
    assert person["Gender"] == "Female" and int(person["Values not verified"]) >= 1

    rows[1]["ID"] = added
    again = upload(client, "person", to_csv(rows), source=SOURCE).json()["data"]
    assert again["added"] == [] and again["changed"] == []
    assert len(again["unchanged"]) == 2


@override_settings(**ON)
def test_links_are_matched_by_name_never_guessed(client: Client, loaded: None) -> None:
    terms = export(client, "office_term")
    term = terms[0]
    by_name = {"ID": term["ID"], "Party": term["Party"] or "", "Portfolio": "Test portfolio"}
    ok = upload(client, "office_term", to_csv([by_name]), check=True, source=SOURCE)
    assert ok.status_code == 200, ok.content
    wrong = {"ID": term["ID"], "Party": "No Such Party", "Portfolio": "X"}
    refused = upload(client, "office_term", to_csv([wrong]), source=SOURCE)
    assert refused.status_code == 422, refused.content
    problems = refused.json()["error"]["details"]["problems"]
    assert problems == [
        {
            "row": 2,
            "column": "Party",
            "message": "no record is named 'No Such Party'; give its ID instead",
        }
    ]


@override_settings(**ON)
def test_one_bad_row_saves_nothing(client: Client, loaded: None) -> None:
    rows = [
        {"ID": "", "Name (English)": "Test Good Row", "Name (Malayalam)": "നല്ല വരി"},
        {"ID": "", "Name (English)": "Test Bad Row", "Name (Malayalam)": "Not Malayalam"},
    ]
    refused = upload(client, "person", to_csv(rows), source=SOURCE)
    assert refused.status_code == 422
    details = refused.json()["error"]["details"]
    assert [p["row"] for p in details["problems"]] == [3]
    assert details["problems"][0]["column"] == "Name (Malayalam)"
    assert export(client, "person", q="good row") == []
    assert upload(client, "person", b"").status_code == 400
    assert upload(client, "person", "\xff".encode("latin-1")).status_code == 400
    assert upload(client, "person", to_csv(rows[:1]), source=SOURCE, reason="").status_code == 400


@override_settings(**ON)
def test_a_missing_value_names_its_column(client: Client, loaded: None) -> None:
    data = to_csv([{"ID": "", "Name (English)": "Test Lone Name"}])
    refused = upload(client, "person", data, check=True, source=SOURCE)
    assert refused.status_code == 422
    problems = refused.json()["error"]["details"]["problems"]
    assert problems == [{"row": 2, "column": "Name (Malayalam)", "message": "required"}]
