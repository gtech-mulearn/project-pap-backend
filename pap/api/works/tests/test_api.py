"""Work endpoints and the place-page helpers, against synthetic works."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from django.test import Client

from pap.api.places.helpers import descendant_ids, get_place
from pap.api.works import helpers
from pap.api.works.helpers import (
    list_totals,
    load_events,
    money_totals,
    scope_work_summary,
    work_rows,
    works_by_status,
    works_in,
)
from pap.api.works.tests.seed import Seed
from pap.db.models import WorkCurrent

pytestmark = [pytest.mark.db, pytest.mark.django_db]


@pytest.fixture
def seed() -> Seed:
    return Seed()


def get(client: Client, path: str, **params: Any) -> Any:
    response = client.get(f"/api/v1/{path}", params)
    assert response.status_code == 200, response.content
    return response.json()


def work_status_of(client: Client, work_id: str) -> str:
    status: str = get(client, f"works/{work_id}")["data"]["status"]
    return status


def test_empty_state(client: Client, seed: Seed) -> None:
    body = get(client, "works")
    assert body["data"] == []
    assert body["meta"]["total"] == 0
    assert body["meta"]["totals"] == {"sanctioned_paise": None, "works_left_out": 0}


def test_a_work_without_events_says_no_official_record_yet(client: Client, seed: Seed) -> None:
    work = seed.work("w1")
    data = get(client, f"works/{work.public_id}")["data"]
    assert data["status"] == "no_record"
    assert data["paper_trail"] == []
    assert data["title"]["value"] == {"en": "Work w1"}
    assert data["title"]["verified"] is False  # the "?"
    assert data["title"]["source"]
    assert (data["sanctioned_paise"], data["released_paise"], data["spent_paise"]) == (
        None,
        None,
        None,
    )


def test_each_status_comes_from_the_events(client: Client, seed: Seed) -> None:
    cases: dict[str, list[tuple[str, int | None]]] = {
        "in_progress": [("administrative_sanction", 100)],
        "completed": [("administrative_sanction", 100), ("completion_certificate", None)],
        "modified": [("administrative_sanction", 100), ("revised_order", 80)],
        "dropped": [("administrative_sanction", 100), ("cancellation", None)],
        "stalled": [("administrative_sanction", 100), ("stop_order", None)],
    }
    for expected, events in cases.items():
        work = seed.work(expected)
        for n, (kind, amount) in enumerate(events):
            seed.event(work, f"e{n}", kind, seed.ago(100 - n), amount)
        assert work_status_of(client, work.public_id) == expected
    overdue = seed.work("overdue", due_on=seed.ago(500))
    seed.event(overdue, "e0", "release", seed.ago(400), 10)
    assert work_status_of(client, overdue.public_id) == "stalled"
    assert work_status_of(client, seed.work("nothing").public_id) == "no_record"


def test_money_and_paper_trail(client: Client, seed: Seed) -> None:
    work = seed.work("money")
    seed.event(work, "a", "administrative_sanction", date(2025, 4, 1), 1_000_000)
    seed.event(work, "b", "release", date(2025, 6, 1), 400_000)
    seed.event(work, "c", "release", date(2025, 8, 1), 200_000)
    seed.event(work, "d", "running_bill", date(2025, 9, 1), 300_000)
    data = get(client, f"works/{work.public_id}")["data"]
    assert data["sanctioned_paise"] == 1_000_000
    assert data["released_paise"] == 600_000
    assert data["spent_paise"] == 300_000
    assert data["spent_pct_of_released"] == 50
    trail = data["paper_trail"]
    assert [t["on"] for t in trail] == ["2025-04-01", "2025-06-01", "2025-08-01", "2025-09-01"]
    assert trail[0]["type"] == "administrative_sanction"
    assert trail[0]["order_reference"] == "GO a"
    assert trail[0]["amount_paise"]["value"] == 1_000_000
    assert trail[0]["amount_paise"]["claim_id"]
    assert trail[0]["source"] == seed.source.hash12
    assert trail[0]["source_url"] == "https://example.test/order.pdf"  # the real link
    assert [p["type"] for p in data["places"]] == ["ward"]


def test_list_totals_cover_every_match_not_just_the_page(client: Client, seed: Seed) -> None:
    for n in range(3):
        work = seed.work(f"t{n}")
        seed.event(work, "a", "administrative_sanction", date(2025, 4, 1), 100 * (n + 1))
    body = get(client, "works", limit=2)
    assert len(body["data"]) == 2
    assert body["meta"]["total"] == 3
    assert body["meta"]["totals"] == {"sanctioned_paise": 600, "works_left_out": 0}
    assert body["meta"]["limit"] == 2
    assert "next" in body["links"]
    titles = [w["title"]["value"]["en"] for w in get(client, "works")["data"]]
    assert titles == sorted(titles)


def test_filters(client: Client, seed: Seed) -> None:
    scheme = seed.scheme("mplads", "MPLADS", "mp_fund")
    a = seed.work("a", scheme=scheme, category="road", year=2025)
    b = seed.work("b", category="school", year=2024, places=("ward2",))
    seed.event(a, "e", "administrative_sanction", date(2025, 4, 1), 5)

    def ids(**params: Any) -> list[str]:
        return [w["id"] for w in get(client, "works", **params)["data"]]

    assert ids(status="in_progress") == [a.public_id]
    assert ids(status="no_record") == [b.public_id]
    assert ids(fund=scheme.public_id) == [a.public_id]
    assert ids(fund="mp_fund") == [a.public_id]
    assert ids(fy="2024-25") == [b.public_id]
    assert ids(fy="2025") == [a.public_id]
    assert ids(category="school") == [b.public_id]
    assert ids(fund="nothing") == []
    assert get(client, "works", status="in_progress")["meta"]["total"] == 1


def test_place_scope_follows_the_browse_path(client: Client, seed: Seed) -> None:
    w1 = seed.work("w1", places=("ward1",))
    w2 = seed.work("w2", places=("ward2",))
    body_level = seed.work("w3", places=("body",))
    p = seed.places

    def ids(place: str) -> set[str]:
        return {w["id"] for w in get(client, "works", place=p[place].public_id)["data"]}

    assert ids("ward1") == {w1.public_id}
    assert ids("body") == {w1.public_id, w2.public_id, body_level.public_id}
    assert ids("ac") == ids("body")  # the body overlaps this Assembly seat
    assert ids("pc") == ids("body")
    assert ids("other_ac") == set()
    local = get(client, "works", local_body=p["body"].public_id)["data"]
    assert len(local) == 3


def test_multi_seat_works_are_listed_but_left_out_of_place_totals(
    client: Client, seed: Seed
) -> None:
    local = seed.work("local")
    statewide = seed.work("statewide", places=("ward1", "ward2"), multi_seat=True)
    unknown = seed.work("unknown", multi_seat=None)
    for work, amount in ((local, 100), (statewide, 5_000), (unknown, 10)):
        seed.event(work, "a", "administrative_sanction", date(2025, 4, 1), amount)
    seed.event(local, "c", "completion_certificate", date(2025, 5, 1))
    ids = {w["id"] for w in get(client, "works")["data"]}
    assert statewide.public_id in ids
    scope = {seed.places["ac"].id, seed.places["ward1"].id, seed.places["ward2"].id}
    summary = scope_work_summary(scope)
    assert summary["work_count"] == 2  # a flag that is not set counts as single-seat
    assert summary["completed_work_count"] == 1
    assert summary["sanctioned_paise"] == 110
    assert summary["released_paise"] is None
    assert works_by_status(scope) == {"completed": 1, "in_progress": 2}


def test_place_summary_counts_works(client: Client, seed: Seed) -> None:
    work = seed.work("w1")
    seed.event(work, "a", "administrative_sanction", date(2025, 4, 1), 700)
    seed.work("statewide", multi_seat=True)
    summary = get(client, f"places/{seed.places['body'].public_id}")["data"]["summary"]
    assert summary["work_count"] == 1
    assert summary["money"]["sanctioned_paise"] == 700
    empty = get(client, f"places/{seed.places['other_ac'].public_id}")["data"]["summary"]
    assert empty["work_count"] == 0
    assert empty["money"] == {
        "sanctioned_paise": None,
        "released_paise": None,
        "spent_paise": None,
        "works_left_out": 0,
    }


def test_a_source_that_is_not_publishable_never_appears(client: Client, seed: Seed) -> None:
    work = seed.work("hidden")
    seed.event(
        work, "secret", "completion_certificate", seed.ago(5), 999, source=seed.hidden_source
    )
    seed.event(work, "open", "administrative_sanction", seed.ago(50), 100)
    data = get(client, f"works/{work.public_id}")["data"]
    assert data["status"] == "in_progress"
    assert [t["type"] for t in data["paper_trail"]] == ["administrative_sanction"]
    only_hidden = seed.work("only-hidden")
    seed.event(only_hidden, "x", "release", seed.ago(5), 50, source=seed.hidden_source)
    data = get(client, f"works/{only_hidden.public_id}")["data"]
    assert data["status"] == "no_record"
    assert data["released_paise"] is None


def test_errors(client: Client, seed: Seed) -> None:
    seed.work("w1")
    for params in (
        {"status": "done"},
        {"fy": "abcd"},
        {"limit": "0"},
        {"limit": "101"},
        {"offset": "-1"},
        {"limit": "x"},
        {"lang": "fr"},
    ):
        response = client.get("/api/v1/works", params)
        assert response.status_code == 400, params
        assert response.json()["error"]["code"] == "bad_request"
    assert client.get("/api/v1/works", {"place": "ocd-division/nope"}).status_code == 404
    assert client.get("/api/v1/works/pap-work:nope").status_code == 404
    assert client.get("/api/v1/works", {"on": "2026-01-01"}).status_code == 501
    assert client.post("/api/v1/works").status_code == 405


def test_detail_answers_with_an_etag_and_304(client: Client, seed: Seed) -> None:
    work = seed.work("w1")
    first = client.get(f"/api/v1/works/{work.public_id}")
    etag = first["ETag"]
    again = client.get(f"/api/v1/works/{work.public_id}", HTTP_IF_NONE_MATCH=etag)
    assert again.status_code == 304


def test_the_list_total_leaves_out_multi_seat_works(client: Client, seed: Seed) -> None:
    local = seed.work("local")
    statewide = seed.work("statewide", places=("ward1", "ward2"), multi_seat=True)
    seed.work("statewide-no-money", places=("ward1",), multi_seat=True)
    for work, amount in ((local, 100), (statewide, 5_000)):
        seed.event(work, "a", "administrative_sanction", date(2025, 4, 1), amount)
    for params in ({}, {"place": seed.places["ac"].public_id}):
        meta = get(client, "works", **params)["meta"]
        assert meta["total"] == 3  # still listed
        assert meta["totals"] == {"sanctioned_paise": 100, "works_left_out": 1}


def seat_money(client: Client, seed: Seed, seat: str) -> tuple[Any, Any]:
    """The seat's money, which the works list and the place page must state alike."""
    place = seed.places[seat].public_id
    totals = get(client, "works", place=place)["meta"]["totals"]
    money = get(client, f"places/{place}")["data"]["summary"]["money"]
    assert money["sanctioned_paise"] == totals["sanctioned_paise"]
    assert money["works_left_out"] == totals["works_left_out"]
    return totals["sanctioned_paise"], totals["works_left_out"]


