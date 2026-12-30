"""The reviewed person merges kept in the repository (pap/ingest/person_merges.py): made once on
a database that lacks them, and never made again after an editor reversed one."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from django.core.cache import cache
from django.core.management import call_command
from django.db import DEFAULT_DB_ALIAS, connection
from django.test import override_settings

from pap.accounts.tests.staff import make_user, signed_in
from pap.api.tests import pages
from pap.ingest import person_merges
from pap.staff.tests.test_edits import ON, no_chain_problems, person_id
from pap.staff.tests.test_merges import _queue_item, entity, one, page_row, reverse

REASON = "Same person: checked for the test."


def test_the_kept_decisions_are_complete() -> None:
    data = person_merges.decisions("kl")
    assert data is not None
    merged = [(p["contest"], p["name"]) for row in data["same_person"] for p in row["merge"]]
    kept = [(row["keep"]["contest"], row["keep"]["name"]) for row in data["same_person"]]
    assert len(merged) == len(set(merged)) == 32
    assert len(kept) == len(set(kept)) == 30
    assert not set(merged) & set(kept)
    # One person cannot stand twice in one contest.
    for row in data["same_person"]:
        contests = [p["contest"] for p in [row["keep"], *row["merge"]]]
        assert len(contests) == len(set(contests)), row
    assert all(r["reason"] for r in data["same_person"] + data["different_people"])
    assert person_merges.decisions("tn") is None


@pytest.fixture
def people(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, db: None) -> dict[str, str]:
    """Candidate Two of the test contest is the same person as Councillor Three, who stood in
    no contest of the test data, so that one is found by name alone."""
    cache.clear()
    pages.load(tmp_path)
    pages.read_after_load(monkeypatch)
    ids = {n: person_id(n) for n in ("Test Candidate Two", "Test Councillor Three")}
    contest = one(
        "SELECT e.public_id FROM candidacy c JOIN entity e ON e.id = c.contest_id "
        "WHERE c.person_id = %s",
        entity(ids["Test Candidate Two"]),
    )[0]
    three = {"contest": "none", "name": "Test Councillor Three"}
    found = person_merges._find

    def find(editor: Any, person: dict[str, str], result: Any) -> tuple[UUID, str] | None:
        if person["contest"] == "none":
            return entity(ids[person["name"]]), ids[person["name"]]
        return found(editor, person, result)

    monkeypatch.setattr(person_merges, "_find", find)
    monkeypatch.setattr(
        person_merges,
        "decisions",
        lambda state="kl": {
            "same_person": [
                {
                    "keep": three,
                    "merge": [
                        # Spelled with other capitals and dots than on record.
                        {"contest": contest, "name": "TEST CANDIDATE. TWO"},
                        {"contest": contest, "name": "Nobody Here"},
                    ],
                    "reason": REASON,
                }
            ],
            "different_people": [
                {
                    "people": [three, {"contest": contest, "name": "Test Candidate One"}],
                    "reason": REASON,
                }
            ],
        },
    )
    return ids


@pytest.mark.db
@pytest.mark.django_db
@override_settings(**ON)
def test_the_decisions_are_made_once(people: dict[str, str]) -> None:
    two, three = people["Test Candidate Two"], people["Test Councillor Three"]
    same = _queue_item(two, three)
    apart = _queue_item(person_id("Test Candidate One"), three)

    checked = person_merges.apply(DEFAULT_DB_ALIAS, check=True)
    assert len(checked.merged) == 1
    assert page_row(two) is not None  # rolled back

    out = io.StringIO()
    call_command("apply_person_merges", stdout=out)
    assert "1 merged, 1 kept apart, 0 already decided" in out.getvalue()
    assert "not in this database: Nobody Here" in out.getvalue()
    assert page_row(two) is None and page_row(three) is not None
    codes = "SELECT resolution_code FROM merge_queue_item WHERE id = %s"
    assert one(codes, same)[0] == "match_existing"
    assert one(codes, apart)[0] == "mint_new"
    merge_id, reason = one("SELECT id, reason ->> 'en' FROM merge_log")
    assert reason == REASON

    again = person_merges.apply(DEFAULT_DB_ALIAS)
    assert (again.merged, again.kept_apart, again.already) == ([], [], 2)

    # An editor's reversal stands.
    client = signed_in(make_user("test.admin"))
    assert reverse(client, str(merge_id)).status_code == 200
    assert person_merges.apply(DEFAULT_DB_ALIAS).merged == []
    assert page_row(two) is not None
    with connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM person_redirect")
        assert cursor.fetchone()[0] == 0
    no_chain_problems()
