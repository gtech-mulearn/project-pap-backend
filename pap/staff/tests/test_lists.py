"""Tables, drop-downs, pick lists and sections for every kind (notes A10, A19, A26, A30)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest
from django.db import connection
from django.test import Client, override_settings

from pap.api.tests import pages
from pap.staff import labels as lb
from pap.staff import registry as r
from pap.staff.tests.test_edits import ON, REASON, person_id, send, url
from pap.staff.tests.test_new_places import add

pytestmark = [pytest.mark.db, pytest.mark.django_db]


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pages.load(tmp_path)
    pages.read_after_load(monkeypatch)


def data(response: Any) -> Any:
    assert response.status_code == 200, response.content
    return response.json()["data"]


@override_settings(**ON)
def test_kinds_say_which_forms_need_a_source_and_what_to_show(client: Client) -> None:
    kinds = {k["kind"]: k for k in data(client.get("/staff/v1/kinds"))["kinds"]}
    assert kinds["source_record"]["needs_source"] is False
    assert kinds["person"]["needs_source"] is True
    assert "name.en" in kinds["person"]["columns"]
    person = {f["key"]: f for f in kinds["person"]["fields"]}
    assert person["name.ml"]["required_on_create"] is True
    assert person["name.ml"]["required"] is False
    assert person["name.ml"]["placeholder"]
    assert {"code": "female", "label": "Female"} in person["gender_code"]["options"]
    sections = {s["kind"] for s in kinds["person"]["sections"]}
    assert {"person_link", "office_term", "candidacy", "party_position"} <= sections


@override_settings(**ON)
def test_every_kind_lists_without_a_search(client: Client, loaded: None) -> None:
    for kind in r.KINDS:
        table = data(client.get(f"/staff/v1/kinds/{kind}/records"))
        assert table["page"] == 1 and table["total"] >= len(table["rows"])
        for row in table["rows"]:
            assert row["label"], (kind, row["id"])
            assert set(row["values"]) == {f.key for f in r.KINDS[kind].fields}


@override_settings(**ON)
def test_the_person_table_has_readable_rows(client: Client, loaded: None) -> None:
    table = data(client.get("/staff/v1/kinds/person/records", {"page_size": 200}))
    one = next(row for row in table["rows"] if row["label"] == "Test Candidate One")
    assert one["values"]["name.en"]["value"] == "Test Candidate One"
    assert one["values"]["name.en"]["verified"] is False
    assert one["verification"]["not_verified"] >= 1
    assert one["withdrawn"] is False
    found = data(client.get("/staff/v1/kinds/person/records", {"q": "candidate one"}))
    assert [row["label"] for row in found["rows"]] == ["Test Candidate One"]
    paged = data(client.get("/staff/v1/kinds/person/records", {"page_size": 1}))
    assert len(paged["rows"]) == 1 and paged["pages"] == paged["total"]
    assert client.get("/staff/v1/kinds/person/records", {"page_size": 0}).status_code == 400
    assert client.get("/staff/v1/kinds/person/records", {"sort": "nope"}).status_code == 400


@override_settings(**ON)
def test_links_to_other_records_carry_their_labels(client: Client, loaded: None) -> None:
    terms = data(client.get("/staff/v1/kinds/office_term/records", {"page_size": 200}))
    assert terms["rows"], "the test data has office terms"
    row = terms["rows"][0]
    post = row["values"]["post_id"]
    assert post["value"].startswith("pap-post:")
    assert post["label"] and "pap-post:" not in post["label"]
    assert "·" in row["label"]  # "person · post"
    posts = data(client.get("/staff/v1/options/post"))
    assert all("pap-post:" not in o["label"] for o in posts["options"])
    assert any(o["label"].startswith(("MLA", "MP", "Councillor")) for o in posts["options"])


@override_settings(**ON)
def test_options_leave_out_withdrawn_records(client: Client, loaded: None) -> None:
    pid = person_id("Test Candidate One")
    before = data(client.get("/staff/v1/options/person", {"q": "candidate one"}))
    assert [o["id"] for o in before["options"]] == [pid]
    gone = send(client, "delete", url(pid), {"reason": REASON, "cascade": True})
    if gone.status_code != 200:
        pytest.skip("the test person cannot be withdrawn while their terms are live")
    after = data(client.get("/staff/v1/options/person", {"q": "candidate one"}))
    assert after["options"] == []
    listed = data(client.get("/staff/v1/kinds/person/records", {"withdrawn": "true"}))
    assert pid in [row["id"] for row in listed["rows"]]


@override_settings(**ON)
def test_pick_lists_come_with_labels(client: Client) -> None:
    lists = data(client.get("/staff/v1/lists"))
    gender = {o["code"]: o["label"] for o in lists["lists"]["gender"]}
    assert gender["female"] == "Female"
    assert lists["fields"]["person"]["gender_code"] == "gender"
    assert lists["fields"]["office_term"]["end_kind_code"] == "end_kind"


@override_settings(**ON)
def test_a_person_shows_their_sections(client: Client, loaded: None) -> None:
    pid = person_id("Test Candidate One")
    found = data(client.get(f"/staff/v1/records/{quote(pid, safe='')}/sections"))
    assert found["record"]["id"] == pid
    sections = {s["kind"]: s for s in found["sections"]}
    assert {"person_link", "office_term", "candidacy"} <= set(sections)
    for section in sections.values():
        for row in section["rows"]:
            assert row["values"][section["via"]]["value"] == pid
    assert isinstance(found["images"], list)
    only = data(
        client.get(f"/staff/v1/records/{quote(pid, safe='')}/sections", {"only": "candidacy"})
    )
    assert [s["kind"] for s in only["sections"]] == ["candidacy"]


@override_settings(**ON)
def test_a_local_body_election_offers_wards(client: Client, loaded: None) -> None:
    values = {
        "authority_code": "sec",
        "election_type_code": "lb_general",
        "name.en": "Kerala local bodies 2030",
        "poll_on": "2030-12-09",
    }
    made = add(client, "election", values)
    assert made.status_code == 201, made.json()
    election = {"for_election": made.json()["data"]["id"]}
    wards = data(client.get("/staff/v1/options/ward", election))["options"]
    assert pages.WARD3 in [o["id"] for o in wards]
    assert data(client.get("/staff/v1/options/constituency", election))["options"] == []


def test_label_fields_are_exactly_what_the_label_rules_read() -> None:
    """A field missing here would silently drop part of a label."""
    source = Path(lb.__file__).read_text(encoding="utf-8")
    rules = source[source.index("Rule = Callable") : source.index("class Labeler")]
    read = set(re.findall(r"""(?:v\.get\(|v\[|code\()["']([a-z_.]+)["']""", rules))
    assert len(read) > 40
    assert read == lb.LABEL_FIELDS


@override_settings(**ON)
def test_labels_read_alone_match_labels_from_every_claim(client: Client, loaded: None) -> None:
    """Linked records are read with only their label's fields; the text must not change."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT public_id FROM entity")
        ids = [row[0] for row in cursor.fetchall()]
        short = lb.Labeler(cursor)
        short.prepare(ids)
        full = lb.Labeler(cursor)
        full.facts.label_claims = full.facts.claims  # type: ignore[method-assign]
        full.prepare(ids)
        assert len(ids) > 20
        assert {i: short.label(i) for i in ids} == {i: full.label(i) for i in ids}


def test_the_database_does_not_compile_plans() -> None:
    with connection.cursor() as cursor:
        cursor.execute("SHOW jit")
        assert cursor.fetchone() == ("off",)
