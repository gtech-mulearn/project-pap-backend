"""Works, their money events, the places they are in and field observations through the
staff edit API. A work's status and money totals are never fields (rules 5 and 6): adding,
correcting or withdrawing a money event moves them, and a withdrawn work, event or place link
leaves every page and total."""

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
from pap.ingest.projector import WORK_COLUMNS, Projector
from pap.staff import registry as r
from pap.staff.tests.test_edits import ON, REASON, person_id, send, url

pytestmark = [pytest.mark.db, pytest.mark.django_db]

SCHEME = "pap-scheme:kl/test_sdf"
ROAD = ids.work("kl", "test_sdf", "tst-1-2025")
ORDER = {
    "url": "https://example.org/lsgd/orders/tst-2-2031",
    "title": "Sanction order TST-2",
    "publisher": "Test Local Self Government Department",
    "record_type": "government_order",
}
COLUMNS = "entity_id, public_id, " + ", ".join(WORK_COLUMNS) + ", fact_refs"


@pytest.fixture(autouse=True)
def _fresh_throttle() -> None:
    cache.clear()


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pages.load(tmp_path)
    pages.read_after_load(monkeypatch)


def edit(client: Client, public_id: str, values: dict[str, Any], **extra: Any) -> Any:
    return send(client, "patch", url(public_id), {"values": values, "reason": REASON, **extra})


def add(client: Client, kind: str, values: dict[str, Any], **extra: Any) -> Any:
    body = {"values": values, "reason": REASON, "source": ORDER, **extra}
    return send(client, "post", f"/staff/v1/kinds/{kind}/records", body)


def withdraw(client: Client, public_id: str, **extra: Any) -> Any:
    return send(client, "delete", url(public_id), {"reason": REASON, **extra})


def restore(client: Client, public_id: str) -> Any:
    return send(client, "post", url(public_id) + "/restore", {"reason": REASON})


def problems(response: Any) -> dict[str, str]:
    fields: dict[str, str] = response.json()["error"]["details"]["fields"]
    return fields


def rows() -> list[tuple[Any, ...]]:
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT {COLUMNS} FROM work_current ORDER BY public_id")  # noqa: S608
        return list(cursor.fetchall())


def work_row(public_id: str) -> dict[str, Any] | None:
    found = [x for x in rows() if x[1] == public_id]
    if not found:
        return None
    out = dict(zip([c.strip() for c in COLUMNS.split(",")], found[0], strict=True))
    for key in ("title", "implementing_office_name", "location_description", "fact_refs"):
        if isinstance(out[key], str):
            out[key] = json.loads(out[key])
    return out


def page(client: Client, public_id: str, status: int = 200) -> Any:
    return pages.get(client, f"works/{quote(public_id, safe='')}", status=status)


def listed(client: Client, **params: Any) -> list[str]:
    return [x["id"] for x in pages.get(client, "works", **params)["data"]]


def events(work: str) -> list[str]:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT e.public_id FROM money_event x JOIN entity e ON e.id = x.id "
            "JOIN entity w ON w.id = x.work_id WHERE w.public_id = %s ORDER BY 1",
            (work,),
        )
        return [x[0] for x in cursor.fetchall()]


def sanction() -> str:
    [found] = [e for e in events(ROAD) if "#administrative_sanction@" in e]
    return found


def observation() -> str:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT e.public_id FROM field_observation x JOIN entity e ON e.id = x.id "
            "WHERE x.work_id IS NOT NULL"
        )
        return str(cursor.fetchone()[0])


def ward3() -> str:  # the loader links the road to ward 3
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT public_id FROM place_current WHERE place_type_code = 'ward' "
            "AND ward_number = 3 ORDER BY public_id LIMIT 1"
        )
        return str(cursor.fetchone()[0])


# ---------------------------------------------------------------- the registry and the row


def test_no_status_or_total_is_a_field() -> None:
    for code in ("work", "money_event", "work_place", "field_observation"):
        keys = {f.key for f in r.KINDS[code].fields}
        assert not any(
            word in k for k in keys for word in ("status", "sanctioned", "released", "spent_pct")
        ), code


