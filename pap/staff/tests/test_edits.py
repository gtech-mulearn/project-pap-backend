"""The staff edit API: corrections, refusals, soft delete and the projection rebuild.

Records come from the v2 collection loader's test workbook (fake names), so edits are
tested on exactly what the loaders write. Dates in the workbook are in 2031; the API is
read as of READ_ON (2032).
"""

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
from pap.ingest import text
from pap.ingest.ledger import Ledger, verify_chain
from pap.ingest.projector import Projector
from pap.ingest.workbooks import SourceDef

pytestmark = [pytest.mark.db, pytest.mark.django_db]

ON = {"STAFF_EDITS_ENABLED": True, "STAFF_EDIT_DATABASE": "default"}
REASON = "Spelling fixed from the official list."


@pytest.fixture(autouse=True)
def _fresh_throttle() -> None:
    cache.clear()


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pages.load(tmp_path)
    pages.read_after_load(monkeypatch)


# ---------------------------------------------------------------- helpers


def person_id(name: str) -> str:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT public_id FROM person_current WHERE name->>'en' = %s ORDER BY public_id",
            (name,),
        )
        return str(cursor.fetchone()[0])


def url(public_id: str, tail: str = "") -> str:
    return f"/staff/v1/records/{quote(public_id, safe='')}{tail}"


def send(client: Client, method: str, path: str, body: Any = None, **query: str) -> Any:
    if query:
        path += "?" + "&".join(f"{k}={v}" for k, v in query.items())
    return getattr(client, method)(
        path, data=json.dumps(body or {}), content_type="application/json"
    )


def claims(public_id: str, field: str) -> list[tuple[Any, ...]]:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT c.value #>> '{}', c.source_kind_code, c.supersession_reason, "
            "c.machine_translated, c.valid_from FROM claim c JOIN entity e ON e.id = c.entity_id "
            "WHERE e.public_id = %s AND c.field_key = %s ORDER BY c.chain_seq",
            (public_id, field),
        )
        return [tuple(r) for r in cursor.fetchall()]


def current(public_id: str) -> dict[str, Any]:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT name, slug, search_key, fact_refs FROM person_current WHERE public_id = %s",
            (public_id,),
        )
        row = cursor.fetchone()
    if row is None:
        return {}
    name, slug, key, refs = row
    load = lambda v: json.loads(v) if isinstance(v, str) else v  # noqa: E731
    return {"name": load(name), "slug": slug, "search_key": key, "refs": load(refs)}


def bare_person(name: str) -> str:
    """A person no other record names (the loaders always attach one to a term)."""
    ledger = Ledger(connection.cursor(), connection.connection)
    ledger.act_as("importer")
    source = ledger.source(
        SourceDef("t", "Test list", "Test office", "https://example.org/list", "web_page"), "kl"
    )
    entity_id, public_id = ledger.mint_person("kl")
    ledger.claim(entity_id, "kl", "name.en", name, pages.READ_ON, source, {})
    Projector(ledger).rebuild(entity_id)
    return public_id


def no_chain_problems() -> None:
    assert verify_chain(connection.cursor()) == []


# ---------------------------------------------------------------- switched off


def test_off_unless_enabled(client: Client, loaded: None) -> None:
    pid = person_id("Test Candidate One")
    assert client.get("/staff/v1/kinds").status_code == 503
    assert send(client, "patch", url(pid), {"values": {}, "reason": REASON}).status_code == 503
    with override_settings(STAFF_EDITS_ENABLED=True, STAFF_EDIT_DATABASE="no-such-alias"):
        assert client.get("/staff/v1/kinds").status_code == 503


# ---------------------------------------------------------------- reading


@override_settings(**ON)
def test_kinds_list_editable_fields_only(client: Client) -> None:
    response = client.get("/staff/v1/kinds")
    assert response.status_code == 200
    assert response["Cache-Control"] == "no-store"
    kinds = {k["kind"]: k for k in response.json()["data"]["kinds"]}
    person = {f["key"]: f for f in kinds["person"]["fields"]}
    assert set(person) == {"name.en", "name.ml", "honorific", "gender_code", "birth_date"}
    assert person["name.en"]["required"] is True
    assert person["name.ml"]["language"] == "ml"
    assert "withdrawn" not in person and "status" not in person
    # A code field lists its choices: fixed codes, or its template list's codes.
    assert "Dr." in person["honorific"]["codes"] and person["honorific"]["list"] is None
    gender = person["gender_code"]
    assert gender["list"] and gender["codes"] and gender["codes"] == sorted(gender["codes"])
    assert "codes" not in person["name.en"]