def test_a_split_bodys_money_is_shared_between_its_seats(client: Client, seed: Seed) -> None:
    seed.claims(seed.body_overlap, {"electors_in_part": 300})
    seed.overlap("body", "other_ac", electors=100)
    for slug, place in (("body-work", "body"), ("ward-work", "ward1")):
        work = seed.work(slug, places=(place,))
        seed.event(work, "a", "administrative_sanction", date(2025, 4, 1), 1_000)
    assert seat_money(client, seed, "ac") == (1_500, 0)
    assert seat_money(client, seed, "other_ac") == (500, 0)
    # Whole again for the body itself and for the Lok Sabha seat that holds both parts.
    assert seat_money(client, seed, "body") == (2_000, 0)
    assert seat_money(client, seed, "pc") == (2_000, 0)


def test_a_ward_with_its_own_seat_is_not_shared(client: Client, seed: Seed) -> None:
    seed.overlap("body", "other_ac")  # the body is split, the electors are not on record
    seed.overlap("ward1", "ac")
    work = seed.work("ward-work", places=("ward1",))
    seed.event(work, "a", "administrative_sanction", date(2025, 4, 1), 1_000)
    assert seat_money(client, seed, "ac") == (1_000, 0)
    assert seat_money(client, seed, "other_ac") == (None, 0)