def test_rebuilding_works_gives_what_the_loader_wrote(tmp_path: Path) -> None:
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
        assert before[:-1] == after[:-1], before[1]
        old = before[-1] if isinstance(before[-1], dict) else json.loads(before[-1])
        new = after[-1] if isinstance(after[-1], dict) else json.loads(after[-1])
        assert {k: new.get(k) for k in old} == old


# ---------------------------------------------------------------- works


@override_settings(**ON)
def test_correct_a_work(client: Client, loaded: None) -> None:
    response = edit(
        client,
        ROAD,
        {
            "title.en": "Test road to the fish market",
            "implementing_office_name.en": "Test PWD Roads Division",
            "sanction_financial_year_start": "2024-25",
            "due_on": "2026-03-31",
        },
    )
    assert response.status_code == 200, response.content
    found = work_row(ROAD)
    assert found is not None
    assert found["title"] == {"en": "Test road to the fish market"}
    assert found["sanction_financial_year_start"] == 2024
    data = page(client, ROAD)["data"]
    assert data["title"]["value"] == {"en": "Test road to the fish market"}
    assert data["financial_year_start"] == 2024
    assert data["carried_out_by"] == {"en": "Test PWD Roads Division"}
    # Due more than 12 months before the read date with no money event since: stalled, as
    # worked out from the evidence (never typed).
    assert data["status"] == "stalled"
    assert verify_chain(connection.cursor()) == []


@override_settings(**ON)
def test_status_totals_and_id_keys_cannot_be_typed(client: Client, loaded: None) -> None:
    for field in ("status", "sanctioned_paise", "released_paise", "spent_paise"):
        response = edit(client, ROAD, {field: 1})
        assert response.status_code == 400, field
        assert response.json()["error"]["code"] == "unknown_field"
    for field, value in (("scheme_id", SCHEME), ("assembly_seat_id", pages.AC77)):
        response = edit(client, ROAD, {field: value})
        assert response.status_code == 422, field


@override_settings(**ON)
def test_planted_errors_in_a_work_are_refused(client: Client, loaded: None) -> None:
    for values in (
        {"title.ml": "Test road"},  # Latin text in a Malayalam field
        {"title.en": "Road; call 9876543210"},
        {"sanction_financial_year_start": "next year"},
        {"due_on": "31-03-2026"},
        {"is_multi_seat": "maybe"},
    ):
        response = edit(client, ROAD, values)
        assert response.status_code == 400, (values, response.content)
    backwards = edit(client, ROAD, {"planned_start_on": "2026-01-01", "due_on": "2025-01-01"})
    assert backwards.status_code == 422 and "due_on" in problems(backwards)


@override_settings(**ON)
def test_a_multi_seat_work_leaves_the_seat_totals(client: Client, loaded: None) -> None:
    def totals() -> Any:
        return pages.get(client, f"places/{pages.AC77}")["data"]

    before = json.dumps(totals())
    assert edit(client, ROAD, {"is_multi_seat": True}).status_code == 200
    after = json.dumps(totals())
    assert before != after  # the work left the seat's counts and money
    assert edit(client, ROAD, {"is_multi_seat": False}).status_code == 200
    assert json.dumps(totals()) == before


