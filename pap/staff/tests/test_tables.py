"""Named tables with worked-out columns (notes A3, A11, A14, A15, A16, A20, A22 to A25)."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any
from unittest import mock

import pytest
from django.test import Client, override_settings

from pap.api.tests import pages
from pap.staff import extras
from pap.staff.tests.test_edits import ON

pytestmark = [pytest.mark.db, pytest.mark.django_db]


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pages.load(tmp_path)
    pages.read_after_load(monkeypatch)


def table(client: Client, path: str, **params: Any) -> dict[str, Any]:
    response = client.get(f"/staff/v1/{path}", {"page_size": 200, **params})
    assert response.status_code == 200, response.content
    found: dict[str, Any] = response.json()["data"]
    return found


@override_settings(**ON)
def test_named_paths_answer_like_the_kind_table(client: Client, loaded: None) -> None:
    for path, kind in (
        ("posts", "post"),
        ("house-terms", "legislature_term"),
        ("office-terms", "office_term"),
        ("elections", "election"),
        ("sources", "source_record"),
    ):
        named = table(client, path)
        plain = table(client, f"kinds/{kind}/records")
        assert named["kind"] == kind
        assert [row["id"] for row in named["rows"]] == [row["id"] for row in plain["rows"]]
    assert client.post("/staff/v1/posts", {}).status_code == 405


@override_settings(**ON)
def test_posts_show_their_current_holder(client: Client, loaded: None) -> None:
    rows = table(client, "posts")["rows"]
    held = [row for row in rows if row["holder"]]
    assert held, "the test data has sitting members"
    one = held[0]
    assert one["current_holders"][0]["id"].startswith("pap-person:")
    assert one["holder"] == one["current_holders"][0]["label"]
    assert "pap-person:" not in one["holder"]
    found = table(client, "posts", q=one["holder"].lower())
    assert one["id"] in [row["id"] for row in found["rows"]]


@override_settings(**ON)
def test_house_terms_count_the_members_entered(client: Client, loaded: None) -> None:
    rows = table(client, "house-terms")["rows"]
    assert rows
    for row in rows:
        entered = row["members_entered"]
        assert entered["entered"] >= 0 and "seats" in entered
    assert any(row["members_entered"]["entered"] > 0 for row in rows)


@override_settings(**ON)
def test_elections_say_upcoming_or_held_and_sort_upcoming_first(
    client: Client, loaded: None
) -> None:
    rows = table(client, "elections")["rows"]
    assert rows
    codes = [row["when"]["code"] for row in rows]
    assert set(codes) <= {"upcoming", "polled", "counted"}
    # Upcoming ones come first.
    assert codes == sorted(codes, key=lambda c: c != "upcoming")
    held = [row for row in rows if row["when"]["code"] != "upcoming"]
    polls = [row["values"]["poll_on"]["value"] for row in held]
    assert polls == sorted(polls, reverse=True)
    assert all(row["contests"] >= 0 and row["manifestos"] >= 0 for row in rows)
    # Far in the past every election has been counted.
    with mock.patch("pap.staff.extras.today", return_value=date(1950, 1, 1)):
        early = table(client, "elections")["rows"]
    assert {row["when"]["code"] for row in early} == {"upcoming"}


def test_when_is_worked_out_from_the_dates() -> None:
    class Fake:
        def __init__(self, poll: str | None, count: str | None) -> None:
            self.values = {"poll_on": poll, "count_on": count}
            self.public_id = "x"
            self.extra: dict[str, Any] = {}

    lists = mock.Mock()
    lists.items.return_value = []
    items = [Fake("2026-04-06", "2026-05-04"), Fake("2026-04-06", None), Fake(None, None)]
    with mock.patch("pap.staff.extras.today", return_value=date(2026, 4, 20)):
        extras.elections(lists, items)  # type: ignore[arg-type]
    assert [i.extra["when"]["code"] for i in items] == ["polled", "polled", "upcoming"]
    with mock.patch("pap.staff.extras.today", return_value=date(2026, 5, 4)):
        extras.elections(lists, items)  # type: ignore[arg-type]
    assert items[0].extra["when"]["label"] == "Counted"


@override_settings(**ON)
def test_parties_show_their_front_and_fronts_their_parties(client: Client, loaded: None) -> None:
    parties = table(client, "kinds/party/records")["rows"]
    assert all("current_front" in row for row in parties)
    fronts = table(client, "kinds/front/records")["rows"]
    for row in fronts:
        members = row["member_parties"]
        assert members["count"] == len(members["parties"])
    in_front = [row for row in parties if row["current_front"]]
    if in_front:
        front = in_front[0]["current_front"]
        listed = next(row for row in fronts if row["id"] == front["id"])
        assert in_front[0]["label"] in listed["member_parties"]["parties"]


@override_settings(**ON)
def test_places_count_what_they_hold(client: Client, loaded: None) -> None:
    bodies = table(client, "kinds/local_body/records")["rows"]
    assert bodies and all(row["wards"] >= 0 for row in bodies)
    assert any(row["wards"] > 0 for row in bodies)
    seats = table(client, "kinds/constituency/records")["rows"]
    assert all("assembly_seats" in row and "wards_and_bodies" in row for row in seats)
    districts = table(client, "kinds/district/records")["rows"]
    assert all(row["local_bodies_now"] >= 0 for row in districts)


@override_settings(**ON)
def test_promises_and_works_carry_the_rules_engine_status(client: Client, loaded: None) -> None:
    for kind in ("promise", "work"):
        rows = table(client, f"kinds/{kind}/records")["rows"]
        for row in rows:
            assert row["status"]["label"]
            if row["status"]["code"] is None:
                assert row["status"]["label"] == "Not published yet"
    promises = table(client, "kinds/promise/records")["rows"]
    homes = next(row for row in promises if row["label"] == "1. Build 500 homes")
    assert homes["status"] == {"code": "in_progress", "label": "In progress", "sort": 1}
    assert homes["progress"] == {"documented": 120.0, "target": 500.0, "unit": "homes",
                                 "evidence": 1}  # fmt: skip
    river = next(row for row in promises if row["label"] == "2. Clean the river")
    assert river["status"]["label"] == "No official record yet"
    works = table(client, "kinds/work/records")["rows"]
    for row in works:
        if row["money"] is not None:
            assert set(row["money"]) >= {"sanctioned_paise", "released_paise", "spent_paise"}
    road = next(row for row in works if row["label"] == "Test road to the market")
    assert road["money"]["sanctioned_paise"] == 500000000
    assert road["money"]["released_paise"] == 200000000


@override_settings(**ON)
def test_sources_show_where_they_are_cited(client: Client, loaded: None) -> None:
    rows = table(client, "sources")["rows"]
    assert rows
    cited = [row for row in rows if row["cited"]["records"] > 0]
    assert cited, "loaded records cite their sources"
    for row in rows:
        assert row["cited"]["claims"] >= row["cited"]["records"]
        assert row["link_only"] in (True, False)
        assert row["file"] is None or row["file"]["media_type"]
    added = [row["added_at"] for row in rows if row["added_at"]]
    assert added == sorted(added, reverse=True)
    hash12 = next(row["hash12"] for row in rows if row["hash12"])
    found = table(client, "sources", q=hash12)
    assert [row["hash12"] for row in found["rows"]] == [hash12]


@override_settings(**ON)
def test_affidavits_and_meetings_add_up_their_lines(client: Client, loaded: None) -> None:
    affidavits = table(client, "kinds/affidavit/records")["rows"]
    assert affidavits[0]["totals_paise"]["assets"] == {
        "self": 5000000, "spouse": 250000000, "all": 255000000
    }  # fmt: skip
    for row in affidavits:
        totals = row["totals_paise"]
        for side in ("assets", "liabilities"):
            parts = {k: v for k, v in totals[side].items() if k != "all"}
            assert totals[side]["all"] == sum(parts.values())
    for row in table(client, "kinds/council_meeting/records")["rows"]:
        assert row["decisions"] >= 0
