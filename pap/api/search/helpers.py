"""Search over the names of every published record (full text is not built yet).

A record matches when its name, in any of the site's languages, contains the text
(case-insensitive) or is trigram-similar to it (pg_trgm, similarity above 0.3). The
score is the best similarity. Results come grouped by kind in a fixed order, then best
score first, then English name (never a ranking of people or parties: rule 9 is about
presentation, this only orders matches of the reader's own words).
"""

from __future__ import annotations

from typing import Any

from django.contrib.postgres.search import TrigramSimilarity, TrigramWordSimilarity
from django.db.models import F, Q
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Coalesce, Greatest

from pap.api.common.constants import LEVEL_ORDER, SEARCH_KINDS
from pap.api.people.holdings import Holding, current_holding_rows
from pap.api.people.serializers import party_value, photo_url, place_number
from pap.api.records.helpers import LABELLED
from pap.db.models import PersonCurrent, SourceRecord
from pap.util import names
from pap.util.response import bad_request

MIN_LENGTH = 2
MIN_SIMILARITY = 0.3
# Folded-name match: how much of the typed key must be found inside the stored key.
MIN_KEY_SIMILARITY = 0.6
# Languages whose names are searched (the two required ones; others are not stored yet).
LANGUAGE_TAGS = ("en", "ml")
KIND_ORDER = ("place", "person", "promise", "work", "party", "election", "source")


def check_query(q: str, kind: str | None) -> str:
    """The trimmed search text, or a 400 for text that is too short or an unknown type."""
    if len(q.strip()) < MIN_LENGTH:
        raise bad_request(f"q needs at least {MIN_LENGTH} characters")
    if kind and kind not in SEARCH_KINDS:
        raise bad_request(f"type must be one of {', '.join(SEARCH_KINDS)}")
    return q.strip()


def _matches_of_kind(q: str, text: str, kind: str, limit: int) -> list[dict[str, Any]]:
    _, model, subtype, name_column = next(item for item in LABELLED if item[0] == kind)
    rows = model.objects.all()
    if kind == "source":
        # A source that is not publishable (restricted, link only) is never listed.
        rows = rows.filter(entity_id__in=SourceRecord.objects.filter(publishable=True).values("id"))
    label = Coalesce("short_name", "name") if kind == "party" else F(name_column)
    rows = rows.annotate(label=label)
    scores = []
    match = Q()
    for tag in LANGUAGE_TAGS:
        value = KeyTextTransform(tag, "label")
        similarity = TrigramSimilarity(value, q)
        rows = rows.annotate(**{f"sim_{tag}": similarity})
        scores.append(f"sim_{tag}")
        match |= Q(**{f"sim_{tag}__gt": MIN_SIMILARITY})
        rows = rows.annotate(**{f"text_{tag}": value})
        match |= Q(**{f"text_{tag}__icontains": text})
    if kind == "person":
        # Name typed any way: "vd sadishan", "v.d. satheesan", "vdsatheesan" all fold to the
        # stored key (pap/util/names.py) and match by trigram word similarity.
        for number, key in enumerate(names.query_keys(text)):
            rows = rows.annotate(**{f"key_{number}": TrigramWordSimilarity(key, "search_key")})
            scores.append(f"key_{number}")
            match |= Q(**{f"key_{number}__gte": MIN_KEY_SIMILARITY})
    found = (
        rows.filter(match)
        .annotate(score=Greatest(*scores))
        .order_by("-score", "text_en", "public_id")[:limit]
    )
    rows_found = list(found)
    roles = _roles_of(rows_found) if kind == "person" else {}
    return [
        {
            "id": row.public_id,
            "type": kind,
            "subtype": getattr(row, subtype) if subtype else None,
            "name": row.label,
            "slug": _slug(kind, row),
            "url": row.original_url if kind == "source" else None,  # the real link
            "photo": photo_url(row) if kind == "person" else None,
            "roles": roles.get(row.entity_id, []) if kind == "person" else None,
            "score": row.score,
        }
        for row in rows_found
    ]


def _role_of(holding: Holding) -> dict[str, Any]:
    return {
        "role": holding.role_code,
        "level": holding.level_code,
        "place": {
            "id": holding.place.public_id,
            "type": holding.place.place_type_code,
            "name": holding.place.name,
            "number": place_number(holding.place),
        },
        "party": party_value(holding.party),
        "portfolio": holding.portfolio,
        "start_on": holding.start_on,
    }


def _roles_of(people: list[PersonCurrent]) -> dict[Any, list[dict[str, Any]]]:
    """Every office a person holds now (MLA and Chief Minister, say), one query for all."""
    held: dict[Any, list[Holding]] = {}
    for row in current_holding_rows().filter(person_id__in=[p.entity_id for p in people]):
        held.setdefault(row.person_id, []).append(Holding(row))
    order = {level: number for number, level in enumerate(LEVEL_ORDER)}
    return {
        person: [
            _role_of(h)
            for h in sorted(
                holdings,
                key=lambda h: (order.get(h.level_code, len(order)), h.role_code, h.place.public_id),
            )
        ]
        for person, holdings in held.items()
    }


def _slug(kind: str, row: Any) -> str | None:
    if kind == "source":
        return str(row.hash12) if row.hash12 else None
    return str(row.slug) if getattr(row, "slug", None) else None


def search(q: str, kind: str | None, limit: int) -> list[dict[str, Any]]:
    text = check_query(q, kind)
    kinds = [k for k in KIND_ORDER if not kind or k == kind]
    results: list[dict[str, Any]] = []
    for each in kinds:
        results += _matches_of_kind(q, text, each, limit)
        if len(results) >= limit:
            break
    return results[:limit]