@override_settings(**ON)
def test_a_new_order_number_is_one_work_only(client: Client, loaded: None) -> None:
    other = add(
        client,
        "work",
        {
            "title.en": "Test footbridge",
            "scheme_id": SCHEME,
            "assembly_seat_id": pages.AC77,
            "is_multi_seat": False,
            "project_reference": "TST-2/2031",
        },
    )
    assert other.status_code == 201, other.content
    bridge = other.json()["data"]["id"]
    assert bridge == ids.work("kl", "test_sdf", "tst-2-2031")
    clash = edit(client, ROAD, {"project_reference": "TST-2/2031"})
    assert clash.status_code == 422 and bridge in problems(clash)["project_reference"]
    moved = edit(client, ROAD, {"project_reference": "TST-1A/2025"})
    assert moved.status_code == 200, moved.content
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT external_key FROM external_id e JOIN entity x ON x.id = e.entity_id "
            "WHERE x.public_id = %s AND system_code = 'work_order_reference' ORDER BY 1",
            (ROAD,),
        )
        assert [k for (k,) in cursor.fetchall()] == ["TST-1/2025", "TST-1A/2025"]
    again = add(
        client,
        "work",
        {
            "title.en": "Another road",
            "scheme_id": SCHEME,
            "assembly_seat_id": pages.AC77,
            "is_multi_seat": False,
            "project_reference": "TST-1A/2025",
        },
    )
    assert again.status_code == 409 and again.json()["error"]["details"]["id"] == ROAD


@override_settings(**ON)
def test_add_a_work_with_its_money(client: Client, loaded: None) -> None:
    values = {
        "title.en": "Test drain",
        "scheme_id": SCHEME,
        "assembly_seat_id": pages.AC77,
        "is_multi_seat": False,
    }
    lok_sabha = add(client, "work", {**values, "assembly_seat_id": pages.PC12})
    assert lok_sabha.status_code == 400  # a work belongs to an Assembly seat
    created = add(client, "work", values)
    assert created.status_code == 201, created.content
    drain = created.json()["data"]["id"]
    assert drain.startswith(ids.work("kl", "test_sdf", "staff-"))
    assert drain in listed(client, place=pages.AC77)
    assert page(client, drain)["data"]["status"] == "no_record"

    twin = add(client, "work", {**values, "title.en": "test  DRAIN"})
    assert twin.status_code == 409 and twin.json()["error"]["code"] == "possible_duplicate"
    forced = add(client, "work", {**values, "title.en": "Test drain"}, force_new=True)
    assert forced.status_code == 201

    step = add(
        client,
        "money_event",
        {
            "work_id": drain,
            "event_type_code": "administrative sanction",
            "event_on": "2031-02-01",
            "order_reference": "TST-3/2031",
            "amount_paise": 150_000_00,
            "amount_basis_code": "transaction",
        },
    )
    assert step.status_code == 201, step.content
    assert step.json()["data"]["valid_from"] == "2031-02-01"
    data = page(client, drain)["data"]
    assert data["status"] == "in_progress" and data["sanctioned_paise"] == 150_000_00
    with connection.cursor() as cursor:  # scoped to the seat, like the loader's claims
        cursor.execute(
            "SELECT DISTINCT p.public_id FROM claim c JOIN entity e ON e.id = c.entity_id "
            "JOIN place_current p ON p.entity_id = c.scope_place_id WHERE e.public_id = %s",
            (step.json()["data"]["id"],),
        )
        assert [x[0] for x in cursor.fetchall()] == [pages.AC77]
    assert verify_chain(connection.cursor()) == []


# ---------------------------------------------------------------- money events


@override_settings(**ON)
def test_correct_an_amount_and_the_totals_follow(client: Client, loaded: None) -> None:
    before = page(client, ROAD)["data"]["sanctioned_paise"]
    response = edit(client, sanction(), {"amount_paise": before + 100})
    assert response.status_code == 200, response.content
    assert page(client, ROAD)["data"]["sanctioned_paise"] == before + 100
    for value in ("35 lakh", -5, 12.5):
        refused = edit(client, sanction(), {"amount_paise": value})
        assert refused.status_code == 400, value
    for field, value in (
        ("event_type_code", "work order"),
        ("event_on", "2025-06-02"),
        ("order_reference", "TST-9"),
    ):
        fixed = edit(client, sanction(), {field: value})
        assert fixed.status_code == 422, field  # the event's identity: withdraw, add again
    assert edit(client, sanction(), {"amount_basis_code": "lump sum"}).status_code == 400


