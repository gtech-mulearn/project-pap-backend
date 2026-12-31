"""The import templates: every kind has one, and the import takes it back."""

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Any

import openpyxl  # type: ignore[import-untyped]
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, override_settings

from pap.staff import csvio, templates
from pap.staff import registry as r
from pap.staff.tests.test_csv import SOURCE, export, loaded  # noqa: F401 - a fixture
from pap.staff.tests.test_edits import ON, REASON, person_id

pytestmark = [pytest.mark.db, pytest.mark.django_db]


def send(client: Client, data: bytes, name: str = "x.xlsx", check: bool = True) -> Any:
    body = {"file": SimpleUploadedFile(name, data), "reason": REASON, "source": SOURCE}
    return client.post(f"/staff/v1/kinds/person/import{'?check=1' if check else ''}", body)


@override_settings(**ON)
def test_every_kind_has_both_templates(client: Client) -> None:
    for code, kind in r.KINDS.items():
        found = client.get(f"/staff/v1/kinds/{code}/import-template", {"as": "xlsx"})
        assert found.status_code == 200, code
        book = openpyxl.load_workbook(io.BytesIO(found.content))
        assert book.sheetnames == ["Data", "Columns", "Accepted values", "How to use"]
        heads = [c.value for c in book["Data"][1]]
        assert set(heads) <= set(csvio.headers(kind)), code
        assert {f.label for f in kind.fields} <= set(heads), code
        text = client.get(f"/staff/v1/kinds/{code}/import-template", {"as": "csv"}).content
        rows = list(csv.DictReader(io.StringIO(text.decode("utf-8-sig"))))
        assert all(row["ID"].startswith("#") for row in rows) and len(rows) == 3
    assert client.get("/staff/v1/kinds/person/import-template?as=pdf").status_code == 400
    assert client.get("/staff/v1/kinds/nothing/import-template").status_code == 404


@override_settings(**ON)
def test_a_filled_excel_template_imports_with_a_side_by_side_preview(
    client: Client,
    loaded: None,  # noqa: F811
    tmp_path: Path,
) -> None:
    one = person_id("Test Candidate One")
    book = openpyxl.load_workbook(io.BytesIO(templates.build(r.KINDS["person"], "xlsx")))
    data = book["Data"]
    heads = {c.value: c.column for c in data[1]}
    data.cell(row=5, column=heads["ID"], value=one)
    data.cell(row=5, column=heads["Title"], value="Dr.")
    data.cell(row=6, column=heads["Name (English)"], value="Test Excel Person")
    data.cell(row=6, column=heads["Name (Malayalam)"], value="ടെസ്റ്റ് വ്യക്തി")
    data.cell(row=7, column=heads["ID"], value=one)
    out = tmp_path / "filled.xlsx"
    book.save(out)

    checked = send(client, out.read_bytes())
    assert checked.status_code == 200, checked.content
    found = checked.json()["data"]
    assert found["rows"] == 3 and found["saved"] is False
    [change] = found["changed"]
    assert change["row"] == 5 and change["label"] == "Test Candidate One"
    assert change["changes"][0]["label"] == "Title"
    assert change["changes"][0]["after"] == "Dr."
    assert "before" in change["changes"][0]
    assert found["added"][0]["row"] == 6
    assert {c["label"]: c["after"] for c in found["added"][0]["changes"]}[
        "Name (English)"
    ] == "Test Excel Person"
    assert found["duplicates"] == [{"row": 7, "same_as_row": 5}]
    assert export(client, "person", q="excel person") == []  # nothing saved


@override_settings(**ON)
def test_an_empty_template_and_bad_workbooks_are_refused(client: Client) -> None:
    for kind in ("csv", "xlsx"):
        empty = send(client, templates.build(r.KINDS["person"], kind), f"x.{kind}")
        assert empty.status_code == 400, empty.content
        assert "no rows" in empty.json()["error"]["message"]
    assert send(client, b"PK\x03\x04 broken").status_code == 400


def test_money_reads_in_rupees() -> None:
    from pap.staff.labels import heading, readable, rupees

    assert rupees(12_000_000_050) == "₹12,00,00,000.50"
    assert [rupees(n) for n in (0, 99_900, 12_345_600)] == ["₹0", "₹999", "₹1,23,456"]
    amount = r.KINDS["fund_position"].field("spent_paise")
    assert readable(amount, 500_000, lambda _: None) == "₹5,000"
    assert readable(amount, None, lambda _: None) is None
    assert amount is not None and heading(amount) == "Spent"
