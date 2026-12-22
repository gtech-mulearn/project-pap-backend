"""The overview of a place (B1): who represents it and what is on record for it.

Read-only: it puts together counts the other modules already work out from the stored
facts, so nothing here is stored or typed (rule 5).
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from pap.api.common.constants import (
    COVERAGE_AVAILABLE,
    COVERAGE_NOT_ADDED,
    LEVEL_BY_ROLE,
    STRIP_LEVELS,
)
from pap.api.funds.helpers import funds_coverage, has_fund_positions
from pap.api.people.holdings import (
    NOT_ON_RECORD,
    PartyKey,
    current_holding_rows,
    no_party,
    representation_by_party,
)
from pap.api.places.helpers import descendant_ids, get_place
from pap.api.promises.helpers import promises_by_topic_status
from pap.api.works.helpers import works_by_status
from pap.db.models import PartyCurrent, PlaceCurrent
from pap.shared.constants import INDEPENDENT


def people_in_office(place_ids: set[UUID]) -> int:
    """Current office holders (MP, MLA, local body head, ward member) in the places."""
    roles = [role for role, level in LEVEL_BY_ROLE.items() if level in STRIP_LEVELS]
    return (
        current_holding_rows()
        .filter(place_id__in=place_ids, post__post__role_code__in=roles)
        .count()
    )


def representation(place_ids: set[UUID]) -> dict[str, list[dict[str, Any]]]:
    """Seats per party at each level, parties alphabetical by short name, then independents,
    then members whose party is not on record."""
    counts = representation_by_party(place_ids)
    parties = {
        p.entity_id: p
        for p in PartyCurrent.objects.filter(
            entity_id__in={key for _, key in counts if isinstance(key, UUID)}
        )
    }
    last = {INDEPENDENT: 1, NOT_ON_RECORD: 2}

    def order(item: tuple[tuple[str, PartyKey], int]) -> tuple[int, str, str]:
        (level, key), _ = item
        short = parties[key].short_name if isinstance(key, UUID) else None
        name = str(short.get("en", "")) if isinstance(short, dict) else ""
        return (0 if isinstance(key, UUID) else last[key], name, level)

    levels: dict[str, list[dict[str, Any]]] = {level: [] for level in STRIP_LEVELS}
    for (level, key), seats in sorted(counts.items(), key=order):
        party = (
            {"id": parties[key].public_id, "short_name": parties[key].short_name}
            if isinstance(key, UUID)
            else no_party(key == INDEPENDENT)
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
