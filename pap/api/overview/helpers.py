"""The overview of a place (B1): who represents it and what is on record for it.

Read-only: it puts together counts the other modules already work out from the stored
facts, so nothing here is stored or typed (rule 5).
"""

from __future__ import annotations

from collections import Counter
from typing import Any
from uuid import UUID

from pap.api.common.constants import (
    COVERAGE_AVAILABLE,
    COVERAGE_NOT_ADDED,
    LEVEL_BY_ROLE,
    STRIP_LEVELS,
)
from pap.api.funds.helpers import funds_coverage, has_fund_positions
from pap.api.people.holdings import current_holding_rows, representation_by_party
from pap.api.places.helpers import descendant_ids, get_place
from pap.api.promises.helpers import promises_by_topic_status
from pap.api.works.helpers import works_by_status
from pap.db.models import PartyCurrent, PlaceCurrent


def people_in_office(place_ids: set[UUID]) -> int:
    """Current office holders (MP, MLA, local body head, ward member) in the places."""
    roles = [role for role, level in LEVEL_BY_ROLE.items() if level in STRIP_LEVELS]
    return (
        current_holding_rows()
        .filter(place_id__in=place_ids, post__post__role_code__in=roles)
        .count()
    )


def representation(place_ids: set[UUID]) -> dict[str, list[dict[str, Any]]]:
    """Seats per party at each level, parties alphabetical by short name, independents last."""
    counts = representation_by_party(place_ids)
    parties = {
        p.entity_id: p
        for p in PartyCurrent.objects.filter(entity_id__in={pid for _, pid in counts if pid})
    }
    # A party with no published row is shown as independent, as the old view did.
    merged: Counter[tuple[str, UUID | None]] = Counter()
    for (level, party_id), seats in counts.items():
        merged[(level, party_id if party_id in parties else None)] += seats

    def en(party_id: UUID | None) -> str:
        short = parties[party_id].short_name if party_id else None
        return str(short.get("en", "")) if isinstance(short, dict) else ""

    levels: dict[str, list[dict[str, Any]]] = {level: [] for level in STRIP_LEVELS}
    for (level, party_id), seats in sorted(
        merged.items(), key=lambda item: (item[0][1] is None, en(item[0][1]), item[0][0])
    ):
        party = (
            {"id": parties[party_id].public_id, "short_name": parties[party_id].short_name}
            if party_id
            else {"id": None, "independent": True}
        )
        levels[level].append({"party": party, "seat_count": seats})
    return levels


def overview(place_id: str) -> dict[str, Any]:
    scope: PlaceCurrent = get_place(place_id)
    ids = descendant_ids(scope)
    works = works_by_status(ids)
    promises = promises_by_topic_status(ids)
    return {
        "place": {"id": scope.public_id, "name": scope.name},
        "people_in_office": people_in_office(ids),
        "representation": representation(ids),
        "works_by_status": works,
        "promises_by_topic": promises,
        "coverage": {
            "works": COVERAGE_AVAILABLE if works else COVERAGE_NOT_ADDED,
            "promises": COVERAGE_AVAILABLE if promises else COVERAGE_NOT_ADDED,
            "funds": funds_coverage(has_fund_positions(scope.entity_id)),
        },
    }
