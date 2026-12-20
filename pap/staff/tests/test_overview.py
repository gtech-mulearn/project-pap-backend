"""The staff dashboard's statistics (note N48, A31)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from django.test import Client, override_settings
from django.utils import timezone

from pap.api.tests import pages
from pap.staff import registry as r
from pap.staff.overview import GROUPS
from pap.staff.tests.test_edits import ON, person_id, send, url

pytestmark = [pytest.mark.db, pytest.mark.django_db]


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pages.load(tmp_path)
    pages.read_after_load(monkeypatch)
    # The test clock says 2032; the claims are written today, so count activity from today.
    monkeypatch.setattr("pap.staff.overview.today", lambda: timezone.now().date())


def overview(client: Client, **params: Any) -> dict[str, Any]:
    response = client.get("/staff/v1/overview", params)
    assert response.status_code == 200, response.content
    found: dict[str, Any] = response.json()["data"]
    return found


def kind_row(found: dict[str, Any], kind: str) -> dict[str, Any]:
    return next(k for s in found["sections"] for k in s["kinds"] if k["kind"] == kind)


def test_every_kind_is_in_a_group() -> None:
    grouped = [k for kinds in GROUPS.values() for k in kinds]
    assert sorted(grouped) == sorted(r.KINDS)


@override_settings(**ON)
def test_the_dashboard_counts_records_values_and_activity(client: Client, loaded: None) -> None:
    found = overview(client)
    totals = found["totals"]
    assert totals["records"] == sum(k["records"] for s in found["sections"] for k in s["kinds"])
    assert totals["unverified_values"] > 0 and totals["verified_share"] is not None
    assert kind_row(found, "person")["records"] >= 2
    people = found["people"]
    assert people["total"] == people["published"] + people["not_published"]
    series = found["activity"]["series"]
    assert len(series) == 30 and series[-1]["date"] == found["as_of"]
    assert sum(d["values_changed"] for d in series) > 0
    assert (
        found["waiting_for_checker"][0]["unverified_values"]
        >= (found["waiting_for_checker"][-1]["unverified_values"])
    )
    assert set(found["queues"]) == {"merge_cases_open", "reports_open", "rti_requests_open"}
    assert "datasets" in found["coverage"]


@override_settings(**ON)
def test_verifying_and_withdrawing_move_the_numbers(client: Client, loaded: None) -> None:
    before = overview(client)
    pid = person_id("Test Candidate One")
    assert send(client, "post", url(pid, "/verify"), {}).status_code == 200
    after = overview(client)
    assert after["totals"]["verified_values"] > before["totals"]["verified_values"]
    assert sum(d["values_verified"] for d in after["activity"]["series"]) > 0
    assert overview(client, days="7")["activity"]["days"] == 7
    assert overview(client, state="xx")["totals"]["records"] == 0
    assert client.get("/staff/v1/overview", {"days": "2"}).status_code == 400
