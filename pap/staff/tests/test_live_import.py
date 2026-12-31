"""The live spreadsheet import: load, preview, approve, confirm (admins only)."""

from __future__ import annotations

import csv
import io
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from uuid import uuid4

import openpyxl  # type: ignore[import-untyped]
import pytest
from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured
from django.db import connection
from django.test import Client, override_settings

from pap.accounts.tests.staff import make_user, signed_in
from pap.api.tests import pages
from pap.ingest.tests import collection_factory as factory
from pap.staff.live import plan as plans
from pap.staff.live import runs, sheets
from pap.staff.tests.test_edits import ON, REASON, person_id, send, url

pytestmark = [pytest.mark.db, pytest.mark.django_db]

SHEETS = "main|Main sheet|https://docs.google.com/spreadsheets/d/abcdefghijklmnopqrstuvwxyz/edit"
BASE = "/staff/v1"


class Live:
    """The connected spreadsheet of a test: change `rows` and load again."""

    def __init__(self, folder: Path, client: Client) -> None:
        self.folder = folder
        self.client = client
        self.rows = pages.rows()

    def download(self, _sheet: Any, target: Path, tell: Any) -> None:
        path = factory.write(self.folder / "live.xlsx", self.rows)
        shutil.copy(path, target)
        tell(10, 10)

    def load(self) -> dict[str, Any]:
        answer = self.client.post(f"{BASE}/live-sheets/main/load")
        assert answer.status_code == 202, answer.content
        return dict(answer.json()["data"])

    def records(self, run: dict[str, Any], **params: Any) -> list[dict[str, Any]]:
        answer = self.client.get(
            f"{BASE}/live-imports/{run['id']}/records", {"page_size": 200, **params}
        )
        assert answer.status_code == 200, answer.content
        return list(answer.json()["data"]["records"])

    def approve(self, run: dict[str, Any]) -> Any:
        return self.client.post(
            f"{BASE}/live-imports/{run['id']}/approve",
            {"digest": run["digest"]},
            "application/json",
        )

    def confirm(self, run: dict[str, Any], token: str) -> Any:
        return self.client.post(
            f"{BASE}/live-imports/{run['id']}/import", {"confirm_token": token}, "application/json"
        )

    def save(self) -> dict[str, Any]:
        run = self.load()
        token = self.approve(run).json()["data"]["confirm_token"]
        answer = self.confirm(run, token)
        assert answer.status_code == 202, answer.content
        done = dict(answer.json()["data"])
        assert done["state"] == "imported", done
        return done


@pytest.fixture
def live(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, client: Client) -> Iterator[Live]:
    cache.clear()
    found = Live(tmp_path, client)
    monkeypatch.setattr(sheets, "download", found.download)
    with override_settings(
        **{**ON, "LIVE_SHEETS": SHEETS, "LIVE_IMPORT_DIR": str(tmp_path / "runs")}
    ):
        yield found


def rows_in_database() -> dict[str, int]:
    counts = {}
    with connection.cursor() as cursor:
        for table in ("entity", "claim", "claim_event", "source_record", "external_id",
                      "import_batch", "import_row", "merge_queue_item", "import_run"):  # fmt: skip
            cursor.execute(f"SELECT count(*) FROM {table}")  # noqa: S608 - constant names
            counts[table] = cursor.fetchone()[0]
    return counts


def test_load_and_approve_change_nothing_in_the_database(live: Live) -> None:
    before = rows_in_database()
    run = live.load()
    assert run["state"] == "ready", run
    summary = run["summary"]
    assert summary["fetched"] == summary["valid"] + summary["rejected"]
    assert summary["valid"] == summary["new"] + summary["updated"] + summary["unchanged"]
    assert summary["new"] > 0
    assert sum(t["fetched"] for t in run["report"]["tabs"]) == summary["fetched"]
    approved = live.approve(run).json()["data"]
    assert approved["state"] == "approved"
    assert approved["final"]["total_affected"] == summary["new"] + summary["updated"]
    assert rows_in_database() == before


def test_the_import_needs_both_confirmations(live: Live) -> None:
    before = rows_in_database()
    run = live.load()
    assert live.confirm(run, "").status_code == 400
    assert live.confirm(run, "forged").json()["error"]["code"] == "confirmation_required"
    wrong = live.client.post(
        f"{BASE}/live-imports/{run['id']}/approve", {"digest": "x"}, "application/json"
    )
    assert wrong.status_code == 400
    token = live.approve(run).json()["data"]["confirm_token"]
    # The approval of one admin does not let another confirm.
    other = signed_in(make_user("other.admin"))
    theirs = other.post(
        f"{BASE}/live-imports/{run['id']}/import", {"confirm_token": token}, "application/json"
    )
    assert theirs.status_code == 400
    # Nor does it confirm another preview.
    assert live.confirm(live.load(), token).status_code == 400
    assert rows_in_database() == before

    assert live.confirm(run, token).json()["data"]["state"] == "imported"
    after = rows_in_database()
    assert after["import_run"] == 1 and after["claim"] > before["claim"]
    again = live.confirm(run, token)
    assert again.status_code == 409 and again.json()["error"]["code"] == "already_started"
    assert rows_in_database() == after