@override_settings(**ON)
def test_a_completion_certificate_and_its_withdrawal(client: Client, loaded: None) -> None:
    status = page(client, ROAD)["data"]["status"]
    values = {
        "work_id": ROAD,
        "event_type_code": "completion certificate",
        "event_on": "2031-05-01",
    }
    added = add(client, "money_event", values)
    assert added.status_code == 201, added.content
    step = added.json()["data"]["id"]
    assert page(client, ROAD)["data"]["status"] == "completed"
    assert withdraw(client, step).status_code == 200
    assert page(client, ROAD)["data"]["status"] == status
    again = add(client, "money_event", {**values, "order_reference": "TST-CC/2031"})
    assert again.status_code == 201
    assert page(client, ROAD)["data"]["status"] == "completed"


@override_settings(**ON)
def test_an_event_re_added_after_a_withdrawal(client: Client, loaded: None) -> None:
    values = {
        "work_id": ROAD,
        "event_type_code": "fund release",
        "event_on": "2031-03-01",
        "order_reference": "REL-7",
        "amount_paise": 100,
    }
    first = add(client, "money_event", values).json()["data"]["id"]
    assert add(client, "money_event", values).status_code == 409
    assert withdraw(client, first).status_code == 200
    second = add(client, "money_event", {**values, "amount_paise": 200})
    assert second.status_code == 201 and second.json()["data"]["id"] == first + "~2"
    twin = restore(client, first)
    assert twin.status_code == 409 and twin.json()["error"]["code"] == "twin_live"


# ---------------------------------------------------------------- places and withdrawal


@override_settings(**ON)
def test_add_and_withdraw_a_place_of_a_work(client: Client, loaded: None) -> None:
    ward = ward3()
    link = ids.work_place(ROAD, ward)
    again = add(client, "work_place", {"work_id": ROAD, "place_id": ward})
    assert again.status_code == 409 and again.json()["error"]["code"] == "exists"
    assert ROAD in listed(client, place=ward)
    # The loader's link cites no source of its own: the withdrawal names one.
    unsourced = withdraw(client, link)
    assert unsourced.status_code == 400
    gone = withdraw(client, link, source=ORDER)
    assert gone.status_code == 200, gone.content
    assert ROAD not in listed(client, place=ward)
    assert ward not in [p["id"] for p in page(client, ROAD)["data"]["places"]]
    assert add(client, "work_place", {"work_id": ROAD, "place_id": ward}).status_code == 409
    assert restore(client, link).status_code == 200
    assert ROAD in listed(client, place=ward)
    party = add(client, "work_place", {"work_id": ROAD, "place_id": "pap-party:in/tpa"})
    assert party.status_code == 400


@override_settings(**ON)
def test_a_work_named_by_promise_evidence_stays(client: Client, loaded: None) -> None:
    held = withdraw(client, ROAD, cascade=True)
    assert held.status_code == 409 and held.json()["error"]["code"] == "still_used"


@override_settings(**ON)
def test_withdraw_a_work_with_its_events_places_and_checks(client: Client, loaded: None) -> None:
    created = add(
        client,
        "work",
        {
            "title.en": "Test well",
            "scheme_id": SCHEME,
            "assembly_seat_id": pages.AC77,
            "is_multi_seat": False,
        },
    )
    well = created.json()["data"]["id"]
    add(
        client,
        "money_event",
        {"work_id": well, "event_type_code": "work order", "event_on": "2031-04-01"},
    )
    summary = pages.get(client, f"places/{pages.AC77}")["data"]
    alone = withdraw(client, well)
    assert alone.status_code == 409 and alone.json()["error"]["code"] == "has_children"
    children = alone.json()["error"]["details"]["children"]
    assert ids.work_place(well, pages.AC77) in children and len(events(well)) == 1
    assert events(well)[0] in children
    gone = withdraw(client, well, cascade=True)
    assert gone.status_code == 200, gone.content
    assert work_row(well) is None
    assert well not in listed(client, place=pages.AC77)
    page(client, well, status=404)
    assert pages.get(client, f"places/{pages.AC77}")["data"] != summary
    assert restore(client, events(well)[0]).status_code == 409  # its work first
    assert restore(client, well).status_code == 200
    assert work_row(well) is not None
    assert well not in listed(client, place=pages.AC77)  # its seat link is still withdrawn
    assert restore(client, ids.work_place(well, pages.AC77)).status_code == 200
    assert well in listed(client, place=pages.AC77)
    assert verify_chain(connection.cursor()) == []