def test_an_unknown_share_is_left_out_and_said_so(client: Client, seed: Seed) -> None:
    seed.claims(seed.body_overlap, {"electors_in_part": 300})
    seed.overlap("body", "other_ac")  # electors of this part not on record
    work = seed.work("body-work", places=("body",))
    seed.event(work, "a", "administrative_sanction", date(2025, 4, 1), 1_000)
    assert seat_money(client, seed, "ac") == (None, 1)
    assert seat_money(client, seed, "other_ac") == (None, 1)
    assert seat_money(client, seed, "pc") == (1_000, 0)


def test_a_page_of_one_reads_the_events_of_one_work(
    client: Client, seed: Seed, monkeypatch: pytest.MonkeyPatch
) -> None:
    for n in range(4):
        seed.event(seed.work(f"w{n}"), "a", "administrative_sanction", seed.ago(9), 100)
    read: list[int] = []

    def counted(ids: Any) -> Any:
        ids = list(ids)
        read.append(len(ids))
        return load_events(ids)

    monkeypatch.setattr(helpers, "load_events", counted)
    body = get(client, "works", limit=1)
    assert read == [1]
    assert body["meta"]["total"] == 4 and body["meta"]["totals"]["sanctioned_paise"] == 400


def test_the_quick_totals_equal_the_rule(seed: Seed) -> None:
    """list_totals() must say what money_totals() says of the same works, in every scope."""
    old, new = seed.ago(200), seed.ago(20)
    plain = seed.work("plain")
    seed.event(plain, "a", "administrative_sanction", old, 1000)
    seed.event(plain, "b", "revised_order", new, 700)
    seed.event(plain, "c", "revised_order", None, 5)  # undated: never the latest
    tie = seed.work("tie", places=("ward2",))
    seed.event(tie, "b", "technical_sanction", new, 30)
    seed.event(tie, "a", "administrative_sanction", new, 40)
    unknown = seed.work("latest-has-no-amount")  # its 900 still stands
    seed.event(unknown, "a", "administrative_sanction", old, 900)
    seed.event(unknown, "b", "revised_order", new)
    hidden = seed.work("hidden")
    seed.event(hidden, "a", "administrative_sanction", old, 9999, source=seed.hidden_source)
    withdrawn = seed.event(seed.work("withdrawn"), "a", "administrative_sanction", old, 8888)
    seed.claims(withdrawn, {"withdrawn": True})
    corrected = seed.event(seed.work("corrected"), "a", "administrative_sanction", old, 60)
    seed.claims(corrected, {"amount_paise": 61}, valid_from=date(2021, 1, 1))
    seed.event(seed.work("wide", multi_seat=True), "a", "release", old, 10)
    seed.work("wide-unknown", multi_seat=True)
    split = seed.work("split", places=("body",))
    seed.event(split, "a", "administrative_sanction", old, 101)
    seed.work("nothing")
    seed.overlap("body", "other_ac", electors=100)

    def check() -> list[dict[str, int | None]]:
        out = []
        for place in (None, "pc", "ac", "other_ac", "body", "ward1"):
            scope = descendant_ids(get_place(seed.places[place].public_id)) if place else None
            works = WorkCurrent.objects.all() if scope is None else works_in(scope)
            rule = money_totals(work_rows(list(works)), scope)
            quick = list_totals(works.order_by("public_id"), scope)
            assert quick == {k: rule[k] for k in ("sanctioned_paise", "works_left_out")}, place
            out.append(quick)
        return out

    assert check()[0] == {"sanctioned_paise": 700 + 40 + 900 + 61 + 101, "works_left_out": 1}
    assert check()[2]["works_left_out"] == 6  # wide, and five in the body, whose share is not known
    seed.claims(seed.body_overlap, {"electors_in_part": 300})
    check()


