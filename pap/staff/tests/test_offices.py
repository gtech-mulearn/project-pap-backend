"""Office terms through the staff edit API: dates, party, how a term began and ended, one holder
per post at a time, withdraw and restore (keeping the House term), and the loaders' rows
rebuilt from the claims."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from django.core.cache import cache
from django.db import connection
from django.test import Client, override_settings

from pap.api.tests import pages
from pap.ingest.ledger import Ledger, verify_chain
from pap.ingest.projector import Projector
from pap.ingest.tests import collection_factory as factory
from pap.staff.tests.test_edits import ON, REASON, person_id, send, url

pytestmark = [pytest.mark.db, pytest.mark.django_db]

AC77 = pages.AC77
MLA = f"pap-term:{AC77}#mla@2031"
EARLIER_MLA = f"pap-term:{AC77}#mla@2026"
COUNCILLOR = f"pap-term:{pages.WARD3}#councillor@2025"
CHAIRPERSON = "pap-term:ocd-division/country:in/state:kl/mty:999001#chairperson@2025"
COMMITTEE = (
    "pap-term:ocd-division/country:in/state:kl/mty:999001"
    "#standing_committee_chairperson:works@2026-01-05"
)
SOURCE = {
    "url": "https://example.org/assembly/members-2031",
    "title": "Members of the Test Assembly",
    "publisher": "Test Assembly Secretariat",
    "record_type": "member_list",
}
COLUMNS = (
    "entity_id, public_id, post_id, person_id, place_id, party_id, start_on, end_on, "
    "start_kind_code, end_kind_code, portfolio, legislature_term_id"
)


def rows() -> factory.Rows:
    """The page data, plus the seat's earlier member (term ended) and two committee members
    (members share one post)."""
    data = pages.rows()
    data["Representatives"] += [
        {
            **factory._rep("REP-0009", "mla", None, date(2026, 5, 21), "General election"),
            "name_en": "Test Earlier Member",
            "name_local": "ടെസ്റ്റ് മുൻ",
            "title": None,
            "party": "Independent",
            "end_on": date(2031, 5, 4),
            "end_kind": "Term ended",
            "legislature_term_ref": None,
        }
    ]
    data["Committee roles"] += [
        {
            "row_ref": f"COM-000{n}",
            "office_holder_ref": holder,
            "local_body": "Testtown Municipality",
            "committee": "Works",
            "role": "Member",
            "start_on": date(2026, 1, 5),
            "source_ref": "SRC-0002",
        }
        for n, holder in ((2, "REP-0003"), (3, "REP-0001"))
    ]
    return data


@pytest.fixture(autouse=True)
def _fresh_throttle() -> None:
    cache.clear()


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pages.load(tmp_path, rows())
    pages.read_after_load(monkeypatch)


def term(public_id: str) -> dict[str, Any] | None:
    with connection.cursor() as cursor:
        cursor.execute(
            f"SELECT {COLUMNS}, fact_refs FROM office_term_current WHERE public_id = %s",  # noqa: S608
            (public_id,),
        )
        row = cursor.fetchone()
        if row is None:
            return None
        names = [c.strip() for c in COLUMNS.split(",")] + ["refs"]
        out = dict(zip(names, row, strict=True))
        if isinstance(out["refs"], str):
            out["refs"] = json.loads(out["refs"])
        return out


def member_terms() -> list[str]:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT public_id FROM office_term_current "
            "WHERE public_id LIKE '%%standing_committee_member%%' ORDER BY public_id"
        )
        return [r[0] for r in cursor.fetchall()]


def edit(client: Client, public_id: str, values: dict[str, Any], **extra: Any) -> Any:
    return send(client, "patch", url(public_id), {"values": values, "reason": REASON, **extra})


def problems(response: Any) -> dict[str, str]:
    fields: dict[str, str] = response.json()["error"]["details"]["fields"]
    return fields


def seat_holders(client: Client, path: str) -> dict[str, str]:
    """MLA rows of a list, as holder name -> start date shown."""
    return {
        r["person"]["name"]["en"]: r["start_on"]["value"]
        for r in pages.get(client, path)["data"]
        if r.get("role") == "mla"
    }


def snapshot() -> list[tuple[Any, ...]]:
    with connection.cursor() as cursor:
        cursor.execute(
            f"SELECT {COLUMNS}, fact_refs FROM office_term_current ORDER BY entity_id"  # noqa: S608
        )
        return [tuple(r) for r in cursor.fetchall()]


def _refs(raw: Any) -> dict[str, Any]:
    refs = json.loads(raw) if isinstance(raw, str) else raw
    return {k: v for k, v in (refs or {}).items() if v is not None}


# ---------------------------------------------------------------- the projection


def test_rebuilding_every_term_gives_what_the_loader_wrote(tmp_path: Path) -> None:
    """Each loaded term rebuilt from its claims matches the loader's row: every column, and
    every citation the loader kept (a rebuild may cite more fields, never fewer)."""
    pages.load(tmp_path, rows())
    loaded = snapshot()
    with connection.cursor() as cursor:
        ledger = Ledger(cursor, connection.connection)
        ledger.act_as("importer")
        for row in loaded:
            Projector(ledger).rebuild(row[0])
    rebuilt = snapshot()
    assert len(loaded) == len(rebuilt) >= 7
    for before, after in zip(loaded, rebuilt, strict=True):
        assert before[:-1] == after[:-1], before[1]
        old, new = _refs(before[-1]), _refs(after[-1])
        assert {k: new.get(k) for k in old} == old, before[1]
    assert any(r[-2] is not None for r in rebuilt)  # House terms kept


# ---------------------------------------------------------------- correcting a term


@override_settings(**ON)
def test_correct_the_start_date_with_a_source(client: Client, loaded: None) -> None:
    before = term(MLA)
    assert before is not None and before["start_on"] == date(2031, 5, 10)
    response = edit(client, MLA, {"start_on": "2031-05-12"}, source=SOURCE)
    assert response.status_code == 200, response.content
    [change] = response.json()["data"]["changed"]
    assert change["before"]["value"] == "2031-05-10" and change["after"]["value"] == "2031-05-12"
    after = term(MLA)
    assert after is not None and after["start_on"] == date(2031, 5, 12)
    assert after["refs"]["start_on"]["claim"] == change["after"]["claim_id"]
    assert after["legislature_term_id"] == before["legislature_term_id"]  # not a claim: kept
    [shown] = [
        r
        for r in pages.get(client, f"places/{AC77}/representatives")["data"]
        if r["person"]["name"]["en"] == "Test Candidate One"
    ]
    assert shown["start_on"]["value"] == "2031-05-12"
    assert shown["start_on"]["verified"] is False and shown["term"] == "2031"
    assert verify_chain(connection.cursor()) == []


@override_settings(**ON)
def test_a_term_edit_queues_the_term_the_person_and_the_seat(client: Client, loaded: None) -> None:
    def queue() -> set[tuple[str, str]]:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT o.event_key, e.public_id FROM publish_outbox o "
                "JOIN entity e ON e.id = o.entity_id WHERE o.event_key LIKE 'staff:%%'"
            )
            return set(cursor.fetchall())

    before = queue()  # the load queues the state, whose name it adds (pap/ingest/curated.py)
    assert edit(client, MLA, {"portfolio.en": "Testing"}).status_code == 200
    queued = {public_id for _, public_id in queue() - before}
    assert queued == {MLA, person_id("Test Candidate One"), AC77}


@override_settings(**ON)
def test_party_can_be_independent_but_must_be_a_live_party(client: Client, loaded: None) -> None:
    assert term(MLA)["party_id"] is not None  # type: ignore[index]
    response = edit(client, MLA, {"party_id": "independent"})
    assert response.status_code == 200, response.content
    assert term(MLA)["party_id"] is None  # type: ignore[index]
    assert "party" in term(MLA)["refs"]  # type: ignore[index]  # cited, even when independent
    response = edit(client, MLA, {"party_id": "pap-party:in/tpa"})
    assert response.status_code == 200, response.content
    assert term(MLA)["party_id"] is not None  # type: ignore[index]
    for wrong in ("pap-party:in/nobody", person_id("Test Candidate One"), "Independent party"):
        refused = edit(client, MLA, {"party_id": wrong})
        assert refused.status_code == 400, (wrong, refused.content)
        assert "party_id" in problems(refused)


@override_settings(**ON)
def test_codes_dates_and_numbers_are_checked(client: Client, loaded: None) -> None:
    refused = edit(
        client,
        MLA,
        {
            "start_kind_code": "won",
            "end_kind_code": "Fired",
            "start_on": "10/05/2031",
            "age_at_start": -3,
            "portfolio.en": "Phone 9876543210",
        },
    )
    assert refused.status_code == 400
    assert set(problems(refused)) == {
        "start_kind_code",
        "end_kind_code",
        "start_on",
        "age_at_start",
        "portfolio.en",
    }
    # A list label is taken as its code.
    ok = edit(client, MLA, {"end_on": "2036-05-01", "end_kind_code": "Resigned"})
    assert ok.status_code == 200, ok.content
    assert term(MLA)["end_kind_code"] == "resigned"  # type: ignore[index]


@override_settings(**ON)
def test_how_a_term_ended_goes_with_when(client: Client, loaded: None) -> None:
    only_kind = edit(client, MLA, {"end_kind_code": "term_end"})
    assert only_kind.status_code == 422 and "end_on" in problems(only_kind)
    only_date = edit(client, MLA, {"end_on": "2036-05-01"})
    assert only_date.status_code == 422 and "end_kind_code" in problems(only_date)
    backwards = edit(client, MLA, {"end_on": "2031-05-01", "end_kind_code": "term_end"})
    assert backwards.status_code == 422 and "end_on" in problems(backwards)
    both = edit(client, MLA, {"end_on": "2036-05-01", "end_kind_code": "term_end"})
    assert both.status_code == 200, both.content
    # Clearing the end date alone would leave an end kind with no end.
    cleared = send(client, "delete", url(MLA) + "/fields/end_on", {"reason": REASON})
    assert cleared.status_code == 422
    reopened = edit(client, MLA, {"end_on": None, "end_kind_code": None})
    assert reopened.status_code == 200, reopened.content
    row = term(MLA)
    assert row is not None and row["end_on"] is None and row["end_kind_code"] is None
    assert "end_on" not in row["refs"]


@override_settings(**ON)
def test_who_holds_the_term_cannot_change(client: Client, loaded: None) -> None:
    response = edit(client, MLA, {"person_id": person_id("Test Councillor Three")})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "part_of_id"


@override_settings(**ON)
def test_an_older_rule_break_does_not_block_other_fixes(client: Client, loaded: None) -> None:
    """A term loaded with an end date but no end kind can still have its age corrected; the
    rule is enforced once the edit touches those fields."""
    with connection.cursor() as cursor:
        ledger = Ledger(cursor, connection.connection)
        ledger.act_as("importer")
        cursor.execute("SELECT id FROM entity WHERE public_id = %s", (EARLIER_MLA,))
        entity_id = cursor.fetchone()[0]
        cursor.execute(
            "SELECT state_code, valid_from FROM claim WHERE entity_id = %s "
            "AND field_key = 'end_kind_code'",
            (entity_id,),
        )
        state, day = cursor.fetchone()
        source = ledger.source(factory_source(), state)
        ledger.correct(
            entity_id, state, "end_kind_code", None, day, source, {}, {"en": "Planted: no end kind"}
        )
        Projector(ledger).rebuild(entity_id)
    assert term(EARLIER_MLA)["end_kind_code"] is None  # type: ignore[index]
    ok = edit(client, EARLIER_MLA, {"age_at_start": 48})
    assert ok.status_code == 200, ok.content
    # Moving the end date neither fixes nor worsens the missing end kind: allowed.
    moved = edit(client, EARLIER_MLA, {"end_on": "2031-05-03"})
    assert moved.status_code == 200, moved.content
    # A new problem is still refused.
    backwards = edit(client, EARLIER_MLA, {"end_on": "2026-01-01"})
    assert backwards.status_code == 422 and "end_on" in problems(backwards)


def factory_source() -> Any:
    from pap.ingest.workbooks import SourceDef

    return SourceDef(
        "planted", "Planted test list", "Test office", "https://example.org/p", "other"
    )


# ---------------------------------------------------------------- one holder at a time


@override_settings(**ON)
def test_terms_of_one_seat_may_not_overlap(client: Client, loaded: None) -> None:
    reopened = edit(client, EARLIER_MLA, {"end_on": None, "end_kind_code": None})
    assert reopened.status_code == 422
    assert MLA in problems(reopened)["end_on"]
    later = edit(client, EARLIER_MLA, {"end_on": "2031-06-01"})
    assert later.status_code == 422 and MLA in problems(later)["end_on"]
    earlier_start = edit(client, MLA, {"start_on": "2031-05-01"})
    assert earlier_start.status_code == 422 and EARLIER_MLA in problems(earlier_start)["start_on"]
    # Handing over on the day the next term begins is fine.
    handover = edit(client, EARLIER_MLA, {"end_on": "2031-05-10"})
    assert handover.status_code == 200, handover.content


@override_settings(**ON)
def test_an_overlap_with_a_withdrawn_term_does_not_count(client: Client, loaded: None) -> None:
    gone = send(client, "delete", url(MLA), {"reason": REASON})
    assert gone.status_code == 200, gone.content
    reopened = edit(client, EARLIER_MLA, {"end_on": None, "end_kind_code": None})
    assert reopened.status_code == 200, reopened.content


@override_settings(**ON)
def test_committee_members_share_a_post(client: Client, loaded: None) -> None:
    first, second = member_terms()
    response = edit(client, first, {"start_on": "2026-01-02"})
    assert response.status_code == 200, response.content
    response = edit(client, second, {"start_on": "2026-01-03"})
    assert response.status_code == 200, response.content


# ---------------------------------------------------------------- finding terms


@override_settings(**ON)
def test_find_terms_by_holder_or_seat(client: Client, loaded: None) -> None:
    search = "/staff/v1/kinds/office_term/records"
    found = client.get(search, {"q": "councillor three"})
    assert found.status_code == 200, found.content
    records = found.json()["data"]["records"]
    ids = {r["id"] for r in records}
    assert {COUNCILLOR, CHAIRPERSON, COMMITTEE} <= ids and MLA not in ids
    assert all(r["title"].startswith("Test Councillor Three · ") for r in records)
    by_seat = client.get(search, {"q": "ac:77#mla"}).json()["data"]["records"]
    assert {r["id"] for r in by_seat} == {MLA, EARLIER_MLA}
    assert client.get(search, {"q": "%%"}).json()["data"]["records"] == []


@override_settings(**ON)
def test_the_term_form_lists_its_fields(client: Client, loaded: None) -> None:
    kinds = {k["kind"]: k for k in client.get("/staff/v1/kinds").json()["data"]["kinds"]}
    fields = {f["key"]: f for f in kinds["office_term"]["fields"]}
    assert {"party_id", "start_on", "end_on", "end_kind_code", "portfolio.en"} <= set(fields)
    assert fields["party_id"]["literals"] == ["independent"]
    assert fields["person_id"]["create_only"] is True
    assert kinds["office_term"]["can_create"] is True  # added through the edit API too
    body = client.get(url(MLA)).json()["data"]
    shown = {f["key"]: f["shown"] for f in body["fields"]}
    assert body["kind"] == "office_term"
    assert shown["start_on"]["value"] == "2031-05-10"


# ---------------------------------------------------------------- withdraw and restore


@override_settings(**ON)
def test_withdraw_and_restore_a_term(client: Client, loaded: None) -> None:
    before = term(MLA)
    assert before is not None and before["legislature_term_id"] is not None
    pid = person_id("Test Candidate One")
    gone = send(client, "delete", url(MLA), {"reason": REASON})
    assert gone.status_code == 200, gone.content
    assert term(MLA) is None
    assert "Test Candidate One" not in seat_holders(client, f"places/{AC77}/representatives")
    assert "Test Candidate One" not in seat_holders(client, "people")
    offices = pages.get(client, f"people/{pid}")["data"]["offices"]
    assert [o for o in offices if o["role"] == "mla"] == []
    editing = edit(client, MLA, {"portfolio.en": "Testing"})
    assert editing.status_code == 409
    back = send(client, "post", url(MLA) + "/restore", {"reason": REASON})
    assert back.status_code == 200, back.content
    after = term(MLA)
    assert after is not None
    assert {k: v for k, v in after.items() if k != "refs"} == {
        k: v for k, v in before.items() if k != "refs"
    }
    assert seat_holders(client, f"places/{AC77}/representatives")["Test Candidate One"] == (
        "2031-05-10"
    )
    assert verify_chain(connection.cursor()) == []


@override_settings(**ON)
def test_a_term_cannot_come_back_while_its_holder_is_withdrawn(
    client: Client, loaded: None
) -> None:
    holder = person_id("Test Councillor Three")
    blocked = send(client, "delete", url(holder), {"reason": REASON})
    assert blocked.status_code == 409 and blocked.json()["error"]["code"] == "still_used"
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT e.public_id FROM office_term t JOIN entity e ON e.id = t.id "
            "JOIN entity p ON p.id = t.person_id WHERE p.public_id = %s",
            (holder,),
        )
        held = [r[0] for r in cursor.fetchall()]
    for public_id in held:
        assert send(client, "delete", url(public_id), {"reason": REASON}).status_code == 200
    # The chairperson row's same-name person was kept apart for the merge queue.
    assert {COUNCILLOR, COMMITTEE} <= set(held) and CHAIRPERSON not in held
    gone = send(
        client, "delete", url(holder), {"reason": REASON, "accept_warnings": ["hides_public_page"]}
    )
    assert gone.status_code == 200, gone.content
    refused = send(client, "post", url(COUNCILLOR) + "/restore", {"reason": REASON})
    assert refused.status_code == 409
    assert refused.json()["error"]["details"]["withdrawn_parents"] == [holder]


# ---------------------------------------------------------------- the next upload


@override_settings(**ON)
def test_reloading_the_sheet_keeps_a_term_edit(
    client: Client, loaded: None, tmp_path: Path
) -> None:
    assert edit(client, MLA, {"start_on": "2031-05-12"}).status_code == 200
    assert send(client, "delete", url(EARLIER_MLA), {"reason": REASON}).status_code == 200
    pages.load(tmp_path, rows())
    row = term(MLA)
    assert row is not None and row["start_on"] == date(2031, 5, 12)
    assert term(EARLIER_MLA) is None  # still withdrawn
    assert verify_chain(connection.cursor()) == []


@override_settings(**ON)
def test_a_term_restored_over_a_newer_one_is_refused(client: Client, loaded: None) -> None:
    assert send(client, "delete", url(MLA), {"reason": REASON}).status_code == 200
    reopened = edit(client, EARLIER_MLA, {"end_on": None, "end_kind_code": None})
    assert reopened.status_code == 200, reopened.content
    refused = send(client, "post", url(MLA, "/restore"), {"reason": REASON})
    assert refused.status_code == 409, refused.content
    assert refused.json()["error"]["code"] == "would_clash"
    ended = edit(client, EARLIER_MLA, {"end_on": "2031-05-04", "end_kind_code": "term_ended"})
    assert ended.status_code == 200, ended.content
    assert send(client, "post", url(MLA, "/restore"), {"reason": REASON}).status_code == 200