# ---------------------------------------------------------------- field observations


@override_settings(**ON)
def test_correct_and_withdraw_a_site_check(client: Client, loaded: None) -> None:
    seen = observation()
    response = edit(client, seen, {"work_done_pct": 55, "stage_seen_code": "work stopped"})
    assert response.status_code == 200, response.content
    [check] = page(client, ROAD)["data"]["site_checks"]
    assert check["work_done_pct"]["value"] == 55
    too_much = edit(client, seen, {"work_done_pct": 140})
    assert too_much.status_code == 422 and "work_done_pct" in problems(too_much)
    moved = edit(client, seen, {"observed_on": "2026-02-02"})  # the day is in its ID
    assert moved.status_code == 422 and moved.json()["error"]["code"] == "part_of_id"
    refused = send(
        client,
        "post",
        "/staff/v1/kinds/field_observation/records",
        {"values": {"observation.en": "Seen"}, "reason": REASON, "source": ORDER},
    )
    # An observation names its visit, subject and day (test_new_promises.py adds one).
    assert refused.status_code == 400 and "visit_kind_code" in refused.json()["error"]["message"]
    assert withdraw(client, seen).status_code == 200
    assert page(client, ROAD)["data"]["site_checks"] == []
    assert restore(client, seen).status_code == 200


@override_settings(**ON)
def test_find_each_kind(client: Client, loaded: None) -> None:
    def found(kind: str, q: str) -> list[str]:
        response = client.get(f"/staff/v1/kinds/{kind}/records", {"q": q})
        assert response.status_code == 200, response.content
        return [x["id"] for x in response.json()["data"]["records"]]

    assert found("work", "market") == [ROAD]
    assert found("money_event", "administrative") == [sanction()]
    assert ids.work_place(ROAD, pages.AC77) in found("work_place", "testac")
    assert found("field_observation", "road base") == [observation()]
    assert withdraw(client, observation()).status_code == 200
    assert found("field_observation", "road base") == [observation()]


# ---------------------------------------------------------------- works without a place (#106)


def place_links(work: str) -> list[str]:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT e.public_id FROM work_place x JOIN entity e ON e.id = x.id "
            "JOIN entity w ON w.id = x.work_id WHERE w.public_id = %s ORDER BY 1",
            (work,),
        )
        return [x[0] for x in cursor.fetchall()]


def waiting(client: Client) -> list[str]:
    found = client.get("/staff/v1/kinds/work/records", {"place": "none"})
    assert found.status_code == 200, found.content
    return [x["id"] for x in found.json()["data"]["rows"]]


@override_settings(**ON)
def test_a_work_can_say_its_place_is_not_stated(client: Client, loaded: None) -> None:
    assert listed(client, place="none") == waiting(client) == []
    assert page(client, ROAD)["data"]["place_not_stated"] is None

    refused = edit(client, ROAD, {"place_not_stated": True})  # it has places
    assert refused.status_code == 422 and "place_not_stated" in problems(refused)

    links = place_links(ROAD)
    assert links
    for link in links:
        gone = withdraw(client, link, source=ORDER)
        assert gone.status_code == 200, gone.content
    assert listed(client, place="none") == waiting(client) == [ROAD]

    said = edit(client, ROAD, {"place_not_stated": True})
    assert said.status_code == 200, said.content
    data = page(client, ROAD)["data"]
    assert data["places"] == []
    assert data["place_not_stated"]["value"] is True and data["place_not_stated"]["claim_id"]
    assert listed(client, place="none") == waiting(client) == []

    # A place found later wins, with nothing else to change.
    assert restore(client, links[0]).status_code == 200
    data = page(client, ROAD)["data"]
    assert data["places"] and data["place_not_stated"] is None
    other = edit(client, ROAD, {"title.en": "Test road, renamed"})  # still editable
    assert other.status_code == 200, other.content

    # Taking the statement back puts a work without a place on the list again.
    assert withdraw(client, links[0], source=ORDER).status_code == 200
    assert listed(client, place="none") == []
    assert edit(client, ROAD, {"place_not_stated": False}).status_code == 200
    assert listed(client, place="none") == waiting(client) == [ROAD]
    assert page(client, ROAD)["data"]["place_not_stated"] is None
    assert verify_chain(connection.cursor()) == []