@override_settings(**ON)
def test_record_shows_values_and_history(client: Client, loaded: None) -> None:
    pid = person_id("Test Candidate One")
    body = client.get(url(pid)).json()["data"]
    assert body["id"] == pid and body["kind"] == "person" and body["withdrawn"] is False
    fields = {f["key"]: f for f in body["fields"]}
    shown = fields["name.en"]["shown"]
    assert shown["value"] == "Test Candidate One"
    assert shown["verified"] is False and shown["claim_id"]
    assert fields["name.en"]["history"][0]["recorded_by"] == "importer"
    # by entity UUID too
    with connection.cursor() as cursor:
        cursor.execute("SELECT id FROM entity WHERE public_id = %s", (pid,))
        entity_id = str(cursor.fetchone()[0])
    assert client.get(url(entity_id)).json()["data"]["id"] == pid
    assert client.get(url("pap-person:no-such")).status_code == 404


@override_settings(**ON)
def test_find_by_name(client: Client, loaded: None) -> None:
    found = client.get("/staff/v1/kinds/person/records", {"q": "candidate one"}).json()["data"]
    assert [r["title"] for r in found["records"]] == ["Test Candidate One"]
    assert client.get("/staff/v1/kinds/person/records", {"q": "x"}).status_code == 200
    assert client.get("/staff/v1/kinds/nothing/records", {"q": "xy"}).status_code == 404


# ---------------------------------------------------------------- correcting


@override_settings(**ON)
def test_patch_appends_a_correcting_claim_and_rebuilds_the_page(
    client: Client, loaded: None
) -> None:
    pid = person_id("Test Candidate One")
    before = claims(pid, "name.en")
    response = send(
        client, "patch", url(pid), {"values": {"name.en": "Test Candidate Won"}, "reason": REASON}
    )
    assert response.status_code == 200, response.content
    data = response.json()["data"]
    assert data["saved"] is True and data["check"] is False
    [change] = data["changed"]
    assert change["before"]["value"] == "Test Candidate One"
    assert change["after"]["value"] == "Test Candidate Won"
    assert change["after"]["verified"] is False
    assert change["after"]["source_kind"] == "editorial"
    after = claims(pid, "name.en")
    assert after[:-1] == before  # nothing overwritten
    value, kind, reason, _machine, valid_from = after[-1]
    assert value == "Test Candidate Won" and kind == "editorial"
    assert json.loads(reason) == {"en": REASON} if isinstance(reason, str) else reason
    assert valid_from == before[-1][4]  # a correction keeps the corrected value's date
    page = current(pid)
    assert page["name"]["en"] == "Test Candidate Won"
    assert page["slug"] == "test-candidate-won"
    assert page["refs"]["name_en"]["claim"] == change["after"]["claim_id"]
    shown = pages.get(client, f"people/{pid}")["data"]["name"]["en"]
    assert shown["value"] == "Test Candidate Won" and shown["verified"] is False
    no_chain_problems()


@override_settings(**ON)
def test_same_value_again_writes_nothing(client: Client, loaded: None) -> None:
    pid = person_id("Test Candidate One")
    body = {"values": {"name.en": "Test Candidate Won"}, "reason": REASON}
    send(client, "patch", url(pid), body)
    count = len(claims(pid, "name.en"))
    again = send(client, "patch", url(pid), body).json()["data"]
    assert again["changed"] == [] and again["unchanged"] == ["name.en"]
    assert len(claims(pid, "name.en")) == count


@override_settings(**ON)
def test_putting_back_an_older_value_is_written(client: Client, loaded: None) -> None:
    pid = person_id("Test Candidate One")
    send(client, "patch", url(pid), {"values": {"name.en": "Wrong Name"}, "reason": REASON})
    back = send(
        client, "patch", url(pid), {"values": {"name.en": "Test Candidate One"}, "reason": REASON}
    )
    assert back.json()["data"]["changed"][0]["after"]["value"] == "Test Candidate One"
    assert current(pid)["name"]["en"] == "Test Candidate One"
    no_chain_problems()