# ---------------------------------------------------------------- works without a place (#106)


def test_place_none_lists_the_works_waiting_for_a_place(client: Client) -> None:
    seed = Seed()
    seed.work("placed")
    bare = seed.work("bare", places=(), multi_seat=None)
    said = seed.work("said", places=())
    seed.claims(said, {"place_not_stated": True})
    unsaid = seed.work("unsaid", places=())  # said once, then taken back
    seed.claims(unsaid, {"place_not_stated": True})
    seed.claims(unsaid, {"place_not_stated": False}, valid_from=seed.ago(1))
    hidden = seed.work("hidden", places=())  # the statement cites a source we may not show
    seed.claims(hidden, {"place_not_stated": True}, source=seed.hidden_source)
    seed.event(bare, "s", "administrative_sanction", seed.ago(30), 500)

    answer = get(client, "works", place="none")
    waiting = {bare.public_id, unsaid.public_id, hidden.public_id}
    assert {w["id"] for w in answer["data"]} == waiting
    assert answer["meta"]["total"] == 3
    assert answer["meta"]["totals"] == {"sanctioned_paise": 500, "works_left_out": 0}
    assert get(client, "works", local_body="none")["meta"]["total"] == 3
    assert get(client, "works", place="none", status="no_record")["meta"]["total"] == 2
    assert get(client, "works/departments", place="none")["data"] == []
    assert client.get("/api/v1/works", {"place": "nowhere"}).status_code == 404

    shown = get(client, f"works/{said.public_id}")["data"]
    assert shown["place_not_stated"]["value"] is True
    for work in (bare, unsaid, hidden):
        assert get(client, f"works/{work.public_id}")["data"]["place_not_stated"] is None


def test_an_unknown_multi_seat_flag_counts_as_one_seat(client: Client) -> None:
    """The written rule: null is shown as null, and the money counts in the work's own seat."""
    seed = Seed()
    for slug, flag, amount in (("null", None, 100), ("one", False, 20), ("many", True, 3)):
        work = seed.work(slug, multi_seat=flag)
        seed.event(work, "s", "administrative_sanction", seed.ago(30), amount)
    answer = get(client, "works", place=seed.places["ac"].public_id)
    assert {w["is_multi_seat"] for w in answer["data"]} == {None, False, True}
    assert answer["meta"]["totals"] == {"sanctioned_paise": 120, "works_left_out": 1}