@override_settings(**ON)
def test_a_work_says_who_recommended_it_when_and_its_category(client: Client, loaded: None) -> None:
    before = page(client, ROAD)["data"]
    assert before["proposed_by"] is before["category"] is before["recommended_on"] is None

    person = person_id("Test Candidate One")
    values = {
        "proposed_by_person_id": person,
        "recommended_on": "2031-05-20",
        "category_code": "normal_others",
    }
    assert edit(client, ROAD, values, source=ORDER).status_code == 200
    data = page(client, ROAD)["data"]
    assert data["proposed_by"]["id"] == person
    assert data["category"] == "normal_others"
    assert data["recommended_on"]["value"] == "2031-05-20"
    assert data["recommended_on"]["claim_id"] and data["recommended_on"]["source"]
    assert listed(client, category="normal_others") == [ROAD]
    assert listed(client, category="trust_and_society") == []

    assert edit(client, ROAD, {"category_code": "road"}).status_code in (400, 422)
    assert edit(client, ROAD, {"recommended_on": None}).status_code == 200
    assert page(client, ROAD)["data"]["recommended_on"] is None


@override_settings(**ON)
def test_the_staff_place_filter_takes_only_none(client: Client, loaded: None) -> None:
    refused = client.get("/staff/v1/kinds/work/records", {"place": pages.AC77})
    assert refused.status_code == 400


@override_settings(**ON)
def test_a_new_work_says_whether_it_spans_seats(client: Client, loaded: None) -> None:
    values = {"title.en": "Test wall", "scheme_id": SCHEME, "assembly_seat_id": pages.AC77}
    refused = add(client, "work", values)
    assert refused.status_code == 400
    assert refused.json()["error"]["details"]["missing"] == ["is_multi_seat"]
    both = add(client, "work", {**values, "is_multi_seat": False, "place_not_stated": True})
    assert both.status_code == 422 and "place_not_stated" in problems(both)
    assert add(client, "work", {**values, "is_multi_seat": False}).status_code == 201
    cleared = edit(client, ROAD, {"is_multi_seat": None})
    assert cleared.status_code == 400  # known now, so it cannot become unknown


@override_settings(**ON)
def test_the_office_and_the_fund_have_a_malayalam_name(client: Client, loaded: None) -> None:
    """Issue #98: each language is a claim with its own source."""
    ml = "ടെസ്റ്റ് റോഡ് വിഭാഗം"
    saved = edit(client, ROAD, {"implementing_office_name.ml": ml, "title.ml": "ടെസ്റ്റ് റോഡ്"})
    assert saved.status_code == 200, saved.content
    fund = edit(client, SCHEME, {"name.ml": "ടെസ്റ്റ് ഫണ്ട്"})
    assert fund.status_code == 200, fund.content
    data = page(client, ROAD)["data"]
    assert data["carried_out_by"]["ml"] == data["carried_out_by_in_source"]["ml"] == ml
    assert data["title"]["value"]["ml"] == "ടെസ്റ്റ് റോഡ്"
    assert data["fund"]["name"]["ml"] == "ടെസ്റ്റ് ഫണ്ട്"
    assert edit(client, ROAD, {"implementing_office_name.ml": "Roads"}).status_code == 400