@override_settings(**ON)
def test_check_shows_the_change_and_saves_nothing(client: Client, loaded: None) -> None:
    pid = person_id("Test Candidate One")
    count = len(claims(pid, "name.en"))
    response = send(
        client,
        "patch",
        url(pid),
        {"values": {"name.en": "Test Candidate Won"}, "reason": REASON},
        check="1",
    )
    data = response.json()["data"]
    assert data["check"] is True and data["saved"] is False
    assert data["changed"][0]["after"]["value"] == "Test Candidate Won"
    assert len(claims(pid, "name.en")) == count
    assert current(pid)["name"]["en"] == "Test Candidate One"


@override_settings(**ON)
def test_a_stale_edit_is_refused(client: Client, loaded: None) -> None:
    pid = person_id("Test Candidate One")
    seen = client.get(url(pid)).json()["data"]["fields"][0]["shown"]["claim_id"]
    send(client, "patch", url(pid), {"values": {"name.en": "First Edit"}, "reason": REASON})
    late = send(
        client,
        "patch",
        url(pid),
        {"values": {"name.en": "Second Edit"}, "reason": REASON, "expected": {"name.en": seen}},
    )
    assert late.status_code == 409
    assert late.json()["error"]["code"] == "changed_meanwhile"
    assert current(pid)["name"]["en"] == "First Edit"


@override_settings(**ON)
def test_a_cited_source_and_a_new_web_link(client: Client, loaded: None) -> None:
    pid = person_id("Test Candidate One")
    link = {
        "url": "https://example.org/gazette/2031",
        "title": "Gazette notification",
        "publisher": "Test Election Office",
        "document_on": "2031-05-04",
        "record_type": "gazette",
        "page": 3,
    }
    response = send(
        client,
        "patch",
        url(pid),
        {"values": {"name.ml": "ടെസ്റ്റ് വൺ"}, "reason": REASON, "source": link},
    )
    after = response.json()["data"]["changed"][0]["after"]
    assert after["source_kind"] == "official_document" and after["source"]
    # the same source by its short ID
    again = send(
        client,
        "patch",
        url(pid),
        {"values": {"gender_code": "female"}, "reason": REASON, "source": {"id": after["source"]}},
    )
    assert again.json()["data"]["changed"][0]["after"]["source"] == after["source"]
    bad = send(
        client,
        "patch",
        url(pid),
        {"values": {"gender_code": "male"}, "reason": REASON, "source": {"url": "ftp://x"}},
    )
    assert bad.status_code == 400
    unknown = send(
        client,
        "patch",
        url(pid),
        {"values": {"gender_code": "male"}, "reason": REASON, "source": {"id": "nope"}},
    )
    assert unknown.status_code == 400


@override_settings(**ON)
def test_machine_translated_text_is_marked(client: Client, loaded: None) -> None:
    pid = person_id("Test Candidate One")
    send(
        client,
        "patch",
        url(pid),
        {
            "values": {"name.ml": "ടെസ്റ്റ് വൺ"},
            "reason": REASON,
            "machine_translated": ["name.ml"],
        },
    )
    assert claims(pid, "name.ml")[-1][3] is True


# ---------------------------------------------------------------- refusals


@pytest.mark.parametrize(
    ("values", "status", "field"),
    [
        ({"status": "Completed"}, 400, None),  # not an editable field (rule 6)
        ({"withdrawn": True}, 422, None),  # only DELETE withdraws
        ({"name.ml": "Test Latin"}, 400, "name.ml"),
        ({"name.en": "ടെസ്റ്റ്"}, 400, "name.en"),
        ({"name.en": "Call 98470 12345"}, 400, "name.en"),
        ({"name.en": "Pan ABCDE1234F"}, 400, "name.en"),
        ({"name.en": "   "}, 400, "name.en"),
        ({"name.en": None}, 400, "name.en"),  # required: cannot be cleared
        ({"gender_code": "unknown_gender"}, 400, "gender_code"),
        ({"honorific": "Sir"}, 400, "honorific"),
        ({"name.en": 12}, 400, "name.en"),
    ],
)
@override_settings(**ON)
def test_refused_values(
    client: Client, loaded: None, values: dict[str, Any], status: int, field: str | None
) -> None:
    pid = person_id("Test Candidate One")
    count = len(claims(pid, "name.en"))
    response = send(client, "patch", url(pid), {"values": values, "reason": REASON})
    assert response.status_code == status, response.content
    if field:
        assert field in response.json()["error"]["details"]["fields"]
    assert len(claims(pid, "name.en")) == count


@override_settings(**ON)
def test_a_list_label_is_stored_as_its_code(client: Client, loaded: None) -> None:
    pid = person_id("Test Candidate One")
    response = send(
        client, "patch", url(pid), {"values": {"gender_code": "Third gender"}, "reason": REASON}
    )
    assert response.json()["data"]["changed"][0]["after"]["value"] == "third_gender"


