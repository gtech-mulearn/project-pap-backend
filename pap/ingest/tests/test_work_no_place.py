"""The sheet can say that the official record names no place for a work (issue #105)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from django.db import connection

from pap.api.works.helpers import works_without_place
from pap.db.works import WorkCurrent
from pap.ingest.collection.constants import LATER_COLUMNS
from pap.ingest.ledger import verify_chain
from pap.ingest.tests import collection_factory as factory
from pap.ingest.tests.test_collection_reload_gaps import _load, _rows

pytestmark = [pytest.mark.db, pytest.mark.django_db]

NO_PLACE: dict[str, Any] = {"assembly_seat": None, "local_body": None, "ward_numbers": None}


def load(tmp_path: Path, drop: frozenset[str] = frozenset(), **work: Any) -> str:
    data = factory.rows()
    data["Works"][0].update(work)
    return _load(factory.write(tmp_path / "works.xlsx", data, drop=drop))


def said() -> list[Any]:
    return [
        value
        for (value,) in _rows(
            "SELECT value #>> '{}' FROM claim WHERE field_key = 'place_not_stated' "
            "ORDER BY chain_seq"
        )
    ]


def waiting() -> int:
    return works_without_place(WorkCurrent.objects.all()).count()


def test_a_work_whose_record_names_no_place_stops_waiting(tmp_path: Path) -> None:
    load(tmp_path, **NO_PLACE)
    assert (said(), waiting()) == ([], 1)
    load(tmp_path, **NO_PLACE, place_not_stated="Yes")
    assert (said(), waiting()) == (["true"], 0)
    assert verify_chain(connection.cursor()) == []


def test_beside_a_place_it_is_reported_and_not_stored(tmp_path: Path) -> None:
    output = load(tmp_path, place_not_stated="Yes")
    assert "this work has a place; not stored" in output
    assert said() == []
    # An emptied seat cell withdraws nothing, so the work still has its place.
    assert "this work has a place; not stored" in load(tmp_path, **NO_PLACE, place_not_stated="Yes")
    assert said() == []


def test_a_place_found_later_takes_the_statement_back(tmp_path: Path) -> None:
    load(tmp_path, **NO_PLACE, place_not_stated="Yes")
    load(tmp_path)
    assert (said(), waiting()) == (["true", "false"], 0)
    load(tmp_path)  # once only
    assert said() == ["true", "false"]
    assert verify_chain(connection.cursor()) == []


def test_a_file_without_the_column_changes_nothing(tmp_path: Path) -> None:
    load(tmp_path, **NO_PLACE, place_not_stated="Yes")
    output = load(tmp_path, drop=frozenset(key for _tab, key in LATER_COLUMNS), **NO_PLACE)
    assert "place_not_stated" not in output
    assert (said(), waiting()) == (["true"], 0)
