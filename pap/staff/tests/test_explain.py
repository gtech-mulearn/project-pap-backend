"""The upload report in plain words (no database: the sheet is only read and checked)."""

from __future__ import annotations

from pathlib import Path

import pytest

from pap.ingest.collection.reader import Issue, read_collection
from pap.ingest.collection.upload import Upload
from pap.ingest.tests import collection_factory as factory
from pap.staff.explain import KINDS, explain, kind_of


@pytest.mark.parametrize(
    ("message", "level", "kind"),
    [
        ("required cell is empty", "skip", "missing_value"),
        ("required by the template but empty; loaded without it", "warn", "missing_value"),
        ("a ward member or councillor needs the ward number", "skip", "missing_value"),
        ("expected a full web link starting with https://, got 'x'", "warn", "wrong_value"),
        ("'MLAA' is not in the post list", "skip", "wrong_value"),
        ("has English letters; write it in the Malayalam script only", "warn", "wrong_value"),
        ("contains a phone number; personal contact details are never stored", "skip", None),
        ("row key REP-0001 is also on row 5", "skip", "duplicate"),
        ("same as row 4 (REP-0001); loaded once", "skip", "duplicate"),
        ("SRC-0009 on the Sources tab does not exist", "skip", "broken_link"),
        ("end_on 2020-01-01 is before start_on 2021-01-01", "skip", "inconsistent"),
        ("spent is more than released", "warn", "inconsistent"),
        ("local body 'Nowhere' is not known yet: add it on the Local bodies tab", "skip", None),
        ("tab is missing from the file", "warn", "missing_tab"),
        ("column is missing from row 2", "warn", "missing_column"),
        ("no 'Start here' tab: this is not the PAP collection template", "reject", "file"),
        ("choose your state from the list (got None)", "reject", "missing_value"),
        ("something new the loader says", "warn", "other"),
    ],
)
def test_kind_from_wording(message: str, level: str, kind: str | None) -> None:
    expected = kind or ("personal_data" if "phone" in message else "not_recognised")
    assert kind_of(Issue(level, "Representatives", 4, message)) == expected


def test_every_kind_has_words() -> None:
    for heading, fix in KINDS.values():
        assert heading and fix.endswith(".")


def test_report_names_the_cell_and_what_happens(tmp_path: Path) -> None:
    data = factory.rows()
    data["Representatives"][0]["name_en"] = None
    data["Sources"][0]["url"] = "not a link"
    path = factory.write(tmp_path / "sheet.xlsx", data)
    found = read_collection(path)
    report = explain(Upload(found, checked_only=True), path)

    assert report["totals"]["left_out"] >= 2
    rep = next(i for i in report["issues"] if i["tab"] == "Representatives" and i["row"] == 4)
    assert rep["severity"] == "left_out"
    assert rep["kind"] == "missing_value"
    assert rep["column_label"]  # the template's column name, not its key
    assert rep["cell"] and rep["cell"].endswith("4")
    assert rep["where"].startswith("Representatives tab, row 4, column")
    assert rep["problem"][0].isupper() and rep["problem"].endswith(".")
    assert rep["effect"] == "This row will not be saved. The other rows still are."
    assert rep["fix"] == KINDS["missing_value"][1]
    assert rep["row_key"]

    order = ["blocking", "left_out", "warning", "note"]
    ranks = [order.index(i["severity"]) for i in report["issues"]]
    assert ranks == sorted(ranks)
    reps = next(t for t in report["tabs"] if t["tab"] == "Representatives")
    assert reps["rows_left_out"] >= 1 and reps["problems"] >= 1
    assert {p["kind"] for p in report["problem_types"]} >= {"missing_value"}


def test_a_file_that_is_not_the_template(tmp_path: Path) -> None:
    path = factory.write(tmp_path / "old.xlsx", template_id="something.else")
    found = read_collection(path)
    report = explain(Upload(found, rejected=True), path)
    assert report["outcome"] == "rejected"
    assert report["headline"].startswith("This file cannot be uploaded")
    first = report["issues"][0]
    assert first["severity"] == "blocking" and first["kind"] == "file"
    assert first["where"] == "The file"
    assert first["effect"].startswith("The whole file is refused")


def test_safety_checks_block(tmp_path: Path) -> None:
    path = factory.write(tmp_path / "sheet.xlsx")
    found = read_collection(path)
    result = Upload(
        found, failed=True, new_duplicates=["post x has 2 holders"], second_pass_added={"x": 1}
    )
    report = explain(result, path)
    assert report["outcome"] == "checks_failed"
    blocking = [i for i in report["issues"] if i["severity"] == "blocking"]
    assert len(blocking) == 2
    assert all(i["kind"] == "safety_check" for i in blocking)