@pytest.mark.parametrize(
    "body",
    [
        {"values": {"name.en": "X Y"}},  # no reason
        {"values": {"name.en": "X Y"}, "reason": "ok"},  # too short
        {"values": {"name.en": "X Y"}, "reason": "call 98470 12345"},
        {"values": {"name.en": "X Y"}, "reason": REASON, "valid_from": "2999-01-01"},
        {"values": {"name.en": "X Y"}, "reason": REASON, "valid_from": "01-01-2031"},
        {"values": {"name.en": "X Y"}, "reason": REASON, "colour": "red"},
        {"values": {}, "reason": REASON},
        {"values": {"name.en": "X Y"}, "reason": REASON, "machine_translated": ["nope"]},
    ],
)
@override_settings(**ON)
def test_refused_requests(client: Client, loaded: None, body: dict[str, Any]) -> None:
    pid = person_id("Test Candidate One")
    assert send(client, "patch", url(pid), body).status_code == 400


@override_settings(**ON)
def test_a_date_before_the_value_shown_is_refused(client: Client, loaded: None) -> None:
    pid = person_id("Test Candidate One")
    shown_on = claims(pid, "name.en")[-1][4]
    early = send(
        client,
        "patch",
        url(pid),
        {"values": {"name.en": "Old Name"}, "reason": REASON, "valid_from": "2000-01-01"},
    )
    assert early.status_code == 422
    assert shown_on.isoformat() in early.json()["error"]["message"]
    later = send(
        client,
        "patch",
        url(pid),
        {"values": {"name.en": "New Name"}, "reason": REASON, "valid_from": "2031-12-31"},
    )
    assert later.status_code == 200
    assert current(pid)["name"]["en"] == "New Name"


@override_settings(**ON)
def test_put_needs_every_field(client: Client, loaded: None) -> None:
    pid = person_id("Test Candidate One")
    partial = send(client, "put", url(pid), {"values": {"name.en": "A B"}, "reason": REASON})
    assert partial.status_code == 400
    assert set(partial.json()["error"]["details"]["missing"]) == {
        "name.ml",
        "honorific",
        "gender_code",
        "birth_date",
    }
    full = send(
        client,
        "put",
        url(pid),
        {
            "values": {
                "name.en": "Test Candidate One",
                "name.ml": "ടെസ്റ്റ് ഒന്ന്",
                "honorific": "Dr.",
                "gender_code": None,
                "birth_date": None,
            },
            "reason": REASON,
        },
    )
    assert full.status_code == 200, full.content
    changed = {c["field"] for c in full.json()["data"]["changed"]}
    assert "honorific" in changed and "name.en" not in changed


@override_settings(**ON)
def test_clearing_a_field(client: Client, loaded: None) -> None:
    pid = person_id("Test Candidate One")
    titled = send(client, "patch", url(pid), {"values": {"honorific": "Dr."}, "reason": REASON})
    assert titled.status_code == 200, titled.content
    response = send(client, "delete", url(pid, "/fields/honorific"), {"reason": REASON})
    assert response.status_code == 200, response.content
    assert claims(pid, "honorific")[-1][0] is None
    # The English name is always required; the Malayalam name once a person has one (A2).
    assert "ml" in current(pid)["name"]
    for key in ("name.en", "name.ml"):
        required = send(client, "delete", url(pid, f"/fields/{key}"), {"reason": REASON})
        assert required.status_code == 400, key


# ---------------------------------------------------------------- soft delete


@override_settings(**ON)
def test_a_named_record_cannot_be_withdrawn(client: Client, loaded: None) -> None:
    pid = person_id("Test Councillor Three")  # office terms hang on this person
    response = send(client, "delete", url(pid), {"reason": REASON})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "still_used"
    assert current(pid)