def test_a_second_load_has_nothing_to_import(live: Live) -> None:
    done = live.save()
    run = live.load()
    assert run["summary"]["to_import"] == 0, live.records(run, view="updated")
    assert run["summary"]["unchanged"] == done["summary"]["to_import"]
    assert run["can_approve"] is False
    assert live.approve(run).json()["error"]["code"] == "nothing_to_import"


def test_updates_are_shown_side_by_side(live: Live) -> None:
    live.save()
    before = live.rows["Works"][0]["title_en"]
    live.rows["Works"][0]["title_en"] = "Test road, corrected title"
    run = live.load()
    [record] = live.records(run, view="updated")
    assert record["tab"] == "Works"
    [change] = [c for c in record["changes"] if c["field"] == "title.en"]
    assert (change["before"], change["after"]) == (before, "Test road, corrected title")
    assert run["summary"]["updated"] == 1 and run["summary"]["values_changed"] == 1
    assert record["record"]["kind"] == "work"


def test_rows_gone_from_the_sheet_are_reported_and_kept(live: Live) -> None:
    live.save()
    before = rows_in_database()
    gone = live.rows["Works"].pop(0)
    for tab, rows in live.rows.items():  # and every row that names it
        live.rows[tab] = [
            x for x in rows if gone["row_ref"] not in (x.get("project_ref"), x.get("project"))
        ]
    live.rows["Parties"][0]["colour"] = "#654321"  # something to import
    run = live.load()
    missing = live.records(run, view="missing")
    assert gone["title_en"] in [m["label"] for m in missing]
    assert run["summary"]["missing"] == len(missing)
    token = live.approve(run).json()["data"]["confirm_token"]
    assert live.confirm(run, token).json()["data"]["state"] == "imported"
    assert rows_in_database()["entity"] >= before["entity"]
    with connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM claim WHERE field_key = 'withdrawn'")
        assert cursor.fetchone()[0] == 0


def test_rejected_rows_say_why_and_the_rest_is_saved(live: Live) -> None:
    live.rows["Representatives"][0]["name_en"] = None
    live.rows["Works"].append({**live.rows["Works"][0]})
    run = live.load()
    rejected = live.records(run, view="rejected")
    assert len(rejected) == run["summary"]["rejected"] >= 2
    assert all(x["problems"] and x["problems"][0]["problem"] for x in rejected)
    assert "Representatives" in {x["tab"] for x in live.records(run, view="missing_fields")}
    assert "Works" in {x["tab"] for x in live.records(run, view="duplicates")}
    token = live.approve(run).json()["data"]["confirm_token"]
    assert live.confirm(run, token).json()["data"]["state"] == "imported"

    report = live.client.get(f"{BASE}/live-imports/{run['id']}/report")
    assert report["Content-Type"].startswith("text/csv")
    lines = list(csv.reader(io.StringIO(report.content.decode("utf-8-sig"))))
    assert ["Result", "imported"] in lines
    assert sum(1 for line in lines if len(line) > 4 and line[4] == "Left out") == len(rejected)
    assert any(len(line) > 4 and line[4] == "Added" for line in lines)


def test_personal_data_is_not_shown_or_stored(live: Live) -> None:
    live.rows["Works"][0]["location"] = "Call 9876543210"
    run = live.load()
    assert "9876543210" not in str(live.records(run))
    live.confirm(run, live.approve(run).json()["data"]["confirm_token"])
    with connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM import_run WHERE records::text LIKE '%9876543210%'")
        assert cursor.fetchone()[0] == 0


def test_an_edit_after_the_approval_stops_the_import(live: Live) -> None:
    live.save()
    live.rows["Representatives"][0]["name_local"] = "ടെസ്റ്റ് പുതിയ പേര്"
    live.rows["Works"][0]["title_en"] = "Test road, corrected title"
    run = live.load()
    token = live.approve(run).json()["data"]["confirm_token"]
    work = live.records(run, view="updated", tab="Works")[0]["record"]["id"]
    edited = send(
        live.client,
        "patch",
        url(work),
        {"values": {"title.en": "Title by an editor"}, "reason": REASON},
    )
    assert edited.status_code == 200, edited.content
    before = rows_in_database()
    answer = live.confirm(run, token).json()["data"]
    assert answer["state"] == "failed" and answer["problem_code"] == "changed_meanwhile"
    after = rows_in_database()
    assert after.pop("import_run") == before.pop("import_run") + 1  # the failure is on record
    assert after == before


