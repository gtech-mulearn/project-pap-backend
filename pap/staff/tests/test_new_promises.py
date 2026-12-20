"""Adding manifestos, promises, government statements, field observations and sources
through the staff edit API.

A manifesto is its election, issuer, language and (for a local poll) the place it covers; a
promise is its manifesto and number, and its words in the manifesto's own language are
required. A government statement stands on its document and is kept apart from the
documented status. A field observation is always our observation, whatever document it
cites, and can cite more documents later. A new web source cites itself.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from django.core.cache import cache
from django.db import connection
from django.test import Client, override_settings

from pap.api.tests import pages
from pap.ingest import ids
from pap.staff.tests.test_edits import ON, REASON, send, url
from pap.staff.tests.test_new_places import SOURCE, add

pytestmark = [pytest.mark.db, pytest.mark.django_db]

NOTES = {
    "url": "https://example.org/visits/road-2032",
    "title": "Site visit notes, market road",
    "publisher": "Test field team",
    "record_type": "other",
}


@pytest.fixture(autouse=True)
def _fresh_throttle() -> None:
    cache.clear()


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pages.load(tmp_path)
    pages.read_after_load(monkeypatch)


def one(sql: str, *params: Any) -> Any:
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        return cursor.fetchone()


def public_id_of(kind: str) -> str:
    return str(
        one("SELECT public_id FROM entity WHERE entity_type_code = %s ORDER BY 1 LIMIT 1", kind)[0]
    )


def problems(response: Any) -> dict[str, str]:
    fields: dict[str, str] = response.json()["error"]["details"]["fields"]
    return fields


def party_tpa() -> str:
    return str(one("SELECT public_id FROM party_current WHERE short_name ->> 'en' = 'TPA'")[0])


def local_poll(client: Client) -> str:
    response = add(
        client,
        "election",
        {
            "authority_code": "sec",
            "election_type_code": "lb_general",
            "name.en": "Test local body election 2030",
            "poll_on": "2030-12-08",
        },
    )
    assert response.status_code == 201, response.json()
    return str(response.json()["data"]["id"])


# ---------------------------------------------------------------- manifestos and promises


@override_settings(**ON)
def test_add_a_manifesto_in_its_language(client: Client, loaded: None) -> None:
    party = party_tpa()
    # The loader's English manifesto of this party for this poll is there already.
    again = add(
        client,
        "manifesto",
        {"election_id": pages.ELECTION, "issuer_id": party, "language_tag": "en"},
    )
    assert again.status_code == 409 and again.json()["error"]["code"] == "exists"
    response = add(
        client,
        "manifesto",
        {
            "election_id": pages.ELECTION,
            "issuer_id": party,
            "language_tag": "ml",
            "title.ml": "പ്രകടന പത്രിക",
            "page_count": 12,
        },
    )
    assert response.status_code == 201, response.json()
    assert response.json()["data"]["id"] == ids.manifesto(pages.ELECTION, party, "ml")
    # Its language is part of its ID.
    moved = send(
        client,
        "patch",
        url(response.json()["data"]["id"]),
        {"values": {"language_tag": "en"}, "reason": REASON},
    )
    assert moved.status_code == 422 and moved.json()["error"]["code"] == "part_of_id"


@override_settings(**ON)
def test_a_local_manifesto_belongs_to_a_local_poll(client: Client, loaded: None) -> None:
    party = party_tpa()
    assembly = add(
        client,
        "manifesto",
        {
            "election_id": pages.ELECTION,
            "issuer_id": party,
            "language_tag": "en",
            "scope_place_id": pages.BODY,
        },
    )
    assert assembly.status_code == 422
    assert "scope_place_id" in problems(assembly)
    poll = local_poll(client)
    local = add(
        client,
        "manifesto",
        {
            "election_id": poll,
            "issuer_id": party,
            "language_tag": "en",
            "scope_place_id": pages.BODY,
        },
    )
    assert local.status_code == 201, local.json()
    assert local.json()["data"]["id"] == ids.manifesto(poll, party, f"en@{pages.BODY}")
    seat = add(
        client,
        "manifesto",
        {
            "election_id": poll,
            "issuer_id": party,
            "language_tag": "en",
            "scope_place_id": pages.AC77,
        },
    )
    assert seat.status_code == 400  # a seat is not a local body or ward


@override_settings(**ON)
def test_a_promise_needs_its_own_words(client: Client, loaded: None) -> None:
    book = public_id_of("manifesto")
    translated_only = add(
        client,
        "promise",
        {"manifesto_id": book, "sequence_no": 7, "promise_text.ml": "500 വീടുകൾ"},
    )
    assert translated_only.status_code == 422
    assert "promise_text.en" in problems(translated_only)
    wordless = add(client, "promise", {"manifesto_id": book, "sequence_no": 7})
    assert wordless.status_code == 422
    taken = add(
        client, "promise", {"manifesto_id": book, "sequence_no": 1, "promise_text.en": "Roads"}
    )
    assert taken.status_code == 409 and taken.json()["error"]["code"] == "exists"
    zero = add(
        client, "promise", {"manifesto_id": book, "sequence_no": 0, "promise_text.en": "Roads"}
    )
    assert zero.status_code == 422
    response = add(
        client,
        "promise",
        {
            "manifesto_id": book,
            "sequence_no": 7,
            "promise_text.en": "Build 20 school toilets",
            "target_quantity": 20,
            "target_unit_code": "buildings",
        },
    )
    assert response.status_code == 201, response.json()
    promise = response.json()["data"]["id"]
    assert promise == ids.promise(book, 7)
    row = one(
        "SELECT promise_text ->> 'en', target_quantity FROM promise_current WHERE public_id = %s",
        promise,
    )
    assert row[0] == "Build 20 school toilets" and float(row[1]) == 20
    # A promise's status is never a field (rule 6).
    status = send(
        client, "patch", url(promise), {"values": {"status": "completed"}, "reason": REASON}
    )
    assert status.status_code == 400


# ---------------------------------------------------------------- government statements


@override_settings(**ON)
def test_a_government_statement_stands_on_its_document(client: Client, loaded: None) -> None:
    promise = public_id_of("promise")
    statement = {
        "subject_id": promise,
        "issued_by.en": "Test Housing Department",
        "statement.en": "420 of 500 homes are complete",
        "issued_on": "2033-03-01",
        "stated_figure": 420,
        "stated_total": 500,
    }
    response = add(client, "government_claim", statement)
    assert response.status_code == 201, response.json()
    found = response.json()["data"]["id"]
    assert found.startswith(f"pap-gclaim:{promise}#") or promise in found
    cites = one(
        "SELECT c.original_url FROM government_claim g JOIN entity e ON e.id = g.id "
        "JOIN source_current c ON c.entity_id = g.source_record_id WHERE e.public_id = %s",
        found,
    )
    assert cites[0] == SOURCE["url"]
    same_document = add(
        client,
        "government_claim",
        {**statement, "statement.en": "Most homes are complete", "statement.ml": None},
    )
    assert same_document.status_code == 409
    assert same_document.json()["error"]["code"] == "possible_duplicate"
    wordless = add(client, "government_claim", {"subject_id": promise, "stated_figure": 1})
    assert wordless.status_code == 422
    # The promise's documented page does not take the government's figure.
    row = one("SELECT target_quantity FROM promise_current WHERE public_id = %s", promise)
    assert float(row[0]) == 500


# ---------------------------------------------------------------- field observations


@override_settings(**ON)
def test_a_site_check_is_our_observation(client: Client, loaded: None) -> None:
    work = public_id_of("work")
    base = {
        "visit_kind_code": "work_site_check",
        "work_id": work,
        "observed_on": "2032-02-10",
        "observation.en": "Half the road is tarred",
        "work_done_pct": 50,
    }
    response = send(
        client,
        "post",
        "/staff/v1/kinds/field_observation/records",
        {"values": base, "reason": REASON, "source": NOTES},
    )
    assert response.status_code == 201, response.json()
    seen = response.json()["data"]["id"]
    assert seen.endswith(seen.split("#")[-1]) and work in seen
    kinds = one(
        "SELECT array_agg(DISTINCT c.source_kind_code) FROM claim c JOIN entity e "
        "ON e.id = c.entity_id WHERE e.public_id = %s",
        seen,
    )
    assert kinds[0] == ["observation"]
    listed = client.get(f"{url(seen)}/observation-sources").json()["data"]["sources"]
    assert [s["title"] for s in listed] == [NOTES["title"]]
    # A photo added later; the same document twice is refused.
    photo = {**NOTES, "url": "https://example.org/visits/road-2032.jpg", "title": "Road photo"}
    more = send(
        client, "post", f"{url(seen)}/observation-sources", {"reason": REASON, "source": photo}
    )
    assert more.status_code == 201, more.json()
    twice = send(
        client, "post", f"{url(seen)}/observation-sources", {"reason": REASON, "source": photo}
    )
    assert twice.status_code == 409
    listed = client.get(f"{url(seen)}/observation-sources").json()["data"]["sources"]
    assert len(listed) == 2 and listed[1]["locators"][0]["reason"]["en"] == REASON
    # Only an observation lists documents here.
    wrong = client.get(f"{url(work)}/observation-sources")
    assert wrong.status_code == 422
    # The same day and words again is the same observation.
    again = add(client, "field_observation", base)
    assert again.status_code == 409


@override_settings(**ON)
def test_a_visit_names_its_own_subject(client: Client, loaded: None) -> None:
    work = public_id_of("work")
    mixed = add(
        client,
        "field_observation",
        {
            "visit_kind_code": "ward_sabha_visit",
            "work_id": work,
            "observed_on": "2032-03-01",
            "observation.en": "Ward sabha met",
        },
    )
    assert mixed.status_code == 422
    assert set(problems(mixed)) == {"ward_id", "work_id"}
    visit = add(
        client,
        "field_observation",
        {
            "visit_kind_code": "ward_sabha_visit",
            "ward_id": pages.WARD3,
            "observed_on": "2032-03-01",
            "observation.en": "Ward sabha met; 40 people came",
        },
    )
    assert visit.status_code == 201, visit.json()
    assert visit.json()["data"]["id"].startswith(f"pap-obs:{pages.WARD3}#2032-03-01#") or (
        pages.WARD3 in visit.json()["data"]["id"]
    )
    gone = send(client, "delete", url(visit.json()["data"]["id"]), {"reason": REASON})
    assert gone.status_code == 200
    closed = send(
        client,
        "post",
        f"{url(visit.json()['data']['id'])}/observation-sources",
        {"reason": REASON, "source": NOTES},
    )
    assert closed.status_code == 409 and closed.json()["error"]["code"] == "withdrawn"


# ---------------------------------------------------------------- sources


@override_settings(**ON)
def test_add_a_web_source_that_cites_itself(client: Client, loaded: None) -> None:
    values = {
        "url": "https://example.org/go/2033-17",
        "title.en": "G.O. 17/2033 on market roads",
        "issuer_name.en": "Test Local Self Government Department",
        "official_reference": "G.O.(Rt) 17/2033",
        "document_on": "2033-01-20",
        "record_type_code": "government_order",
        "publishable": False,
    }
    with_source = send(
        client,
        "post",
        "/staff/v1/kinds/source_record/records",
        {"values": values, "reason": REASON, "source": SOURCE},
    )
    assert with_source.status_code == 400
    response = send(
        client,
        "post",
        "/staff/v1/kinds/source_record/records",
        {"values": values, "reason": REASON},
    )
    assert response.status_code == 201, response.json()
    new = response.json()["data"]["id"]
    row = one(
        "SELECT r.publishable, c.official_reference, c.title ->> 'en', cl.source_record_id = r.id "
        "FROM source_record r JOIN entity e ON e.id = r.id "
        "JOIN source_current c ON c.entity_id = r.id "
        "JOIN claim cl ON cl.entity_id = r.id AND cl.field_key = 'title.en' "
        "WHERE e.public_id = %s",
        new,
    )
    assert row == (False, "G.O.(Rt) 17/2033", values["title.en"], True)
    again = send(
        client,
        "post",
        "/staff/v1/kinds/source_record/records",
        {"values": values, "reason": REASON},
    )
    assert again.status_code == 409 and again.json()["error"]["code"] == "exists"
    retitled = send(
        client,
        "post",
        "/staff/v1/kinds/source_record/records",
        {"values": {**values, "title.en": "Market roads order"}, "reason": REASON},
    )
    assert retitled.status_code == 409
    assert retitled.json()["error"]["code"] == "possible_duplicate"
    # Cited by its ID afterwards, like any source.
    cited = add(
        client,
        "promise",
        {"manifesto_id": public_id_of("manifesto"), "sequence_no": 9, "promise_text.en": "Roads"},
        source={"id": new},
        accept_warnings=["source_link_only"],  # the G.O. was added link-only
    )
    assert cited.status_code == 201, cited.json()