@override_settings(**ON)
def test_withdraw_and_restore(client: Client, loaded: None) -> None:
    pid = bare_person("Test Duplicate Person")
    pages.get(client, f"people/{pid}")
    gone = send(
        client,
        "delete",
        url(pid),
        {"reason": "Loaded twice by mistake.", "accept_warnings": ["hides_public_page"]},
    )
    assert gone.status_code == 200, gone.content
    assert gone.json()["data"]["withdrawn"] is True
    assert current(pid) == {}  # the page row is gone
    pages.get(client, f"people/{pid}", status=404)
    assert claims(pid, "name.en")  # the ledger keeps everything
    record = client.get(url(pid)).json()["data"]
    assert record["withdrawn"] is True
    assert record["withdrawal_history"][0]["reason"] == {"en": "Loaded twice by mistake."}
    found = client.get("/staff/v1/kinds/person/records", {"q": "duplicate"}).json()["data"]
    assert found["records"][0]["withdrawn"] is True
    # editing a withdrawn record is refused; withdrawing again changes nothing
    edit = send(client, "patch", url(pid), {"values": {"name.en": "X Y"}, "reason": REASON})
    assert edit.status_code == 409
    assert send(client, "delete", url(pid), {"reason": REASON}).json()["data"]["changed"] is False
    back = send(client, "post", url(pid, "/restore"), {"reason": "Not a duplicate after all."})
    assert back.status_code == 200 and back.json()["data"]["withdrawn"] is False
    assert current(pid)["name"]["en"] == "Test Duplicate Person"
    pages.get(client, f"people/{pid}")
    again = send(client, "post", url(pid, "/restore"), {"reason": REASON})
    assert again.json()["data"]["changed"] is False
    no_chain_problems()


@override_settings(**ON)
def test_withdraw_needs_a_reason_and_check_saves_nothing(client: Client, loaded: None) -> None:
    pid = bare_person("Test Duplicate Person")
    assert send(client, "delete", url(pid), {}).status_code == 400
    assert send(client, "delete", url(pid), {"reason": REASON, "cascade": "yes"}).status_code == 400
    checked = send(client, "delete", url(pid), {"reason": REASON}, check="1")
    assert checked.json()["data"]["saved"] is False
    assert current(pid)


# ---------------------------------------------------------------- loaders and projector


@override_settings(**ON)
def test_reloading_the_sheet_keeps_the_editors_fix(
    client: Client, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pages.load(tmp_path)
    pid = person_id("Test Candidate One")
    send(client, "patch", url(pid), {"values": {"name.en": "Test Candidate Won"}, "reason": REASON})
    pages.load(tmp_path)  # the same sheet, same sources, same values
    assert current(pid)["name"]["en"] == "Test Candidate Won"


def test_projector_rebuild_matches_what_the_loader_wrote(tmp_path: Path) -> None:
    pages.load(tmp_path)
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT entity_id, name, slug, search_key, gender_code, links, fact_refs "
            "FROM person_current ORDER BY entity_id"
        )
        loaded = [tuple(r) for r in cursor.fetchall()]
        ledger = Ledger(cursor, connection.connection)
        ledger.act_as("importer")
        for row in loaded:
            Projector(ledger).rebuild(row[0])
        cursor.execute(
            "SELECT entity_id, name, slug, search_key, gender_code, links, fact_refs "
            "FROM person_current ORDER BY entity_id"
        )
        rebuilt = [tuple(r) for r in cursor.fetchall()]
    assert loaded and rebuilt == loaded


def test_ledger_correct_appends_even_when_an_older_claim_had_the_value() -> None:
    ledger = Ledger(connection.cursor(), connection.connection)
    ledger.act_as("importer")
    source = ledger.source(
        SourceDef("t", "Test list", "Test office", "https://example.org/l", "web_page"), "kl"
    )
    entity_id, _ = ledger.mint_person("kl")
    day = pages.READ_ON
    ledger.claim(entity_id, "kl", "name.en", "A", day, source, {})
    ledger.claim(entity_id, "kl", "name.en", "B", day, source, {})
    # claim() treats A as already said by this source; correct() writes it
    assert ledger.claim(entity_id, "kl", "name.en", "A", day, source, {})["claim"]
    before = ledger.stats.get("claims added", 0)
    ledger.correct(entity_id, "kl", "name.en", "A", day, source, {}, {"en": "back to A"})
    assert ledger.stats["claims added"] == before + 1
    no_chain_problems()


# ---------------------------------------------------------------- personal data


@pytest.mark.parametrize(
    ("value", "refused"),
    [
        ("ABCDE1234F", True),
        ("PAN: abcde1234f", False),  # lower case is not a PAN as printed
        ("2345 6789 0123", True),
        ("2024 2025 2026", False),  # years, not an Aadhaar number
        ("Order 1234/2031", False),
        ("CC 123/2031 at JFCM", False),
    ],
)
def test_identity_numbers_are_refused(value: str, refused: bool) -> None:
    assert (text.personal_data_error(value) is not None) is refused