def test_the_audit_log_names_the_admin_and_the_changes(live: Live) -> None:
    done = live.save()
    listed = live.client.get(f"{BASE}/live-imports").json()["data"]
    [row] = listed["imports"]
    assert row["id"] == done["id"] and row["outcome"] == "imported"
    assert row["by"]["name"] and row["sheet"]["name"] == "Main sheet" and row["batch_id"]
    with connection.cursor() as cursor:
        cursor.execute("SELECT jsonb_array_length(records) FROM import_run")
        assert cursor.fetchone()[0] == done["summary"]["to_import"] + done["summary"]["rejected"]
    found = live.client.get(f"{BASE}/activity", {"action": "live_sheet_imported"})
    [entry] = found.json()["data"]["entries"]
    assert entry["by"]["kind"] == "person"
    assert entry["details"]["added"] == done["summary"]["new"]


def test_the_digest_is_the_same_on_every_load(live: Live) -> None:
    assert live.load()["digest"] == live.load()["digest"]
    live.rows["Works"][0]["title_en"] = "Another title"
    assert live.load()["digest"] != runs.recent()[1].data["digest"]


def test_people_who_may_be_the_same_are_flagged(live: Live) -> None:
    live.save()
    # A councillor's name on a ballot: maybe the same person, so an editor decides.
    live.rows["Candidates"].append(
        {
            **live.rows["Candidates"][1],
            "row_ref": "CAND-0099",
            "ballot_name_en": "Test Councillor Three",
            "name_local": None,
        }
    )
    run = live.load()
    twins = [x for x in live.records(run, view="duplicates") if x["row_key"] == "CAND-0099"]
    assert twins[0]["duplicate_of"][0]["id"] == person_id("Test Councillor Three")


def test_a_failed_download_and_a_wrong_file_are_told(
    live: Live, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def refuse(*_: Any) -> None:
        raise sheets.SheetError("The spreadsheet is not shared.")

    monkeypatch.setattr(sheets, "download", refuse)
    run = live.load()
    assert run["state"] == "failed" and run["problem"] == "The spreadsheet is not shared."

    openpyxl.Workbook().save(tmp_path / "other.xlsx")
    monkeypatch.setattr(
        sheets, "download", lambda _s, target, _t: shutil.copy(tmp_path / "other.xlsx", target)
    )
    run = live.load()
    assert run["state"] == "refused" and run["report"]["notices"]
    assert live.approve(run).status_code == 409


def test_a_job_lost_to_a_restart_is_told(live: Live, monkeypatch: pytest.MonkeyPatch) -> None:
    run = runs.create(live.folder / "runs", {"code": "main"}, {"id": "x", "name": "Test"})
    busy = live.client.post(f"{BASE}/live-sheets/main/load")
    assert busy.status_code == 409 and busy.json()["error"]["code"] == "busy"
    monkeypatch.setattr(runs, "ALIVE_SECONDS", -1)
    found = live.client.get(f"{BASE}/live-imports/{run.id}").json()["data"]
    assert found["state"] == "failed" and found["problem_code"] == "interrupted"
    assert live.load()["state"] == "ready"  # a lost run does not block the next


def test_addresses_and_limits(live: Live) -> None:
    listed = live.client.get(f"{BASE}/live-sheets").json()["data"]
    assert [s["code"] for s in listed["sheets"]] == ["main"] and listed["current"] is None
    assert live.client.post(f"{BASE}/live-sheets/other/load").status_code == 404
    assert live.client.get(f"{BASE}/live-imports/{uuid4()}").status_code == 404
    run = live.load()
    assert live.client.get(f"{BASE}/live-sheets").json()["data"]["current"]["id"] == run["id"]
    bad = live.client.get(f"{BASE}/live-imports/{run['id']}/records", {"view": "x"})
    assert bad.status_code == 400
    with override_settings(LIVE_IMPORT_DIR=""):
        assert live.client.get(f"{BASE}/live-sheets").status_code == 503


def test_sheet_settings_and_hosts() -> None:
    [sheet] = sheets.parse(SHEETS)
    assert sheet.download_url.endswith("/abcdefghijklmnopqrstuvwxyz/export?format=xlsx")
    for text in ("main|x", "main|Name|http://example.org/a.xlsx", f"{SHEETS};{SHEETS}"):
        with pytest.raises(ImproperlyConfigured):
            sheets.parse(text)
    redirect = sheets._SameProvider(sheet.hosts)
    from http.client import HTTPMessage
    from urllib.request import Request

    ask = Request(sheet.download_url)  # noqa: S310 - https, checked by parse
    good = "https://doc-1.googleusercontent.com/export/x"
    followed = redirect.redirect_request(ask, None, 307, "", HTTPMessage(), good)
    assert followed is not None and followed.full_url == good
    for bad in (
        "https://accounts.google.com/login",
        "http://docs.google.com/x",
        "https://127.0.0.1/",
        "https://evilgoogleusercontent.com/",
    ):
        with pytest.raises(sheets.SheetError):
            redirect.redirect_request(ask, None, 302, "", HTTPMessage(), bad)
    [other] = sheets.parse("own|Own|https://files.example.org/data.xlsx")
    assert other.hosts == ("files.example.org",)


def test_outcomes_are_the_four_the_console_knows() -> None:
    assert {plans.NEW, plans.UPDATED, plans.UNCHANGED, plans.REJECTED} == {
        "new", "updated", "unchanged", "rejected",
    }  # fmt: skip
