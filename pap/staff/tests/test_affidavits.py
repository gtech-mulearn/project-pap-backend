"""Affidavits and their lines (education, assets, liabilities, criminal cases) through the staff
edit API. What a candidate declared stands only on their affidavit: a new line, or a declared
value corrected with a new document, must cite an affidavit (Form 26), never news. Totals are
worked out from the lines, and a withdrawn line leaves the page and the totals."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest
from django.core.cache import cache
from django.db import connection
from django.test import Client, override_settings

from pap.api.tests import pages
from pap.ingest import ids
from pap.ingest.ledger import Ledger, verify_chain
from pap.ingest.projector import Projector
from pap.staff.tests.test_edits import ON, REASON, send, url

pytestmark = [pytest.mark.db, pytest.mark.django_db]

AFFIDAVIT_DOC = {
    "url": "https://example.org/eci/affidavits/test-candidate-one-2031.pdf",
    "title": "Affidavit, Test Candidate One (corrected copy)",
    "publisher": "Test Election Commission",
    "record_type": "affidavit_form_26",
}
NEWS = {
    "url": "https://example.org/news/candidate-case",
    "title": "Candidate faces a case",
    "publisher": "Test Daily",
    "record_type": "web_page",
    "kind": "community_data",
}
COURT = {
    "url": "https://example.org/ecourts/cc-12-2029",
    "title": "Case status CC 12/2029",
    "publisher": "Test District Court",
    "record_type": "portal_report",
}
COLUMNS = (
    "entity_id, public_id, candidacy_id, filed_on, source_record_id, age_at_filing, "
    "occupation, name_in_affidavit, declared_case_count, declared_conviction_count, fact_refs"
)


@pytest.fixture(autouse=True)
def _fresh_throttle() -> None:
    cache.clear()


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pages.load(tmp_path)
    pages.read_after_load(monkeypatch)


def edit(client: Client, public_id: str, values: dict[str, Any], **extra: Any) -> Any:
    return send(client, "patch", url(public_id), {"values": values, "reason": REASON, **extra})


def add(client: Client, kind: str, values: dict[str, Any], source: Any = None) -> Any:
    body = {"values": values, "reason": REASON, "source": source or AFFIDAVIT_DOC}
    return send(client, "post", f"/staff/v1/kinds/{kind}/records", body)


def withdraw(client: Client, public_id: str, **extra: Any) -> Any:
    return send(client, "delete", url(public_id), {"reason": REASON, **extra})


def restore(client: Client, public_id: str) -> Any:
    return send(client, "post", url(public_id) + "/restore", {"reason": REASON})


def problems(response: Any) -> dict[str, str]:
    fields: dict[str, str] = response.json()["error"]["details"]["fields"]
    return fields


def one(sql: str, params: tuple[Any, ...] = ()) -> str:
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        return str(cursor.fetchone()[0])


def affidavit() -> str:
    return one("SELECT public_id FROM affidavit_current ORDER BY public_id LIMIT 1")


def line(part: str, key: str = "") -> str:
    return one(
        "SELECT public_id FROM entity WHERE public_id LIKE %s ORDER BY public_id LIMIT 1",
        (f"{affidavit()}#{part}:{key}%",),
    )


def rows() -> list[tuple[Any, ...]]:
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT {COLUMNS} FROM affidavit_current ORDER BY public_id")  # noqa: S608
        return list(cursor.fetchall())


def page(client: Client, status: int = 200) -> Any:
    return pages.get(client, f"affidavits/{quote(affidavit(), safe='')}", status=status)


def candidacy() -> str:
    return one("SELECT e.public_id FROM affidavit a JOIN entity e ON e.id = a.candidacy_id LIMIT 1")


def test_rebuilding_affidavits_gives_what_the_loader_wrote(tmp_path: Path) -> None:
    pages.load(tmp_path)
    loaded = rows()
    with connection.cursor() as cursor:
        ledger = Ledger(cursor, connection.connection)
        ledger.act_as("importer")
        for item in loaded:
            Projector(ledger).rebuild(item[0])
    rebuilt = rows()
    assert len(loaded) == len(rebuilt) == 1
    for before, after in zip(loaded, rebuilt, strict=True):
        assert before[:-1] == after[:-1]
        old = before[-1] if isinstance(before[-1], dict) else json.loads(before[-1])
        new = after[-1] if isinstance(after[-1], dict) else json.loads(after[-1])
        assert {k: new.get(k) for k in old} == old


# ---------------------------------------------------------------- the affidavit


@override_settings(**ON)
def test_correct_an_affidavit(client: Client, loaded: None) -> None:
    response = edit(
        client,
        affidavit(),
        {"age_at_filing": 52, "occupation.en": "Farmer", "highest_education_code": "post graduate"},
    )
    assert response.status_code == 200, response.content  # editorial: cites the affidavit
    data = page(client)["data"]
    assert data["age"]["value"] == 52
    assert data["occupation"]["value"] == {"en": "Farmer"}
    assert data["highest_education"]["value"] == "post_graduate"
    for values in ({"age_at_filing": 12}, {"age_at_filing": 130}):
        refused = edit(client, affidavit(), values)
        assert refused.status_code == 422 and "age_at_filing" in problems(refused)
    assert edit(client, affidavit(), {"filed_on": "2031-03-21"}).status_code == 422
    assert edit(client, affidavit(), {"name_in_affidavit": "Call 9876543210"}).status_code == 400
    assert verify_chain(connection.cursor()) == []


@override_settings(**ON)
def test_declared_values_stand_only_on_an_affidavit(client: Client, loaded: None) -> None:
    news = edit(client, affidavit(), {"declared_case_count": 3}, source=NEWS)
    assert news.status_code == 422 and news.json()["error"]["code"] == "wrong_document"
    corrected = edit(client, affidavit(), {"declared_case_count": 1}, source=AFFIDAVIT_DOC)
    assert corrected.status_code == 200, corrected.content
    assert page(client)["data"]["declared_case_count"]["value"] == 1


# ---------------------------------------------------------------- lines


@override_settings(**ON)
def test_correct_a_line_and_the_totals_follow(client: Client, loaded: None) -> None:
    before = page(client)["data"]["totals"]
    cash = line("asset", "7a-i:self")
    response = edit(client, cash, {"amount_paise": 6_000_000})
    assert response.status_code == 200, response.content
    after = page(client)["data"]["totals"]
    assert after != before
    for value in ("35 lakh", -1):
        assert edit(client, cash, {"amount_paise": value}).status_code == 400
    for field, value in (("owner_code", "spouse"), ("line_key", "7A-ii")):
        assert edit(client, cash, {field: value}).status_code in (400, 422), field
    # A subtotal is left out of the totals.
    assert edit(client, cash, {"is_subtotal": True}).status_code == 200
    assert page(client)["data"]["totals"] != after


@override_settings(**ON)
def test_add_lines_only_from_an_affidavit(client: Client, loaded: None) -> None:
    asset = {
        "affidavit_id": affidavit(),
        "line_key": "7A-v",
        "owner_code": "self",
        "asset_kind_code": "movable",
        "asset_type_code": "vehicles",
        "amount_paise": 80_000_000,
    }
    assert add(client, "affidavit_asset", asset, source=NEWS).status_code == 422
    added = add(client, "affidavit_asset", asset)
    assert added.status_code == 201, added.content
    assert added.json()["data"]["id"] == ids.affidavit_line(affidavit(), "asset", "7a-v:self")
    assert add(client, "affidavit_asset", asset).status_code == 409
    assets = page(client)["data"]["assets"]
    assert len(assets) == 4

    debt = {
        "affidavit_id": affidavit(),
        "line_key": "8-ii",
        "owner_code": "spouse",
        "liability_type_code": "government dues",
        "amount_paise": 5000,
    }
    assert add(client, "affidavit_liability", debt).status_code == 201
    assert len(page(client)["data"]["liabilities"]) == 2

    school = {"affidavit_id": affidavit(), "qualification.en": "MA Economics", "year": "1997"}
    assert add(client, "affidavit_education", school).status_code == 201
    assert add(client, "affidavit_education", school).status_code == 409
    quals = [e["qualification"]["value"] for e in page(client)["data"]["education"]]
    assert {"en": "MA Economics"} in quals
    assert add(client, "affidavit_asset", {**asset, "owner_code": "cousin"}).status_code == 400
    assert verify_chain(connection.cursor()) == []


@override_settings(**ON)
def test_a_case_only_as_declared(client: Client, loaded: None) -> None:
    case = {
        "affidavit_id": affidavit(),
        "case_number": "CC 40/2030",
        "court.en": "Test Sessions Court",
        "sections": "IPC 147",
        "declared_status_code": "pending",
        "convicted": False,
    }
    from_news = add(client, "affidavit_case", case, source=NEWS)
    assert from_news.status_code == 422 and from_news.json()["error"]["code"] == "wrong_document"
    added = add(client, "affidavit_case", case)
    assert added.status_code == 201, added.content
    numbers = [c["case_number"]["value"] for c in page(client)["data"]["cases"]]
    assert "CC 40/2030" in numbers

    declared = line("case", "cc-12-2029")
    news = edit(client, declared, {"declared_status_code": "convicted"}, source=NEWS)
    assert news.status_code == 422
    # The court's record of the case now is a separate field, from the court's own record.
    checked = edit(
        client,
        declared,
        {"court_status_code": "acquitted", "status_checked_on": "2031-09-01"},
        source=COURT,
    )
    assert checked.status_code == 200, checked.content
    [cc12] = [c for c in page(client)["data"]["cases"] if c["case_number"]["value"] == "CC 12/2029"]
    assert cc12["declared_status"]["value"] == "pending"  # the declaration is unchanged
    assert cc12["court_check"]["status"]["value"] == "acquitted"
    assert edit(client, declared, {"case_number": "CC 13/2029"}).status_code == 422


@override_settings(**ON)
def test_withdraw_a_line_and_an_affidavit(client: Client, loaded: None) -> None:
    totals = page(client)["data"]["totals"]
    cash = line("asset", "7a-i:self")
    assert withdraw(client, cash).status_code == 200
    data = page(client)["data"]
    assert cash not in [a["id"] for a in data["assets"]] and len(data["assets"]) == 2
    assert data["totals"] != totals
    assert restore(client, cash).status_code == 200
    assert page(client)["data"]["totals"] == totals

    whole = affidavit()
    alone = withdraw(client, whole)
    assert alone.status_code == 409 and alone.json()["error"]["code"] == "has_children"
    assert cash in alone.json()["error"]["details"]["children"]
    gone = withdraw(client, whole, cascade=True)
    assert gone.status_code == 200, gone.content
    assert rows() == []
    pages.get(client, f"affidavits/{quote(whole, safe='')}", status=404)
    assert restore(client, cash).status_code == 409  # its affidavit first
    assert restore(client, whole).status_code == 200
    assert restore(client, cash).status_code == 200
    assert verify_chain(connection.cursor()) == []


@override_settings(**ON)
def test_add_an_affidavit_for_a_candidacy(client: Client, loaded: None) -> None:
    values = {"candidacy_id": candidacy(), "filed_on": "2031-03-25", "age_at_filing": 51}
    assert add(client, "affidavit", values, source=NEWS).status_code == 422
    added = add(client, "affidavit", values)
    assert added.status_code == 201, added.content
    second = added.json()["data"]["id"]
    assert second == ids.affidavit(candidacy(), "2031-03-25")
    assert add(client, "affidavit", values).status_code == 409
    found = [r for r in rows() if r[1] == second]
    assert found and found[0][4] is not None  # the document it was added from
    data = pages.get(client, f"affidavits/{quote(second, safe='')}")["data"]
    assert data["age"]["value"] == 51
    assert data["source"]["title"] == {"en": AFFIDAVIT_DOC["title"]}
    lok_sabha = add(client, "affidavit", {**values, "candidacy_id": pages.AC77})
    assert lok_sabha.status_code == 400  # not a candidacy


@override_settings(**ON)
def test_find_each_kind(client: Client, loaded: None) -> None:
    def found(kind: str, q: str) -> list[str]:
        response = client.get(f"/staff/v1/kinds/{kind}/records", {"q": q})
        assert response.status_code == 200, response.content
        return [x["id"] for x in response.json()["data"]["records"]]

    assert found("affidavit", "candidate one") == [affidavit()]
    assert found("affidavit_asset", "7A-i") == [line("asset", "7a-i:self")]
    assert found("affidavit_liability", "8-i") == [line("liability")]
    assert found("affidavit_education", "economics") == [line("education")]
    assert found("affidavit_case", "cc 12") == [line("case")]
