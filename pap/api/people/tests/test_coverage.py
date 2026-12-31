"""Person-page coverage: computed from what exists, never fixed text (no database needed)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from pap.api.people import helpers


class _Rows:
    def __init__(self, found: bool) -> None:
        self.found = found

    def filter(self, **_: Any) -> _Rows:
        return self

    def values(self, *_: Any) -> _Rows:
        return self

    def exists(self) -> bool:
        return self.found


def _stub(
    monkeypatch: pytest.MonkeyPatch, works: bool, promises: bool, affidavits: bool = False
) -> None:
    monkeypatch.setattr(helpers, "WorkCurrent", SimpleNamespace(objects=_Rows(works)))
    monkeypatch.setattr(helpers, "PromiseCurrent", SimpleNamespace(objects=_Rows(promises)))
    # The manifestos the person stood on (own, party's or front's), here one or none.
    manifesto = SimpleNamespace(manifesto=SimpleNamespace(entity_id="m1"))
    monkeypatch.setattr(helpers, "stood_on", lambda person: [manifesto] if promises else [])
    monkeypatch.setattr(helpers, "Candidacy", SimpleNamespace(objects=_Rows(affidavits)))
    monkeypatch.setattr(helpers, "AffidavitCurrent", SimpleNamespace(objects=_Rows(affidavits)))
    # No merges: the person's records carry only their own ID.
    monkeypatch.setattr(helpers, "ids_of", lambda person: [person.entity_id])


PERSON: Any = SimpleNamespace(entity_id="p1")


def test_nothing_linked_is_not_added_yet(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub(monkeypatch, works=False, promises=False)
    assert helpers.person_coverage(PERSON) == {
        "affidavits": "not_added_yet",
        "promises": "not_added_yet",
        "works": "not_added_yet",
    }


def test_linked_works_and_promises_are_available(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub(monkeypatch, works=True, promises=True)
    coverage = helpers.person_coverage(PERSON)
    assert coverage["works"] == "available"
    assert coverage["promises"] == "available"
    assert coverage["affidavits"] == "not_added_yet"


def test_a_filed_affidavit_is_available(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub(monkeypatch, works=False, promises=False, affidavits=True)
    assert helpers.person_coverage(PERSON)["affidavits"] == "available"
